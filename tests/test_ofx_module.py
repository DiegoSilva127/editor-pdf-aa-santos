"""Testes automatizados completos para o módulo OFX (modelos, SGML/XML, Excel/CSV e parsers bancários)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import fitz  # PyMuPDF
import openpyxl
import pytest
from PIL import Image

from editor_pdf_diego.core.ofx import (
    OFXStatement,
    OFXTransaction,
    PDFParseError,
    PDFScannedError,
    apply_memo_replacement_rules,
    export_statement_to_csv,
    export_statement_to_excel,
    find_duplicate_transactions,
    import_statement_from_tabular,
    merge_ofx_statements,
    parse_br_amount,
    parse_br_date,
    parse_ofx_file,
    parse_ofx_text,
    read_tabular_preview,
    sanitize_ofx_memo,
    standardize_ofx_memo,
    statement_to_ofx_text,
    write_ofx_file,
)
from editor_pdf_diego.core.ofx.parsers import DEFAULT_BANK_REGISTRY


# ---------------------------------------------------------------------------
# Utilitários para criar PDFs sintéticos fiéis aos layouts reais dos bancos
# ---------------------------------------------------------------------------


def _build_itau_consolidado_pdf(path: Path, password: str = "") -> Path:
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    # Cabeçalho Itaú Empresas
    p1.insert_text((36, 40), "Itaú Empresas", fontsize=11)
    p1.insert_text((250, 40), "Extrato Consolidado", fontsize=11)
    p1.insert_text((430, 40), "jun 2026", fontsize=10)
    p1.insert_text((430, 56), "Agência 8552   Conta 99840-6", fontsize=9)
    p1.insert_text((36, 84), "01. Conta Corrente | Movimentação", fontsize=10)

    # Cabeçalho de colunas
    p1.insert_text((170, 110), "Data", fontsize=8)
    p1.insert_text((215, 110), "Lançamento", fontsize=8)
    p1.insert_text((395, 110), "entradas R$", fontsize=8)
    p1.insert_text((462, 110), "saídas R$", fontsize=8)
    p1.insert_text((532, 110), "saldo R$", fontsize=8)

    # Legenda lateral esquerda na mesma altura Y dos lançamentos (deve ser ignorada!)
    p1.insert_text((32, 132), "A = agendamento", fontsize=7)
    p1.insert_text((32, 148), "C = cheque", fontsize=7)

    # Linhas da conta corrente
    p1.insert_text((170, 132), "26/05", fontsize=8)
    p1.insert_text((215, 132), "Saldo anterior", fontsize=8)
    p1.insert_text((536, 132), "1,00", fontsize=8)

    p1.insert_text((170, 148), "01/06", fontsize=8)
    p1.insert_text((215, 148), "PIX TRANSF CLIENTE A", fontsize=8)
    p1.insert_text((398, 148), "1.800,00", fontsize=8)

    # Data herdada (01/06)
    p1.insert_text((215, 164), "PIX ENVIADO FORNECEDOR B", fontsize=8)
    p1.insert_text((465, 164), "300,00-", fontsize=8)

    p1.insert_text((215, 180), "SALDO APLIC AUT MAIS", fontsize=8)
    p1.insert_text((532, 180), "1.501,00", fontsize=8)

    p1.insert_text((170, 198), "30/06", fontsize=8)
    p1.insert_text((215, 198), "TARIFA BANCARIA", fontsize=8)
    p1.insert_text((465, 198), "50,00-", fontsize=8)

    p1.insert_text((215, 220), "Saldo em C/C", fontsize=8)
    p1.insert_text((532, 220), "1.451,00", fontsize=8)

    p1.insert_text((215, 236), "Saldo final", fontsize=8)
    p1.insert_text((532, 236), "1.451,00", fontsize=8)

    # Seção de investimentos posterior que NÃO deve entrar como lançamento de C/C
    p1.insert_text((36, 280), "02. Investimentos", fontsize=10)
    p1.insert_text((170, 300), "30/06", fontsize=8)
    p1.insert_text((215, 300), "APLICACAO CDB RESGATE FICTICIO", fontsize=8)
    p1.insert_text((398, 300), "9.999,99", fontsize=8)

    if password:
        doc.save(
            str(path),
            encryption=fitz.PDF_ENCRYPT_AES_256,
            user_pw=password,
            owner_pw=password + "_owner",
        )
    else:
        doc.save(str(path))
    doc.close()
    return path


def _build_asaas_pdf(path: Path) -> Path:
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((40, 42), "Asaas Gestão Financeira Instituição de Pagamento S.A.", fontsize=10)
    p1.insert_text((40, 58), "CNPJ: 19.540.550/0001-21   Agência: 0001   Conta: 5464886-0", fontsize=9)
    p1.insert_text((40, 74), "Período: 01/06/2026 a 30/06/2026", fontsize=9)
    p1.insert_text((40, 92), "Saldo inicial: R$ 9,29   Saldo final: R$ 90,39", fontsize=9)

    p1.insert_text((40, 122), "Data", fontsize=8.5)
    p1.insert_text((130, 122), "Movimentações", fontsize=8.5)
    p1.insert_text((470, 122), "Valor", fontsize=8.5)

    # Lançamento 1: descrição em 2 linhas com data e valor centralizados
    p1.insert_text((40, 152), "03/06/2026", fontsize=8.5)
    p1.insert_text((130, 146), "Cobrança recebida - fatura nr. 795241058", fontsize=8.5)
    p1.insert_text((130, 158), "Joelson Souza Castor do Nascimento", fontsize=8.5)
    p1.insert_text((470, 152), "R$ 1.351,31", fontsize=8.5)

    # Lançamento 2: débito alto com milhar e sinal negativo
    p1.insert_text((40, 188), "10/06/2026", fontsize=8.5)
    p1.insert_text((130, 182), "Transação via Pix para fornecedor", fontsize=8.5)
    p1.insert_text((130, 194), "BTING EMPREENDIMENTO LTDA", fontsize=8.5)
    p1.insert_text((470, 188), "R$ -1.270,21", fontsize=8.5)

    doc.save(str(path))
    doc.close()
    return path


def _build_nubank_pdf(path: Path) -> Path:
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((320, 58), "EMPRESA CLIENTE LTDA", fontsize=9)
    p1.insert_text((320, 72), "CNPJ 40.838.072/0001-27  Agência 0001  Conta 909693781-3", fontsize=8.5)
    p1.insert_text((57, 130), "01 DE JUNHO DE 2026 a 30 DE JUNHO DE 2026", fontsize=9)
    p1.insert_text((469, 130), "VALORES EM R$", fontsize=8.5)

    p1.insert_text((317, 160), "Saldo inicial", fontsize=8.5)
    p1.insert_text((505, 160), "14,85", fontsize=8.5)
    p1.insert_text((317, 180), "Total de entradas", fontsize=8.5)
    p1.insert_text((495, 180), "+1.500,00", fontsize=8.5)
    p1.insert_text((317, 200), "Total de saídas", fontsize=8.5)
    p1.insert_text((495, 200), "-1.386,95", fontsize=8.5)
    p1.insert_text((317, 220), "Saldo final do período", fontsize=8.5)
    p1.insert_text((505, 220), "127,90", fontsize=8.5)

    p1.insert_text((57, 260), "Movimentações", fontsize=10)
    p1.insert_text((58, 290), "03 JUN 2026", fontsize=8.5)
    p1.insert_text((120, 290), "Total de entradas", fontsize=8.5)
    p1.insert_text((495, 290), "+ 1.500,00", fontsize=8.5)

    p1.insert_text((120, 312), "Transferência recebida pelo Pix CLIENTE X - BCO", fontsize=8.5)
    p1.insert_text((498, 312), "1.500,00", fontsize=8.5)
    p1.insert_text((260, 330), "SANTANDER (0033) Agência: 80 Conta: 1087012-5", fontsize=8.5)

    p1.insert_text((120, 360), "Total de saídas", fontsize=8.5)
    p1.insert_text((495, 360), "- 1.386,95", fontsize=8.5)

    p1.insert_text((120, 382), "Transferência enviada pelo Pix FORNECEDOR - 46.323.953/0001-", fontsize=8.5)
    p1.insert_text((498, 382), "1.386,95", fontsize=8.5)

    # Página 2 com continuação cross-page + Saldo do dia + rodapé institucional Nu Pagamentos
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((57, 120), "01 DE JUNHO DE 2026 a 30 DE JUNHO DE 2026", fontsize=9)
    p2.insert_text((469, 120), "VALORES EM R$", fontsize=8.5)
    p2.insert_text((260, 155), "91 - ITAU UNIBANCO (0341) Agência: 7435", fontsize=8.5)
    p2.insert_text((260, 175), "Conta: 99718-9", fontsize=8.5)
    p2.insert_text((120, 205), "Saldo do dia", fontsize=8.5)
    p2.insert_text((505, 205), "127,90", fontsize=8.5)
    p2.insert_text((57, 700), "Nu Pagamentos S.A. - Instituição de Pagamento CNPJ: 18.236.120/0001-58", fontsize=8)

    doc.save(str(path))
    doc.close()
    return path


def _build_scanned_pdf(path: Path) -> Path:
    img_path = path.with_suffix(".png")
    img = Image.new("RGB", (400, 300), color=(255, 255, 255))
    img.save(str(img_path))
    doc = fitz.open()
    page = doc.new_page(width=400, height=300)
    page.insert_image(fitz.Rect(0, 0, 400, 300), filename=str(img_path))
    doc.save(str(path))
    doc.close()
    img_path.unlink(missing_ok=True)
    return path


# ---------------------------------------------------------------------------
# Testes Unitários: Modelos, Moeda, Data, Higienização e SGML/XML OFX
# ---------------------------------------------------------------------------


def test_amount_date_and_memo_utilities():
    assert parse_br_amount("R$ 1.351,31") == Decimal("1351.31")
    assert parse_br_amount("R$ -3.200,00") == Decimal("-3200.00")
    assert parse_br_amount("1.700,00-") == Decimal("-1700.00")
    assert parse_br_amount("(250,50)") == Decimal("-250.50")
    assert parse_br_amount("431,93 D") == Decimal("-431.93")
    assert parse_br_amount("-1700.00") == Decimal("-1700.00")

    assert parse_br_date("03/06/2026") == dt.date(2026, 6, 3)
    assert parse_br_date("03 JUN 2026") == dt.date(2026, 6, 3)
    assert parse_br_date("20260630120000[-3:BRT]") == dt.date(2026, 6, 30)
    assert parse_br_date("15/06", default_year=2026) == dt.date(2026, 6, 15)

    clean = sanitize_ofx_memo("Pix <Cliente & Cia> • João\nLinha 2")
    assert "<" not in clean and ">" not in clean and "&" not in clean
    assert "\n" not in clean and "João" in clean


def test_ofx_sgml_writer_and_universal_reader(tmp_path: Path):
    stmt = OFXStatement(
        bank_id="341",
        bank_name="Itaú Unibanco S.A.",
        branch_id="8552",
        acct_id="99840-6",
        dt_start=dt.date(2026, 6, 1),
        dt_end=dt.date(2026, 6, 30),
        closing_balance=Decimal("175.29"),
        transactions=[
            OFXTransaction(date=dt.date(2026, 6, 1), amount=Decimal("1800.00"), memo="PIX RECEBIDO A & B"),
            OFXTransaction(date=dt.date(2026, 6, 1), amount=Decimal("-300.00"), memo="PIX ENVIADO <TESTE>"),
        ],
    )
    out_ofx = tmp_path / "saida_dominio.ofx"
    write_ofx_file(stmt, str(out_ofx))

    raw = out_ofx.read_bytes().decode("cp1252")
    assert "OFXHEADER:100" in raw
    assert "DATA:OFXSGML" in raw
    assert "VERSION:102" in raw
    assert "CHARSET:1252" in raw
    assert "<BANKID>341</BANKID>" in raw
    assert "<ACCTID>99840-6</ACCTID>" in raw
    assert "<FITID>2026060101</FITID>" in raw
    assert "<FITID>2026060102</FITID>" in raw
    assert "<TRNAMT>1800.00</TRNAMT>" in raw
    assert "<TRNAMT>-300.00</TRNAMT>" in raw
    assert "<BALAMT>175.29</BALAMT>" in raw

    parsed = parse_ofx_file(str(out_ofx))
    assert parsed.bank_id == "341"
    assert parsed.branch_id == "8552"
    assert parsed.acct_id == "99840-6"
    assert parsed.count == 2
    assert parsed.total_credits == Decimal("1800.00")
    assert parsed.total_debits == Decimal("300.00")
    assert parsed.closing_balance == Decimal("175.29")

    # Leitura também de OFX 2.x XML
    xml_ofx = """<?xml version="1.0" encoding="UTF-8"?>
    <?OFX OFXHEADER="200" VERSION="220" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>
    <OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>BRL</CURDEF>
    <BANKACCTFROM><BANKID>260</BANKID><ACCTID>909693781-3</ACCTID><ACCTTYPE>CHECKING</ACCTTYPE></BANKACCTFROM>
    <BANKTRANLIST><STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20260610</DTPOSTED><TRNAMT>-45.90</TRNAMT><FITID>2026061001</FITID><MEMO>BOLETO</MEMO></STMTTRN></BANKTRANLIST>
    </STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""
    parsed_xml = parse_ofx_text(xml_ofx)
    assert parsed_xml.bank_id == "260"
    assert parsed_xml.count == 1
    assert parsed_xml.transactions[0].amount == Decimal("-45.90")


# ---------------------------------------------------------------------------
# Testes dos Parsers Bancários Modulares + Validações de PDF Escaneado / Senha
# ---------------------------------------------------------------------------


def test_itau_consolidado_parser(tmp_path: Path):
    pdf = _build_itau_consolidado_pdf(tmp_path / "itau.pdf")
    stmt = DEFAULT_BANK_REGISTRY.parse_pdf(str(pdf))

    assert stmt.parser_id == "itau_consolidado"
    assert stmt.bank_id == "341"
    assert stmt.branch_id == "8552"
    assert stmt.acct_id == "99840-6"
    assert stmt.count == 3
    assert stmt.total_credits == Decimal("1800.00")
    assert stmt.total_debits == Decimal("350.00")
    assert stmt.closing_balance == Decimal("1451.00")
    # Garante que legenda lateral e seção 02. Investimentos não vazaram
    memos = " ".join(tx.memo for tx in stmt.transactions)
    assert "agendamento" not in memos.lower()
    assert "cdb" not in memos.lower()


def test_itau_periodo_6col_parser_and_cross_page_split(tmp_path: Path):
    pdf = tmp_path / "itau_periodo_10_2024.pdf"
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((34, 90), "MMW REPRESENTACOES LTDA CNPJ 26.043.192/0001-07", fontsize=8.5)
    p1.insert_text((436, 90), "Agência 0447  Conta 0016867-5", fontsize=8.5)
    p1.insert_text((34, 182), "Lançamentos do período: 01/10/2024 até 31/10/2024", fontsize=8.5)

    # Cabeçalho de 6 colunas
    p1.insert_text((35, 208), "Data", fontsize=8)
    p1.insert_text((91, 208), "Lançamentos", fontsize=8)
    p1.insert_text((227, 208), "Razão Social", fontsize=8)
    p1.insert_text((364, 208), "CNPJ/CPF", fontsize=8)
    p1.insert_text((472, 208), "Valor (R$)", fontsize=8)
    p1.insert_text((521, 208), "Saldo (R$)", fontsize=8)

    # Linhas em ordem reversa (como no Internet Banking Itaú) + divisores horizontais
    def _hline(pg, y):
        pg.draw_rect(fitz.Rect(34, y, 559, y + 0.7), color=None, fill=(0.8, 0.8, 0.8))

    _hline(p1, 216)
    p1.insert_text((35, 226), "30/10/2024", fontsize=8)
    p1.insert_text((91, 226), "SALDO TOTAL DISPONÍVEL DIA", fontsize=8)
    p1.insert_text((524, 226), "64.426,01", fontsize=8)
    _hline(p1, 232)

    p1.insert_text((35, 244), "30/10/2024", fontsize=8)
    p1.insert_text((91, 244), "BOLETO PAGO GCI CAIXA -", fontsize=8)
    p1.insert_text((227, 244), "GCI CAIXA - HABITACAO", fontsize=8)
    p1.insert_text((364, 244), "00.360.305/0001-04", fontsize=8)
    p1.insert_text((476, 244), "-1.000,00", fontsize=8)
    _hline(p1, 252)

    # Linha órfã no rodapé da pág. 1 (metade superior de descrição quebrada entre páginas)
    p1.insert_text((91, 790), "COMPRA NO DÉBITO RSHOP-", fontsize=8)

    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((35, 34), "15/10/2024", fontsize=8)
    p2.insert_text((91, 34), "POSTO KM 23-001008", fontsize=8)
    p2.insert_text((480, 34), "-26,93", fontsize=8)
    _hline(p2, 42)

    p2.insert_text((35, 56), "14/10/2024", fontsize=8)
    p2.insert_text((91, 56), "PIX RECEBIDO", fontsize=8)
    p2.insert_text((227, 56), "PANTERA ALIMENTOS LTDA.", fontsize=8)
    p2.insert_text((364, 56), "47.425.731/0001-42", fontsize=8)
    p2.insert_text((476, 56), "2.000,00", fontsize=8)
    _hline(p2, 64)

    p2.insert_text((35, 78), "30/09/2024", fontsize=8)
    p2.insert_text((91, 78), "SALDO ANTERIOR", fontsize=8)
    p2.insert_text((524, 78), "63.452,94", fontsize=8)
    _hline(p2, 86)

    p2.insert_text((35, 120), "aviso: Os saldos acima são baseados nas informações disponíveis", fontsize=7)
    p2.insert_text((35, 140), "Fale Conosco: www.itau.com.br/empresas", fontsize=7)
    doc.save(str(pdf))
    doc.close()

    stmt = DEFAULT_BANK_REGISTRY.parse_pdf(str(pdf))
    assert stmt.parser_id == "itau_periodo"
    assert stmt.bank_id == "341"
    assert stmt.branch_id == "0447"
    assert stmt.acct_id == "0016867-5"
    assert stmt.count == 3
    # Ordem cronológica ascendente
    assert stmt.transactions[0].date == dt.date(2024, 10, 14)
    assert stmt.transactions[1].date == dt.date(2024, 10, 15)
    assert stmt.transactions[2].date == dt.date(2024, 10, 30)
    # Continuação entre páginas preservada e sem "- -" duplicado
    assert "COMPRA NO DÉBITO RSHOP-POSTO KM 23-001008" == stmt.transactions[1].memo
    assert "- -" not in stmt.transactions[2].memo
    assert "GCI CAIXA - HABITACAO" in stmt.transactions[2].memo
    # Conferência exata de saldo (63.452,94 + 2.000,00 - 1.026,93 = 64.426,01)
    ok, _ = stmt.balance_reconciliation()
    assert ok is True


def test_asaas_parser(tmp_path: Path):
    pdf = _build_asaas_pdf(tmp_path / "asaas.pdf")
    stmt = DEFAULT_BANK_REGISTRY.parse_pdf(str(pdf))

    assert stmt.parser_id == "asaas"
    assert stmt.bank_id == "461"
    assert stmt.branch_id == "0001"
    assert stmt.acct_id == "5464886-0"
    assert stmt.count == 2
    assert stmt.total_credits == Decimal("1351.31")
    assert stmt.total_debits == Decimal("1270.21")
    ok, _ = stmt.balance_reconciliation()
    assert ok is True
    assert "Joelson" in stmt.transactions[0].memo
    assert "BTING" in stmt.transactions[1].memo


def test_nubank_parser_with_cross_page_continuation(tmp_path: Path):
    pdf = _build_nubank_pdf(tmp_path / "nubank.pdf")
    stmt = DEFAULT_BANK_REGISTRY.parse_pdf(str(pdf))

    assert stmt.parser_id == "nubank"
    assert stmt.bank_id == "260"
    assert stmt.branch_id == "0001"
    assert stmt.acct_id == "909693781-3"
    assert stmt.count == 2
    assert stmt.total_credits == Decimal("1500.00")
    assert stmt.total_debits == Decimal("1386.95")
    ok, _ = stmt.balance_reconciliation()
    assert ok is True
    assert "46.323.953/0001-91" in stmt.transactions[1].memo
    assert "Conta: 99718-9" in stmt.transactions[1].memo


def test_banco_inter_parser(tmp_path: Path):
    pdf = tmp_path / "inter_10_2026.pdf"
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((39, 76), "Maxxi Spring Industria E Comercio L", fontsize=9)
    p1.insert_text((39, 93), "CPF/CNPJ: 02.784.859/0001-64, Instituição: Banco Inter, Agência: 0001-9, Conta: 27638149-1", fontsize=8)
    p1.insert_text((39, 107), "Período: 01/10/2026 a 31/10/2026", fontsize=8)
    p1.insert_text((42, 197), "1 de Outubro de 2026 Saldo do dia: R$ 109,95", fontsize=8)
    p1.insert_text((435, 197), "Valor", fontsize=8)
    p1.insert_text((479, 197), "Saldo por transação", fontsize=8)

    p1.insert_text((44, 224), 'Pix enviado: "Cp :60701190-Maxxi Spring"', fontsize=8)
    p1.insert_text((411, 224), "-R$ 5.600,00", fontsize=8)
    p1.insert_text((518, 224), "R$ 109,95", fontsize=8)

    p1.insert_text((42, 253), "5 de Outubro de 2026 Saldo do dia: R$ 2.109,95", fontsize=8)
    p1.insert_text((44, 278), 'Pix recebido: "Cp :60701190-MAXXI SPRING"', fontsize=8)
    p1.insert_text((413, 278), "R$ 2.000,00", fontsize=8)
    p1.insert_text((518, 278), "R$ 2.109,95", fontsize=8)

    p1.insert_text((38, 782), "Fale com a gente", fontsize=8)
    p1.insert_text((38, 795), "SAC: 0800 940 9999 (opção 09) Ouvidoria: 0800 940 7772", fontsize=7.5)
    doc.save(str(pdf))
    doc.close()

    stmt = DEFAULT_BANK_REGISTRY.parse_pdf(str(pdf))
    assert stmt.parser_id == "banco_inter"
    assert stmt.bank_id == "077"
    assert stmt.branch_id == "0001-9"
    assert stmt.acct_id == "27638149-1"
    assert stmt.dt_start == dt.date(2026, 10, 1)
    assert stmt.dt_end == dt.date(2026, 10, 31)
    assert stmt.count == 2
    assert stmt.total_debits == Decimal("5600.00")
    assert stmt.total_credits == Decimal("2000.00")
    assert stmt.opening_balance == Decimal("5709.95")
    assert stmt.closing_balance == Decimal("2109.95")
    ok, _ = stmt.balance_reconciliation()
    assert ok is True


def test_scanned_and_password_protected_pdf_validation(tmp_path: Path):
    scanned = _build_scanned_pdf(tmp_path / "escaneado.pdf")
    with pytest.raises(PDFScannedError):
        DEFAULT_BANK_REGISTRY.parse_pdf(str(scanned))

    locked = _build_itau_consolidado_pdf(tmp_path / "protegido.pdf", password="1234")
    with pytest.raises(PDFParseError, match="senha"):
        DEFAULT_BANK_REGISTRY.parse_pdf(str(locked))
    with pytest.raises(PDFParseError, match="incorreta"):
        DEFAULT_BANK_REGISTRY.parse_pdf(str(locked), password="errada")

    unlocked_stmt = DEFAULT_BANK_REGISTRY.parse_pdf(str(locked), password="1234")
    assert unlocked_stmt.count == 3


# ---------------------------------------------------------------------------
# Testes de Conversão Bidirecional Excel / CSV <-> OFX
# ---------------------------------------------------------------------------


def test_excel_csv_roundtrip_to_ofx(tmp_path: Path):
    pdf = _build_asaas_pdf(tmp_path / "asaas_src.pdf")
    stmt = DEFAULT_BANK_REGISTRY.parse_pdf(str(pdf))

    xlsx_out = tmp_path / "extrato.xlsx"
    csv_out = tmp_path / "extrato.csv"
    export_statement_to_excel(stmt, str(xlsx_out))
    export_statement_to_csv(stmt, str(csv_out))

    assert xlsx_out.exists()
    assert csv_out.exists()

    # Confere abas do Excel gerado
    wb = openpyxl.load_workbook(str(xlsx_out))
    assert "Lancamentos" in wb.sheetnames
    assert "Resumo" in wb.sheetnames
    wb.close()

    # Reimporta CSV -> OFX com sugestão automática de colunas
    prev = read_tabular_preview(str(csv_out))
    sug = prev["suggested"]
    assert sug["date"] == 0
    assert sug["memo"] == 1
    assert sug["amount"] == 3

    re_stmt = import_statement_from_tabular(
        str(csv_out),
        col_date=sug["date"],
        col_memo=sug["memo"],
        col_amount=sug["amount"],
        col_type=sug["type"],
        bank_id="461",
        bank_name="ASAAS IP S.A.",
        acct_id="5464886-0",
    )
    assert re_stmt.count == 2
    assert re_stmt.total_credits == Decimal("1351.31")
    assert re_stmt.total_debits == Decimal("1270.21")

    # Testa também planilha Excel com colunas separadas Crédito e Débito
    split_xlsx = tmp_path / "split.xlsx"
    wb2 = openpyxl.Workbook()
    ws = wb2.active
    ws.append(["Data", "Histórico", "Crédito", "Débito"])
    ws.append(["05/06/2026", "Recebimento Pix", "500,00", ""])
    ws.append(["06/06/2026", "Pagamento Boleto", "", "125,40"])
    wb2.save(str(split_xlsx))

    prev2 = read_tabular_preview(str(split_xlsx))
    assert prev2["suggested"]["credit"] == 2
    assert prev2["suggested"]["debit"] == 3
    stmt_split = import_statement_from_tabular(
        str(split_xlsx),
        col_date=0,
        col_memo=1,
        col_credit=2,
        col_debit=3,
        bank_id="341",
    )
    assert stmt_split.count == 2
    assert stmt_split.total_credits == Decimal("500.00")
    assert stmt_split.total_debits == Decimal("125.40")
    ofx_txt = statement_to_ofx_text(stmt_split)
    assert "<TRNAMT>500.00</TRNAMT>" in ofx_txt
    assert "<TRNAMT>-125.40</TRNAMT>" in ofx_txt


def test_standardize_ofx_memo_and_merge_multi_month_statements(tmp_path: Path):
    """Valida padronização em massa de MEMO (Domínio Sistemas) e unificação cronológica de múltiplos meses em 1 OFX."""
    assert (
        standardize_ofx_memo("Pix enviado - João & Cia <Ltda>", uppercase=True, strip_accents=True, remove_redundant_prefixes=False)
        == "PIX ENVIADO - JOAO E CIA LTDA"
    )
    assert (
        standardize_ofx_memo("Pix enviado - João & Cia", uppercase=True, strip_accents=True, remove_redundant_prefixes=True)
        == "JOAO E CIA"
    )
    assert (
        standardize_ofx_memo("Pagamento de boleto: Energia Elétrica", uppercase=True, strip_accents=True, remove_redundant_prefixes=True)
        == "ENERGIA ELETRICA"
    )

    jan = OFXStatement(
        bank_id="341",
        bank_name="Itaú Unibanco S.A.",
        branch_id="0447",
        acct_id="0016867-5",
        dt_start=dt.date(2026, 1, 1),
        dt_end=dt.date(2026, 1, 31),
        opening_balance=Decimal("1000.00"),
        closing_balance=Decimal("1500.00"),
        transactions=[
            OFXTransaction(date=dt.date(2026, 1, 10), amount=Decimal("800.00"), memo="CLIENTE JAN"),
            OFXTransaction(date=dt.date(2026, 1, 20), amount=Decimal("-300.00"), memo="FORNECEDOR JAN"),
        ],
    )
    fev = OFXStatement(
        bank_id="341",
        bank_name="Itaú Unibanco S.A.",
        branch_id="0447",
        acct_id="0016867-5",
        dt_start=dt.date(2026, 2, 1),
        dt_end=dt.date(2026, 2, 28),
        opening_balance=Decimal("1500.00"),
        closing_balance=Decimal("1250.00"),
        transactions=[
            OFXTransaction(date=dt.date(2026, 2, 5), amount=Decimal("-250.00"), memo="ALUGUEL FEV"),
        ],
    )
    mar = OFXStatement(
        bank_id="341",
        bank_name="Itaú Unibanco S.A.",
        branch_id="0447",
        acct_id="0016867-5",
        dt_start=dt.date(2026, 3, 1),
        dt_end=dt.date(2026, 3, 31),
        opening_balance=Decimal("1250.00"),
        closing_balance=Decimal("2250.00"),
        transactions=[
            OFXTransaction(date=dt.date(2026, 3, 12), amount=Decimal("1000.00"), memo="RECEITA MAR"),
        ],
    )

    # Passa fora de ordem para confirmar ordenação cronológica automática
    merged = merge_ofx_statements([mar, jan, fev])
    assert merged.count == 4
    assert merged.dt_start == dt.date(2026, 1, 1)
    assert merged.dt_end == dt.date(2026, 3, 31)
    assert merged.opening_balance == Decimal("1000.00")
    assert merged.closing_balance == Decimal("2250.00")
    assert [t.date for t in merged.transactions] == [
        dt.date(2026, 1, 10),
        dt.date(2026, 1, 20),
        dt.date(2026, 2, 5),
        dt.date(2026, 3, 12),
    ]
    # Conferência de saldo consolidado bate com 100% de exatidão!
    ok, _ = merged.balance_reconciliation()
    assert ok is True
    # FITIDs únicos garantidos
    fitids = [t.fitid for t in merged.transactions]
    assert len(set(fitids)) == 4

    out_file = tmp_path / "anual_consolidado.ofx"
    write_ofx_file(merged, str(out_file))
    reloaded = parse_ofx_file(str(out_file))
    assert reloaded.count == 4
    assert reloaded.total_credits == Decimal("1800.00")
    assert reloaded.total_debits == Decimal("550.00")
    assert reloaded.closing_balance == Decimal("2250.00")


def test_ofx_duplicate_detection_and_memo_replacement_rules():
    """Valida detecção de lançamentos duplicados e regras personalizadas De -> Para no módulo OFX."""
    txs = [
        OFXTransaction(date=dt.date(2026, 6, 5), amount=Decimal("-250.00"), memo="PAGAMENTO ENERGIA ELÉTRICA"),
        OFXTransaction(date=dt.date(2026, 6, 5), amount=Decimal("-250.00"), memo="Pagamento Energia Eletrica"),
        OFXTransaction(date=dt.date(2026, 6, 5), amount=Decimal("250.00"), memo="PAGAMENTO ENERGIA ELETRICA"),  # sinal oposto: não é duplicata
        OFXTransaction(date=dt.date(2026, 6, 6), amount=Decimal("-250.00"), memo="PAGAMENTO ENERGIA ELETRICA"),  # outra data: não é duplicata
    ]
    dup = find_duplicate_transactions(txs)
    assert dup["duplicate_indices"] == [1]
    assert dup["groups"] == [[0, 1]]

    rules = [
        {"find": "PIX TRANSF", "replace": "PIX", "regex": False},
        {"find": r"\bPAGAMENTO\b", "replace": "PGTO", "regex": True},
    ]
    assert apply_memo_replacement_rules("pix transf cliente joao", rules) == "PIX cliente joao"
    assert apply_memo_replacement_rules("Pagamento Boleto Luz", rules) == "PGTO Boleto Luz"


def test_wise_usd_statement_parser(tmp_path: Path):
    """Valida detecção automática, colunas Entrada/Saída/Saldo, sublinhas de data/TRANSFER e ordem cronológica no extrato Wise."""
    pdf = tmp_path / "wise_usd_10_2026.pdf"
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((42, 78), "Wise Payments Ltd.", fontsize=10)
    p1.insert_text((42, 94), "1st Floor, Worship Square, 65 Clifton Street, London", fontsize=8.5)
    p1.insert_text((42, 175), "Extrato em USD", fontsize=14)
    p1.insert_text((42, 202), "1 de outubro de 2026 [GMT-03:00] - 31 de outubro de 2026 [GMT-03:00]", fontsize=9)
    p1.insert_text((44, 258), "Titular da Conta", fontsize=8.5)
    p1.insert_text((303, 258), "Número da conta", fontsize=8.5)
    p1.insert_text((431, 258), "Routing number", fontsize=8.5)
    p1.insert_text((44, 274), "30.300.049 MATHEUS ROCHA PESSOA", fontsize=8.5)
    p1.insert_text((303, 274), "649509518710739", fontsize=8.5)
    p1.insert_text((431, 274), "084009519", fontsize=8.5)
    p1.insert_text((431, 294), "Swift/BIC", fontsize=8.5)
    p1.insert_text((431, 310), "TRWIUS35XXX", fontsize=8.5)
    p1.insert_text((44, 376), "USD em 31 de outubro de 2026 [GMT-03:00]", fontsize=10)
    p1.insert_text((508, 376), "0,00 USD", fontsize=10)

    p1.insert_text((42, 402), "Descrição", fontsize=8)
    p1.insert_text((391, 402), "Entrada", fontsize=8)
    p1.insert_text((467, 402), "Saída", fontsize=8)
    p1.insert_text((536, 402), "Valor", fontsize=8)

    p1.insert_text((42, 425), "Enviou dinheiro para MATHEUS ROCHA PESSOA", fontsize=8.5)
    p1.insert_text((452, 425), "-1.540,00", fontsize=8.5)
    p1.insert_text((538, 425), "0,00", fontsize=8.5)
    p1.insert_text((42, 439), "30 de outubro de 2026 | Transação: TRANSFER-2464348399", fontsize=8)

    p1.insert_text((42, 456), 'Recebeu dinheiro de SABINA-TEODORA SARBU com a referência ""', fontsize=8.5)
    p1.insert_text((388, 456), "1.540,00", fontsize=8.5)
    p1.insert_text((524, 456), "1.540,00", fontsize=8.5)
    p1.insert_text((42, 470), "30 de outubro de 2026 | Transação: TRANSFER-2464235482", fontsize=8)

    p1.insert_text((42, 487), "Enviou dinheiro para MATHEUS ROCHA PESSOA", fontsize=8.5)
    p1.insert_text((452, 487), "-1.500,00", fontsize=8.5)
    p1.insert_text((538, 487), "0,00", fontsize=8.5)
    p1.insert_text((42, 501), "16 de outubro de 2026 | Transação: TRANSFER-2437042397", fontsize=8)

    p1.insert_text((42, 518), 'Recebeu dinheiro de PAYONEER 7362 com a referência "028000084863922"', fontsize=8.5)
    p1.insert_text((388, 518), "1.500,00", fontsize=8.5)
    p1.insert_text((524, 518), "1.500,00", fontsize=8.5)
    p1.insert_text((42, 532), "16 de outubro de 2026 | Transação: TRANSFER-2436570997 | Referência: 028000084863922", fontsize=8)

    p1.insert_text((44, 572), "A Wise Payments Limited, nome fantasia Wise, é uma Instituição de Dinheiro Eletrônico...", fontsize=7.5)
    p1.insert_text((45, 610), "Precisa de ajuda? Visite wise.com/help", fontsize=7.5)
    doc.save(str(pdf))
    doc.close()

    stmt = DEFAULT_BANK_REGISTRY.parse_pdf(str(pdf))
    assert stmt.parser_id == "wise"
    assert stmt.bank_id == "084009519"
    assert stmt.branch_id == "TRWIUS35XXX"
    assert stmt.acct_id == "649509518710739"
    assert stmt.currency == "USD"
    assert stmt.dt_start == dt.date(2026, 10, 1)
    assert stmt.dt_end == dt.date(2026, 10, 31)
    assert stmt.count == 4
    assert stmt.total_credits == Decimal("3040.00")
    assert stmt.total_debits == Decimal("3040.00")
    assert stmt.opening_balance == Decimal("0.00")
    assert stmt.closing_balance == Decimal("0.00")
    ok, msg = stmt.balance_reconciliation()
    assert ok is True and "USD" in msg
    # Ordem cronológica ascendente
    assert [t.date for t in stmt.transactions] == [
        dt.date(2026, 10, 16),
        dt.date(2026, 10, 16),
        dt.date(2026, 10, 30),
        dt.date(2026, 10, 30),
    ]
    assert "PAYONEER 7362" in stmt.transactions[0].memo
    assert "TRANSFER-2436570997" in stmt.transactions[0].memo
    assert '""' not in stmt.transactions[2].memo

    ofx_txt = statement_to_ofx_text(stmt)
    assert "<CURDEF>USD</CURDEF>" in ofx_txt
    assert "<BANKID>084009519</BANKID>" in ofx_txt
    assert "<ACCTID>649509518710739</ACCTID>" in ofx_txt

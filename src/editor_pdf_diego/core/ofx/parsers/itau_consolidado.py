"""Parser dedicado para Extrato Mensal Consolidado — Itaú Empresas (BANKID 341)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
import re

import fitz  # PyMuPDF

from editor_pdf_diego.core.ofx.models import (
    MONTHS_PT,
    OFXStatement,
    OFXTransaction,
    parse_br_amount,
    parse_br_date,
)
from editor_pdf_diego.core.ofx.parsers.base import BaseBankParser, extract_visual_rows

_BR_AMOUNT_RE = re.compile(r"\b\d{1,3}(?:\.\d{3})*,\d{2}-?")
_DM_DATE_RE = re.compile(r"^(\d{2}/\d{2})(?:/\d{2,4})?$")

_STOP_SECTION_MARKERS = (
    "saldo em c/c",
    "saldo final",
    "totalizador de aplicações",
    "totalizador de aplicacoes",
    "aplicações automáticas",
    "aplicacoes automaticas",
    "02. investimentos",
    "notas explicativas",
    "débitos automáticos efetuados",
    "debitos automaticos efetuados",
)

_SKIP_DESC_PATTERNS = (
    "saldo anterior",
    "saldo aplic aut",
    "saldo em c/c",
    "saldo final",
    "saldo dispon",
    "s a l d o",
)


class ItauConsolidadoParser(BaseBankParser):
    """Lê o Extrato Mensal Consolidado do Itaú Empresas (Conta Corrente | Movimentação)."""

    parser_id = "itau_consolidado"
    display_name = "Itaú Empresas — Extrato Consolidado (341)"
    bank_id = "341"
    bank_name = "Itaú Unibanco S.A."

    def detect_score(self, full_text: str, page_texts: list[str]) -> float:
        low = full_text.lower()
        # Evita falso positivo no layout novo de Internet Banking (Extrato por Período / 6 colunas)
        if ("lançamentos do período" in low or "lancamentos do periodo" in low) and (
            "razão social" in low or "razao social" in low
        ):
            return 0.0
        structural = 0.0
        if "extrato mensal" in low:
            structural += 0.30
        if "conta corrente" in low and ("movimentação" in low or "movimentacao" in low):
            structural += 0.25
        if re.search(r"\bag\s+\d{4}\s+cc\s+[\d-]+", low):
            structural += 0.20
        if "entradas r$" in low and ("saídas r$" in low or "saidas r$" in low):
            structural += 0.25
        if structural <= 0.0:
            return 0.0
        brand = 0.25 if ("itau.com.br" in low or "itaú" in low or "itau privilege" in low) else 0.0
        return min(1.0, structural + brand)

    def parse(self, doc: fitz.Document, full_text: str, source_file: str) -> OFXStatement:
        branch_id = ""
        acct_id = ""
        m_agcc = re.search(r"\bag\s+(\d+)\s+cc\s+([\d-]+)", full_text, flags=re.IGNORECASE)
        if m_agcc:
            branch_id = m_agcc.group(1).strip()
            acct_id = m_agcc.group(2).strip()
        else:
            m_ag = re.search(r"(?:Minha\s+)?ag[eê]ncia:?\s+(\d+)", full_text, flags=re.IGNORECASE)
            m_cc = re.search(r"(?:Minha\s+)?conta:?\s+([\d-]+)", full_text, flags=re.IGNORECASE)
            if m_ag:
                branch_id = m_ag.group(1).strip()
            if m_cc:
                acct_id = m_cc.group(1).strip()

        # Mês/ano de referência do cabeçalho (ex.: "jun 2026")
        ref_year = dt.date.today().year
        ref_month = dt.date.today().month
        m_period = re.search(
            r"\b(jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)\s+(\d{4})\b",
            full_text,
            flags=re.IGNORECASE,
        )
        if m_period:
            ref_month = MONTHS_PT.get(m_period.group(1).upper(), ref_month)
            ref_year = int(m_period.group(2))

        # Saldos informados no extrato (se presentes)
        opening_bal: Decimal | None = None
        closing_bal: Decimal | None = None
        m_cc_bal = re.search(r"Saldo\s+em\s+C/C\s+([\d.,-]+)", full_text, flags=re.IGNORECASE)
        m_final_bal = re.search(r"Saldo\s+final\s+([\d.,-]+)", full_text, flags=re.IGNORECASE)
        if m_final_bal:
            closing_bal = parse_br_amount(m_final_bal.group(1))
        elif m_cc_bal:
            closing_bal = parse_br_amount(m_cc_bal.group(1))

        m_prev = re.search(r"Saldo\s+anterior\s+([\d.,-]+)", full_text, flags=re.IGNORECASE)
        if m_prev:
            opening_bal = parse_br_amount(m_prev.group(1))

        stmt = OFXStatement(
            bank_id=self.bank_id,
            bank_name=self.bank_name,
            branch_id=branch_id,
            acct_id=acct_id,
            closing_balance=closing_bal if closing_bal is not None else Decimal("0.00"),
            source_file=source_file,
        )

        # Limites horizontais padrão das colunas (atualizados dinamicamente pelo cabeçalho de cada página)
        col_data_min = 140.0
        col_desc_min = 195.0
        col_ent_min = 345.0
        col_sai_min = 415.0
        col_sal_min = 485.0

        in_mov_section = False
        done = False
        current_date: dt.date | None = None

        for page in doc:
            if done:
                break
            rows = extract_visual_rows(page, y_tolerance=3.0)
            for row in rows:
                low_full = row.text.lower()

                # Detecta início da seção "Conta Corrente | Movimentação"
                if not in_mov_section:
                    if ("conta corrente" in low_full and ("movimentação" in low_full or "movimentacao" in low_full)):
                        in_mov_section = True
                        continue
                    if "data" in low_full and ("descrição" in low_full or "descricao" in low_full) and "entradas" in low_full:
                        in_mov_section = True
                        # Cai para recalibrar colunas abaixo
                    else:
                        continue

                # Recalibra coordenadas X das colunas ao ler a linha de cabeçalho "data descrição entradas R$ saídas R$ saldo R$"
                if "data" in low_full and ("descrição" in low_full or "descricao" in low_full) and "entradas" in low_full:
                    x_data = x_desc = x_ent = x_sai = x_sal = None
                    for w in row.words:
                        wl = w.text.lower()
                        if wl == "data" and x_data is None:
                            x_data = w.x0
                        elif wl in ("descrição", "descricao") and x_desc is None:
                            x_desc = w.x0
                        elif wl == "entradas" and x_ent is None:
                            x_ent = w.x0
                        elif wl in ("saídas", "saidas") and x_sai is None:
                            x_sai = w.x0
                        elif wl == "saldo" and x_sal is None:
                            x_sal = w.x0
                    if x_data is not None and x_desc is not None and x_ent is not None and x_sai is not None:
                        col_data_min = max(0.0, x_data - 8.0)
                        col_desc_min = max(x_data + 24.0, x_desc - 6.0)
                        col_ent_min = x_ent - 14.0
                        col_sai_min = (x_ent + x_sai) * 0.5 + 14.0
                        if x_sal is not None:
                            col_sal_min = (x_sai + x_sal) * 0.5 + 14.0
                        else:
                            col_sal_min = x_sai + 65.0
                    continue

                # Ignora cabeçalho/rodapé repetido de página
                if (
                    "extrato mensal" in low_full
                    or "(créditos)" in low_full
                    or "(creditos)" in low_full
                    or "este material está disponível" in low_full
                    or "este material esta disponivel" in low_full
                    or re.search(r"\b\d{6}\s+b\d{3}a\b", low_full)
                ):
                    continue

                # Apenas considera o texto à direita do início da coluna Data (descarta legenda da margem esquerda na pág. 1!)
                table_text = row.text_in_x_range(col_data_min, row.page_width + 10.0)
                if not table_text:
                    continue
                low_tbl = table_text.lower()

                # Fim da seção de Movimentação de Conta Corrente
                if any(marker in low_tbl for marker in _STOP_SECTION_MARKERS):
                    done = True
                    break

                # 1) Coluna Data
                date_txt = row.text_in_x_range(col_data_min, col_desc_min)
                if date_txt:
                    m_d = _DM_DATE_RE.match(date_txt.split()[0])
                    if m_d:
                        parsed_d = parse_br_date(m_d.group(0), default_year=ref_year)
                        if parsed_d is not None:
                            # Ajuste se houver data de dezembro em extrato de janeiro
                            if parsed_d.month == 12 and ref_month == 1:
                                parsed_d = parsed_d.replace(year=ref_year - 1)
                            current_date = parsed_d

                # 2) Coluna Descrição
                desc_txt = row.text_in_x_range(col_desc_min, col_ent_min).strip()
                if not desc_txt:
                    continue
                desc_low = desc_txt.lower()
                if any(skip in desc_low for skip in _SKIP_DESC_PATTERNS):
                    continue

                # 3) Colunas Entradas (créditos) e Saídas (débitos) — Saldo R$ (>= col_sal_min) é ignorado!
                ent_txt = row.text_in_x_range(col_ent_min, col_sai_min)
                sai_txt = row.text_in_x_range(col_sai_min, col_sal_min)

                amt: Decimal | None = None
                trntype = ""

                m_sai = _BR_AMOUNT_RE.search(sai_txt)
                m_ent = _BR_AMOUNT_RE.search(ent_txt)

                if m_sai:
                    val = parse_br_amount(m_sai.group(0))
                    if val is not None and val != 0:
                        amt = -abs(val)
                        trntype = "DEBIT"
                elif m_ent:
                    raw_tok = m_ent.group(0)
                    val = parse_br_amount(raw_tok)
                    if val is not None and val != 0:
                        if raw_tok.endswith("-"):
                            amt = -abs(val)
                            trntype = "DEBIT"
                        else:
                            amt = abs(val)
                            trntype = "CREDIT"

                if amt is None or current_date is None:
                    continue

                stmt.transactions.append(
                    OFXTransaction(
                        date=current_date,
                        amount=amt,
                        memo=desc_txt,
                        trntype=trntype,
                    )
                )

        if stmt.transactions:
            stmt.dt_start = min(tx.date for tx in stmt.transactions)
            stmt.dt_end = max(tx.date for tx in stmt.transactions)
        else:
            stmt.dt_start = dt.date(ref_year, ref_month, 1)

        return stmt

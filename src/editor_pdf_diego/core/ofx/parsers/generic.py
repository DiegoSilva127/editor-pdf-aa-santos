"""Parser genérico tabular (fallback) para extratos bancários em PDF de outros bancos."""

from __future__ import annotations

import datetime as dt
import re

import fitz  # PyMuPDF

from editor_pdf_diego.core.ofx.models import (
    OFXStatement,
    OFXTransaction,
    parse_br_amount,
    parse_br_date,
)
from editor_pdf_diego.core.ofx.parsers.base import BaseBankParser, extract_visual_rows

_LINE_DATE_RE = re.compile(
    r"^(\d{2}/\d{2}/\d{2,4}|\d{2}/\d{2}|\d{2}\s+(?:JAN|FEV|MAR|ABR|MAI|JUN|JUL|AGO|SET|OUT|NOV|DEZ)\s+\d{4})\b",
    flags=re.IGNORECASE,
)
_AMT_RE = re.compile(r"(?:R\$\s*)?([+-]?\s*\d{1,3}(?:\.\d{3})*,\d{2}\s*(?:[-+DC])?)", flags=re.IGNORECASE)

_BALANCE_WORDS = ("saldo anterior", "saldo final", "saldo do dia", "saldo atual", "saldo em", "total de entradas", "total de saídas", "total de saidas")
_KNOWN_BANKS: list[tuple[str, str, str]] = [
    ("bradesco", "237", "Banco Bradesco S.A."),
    ("banco do brasil", "001", "Banco do Brasil S.A."),
    ("santander", "033", "Banco Santander (Brasil) S.A."),
    ("caixa econ", "104", "Caixa Econômica Federal"),
    ("banco inter", "077", "Banco Inter S.A."),
    ("sicoob", "756", "Sicoob"),
    ("sicredi", "748", "Sicredi"),
    ("btg pactual", "208", "Banco BTG Pactual S.A."),
    ("pagseguro", "290", "PagSeguro Internet IP S.A."),
    ("pagbank", "290", "PagBank / PagSeguro"),
    ("cora", "403", "Cora SCD S.A."),
    ("stone", "197", "Stone Pagamentos S.A."),
    ("mercado pago", "323", "Mercado Pago IP Ltda."),
    ("picpay", "380", "PicPay Serviços S.A."),
    ("c6 bank", "336", "Banco C6 S.A."),
    ("safra", "422", "Banco Safra S.A."),
]


class GenericStatementParser(BaseBankParser):
    """Heurística tabular para extratos pesquisáveis de outros bancos brasileiros."""

    parser_id = "generic"
    display_name = "Genérico / Outro Banco (Auto)"
    bank_id = "000"
    bank_name = "Banco"

    def detect_score(self, full_text: str, page_texts: list[str]) -> float:
        # Sempre disponível como fallback de baixa prioridade (0.15)
        return 0.15

    def parse(self, doc: fitz.Document, full_text: str, source_file: str) -> OFXStatement:
        low = full_text.lower()
        bank_id = "000"
        bank_name = "Banco"
        for kw, code, label in _KNOWN_BANKS:
            if kw in low:
                bank_id, bank_name = code, label
                break

        branch_id = ""
        acct_id = ""
        m_ag = re.search(r"Ag[eê]ncia[:\s]+(\d+)", full_text, flags=re.IGNORECASE)
        if m_ag:
            branch_id = m_ag.group(1)
        m_cc = re.search(r"Conta[:\s]+([\d-]+)", full_text, flags=re.IGNORECASE)
        if m_cc:
            acct_id = m_cc.group(1)

        m_yr = re.search(r"\b(20\d{2})\b", full_text)
        default_year = int(m_yr.group(1)) if m_yr else dt.date.today().year

        stmt = OFXStatement(
            bank_id=bank_id,
            bank_name=bank_name,
            branch_id=branch_id,
            acct_id=acct_id,
            source_file=source_file,
        )

        for page in doc:
            for row in extract_visual_rows(page, y_tolerance=3.2):
                line = row.text.strip()
                if not line:
                    continue
                low_line = line.lower()
                if any(bw in low_line for bw in _BALANCE_WORDS):
                    continue

                m_d = _LINE_DATE_RE.match(line)
                if not m_d:
                    continue
                tx_date = parse_br_date(m_d.group(1), default_year=default_year)
                if tx_date is None:
                    continue

                rest = line[m_d.end() :].strip()
                matches = list(_AMT_RE.finditer(rest))
                if not matches:
                    continue

                # Se houver 2+ valores no fim (ex.: Valor + Saldo), usa o penúltimo como valor da transação
                chosen_m = matches[-2] if len(matches) >= 2 else matches[-1]
                amt = parse_br_amount(chosen_m.group(1))
                if amt is None or amt == 0:
                    continue

                memo = rest[: chosen_m.start()].strip()
                if not memo:
                    memo = "LANCAMENTO"

                stmt.transactions.append(
                    OFXTransaction(
                        date=tx_date,
                        amount=amt,
                        memo=memo,
                    )
                )

        if stmt.transactions:
            stmt.dt_start = min(tx.date for tx in stmt.transactions)
            stmt.dt_end = max(tx.date for tx in stmt.transactions)
        return stmt

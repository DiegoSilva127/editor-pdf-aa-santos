"""Parser dedicado para Extrato Bancário — Banco Inter (BANKID 077)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
import re

import fitz  # PyMuPDF

from editor_pdf_diego.core.ofx.models import (
    OFXStatement,
    OFXTransaction,
    parse_br_amount,
    parse_br_date,
    sanitize_ofx_memo,
)
from editor_pdf_diego.core.ofx.parsers.base import BaseBankParser, extract_visual_rows

_INTER_DATE_RE = re.compile(
    r"^(\d{1,2}\s+de\s+[A-Za-zÀ-ÿ]+\s+de\s+\d{4})\b",
    flags=re.IGNORECASE,
)
_INTER_AMT_RE = re.compile(r"([+-]?\s*R\$\s*[+-]?\s*\d{1,3}(?:\.\d{3})*,\d{2})", flags=re.IGNORECASE)

_FOOTER_MARKERS = (
    "fale com a gente",
    "sac: 0800 940 9999",
    "ouvidoria: 0800 940 7772",
    "deficiência de fala e audição",
    "deficiencia de fala e audicao",
)


class BancoInterParser(BaseBankParser):
    """Lê extratos em PDF do Banco Inter (PF e PJ) com agrupamento diário ('DD de Mês de AAAA Saldo do dia')."""

    parser_id = "banco_inter"
    display_name = "Banco Inter — Conta Digital / PJ (077)"
    bank_id = "077"
    bank_name = "Banco Inter S.A."

    def detect_score(self, full_text: str, page_texts: list[str]) -> float:
        low = full_text.lower()
        score = 0.0
        if "banco inter" in low:
            score += 0.45
        if "saldo por transação" in low or "saldo por transacao" in low:
            score += 0.30
        if "0800 940 9999" in low or "0800 940 7772" in low:
            score += 0.25
        if "saldo do dia:" in low:
            score += 0.10
        return min(1.0, score)

    def parse(self, doc: fitz.Document, full_text: str, source_file: str) -> OFXStatement:
        p1_rows = extract_visual_rows(doc[0], y_tolerance=3.2)
        p1_visual = "\n".join(r.text for r in p1_rows)
        header_blob = f"{p1_visual}\n{full_text}"

        branch_id = ""
        acct_id = ""
        m_ag = re.search(r"Ag[eê]ncia:\s*([\d-]+)", header_blob, flags=re.IGNORECASE)
        if m_ag:
            branch_id = m_ag.group(1).strip().rstrip(",")
        m_cc = re.search(r"Conta:\s*([\d-]+)", header_blob, flags=re.IGNORECASE)
        if m_cc:
            acct_id = m_cc.group(1).strip().rstrip(",")

        dt_start: dt.date | None = None
        dt_end: dt.date | None = None
        m_per = re.search(
            r"Per[ií]odo:\s*(\d{2}/\d{2}/\d{4})\s+(?:a|at[ée])\s+(\d{2}/\d{2}/\d{4})",
            header_blob,
            flags=re.IGNORECASE,
        )
        if m_per:
            dt_start = parse_br_date(m_per.group(1))
            dt_end = parse_br_date(m_per.group(2))

        stmt = OFXStatement(
            bank_id=self.bank_id,
            bank_name=self.bank_name,
            branch_id=branch_id,
            acct_id=acct_id,
            dt_start=dt_start,
            dt_end=dt_end,
            source_file=source_file,
        )

        # Limites horizontais padrão das colunas Valor e Saldo por transação (calibrados na pág. 1)
        col_val_min = 385.0
        col_sal_min = 476.0

        current_date: dt.date | None = None
        opening_bal: Decimal | None = None
        closing_bal: Decimal | None = None

        for page in doc:
            rows = extract_visual_rows(page, y_tolerance=3.2)
            for row in rows:
                txt = row.text.strip()
                if not txt:
                    continue
                low = txt.lower()

                if any(marker in low for marker in _FOOTER_MARKERS):
                    break

                # Calibra limites X das colunas a partir do cabeçalho "... Valor   Saldo por transação"
                if "valor" in low and ("saldo por transação" in low or "saldo por transacao" in low):
                    x_val = x_sal = None
                    for w in row.words:
                        wl = w.text.lower()
                        if wl == "valor" and w.x0 > 300.0:
                            x_val = w.x0
                        elif wl == "saldo" and w.x0 > 400.0 and x_sal is None:
                            x_sal = w.x0
                    if x_val is not None:
                        col_val_min = max(320.0, x_val - 48.0)
                    if x_sal is not None:
                        col_sal_min = max(col_val_min + 60.0, x_sal - 4.0)

                # Linha de cabeçalho de dia: "1 de Outubro de 2026 Saldo do dia: R$ 109,95"
                m_date = _INTER_DATE_RE.match(txt)
                if m_date:
                    parsed_d = parse_br_date(m_date.group(1))
                    if parsed_d is not None:
                        current_date = parsed_d
                    m_day_bal = re.search(
                        r"Saldo\s+do\s+dia:\s*([+-]?\s*R\$\s*[+-]?\s*[\d.,]+)",
                        txt,
                        flags=re.IGNORECASE,
                    )
                    if m_day_bal:
                        day_val = parse_br_amount(m_day_bal.group(1))
                        if day_val is not None:
                            closing_bal = day_val
                    continue

                if current_date is None:
                    continue

                desc_str = row.text_in_x_range(0.0, col_val_min).strip()
                val_str = row.text_in_x_range(col_val_min, col_sal_min).strip()
                sal_str = row.text_in_x_range(col_sal_min, row.page_width + 10.0).strip()

                m_val = _INTER_AMT_RE.search(val_str)
                if m_val:
                    amt = parse_br_amount(m_val.group(1))
                    if amt is None or amt == 0:
                        continue

                    m_sal = _INTER_AMT_RE.search(sal_str)
                    tx_after_bal = parse_br_amount(m_sal.group(1)) if m_sal else None
                    if not stmt.transactions and tx_after_bal is not None:
                        # Deduz o saldo inicial exato antes da 1ª movimentação para conferência contábil
                        opening_bal = tx_after_bal - amt
                    if tx_after_bal is not None:
                        closing_bal = tx_after_bal

                    memo = sanitize_ofx_memo(desc_str or "MOVIMENTACAO BANCO INTER")
                    stmt.transactions.append(
                        OFXTransaction(
                            date=current_date,
                            amount=amt,
                            memo=memo,
                        )
                    )
                elif desc_str and stmt.transactions:
                    # Eventual quebra de linha de descrição longa sem valor na direita
                    prev = stmt.transactions[-1]
                    prev.memo = sanitize_ofx_memo(f"{prev.memo} {desc_str}")

        stmt.opening_balance = opening_bal
        stmt.closing_balance = closing_bal

        if stmt.transactions:
            if stmt.dt_start is None:
                stmt.dt_start = min(tx.date for tx in stmt.transactions)
            if stmt.dt_end is None:
                stmt.dt_end = max(tx.date for tx in stmt.transactions)

        return stmt

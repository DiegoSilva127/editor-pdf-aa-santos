"""Parser dedicado para Extrato Bancário — Asaas Gestão Financeira (BANKID 461)."""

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
from editor_pdf_diego.core.ofx.parsers.base import BaseBankParser, WordToken, extract_visual_rows

_DATE_DMY_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
_SIGNED_AMT_RE = re.compile(r"(?:R\$\s*)?([+-]?\s*\d{1,3}(?:\.\d{3})*,\d{2})")


class AsaasParser(BaseBankParser):
    """Lê extratos em PDF do Asaas (3 colunas: Data | Movimentações | Valor com descrições multilinha)."""

    parser_id = "asaas"
    display_name = "Asaas — Gestão Financeira (461)"
    bank_id = "461"
    bank_name = "ASAAS IP S.A."

    def detect_score(self, full_text: str, page_texts: list[str]) -> float:
        low = full_text.lower()
        score = 0.0
        if "asaas" in low:
            score += 0.45
        if "19.540.550/0001-21" in low or "asaas gestão financeira" in low or "asaas gestao financeira" in low:
            score += 0.35
        if "saldo inicial do período" in low or "saldo inicial do periodo" in low:
            score += 0.15
        if "data" in low and ("movimentações" in low or "movimentacoes" in low) and "valor" in low:
            score += 0.15
        return min(1.0, score)

    def parse(self, doc: fitz.Document, full_text: str, source_file: str) -> OFXStatement:
        branch_id = ""
        acct_id = ""
        m_ag = re.search(r"Ag[eê]ncia:\s*(\d+)", full_text, flags=re.IGNORECASE)
        if m_ag:
            branch_id = m_ag.group(1).strip()
        m_cc = re.search(r"Conta:\s*([\d\s-]+)", full_text, flags=re.IGNORECASE)
        if m_cc:
            acct_id = re.sub(r"\s+", "", m_cc.group(1)).strip("-")

        dt_start: dt.date | None = None
        dt_end: dt.date | None = None
        m_per = re.search(
            r"Per[ií]odo\s+(\d{1,2}\s+de\s+[A-Za-zÀ-ÿ]+\s+de\s+\d{4})\s+a\s+(\d{1,2}\s+de\s+[A-Za-zÀ-ÿ]+\s+de\s+\d{4})",
            full_text,
            flags=re.IGNORECASE,
        )
        if m_per:
            dt_start = parse_br_date(m_per.group(1))
            dt_end = parse_br_date(m_per.group(2))

        opening_bal = None
        closing_bal = None
        m_open = re.search(
            r"Saldo\s+inicial(?:\s+do\s+per[ií]odo)?:?\s*R\$\s*([+-]?\s*[\d.,]+)",
            full_text,
            flags=re.IGNORECASE,
        )
        m_close = re.search(
            r"Saldo\s+final(?:\s+do\s+per[ií]odo)?:?\s*R\$\s*([+-]?\s*[\d.,]+)",
            full_text,
            flags=re.IGNORECASE,
        )
        if m_open:
            opening_bal = parse_br_amount(m_open.group(1))
        if m_close:
            closing_bal = parse_br_amount(m_close.group(1))
        # Fallback caso os dois rótulos venham antes dos dois valores (layout em bloco azul da pág. 1)
        if opening_bal is None or closing_bal is None:
            m_pair = re.search(
                r"Saldo\s+inicial\s+do\s+per[ií]odo\s+Saldo\s+final\s+do\s+per[ií]odo\s+"
                r"R\$\s*([+-]?\s*[\d.,]+)\s+R\$\s*([+-]?\s*[\d.,]+)",
                full_text,
                flags=re.IGNORECASE,
            )
            if m_pair:
                opening_bal = parse_br_amount(m_pair.group(1))
                closing_bal = parse_br_amount(m_pair.group(2))

        stmt = OFXStatement(
            bank_id=self.bank_id,
            bank_name=self.bank_name,
            branch_id=branch_id,
            acct_id=acct_id,
            dt_start=dt_start,
            dt_end=dt_end,
            opening_balance=opening_bal,
            closing_balance=closing_bal,
            source_file=source_file,
        )

        # Limites padrão de coluna (recalibrados por página quando o cabeçalho "Data Movimentações Valor" aparece)
        col_desc_min = 112.0
        col_val_min = 455.0

        for page in doc:
            pw = float(page.rect.width)
            ph = float(page.rect.height)
            rows = extract_visual_rows(page, y_tolerance=3.2)

            header_y_bottom = 0.0
            footer_y_top = ph

            for row in rows:
                low = row.text.lower()
                if "data" in low and ("movimentações" in low or "movimentacoes" in low) and "valor" in low:
                    header_y_bottom = max(header_y_bottom, row.y1 + 2.0)
                    x_mov = x_val = None
                    for w in row.words:
                        wl = w.text.lower()
                        if wl in ("movimentações", "movimentacoes"):
                            x_mov = w.x0
                        elif wl == "valor":
                            x_val = w.x0
                    if x_mov is not None:
                        col_desc_min = max(75.0, x_mov - 10.0)
                    if x_val is not None:
                        col_val_min = min(pw - 115.0, x_val - 55.0)
                if (
                    row.y0 > max(header_y_bottom, ph * 0.5)
                    and ("asaas gestão financeira" in low or "asaas gestao financeira" in low or "cnpj: 19.540.550" in low)
                ):
                    footer_y_top = min(footer_y_top, row.y0 - 4.0)

            # Extrai todas as palavras dentro da área útil da tabela
            raw_words = page.get_text("words") or []
            tokens = [
                WordToken(float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4]).strip())
                for w in raw_words
                if str(w[4]).strip()
                and header_y_bottom <= ((float(w[1]) + float(w[3])) * 0.5) <= footer_y_top
            ]

            # 1) Âncoras de Data na coluna esquerda
            date_anchors: list[tuple[float, dt.date]] = []
            for tok in tokens:
                if tok.x0 < col_desc_min and _DATE_DMY_RE.match(tok.text):
                    d_val = parse_br_date(tok.text)
                    if d_val is not None:
                        date_anchors.append((tok.y_mid, d_val))
            date_anchors.sort(key=lambda item: item[0])
            if not date_anchors:
                continue

            # 2) Tokens de Valor na coluna direita (agrupando "R$" + "-1.300,00" na mesma linha visual)
            val_tokens = [t for t in tokens if t.x0 >= col_val_min]
            val_tokens.sort(key=lambda t: (t.y_mid, t.x0))
            val_rows: list[tuple[float, str]] = []
            for vt in val_tokens:
                if val_rows and abs(vt.y_mid - val_rows[-1][0]) <= 4.5:
                    prev_y, prev_s = val_rows[-1]
                    val_rows[-1] = ((prev_y + vt.y_mid) * 0.5, f"{prev_s} {vt.text}")
                else:
                    val_rows.append((vt.y_mid, vt.text))

            # 3) Palavras da coluna de Descrição (entre col_desc_min e col_val_min)
            desc_tokens = [t for t in tokens if col_desc_min <= t.x0 < col_val_min]

            # 4) Faixas verticais por ponto médio entre âncoras de Data consecutivas
            n_anc = len(date_anchors)
            for idx, (y_anc, tx_date) in enumerate(date_anchors):
                y_top = (date_anchors[idx - 1][0] + y_anc) * 0.5 if idx > 0 else max(header_y_bottom, y_anc - 22.0)
                y_bot = (y_anc + date_anchors[idx + 1][0]) * 0.5 if idx + 1 < n_anc else min(footer_y_top, y_anc + 22.0)

                # Valor mais próximo dentro da faixa
                cand_vals = [(abs(vy - y_anc), vs) for vy, vs in val_rows if y_top <= vy <= y_bot]
                if not cand_vals:
                    continue
                cand_vals.sort(key=lambda item: item[0])
                val_str = cand_vals[0][1]
                m_amt = _SIGNED_AMT_RE.search(val_str)
                if not m_amt:
                    continue
                amt = parse_br_amount(m_amt.group(1))
                if amt is None or amt == 0:
                    continue

                # Descrição multilinha dentro da mesma faixa vertical
                row_desc_words = [t for t in desc_tokens if y_top <= t.y_mid <= y_bot]
                # Agrupa em sublinhas por Y para manter ordem exata de leitura
                row_desc_words.sort(key=lambda t: (round(t.y_mid / 4.0), t.x0))
                memo = " ".join(t.text for t in row_desc_words).strip()
                if not memo:
                    memo = "MOVIMENTACAO ASAAS"

                stmt.transactions.append(
                    OFXTransaction(
                        date=tx_date,
                        amount=amt,
                        memo=memo,
                    )
                )

        if stmt.transactions:
            if stmt.dt_start is None:
                stmt.dt_start = min(tx.date for tx in stmt.transactions)
            if stmt.dt_end is None:
                stmt.dt_end = max(tx.date for tx in stmt.transactions)
        return stmt

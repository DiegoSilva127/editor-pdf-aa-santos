"""Parser dedicado para Extrato Bancário — Wise (Wise Payments Ltd. — USD / EUR / GBP / BRL)."""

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

_MONTHS_EN: dict[str, int] = {
    "JANUARY": 1,
    "JAN": 1,
    "FEBRUARY": 2,
    "FEB": 2,
    "MARCH": 3,
    "MAR": 3,
    "APRIL": 4,
    "APR": 4,
    "MAY": 5,
    "JUNE": 6,
    "JUN": 6,
    "JULY": 7,
    "JUL": 7,
    "AUGUST": 8,
    "AUG": 8,
    "SEPTEMBER": 9,
    "SEP": 9,
    "SEPT": 9,
    "OCTOBER": 10,
    "OCT": 10,
    "NOVEMBER": 11,
    "NOV": 11,
    "DECEMBER": 12,
    "DEC": 12,
}

# Número com vírgula ou ponto decimal (ex.: -1.540,00 | 1.540,00 | -1,540.00 | 0,00)
_WISE_AMT_RE = re.compile(r"(?<![A-Za-z0-9])([+-]?\d{1,3}(?:[.,]\d{3})*[.,]\d{2}|[+-]?\d+[.,]\d{2})(?![A-Za-z0-9])")

_SUBLINE_DATE_PT_RE = re.compile(
    r"^(\d{1,2}\s+de\s+[A-Za-zÀ-ÿ]+\s+de\s+\d{4})\s*(?:\||$)",
    flags=re.IGNORECASE,
)
_SUBLINE_DATE_EN_RE = re.compile(
    r"^(\d{1,2}\s+[A-Za-z]+\s+\d{4}|[A-Za-z]+\s+\d{1,2},?\s+\d{4})\s*(?:\||$)",
    flags=re.IGNORECASE,
)
_TRANSFER_ID_RE = re.compile(r"(?:Transa[cç][aã]o|Transaction)\s*:\s*([A-Za-z0-9_-]+)", flags=re.IGNORECASE)

_FOOTER_MARKERS = (
    "a wise payments limited",
    "wise payments limited",
    "precisa de ajuda?",
    "need help?",
    "wise.com/help",
    "financial conduct authority",
)


def _parse_wise_date(raw: str) -> dt.date | None:
    d = parse_br_date(raw)
    if d is not None:
        return d
    s = (raw or "").strip()
    m1 = re.match(r"^(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})$", s)
    if m1:
        mon = _MONTHS_EN.get(m1.group(2).upper())
        if mon:
            try:
                return dt.date(int(m1.group(3)), mon, int(m1.group(1)))
            except ValueError:
                return None
    m2 = re.match(r"^([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})$", s)
    if m2:
        mon = _MONTHS_EN.get(m2.group(1).upper())
        if mon:
            try:
                return dt.date(int(m2.group(3)), mon, int(m2.group(2)))
            except ValueError:
                return None
    return None


def _parse_wise_number(raw: str) -> Decimal | None:
    s = (raw or "").strip()
    if not s:
        return None
    # Detecta formato americano 1,540.00 vs brasileiro 1.540,00
    if "." in s and "," in s:
        if s.rfind(".") > s.rfind(","):
            s = s.replace(",", "")
            try:
                return Decimal(s).quantize(Decimal("0.01"))
            except Exception:
                return None
    return parse_br_amount(s)


class WiseParser(BaseBankParser):
    """Lê extratos em PDF da Wise (Wise Payments Ltd.) em USD, EUR, GBP, BRL e demais moedas."""

    parser_id = "wise"
    display_name = "Wise — Conta Internacional (USD / EUR / GBP / BRL)"
    bank_id = "000"
    bank_name = "Wise Payments Ltd."

    def detect_score(self, full_text: str, page_texts: list[str]) -> float:
        low = full_text.lower()
        score = 0.0
        if "wise payments" in low:
            score += 0.50
        if "wise.com/help" in low or "wise.com" in low:
            score += 0.30
        if "trwius" in low or "trwigb" in low or "trwib" in low:
            score += 0.20
        if ("extrato em " in low or "statement" in low) and (
            ("entrada" in low and ("saída" in low or "saida" in low))
            or ("incoming" in low and "outgoing" in low)
        ):
            score += 0.20
        if "transação: transfer-" in low or "transacao: transfer-" in low or "transaction: transfer-" in low:
            score += 0.15
        return min(1.0, score)

    def parse(self, doc: fitz.Document, full_text: str, source_file: str) -> OFXStatement:
        p1_rows = extract_visual_rows(doc[0], y_tolerance=3.2)
        p1_visual = "\n".join(r.text for r in p1_rows)
        header_blob = f"{p1_visual}\n{full_text}"

        # 1. Moeda ("Extrato em USD" / "USD statement" / "USD em 31 de outubro...")
        currency = "USD"
        m_cur = re.search(r"Extrato\s+em\s+([A-Z]{3})\b", header_blob)
        if not m_cur:
            m_cur = re.search(r"\b([A-Z]{3})\s+statement\b", header_blob, flags=re.IGNORECASE)
        if not m_cur:
            m_cur = re.search(r"\b([A-Z]{3})\s+em\s+\d{1,2}\s+de\s+", header_blob)
        if m_cur:
            currency = m_cur.group(1).upper()

        # 2. Período ("1 de outubro de 2026 [GMT-03:00] - 31 de outubro de 2026 [GMT-03:00]")
        dt_start: dt.date | None = None
        dt_end: dt.date | None = None
        m_per = re.search(
            r"(\d{1,2}\s+de\s+[A-Za-zÀ-ÿ]+\s+de\s+\d{4})\s*(?:\[[^\]]+\])?\s*[-–]\s*"
            r"(\d{1,2}\s+de\s+[A-Za-zÀ-ÿ]+\s+de\s+\d{4})",
            header_blob,
            flags=re.IGNORECASE,
        )
        if not m_per:
            m_per = re.search(
                r"(\d{1,2}\s+[A-Za-z]+\s+\d{4})\s*(?:\[[^\]]+\])?\s*[-–]\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4})",
                header_blob,
                flags=re.IGNORECASE,
            )
        if m_per:
            dt_start = _parse_wise_date(m_per.group(1))
            dt_end = _parse_wise_date(m_per.group(2))

        # 3. Número da conta, Routing number / Swift-BIC usando colunas visuais da pág. 1
        acct_id = ""
        routing_id = ""
        swift_bic = ""
        closing_bal: Decimal | None = None

        for idx, row in enumerate(p1_rows):
            rtxt = row.text
            rlow = rtxt.lower()
            if ("número da conta" in rlow or "numero da conta" in rlow or "account number" in rlow) and idx + 1 < len(p1_rows):
                nxt = p1_rows[idx + 1]
                # Encontra X inicial de "Número da conta" e "Routing number"
                x_acct = next((w.x0 for w in row.words if w.text.lower() in ("número", "numero", "account") and w.x0 > 200.0), 295.0)
                x_rout = next((w.x0 for w in row.words if w.text.lower() in ("routing", "sort", "bsb") and w.x0 > 380.0), 425.0)
                a_cand = nxt.text_in_x_range(x_acct - 8.0, x_rout - 8.0).strip()
                r_cand = nxt.text_in_x_range(x_rout - 8.0, nxt.page_width + 10.0).strip()
                if a_cand and any(ch.isdigit() for ch in a_cand):
                    acct_id = a_cand.split()[0]
                if r_cand and any(ch.isdigit() for ch in r_cand):
                    routing_id = r_cand.split()[0]

            if "swift/bic" in rlow and idx + 1 < len(p1_rows):
                x_sw = next((w.x0 for w in row.words if "swift" in w.text.lower()), 420.0)
                for look in range(idx + 1, min(len(p1_rows), idx + 3)):
                    sw_cand = p1_rows[look].text_in_x_range(x_sw - 10.0, p1_rows[look].page_width + 10.0).strip()
                    m_sw = re.match(r"^[A-Z0-9]{8,11}$", sw_cand)
                    if m_sw:
                        swift_bic = m_sw.group(0)
                        break

            # Saldo final no banner: "USD em 31 de outubro de 2026 [GMT-03:00]   0,00 USD"
            m_cl = re.search(
                rf"\b{re.escape(currency)}\s+(?:em|on)\s+.+?\s+([+-]?[\d.,]+)\s+{re.escape(currency)}\b",
                rtxt,
                flags=re.IGNORECASE,
            )
            if m_cl:
                val_cl = _parse_wise_number(m_cl.group(1))
                if val_cl is not None:
                    closing_bal = val_cl

        if not acct_id:
            m_ac = re.search(r"(?:N[úu]mero\s+da\s+conta|Account\s+number|IBAN)\s*[:\n\s]+([A-Z0-9-]{6,34})", header_blob, flags=re.IGNORECASE)
            if m_ac:
                acct_id = m_ac.group(1).strip()
        if not routing_id:
            m_rt = re.search(r"Routing\s+number\s*[:\n\s]+(\d{6,12})", header_blob, flags=re.IGNORECASE)
            if m_rt:
                routing_id = m_rt.group(1).strip()

        eff_bank_id = routing_id if routing_id else self.bank_id
        eff_branch_id = swift_bic or routing_id

        stmt = OFXStatement(
            bank_id=eff_bank_id,
            bank_name=self.bank_name,
            branch_id=eff_branch_id,
            acct_id=acct_id,
            currency=currency,
            dt_start=dt_start,
            dt_end=dt_end,
            source_file=source_file,
        )

        # 4. Calibração de colunas (Descrição | Entrada | Saída | Valor [saldo])
        col_in_min = 365.0
        col_out_min = 435.0
        col_bal_min = 505.0
        in_table = False

        # Armazena registros (date, signed_amount, memo, running_balance, checknum) na ordem do PDF
        raw_entries: list[tuple[dt.date, Decimal, str, Decimal | None, str]] = []
        pending_desc: list[str] = []
        pending_amt: Decimal | None = None
        pending_bal: Decimal | None = None

        for page in doc:
            rows = extract_visual_rows(page, y_tolerance=3.2)
            for row in rows:
                txt = row.text.strip()
                if not txt:
                    continue
                low = txt.lower()

                # Ignora linha de rodapé/página ("ref:...", "1 / 1")
                if low.startswith("ref:") or re.fullmatch(r"\d+\s*/\s*\d+", txt):
                    continue
                if any(marker in low for marker in _FOOTER_MARKERS):
                    in_table = False
                    break

                # Detecta cabeçalho da tabela e calibra exatamente as 3 colunas numéricas
                if ("descrição" in low or "descricao" in low or "description" in low) and (
                    ("entrada" in low and ("saída" in low or "saida" in low))
                    or ("incoming" in low and "outgoing" in low)
                ):
                    x_in = x_out = x_bal = None
                    for w in row.words:
                        wl = w.text.lower()
                        if wl in ("entrada", "incoming") and w.x0 > 260.0:
                            x_in = w.x1
                        elif wl in ("saída", "saida", "outgoing") and w.x0 > 340.0:
                            x_out = w.x1
                        elif wl in ("valor", "amount", "balance", "saldo") and w.x0 > 440.0:
                            x_bal = w.x1
                    if x_in is not None and x_out is not None and x_bal is not None:
                        # Valores são alinhados à direita sob cada cabeçalho
                        col_in_min = max(280.0, x_in - 62.0)
                        col_out_min = (x_in + x_out - 36.0) / 2.0
                        if col_out_min <= x_in + 2.0:
                            col_out_min = x_in + 6.0
                        col_bal_min = max(x_out + 6.0, (x_out + x_bal - 32.0) / 2.0)
                    in_table = True
                    continue

                if not in_table:
                    continue

                # Sublinha de metadados da transação pendente: "30 de outubro de 2026 | Transação: TRANSFER-..."
                m_sub = _SUBLINE_DATE_PT_RE.match(txt) or _SUBLINE_DATE_EN_RE.match(txt)
                if m_sub and pending_amt is not None:
                    tx_date = _parse_wise_date(m_sub.group(1))
                    if tx_date is not None:
                        m_tid = _TRANSFER_ID_RE.search(txt)
                        tid = m_tid.group(1).strip() if m_tid else ""
                        desc_joined = " ".join(p for p in pending_desc if p).strip()
                        # Remove trecho vazio 'com a referência ""' para deixar o histórico mais limpo
                        desc_joined = re.sub(r'\s+com\s+a\s+refer[êe]ncia\s+""\s*$', "", desc_joined, flags=re.IGNORECASE).strip()
                        if tid and tid not in desc_joined:
                            memo_full = f"{desc_joined} ({tid})" if desc_joined else tid
                        else:
                            memo_full = desc_joined or "MOVIMENTACAO WISE"
                        chk = re.sub(r"\D+", "", tid)[-12:] if tid else ""
                        raw_entries.append((tx_date, pending_amt, sanitize_ofx_memo(memo_full), pending_bal, chk))
                        pending_desc = []
                        pending_amt = None
                        pending_bal = None
                        continue

                # Extrai colunas da linha principal da transação
                desc_part = row.text_in_x_range(0.0, col_in_min).strip()
                in_part = row.text_in_x_range(col_in_min, col_out_min).strip()
                out_part = row.text_in_x_range(col_out_min, col_bal_min).strip()
                bal_part = row.text_in_x_range(col_bal_min, row.page_width + 10.0).strip()

                m_in = _WISE_AMT_RE.search(in_part)
                m_out = _WISE_AMT_RE.search(out_part)
                m_bal = _WISE_AMT_RE.search(bal_part)

                if m_in or m_out:
                    amt_val: Decimal | None = None
                    if m_in:
                        v = _parse_wise_number(m_in.group(1))
                        if v is not None and v != 0:
                            amt_val = abs(v)
                    if amt_val is None and m_out:
                        v = _parse_wise_number(m_out.group(1))
                        if v is not None and v != 0:
                            amt_val = -abs(v)

                    if amt_val is not None:
                        pending_desc = [desc_part] if desc_part else []
                        pending_amt = amt_val
                        pending_bal = _parse_wise_number(m_bal.group(1)) if m_bal else None
                        continue

                # Eventual continuação de descrição longa antes da linha de data
                if desc_part and pending_amt is not None:
                    pending_desc.append(desc_part)

        # Wise lista as transações da mais recente (topo) para a mais antiga (base):
        # inverte para ordem cronológica ascendente se a 1ª data for >= última data.
        if len(raw_entries) >= 2 and raw_entries[0][0] >= raw_entries[-1][0]:
            ordered = list(reversed(raw_entries))
        else:
            ordered = list(raw_entries)

        opening_bal: Decimal | None = None
        if ordered:
            first_amt = ordered[0][1]
            first_bal_after = ordered[0][3]
            if first_bal_after is not None:
                opening_bal = first_bal_after - first_amt
            last_bal_after = ordered[-1][3]
            if closing_bal is None and last_bal_after is not None:
                closing_bal = last_bal_after

        for tx_date, amt, memo, _, chk in ordered:
            stmt.transactions.append(
                OFXTransaction(
                    date=tx_date,
                    amount=amt,
                    memo=memo,
                    checknum=chk,
                )
            )

        stmt.opening_balance = opening_bal
        stmt.closing_balance = closing_bal

        if stmt.transactions:
            if stmt.dt_start is None:
                stmt.dt_start = min(tx.date for tx in stmt.transactions)
            if stmt.dt_end is None:
                stmt.dt_end = max(tx.date for tx in stmt.transactions)

        return stmt

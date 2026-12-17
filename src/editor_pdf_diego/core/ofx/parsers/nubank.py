"""Parser dedicado para Extrato Bancário — Nubank / Conta PJ (BANKID 260)."""

from __future__ import annotations

import datetime as dt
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

_NU_DATE_START_RE = re.compile(
    r"^(\d{2}\s+(?:JAN|FEV|MAR|ABR|MAI|JUN|JUL|AGO|SET|OUT|NOV|DEZ)\s+\d{4})\b",
    flags=re.IGNORECASE,
)
_BR_AMT_EXACT_RE = re.compile(r"^[+-]?\s*\d{1,3}(?:\.\d{3})*,\d{2}$")

_FOOTER_MARKERS = (
    "o saldo líquido corresponde",
    "o saldo liquido corresponde",
    "não nos responsabilizamos",
    "nao nos responsabilizamos",
    "asseguramos a autenticidade",
    "nu financeira s.a.",
    "nu pagamentos s.a.",
    "tem alguma dúvida?",
    "tem alguma duvida?",
    "caso a solução fornecida",
    "caso a solucao fornecida",
    "extrato gerado dia",
)

_CREDIT_HINTS = ("recebida", "estorno", "depósito", "deposito", "crédito", "credito", "resgate")
_DEBIT_HINTS = ("enviada", "pagamento", "fatura", "boleto", "compra", "tarifa", "saque", "débito", "debito")


class NubankParser(BaseBankParser):
    """Lê extratos em PDF do Nubank (PF e PJ) com blocos Total de entradas / Total de saídas e quebras entre páginas."""

    parser_id = "nubank"
    display_name = "Nubank — Conta PJ / PF (260)"
    bank_id = "260"
    bank_name = "Nu Pagamentos S.A."

    def detect_score(self, full_text: str, page_texts: list[str]) -> float:
        low = full_text.lower()
        score = 0.0
        if "nu pagamentos" in low or "nu financeira" in low or "nubank.com.br" in low:
            score += 0.55
        if "18.236.120/0001-58" in low or "30.680.829/0001-43" in low:
            score += 0.25
        if "total de entradas" in low and ("total de saídas" in low or "total de saidas" in low) and "saldo do dia" in low:
            score += 0.30
        return min(1.0, score)

    def parse(self, doc: fitz.Document, full_text: str, source_file: str) -> OFXStatement:
        # Extrai saldos, conta e período em ordem visual na página 1 (evita desordem do stream de texto)
        p1_rows = extract_visual_rows(doc[0], y_tolerance=3.5)
        p1_visual_text = "\n".join(r.text for r in p1_rows)
        header_blob = f"{p1_visual_text}\n{full_text}"

        branch_id = ""
        acct_id = ""
        m_ag = re.search(r"Ag[eê]ncia\s+(\d+)", header_blob, flags=re.IGNORECASE)
        if m_ag:
            branch_id = m_ag.group(1).strip()
        m_cc = re.search(r"Conta\s+([\d-]+)", header_blob, flags=re.IGNORECASE)
        if m_cc:
            acct_id = m_cc.group(1).strip()

        dt_start: dt.date | None = None
        dt_end: dt.date | None = None
        m_per = re.search(
            r"(\d{1,2}\s+DE\s+[A-Za-zÀ-ÿ]+\s+DE\s+\d{4})\s+a\s+(\d{1,2}\s+DE\s+[A-Za-zÀ-ÿ]+\s+DE\s+\d{4})",
            header_blob,
            flags=re.IGNORECASE,
        )
        if m_per:
            dt_start = parse_br_date(m_per.group(1))
            dt_end = parse_br_date(m_per.group(2))

        opening_bal = None
        closing_bal = None
        declared_credits = None
        declared_debits = None

        for row in p1_rows:
            low = row.text.lower()
            if "movimentações" in low or "movimentacoes" in low:
                break
            m_v = re.search(r"([+-]?\s*\d{1,3}(?:\.\d{3})*,\d{2})\s*$", row.text)
            if not m_v:
                continue
            val = parse_br_amount(m_v.group(1))
            if val is None:
                continue
            if "saldo inicial" in low and opening_bal is None:
                opening_bal = val
            elif ("total de entradas" in low) and declared_credits is None:
                declared_credits = abs(val)
            elif ("total de saídas" in low or "total de saidas" in low) and declared_debits is None:
                declared_debits = abs(val)
            elif ("saldo final do período" in low or "saldo final do periodo" in low) and closing_bal is None:
                closing_bal = val

        stmt = OFXStatement(
            bank_id=self.bank_id,
            bank_name=self.bank_name,
            branch_id=branch_id,
            acct_id=acct_id,
            dt_start=dt_start,
            dt_end=dt_end,
            opening_balance=opening_bal,
            closing_balance=closing_bal,
            declared_credits=declared_credits,
            declared_debits=declared_debits,
            source_file=source_file,
        )

        current_date: dt.date | None = None
        current_mode: str | None = None  # "CREDIT" | "DEBIT" | None
        pending_tx: OFXTransaction | None = None
        started_movements = False

        def _flush_pending() -> None:
            nonlocal pending_tx
            if pending_tx is not None:
                pending_tx.memo = sanitize_ofx_memo(pending_tx.memo)
                stmt.transactions.append(pending_tx)
                pending_tx = None

        for p_idx, page in enumerate(doc):
            pw = float(page.rect.width)
            rows = extract_visual_rows(page, y_tolerance=3.5)

            # Em páginas >= 2, ignora o cabeçalho repetido acima da linha "VALORES EM R$"
            page_body_y = 0.0
            for r in rows:
                rl = r.text.lower()
                if "valores em r$" in rl:
                    page_body_y = max(page_body_y, r.y1 + 6.0)
                    break

            for row in rows:
                txt = row.text.strip()
                if not txt:
                    continue
                low = txt.lower()

                # Na pág. 1, só inicia após o título "Movimentações"
                if not started_movements:
                    if low in ("movimentações", "movimentacoes") or low.startswith("movimentações"):
                        started_movements = True
                    continue

                # Ignora cabeçalho repetido nas páginas seguintes
                if p_idx > 0 and row.y_mid <= page_body_y:
                    continue

                # Encerra a leitura desta página ao atingir o rodapé institucional
                if any(marker in low for marker in _FOOTER_MARKERS):
                    break

                # Linha "Saldo do dia": fecha qualquer transação pendente e reseta estado
                if low.startswith("saldo do dia"):
                    _flush_pending()
                    current_mode = None
                    continue

                # Verifica se a linha começa com data "DD MMM YYYY"
                m_date = _NU_DATE_START_RE.match(txt)
                rest_txt = txt
                if m_date:
                    parsed_d = parse_br_date(m_date.group(1))
                    if parsed_d is not None:
                        current_date = parsed_d
                    rest_txt = txt[m_date.end() :].strip()

                rest_low = rest_txt.lower()
                if rest_low.startswith("total de entradas"):
                    _flush_pending()
                    current_mode = "CREDIT"
                    continue
                if rest_low.startswith("total de saídas") or rest_low.startswith("total de saidas"):
                    _flush_pending()
                    current_mode = "DEBIT"
                    continue

                # Separa possível valor monetário na coluna da direita (x >= 78% da largura da página)
                val_split_x = pw * 0.78
                right_words = row.words_in_x_range(val_split_x, pw + 10.0)
                left_words = row.words_in_x_range(0.0, val_split_x)
                right_str = " ".join(w.text for w in right_words).strip()
                left_str = " ".join(w.text for w in left_words).strip()

                if m_date:
                    # Remove a data da parte esquerda caso venha na mesma linha
                    left_str = _NU_DATE_START_RE.sub("", left_str).strip()

                if right_str and _BR_AMT_EXACT_RE.match(right_str):
                    val = parse_br_amount(right_str)
                    if val is not None and val != 0 and current_date is not None:
                        _flush_pending()
                        mode = current_mode
                        if mode is None:
                            ll = left_str.lower()
                            if any(k in ll for k in _CREDIT_HINTS):
                                mode = "CREDIT"
                            elif any(k in ll for k in _DEBIT_HINTS):
                                mode = "DEBIT"
                            else:
                                mode = "DEBIT" if val < 0 else "CREDIT"

                        signed_amt = abs(val) if mode == "CREDIT" else -abs(val)
                        pending_tx = OFXTransaction(
                            date=current_date,
                            amount=signed_amt,
                            memo=left_str or "MOVIMENTACAO NUBANK",
                            trntype=mode,
                        )
                    continue

                # Sem valor na direita -> continuação da descrição da transação anterior (inclusive entre páginas!)
                if pending_tx is not None and left_str:
                    if (
                        pending_tx.memo.endswith("-")
                        and not pending_tx.memo.endswith(" -")
                        and re.match(r"^\d", left_str)
                    ):
                        pending_tx.memo = f"{pending_tx.memo}{left_str}"
                    else:
                        pending_tx.memo = f"{pending_tx.memo} {left_str}"

        _flush_pending()

        if stmt.transactions:
            if stmt.dt_start is None:
                stmt.dt_start = min(tx.date for tx in stmt.transactions)
            if stmt.dt_end is None:
                stmt.dt_end = max(tx.date for tx in stmt.transactions)
        return stmt

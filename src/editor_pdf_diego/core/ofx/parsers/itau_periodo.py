"""Parser dedicado para Extrato por Período — Itaú Empresas / Internet Banking (6 colunas, BANKID 341)."""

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
from editor_pdf_diego.core.ofx.parsers.base import BaseBankParser, WordToken, extract_visual_rows

_DATE_DMY_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
_SIGNED_AMT_RE = re.compile(r"([+-]?\s*\d{1,3}(?:\.\d{3})*,\d{2})")

_FOOTER_MARKERS = (
    "aviso: os saldos acima",
    "os saldos acima são baseados",
    "os saldos acima sao baseados",
    "atualizado em ",
    "em caso de dúvidas",
    "em caso de duvidas",
)


def _join_lines(lines: list[str]) -> str:
    """Junta linhas de uma célula preservando hífens de continuação (ex.: RSHOP- + POSTO)."""
    out = ""
    for part in lines:
        p = part.replace("\ufffd", "-").strip()
        if not p:
            continue
        if not out:
            out = p
        elif out.endswith("-") and not out.endswith(" -"):
            out = f"{out}{p}"
        else:
            out = f"{out} {p}"
    return out


def _tokens_to_text(tokens: list[WordToken]) -> str:
    """Agrupa tokens de uma célula em sublinhas visuais e junta em texto limpo."""
    if not tokens:
        return ""
    ordered = sorted(tokens, key=lambda t: (t.y_mid, t.x0))
    sublines: list[list[WordToken]] = []
    sub_ys: list[float] = []
    for tok in ordered:
        if sublines and abs(tok.y_mid - sub_ys[-1]) <= 4.0:
            sublines[-1].append(tok)
            sub_ys[-1] = sum(t.y_mid for t in sublines[-1]) / len(sublines[-1])
        else:
            sublines.append([tok])
            sub_ys.append(tok.y_mid)
    line_strs = [" ".join(t.text for t in sorted(grp, key=lambda t: t.x0)) for grp in sublines]
    return _join_lines(line_strs)


def _extract_row_dividers(
    page: fitz.Page,
    y_min: float,
    y_max: float,
) -> tuple[list[float], list[float] | None]:
    """Extrai os divisores horizontais de linha e (se disponível) as 5 divisórias verticais das 6 colunas."""
    h_segs: list[tuple[float, float, float]] = []  # (y_mid, x0, x1)
    for d in page.get_drawings():
        r = d.get("rect")
        if r is None:
            continue
        w = float(r.width)
        h = float(r.height)
        ym = (float(r.y0) + float(r.y1)) * 0.5
        if h <= 2.5 and w >= 28.0 and (y_min <= ym <= y_max):
            h_segs.append((ym, float(r.x0), float(r.x1)))

    if not h_segs:
        return ([], None)

    h_segs.sort(key=lambda s: s[0])
    clusters: list[list[tuple[float, float, float]]] = []
    for seg in h_segs:
        if clusters and abs(seg[0] - clusters[-1][0][0]) <= 1.8:
            clusters[-1].append(seg)
        else:
            clusters.append([seg])

    dividers: list[float] = []
    col_bounds: list[float] | None = None
    for cl in clusters:
        min_x = min(s[1] for s in cl)
        max_x = max(s[2] for s in cl)
        if max_x - min_x >= 350.0:
            avg_y = sum(s[0] for s in cl) / len(cl)
            dividers.append(avg_y)
            # Se encontrarmos os 6 segmentos distintos de célula na mesma linha, extraímos os limites X exatos
            if col_bounds is None:
                uniq_edges = sorted({round(s[1], 1) for s in cl} | {round(s[2], 1) for s in cl})
                merged_edges: list[float] = []
                for ex in uniq_edges:
                    if not merged_edges or ex - merged_edges[-1] > 8.0:
                        merged_edges.append(ex)
                if len(merged_edges) == 7:
                    col_bounds = merged_edges[1:6]  # 5 divisórias internas entre as 6 colunas

    return (sorted(dividers), col_bounds)


class ItauExtratoPeriodoParser(BaseBankParser):
    """Lê o Extrato por Período do Itaú Empresas (Internet Banking — 6 colunas: Data | Lançamentos | Razão Social | CNPJ/CPF | Valor | Saldo)."""

    parser_id = "itau_periodo"
    display_name = "Itaú Empresas — Extrato por Período / Internet Banking (341)"
    bank_id = "341"
    bank_name = "Itaú Unibanco S.A."

    def detect_score(self, full_text: str, page_texts: list[str]) -> float:
        low = full_text.lower()
        score = 0.0
        if "lançamentos do período" in low or "lancamentos do periodo" in low:
            score += 0.35
        if ("razão social" in low or "razao social" in low) and "cnpj/cpf" in low and "valor (r$)" in low:
            score += 0.40
        if "saldo total disponível dia" in low or "saldo total disponivel dia" in low:
            score += 0.20
        if "itau.com.br" in low or "itaú" in low or "40901685" in low:
            score += 0.15
        return min(1.0, score)

    def parse(self, doc: fitz.Document, full_text: str, source_file: str) -> OFXStatement:
        p1_rows = extract_visual_rows(doc[0], y_tolerance=3.2)
        p1_visual = "\n".join(r.text for r in p1_rows)
        header_blob = f"{p1_visual}\n{full_text}"

        branch_id = ""
        acct_id = ""
        m_ag = re.search(r"Ag[eê]ncia:?\s+(\d+)", header_blob, flags=re.IGNORECASE)
        if m_ag:
            branch_id = m_ag.group(1).strip()
        m_cc = re.search(r"Conta:?\s+([\d-]+)", header_blob, flags=re.IGNORECASE)
        if m_cc:
            acct_id = m_cc.group(1).strip()

        dt_start: dt.date | None = None
        dt_end: dt.date | None = None
        m_per = re.search(
            r"Lan[çc]amentos\s+do\s+per[ií]odo:?\s*(\d{2}/\d{2}/\d{4})\s+(?:at[ée]|a)\s+(\d{2}/\d{2}/\d{4})",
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

        # Limites X padrão das 6 colunas (calibrados na pág. 1 pelas bordas reais da tabela ou cabeçalho)
        x_lanc = 88.0
        x_razao = 225.0
        x_doc = 362.0
        x_val = 460.0
        x_sal = 509.0

        opening_bal: Decimal | None = None
        closing_bal: Decimal | None = None

        # Texto órfão no fim de uma página (quando uma descrição multilinha quebra entre páginas)
        carryover_lanc: str = ""
        carryover_razao: str = ""

        for p_idx, page in enumerate(doc):
            ph = float(page.rect.height)
            rows = extract_visual_rows(page, y_tolerance=3.2)

            header_y_bottom = 0.0
            footer_y_top = ph

            for row in rows:
                low = row.text.lower()
                if (
                    p_idx == 0
                    and "data" in low
                    and ("lançamentos" in low or "lancamentos" in low)
                    and "valor" in low
                ):
                    header_y_bottom = max(header_y_bottom, row.y1 + 0.5)
                    # Calibração de reserva a partir das palavras do cabeçalho
                    for w in row.words:
                        wl = w.text.lower()
                        if wl in ("lançamentos", "lancamentos"):
                            x_lanc = w.x0 - 3.0
                        elif wl in ("razão", "razao"):
                            x_razao = w.x0 - 3.0
                        elif wl == "cnpj/cpf":
                            x_doc = w.x0 - 3.0
                        elif wl == "valor":
                            x_val = w.x0 - 12.0
                        elif wl == "saldo":
                            x_sal = w.x0 - 11.0
                if any(marker in low for marker in _FOOTER_MARKERS):
                    footer_y_top = min(footer_y_top, row.y0 - 3.0)

            dividers, detected_cols = _extract_row_dividers(
                page,
                y_min=max(0.0, header_y_bottom - 4.0),
                y_max=footer_y_top + 4.0,
            )
            if p_idx == 0 and detected_cols is not None:
                x_lanc, x_razao, x_doc, x_val, x_sal = detected_cols

            raw_words = page.get_text("words") or []
            tokens = [
                WordToken(float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4]).strip())
                for w in raw_words
                if str(w[4]).strip()
                and header_y_bottom <= ((float(w[1]) + float(w[3])) * 0.5) <= footer_y_top
            ]
            if not tokens:
                continue

            # Constrói faixas verticais exatas de cada linha da tabela
            bands: list[tuple[float, float]] = []
            tail_tokens: list[WordToken] = []

            if len(dividers) >= 2:
                # Em páginas >= 2, o primeiro lançamento começa acima do primeiro divisor horizontal
                if p_idx > 0 and dividers[0] > 18.0:
                    bands.append((header_y_bottom, dividers[0]))
                for i in range(len(dividers) - 1):
                    if dividers[i + 1] - dividers[i] >= 6.0:
                        bands.append((dividers[i], dividers[i + 1]))
                # Verifica texto após o último divisor antes do rodapé
                after_last = [t for t in tokens if t.y_mid > dividers[-1]]
                if after_last:
                    has_date = any(t.x_mid < x_lanc and _DATE_DMY_RE.match(t.text) for t in after_last)
                    if has_date:
                        bands.append((dividers[-1], footer_y_top))
                    else:
                        tail_tokens = after_last
            else:
                # Fallback sem linhas vetoriais: faixas por ponto médio entre âncoras de Data
                anchors = sorted(
                    [t.y_mid for t in tokens if t.x_mid < x_lanc and _DATE_DMY_RE.match(t.text)]
                )
                for i, y_anc in enumerate(anchors):
                    yt = (anchors[i - 1] + y_anc) * 0.5 if i > 0 else max(header_y_bottom, y_anc - 18.0)
                    yb = (y_anc + anchors[i + 1]) * 0.5 if i + 1 < len(anchors) else min(footer_y_top, y_anc + 18.0)
                    bands.append((yt, yb))

            for y_top, y_bot in bands:
                cell_tokens = [t for t in tokens if y_top <= t.y_mid <= y_bot]
                if not cell_tokens:
                    continue

                date_toks = [t for t in cell_tokens if t.x_mid < x_lanc]
                lanc_toks = [t for t in cell_tokens if x_lanc <= t.x_mid < x_razao]
                razao_toks = [t for t in cell_tokens if x_razao <= t.x_mid < x_doc]
                doc_toks = [t for t in cell_tokens if x_doc <= t.x_mid < x_val]
                val_toks = [t for t in cell_tokens if x_val <= t.x_mid < x_sal]
                sal_toks = [t for t in cell_tokens if t.x_mid >= x_sal]

                date_str = _tokens_to_text(date_toks)
                lanc_str = _tokens_to_text(lanc_toks)
                razao_str = _tokens_to_text(razao_toks)
                doc_str = _tokens_to_text(doc_toks)
                val_str = _tokens_to_text(val_toks)
                sal_str = _tokens_to_text(sal_toks)

                # Junta eventual texto órfão vindo do rodapé da página anterior
                if carryover_lanc:
                    lanc_str = _join_lines([carryover_lanc, lanc_str])
                    carryover_lanc = ""
                if carryover_razao:
                    razao_str = _join_lines([carryover_razao, razao_str])
                    carryover_razao = ""

                lanc_low = lanc_str.lower()

                # Linhas de saldo (diário ou anterior): captura saldos para conferência e não gera transação
                if "saldo total dispon" in lanc_low or "saldo do dia" in lanc_low:
                    m_sal = _SIGNED_AMT_RE.search(sal_str or val_str)
                    if m_sal and closing_bal is None:
                        closing_bal = parse_br_amount(m_sal.group(1))
                    continue

                if lanc_low.startswith("saldo anterior"):
                    m_sal = _SIGNED_AMT_RE.search(sal_str or val_str)
                    if m_sal:
                        opening_bal = parse_br_amount(m_sal.group(1))
                    continue

                # Transação financeira: exige data válida e valor na coluna Valor (R$)
                m_d = re.search(r"\d{2}/\d{2}/\d{4}", date_str)
                if not m_d:
                    # Linha órfã no fim da página (primeira metade de uma descrição quebrada entre páginas)
                    if not val_str and not sal_str and (lanc_str or razao_str):
                        if lanc_str and not any(m in lanc_low for m in _FOOTER_MARKERS):
                            carryover_lanc = _join_lines([carryover_lanc, lanc_str])
                        if razao_str:
                            carryover_razao = _join_lines([carryover_razao, razao_str])
                    continue
                tx_date = parse_br_date(m_d.group(0))
                if tx_date is None:
                    continue

                m_v = _SIGNED_AMT_RE.search(val_str)
                if not m_v:
                    continue
                amt = parse_br_amount(m_v.group(1))
                if amt is None or amt == 0:
                    continue

                # Monta MEMO rico combinando Lançamento + Razão Social + CNPJ/CPF sem duplicação
                memo_parts: list[str] = []
                lanc_clean = re.sub(r"\s*-\s*$", "", lanc_str).strip() if lanc_str else ""
                if lanc_clean:
                    memo_parts.append(lanc_clean)
                ignore_counterparty = razao_str.upper() == "SERV SEM NOME CONTRAPART"
                if razao_str and not ignore_counterparty:
                    if not lanc_clean or razao_str.lower() not in lanc_clean.lower():
                        memo_parts.append(razao_str)
                if doc_str and not ignore_counterparty:
                    memo_parts.append(doc_str)

                memo = sanitize_ofx_memo(" - ".join(memo_parts) or "LANCAMENTO ITAU")
                stmt.transactions.append(
                    OFXTransaction(
                        date=tx_date,
                        amount=amt,
                        memo=memo,
                    )
                )

            # Salva eventual linha órfã no rodapé desta página para unir com a 1ª linha da próxima página
            if tail_tokens:
                tail_lanc = _tokens_to_text([t for t in tail_tokens if x_lanc <= t.x_mid < x_razao])
                tail_razao = _tokens_to_text([t for t in tail_tokens if x_razao <= t.x_mid < x_doc])
                if tail_lanc and not any(m in tail_lanc.lower() for m in _FOOTER_MARKERS):
                    carryover_lanc = tail_lanc
                if tail_razao and not any(m in tail_razao.lower() for m in _FOOTER_MARKERS):
                    carryover_razao = tail_razao

        # O extrato do Internet Banking vem do mais recente para o mais antigo -> ordena cronologicamente (ascendente)
        if len(stmt.transactions) >= 2 and stmt.transactions[0].date > stmt.transactions[-1].date:
            stmt.transactions.reverse()

        stmt.opening_balance = opening_bal
        stmt.closing_balance = closing_bal

        if stmt.transactions:
            if stmt.dt_start is None:
                stmt.dt_start = min(tx.date for tx in stmt.transactions)
            if stmt.dt_end is None:
                stmt.dt_end = max(tx.date for tx in stmt.transactions)

        return stmt

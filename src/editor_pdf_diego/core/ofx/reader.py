"""Leitor robusto de arquivos OFX (SGML 102 com/sem tags de fechamento e XML 2.x, UTF-8 / Windows-1252)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
import re

from editor_pdf_diego.core.ofx.models import (
    OFXStatement,
    OFXTransaction,
    parse_br_amount,
    parse_br_date,
)


def _extract_tag(block: str, tag: str) -> str:
    """Extrai o valor de uma tag OFX tanto no formato <TAG>valor</TAG> quanto SGML <TAG>valor\\n."""
    # Primeiro tenta formato com tag de fechamento explícita
    m_closed = re.search(
        rf"<{tag}>(.*?)</{tag}>",
        block,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if m_closed:
        return m_closed.group(1).strip()
    # Fallback SGML clássico sem tag de fechamento (termina na próxima tag < ou fim de linha)
    m_sgml = re.search(
        rf"<{tag}>([^\r\n<]+)",
        block,
        flags=re.IGNORECASE,
    )
    if m_sgml:
        return m_sgml.group(1).strip()
    return ""


def _decode_ofx_bytes(raw: bytes) -> str:
    header_probe = raw[:400].decode("ascii", errors="ignore").upper()
    if "UTF-8" in header_probe or "UTF8" in header_probe:
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            pass
    if "1252" in header_probe or "ISO-8859-1" in header_probe:
        try:
            return raw.decode("cp1252")
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def parse_ofx_text(content: str, source_file: str = "") -> OFXStatement:
    """Converte o conteúdo textual de um arquivo OFX em OFXStatement estruturado."""
    stmt = OFXStatement(
        bank_id=_extract_tag(content, "BANKID") or _extract_tag(content, "FID") or "000",
        bank_name=_extract_tag(content, "ORG") or "Banco",
        branch_id=_extract_tag(content, "BRANCHID"),
        acct_id=_extract_tag(content, "ACCTID"),
        acct_type=_extract_tag(content, "ACCTTYPE") or "CHECKING",
        currency=_extract_tag(content, "CURDEF") or "BRL",
        dt_start=parse_br_date(_extract_tag(content, "DTSTART")),
        dt_end=parse_br_date(_extract_tag(content, "DTEND")),
        closing_balance=parse_br_amount(_extract_tag(content, "BALAMT")),
        source_file=source_file,
        parser_id="ofx_reader",
        parser_label="Leitor OFX",
    )

    # Localiza blocos <STMTTRN>...</STMTTRN> (ou delimitados até o próximo <STMTTRN> / </BANKTRANLIST>)
    trn_blocks = re.findall(
        r"<STMTTRN>(.*?)</STMTTRN>",
        content,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not trn_blocks:
        # Fallback SGML sem </STMTTRN>
        parts = re.split(r"<STMTTRN>", content, flags=re.IGNORECASE)
        for part in parts[1:]:
            cut = re.split(r"</BANKTRANLIST>|<LEDGERBAL>", part, flags=re.IGNORECASE)[0]
            trn_blocks.append(cut)

    for blk in trn_blocks:
        dt_val = parse_br_date(_extract_tag(blk, "DTPOSTED")) or dt.date.today()
        amt_val = parse_br_amount(_extract_tag(blk, "TRNAMT"))
        if amt_val is None:
            continue
        trntype = _extract_tag(blk, "TRNTYPE").upper()
        if trntype == "DEBIT" and amt_val > 0:
            amt_val = -amt_val
        elif trntype == "CREDIT" and amt_val < 0:
            amt_val = -amt_val

        memo = _extract_tag(blk, "MEMO")
        name = _extract_tag(blk, "NAME")
        if not memo and name:
            memo = name
        elif memo and name and name.lower() not in memo.lower():
            memo = f"{name} - {memo}"
        elif not memo:
            memo = "LANCAMENTO SEM HISTORICO"

        fitid = _extract_tag(blk, "FITID")
        checknum = _extract_tag(blk, "CHECKNUM")

        stmt.transactions.append(
            OFXTransaction(
                date=dt_val,
                amount=amt_val,
                memo=memo,
                trntype=trntype,
                fitid=fitid,
                checknum=checknum,
                name=name,
            )
        )

    if not stmt.transactions:
        stmt.warnings.append("Nenhum lançamento (<STMTTRN>) encontrado neste arquivo OFX.")

    return stmt


def parse_ofx_file(ofx_path: str) -> OFXStatement:
    """Lê um arquivo .ofx do disco e retorna um OFXStatement completo."""
    p = Path(ofx_path)
    if not p.exists():
        raise FileNotFoundError(f"Arquivo OFX não encontrado: {ofx_path}")
    text = _decode_ofx_bytes(p.read_bytes())
    return parse_ofx_text(text, source_file=str(p))

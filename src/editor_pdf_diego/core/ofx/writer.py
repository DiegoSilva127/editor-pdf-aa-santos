"""Gerador de arquivos OFX 102 SGML no padrão contábil brasileiro (Domínio Sistemas / OFXFácil)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from editor_pdf_diego.core.ofx.models import OFXStatement, sanitize_ofx_memo


def statement_to_ofx_text(
    statement: OFXStatement,
    regenerate_fitids: bool = False,
) -> str:
    """Serializa um OFXStatement no gabarito exato OFX 102 SGML compatível com Domínio Sistemas."""
    statement.assign_unique_fitids(force=regenerate_fitids)

    dt_start = statement.effective_dt_start
    dt_end = statement.effective_dt_end
    dt_server = dt_end.strftime("%Y%m%d") + "235959"
    dt_start_s = dt_start.strftime("%Y%m%d")
    dt_end_s = dt_end.strftime("%Y%m%d")

    bank_id = sanitize_ofx_memo(statement.bank_id or "000", max_len=20)
    bank_name = sanitize_ofx_memo(statement.bank_name or "Banco", max_len=80)
    branch_id = sanitize_ofx_memo(statement.branch_id or "", max_len=22) if statement.branch_id else ""
    acct_id = sanitize_ofx_memo(statement.acct_id or "00000-0", max_len=32)
    acct_type = (statement.acct_type or "CHECKING").strip().upper()
    if acct_type not in ("CHECKING", "SAVINGS", "MONEYMRKT", "CREDITLINE"):
        acct_type = "CHECKING"
    currency = (statement.currency or "BRL").strip().upper() or "BRL"

    bal_amt = statement.closing_balance if statement.closing_balance is not None else Decimal("0.00")

    lines: list[str] = [
        "OFXHEADER:100",
        "DATA:OFXSGML",
        "VERSION:102",
        "SECURITY:NONE",
        "ENCODING:USASCII",
        "CHARSET:1252",
        "COMPRESSION:NONE",
        "OLDFILEUID:NONE",
        "NEWFILEUID:NONE",
        "",
        "<OFX>",
        "<SIGNONMSGSRSV1>",
        "<SONRS>",
        "<STATUS>",
        "<CODE>0</CODE>",
        "<SEVERITY>INFO</SEVERITY>",
        "</STATUS>",
        f"<DTSERVER>{dt_server}</DTSERVER>",
        "<LANGUAGE>POR</LANGUAGE>",
        "<FI>",
        f"<ORG>{bank_name}</ORG>",
        f"<FID>{bank_id}</FID>",
        "</FI>",
        "</SONRS>",
        "</SIGNONMSGSRSV1>",
        "<BANKMSGSRSV1>",
        "<STMTTRNRS>",
        "<TRNUID>1</TRNUID>",
        "<STATUS>",
        "<CODE>0</CODE>",
        "<SEVERITY>INFO</SEVERITY>",
        "</STATUS>",
        "<STMTRS>",
        f"<CURDEF>{currency}</CURDEF>",
        "<BANKACCTFROM>",
        f"<BANKID>{bank_id}</BANKID>",
    ]
    if branch_id:
        lines.append(f"<BRANCHID>{branch_id}</BRANCHID>")
    lines.extend(
        [
            f"<ACCTID>{acct_id}</ACCTID>",
            f"<ACCTTYPE>{acct_type}</ACCTTYPE>",
            "</BANKACCTFROM>",
            "<BANKTRANLIST>",
            f"<DTSTART>{dt_start_s}</DTSTART>",
            f"<DTEND>{dt_end_s}</DTEND>",
        ]
    )

    for tx in statement.transactions:
        trntype = "DEBIT" if tx.amount < 0 else "CREDIT"
        dtposted = tx.date.strftime("%Y%m%d")
        trnamt = f"{tx.amount:.2f}"
        fitid = sanitize_ofx_memo(tx.fitid, max_len=40)
        checknum = sanitize_ofx_memo(tx.checknum or tx.fitid, max_len=40)
        memo = sanitize_ofx_memo(tx.memo, max_len=200)
        lines.extend(
            [
                "<STMTTRN>",
                f"<TRNTYPE>{trntype}</TRNTYPE>",
                f"<DTPOSTED>{dtposted}</DTPOSTED>",
                f"<TRNAMT>{trnamt}</TRNAMT>",
                f"<FITID>{fitid}</FITID>",
                f"<CHECKNUM>{checknum}</CHECKNUM>",
                f"<MEMO>{memo}</MEMO>",
                "</STMTTRN>",
            ]
        )

    lines.extend(
        [
            "</BANKTRANLIST>",
            "<LEDGERBAL>",
            f"<BALAMT>{bal_amt:.2f}</BALAMT>",
            f"<DTASOF>{dt_end_s}</DTASOF>",
            "</LEDGERBAL>",
            "</STMTRS>",
            "</STMTTRNRS>",
            "</BANKMSGSRSV1>",
            "</OFX>",
        ]
    )
    return "\n".join(lines)


def write_ofx_file(
    statement: OFXStatement,
    output_path: str,
    regenerate_fitids: bool = False,
) -> str:
    """Grava o arquivo .ofx em Windows-1252 (CHARSET:1252) pronto para importação contábil."""
    ofx_text = statement_to_ofx_text(statement, regenerate_fitids=regenerate_fitids)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(ofx_text.encode("cp1252", errors="replace"))
    return str(out)

"""Conversores bidirecionais entre OFXStatement e planilhas Excel (.xlsx) / CSV (.csv)."""

from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from editor_pdf_diego.core.ofx.models import (
    OFXStatement,
    OFXTransaction,
    format_brl,
    parse_br_amount,
    parse_br_date,
)


def export_statement_to_excel(statement: OFXStatement, output_xlsx: str) -> str:
    """Exporta um OFXStatement para planilha Excel (.xlsx) formatada com aba de Lançamentos e Resumo."""
    statement.assign_unique_fitids(force=False)
    wb = openpyxl.Workbook()

    # Aba 1: Lançamentos
    ws = wb.active
    ws.title = "Lancamentos"

    header_fill = PatternFill(start_color="EA580C", end_color="EA580C", fill_type="solid")
    header_font = Font(name="Segoe UI", size=10, bold=True, color="FFFFFF")
    credit_font = Font(name="Segoe UI", size=10, color="15803D")
    debit_font = Font(name="Segoe UI", size=10, color="B91C1C")
    body_font = Font(name="Segoe UI", size=10, color="1C1917")

    headers = ["Data", "Descrição / Histórico", "Tipo (C/D)", "Valor (R$)", "FITID", "Banco", "Agência", "Conta"]
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 24
    ws.freeze_panes = "A2"

    for row_idx, tx in enumerate(statement.transactions, start=2):
        ws.append(
            [
                tx.date,
                tx.memo,
                tx.type_code,
                float(tx.amount),
                tx.fitid,
                statement.bank_id,
                statement.branch_id,
                statement.acct_id,
            ]
        )
        c_date = ws.cell(row=row_idx, column=1)
        c_date.number_format = "DD/MM/YYYY"
        c_date.alignment = Alignment(horizontal="center")
        c_date.font = body_font

        ws.cell(row=row_idx, column=2).font = body_font

        c_type = ws.cell(row=row_idx, column=3)
        c_type.alignment = Alignment(horizontal="center")
        c_type.font = credit_font if tx.is_credit else debit_font

        c_val = ws.cell(row=row_idx, column=4)
        c_val.number_format = '#,##0.00;[Red]-#,##0.00'
        c_val.alignment = Alignment(horizontal="right")
        c_val.font = credit_font if tx.is_credit else debit_font

        for extra_c in (5, 6, 7, 8):
            ws.cell(row=row_idx, column=extra_c).font = body_font

    widths = [13, 62, 12, 16, 16, 10, 11, 16]
    for col_idx, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = w

    # Aba 2: Resumo
    ws_sum = wb.create_sheet("Resumo")
    ws_sum.append(["Campo", "Valor"])
    for col_idx in (1, 2):
        c = ws_sum.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font

    summary_rows = [
        ("Banco", f"{statement.bank_name} ({statement.bank_id})"),
        ("Agência", statement.branch_id or "—"),
        ("Conta", statement.acct_id or "—"),
        ("Período", f"{statement.effective_dt_start.strftime('%d/%m/%Y')} a {statement.effective_dt_end.strftime('%d/%m/%Y')}"),
        ("Quantidade de Lançamentos", statement.count),
        ("Total de Créditos (R$)", float(statement.total_credits)),
        ("Total de Débitos (R$)", float(-statement.total_debits)),
        ("Saldo Líquido do Período (R$)", float(statement.net_amount)),
    ]
    if statement.opening_balance is not None:
        summary_rows.append(("Saldo Inicial Declarado (R$)", float(statement.opening_balance)))
    if statement.closing_balance is not None:
        summary_rows.append(("Saldo Final Declarado (R$)", float(statement.closing_balance)))

    for r_i, (label, val) in enumerate(summary_rows, start=2):
        ws_sum.append([label, val])
        ws_sum.cell(row=r_i, column=1).font = Font(name="Segoe UI", size=10, bold=True)
        val_cell = ws_sum.cell(row=r_i, column=2)
        val_cell.font = body_font
        if isinstance(val, float):
            val_cell.number_format = '#,##0.00;[Red]-#,##0.00'

    ws_sum.column_dimensions["A"].width = 32
    ws_sum.column_dimensions["B"].width = 36

    out = Path(output_xlsx)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    return str(out)


def export_statement_to_csv(statement: OFXStatement, output_csv: str, delimiter: str = ";") -> str:
    """Exporta um OFXStatement para CSV padrão brasileiro (UTF-8 BOM, separador ';', vírgula decimal)."""
    statement.assign_unique_fitids(force=False)
    out = Path(output_csv)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=delimiter)
        writer.writerow(["Data", "Descricao", "Tipo", "Valor", "FITID", "Banco", "Agencia", "Conta"])
        for tx in statement.transactions:
            writer.writerow(
                [
                    tx.date.strftime("%d/%m/%Y"),
                    tx.memo,
                    tx.type_code,
                    format_brl(tx.amount),
                    tx.fitid,
                    statement.bank_id,
                    statement.branch_id,
                    statement.acct_id,
                ]
            )
    return str(out)


def _read_all_tabular_rows(file_path: str) -> tuple[list[str], list[list[Any]]]:
    p = Path(file_path)
    if not p.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {file_path}")
    ext = p.suffix.lower()

    if ext in (".xlsx", ".xlsm"):
        wb = openpyxl.load_workbook(str(p), data_only=True, read_only=True)
        try:
            ws = wb.active
            raw_rows = [list(r) for r in ws.iter_rows(values_only=True) if any(v is not None and str(v).strip() for v in r)]
        finally:
            wb.close()
    elif ext in (".csv", ".txt"):
        raw_bytes = p.read_bytes()
        text = ""
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = raw_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        sample = text[:4096]
        delim = ";"
        if sample.count(";") >= sample.count(",") and sample.count(";") >= sample.count("\t"):
            delim = ";"
        elif sample.count("\t") > sample.count(","):
            delim = "\t"
        else:
            delim = ","
        reader = csv.reader(text.splitlines(), delimiter=delim)
        raw_rows = [row for row in reader if any(str(c).strip() for c in row)]
    else:
        raise ValueError(f"Formato de planilha não suportado: {ext}")

    if not raw_rows:
        return ([], [])

    headers = [str(c).strip() if c is not None and str(c).strip() else f"Coluna {i + 1}" for i, c in enumerate(raw_rows[0])]
    data_rows = raw_rows[1:]
    return (headers, data_rows)


def read_tabular_preview(file_path: str, max_rows: int = 30) -> dict[str, Any]:
    """Lê cabeçalhos, amostra de linhas e sugere automaticamente o mapeamento das colunas financeiras."""
    headers, data_rows = _read_all_tabular_rows(file_path)

    def _guess(patterns: tuple[str, ...]) -> int:
        for idx, h in enumerate(headers):
            hl = h.lower()
            if any(pat in hl for pat in patterns):
                return idx
        return -1

    return {
        "headers": headers,
        "sample_rows": data_rows[:max_rows],
        "total_rows": len(data_rows),
        "suggested": {
            "date": _guess(("data", "dt", "emiss", "moviment")),
            "memo": _guess(("descr", "hist", "memo", "lanc", "lanç", "moviment", "favorec")),
            "amount": _guess(("valor", "montante", "quantia", "amount", "trnamt")),
            "credit": _guess(("créd", "cred", "entrad")),
            "debit": _guess(("déb", "deb", "saíd", "said")),
            "type": _guess(("tipo", "c/d", "d/c", "natureza")),
        },
    }


def import_statement_from_tabular(
    file_path: str,
    col_date: int,
    col_memo: int,
    col_amount: int | None = None,
    col_credit: int | None = None,
    col_debit: int | None = None,
    col_type: int | None = None,
    bank_id: str = "000",
    bank_name: str = "Planilha Importada",
    branch_id: str = "",
    acct_id: str = "00000-0",
) -> OFXStatement:
    """Converte uma planilha Excel (.xlsx) ou CSV em OFXStatement pronto para exportar OFX."""
    headers, data_rows = _read_all_tabular_rows(file_path)
    stmt = OFXStatement(
        bank_id=bank_id.strip() or "000",
        bank_name=bank_name.strip() or "Planilha Importada",
        branch_id=branch_id.strip(),
        acct_id=acct_id.strip() or "00000-0",
        source_file=str(file_path),
        parser_id="excel_csv_import",
        parser_label="Importação Excel / CSV",
    )

    if not headers or not data_rows:
        stmt.warnings.append("A planilha selecionada não possui linhas de dados.")
        return stmt

    skipped = 0
    for row in data_rows:
        def _cell(idx: int | None) -> Any:
            if idx is None or idx < 0 or idx >= len(row):
                return None
            return row[idx]

        dt_val = parse_br_date(_cell(col_date))
        if dt_val is None:
            skipped += 1
            continue

        memo_raw = _cell(col_memo)
        memo = str(memo_raw).strip() if memo_raw is not None else ""

        amt: Decimal | None = None
        if col_credit is not None and col_credit >= 0 and col_debit is not None and col_debit >= 0:
            c_val = parse_br_amount(_cell(col_credit))
            d_val = parse_br_amount(_cell(col_debit))
            if c_val is not None and c_val != 0:
                amt = abs(c_val)
            elif d_val is not None and d_val != 0:
                amt = -abs(d_val)
        elif col_amount is not None and col_amount >= 0:
            amt = parse_br_amount(_cell(col_amount))

        if amt is None or amt == 0:
            skipped += 1
            continue

        trntype = ""
        if col_type is not None and col_type >= 0:
            t_raw = str(_cell(col_type) or "").strip().upper()
            if t_raw.startswith("D") or "SAID" in t_raw or "SAÍD" in t_raw:
                trntype = "DEBIT"
                amt = -abs(amt)
            elif t_raw.startswith("C") or "ENTRAD" in t_raw:
                trntype = "CREDIT"
                amt = abs(amt)

        stmt.transactions.append(
            OFXTransaction(
                date=dt_val,
                amount=amt,
                memo=memo or "LANCAMENTO",
                trntype=trntype,
            )
        )

    if stmt.transactions:
        stmt.dt_start = min(tx.date for tx in stmt.transactions)
        stmt.dt_end = max(tx.date for tx in stmt.transactions)
        stmt.assign_unique_fitids(force=True)
    else:
        stmt.warnings.append("Nenhum lançamento válido pôde ser importado com o mapeamento de colunas selecionado.")

    if skipped > 0 and stmt.transactions:
        stmt.warnings.append(f"{skipped} linha(s) ignorada(s) por não conterem data ou valor monetário válido.")

    return stmt

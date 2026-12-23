"""Módulo OFX do Editor PDF AA Santos — Modelos, Conversores e Parsers Modulares por Banco."""

from editor_pdf_diego.core.ofx.models import (
    OFXStatement,
    OFXTransaction,
    PDFParseError,
    PDFScannedError,
    apply_memo_replacement_rules,
    find_duplicate_transactions,
    merge_ofx_statements,
    parse_br_amount,
    parse_br_date,
    sanitize_ofx_memo,
    standardize_ofx_memo,
)
from editor_pdf_diego.core.ofx.reader import parse_ofx_file, parse_ofx_text
from editor_pdf_diego.core.ofx.writer import statement_to_ofx_text, write_ofx_file
from editor_pdf_diego.core.ofx.excel_csv import (
    export_statement_to_csv,
    export_statement_to_excel,
    import_statement_from_tabular,
    read_tabular_preview,
)

__all__ = [
    "OFXTransaction",
    "OFXStatement",
    "PDFParseError",
    "PDFScannedError",
    "parse_br_amount",
    "parse_br_date",
    "sanitize_ofx_memo",
    "standardize_ofx_memo",
    "apply_memo_replacement_rules",
    "find_duplicate_transactions",
    "merge_ofx_statements",
    "parse_ofx_file",
    "parse_ofx_text",
    "statement_to_ofx_text",
    "write_ofx_file",
    "export_statement_to_csv",
    "export_statement_to_excel",
    "import_statement_from_tabular",
    "read_tabular_preview",
]

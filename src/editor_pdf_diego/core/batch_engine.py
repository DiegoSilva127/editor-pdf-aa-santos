"""Motor de Processamento em Lote (Batch): executa 14 operações simultâneas com progresso, cancelamento e relatório."""

from __future__ import annotations

import csv
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from editor_pdf_diego.core.convert_engine import (
    create_pdf_from_files,
    pdf_to_excel,
    pdf_to_html,
    pdf_to_images,
    pdf_to_markdown,
    pdf_to_pdfa,
    pdf_to_powerpoint,
    pdf_to_rtf,
    pdf_to_text,
    pdf_to_word,
)
from editor_pdf_diego.core.document_engine import PDFDocumentSession
from editor_pdf_diego.core.edit_engine import (
    add_background,
    add_bates_numbering,
    add_header_footer,
    add_watermark,
)
from editor_pdf_diego.core.form_engine import list_form_fields
from editor_pdf_diego.core.ocr_engine import ocr_document_to_searchable
from editor_pdf_diego.core.page_engine import (
    crop_pages,
    delete_blank_pages,
    split_by_page_count,
)
from editor_pdf_diego.core.security_engine import (
    build_permissions_flags,
    compress_pdf,
    encrypt_pdf,
    sign_pdf_pkcs12,
)


@dataclass
class BatchItemResult:
    input_path: str
    output_paths: list[str] = field(default_factory=list)
    success: bool = True
    message: str = "Concluído"


@dataclass
class BatchJobReport:
    operation: str
    total: int
    succeeded: int
    failed: int
    cancelled: bool
    items: list[BatchItemResult] = field(default_factory=list)


def run_batch_operation(
    operation: str,
    input_files: list[str],
    output_dir: str,
    options: dict[str, Any] | None = None,
    progress_cb: Callable[[int, int, str, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> BatchJobReport:
    """Executa operações em lote em múltiplos arquivos.

    Operações suportadas:
      convert, create, compress, ocr, watermark, background, header_footer,
      bates, encrypt, crop, split, delete_blank_pages, extract_data, sign
    """
    opts = options or {}
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    results: list[BatchItemResult] = []
    cancelled = False
    total = len(input_files)

    # Caso especial: extração de dados consolidada em CSV
    extracted_rows: list[list[str]] = []
    # Caso especial: numeração Bates contínua entre documentos
    bates_counter = int(opts.get("start_number", 1))

    # Caso especial: criar único PDF combinado em lote
    if operation == "create" and opts.get("combine_single", False):
        out_file = str(out_root / (opts.get("combined_name") or "Lote_Combinado.pdf"))
        try:
            create_pdf_from_files(input_files, out_file)
            results.append(BatchItemResult(input_path=f"{total} arquivo(s)", output_paths=[out_file], success=True, message="PDF combinado criado"))
        except Exception as exc:
            results.append(BatchItemResult(input_path=f"{total} arquivo(s)", success=False, message=str(exc)))
        if progress_cb:
            progress_cb(total, total, "Concluído", "OK")
        ok = sum(1 for r in results if r.success)
        return BatchJobReport(operation=operation, total=total, succeeded=ok, failed=len(results) - ok, cancelled=False, items=results)

    for idx, fp in enumerate(input_files):
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
            break
        p = Path(fp)
        if progress_cb:
            progress_cb(idx, total, p.name, f"Processando {p.name}...")

        try:
            out_paths: list[str] = []
            msg = "Concluído"

            if operation == "convert":
                fmt = str(opts.get("format", "docx")).lower().lstrip(".")
                if fmt == "docx":
                    dest = str(out_root / f"{p.stem}.docx")
                    pdf_to_word(fp, dest)
                    out_paths = [dest]
                elif fmt == "xlsx":
                    dest = str(out_root / f"{p.stem}.xlsx")
                    pdf_to_excel(fp, dest)
                    out_paths = [dest]
                elif fmt == "pptx":
                    dest = str(out_root / f"{p.stem}.pptx")
                    pdf_to_powerpoint(fp, dest)
                    out_paths = [dest]
                elif fmt in ("png", "jpg", "jpeg", "tiff", "bmp", "webp"):
                    sub = out_root / p.stem
                    out_paths = pdf_to_images(fp, str(sub), fmt=fmt, dpi=int(opts.get("dpi", 180)))
                elif fmt == "txt":
                    dest = str(out_root / f"{p.stem}.txt")
                    pdf_to_text(fp, dest)
                    out_paths = [dest]
                elif fmt == "html":
                    dest = str(out_root / f"{p.stem}.html")
                    pdf_to_html(fp, dest)
                    out_paths = [dest]
                elif fmt == "md":
                    dest = str(out_root / f"{p.stem}.md")
                    pdf_to_markdown(fp, dest)
                    out_paths = [dest]
                elif fmt == "rtf":
                    dest = str(out_root / f"{p.stem}.rtf")
                    pdf_to_rtf(fp, dest)
                    out_paths = [dest]
                elif fmt in ("pdfa", "pdf/a-1b", "pdf/a-2b", "pdf/a-2u", "pdf/a-3b"):
                    std_map = {
                        "pdfa": str(opts.get("pdfa_standard", "PDF/A-2b")),
                        "pdf/a-1b": "PDF/A-1b",
                        "pdf/a-2b": "PDF/A-2b",
                        "pdf/a-2u": "PDF/A-2u",
                        "pdf/a-3b": "PDF/A-3b",
                    }
                    std = std_map.get(fmt, "PDF/A-2b")
                    dest = str(out_root / f"{p.stem}_PDFA.pdf")
                    pdf_to_pdfa(fp, dest, standard=std)
                    out_paths = [dest]
                    msg = f"Convertido para {std}"
                else:
                    raise ValueError(f"Formato de conversão não suportado: {fmt}")

            elif operation == "create":
                dest = str(out_root / f"{p.stem}.pdf")
                create_pdf_from_files([fp], dest)
                out_paths = [dest]

            elif operation == "compress":
                dest = str(out_root / f"{p.stem}_comprimido.pdf")
                res = compress_pdf(fp, dest, profile=str(opts.get("profile", "medium")))
                out_paths = [dest]
                msg = f"Reduzido em {res.saved_percent:.1f}%"

            elif operation == "ocr":
                dest = str(out_root / f"{p.stem}_ocr.pdf")
                sess = PDFDocumentSession.open(fp)
                try:
                    summary = ocr_document_to_searchable(
                        sess,
                        dpi=int(opts.get("dpi", 200)),
                        language=str(opts.get("language", "pt")),
                        deskew=bool(opts.get("deskew", False)),
                        enhance=bool(opts.get("enhance", True)),
                    )
                    sess.save(dest)
                    out_paths = [dest]
                    msg = f"{summary.total_lines} linhas reconhecidas"
                finally:
                    sess.close()

            elif operation == "watermark":
                dest = str(out_root / f"{p.stem}_marca_dagua.pdf")
                sess = PDFDocumentSession.open(fp)
                try:
                    add_watermark(
                        sess,
                        text=str(opts.get("text", "CONFIDENCIAL")),
                        image_path=opts.get("image_path"),
                        font_size=float(opts.get("font_size", 46.0)),
                        color_rgb=tuple(opts.get("color_rgb", (0.5, 0.5, 0.5))),
                        opacity=float(opts.get("opacity", 0.3)),
                        angle=float(opts.get("angle", 45.0)),
                        tile=bool(opts.get("tile", False)),
                    )
                    sess.save(dest)
                    out_paths = [dest]
                finally:
                    sess.close()

            elif operation == "background":
                dest = str(out_root / f"{p.stem}_fundo.pdf")
                sess = PDFDocumentSession.open(fp)
                try:
                    add_background(
                        sess,
                        color_rgb=tuple(opts["color_rgb"]) if opts.get("color_rgb") else None,
                        image_path=opts.get("image_path"),
                        opacity=float(opts.get("opacity", 1.0)),
                    )
                    sess.save(dest)
                    out_paths = [dest]
                finally:
                    sess.close()

            elif operation == "header_footer":
                dest = str(out_root / f"{p.stem}_cabecalho_rodape.pdf")
                sess = PDFDocumentSession.open(fp)
                try:
                    add_header_footer(
                        sess,
                        top_left=str(opts.get("top_left", "")),
                        top_center=str(opts.get("top_center", "")),
                        top_right=str(opts.get("top_right", "")),
                        bottom_left=str(opts.get("bottom_left", "")),
                        bottom_center=str(opts.get("bottom_center", "Página <<Página>> de <<Total>>")),
                        bottom_right=str(opts.get("bottom_right", "")),
                        font_size=float(opts.get("font_size", 9.5)),
                    )
                    sess.save(dest)
                    out_paths = [dest]
                finally:
                    sess.close()

            elif operation == "bates":
                dest = str(out_root / f"{p.stem}_bates.pdf")
                sess = PDFDocumentSession.open(fp)
                try:
                    bates_counter = add_bates_numbering(
                        sess,
                        prefix=str(opts.get("prefix", "DOC-")),
                        suffix=str(opts.get("suffix", "")),
                        digits=int(opts.get("digits", 6)),
                        start_number=bates_counter,
                        position=str(opts.get("position", "bottom_right")),
                    )
                    sess.save(dest)
                    out_paths = [dest]
                    msg = f"Próximo Bates: {bates_counter}"
                finally:
                    sess.close()

            elif operation == "encrypt":
                dest = str(out_root / f"{p.stem}_protegido.pdf")
                perms = build_permissions_flags(
                    allow_print_high=bool(opts.get("allow_print_high", True)),
                    allow_copy=bool(opts.get("allow_copy", False)),
                    allow_modify=bool(opts.get("allow_modify", False)),
                )
                encrypt_pdf(
                    fp,
                    dest,
                    user_password=str(opts.get("user_password", "")),
                    owner_password=str(opts.get("owner_password", "")),
                    permissions=perms,
                )
                out_paths = [dest]

            elif operation == "crop":
                dest = str(out_root / f"{p.stem}_recortado.pdf")
                margins = tuple(float(x) for x in opts.get("margins", (20.0, 20.0, 20.0, 20.0)))
                sess = PDFDocumentSession.open(fp)
                try:
                    crop_pages(sess, range(sess.page_count), margins=margins)
                    sess.save(dest)
                    out_paths = [dest]
                finally:
                    sess.close()

            elif operation == "split":
                sub = out_root / p.stem
                out_paths = split_by_page_count(fp, int(opts.get("pages_per_file", 1)), str(sub))
                msg = f"Dividido em {len(out_paths)} parte(s)"

            elif operation == "delete_blank_pages":
                dest = str(out_root / f"{p.stem}_sem_brancas.pdf")
                sess = PDFDocumentSession.open(fp)
                try:
                    removed = delete_blank_pages(sess)
                    sess.save(dest)
                    out_paths = [dest]
                    msg = f"{len(removed)} página(s) em branco removida(s)"
                finally:
                    sess.close()

            elif operation == "extract_data":
                sess = PDFDocumentSession.open(fp)
                try:
                    flds = list_form_fields(sess)
                    if flds:
                        for f in flds:
                            extracted_rows.append([p.name, f.name, f.field_type, str(f.value or "")])
                    else:
                        snippet = sess.extract_all_text().replace("\n", " ")[:400]
                        extracted_rows.append([p.name, "(texto)", "document", snippet])
                    msg = f"{len(flds)} campo(s) extraído(s)"
                finally:
                    sess.close()

            elif operation == "sign":
                dest = str(out_root / f"{p.stem}_assinado.pdf")
                sign_pdf_pkcs12(
                    fp,
                    dest,
                    pfx_path=str(opts["pfx_path"]),
                    pfx_password=str(opts.get("pfx_password", "")),
                    reason=str(opts.get("reason", "Assinatura em lote")),
                    location=str(opts.get("location", "Brasil")),
                    visible=bool(opts.get("visible", True)),
                )
                out_paths = [dest]
            else:
                raise ValueError(f"Operação em lote desconhecida: {operation}")

            results.append(BatchItemResult(input_path=fp, output_paths=out_paths, success=True, message=msg))
        except Exception as exc:
            results.append(BatchItemResult(input_path=fp, success=False, message=str(exc)))

    if operation == "extract_data" and extracted_rows:
        csv_out = out_root / "dados_extraidos_lote.csv"
        with open(csv_out, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f, delimiter=";")
            writer.writerow(["Arquivo", "Campo", "Tipo", "Valor / Prévia"])
            writer.writerows(extracted_rows)
        if results:
            results[0].output_paths.append(str(csv_out))

    if progress_cb:
        progress_cb(len(results), total, "Finalizado", "Cancelado" if cancelled else "Concluído")

    succeeded = sum(1 for r in results if r.success)
    return BatchJobReport(
        operation=operation,
        total=total,
        succeeded=succeeded,
        failed=len(results) - succeeded,
        cancelled=cancelled,
        items=results,
    )

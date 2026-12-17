"""Motor de Comparação de PDFs: análise textual e visual página a página com geração de relatório."""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from pathlib import Path

import fitz  # PyMuPDF
import numpy as np

from editor_pdf_diego import APP_NAME


@dataclass
class PageDiffDetail:
    page_number: int  # 1-based
    status: str  # "igual" | "modificada" | "adicionada" | "removida"
    added_lines: list[str] = field(default_factory=list)
    removed_lines: list[str] = field(default_factory=list)
    visual_diff_percent: float = 0.0


@dataclass
class ComparisonReport:
    old_file: str
    new_file: str
    old_pages: int
    new_pages: int
    total_differences: int
    page_diffs: list[PageDiffDetail] = field(default_factory=list)


def compare_pdfs(old_pdf: str, new_pdf: str, render_dpi: int = 96) -> ComparisonReport:
    """Compara dois PDFs página a página combinando diff textual e diff visual de pixels."""
    doc_old = fitz.open(old_pdf)
    doc_new = fitz.open(new_pdf)
    page_diffs: list[PageDiffDetail] = []
    total_diffs = 0

    try:
        max_pages = max(len(doc_old), len(doc_new))
        for idx in range(max_pages):
            has_old = idx < len(doc_old)
            has_new = idx < len(doc_new)

            if has_old and not has_new:
                removed = [ln.strip() for ln in doc_old[idx].get_text("text").splitlines() if ln.strip()]
                page_diffs.append(
                    PageDiffDetail(
                        page_number=idx + 1,
                        status="removida",
                        removed_lines=removed[:40],
                        visual_diff_percent=100.0,
                    )
                )
                total_diffs += max(1, len(removed))
                continue

            if has_new and not has_old:
                added = [ln.strip() for ln in doc_new[idx].get_text("text").splitlines() if ln.strip()]
                page_diffs.append(
                    PageDiffDetail(
                        page_number=idx + 1,
                        status="adicionada",
                        added_lines=added[:40],
                        visual_diff_percent=100.0,
                    )
                )
                total_diffs += max(1, len(added))
                continue

            old_lines = [ln.strip() for ln in doc_old[idx].get_text("text").splitlines() if ln.strip()]
            new_lines = [ln.strip() for ln in doc_new[idx].get_text("text").splitlines() if ln.strip()]

            added: list[str] = []
            removed: list[str] = []
            matcher = difflib.SequenceMatcher(None, old_lines, new_lines)
            for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                if tag in ("replace", "delete"):
                    removed.extend(old_lines[i1:i2])
                if tag in ("replace", "insert"):
                    added.extend(new_lines[j1:j2])

            # Comparação visual por amostragem de pixels
            pix1 = doc_old[idx].get_pixmap(dpi=render_dpi, colorspace=fitz.csGRAY, alpha=False)
            pix2 = doc_new[idx].get_pixmap(dpi=render_dpi, colorspace=fitz.csGRAY, alpha=False)
            arr1 = np.frombuffer(pix1.samples, dtype=np.uint8).reshape(pix1.height, pix1.width)
            arr2 = np.frombuffer(pix2.samples, dtype=np.uint8).reshape(pix2.height, pix2.width)
            h = min(arr1.shape[0], arr2.shape[0])
            w = min(arr1.shape[1], arr2.shape[1])
            diff_pct = float(np.mean(np.abs(arr1[:h, :w].astype(np.int16) - arr2[:h, :w].astype(np.int16)) > 18) * 100.0)
            if arr1.shape != arr2.shape:
                diff_pct = max(diff_pct, 5.0)

            has_change = bool(added or removed or diff_pct > 0.15)
            status = "modificada" if has_change else "igual"
            if has_change:
                total_diffs += max(1, len(added) + len(removed))

            page_diffs.append(
                PageDiffDetail(
                    page_number=idx + 1,
                    status=status,
                    added_lines=added,
                    removed_lines=removed,
                    visual_diff_percent=round(diff_pct, 2),
                )
            )

        return ComparisonReport(
            old_file=old_pdf,
            new_file=new_pdf,
            old_pages=len(doc_old),
            new_pages=len(doc_new),
            total_differences=total_diffs,
            page_diffs=page_diffs,
        )
    finally:
        doc_old.close()
        doc_new.close()


def generate_comparison_report_pdf(report: ComparisonReport, output_pdf: str) -> str:
    """Gera um PDF de relatório visual destacando todas as diferenças encontradas entre os dois documentos."""
    doc = fitz.open()
    page = doc.new_page(width=595.28, height=841.89)
    page.insert_text((45, 52), "Relatório de Comparação de PDFs", fontsize=18, fontname="helv", color=(0.1, 0.25, 0.55))
    page.insert_text((45, 74), f"Gerado por {APP_NAME}", fontsize=9.5, fontname="helv", color=(0.4, 0.4, 0.4))
    page.insert_text((45, 96), f"Arquivo Antigo: {Path(report.old_file).name} ({report.old_pages} pág.)", fontsize=10, fontname="helv")
    page.insert_text((45, 112), f"Arquivo Novo:   {Path(report.new_file).name} ({report.new_pages} pág.)", fontsize=10, fontname="helv")
    page.insert_text(
        (45, 132),
        f"Total de alterações detectadas: {report.total_differences}",
        fontsize=11,
        fontname="helv",
        color=(0.75, 0.15, 0.15) if report.total_differences else (0.1, 0.55, 0.2),
    )

    y = 160.0
    for pd in report.page_diffs:
        if y > 760:
            page = doc.new_page(width=595.28, height=841.89)
            y = 50.0
        col = (0.1, 0.55, 0.2) if pd.status == "igual" else (0.78, 0.35, 0.05)
        page.insert_text(
            (45, y),
            f"Página {pd.page_number}: {pd.status.upper()}  (diferença visual: {pd.visual_diff_percent:.2f}%)",
            fontsize=10.5,
            fontname="helv",
            color=col,
        )
        y += 16
        for rem in pd.removed_lines[:8]:
            if y > 775:
                page = doc.new_page(width=595.28, height=841.89)
                y = 50.0
            page.insert_text((58, y), f"- {rem[:95]}", fontsize=9, fontname="helv", color=(0.75, 0.12, 0.12))
            y += 13
        for add in pd.added_lines[:8]:
            if y > 775:
                page = doc.new_page(width=595.28, height=841.89)
                y = 50.0
            page.insert_text((58, y), f"+ {add[:95]}", fontsize=9, fontname="helv", color=(0.08, 0.52, 0.18))
            y += 13
        y += 8

    Path(output_pdf).parent.mkdir(parents=True, exist_ok=True)
    doc.save(output_pdf, garbage=3, deflate=True)
    doc.close()
    return output_pdf

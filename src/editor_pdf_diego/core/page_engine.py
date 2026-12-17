"""Motor de organização de páginas: inserir, excluir, extrair, dividir, mesclar, girar, recortar, reordenar e achatar."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Iterable

import fitz  # PyMuPDF
import numpy as np

from editor_pdf_diego import APP_NAME, APP_VERSION
from editor_pdf_diego.core.document_engine import PDFDocumentSession


def parse_page_ranges(range_str: str, total_pages: int) -> list[int]:
    """Converte string como '1-3, 5, 7-9', 'todas', 'pares', 'ímpares' em índices 0-based únicos ordenados."""
    if total_pages <= 0:
        return []
    cleaned = (range_str or "").strip().lower()
    if not cleaned or cleaned in ("all", "todas", "todos", "*"):
        return list(range(total_pages))
    if cleaned in ("even", "pares", "par"):
        return [i for i in range(total_pages) if (i + 1) % 2 == 0]
    if cleaned in ("odd", "impares", "ímpares", "impar", "ímpar"):
        return [i for i in range(total_pages) if (i + 1) % 2 == 1]

    indices: list[int] = []
    seen: set[int] = set()
    for part in cleaned.replace(";", ",").split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            a_s, b_s = token.split("-", 1)
            a = max(1, int(a_s.strip())) if a_s.strip() else 1
            b = min(total_pages, int(b_s.strip())) if b_s.strip() else total_pages
            step = 1 if a <= b else -1
            for p in range(a, b + step, step):
                idx = p - 1
                if 0 <= idx < total_pages and idx not in seen:
                    seen.add(idx)
                    indices.append(idx)
        else:
            idx = int(token) - 1
            if 0 <= idx < total_pages and idx not in seen:
                seen.add(idx)
                indices.append(idx)
    return indices


def reorder_pages(session: PDFDocumentSession, new_order: list[int]) -> None:
    """Reordena páginas do documento conforme a lista de índices 0-based fornecida."""
    if len(new_order) != session.page_count or sorted(new_order) != list(range(session.page_count)):
        raise ValueError("A nova ordem deve conter exatamente todos os índices das páginas do documento.")
    session.push_undo_state()
    session.doc.select(new_order)


def insert_blank_page(
    session: PDFDocumentSession,
    at_index: int = -1,
    width: float = 595.28,
    height: float = 841.89,
    count: int = 1,
) -> None:
    session.push_undo_state()
    pos = session.page_count if at_index < 0 or at_index > session.page_count else at_index
    for offset in range(max(1, count)):
        session.doc.new_page(pno=pos + offset, width=width, height=height)


def insert_pages_from_pdf(
    session: PDFDocumentSession,
    source_pdf_path: str,
    at_index: int = -1,
    page_indices: list[int] | None = None,
    password: str | None = None,
) -> int:
    src = fitz.open(source_pdf_path)
    try:
        if src.needs_pass:
            if not password or not src.authenticate(password):
                raise PermissionError("O PDF de origem exige senha para inserção.")
        total = len(src)
        indices = page_indices if page_indices is not None else list(range(total))
        if not indices:
            return 0
        session.push_undo_state()
        pos = session.page_count if at_index < 0 or at_index > session.page_count else at_index
        for offset, pno in enumerate(indices):
            if 0 <= pno < total:
                session.doc.insert_pdf(src, from_page=pno, to_page=pno, start_at=pos + offset)
        return len(indices)
    finally:
        src.close()


def insert_pages_from_images(
    session: PDFDocumentSession,
    image_paths: list[str],
    at_index: int = -1,
) -> int:
    if not image_paths:
        return 0
    session.push_undo_state()
    pos = session.page_count if at_index < 0 or at_index > session.page_count else at_index
    inserted = 0
    for img_path in image_paths:
        p = Path(img_path)
        if not p.exists():
            continue
        img_doc = fitz.open(str(p))
        try:
            pdf_bytes = img_doc.convert_to_pdf()
        finally:
            img_doc.close()
        single_pdf = fitz.open("pdf", pdf_bytes)
        try:
            session.doc.insert_pdf(single_pdf, start_at=pos + inserted)
            inserted += 1
        finally:
            single_pdf.close()
    return inserted


def delete_pages(session: PDFDocumentSession, page_indices: Iterable[int]) -> int:
    targets = sorted({i for i in page_indices if 0 <= i < session.page_count}, reverse=True)
    if not targets:
        return 0
    if len(targets) >= session.page_count:
        raise ValueError("Não é possível excluir todas as páginas do documento. Mantenha pelo menos uma página.")
    session.push_undo_state()
    for pno in targets:
        session.doc.delete_page(pno)
    return len(targets)


def detect_blank_pages(session: PDFDocumentSession, white_ratio_threshold: float = 0.995) -> list[int]:
    """Detecta páginas em branco (sem texto e visualmente quase 100% brancas)."""
    blanks: list[int] = []
    for pno in range(session.page_count):
        page = session.doc[pno]
        if page.get_text("text").strip():
            continue
        if list(page.annots() or []) or list(page.widgets() or []):
            continue
        pix = page.get_pixmap(matrix=fitz.Matrix(0.35, 0.35), colorspace=fitz.csGRAY, alpha=False)
        arr = np.frombuffer(pix.samples, dtype=np.uint8)
        if arr.size == 0:
            blanks.append(pno)
            continue
        white_ratio = float(np.mean(arr >= 248))
        if white_ratio >= white_ratio_threshold:
            blanks.append(pno)
    return blanks


def delete_blank_pages(session: PDFDocumentSession, white_ratio_threshold: float = 0.995) -> list[int]:
    blanks = detect_blank_pages(session, white_ratio_threshold=white_ratio_threshold)
    if not blanks:
        return []
    # Mantém pelo menos 1 página caso o documento inteiro esteja em branco
    if len(blanks) >= session.page_count:
        blanks = blanks[1:]
    if blanks:
        delete_pages(session, blanks)
    return blanks


def extract_pages(
    session: PDFDocumentSession,
    page_indices: list[int],
    output_path: str,
    separate_files: bool = False,
    delete_after: bool = False,
) -> list[str]:
    valid = [i for i in page_indices if 0 <= i < session.page_count]
    if not valid:
        raise ValueError("Selecione pelo menos uma página válida para extração.")
    out_paths: list[str] = []
    out = Path(output_path)

    if separate_files:
        out_dir = out if out.is_dir() or not out.suffix else out.parent
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = Path(session.display_name).stem
        for pno in valid:
            new_doc = fitz.open()
            new_doc.insert_pdf(session.doc, from_page=pno, to_page=pno)
            dest = out_dir / f"{stem}_pag_{pno + 1}.pdf"
            new_doc.save(str(dest), garbage=3, deflate=True)
            new_doc.close()
            out_paths.append(str(dest))
    else:
        out.parent.mkdir(parents=True, exist_ok=True)
        new_doc = fitz.open()
        for pno in valid:
            new_doc.insert_pdf(session.doc, from_page=pno, to_page=pno)
        new_doc.save(str(out), garbage=3, deflate=True)
        new_doc.close()
        out_paths.append(str(out))

    if delete_after and len(valid) < session.page_count:
        delete_pages(session, valid)
    return out_paths


def split_by_page_count(pdf_path: str, pages_per_file: int, output_dir: str) -> list[str]:
    pages_per_file = max(1, pages_per_file)
    src = fitz.open(pdf_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(pdf_path).stem
    outputs: list[str] = []
    try:
        total = len(src)
        part = 1
        for start in range(0, total, pages_per_file):
            end = min(total - 1, start + pages_per_file - 1)
            chunk = fitz.open()
            chunk.insert_pdf(src, from_page=start, to_page=end)
            dest = out_dir / f"{stem}_parte_{part:02d}.pdf"
            chunk.save(str(dest), garbage=3, deflate=True)
            chunk.close()
            outputs.append(str(dest))
            part += 1
    finally:
        src.close()
    return outputs


def split_by_max_size_mb(pdf_path: str, max_mb: float, output_dir: str) -> list[str]:
    max_bytes = max(50_000, int(max_mb * 1024 * 1024))
    src = fitz.open(pdf_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(pdf_path).stem
    outputs: list[str] = []
    try:
        current = fitz.open()
        part = 1
        for pno in range(len(src)):
            trial = fitz.open()
            if len(current) > 0:
                trial.insert_pdf(current)
            trial.insert_pdf(src, from_page=pno, to_page=pno)
            size_now = len(trial.tobytes(garbage=3, deflate=True))
            if len(current) > 0 and size_now > max_bytes:
                dest = out_dir / f"{stem}_parte_{part:02d}.pdf"
                current.save(str(dest), garbage=3, deflate=True)
                current.close()
                outputs.append(str(dest))
                part += 1
                current = fitz.open()
                current.insert_pdf(src, from_page=pno, to_page=pno)
                trial.close()
            else:
                current.close()
                current = trial
        if len(current) > 0:
            dest = out_dir / f"{stem}_parte_{part:02d}.pdf"
            current.save(str(dest), garbage=3, deflate=True)
            outputs.append(str(dest))
        current.close()
    finally:
        src.close()
    return outputs


def split_by_bookmarks(pdf_path: str, output_dir: str) -> list[str]:
    src = fitz.open(pdf_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(pdf_path).stem
    outputs: list[str] = []
    try:
        toc = [item for item in src.get_toc(simple=True) if item[0] == 1]
        if not toc:
            return split_by_page_count(pdf_path, max(1, len(src)), output_dir)
        total = len(src)
        for idx, entry in enumerate(toc):
            title = "".join(c if c.isalnum() or c in "-_ " else "_" for c in entry[1]).strip() or f"secao_{idx + 1}"
            start = max(0, entry[2] - 1)
            end = (toc[idx + 1][2] - 2) if idx + 1 < len(toc) else (total - 1)
            end = max(start, min(total - 1, end))
            chunk = fitz.open()
            chunk.insert_pdf(src, from_page=start, to_page=end)
            dest = out_dir / f"{stem}_{idx + 1:02d}_{title[:40]}.pdf"
            chunk.save(str(dest), garbage=3, deflate=True)
            chunk.close()
            outputs.append(str(dest))
    finally:
        src.close()
    return outputs


def split_by_ranges(pdf_path: str, ranges_list: list[str], output_dir: str) -> list[str]:
    src = fitz.open(pdf_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(pdf_path).stem
    outputs: list[str] = []
    try:
        for idx, rstr in enumerate(ranges_list, start=1):
            indices = parse_page_ranges(rstr, len(src))
            if not indices:
                continue
            chunk = fitz.open()
            for pno in indices:
                chunk.insert_pdf(src, from_page=pno, to_page=pno)
            dest = out_dir / f"{stem}_intervalo_{idx:02d}.pdf"
            chunk.save(str(dest), garbage=3, deflate=True)
            chunk.close()
            outputs.append(str(dest))
    finally:
        src.close()
    return outputs


def merge_pdfs(
    input_files: list[str | tuple[str, str]],
    output_path: str,
    add_bookmarks: bool = True,
) -> str:
    """Mescla múltiplos PDFs e/ou imagens em um único PDF. Cada item pode ser caminho ou (caminho, intervalo)."""
    out_doc = fitz.open()
    toc: list[list] = []
    image_exts = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}

    for item in input_files:
        if isinstance(item, tuple):
            fp, range_str = item
        else:
            fp, range_str = item, "all"
        p = Path(fp)
        if not p.exists():
            continue
        start_page_1based = len(out_doc) + 1
        if p.suffix.lower() in image_exts:
            img_doc = fitz.open(str(p))
            try:
                pdf_bytes = img_doc.convert_to_pdf()
            finally:
                img_doc.close()
            tmp = fitz.open("pdf", pdf_bytes)
            try:
                out_doc.insert_pdf(tmp)
            finally:
                tmp.close()
        else:
            src = fitz.open(str(p))
            try:
                indices = parse_page_ranges(range_str, len(src))
                for pno in indices:
                    out_doc.insert_pdf(src, from_page=pno, to_page=pno)
            finally:
                src.close()
        if add_bookmarks and len(out_doc) >= start_page_1based:
            toc.append([1, p.stem, start_page_1based])

    if add_bookmarks and toc:
        out_doc.set_toc(toc)
    out_doc.set_metadata({"creator": f"{APP_NAME} {APP_VERSION}", "producer": f"{APP_NAME} {APP_VERSION}"})
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    out_doc.save(output_path, garbage=3, deflate=True)
    out_doc.close()
    return output_path


def replace_pages(
    session: PDFDocumentSession,
    target_indices: list[int],
    source_pdf_path: str,
    source_indices: list[int] | None = None,
) -> int:
    src = fitz.open(source_pdf_path)
    try:
        src_idxs = source_indices if source_indices is not None else list(range(len(src)))
        pairs = list(zip(target_indices, src_idxs))
        if not pairs:
            return 0
        session.push_undo_state()
        for t_idx, s_idx in sorted(pairs, key=lambda x: x[0], reverse=True):
            if 0 <= t_idx < session.page_count and 0 <= s_idx < len(src):
                session.doc.insert_pdf(src, from_page=s_idx, to_page=s_idx, start_at=t_idx)
                session.doc.delete_page(t_idx + 1)
        return len(pairs)
    finally:
        src.close()


def rotate_pages(session: PDFDocumentSession, page_indices: Iterable[int], angle_delta: int) -> int:
    targets = [i for i in page_indices if 0 <= i < session.page_count]
    if not targets:
        return 0
    session.push_undo_state()
    for pno in targets:
        page = session.doc[pno]
        new_rot = (page.rotation + angle_delta) % 360
        page.set_rotation(new_rot)
    return len(targets)


def crop_pages(
    session: PDFDocumentSession,
    page_indices: Iterable[int],
    crop_rect: tuple[float, float, float, float] | None = None,
    margins: tuple[float, float, float, float] | None = None,  # (left, top, right, bottom) em pt
    box_type: str = "crop",  # crop | trim | bleed | art
) -> int:
    targets = [i for i in page_indices if 0 <= i < session.page_count]
    if not targets:
        return 0
    session.push_undo_state()
    count = 0
    for pno in targets:
        page = session.doc[pno]
        mb = page.mediabox
        if crop_rect is not None:
            r = fitz.Rect(crop_rect) & mb
        elif margins is not None:
            l, t, ri, b = margins
            r = fitz.Rect(mb.x0 + l, mb.y0 + t, mb.x1 - ri, mb.y1 - b) & mb
        else:
            continue
        if r.width < 10 or r.height < 10:
            continue
        if box_type == "crop":
            page.set_cropbox(r)
        elif box_type == "trim":
            page.set_trimbox(r)
        elif box_type == "bleed":
            page.set_bleedbox(r)
        elif box_type == "art":
            page.set_artbox(r)
        count += 1
    return count


def reset_crop(session: PDFDocumentSession, page_indices: Iterable[int] | None = None) -> int:
    targets = list(page_indices) if page_indices is not None else list(range(session.page_count))
    session.push_undo_state()
    for pno in targets:
        page = session.doc[pno]
        page.set_cropbox(page.mediabox)
    return len(targets)


def resize_pages(
    session: PDFDocumentSession,
    page_indices: Iterable[int],
    target_width: float,
    target_height: float,
) -> int:
    """Redimensiona páginas selecionadas preservando proporção e conteúdo vetorial."""
    target_set = set(i for i in page_indices if 0 <= i < session.page_count)
    if not target_set:
        return 0
    session.push_undo_state()
    new_doc = fitz.open()
    for pno in range(session.page_count):
        if pno in target_set:
            np_page = new_doc.new_page(width=target_width, height=target_height)
            np_page.show_pdf_page(np_page.rect, session.doc, pno, keep_proportion=True)
        else:
            new_doc.insert_pdf(session.doc, from_page=pno, to_page=pno)
    old = session.doc
    session.doc = new_doc
    old.close()
    return len(target_set)


def merge_pages_2up(session: PDFDocumentSession, mode: str = "side_by_side") -> int:
    """Combina pares de páginas em uma única folha (lado a lado ou cima/baixo)."""
    if session.page_count < 2:
        return session.page_count
    session.push_undo_state()
    new_doc = fitz.open()
    for i in range(0, session.page_count, 2):
        r1 = session.doc[i].rect
        has_second = i + 1 < session.page_count
        r2 = session.doc[i + 1].rect if has_second else r1
        if mode == "side_by_side":
            w = r1.width + r2.width
            h = max(r1.height, r2.height)
            page = new_doc.new_page(width=w, height=h)
            page.show_pdf_page(fitz.Rect(0, 0, r1.width, h), session.doc, i, keep_proportion=True)
            if has_second:
                page.show_pdf_page(fitz.Rect(r1.width, 0, w, h), session.doc, i + 1, keep_proportion=True)
        else:
            w = max(r1.width, r2.width)
            h = r1.height + r2.height
            page = new_doc.new_page(width=w, height=h)
            page.show_pdf_page(fitz.Rect(0, 0, w, r1.height), session.doc, i, keep_proportion=True)
            if has_second:
                page.show_pdf_page(fitz.Rect(0, r1.height, w, h), session.doc, i + 1, keep_proportion=True)
    old = session.doc
    session.doc = new_doc
    old.close()
    return session.page_count


def set_page_labels(session: PDFDocumentSession, rules: list[dict]) -> None:
    """Define rótulos/legendas de páginas (ex.: [{'startpage': 0, 'prefix': '', 'style': 'r', 'firstpagenum': 1}])."""
    session.push_undo_state()
    session.doc.set_page_labels(rules)


def get_page_labels(session: PDFDocumentSession) -> list[str]:
    return [session.doc[i].get_label() or str(i + 1) for i in range(session.page_count)]


def flatten_document(session: PDFDocumentSession) -> int:
    """Achata permanentemente anotações e campos de formulário no conteúdo estático da página."""
    session.push_undo_state()
    # PyMuPDF bake() achata anotações e widgets mantendo vetores perfeitos!
    try:
        session.doc.bake(annots=True, widgets=True)
    except Exception:
        # Fallback: re-renderiza páginas com anotações/widgets se bake não estiver disponível
        for pno in range(session.page_count):
            page = session.doc[pno]
            if list(page.annots() or []) or list(page.widgets() or []):
                pix = page.get_pixmap(dpi=200, annots=True)
                rect = page.rect
                for a in list(page.annots() or []):
                    page.delete_annot(a)
                for w in list(page.widgets() or []):
                    page.delete_widget(w)
                page.insert_image(rect, pixmap=pix, overlay=True)
    return session.page_count

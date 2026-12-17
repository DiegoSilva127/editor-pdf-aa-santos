"""Motor OCR offline (RapidOCR ONNX + suporte opcional Tesseract) para PDFs pesquisáveis, Área de OCR e deskew."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

import cv2
import fitz  # PyMuPDF
import numpy as np
from docx import Document as DocxDocument
from PIL import Image, ImageEnhance, ImageOps

from editor_pdf_diego.core.document_engine import PDFDocumentSession


@dataclass
class OcrLine:
    text: str
    confidence: float
    bbox_px: tuple[float, float, float, float]  # x0, y0, x1, y1 em pixels da imagem


@dataclass
class OcrSummary:
    pages_processed: int
    total_lines: int
    total_characters: int
    engine_used: str
    extracted_text: str


_RAPID_OCR_INSTANCE = None


def _get_rapidocr():
    global _RAPID_OCR_INSTANCE
    if _RAPID_OCR_INSTANCE is None:
        from rapidocr import RapidOCR

        _RAPID_OCR_INSTANCE = RapidOCR()
    return _RAPID_OCR_INSTANCE


def is_tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


def deskew_and_enhance_image(
    img: Image.Image,
    deskew: bool = True,
    enhance: bool = True,
) -> Image.Image:
    """Corrige inclinação (deskew) e melhora contraste/nitidez de páginas digitalizadas."""
    work = img.convert("RGB")
    if enhance:
        work = ImageOps.autocontrast(work, cutoff=1)
        work = ImageEnhance.Sharpness(work).enhance(1.35)
        work = ImageEnhance.Contrast(work).enhance(1.12)

    if deskew:
        try:
            arr = np.array(work)
            gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
            inv = cv2.bitwise_not(gray)
            _, thresh = cv2.threshold(inv, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
            coords = np.column_stack(np.where(thresh > 0))
            if coords.shape[0] > 200:
                rect = cv2.minAreaRect(coords)
                angle = rect[-1]
                if angle < -45:
                    angle = -(90 + angle)
                else:
                    angle = -angle
                # Só corrige inclinações reais entre 0.4° e 15° para não girar páginas corretas
                if 0.4 <= abs(angle) <= 15.0:
                    h, w = arr.shape[:2]
                    m = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 1.0)
                    rotated = cv2.warpAffine(
                        arr,
                        m,
                        (w, h),
                        flags=cv2.INTER_CUBIC,
                        borderMode=cv2.BORDER_CONSTANT,
                        borderValue=(255, 255, 255),
                    )
                    work = Image.fromarray(rotated)
        except Exception:
            pass
    return work


def run_ocr_on_image(
    img: Image.Image,
    engine: str = "auto",  # "auto" | "rapidocr" | "tesseract"
    language: str = "pt",
    deskew: bool = False,
    enhance: bool = False,
) -> tuple[list[OcrLine], str]:
    """Executa OCR offline em uma imagem PIL e retorna linhas reconhecidas com caixas delimitadoras."""
    proc = deskew_and_enhance_image(img, deskew=deskew, enhance=enhance) if (deskew or enhance) else img.convert("RGB")

    use_tess = engine == "tesseract" and is_tesseract_available()
    if use_tess:
        import pytesseract

        lang_map = {"pt": "por", "en": "eng", "es": "spa"}
        t_lang = lang_map.get(language, "por")
        data = pytesseract.image_to_data(proc, lang=t_lang, output_type=pytesseract.Output.DICT)
        lines: list[OcrLine] = []
        n = len(data.get("text", []))
        for i in range(n):
            txt = (data["text"][i] or "").strip()
            if not txt:
                continue
            x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
            conf = max(0.0, float(data["conf"][i]) / 100.0)
            lines.append(OcrLine(text=txt, confidence=conf, bbox_px=(x, y, x + w, y + h)))
        return (lines, "Tesseract OCR")

    # Motor padrão embarcado 100% offline: RapidOCR ONNX (PP-OCRv6 com suporte completo a Português)
    ocr = _get_rapidocr()
    res = ocr(np.array(proc))
    lines = []
    if res is not None and getattr(res, "txts", None):
        txts = res.txts
        scores = getattr(res, "scores", None) or [0.95] * len(txts)
        boxes = getattr(res, "boxes", None)
        for idx, txt in enumerate(txts):
            if not txt or not str(txt).strip():
                continue
            if boxes is not None and idx < len(boxes):
                pts = boxes[idx]
                xs = [float(p[0]) for p in pts]
                ys = [float(p[1]) for p in pts]
                bbox = (min(xs), min(ys), max(xs), max(ys))
            else:
                bbox = (0.0, 0.0, float(proc.width), 20.0)
            conf = float(scores[idx]) if idx < len(scores) else 0.9
            lines.append(OcrLine(text=str(txt).strip(), confidence=conf, bbox_px=bbox))
    return (lines, "RapidOCR (ONNX Offline)")


def ocr_area(
    session: PDFDocumentSession,
    page_index: int,
    pdf_rect: tuple[float, float, float, float],
    dpi: int = 260,
    language: str = "pt",
    engine: str = "auto",
) -> tuple[str, list[OcrLine]]:
    """Área de OCR: reconhece texto exclusivamente dentro do retângulo selecionado na página."""
    page = session.doc[page_index]
    clip = fitz.Rect(pdf_rect) & page.rect
    if clip.width < 4 or clip.height < 4:
        return ("", [])
    pix = page.get_pixmap(dpi=dpi, clip=clip, alpha=False)
    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
    lines, _ = run_ocr_on_image(img, engine=engine, language=language, enhance=True)
    text = "\n".join(ln.text for ln in lines)
    return (text, lines)


def ocr_document_to_searchable(
    session: PDFDocumentSession,
    page_indices: Iterable[int] | None = None,
    dpi: int = 220,
    language: str = "pt",
    engine: str = "auto",
    deskew: bool = False,
    enhance: bool = True,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> OcrSummary:
    """Executa OCR nas páginas especificadas e injeta camada de texto invisível (render_mode=3) pesquisável e selecionável."""
    pages = list(page_indices) if page_indices is not None else list(range(session.page_count))
    if not pages:
        return OcrSummary(0, 0, 0, "RapidOCR (ONNX Offline)", "")

    session.push_undo_state()
    total_lines = 0
    extracted_chunks: list[str] = []
    used_engine = "RapidOCR (ONNX Offline)"

    # Usa fonte padrão 'helv' (WinAnsi/Latin-1 completo para Português com espaços ASCII preservados para busca)
    active_font = "helv"

    for pos, pno in enumerate(pages):
        if progress_cb:
            progress_cb(pos, len(pages), f"Reconhecendo página {pno + 1} de {session.page_count}...")
        page = session.doc[pno]
        rect = page.rect
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

        lines, used_engine = run_ocr_on_image(
            img,
            engine=engine,
            language=language,
            deskew=deskew,
            enhance=enhance,
        )

        scale_x = rect.width / max(1.0, float(img.width))
        scale_y = rect.height / max(1.0, float(img.height))

        page_texts: list[str] = []
        for ln in lines:
            x0, y0, x1, y1 = ln.bbox_px
            px0, py0, px1, py1 = x0 * scale_x, y0 * scale_y, x1 * scale_x, y1 * scale_y
            box_h = max(6.0, py1 - py0)
            box_w = max(10.0, px1 - px0)
            fontsize = max(6.0, min(48.0, box_h * 0.85))
            # Ajusta escala horizontal para que a seleção de texto coincida com a largura da linha escaneada
            try:
                natural_w = fitz.get_text_length(ln.text, fontname="helv", fontsize=fontsize)
                if natural_w > box_w * 1.15:
                    fontsize = max(5.5, fontsize * (box_w / natural_w))
            except Exception:
                pass
            baseline_y = min(rect.height - 2.0, py0 + box_h * 0.85)
            page.insert_text(
                fitz.Point(px0, baseline_y),
                ln.text,
                fontsize=fontsize,
                fontname=active_font,
                render_mode=3,  # Texto 100% invisível, porém pesquisável, copiável e selecionável!
                overlay=True,
            )
            page_texts.append(ln.text)
            total_lines += 1

        extracted_chunks.append(f"--- Página {pno + 1} ---\n" + "\n".join(page_texts))

    if progress_cb:
        progress_cb(len(pages), len(pages), "OCR concluído.")

    full_text = "\n\n".join(extracted_chunks)
    return OcrSummary(
        pages_processed=len(pages),
        total_lines=total_lines,
        total_characters=len(full_text),
        engine_used=used_engine,
        extracted_text=full_text,
    )


def ocr_pdf_export_text(
    pdf_path: str,
    output_path: str,
    page_indices: Iterable[int] | None = None,
    dpi: int = 220,
    language: str = "pt",
) -> OcrSummary:
    """Executa OCR em um PDF e salva o texto extraído em .txt ou .docx."""
    sess = PDFDocumentSession.open(pdf_path)
    try:
        summary = ocr_document_to_searchable(sess, page_indices=page_indices, dpi=dpi, language=language)
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.suffix.lower() == ".docx":
            doc = DocxDocument()
            for para in summary.extracted_text.splitlines():
                doc.add_paragraph(para)
            doc.save(str(out))
        else:
            out.write_text(summary.extracted_text, encoding="utf-8")
        return summary
    finally:
        sess.close()

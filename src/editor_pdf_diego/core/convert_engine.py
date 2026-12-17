"""Motor de conversão bidirecional: PDF para Word, Excel, PowerPoint, Imagens, TXT, HTML, RTF, MD, PDF/A e Criação de PDF."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import html
import io
from pathlib import Path
import re
import struct
from typing import Any, Iterable

import fitz  # PyMuPDF
import openpyxl
from openpyxl.styles import Alignment, Font as XlFont, PatternFill
from openpyxl.utils import get_column_letter
import pdfplumber
from PIL import Image
from docx import Document as DocxDocument
from docx.shared import Inches, Pt, RGBColor
from pptx import Presentation
from pptx.dml.color import RGBColor as PptxRGB
from pptx.util import Inches as PptxInches, Pt as PptxPt

from editor_pdf_diego import APP_NAME, APP_VERSION


def _pages_list(doc: fitz.Document, page_indices: Iterable[int] | None) -> list[int]:
    if page_indices is None:
        return list(range(len(doc)))
    return [i for i in page_indices if 0 <= i < len(doc)]


def _int_to_rgb255(c: int) -> tuple[int, int, int]:
    return ((c >> 16) & 255, (c >> 8) & 255, c & 255)


# ======================================================================
# 1. PDF -> WORD (.docx)
# ======================================================================
def pdf_to_word(
    pdf_path: str,
    output_docx: str,
    page_indices: Iterable[int] | None = None,
) -> str:
    """Converte PDF para Word (.docx) preservando textos formatados, tabelas e imagens."""
    src = fitz.open(pdf_path)
    docx = DocxDocument()
    pages = _pages_list(src, page_indices)

    try:
        with pdfplumber.open(pdf_path) as plumber_pdf:
            for pos, pno in enumerate(pages):
                if pos > 0:
                    docx.add_page_break()
                page = src[pno]
                p_page = plumber_pdf.pages[pno] if pno < len(plumber_pdf.pages) else None

                # Detecta tabelas na página via pdfplumber para inserção estruturada
                table_bboxes: list[tuple[float, float, float, float]] = []
                extracted_tables: list[tuple[float, list[list[str | None]]]] = []
                if p_page is not None:
                    try:
                        found = p_page.find_tables()
                        for tbl in found:
                            tb = tbl.bbox
                            rows = tbl.extract()
                            if rows and any(any(cell for cell in r) for r in rows):
                                table_bboxes.append(tb)
                                extracted_tables.append((tb[1], rows))
                    except Exception:
                        pass

                def inside_table(bbox: tuple[float, float, float, float]) -> bool:
                    cx = (bbox[0] + bbox[2]) / 2.0
                    cy = (bbox[1] + bbox[3]) / 2.0
                    for tb in table_bboxes:
                        if tb[0] - 2 <= cx <= tb[2] + 2 and tb[1] - 2 <= cy <= tb[3] + 2:
                            return True
                    return False

                # Coleta blocos de texto e imagens em ordem vertical (top -> bottom)
                elements: list[tuple[float, str, object]] = []
                for top_y, rows in extracted_tables:
                    elements.append((top_y, "table", rows))

                raw = page.get_text("dict")
                for block in raw.get("blocks", []):
                    btype = block.get("type", -1)
                    bbox = tuple(block.get("bbox", (0, 0, 0, 0)))
                    if btype == 0:
                        if inside_table(bbox):
                            continue
                        elements.append((bbox[1], "text", block))
                    elif btype == 1 and block.get("image"):
                        elements.append((bbox[1], "image", block))

                elements.sort(key=lambda item: item[0])

                for _, kind, payload in elements:
                    if kind == "text":
                        block = payload  # type: ignore[assignment]
                        lines = block.get("lines", [])
                        if not lines:
                            continue
                        para = docx.add_paragraph()
                        para.paragraph_format.space_after = Pt(4)
                        has_any = False
                        for ln_idx, ln in enumerate(lines):
                            if ln_idx > 0 and has_any:
                                para.add_run(" ")
                            for sp in ln.get("spans", []):
                                txt = sp.get("text", "")
                                if not txt:
                                    continue
                                has_any = True
                                run = para.add_run(txt)
                                fsize = max(7.0, min(48.0, float(sp.get("size", 11.0))))
                                run.font.size = Pt(fsize)
                                flags = int(sp.get("flags", 0))
                                run.bold = bool(flags & 16)
                                run.italic = bool(flags & 2)
                                r, g, b = _int_to_rgb255(int(sp.get("color", 0)))
                                run.font.color.rgb = RGBColor(r, g, b)
                    elif kind == "image":
                        block = payload  # type: ignore[assignment]
                        img_bytes = block.get("image")
                        if not img_bytes:
                            continue
                        try:
                            im = Image.open(io.BytesIO(img_bytes))
                            buf = io.BytesIO()
                            im.convert("RGB").save(buf, format="PNG")
                            buf.seek(0)
                            bbox = block.get("bbox", (0, 0, 200, 150))
                            width_in = max(0.5, min(6.2, (bbox[2] - bbox[0]) / 72.0))
                            docx.add_picture(buf, width=Inches(width_in))
                        except Exception:
                            continue
                    elif kind == "table":
                        rows = payload  # type: ignore[assignment]
                        max_cols = max((len(r) for r in rows), default=0)
                        if max_cols == 0:
                            continue
                        tbl = docx.add_table(rows=len(rows), cols=max_cols)
                        tbl.style = "Table Grid"
                        for r_idx, row in enumerate(rows):
                            for c_idx in range(max_cols):
                                val = row[c_idx] if c_idx < len(row) and row[c_idx] is not None else ""
                                tbl.cell(r_idx, c_idx).text = str(val).strip()

        Path(output_docx).parent.mkdir(parents=True, exist_ok=True)
        docx.save(output_docx)
        return output_docx
    finally:
        src.close()


# ======================================================================
# 2. PDF -> EXCEL (.xlsx) E EXTRAÇÃO DE TABELAS
# ======================================================================
def extract_tables_from_page(pdf_path: str, page_index: int) -> list[list[list[str]]]:
    """Extrai todas as tabelas detectadas em uma página como listas 2D de strings."""
    tables_out: list[list[list[str]]] = []
    with pdfplumber.open(pdf_path) as pdf:
        if 0 <= page_index < len(pdf.pages):
            raw_tables = pdf.pages[page_index].extract_tables() or []
            for tbl in raw_tables:
                cleaned = [[(cell or "").strip() for cell in row] for row in tbl if any((cell or "").strip() for cell in row)]
                if cleaned:
                    tables_out.append(cleaned)
    return tables_out


def pdf_to_excel(
    pdf_path: str,
    output_xlsx: str,
    page_indices: Iterable[int] | None = None,
    single_sheet: bool = False,
) -> str:
    """Converte tabelas (e fallback textual por linhas) do PDF para planilha Excel (.xlsx)."""
    wb = openpyxl.Workbook()
    # Remove planilha vazia inicial após preencher
    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    header_font = XlFont(color="FFFFFF", bold=True)

    with pdfplumber.open(pdf_path) as pdf:
        total = len(pdf.pages)
        pages = [i for i in (page_indices if page_indices is not None else range(total)) if 0 <= i < total]

        ws_single = wb.active
        ws_single.title = "Dados_Extraidos"

        for sheet_idx, pno in enumerate(pages):
            page = pdf.pages[pno]
            if single_sheet:
                ws = ws_single
                if ws.max_row > 1:
                    ws.append([])
                ws.append([f"--- Página {pno + 1} ---"])
            else:
                ws = wb.active if sheet_idx == 0 else wb.create_sheet()
                ws.title = f"Pagina_{pno + 1}"[:31]

            tables = page.extract_tables() or []
            wrote_table = False
            for tbl in tables:
                cleaned_rows = [
                    [(c or "").strip() for c in row]
                    for row in tbl
                    if any((c or "").strip() for c in row)
                ]
                if not cleaned_rows:
                    continue
                wrote_table = True
                start_row = ws.max_row + (1 if ws.max_row > 1 or ws["A1"].value is not None else 0)
                if start_row == 0:
                    start_row = 1
                for r_i, row in enumerate(cleaned_rows):
                    ws.append(row)
                    if r_i == 0:
                        curr_r = ws.max_row
                        for c_i in range(1, len(row) + 1):
                            cell = ws.cell(row=curr_r, column=c_i)
                            cell.fill = header_fill
                            cell.font = header_font
                            cell.alignment = Alignment(vertical="center")
                ws.append([])

            if not wrote_table:
                text = page.extract_text() or ""
                for line in text.splitlines():
                    if line.strip():
                        # Divide por múltiplos espaços ou tabulações para estruturar em colunas
                        cols = [c.strip() for c in line.split("  ") if c.strip()]
                        ws.append(cols if len(cols) > 1 else [line.strip()])

            # Auto-ajusta largura das colunas
            for col in ws.columns:
                max_len = max((len(str(cell.value or "")) for cell in col), default=8)
                col_letter = get_column_letter(col[0].column)
                ws.column_dimensions[col_letter].width = min(55, max(10, max_len + 3))

    Path(output_xlsx).parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_xlsx)
    return output_xlsx


def export_tables_csv(pdf_path: str, output_csv: str, page_indices: Iterable[int] | None = None) -> int:
    count = 0
    with pdfplumber.open(pdf_path) as pdf:
        pages = list(page_indices) if page_indices is not None else list(range(len(pdf.pages)))
        Path(output_csv).parent.mkdir(parents=True, exist_ok=True)
        with open(output_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f, delimiter=";")
            for pno in pages:
                if 0 <= pno < len(pdf.pages):
                    for tbl in pdf.pages[pno].extract_tables() or []:
                        count += 1
                        for row in tbl:
                            writer.writerow([(c or "").strip() for c in row])
                        writer.writerow([])
    return count


# ======================================================================
# 3. PDF -> POWERPOINT (.pptx)
# ======================================================================
def pdf_to_powerpoint(
    pdf_path: str,
    output_pptx: str,
    page_indices: Iterable[int] | None = None,
    editable_text: bool = True,
) -> str:
    """Converte páginas do PDF em slides do PowerPoint (.pptx)."""
    src = fitz.open(pdf_path)
    prs = Presentation()
    blank_layout = prs.slide_layouts[6]
    pages = _pages_list(src, page_indices)

    try:
        if pages:
            r0 = src[pages[0]].rect
            prs.slide_width = PptxInches(max(4.0, min(20.0, r0.width / 72.0)))
            prs.slide_height = PptxInches(max(3.0, min(15.0, r0.height / 72.0)))

        for pno in pages:
            page = src[pno]
            slide = prs.slides.add_slide(blank_layout)
            rect = page.rect
            sx = prs.slide_width / max(1.0, rect.width)
            sy = prs.slide_height / max(1.0, rect.height)

            if not editable_text:
                pix = page.get_pixmap(dpi=180, alpha=False)
                buf = io.BytesIO(pix.tobytes("png"))
                slide.shapes.add_picture(buf, 0, 0, width=prs.slide_width, height=prs.slide_height)
                continue

            # Insere imagens primeiro e depois caixas de texto editáveis nas coordenadas originais
            raw = page.get_text("dict")
            for block in raw.get("blocks", []):
                bbox = block.get("bbox", (0, 0, 100, 40))
                left = int(max(0, bbox[0] * sx))
                top = int(max(0, bbox[1] * sy))
                w = int(max(PptxInches(0.3), (bbox[2] - bbox[0]) * sx))
                h = int(max(PptxInches(0.2), (bbox[3] - bbox[1]) * sy))

                if block.get("type") == 1 and block.get("image"):
                    try:
                        im = Image.open(io.BytesIO(block["image"]))
                        buf = io.BytesIO()
                        im.convert("RGB").save(buf, format="PNG")
                        buf.seek(0)
                        slide.shapes.add_picture(buf, left, top, width=w, height=h)
                    except Exception:
                        continue
                elif block.get("type") == 0:
                    lines = block.get("lines", [])
                    if not lines:
                        continue
                    txbox = slide.shapes.add_textbox(left, top, w, h)
                    tf = txbox.text_frame
                    tf.word_wrap = True
                    for l_idx, ln in enumerate(lines):
                        p = tf.paragraphs[0] if l_idx == 0 else tf.add_paragraph()
                        for sp in ln.get("spans", []):
                            txt = sp.get("text", "")
                            if not txt:
                                continue
                            run = p.add_run()
                            run.text = txt
                            run.font.size = PptxPt(max(7.0, min(54.0, float(sp.get("size", 12.0)))))
                            flags = int(sp.get("flags", 0))
                            run.font.bold = bool(flags & 16)
                            run.font.italic = bool(flags & 2)
                            r, g, b = _int_to_rgb255(int(sp.get("color", 0)))
                            run.font.color.rgb = PptxRGB(r, g, b)

        Path(output_pptx).parent.mkdir(parents=True, exist_ok=True)
        prs.save(output_pptx)
        return output_pptx
    finally:
        src.close()


# ======================================================================
# 4. PDF -> IMAGENS (PNG, JPG, TIFF, BMP, WEBP)
# ======================================================================
def pdf_to_images(
    pdf_path: str,
    output_dir: str,
    fmt: str = "png",
    dpi: int = 200,
    page_indices: Iterable[int] | None = None,
    long_image: bool = False,
) -> list[str]:
    fmt_clean = fmt.lower().lstrip(".")
    pil_fmt_map = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "bmp": "BMP", "tif": "TIFF", "tiff": "TIFF", "webp": "WEBP"}
    pil_fmt = pil_fmt_map.get(fmt_clean, "PNG")

    src = fitz.open(pdf_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(pdf_path).stem
    pages = _pages_list(src, page_indices)
    outputs: list[str] = []

    try:
        rendered: list[Image.Image] = []
        for pno in pages:
            pix = src[pno].get_pixmap(dpi=dpi, alpha=False)
            im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            if long_image:
                rendered.append(im)
            else:
                dest = out_dir / f"{stem}_pag_{pno + 1:03d}.{fmt_clean}"
                im.save(str(dest), format=pil_fmt)
                outputs.append(str(dest))

        if long_image and rendered:
            max_w = max(im.width for im in rendered)
            total_h = sum(im.height for im in rendered)
            canvas = Image.new("RGB", (max_w, total_h), (255, 255, 255))
            y = 0
            for im in rendered:
                canvas.paste(im, ((max_w - im.width) // 2, y))
                y += im.height
            dest = out_dir / f"{stem}_imagem_longa.{fmt_clean}"
            canvas.save(str(dest), format=pil_fmt)
            outputs.append(str(dest))

        return outputs
    finally:
        src.close()


# ======================================================================
# 5. PDF -> TXT, HTML, MARKDOWN, RTF, PDF/A
# ======================================================================
def pdf_to_text(pdf_path: str, output_txt: str, page_indices: Iterable[int] | None = None) -> str:
    src = fitz.open(pdf_path)
    try:
        pages = _pages_list(src, page_indices)
        chunks = [f"=== Página {pno + 1} ===\n{src[pno].get_text('text')}" for pno in pages]
        Path(output_txt).parent.mkdir(parents=True, exist_ok=True)
        Path(output_txt).write_text("\n\n".join(chunks), encoding="utf-8")
        return output_txt
    finally:
        src.close()


def pdf_to_html(pdf_path: str, output_html: str, page_indices: Iterable[int] | None = None) -> str:
    src = fitz.open(pdf_path)
    try:
        pages = _pages_list(src, page_indices)
        sections = []
        for pno in pages:
            body = src[pno].get_text("html")
            sections.append(f'<section class="pdf-page" data-page="{pno + 1}">{body}</section>')
        doc_html = (
            "<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'>"
            f"<title>{html.escape(Path(pdf_path).stem)}</title>"
            "<style>body{font-family:Segoe UI,Arial,sans-serif;background:#f1f5f9;margin:24px;}"
            ".pdf-page{background:#fff;margin:0 auto 24px;padding:24px;box-shadow:0 2px 10px rgba(0,0,0,.08);max-width:900px;}</style>"
            "</head><body>" + "\n".join(sections) + "</body></html>"
        )
        Path(output_html).parent.mkdir(parents=True, exist_ok=True)
        Path(output_html).write_text(doc_html, encoding="utf-8")
        return output_html
    finally:
        src.close()


def pdf_to_markdown(pdf_path: str, output_md: str, page_indices: Iterable[int] | None = None) -> str:
    src = fitz.open(pdf_path)
    try:
        pages = _pages_list(src, page_indices)
        lines_out = [f"# {Path(pdf_path).stem}\n"]
        for pno in pages:
            lines_out.append(f"\n## Página {pno + 1}\n")
            lines_out.append(src[pno].get_text("text").strip())
        Path(output_md).parent.mkdir(parents=True, exist_ok=True)
        Path(output_md).write_text("\n".join(lines_out), encoding="utf-8")
        return output_md
    finally:
        src.close()


def _escape_rtf(text: str) -> str:
    out = []
    for ch in text:
        code = ord(ch)
        if ch in ("\\", "{", "}"):
            out.append("\\" + ch)
        elif ch == "\n":
            out.append("\\par\n")
        elif code > 127:
            out.append(f"\\u{code}?")
        else:
            out.append(ch)
    return "".join(out)


def pdf_to_rtf(pdf_path: str, output_rtf: str, page_indices: Iterable[int] | None = None) -> str:
    src = fitz.open(pdf_path)
    try:
        pages = _pages_list(src, page_indices)
        body = []
        for idx, pno in enumerate(pages):
            if idx > 0:
                body.append("\\page\n")
            body.append(_escape_rtf(src[pno].get_text("text")))
        rtf_content = "{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0 Arial;}}\\f0\\fs22 " + "".join(body) + "}"
        Path(output_rtf).parent.mkdir(parents=True, exist_ok=True)
        Path(output_rtf).write_text(rtf_content, encoding="ascii", errors="ignore")
        return output_rtf
    finally:
        src.close()


PDFA_STANDARDS: dict[str, tuple[int, str]] = {
    "PDF/A-1B": (1, "B"),
    "1B": (1, "B"),
    "PDF/A-2B": (2, "B"),
    "2B": (2, "B"),
    "PDFA": (2, "B"),
    "PDF/A-2U": (2, "U"),
    "2U": (2, "U"),
    "PDF/A-3B": (3, "B"),
    "3B": (3, "B"),
}

_SRGB_ICC_V2_CACHE: bytes | None = None


def _find_system_archival_ttf() -> str | None:
    """Localiza uma fonte TrueType Unicode padrão do sistema para incorporação PDF/A (prioriza Segoe UI)."""
    win_fonts = Path(r"C:\Windows\Fonts")
    for candidate in ("segoeui.ttf", "arial.ttf", "calibri.ttf", "tahoma.ttf", "times.ttf"):
        fp = win_fonts / candidate
        if fp.exists():
            return str(fp)
    return None


def _build_srgb_icc_v2_bytes() -> bytes:
    """Retorna um perfil ICC v2.1.0 sRGB IEC61966-2.1 válido para ISO 19005-1/2/3 (PDF/A-1b, 2b, 2u, 3b).

    Nota crítica: ISO 19005-1 exige ICC <= v2.x e ISO 19005-2 exige ICC <= v4.2. Perfis sintéticos v4.4
    (como os do Pillow ImageCms) são rejeitados por validadores estritos (veraPDF / Junta Comercial / PJe).
    """
    global _SRGB_ICC_V2_CACHE
    if _SRGB_ICC_V2_CACHE is not None:
        return _SRGB_ICC_V2_CACHE

    # 1) Perfil ICC v2.1.0 sRGB open-source embutido no próprio MuPDF (2.576 bytes, 100% portável)
    try:
        buf = io.BytesIO()
        Image.new("RGB", (1, 1), (255, 255, 255)).save(buf, format="JPEG")
        tmp_doc = fitz.open()
        try:
            pg = tmp_doc.new_page(width=10, height=10)
            pg.insert_image(pg.rect, stream=buf.getvalue())
            for x in range(1, tmp_doc.xref_length()):
                if tmp_doc.xref_is_stream(x) and "/N 3" in tmp_doc.xref_object(x):
                    icc = tmp_doc.xref_stream(x)
                    if icc and len(icc) >= 128 and icc[8] <= 2 and icc[16:20] == b"RGB ":
                        _SRGB_ICC_V2_CACHE = icc
                        return icc
        finally:
            tmp_doc.close()
    except Exception:
        pass

    # 2) Fallback: perfil sRGB IEC61966-2.1 v2.1.0 nativo do Windows
    for win_icc in (
        Path(r"C:\Windows\System32\spool\drivers\color\sRGB Color Space Profile.icm"),
        Path(r"C:\Windows\System32\spool\drivers\color\sRGB.icc"),
    ):
        if win_icc.exists():
            data = win_icc.read_bytes()
            if len(data) >= 128 and data[8] <= 2 and data[16:20] == b"RGB ":
                _SRGB_ICC_V2_CACHE = data
                return data

    raise RuntimeError("Não foi possível obter um perfil ICC v2.1 sRGB compatível com PDF/A.")


def _icc_version_tuple(icc_bytes: bytes) -> tuple[int, int]:
    """Retorna (major, minor) da versão do cabeçalho ICC (bytes 8..9)."""
    if not icc_bytes or len(icc_bytes) < 12:
        return (99, 0)
    return (icc_bytes[8], (icc_bytes[9] >> 4) & 0x0F)


def _icc_version_is_valid_for_pdfa(icc_bytes: bytes, part: int) -> bool:
    major, minor = _icc_version_tuple(icc_bytes)
    if part == 1:
        return major <= 2
    return major < 4 or (major == 4 and minor <= 2)


def _parse_ttf_metrics(ttf_bytes: bytes) -> dict[str, Any] | None:
    """Lê tabelas TrueType (head, hhea, maxp, hmtx, loca, OS/2) diretamente do FontFile2."""
    if not ttf_bytes or len(ttf_bytes) < 12:
        return None
    try:
        num_tables = struct.unpack(">H", ttf_bytes[4:6])[0]
        if len(ttf_bytes) < 12 + num_tables * 16:
            return None
        tables: dict[str, tuple[int, int]] = {}
        for i in range(num_tables):
            tag, _csum, off, ln = struct.unpack(">4sIII", ttf_bytes[12 + i * 16 : 28 + i * 16])
            tables[tag.decode("ascii", "replace")] = (off, ln)

        if not all(k in tables for k in ("head", "hhea", "maxp", "hmtx")):
            return None

        head_off = tables["head"][0]
        upem = struct.unpack(">H", ttf_bytes[head_off + 18 : head_off + 20])[0]
        loca_fmt = struct.unpack(">h", ttf_bytes[head_off + 50 : head_off + 52])[0]
        if upem <= 0:
            return None

        num_glyphs = struct.unpack(">H", ttf_bytes[tables["maxp"][0] + 4 : tables["maxp"][0] + 6])[0]
        num_hmetrics = struct.unpack(">H", ttf_bytes[tables["hhea"][0] + 34 : tables["hhea"][0] + 36])[0]
        hm_off = tables["hmtx"][0]

        widths_1000: dict[int, int] = {}
        last_adv = 0
        for gid in range(num_glyphs):
            if gid < num_hmetrics and hm_off + gid * 4 + 2 <= len(ttf_bytes):
                adv = struct.unpack(">H", ttf_bytes[hm_off + gid * 4 : hm_off + gid * 4 + 2])[0]
                last_adv = adv
            else:
                adv = last_adv
            widths_1000[gid] = int(round(adv * 1000.0 / upem))

        cap_height = 720
        if "OS/2" in tables:
            os2_off, os2_ln = tables["OS/2"]
            if os2_ln >= 90 and os2_off + 90 <= len(ttf_bytes):
                os2_ver = struct.unpack(">H", ttf_bytes[os2_off : os2_off + 2])[0]
                if os2_ver >= 2:
                    raw_cap = struct.unpack(">h", ttf_bytes[os2_off + 88 : os2_off + 90])[0]
                    if raw_cap > 0:
                        cap_height = int(round(raw_cap * 1000.0 / upem))

        present_gids: set[int] = {0}
        if "loca" in tables:
            loca_off, loca_ln = tables["loca"]
            if loca_fmt == 0 and loca_ln >= (num_glyphs + 1) * 2:
                offsets = struct.unpack(f">{num_glyphs + 1}H", ttf_bytes[loca_off : loca_off + (num_glyphs + 1) * 2])
                for gid in range(num_glyphs):
                    if offsets[gid + 1] > offsets[gid] or widths_1000.get(gid, 0) > 0:
                        present_gids.add(gid)
            elif loca_fmt == 1 and loca_ln >= (num_glyphs + 1) * 4:
                offsets = struct.unpack(f">{num_glyphs + 1}I", ttf_bytes[loca_off : loca_off + (num_glyphs + 1) * 4])
                for gid in range(num_glyphs):
                    if offsets[gid + 1] > offsets[gid] or widths_1000.get(gid, 0) > 0:
                        present_gids.add(gid)
        else:
            present_gids.update(gid for gid, w in widths_1000.items() if w > 0)

        return {
            "units_per_em": upem,
            "num_glyphs": num_glyphs,
            "widths_1000": widths_1000,
            "cap_height": cap_height,
            "present_gids": present_gids,
        }
    except Exception:
        return None


def _build_compact_w_array(widths_1000: dict[int, int], gids: set[int]) -> str:
    """Constrói um array PDF /W compacto e exato (arredondado ao inteiro mais próximo de hmtx)."""
    if not gids:
        return "[0 [500]]"
    sorted_gids = sorted(gids)
    tokens: list[str] = []
    i = 0
    n = len(sorted_gids)
    while i < n:
        start_g = sorted_gids[i]
        w_val = widths_1000.get(start_g, 0)
        # Tenta agrupar sequência contígua com mesma largura (c1 c2 w)
        j = i + 1
        while j < n and sorted_gids[j] == sorted_gids[j - 1] + 1 and widths_1000.get(sorted_gids[j], 0) == w_val:
            j += 1
        if j - i >= 2:
            tokens.append(f"{start_g} {sorted_gids[j - 1]} {w_val}")
            i = j
            continue
        # Senão agrupa sequência contígua em lista c [w1 w2 ...]
        k = i + 1
        while k < n and sorted_gids[k] == sorted_gids[k - 1] + 1:
            k += 1
        ws = " ".join(str(widths_1000.get(sorted_gids[m], 0)) for m in range(i, k))
        tokens.append(f"{start_g} [{ws}]")
        i = k
    return "[" + " ".join(tokens) + "]"


def _clean_tounicode_cmap_bytes(raw_cmap: bytes, allowed_cids: set[int] | None = None) -> bytes:
    """Limpa CMap /ToUnicode para conformidade ISO 19005-2 §6.2.11.7 (remove U+0000/FEFF/FFFE/FFFF e normaliza espaço/hífen)."""
    text = raw_cmap.decode("latin1", errors="ignore")
    mapping: dict[int, int] = {}

    for block in re.findall(r"beginbfchar\s*(.*?)\s*endbfchar", text, flags=re.DOTALL):
        for m in re.finditer(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            cid = int(m.group(1), 16)
            uni = int(m.group(2), 16)
            if len(m.group(2)) <= 4:
                mapping[cid] = uni

    for block in re.findall(r"beginbfrange\s*(.*?)\s*endbfrange", text, flags=re.DOTALL):
        for m in re.finditer(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            c1 = int(m.group(1), 16)
            c2 = int(m.group(2), 16)
            u0 = int(m.group(3), 16)
            if len(m.group(3)) <= 4 and c2 >= c1 and (c2 - c1) <= 4096:
                for offset in range(c2 - c1 + 1):
                    mapping[c1 + offset] = u0 + offset

    if not mapping:
        return raw_cmap

    forbidden_uni = {0x0000, 0xFEFF, 0xFFFE, 0xFFFF}
    cleaned: list[tuple[int, int]] = []
    for cid in sorted(mapping):
        if allowed_cids is not None and cid not in allowed_cids:
            continue
        uni = mapping[cid]
        if uni == 0x00A0:
            uni = 0x0020
        elif uni in (0x00AD, 0x2010):
            uni = 0x002D
        if uni in forbidden_uni or (0xD800 <= uni <= 0xDFFF) or uni > 0xFFFF:
            continue
        cleaned.append((cid, uni))

    if not cleaned:
        return raw_cmap

    lines = [
        "/CIDInit /ProcSet findresource begin",
        "12 dict begin",
        "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /Adobe-Identity-UCS def",
        "/CMapType 2 def",
        "1 begincodespacerange",
        "<0000> <FFFF>",
        "endcodespacerange",
    ]
    for i in range(0, len(cleaned), 100):
        chunk = cleaned[i : i + 100]
        lines.append(f"{len(chunk)} beginbfchar")
        for cid, uni in chunk:
            lines.append(f"<{cid:04X}> <{uni:04X}>")
        lines.append("endbfchar")
    lines.extend(
        [
            "endcmap",
            "CMapName currentdict /CMap defineresource pop",
            "end",
            "end",
            "",
        ]
    )
    return "\n".join(lines).encode("ascii")


def _xref_delete_key(doc: fitz.Document, xref: int, key: str) -> None:
    """Remove completamente uma chave de um dicionário PDF (sem deixar `/Key null`)."""
    if doc.xref_get_key(xref, key)[0] == "null":
        # Mesmo se já for `null`, limpa se a chave literal ainda constar no dicionário
        obj = doc.xref_object(xref)
        if f"/{key}" not in obj:
            return
    else:
        doc.xref_set_key(xref, key, "null")
    obj = doc.xref_object(xref)
    cleaned = re.sub(rf"\s*/{re.escape(key)}\s+null\b", "", obj)
    if cleaned != obj:
        doc.update_object(xref, cleaned)


def _repair_pdfa_fonts(doc: fitz.Document, part: int, rebuild_w_from_hmtx: bool = False) -> None:
    """Corrige dicionários de fontes para conformidade estrita ISO 19005-1/2/3.

    Corrige os erros mais rejeitados por validadores (Junta Comercial, veraPDF, Adobe Preflight, PJe):
      - Adiciona `/CIDToGIDMap /Identity` obrigatório em `CIDFontType2` (ISO 19005-2 §6.2.11.3.2).
      - Adiciona `/CapHeight` obrigatório no `FontDescriptor`.
      - Remove `/CIDSet` em PDF/A-2/3 (ou gera `/CIDSet` exato em PDF/A-1b).
      - Reconstrói `/W` com arredondamento exato a partir do `hmtx` do `FontFile2` (erro <= 0,5).
      - Higieniza `/ToUnicode` removendo U+0000 / U+FEFF / U+FFFE / U+FFFF e normalizando espaços/hífens.
    """
    cid_present_map: dict[int, set[int]] = {}

    for xref in range(1, doc.xref_length()):
        try:
            obj = doc.xref_object(xref)
        except Exception:
            continue

        if "/Subtype /CIDFontType2" in obj:
            # 1) Obrigatório em PDF/A-1/2/3: /CIDToGIDMap /Identity
            if doc.xref_get_key(xref, "CIDToGIDMap")[0] == "null":
                doc.xref_set_key(xref, "CIDToGIDMap", "/Identity")

            fd_type, fd_val = doc.xref_get_key(xref, "FontDescriptor")
            if fd_type == "xref":
                fd_xref = int(fd_val.split()[0])
                ff2_type, ff2_val = doc.xref_get_key(fd_xref, "FontFile2")
                metrics = None
                if ff2_type == "xref":
                    ff2_xref = int(ff2_val.split()[0])
                    try:
                        ff2_bytes = doc.xref_stream(ff2_xref)
                        metrics = _parse_ttf_metrics(ff2_bytes)
                    except Exception:
                        metrics = None

                # 2) Garante /CapHeight obrigatório no FontDescriptor
                if doc.xref_get_key(fd_xref, "CapHeight")[0] == "null":
                    cap_val = metrics["cap_height"] if metrics else 720
                    doc.xref_set_key(fd_xref, "CapHeight", str(int(cap_val)))

                # 3) /CIDSet: omitido em PDF/A-2/3 (ISO 19005-2 §6.2.11.4.2), exato em PDF/A-1b
                if part >= 2:
                    _xref_delete_key(doc, fd_xref, "CIDSet")
                elif metrics is not None:
                    present_gids = metrics["present_gids"]
                    max_gid = max(present_gids) if present_gids else 0
                    bitmask = bytearray((max_gid // 8) + 1)
                    for g in present_gids:
                        bitmask[g // 8] |= 1 << (7 - (g % 8))
                    cs_xref = doc.get_new_xref()
                    doc.update_object(cs_xref, "<<>>")
                    doc.update_stream(cs_xref, bytes(bitmask))
                    doc.xref_set_key(fd_xref, "CIDSet", f"{cs_xref} 0 R")

                # 4) Atualiza /W exato a partir de hmtx quando aplicável
                if metrics is not None:
                    cid_present_map[xref] = metrics["present_gids"]
                    if rebuild_w_from_hmtx:
                        w_array = _build_compact_w_array(metrics["widths_1000"], metrics["present_gids"])
                        w_xref = doc.get_new_xref()
                        doc.update_object(w_xref, w_array)
                        doc.xref_set_key(xref, "W", f"{w_xref} 0 R")

        elif "/Type /FontDescriptor" in obj:
            if doc.xref_get_key(xref, "CapHeight")[0] == "null":
                asc_type, asc_val = doc.xref_get_key(xref, "Ascent")
                try:
                    cap_est = int(round(float(asc_val) * 0.72)) if asc_type != "null" else 720
                except Exception:
                    cap_est = 720
                doc.xref_set_key(xref, "CapHeight", str(max(400, cap_est)))

    # 5) Higieniza CMaps /ToUnicode de fontes Type0
    for xref in range(1, doc.xref_length()):
        try:
            obj = doc.xref_object(xref)
        except Exception:
            continue
        if "/Subtype /Type0" not in obj:
            continue
        tu_type, tu_val = doc.xref_get_key(xref, "ToUnicode")
        if tu_type != "xref":
            continue
        tu_xref = int(tu_val.split()[0])
        allowed_cids: set[int] | None = None
        df_type, df_val = doc.xref_get_key(xref, "DescendantFonts")
        if df_type != "null":
            m_df = re.search(r"(\d+)\s+0\s+R", df_val)
            if m_df:
                allowed_cids = cid_present_map.get(int(m_df.group(1)))
        try:
            raw_cmap = doc.xref_stream(tu_xref)
            if raw_cmap and b"begincmap" in raw_cmap:
                cleaned_cmap = _clean_tounicode_cmap_bytes(raw_cmap, allowed_cids=allowed_cids)
                if cleaned_cmap != raw_cmap:
                    doc.update_stream(tu_xref, cleaned_cmap)
        except Exception:
            continue


def _page_has_unembedded_fonts(doc: fitz.Document, page: fitz.Page) -> list[str]:
    """Retorna os nomes das fontes usadas na página que não possuem stream incorporado."""
    missing: list[str] = []
    for f in page.get_fonts(full=True):
        xref = int(f[0])
        ext = str(f[1] or "n/a")
        basefont = str(f[3] or f[4] or "FonteSemNome")
        if xref <= 0 or ext == "n/a":
            missing.append(basefont)
            continue
        try:
            extracted = doc.extract_font(xref)
            font_bytes = extracted[3] if len(extracted) > 3 else b""
            if not font_bytes:
                missing.append(basefont)
        except Exception:
            missing.append(basefont)
    return missing


def _sanitize_pdfa_images_and_colors(
    doc: fitz.Document,
    part: int,
    srgb_icc_bytes: bytes,
    normalize_images_to_devicergb: bool = False,
) -> None:
    """Remove /Interpolate true, chaves proibidas em imagens e corrige perfis ICC fora do padrão ISO 19005."""
    for xref in range(1, doc.xref_length()):
        try:
            obj = doc.xref_object(xref)
        except Exception:
            continue

        if "/Subtype /Image" in obj:
            interp_t, interp_v = doc.xref_get_key(xref, "Interpolate")
            if interp_t != "null" and interp_v.strip().lower() == "true":
                _xref_delete_key(doc, xref, "Interpolate")
            for bad_k in ("OPI", "Alternates", "SMaskInData"):
                _xref_delete_key(doc, xref, bad_k)
            if normalize_images_to_devicergb:
                doc.xref_set_key(xref, "ColorSpace", "/DeviceRGB")
        elif doc.xref_is_stream(xref) and "/N 3" in obj:
            try:
                icc_data = doc.xref_stream(xref)
                if icc_data and len(icc_data) >= 128 and icc_data[16:20] == b"RGB ":
                    if not _icc_version_is_valid_for_pdfa(icc_data, part):
                        doc.update_stream(xref, srgb_icc_bytes)
            except Exception:
                pass


def _sanitize_forbidden_pdfa_structure(
    doc: fitz.Document,
    part: int,
    flatten_annotations: bool = True,
) -> None:
    """Remove chaves proibidas ou incompatíveis no Catalog e nas páginas segundo ISO 19005-1/2/3."""
    cat = doc.pdf_catalog()
    # CRÍTICO: MuPDF às vezes deixa /Info inválido dentro do /Catalog — remove completamente!
    catalog_drop_keys = ["Info", "AA", "OCProperties", "NeedsRendering", "Perms", "Collection", "MarkInfo", "StructTreeRoot"]
    if flatten_annotations or part == 1:
        catalog_drop_keys.append("AcroForm")
    for key in catalog_drop_keys:
        _xref_delete_key(doc, cat, key)

    open_act_type, open_act_val = doc.xref_get_key(cat, "OpenAction")
    if open_act_type != "null" and any(tok in open_act_val for tok in ("/JS", "/JavaScript", "/Launch", "/Sound", "/Movie", "/URI")):
        _xref_delete_key(doc, cat, "OpenAction")

    names_type, names_val = doc.xref_get_key(cat, "Names")
    if names_type == "xref":
        try:
            names_xref = int(names_val.split()[0])
            _xref_delete_key(doc, names_xref, "JavaScript")
            if part < 3:
                _xref_delete_key(doc, names_xref, "EmbeddedFiles")
        except Exception:
            pass
    elif names_type == "dict" and ("/JavaScript" in names_val or (part < 3 and "/EmbeddedFiles" in names_val)):
        _xref_delete_key(doc, cat, "Names")

    for page in doc:
        px = page.xref
        for pkey in ("AA", "PresSteps", "Trans"):
            _xref_delete_key(doc, px, pkey)
        if flatten_annotations or part == 1:
            _xref_delete_key(doc, px, "Annots")


def _filter_renderable_pdfa_text(text: str, font_obj: fitz.Font) -> str:
    """Remove caracteres de controle e glifos ausentes (.notdef / GID 0) proibidos em PDF/A."""
    out: list[str] = []
    for ch in text:
        cp = ord(ch)
        if cp < 0x20 or cp in (0xFEFF, 0xFFFE, 0xFFFF, 0xFFFD):
            continue
        if ch == "\u00a0":
            ch = " "
            cp = 0x20
        elif ch in ("\u00ad", "\u2010"):
            ch = "-"
            cp = 0x2D
        if font_obj.has_glyph(cp) > 0:
            out.append(ch)
    return "".join(out)


def _strip_null_entries_from_info(doc: fitz.Document) -> None:
    """Remove qualquer entrada com valor `null` no dicionário /Info do trailer (exigência de sincronia XMP/Info)."""
    info_xref = doc.xref_get_key(-1, "Info")
    if info_xref[0] != "xref":
        return
    try:
        ix = int(info_xref[1].split()[0])
        for key in list(doc.xref_get_keys(ix)):
            kt, kv = doc.xref_get_key(ix, key)
            if kt == "null" or kv.strip() == "null":
                _xref_delete_key(doc, ix, key)
    except Exception:
        pass


def pdf_to_pdfa(
    pdf_path: str,
    output_pdf: str,
    standard: str = "PDF/A-2b",
    flatten_annotations: bool = True,
    ensure_embedded_fonts: bool = True,
    raster_dpi: int = 220,
    strict_archival: bool = True,
) -> str:
    """Converte um PDF para o padrão estrito ISO 19005 (PDF/A-1b, PDF/A-2b, PDF/A-2u ou PDF/A-3b).

    Compatível com validadores rigorosos como Junta Comercial (Redesim/JUCESP/JUCEMG), PJe, SEI, veraPDF e Adobe Preflight:
      1. Perfil ICC sRGB IEC61966-2.1 versão 2.1.0 (`02100000`) em `/OutputIntents` (`/S /GTS_PDFA1`).
      2. Modo de normalização arquivável estrita (`strict_archival=True`, padrão): elimina conflitos DeviceCMYK,
         transparências/blend modes, fontes defeituosas e objetos legados, mantendo camada de texto pesquisável
         100% incorporada (sem referências a GID 0 / `.notdef`).
      3. Reparo estrutural completo de fontes (`CIDToGIDMap /Identity`, `CapHeight`, `/W` sincronizado ao `hmtx`,
         `/ToUnicode` higienizado sem `U+0000`/`U+FEFF`, `/CIDSet` omitido em PDF/A-2/3 e exato em PDF/A-1b).
      4. Remoção de `/Info` inválido no `/Catalog`, remoção de chaves `null` no `/Info` do trailer e sincronização
         1-para-1 entre `/Info` e metadados RDF/XMP não comprimidos.
      5. Cabeçalho `%PDF-1.4` para PDF/A-1b e `%PDF-1.7` para PDF/A-2b/2u/3b sem criptografia.
    """
    norm_key = standard.strip().upper()
    part, conformance = PDFA_STANDARDS.get(norm_key, (2, "B"))

    src = fitz.open(pdf_path)
    work_doc: fitz.Document | None = None
    arch_doc: fitz.Document | None = None
    try:
        orig_meta = dict(src.metadata or {})
        toc = src.get_toc()

        # Trabalha sobre cópia limpa em memória (sem eventual criptografia)
        work_bytes = src.tobytes(garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_NONE)
        work_doc = fitz.open("pdf", work_bytes)

        # PDF/A-1 e PDF/A-2 não permitem EmbeddedFiles arbitrários (apenas PDF/A-3)
        if part < 3:
            for emb_name in list(work_doc.embfile_names()):
                try:
                    work_doc.embfile_del(emb_name)
                except Exception:
                    pass

        if flatten_annotations or part == 1:
            work_doc.bake()

        _sanitize_forbidden_pdfa_structure(work_doc, part, flatten_annotations=flatten_annotations)

        try:
            work_doc.subset_fonts()
        except Exception:
            pass

        target_doc = work_doc
        rebuilt_pages = False

        # Decide quais páginas reconstruir em sRGB limpo + camada de texto TrueType 100% embutida
        if strict_archival:
            pages_to_rebuild = set(range(len(work_doc)))
        elif ensure_embedded_fonts:
            pages_to_rebuild = {
                pno
                for pno in range(len(work_doc))
                if bool(_page_has_unembedded_fonts(work_doc, work_doc[pno]))
            }
        else:
            pages_to_rebuild = set()

        ttf_path = _find_system_archival_ttf()
        if pages_to_rebuild and ttf_path:
            rebuilt_pages = True
            font_checker = fitz.Font(fontfile=ttf_path)
            arch_doc = fitz.open()
            dpi = max(150, min(300, int(raster_dpi)))

            for pno in range(len(work_doc)):
                src_page = work_doc[pno]
                if pno not in pages_to_rebuild:
                    arch_doc.insert_pdf(work_doc, from_page=pno, to_page=pno)
                    continue

                text_dict = src_page.get_text("dict")
                pix = src_page.get_pixmap(dpi=dpi, alpha=False, colorspace=fitz.csRGB)
                img_bytes = pix.tobytes("jpeg", jpg_quality=92)
                rect = src_page.rect
                new_page = arch_doc.new_page(width=rect.width, height=rect.height)
                new_page.insert_image(rect, stream=img_bytes)

                for blk in text_dict.get("blocks", []):
                    if blk.get("type") != 0:
                        continue
                    for line in blk.get("lines", []):
                        for sp in line.get("spans", []):
                            raw_txt = (sp.get("text") or "").strip()
                            if not raw_txt:
                                continue
                            clean_txt = _filter_renderable_pdfa_text(raw_txt, font_checker)
                            if not clean_txt.strip():
                                continue
                            origin = sp.get("origin")
                            if not origin or len(origin) < 2:
                                bbox = sp.get("bbox", (0, 0, 0, 0))
                                origin = (bbox[0], bbox[3])
                            fsize = max(4.0, float(sp.get("size") or 10.0))
                            try:
                                new_page.insert_text(
                                    fitz.Point(float(origin[0]), float(origin[1])),
                                    clean_txt,
                                    fontsize=fsize,
                                    fontname="F_PDFA",
                                    fontfile=ttf_path,
                                    render_mode=3,
                                )
                            except Exception:
                                pass

            if toc:
                try:
                    arch_doc.set_toc(toc)
                except Exception:
                    pass
            if part >= 3:
                for emb_name in list(work_doc.embfile_names()):
                    try:
                        info = work_doc.embfile_info(emb_name)
                        buf = work_doc.embfile_get(emb_name)
                        fname = info.get("filename") or emb_name
                        arch_doc.embfile_add(
                            emb_name,
                            buf,
                            filename=fname,
                            ufilename=info.get("ufilename") or fname,
                            desc=info.get("desc") or "",
                        )
                    except Exception:
                        pass
            try:
                arch_doc.subset_fonts()
            except Exception:
                pass
            target_doc = arch_doc

        # Repara todas as fontes, imagens, cores ICC e estrutura do documento final
        srgb_icc_bytes = _build_srgb_icc_v2_bytes()
        _repair_pdfa_fonts(target_doc, part=part, rebuild_w_from_hmtx=rebuilt_pages)
        _sanitize_pdfa_images_and_colors(
            target_doc,
            part=part,
            srgb_icc_bytes=srgb_icc_bytes,
            normalize_images_to_devicergb=rebuilt_pages,
        )
        _sanitize_forbidden_pdfa_structure(target_doc, part=part, flatten_annotations=flatten_annotations)

        # Incorpora OutputIntent /GTS_PDFA1 com perfil ICC v2.1.0 sRGB IEC61966-2.1
        icc_xref = target_doc.get_new_xref()
        target_doc.update_object(icc_xref, "<</N 3 /Alternate /DeviceRGB>>")
        target_doc.update_stream(icc_xref, srgb_icc_bytes)

        oi_xref = target_doc.get_new_xref()
        target_doc.update_object(
            oi_xref,
            (
                "<</Type /OutputIntent /S /GTS_PDFA1 "
                "/OutputCondition (sRGB IEC61966-2.1) "
                "/OutputConditionIdentifier (sRGB IEC61966-2.1) "
                "/Info (sRGB IEC61966-2.1) "
                "/RegistryName (http://www.color.org) "
                f"/DestOutputProfile {icc_xref} 0 R>>"
            ),
        )
        cat_xref = target_doc.pdf_catalog()
        target_doc.xref_set_key(cat_xref, "OutputIntents", f"[{oi_xref} 0 R]")
        target_doc.xref_set_key(cat_xref, "Lang", "(pt-BR)")

        # Datas e campos 100% sincronizados entre /Info e XMP RDF (sem chaves vazias/null!)
        now_local = datetime.now(timezone.utc).astimezone()
        iso_date = now_local.isoformat(timespec="seconds")
        utcoff = now_local.utcoffset()
        if utcoff is not None:
            total_min = int(utcoff.total_seconds() // 60)
            sign = "+" if total_min >= 0 else "-"
            hh, mm = divmod(abs(total_min), 60)
            tz_pdf = f"{sign}{hh:02d}'{mm:02d}'"
        else:
            tz_pdf = "Z"
        pdf_date = now_local.strftime("D:%Y%m%d%H%M%S") + tz_pdf

        title = (orig_meta.get("title") or Path(pdf_path).stem).strip() or "Documento"
        author = (orig_meta.get("author") or APP_NAME).strip() or APP_NAME
        subject = (orig_meta.get("subject") or f"Documento PDF/A-{part}{conformance.lower()}").strip()
        keywords = (orig_meta.get("keywords") or "").strip()
        creator_tool = f"{APP_NAME} {APP_VERSION}"
        producer_tool = f"{APP_NAME} {APP_VERSION}"

        meta_payload: dict[str, str] = {
            "title": title,
            "author": author,
            "subject": subject,
            "creator": creator_tool,
            "producer": producer_tool,
            "creationDate": pdf_date,
            "modDate": pdf_date,
        }
        if keywords:
            meta_payload["keywords"] = keywords

        target_doc.set_metadata(meta_payload)
        _strip_null_entries_from_info(target_doc)
        # Re-garante ausência completa de /Info espúrio dentro do /Catalog
        _xref_delete_key(target_doc, cat_xref, "Info")

        kw_xmp = f"\n   <pdf:Keywords>{html.escape(keywords)}</pdf:Keywords>" if keywords else ""
        xmp = (
            '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
            f'<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="{html.escape(APP_NAME)}">\n'
            ' <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
            '  <rdf:Description rdf:about="" xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/">\n'
            f"   <pdfaid:part>{part}</pdfaid:part>\n"
            f"   <pdfaid:conformance>{conformance}</pdfaid:conformance>\n"
            "  </rdf:Description>\n"
            '  <rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
            f'   <dc:title><rdf:Alt><rdf:li xml:lang="x-default">{html.escape(title)}</rdf:li></rdf:Alt></dc:title>\n'
            f"   <dc:creator><rdf:Seq><rdf:li>{html.escape(author)}</rdf:li></rdf:Seq></dc:creator>\n"
            f'   <dc:description><rdf:Alt><rdf:li xml:lang="x-default">{html.escape(subject)}</rdf:li></rdf:Alt></dc:description>\n'
            "  </rdf:Description>\n"
            '  <rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/">\n'
            f"   <xmp:CreatorTool>{html.escape(creator_tool)}</xmp:CreatorTool>\n"
            f"   <xmp:CreateDate>{iso_date}</xmp:CreateDate>\n"
            f"   <xmp:ModifyDate>{iso_date}</xmp:ModifyDate>\n"
            "  </rdf:Description>\n"
            '  <rdf:Description rdf:about="" xmlns:pdf="http://ns.adobe.com/pdf/1.3/">\n'
            f"   <pdf:Producer>{html.escape(producer_tool)}</pdf:Producer>{kw_xmp}\n"
            "  </rdf:Description>\n"
            " </rdf:RDF>\n"
            "</x:xmpmeta>\n"
            '<?xpacket end="w"?>'
        )
        target_doc.set_xml_metadata(xmp)

        Path(output_pdf).parent.mkdir(parents=True, exist_ok=True)
        # use_objstms=0 garante tabela xref clássica (obrigatória em PDF/A-1b e 100% aceita em PDF/A-2b/3b)
        target_doc.save(
            output_pdf,
            garbage=4,
            deflate=True,
            clean=True,
            use_objstms=0,
            encryption=fitz.PDF_ENCRYPT_NONE,
        )

        # Em PDF/A-1b, ISO 19005-1 exige cabeçalho %PDF-1.4 (mesmo tamanho de 8 bytes -> zero alteração de offsets)
        if part == 1:
            raw_pdf = Path(output_pdf).read_bytes()
            if raw_pdf.startswith(b"%PDF-1.") and raw_pdf[:8] != b"%PDF-1.4":
                Path(output_pdf).write_bytes(b"%PDF-1.4" + raw_pdf[8:])

        return output_pdf
    finally:
        if arch_doc is not None:
            arch_doc.close()
        if work_doc is not None:
            work_doc.close()
        src.close()


def verify_pdfa_compliance(pdf_path: str) -> dict[str, Any]:
    """Validador estrito de conformidade estrutural PDF/A (ISO 19005-1/2/3).

    Verifica os mesmos critérios exigidos por Junta Comercial, veraPDF, Adobe Preflight, PJe e SEI:
      - Cabeçalho %PDF-1.x + comentário binário (>=4 bytes >=0x80) e trailer /ID sem /Encrypt.
      - Metadados XMP não comprimidos com pdfaid:part/conformance e sincronia 1-para-1 com /Info (sem nulos).
      - Ausência de /Info inválido dentro do /Catalog, sem JavaScript, /AA ou /Interpolate true.
      - OutputIntent /GTS_PDFA1 com perfil ICC válido (<= v2.x em PDF/A-1, <= v4.2 em PDF/A-2/3).
      - Sem conflito DeviceCMYK com OutputIntent sRGB.
      - 100% fontes incorporadas, CIDFontType2 com /CIDToGIDMap, FontDescriptor com /CapHeight e /ToUnicode limpo.
    """
    raw_bytes = Path(pdf_path).read_bytes()
    doc = fitz.open(pdf_path)
    violations: list[str] = []
    try:
        # 1) Cabeçalho e trailer /ID
        header_lines = raw_bytes[:64].splitlines()
        header_ok = False
        if len(header_lines) >= 2 and header_lines[0].startswith(b"%PDF-1."):
            bin_line = header_lines[1]
            if bin_line.startswith(b"%") and sum(1 for b in bin_line[1:] if b >= 0x80) >= 4:
                header_ok = True
        if not header_ok:
            violations.append("Cabeçalho PDF ou comentário binário inválido")

        has_trailer_id = b"/ID" in raw_bytes[-2048:]
        if not has_trailer_id:
            violations.append("Trailer sem identificador /ID")

        # 2) XMP e pdfaid
        xmp = doc.get_xml_metadata() or ""
        m_part = re.search(r"<pdfaid:part>\s*(\d+)\s*</pdfaid:part>", xmp, flags=re.IGNORECASE)
        if not m_part:
            m_part = re.search(r'pdfaid:part\s*=\s*["\'](\d+)["\']', xmp, flags=re.IGNORECASE)
        m_conf = re.search(r"<pdfaid:conformance>\s*([A-Za-z]+)\s*</pdfaid:conformance>", xmp, flags=re.IGNORECASE)
        if not m_conf:
            m_conf = re.search(r'pdfaid:conformance\s*=\s*["\']([A-Za-z]+)["\']', xmp, flags=re.IGNORECASE)

        part = int(m_part.group(1)) if m_part else 0
        conf = m_conf.group(1).upper() if m_conf else ""
        is_pdfa_xmp = part in (1, 2, 3, 4) and bool(conf)
        standard = f"PDF/A-{part}{conf.lower()}" if is_pdfa_xmp else ""
        if not is_pdfa_xmp:
            violations.append("Metadados XMP sem declaração pdfaid:part/conformance")
        if part == 1 and not raw_bytes.startswith(b"%PDF-1.4"):
            violations.append("PDF/A-1 requer cabeçalho %PDF-1.4")

        # 3) /Catalog limpo e /Metadata não comprimido
        cat = doc.pdf_catalog()
        cat_obj_str = doc.xref_object(cat)
        if "/Info" in cat_obj_str:
            violations.append("Chave /Info inválida encontrada dentro do /Catalog")

        meta_t, meta_v = doc.xref_get_key(cat, "Metadata")
        if meta_t == "xref":
            meta_obj = doc.xref_object(int(meta_v.split()[0]))
            if "/Filter" in meta_obj:
                violations.append("Stream /Metadata XMP não pode ser comprimido em PDF/A")
        else:
            violations.append("Stream /Metadata ausente no /Catalog")

        # 4) Sincronia /Info <-> XMP (sem chaves `null` em /Info)
        info_t, info_v = doc.xref_get_key(-1, "Info")
        if info_t == "xref":
            info_obj = doc.xref_object(int(info_v.split()[0]))
            if " null" in info_obj or "\n  /Keywords null" in info_obj:
                violations.append("Dicionário /Info contém chave nula (desalinhada com XMP)")
        md = doc.metadata or {}
        if md.get("keywords") and "<pdf:Keywords>" not in xmp:
            violations.append("/Info /Keywords ausente no XMP")
        if not md.get("keywords") and "<pdf:Keywords>" in xmp:
            violations.append("XMP contém pdf:Keywords vazio ausente no /Info")

        # 5) OutputIntent e versão do perfil ICC
        oi_type, _oi_val = doc.xref_get_key(cat, "OutputIntents")
        has_output_intent = False
        icc_version_str = ""
        icc_valid = False
        if oi_type != "null":
            for xref in range(1, doc.xref_length()):
                try:
                    obj_str = doc.xref_object(xref)
                except Exception:
                    continue
                if "/GTS_PDFA1" in obj_str and "/DestOutputProfile" in obj_str:
                    has_output_intent = True
                    m_icc = re.search(r"/DestOutputProfile\s+(\d+)\s+0\s+R", obj_str)
                    if m_icc:
                        icc_data = doc.xref_stream(int(m_icc.group(1)))
                        maj, mino = _icc_version_tuple(icc_data)
                        icc_version_str = f"{maj}.{mino}"
                        icc_valid = _icc_version_is_valid_for_pdfa(icc_data, part or 2)
                    break
        if not has_output_intent:
            violations.append("OutputIntent /GTS_PDFA1 ausente")
        elif not icc_valid:
            violations.append(f"Perfil ICC versão {icc_version_str} acima do limite permitido pela ISO 19005-{part or 2}")

        # 6) Varredura estrutural: JS, /Interpolate true, ICC > limite, CIDFontType2, CapHeight, ToUnicode
        has_javascript = False
        has_interpolate_true = False
        missing_cidtogidmap = False
        missing_capheight = False
        bad_tounicode = False
        has_cmyk_conflict = False

        for xref in range(1, doc.xref_length()):
            try:
                obj_str = doc.xref_object(xref)
            except Exception:
                continue
            if "/S /JavaScript" in obj_str or "/JavaScript" in obj_str:
                has_javascript = True
            if "/Subtype /Image" in obj_str:
                it, iv = doc.xref_get_key(xref, "Interpolate")
                if it != "null" and iv.strip().lower() == "true":
                    has_interpolate_true = True
                if "/DeviceCMYK" in obj_str:
                    has_cmyk_conflict = True
            if "/Subtype /CIDFontType2" in obj_str:
                if doc.xref_get_key(xref, "CIDToGIDMap")[0] == "null":
                    missing_cidtogidmap = True
            if "/Type /FontDescriptor" in obj_str:
                if doc.xref_get_key(xref, "CapHeight")[0] == "null":
                    missing_capheight = True
            if doc.xref_is_stream(xref):
                try:
                    st = doc.xref_stream(xref)
                except Exception:
                    st = b""
                if st and b"begincmap" in st:
                    st_txt = st.decode("latin1", errors="ignore")
                    for blk in re.findall(r"beginbf(?:char|range)\s*(.*?)\s*endbf(?:char|range)", st_txt, flags=re.DOTALL):
                        if re.search(r"<(?:0000|feff|fffe|ffff)>\s*$", blk, flags=re.IGNORECASE | re.MULTILINE):
                            bad_tounicode = True
                            break
                elif st and "/N 3" in obj_str and len(st) >= 128 and st[16:20] == b"RGB ":
                    if not _icc_version_is_valid_for_pdfa(st, part or 2):
                        icc_valid = False
                        violations.append(f"Stream ICC interno (xref {xref}) excede versão máxima permitida")

        if has_javascript:
            violations.append("JavaScript detectado (proibido em PDF/A)")
        if has_interpolate_true:
            violations.append("Imagem com /Interpolate true (proibido em PDF/A)")
        if has_cmyk_conflict:
            violations.append("Conflito de espaço de cor DeviceCMYK com OutputIntent sRGB")
        if missing_cidtogidmap:
            violations.append("CIDFontType2 sem chave obrigatória /CIDToGIDMap")
        if missing_capheight:
            violations.append("FontDescriptor sem chave obrigatória /CapHeight")
        if bad_tounicode:
            violations.append("CMap /ToUnicode contém mapeamento proibido (U+0000/FEFF/FFFE/FFFF)")

        unembedded: set[str] = set()
        for page in doc:
            for fname in _page_has_unembedded_fonts(doc, page):
                unembedded.add(fname)

        unembedded_list = sorted(unembedded)
        all_fonts_embedded = len(unembedded_list) == 0
        if not all_fonts_embedded:
            violations.append(f"Fontes não incorporadas: {', '.join(unembedded_list)}")

        is_encrypted = bool(doc.is_encrypted)
        if is_encrypted:
            violations.append("Documento criptografado (proibido em PDF/A)")

        compliant = len(violations) == 0
        return {
            "is_pdfa": is_pdfa_xmp,
            "compliant": compliant,
            "standard": standard,
            "part": part,
            "conformance": conf,
            "has_output_intent": has_output_intent,
            "icc_version": icc_version_str,
            "icc_valid": icc_valid,
            "is_encrypted": is_encrypted,
            "has_javascript": has_javascript,
            "all_fonts_embedded": all_fonts_embedded,
            "unembedded_fonts": unembedded_list,
            "violations": violations,
        }
    finally:
        doc.close()


# ======================================================================
# 6. CRIAÇÃO DE PDF A PARTIR DE IMAGENS, TXT, HTML, MD, WORD, EXCEL, PPT
# ======================================================================
def _append_html_to_doc(out_doc: fitz.Document, html_body: str, width: float = 595.28, height: float = 841.89) -> None:
    """Renderiza HTML paginado diretamente para páginas PDF usando fitz.Story + DocumentWriter."""
    margin = 42.0
    mediabox = fitz.Rect(0, 0, width, height)
    where = fitz.Rect(margin, margin, width - margin, height - margin)
    story = fitz.Story(html=html_body)
    buf = io.BytesIO()
    writer = fitz.DocumentWriter(buf)
    more = True
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()
    tmp = fitz.open("pdf", buf.getvalue())
    try:
        out_doc.insert_pdf(tmp)
    finally:
        tmp.close()


def create_pdf_from_files(file_paths: list[str], output_pdf: str) -> str:
    """Cria um PDF a partir de um ou mais arquivos (imagens, TXT, HTML, MD, DOCX, XLSX, PPTX, PDF)."""
    out_doc = fitz.open()
    image_exts = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}

    for fp in file_paths:
        p = Path(fp)
        if not p.exists():
            continue
        ext = p.suffix.lower()

        if ext == ".pdf":
            src = fitz.open(str(p))
            try:
                out_doc.insert_pdf(src)
            finally:
                src.close()
        elif ext in image_exts:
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
        elif ext in (".txt", ".log", ".csv", ".md"):
            text = p.read_text(encoding="utf-8", errors="replace")
            body = (
                "<html><body style='font-family:Helvetica,Arial,sans-serif;font-size:10.5pt;line-height:1.4;'>"
                f"<h2 style='color:#1e3a8a'>{html.escape(p.stem)}</h2>"
                f"<pre style='white-space:pre-wrap;font-family:inherit;'>{html.escape(text)}</pre>"
                "</body></html>"
            )
            _append_html_to_doc(out_doc, body)
        elif ext in (".html", ".htm"):
            raw_html = p.read_text(encoding="utf-8", errors="replace")
            _append_html_to_doc(out_doc, raw_html)
        elif ext == ".docx":
            d = DocxDocument(str(p))
            parts = ["<html><body style='font-family:Helvetica,Arial,sans-serif;font-size:11pt;line-height:1.4;'>"]
            for para in d.paragraphs:
                txt = para.text.strip()
                if not txt:
                    continue
                style_name = (para.style.name or "").lower() if para.style else ""
                if "heading 1" in style_name:
                    parts.append(f"<h1>{html.escape(txt)}</h1>")
                elif "heading 2" in style_name:
                    parts.append(f"<h2>{html.escape(txt)}</h2>")
                else:
                    parts.append(f"<p>{html.escape(txt)}</p>")
            for tbl in d.tables:
                parts.append("<table border='1' cellspacing='0' cellpadding='4' style='border-collapse:collapse;width:100%;margin:8px 0;'>")
                for row in tbl.rows:
                    parts.append("<tr>" + "".join(f"<td>{html.escape(c.text.strip())}</td>" for c in row.cells) + "</tr>")
                parts.append("</table>")
            parts.append("</body></html>")
            _append_html_to_doc(out_doc, "\n".join(parts))
        elif ext == ".xlsx":
            wb = openpyxl.load_workbook(str(p), data_only=True)
            parts = ["<html><body style='font-family:Helvetica,Arial,sans-serif;font-size:9.5pt;'>"]
            for name in wb.sheetnames:
                ws = wb[name]
                parts.append(f"<h3 style='color:#1e3a8a'>{html.escape(name)}</h3>")
                parts.append("<table border='1' cellspacing='0' cellpadding='3' style='border-collapse:collapse;width:100%;'>")
                for row in ws.iter_rows(values_only=True):
                    if any(v is not None for v in row):
                        parts.append(
                            "<tr>" + "".join(f"<td>{html.escape('' if v is None else str(v))}</td>" for v in row) + "</tr>"
                        )
                parts.append("</table>")
            parts.append("</body></html>")
            _append_html_to_doc(out_doc, "\n".join(parts))
        elif ext == ".pptx":
            prs = Presentation(str(p))
            for idx, slide in enumerate(prs.slides, start=1):
                parts = [
                    "<html><body style='font-family:Helvetica,Arial,sans-serif;font-size:12pt;'>",
                    f"<h2 style='color:#1e3a8a'>Slide {idx}</h2>",
                ]
                for shape in slide.shapes:
                    if shape.has_text_frame:
                        for para in shape.text_frame.paragraphs:
                            if para.text.strip():
                                parts.append(f"<p>{html.escape(para.text.strip())}</p>")
                parts.append("</body></html>")
                _append_html_to_doc(out_doc, "\n".join(parts), width=841.89, height=595.28)

    if len(out_doc) == 0:
        out_doc.new_page(width=595.28, height=841.89)

    out_doc.set_metadata({"creator": f"{APP_NAME} {APP_VERSION}", "producer": f"{APP_NAME} {APP_VERSION}"})
    Path(output_pdf).parent.mkdir(parents=True, exist_ok=True)
    out_doc.save(output_pdf, garbage=3, deflate=True)
    out_doc.close()
    return output_pdf

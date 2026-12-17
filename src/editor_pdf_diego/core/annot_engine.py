"""Motor de anotações, revisão, carimbos, assinaturas manuscritas e medição em PDF."""

from __future__ import annotations

import io
import json
import math
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import fitz  # PyMuPDF
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from editor_pdf_diego import APP_NAME
from editor_pdf_diego.config import UNIT_TO_PT, get_data_dir
from editor_pdf_diego.core.document_engine import PDFDocumentSession


@dataclass
class AnnotationItem:
    page_index: int
    xref: int
    kind: str
    rect: tuple[float, float, float, float]
    author: str
    content: str
    subject: str
    color_rgb: tuple[float, float, float]
    opacity: float
    created: str


BUILTIN_STAMPS: dict[str, tuple[str, tuple[int, int, int]]] = {
    "APROVADO": ("APROVADO", (22, 138, 62)),
    "CONFIDENCIAL": ("CONFIDENCIAL", (198, 35, 35)),
    "RASCUNHO": ("RASCUNHO", (214, 128, 12)),
    "REVISADO": ("REVISADO", (28, 99, 196)),
    "URGENTE": ("URGENTE", (185, 28, 28)),
    "PAGO": ("PAGO", (15, 118, 110)),
    "CÓPIA": ("CÓPIA", (100, 116, 139)),
    "ASSINE AQUI": ("ASSINE AQUI", (124, 58, 237)),
    "FINAL": ("VERSÃO FINAL", (30, 64, 175)),
}


def _safe_color(color: Any) -> tuple[float, float, float]:
    if isinstance(color, (list, tuple)) and len(color) >= 3:
        return (float(color[0]), float(color[1]), float(color[2]))
    return (1.0, 0.85, 0.0)


def list_annotations(session: PDFDocumentSession, page_index: int | None = None) -> list[AnnotationItem]:
    pages = [page_index] if page_index is not None else list(range(session.page_count))
    items: list[AnnotationItem] = []
    for pno in pages:
        page = session.doc[pno]
        for annot in page.annots() or []:
            info = annot.info or {}
            colors = annot.colors or {}
            col = _safe_color(colors.get("stroke") or colors.get("fill"))
            items.append(
                AnnotationItem(
                    page_index=pno,
                    xref=int(annot.xref),
                    kind=str(annot.type[1]) if annot.type else "Annot",
                    rect=tuple(annot.rect),
                    author=str(info.get("title") or ""),
                    content=str(info.get("content") or ""),
                    subject=str(info.get("subject") or ""),
                    color_rgb=col,
                    opacity=float(annot.opacity if annot.opacity >= 0 else 1.0),
                    created=str(info.get("creationDate") or info.get("modDate") or ""),
                )
            )
    return items


# ======================================================================
# 1. MARCAÇÕES DE TEXTO
# ======================================================================
def add_text_markup(
    session: PDFDocumentSession,
    page_index: int,
    kind: str,  # "highlight" | "underline" | "strikeout" | "squiggly" | "area_highlight" | "caret"
    rects: list[tuple[float, float, float, float]],
    color_rgb: tuple[float, float, float] = (1.0, 0.92, 0.23),
    opacity: float = 0.5,
    author: str = "Diego",
    content: str = "",
) -> int:
    if not rects:
        raise ValueError("Nenhuma área selecionada para marcação.")
    session.push_undo_state()
    page = session.doc[page_index]
    fitz_rects = [fitz.Rect(r) for r in rects]

    if kind == "highlight":
        annot = page.add_highlight_annot(fitz_rects)
    elif kind == "underline":
        annot = page.add_underline_annot(fitz_rects)
    elif kind == "strikeout":
        annot = page.add_strikeout_annot(fitz_rects)
    elif kind == "squiggly":
        annot = page.add_squiggly_annot(fitz_rects)
    elif kind == "caret":
        annot = page.add_caret_annot(fitz_rects[0].tl)
    elif kind == "area_highlight":
        annot = page.add_rect_annot(fitz_rects[0])
        annot.set_colors(stroke=color_rgb, fill=color_rgb)
        annot.set_border(width=0)
        annot.set_opacity(min(0.45, opacity))
        annot.set_info(title=author, content=content, subject="Destaque de Área")
        annot.update()
        return int(annot.xref)
    else:
        raise ValueError(f"Tipo de marcação inválido: {kind}")

    annot.set_colors(stroke=color_rgb)
    annot.set_opacity(max(0.1, min(1.0, opacity)))
    annot.set_info(title=author, content=content, subject=kind.capitalize())
    annot.update()
    return int(annot.xref)


# ======================================================================
# 2. NOTAS AUTOADESIVAS E TEXTOS DE ANOTAÇÃO
# ======================================================================
def add_sticky_note(
    session: PDFDocumentSession,
    page_index: int,
    point: tuple[float, float],
    text: str,
    author: str = "Diego",
    color_rgb: tuple[float, float, float] = (1.0, 0.85, 0.1),
    icon: str = "Note",
) -> int:
    session.push_undo_state()
    page = session.doc[page_index]
    annot = page.add_text_annot(fitz.Point(point), text, icon=icon)
    annot.set_colors(stroke=color_rgb)
    annot.set_info(title=author, content=text, subject="Nota Autoadesiva")
    annot.update()
    return int(annot.xref)


def add_freetext_annotation(
    session: PDFDocumentSession,
    page_index: int,
    rect: tuple[float, float, float, float],
    text: str,
    kind: str = "textbox",  # "typewriter" | "textbox" | "callout"
    font_size: float = 11.0,
    text_color: tuple[float, float, float] = (0.1, 0.1, 0.1),
    fill_color: tuple[float, float, float] | None = (1.0, 0.99, 0.88),
    border_color: tuple[float, float, float] | None = (0.85, 0.65, 0.1),
    callout_points: list[tuple[float, float]] | None = None,
    author: str = "Diego",
) -> int:
    session.push_undo_state()
    page = session.doc[page_index]
    f_fill = None if kind == "typewriter" else fill_color
    f_border = None if kind == "typewriter" else border_color
    kwargs: dict[str, Any] = {
        "fontsize": font_size,
        "fontname": "helv",
        "text_color": text_color,
        "fill_color": f_fill,
        "align": 0,
    }
    if kind == "callout" and callout_points and len(callout_points) >= 2:
        kwargs["callout"] = [fitz.Point(p) for p in callout_points[:3]]
        kwargs["line_end"] = fitz.PDF_ANNOT_LE_OPEN_ARROW
    annot = page.add_freetext_annot(fitz.Rect(rect), text, **kwargs)
    if f_border is not None:
        annot.set_border(width=1.0)
    annot.set_info(title=author, content=text, subject=f"Anotação {kind}")
    annot.update()
    return int(annot.xref)


# ======================================================================
# 3. FORMAS GEOMÉTRICAS E DESENHO LIVRE (LÁPIS)
# ======================================================================
def add_shape_annotation(
    session: PDFDocumentSession,
    page_index: int,
    shape_type: str,  # "rect" | "circle" | "line" | "arrow" | "polyline" | "polygon" | "cloud"
    points_or_rect: Any,
    stroke_color: tuple[float, float, float] = (0.88, 0.16, 0.16),
    fill_color: tuple[float, float, float] | None = None,
    border_width: float = 2.0,
    dashed: bool = False,
    opacity: float = 1.0,
    author: str = "Diego",
    content: str = "",
) -> int:
    session.push_undo_state()
    page = session.doc[page_index]

    if shape_type in ("rect", "cloud"):
        annot = page.add_rect_annot(fitz.Rect(points_or_rect))
        if shape_type == "cloud":
            annot.set_border(width=border_width, clouds=2)
        else:
            annot.set_border(width=border_width, dashes=[4, 3] if dashed else None)
    elif shape_type == "circle":
        annot = page.add_circle_annot(fitz.Rect(points_or_rect))
        annot.set_border(width=border_width, dashes=[4, 3] if dashed else None)
    elif shape_type in ("line", "arrow"):
        p1, p2 = fitz.Point(points_or_rect[0]), fitz.Point(points_or_rect[1])
        annot = page.add_line_annot(p1, p2)
        annot.set_border(width=border_width, dashes=[4, 3] if dashed else None)
        if shape_type == "arrow":
            annot.set_line_ends(fitz.PDF_ANNOT_LE_NONE, fitz.PDF_ANNOT_LE_CLOSED_ARROW)
    elif shape_type == "polyline":
        pts = [fitz.Point(p) for p in points_or_rect]
        annot = page.add_polyline_annot(pts)
        annot.set_border(width=border_width, dashes=[4, 3] if dashed else None)
    elif shape_type == "polygon":
        pts = [fitz.Point(p) for p in points_or_rect]
        annot = page.add_polygon_annot(pts)
        annot.set_border(width=border_width, dashes=[4, 3] if dashed else None)
    else:
        raise ValueError(f"Forma não suportada: {shape_type}")

    annot.set_colors(stroke=stroke_color, fill=fill_color)
    annot.set_opacity(max(0.05, min(1.0, opacity)))
    annot.set_info(title=author, content=content, subject=f"Forma: {shape_type}")
    annot.update()
    return int(annot.xref)


def add_ink_annotation(
    session: PDFDocumentSession,
    page_index: int,
    strokes: list[list[tuple[float, float]]],
    color_rgb: tuple[float, float, float] = (0.1, 0.35, 0.85),
    width: float = 2.0,
    opacity: float = 1.0,
    author: str = "Diego",
) -> int:
    if not strokes:
        raise ValueError("Nenhum traço fornecido para desenho livre.")
    session.push_undo_state()
    page = session.doc[page_index]
    annot = page.add_ink_annot(strokes)
    annot.set_colors(stroke=color_rgb)
    annot.set_border(width=width)
    annot.set_opacity(max(0.05, min(1.0, opacity)))
    annot.set_info(title=author, content="Desenho à mão livre", subject="Lápis")
    annot.update()
    return int(annot.xref)


# ======================================================================
# 4. CARIMBOS (PADRÃO, DINÂMICOS E PERSONALIZADOS)
# ======================================================================
def render_stamp_png(
    label: str,
    color_rgb_255: tuple[int, int, int] = (198, 35, 35),
    subtitle: str = "",
    width: int = 440,
    height: int = 130,
) -> bytes:
    """Gera uma imagem PNG transparente de carimbo profissional em alta resolução."""
    img = Image.new("RGBA", (width, height), (255, 255, 255, 0))
    draw = ImageDraw.Draw(img)
    r, g, b = color_rgb_255
    border_col = (r, g, b, 235)
    fill_col = (r, g, b, 24)

    draw.rounded_rectangle([8, 8, width - 8, height - 8], radius=16, fill=fill_col, outline=border_col, width=6)
    draw.rounded_rectangle([18, 18, width - 18, height - 18], radius=10, outline=(r, g, b, 150), width=2)

    try:
        font_main = ImageFont.truetype("arialbd.ttf", 40 if len(label) <= 12 else 30)
        font_sub = ImageFont.truetype("arial.ttf", 18)
    except Exception:
        font_main = ImageFont.load_default()
        font_sub = ImageFont.load_default()

    bbox = draw.textbbox((0, 0), label, font=font_main)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    ty = (height - th) // 2 - (12 if subtitle else 4)
    draw.text(((width - tw) // 2, ty), label, fill=border_col, font=font_main)

    if subtitle:
        sb = draw.textbbox((0, 0), subtitle, font=font_sub)
        sw = sb[2] - sb[0]
        draw.text(((width - sw) // 2, ty + th + 10), subtitle, fill=(r, g, b, 210), font=font_sub)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def add_stamp(
    session: PDFDocumentSession,
    page_index: int,
    rect: tuple[float, float, float, float],
    stamp_name: str = "APROVADO",
    custom_text: str | None = None,
    custom_image_path: str | None = None,
    color_rgb_255: tuple[int, int, int] = (198, 35, 35),
    dynamic: bool = False,
    author: str = "Diego",
) -> int:
    """Aplica carimbo padrão, dinâmico (com autor + data/hora) ou imagem personalizada."""
    session.push_undo_state()
    page = session.doc[page_index]
    target = fitz.Rect(rect)

    if custom_image_path and Path(custom_image_path).exists():
        img = Image.open(custom_image_path).convert("RGBA")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        png_bytes = buf.getvalue()
        label = Path(custom_image_path).stem
    else:
        if custom_text:
            label = custom_text.upper()
            col = color_rgb_255
        else:
            label, col = BUILTIN_STAMPS.get(stamp_name.upper(), (stamp_name.upper(), color_rgb_255))
        subtitle = f"Por {author} em {datetime.now().strftime('%d/%m/%Y %H:%M')}" if dynamic else ""
        png_bytes = render_stamp_png(label=label, color_rgb_255=col, subtitle=subtitle)

    # Insere a imagem do carimbo e registra uma anotação associada para rastreabilidade no painel de comentários
    page.insert_image(target, stream=png_bytes, keep_proportion=True, overlay=True)
    annot = page.add_rect_annot(target)
    annot.set_colors(stroke=(0, 0, 0))
    annot.set_border(width=0)
    annot.set_opacity(0.01)
    annot.set_info(title=author, content=f"Carimbo: {label}", subject="Carimbo")
    annot.update()
    return int(annot.xref)


def save_custom_stamp(name: str, text: str = "", color_rgb_255: tuple[int, int, int] = (30, 64, 175), image_path: str | None = None) -> str:
    stamps_dir = get_data_dir() / "stamps"
    safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in name).strip() or "carimbo"
    out = stamps_dir / f"{safe}.png"
    if image_path and Path(image_path).exists():
        Image.open(image_path).convert("RGBA").save(str(out), format="PNG")
    else:
        out.write_bytes(render_stamp_png(label=(text or name).upper(), color_rgb_255=color_rgb_255))
    return str(out)


def list_custom_stamps() -> list[dict[str, str]]:
    stamps_dir = get_data_dir() / "stamps"
    return [{"name": p.stem, "path": str(p)} for p in sorted(stamps_dir.glob("*.png"))]


# ======================================================================
# 5. ASSINATURA VISUAL / MANUSCRITA (COM REMOÇÃO DE FUNDO BRANCO)
# ======================================================================
def remove_white_background(image_path_or_bytes: str | bytes, threshold: int = 235) -> bytes:
    """Converte pixels claros de fundo em transparência real para assinaturas escaneadas ou desenhadas."""
    img = (
        Image.open(io.BytesIO(image_path_or_bytes))
        if isinstance(image_path_or_bytes, (bytes, bytearray))
        else Image.open(image_path_or_bytes)
    ).convert("RGBA")
    arr = np.array(img)
    r, g, b, a = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2], arr[:, :, 3]
    white_mask = (r > threshold) & (g > threshold) & (b > threshold)
    arr[white_mask, 3] = 0
    out_img = Image.fromarray(arr, mode="RGBA")
    bbox = out_img.getbbox()
    if bbox:
        out_img = out_img.crop(bbox)
    buf = io.BytesIO()
    out_img.save(buf, format="PNG")
    return buf.getvalue()


def create_typed_signature_png(name: str, color_rgb_255: tuple[int, int, int] = (15, 23, 42)) -> bytes:
    """Cria uma imagem PNG transparente de assinatura estilizada a partir de texto."""
    w, h = 520, 150
    img = Image.new("RGBA", (w, h), (255, 255, 255, 0))
    draw = ImageDraw.Draw(img)
    font = None
    for candidate in ("segoescb.ttf", "segoeprb.ttf", "pristina.ttf", "vivaldi.ttf", "georgiai.ttf", "ariali.ttf"):
        try:
            font = ImageFont.truetype(candidate, 54)
            break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default()
    bbox = draw.textbbox((0, 0), name, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(((w - tw) // 2, (h - th) // 2 - 4), name, fill=(*color_rgb_255, 255), font=font)
    # Linha elegante abaixo
    draw.line([(40, h - 26), (w - 40, h - 26)], fill=(*color_rgb_255, 110), width=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def save_visual_signature(name: str, png_bytes: bytes) -> str:
    sig_dir = get_data_dir() / "signatures"
    safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in name).strip() or "assinatura"
    out = sig_dir / f"{safe}.png"
    out.write_bytes(png_bytes)
    return str(out)


def list_visual_signatures() -> list[dict[str, str]]:
    sig_dir = get_data_dir() / "signatures"
    return [{"name": p.stem, "path": str(p)} for p in sorted(sig_dir.glob("*.png"))]


def place_visual_signature(
    session: PDFDocumentSession,
    page_index: int,
    rect: tuple[float, float, float, float],
    signature_png_path_or_bytes: str | bytes,
    author: str = "Diego",
) -> None:
    session.push_undo_state()
    page = session.doc[page_index]
    png_bytes = (
        bytes(signature_png_path_or_bytes)
        if isinstance(signature_png_path_or_bytes, (bytes, bytearray))
        else Path(signature_png_path_or_bytes).read_bytes()
    )
    page.insert_image(fitz.Rect(rect), stream=png_bytes, keep_proportion=True, overlay=True)


# ======================================================================
# 6. ANEXO NA PÁGINA E MEDIÇÃO (DISTÂNCIA, PERÍMETRO, ÁREA)
# ======================================================================
def add_file_attachment_annotation(
    session: PDFDocumentSession,
    page_index: int,
    point: tuple[float, float],
    file_path: str,
    author: str = "Diego",
) -> int:
    p = Path(file_path)
    data = p.read_bytes()
    session.push_undo_state()
    page = session.doc[page_index]
    annot = page.add_file_annot(fitz.Point(point), data, filename=p.name, desc=f"Anexo: {p.name}", icon="Paperclip")
    annot.set_info(title=author, content=f"Arquivo anexado: {p.name}", subject="Anexo")
    annot.update()
    return int(annot.xref)


def compute_measurement(
    kind: str,  # "distance" | "perimeter" | "area"
    points: list[tuple[float, float]],
    unit: str = "mm",
    scale_factor: float = 1.0,
) -> tuple[float, str]:
    """Calcula distância, perímetro ou área a partir de coordenadas PDF (pontos) na unidade escolhida."""
    pt_per_unit = UNIT_TO_PT.get(unit, UNIT_TO_PT["mm"])
    if len(points) < 2:
        return (0.0, f"0.00 {unit}")

    def dist(a: tuple[float, float], b: tuple[float, float]) -> float:
        return math.hypot(b[0] - a[0], b[1] - a[1]) / pt_per_unit * scale_factor

    if kind == "distance":
        val = dist(points[0], points[-1])
        return (val, f"{val:.2f} {unit}")
    if kind == "perimeter":
        total = sum(dist(points[i], points[i + 1]) for i in range(len(points) - 1))
        return (total, f"Perímetro: {total:.2f} {unit}")
    if kind == "area":
        if len(points) < 3:
            return (0.0, f"0.00 {unit}²")
        # Fórmula de Shoelace
        area_pt2 = 0.5 * abs(
            sum(
                points[i][0] * points[(i + 1) % len(points)][1]
                - points[(i + 1) % len(points)][0] * points[i][1]
                for i in range(len(points))
            )
        )
        area_unit2 = area_pt2 / (pt_per_unit**2) * (scale_factor**2)
        return (area_unit2, f"Área: {area_unit2:.2f} {unit}²")
    raise ValueError(f"Tipo de medição inválido: {kind}")


def add_measurement_annotation(
    session: PDFDocumentSession,
    page_index: int,
    kind: str,
    points: list[tuple[float, float]],
    unit: str = "mm",
    scale_factor: float = 1.0,
    author: str = "Diego",
) -> tuple[int, str]:
    _, label = compute_measurement(kind, points, unit=unit, scale_factor=scale_factor)
    shape_map = {"distance": "arrow", "perimeter": "polyline", "area": "polygon"}
    payload = [points[0], points[-1]] if kind == "distance" else points
    xref = add_shape_annotation(
        session,
        page_index,
        shape_type=shape_map[kind],
        points_or_rect=payload,
        stroke_color=(0.05, 0.45, 0.78),
        fill_color=(0.05, 0.45, 0.78) if kind == "area" else None,
        border_width=1.8,
        opacity=0.35 if kind == "area" else 0.95,
        author=author,
        content=label,
    )
    # Adiciona também rótulo visível próximo ao primeiro ponto
    p0 = points[0]
    page = session.doc[page_index]
    label_rect = fitz.Rect(p0[0], max(4, p0[1] - 18), p0[0] + max(95, len(label) * 6.5), p0[1] + 2)
    lbl_annot = page.add_freetext_annot(
        label_rect,
        label,
        fontsize=9,
        text_color=(0.04, 0.25, 0.55),
        fill_color=(0.94, 0.97, 1.0),
    )
    lbl_annot.set_border(width=1.0)
    lbl_annot.set_info(title=author, content=label, subject=f"Medição ({kind})")
    lbl_annot.update()
    return (xref, label)


# ======================================================================
# 7. ATUALIZAÇÃO, EXCLUSÃO, EXPORTAÇÃO/IMPORTAÇÃO E RESUMO DE COMENTÁRIOS
# ======================================================================
def update_annotation(
    session: PDFDocumentSession,
    page_index: int,
    xref: int,
    content: str | None = None,
    color_rgb: tuple[float, float, float] | None = None,
    opacity: float | None = None,
    author: str | None = None,
) -> bool:
    page = session.doc[page_index]
    for annot in page.annots() or []:
        if int(annot.xref) == xref:
            session.push_undo_state()
            info = dict(annot.info or {})
            if content is not None:
                info["content"] = content
            if author is not None:
                info["title"] = author
            annot.set_info(info)
            if color_rgb is not None:
                annot.set_colors(stroke=color_rgb)
            if opacity is not None:
                annot.set_opacity(max(0.05, min(1.0, opacity)))
            annot.update()
            return True
    return False


def delete_annotation(session: PDFDocumentSession, page_index: int, xref: int) -> bool:
    page = session.doc[page_index]
    for annot in page.annots() or []:
        if int(annot.xref) == xref:
            session.push_undo_state()
            page.delete_annot(annot)
            return True
    return False


def erase_annotations_at_point(session: PDFDocumentSession, page_index: int, point: tuple[float, float], radius: float = 12.0) -> int:
    page = session.doc[page_index]
    hit_rect = fitz.Rect(point[0] - radius, point[1] - radius, point[0] + radius, point[1] + radius)
    targets = [a for a in (page.annots() or []) if a.rect.intersects(hit_rect)]
    if not targets:
        return 0
    session.push_undo_state()
    for a in targets:
        page.delete_annot(a)
    return len(targets)


def export_annotations_json(session: PDFDocumentSession, output_path: str) -> int:
    items = [asdict(a) for a in list_annotations(session)]
    Path(output_path).write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(items)


def import_annotations_json(session: PDFDocumentSession, json_path: str) -> int:
    data = json.loads(Path(json_path).read_text(encoding="utf-8"))
    imported = 0
    for item in data:
        pno = int(item.get("page_index", 0))
        if pno < 0 or pno >= session.page_count:
            continue
        rect = tuple(item.get("rect", [50, 50, 150, 80]))
        kind = str(item.get("kind", "")).lower()
        col = tuple(item.get("color_rgb", [1.0, 0.85, 0.0]))
        author = str(item.get("author", "Diego"))
        content = str(item.get("content", ""))
        if "highlight" in kind:
            add_text_markup(session, pno, "highlight", [rect], color_rgb=col, author=author, content=content)
        elif "underline" in kind:
            add_text_markup(session, pno, "underline", [rect], color_rgb=col, author=author, content=content)
        elif "strike" in kind:
            add_text_markup(session, pno, "strikeout", [rect], color_rgb=col, author=author, content=content)
        elif "text" in kind and "free" not in kind:
            add_sticky_note(session, pno, (rect[0], rect[1]), content or "Nota importada", author=author, color_rgb=col)
        elif "free" in kind:
            add_freetext_annotation(session, pno, rect, content or "Texto", author=author)
        else:
            add_shape_annotation(session, pno, "rect", rect, stroke_color=col, author=author, content=content)
        imported += 1
    return imported


def export_comments_summary_pdf(session: PDFDocumentSession, output_path: str) -> str:
    """Gera um PDF limpo de Resumo de Comentários agrupado por página."""
    items = list_annotations(session)
    doc = fitz.open()
    page = doc.new_page(width=595.28, height=841.89)
    page.insert_text((45, 55), f"Resumo de Comentários — {session.display_name}", fontsize=16, fontname="helv", color=(0.1, 0.25, 0.5))
    page.insert_text(
        (45, 76),
        f"Gerado por {APP_NAME} em {datetime.now().strftime('%d/%m/%Y %H:%M')} • Total: {len(items)} anotação(ões)",
        fontsize=9.5,
        fontname="helv",
        color=(0.35, 0.35, 0.35),
    )
    y = 105.0
    if not items:
        page.insert_text((45, y), "Este documento não contém comentários ou anotações.", fontsize=11, fontname="helv")
    else:
        for idx, it in enumerate(items, start=1):
            if y > 770:
                page = doc.new_page(width=595.28, height=841.89)
                y = 50.0
            header = f"#{idx}  Página {it.page_index + 1}  |  Tipo: {it.kind}  |  Autor: {it.author or 'N/D'}"
            page.insert_text((45, y), header, fontsize=10, fontname="helv", color=(0.12, 0.3, 0.6))
            y += 15
            body = (it.content or it.subject or "(sem texto)").replace("\n", " ")[:180]
            page.insert_text((58, y), body, fontsize=9.5, fontname="helv", color=(0.15, 0.15, 0.15))
            y += 22

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    doc.save(output_path, garbage=3, deflate=True)
    doc.close()
    return output_path

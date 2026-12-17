"""Motor de edição de conteúdo PDF: texto, imagens, links, marca d'água, plano de fundo, cabeçalho/rodapé e Bates."""

from __future__ import annotations

import html
import io
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable

import fitz  # PyMuPDF
from PIL import Image, ImageOps

from editor_pdf_diego.core.document_engine import PDFDocumentSession


@dataclass
class EditableTextBlock:
    block_index: int
    rect: tuple[float, float, float, float]
    text: str
    font_name: str
    font_size: float
    color_rgb: tuple[float, float, float]
    bold: bool = False
    italic: bool = False
    serif: bool = False
    monospace: bool = False
    align: str = "left"
    line_height: float = 1.22
    first_line_indent: float = 0.0
    raw_font_name: str = ""
    font_xref: int = 0


# Mapeamento de fontes TrueType reais do Windows (Regular, Bold, Italic, BoldItalic)
WINDOWS_FONTS_DIR = Path(r"C:\Windows\Fonts")

WINDOWS_FONT_CATALOG: dict[str, dict[str, str]] = {
    "Times New Roman": {"r": "times.ttf", "b": "timesbd.ttf", "i": "timesi.ttf", "bi": "timesbi.ttf"},
    "Georgia": {"r": "georgia.ttf", "b": "georgiab.ttf", "i": "georgiai.ttf", "bi": "georgiaz.ttf"},
    "Cambria": {"r": "cambria.ttc", "b": "cambriab.ttf", "i": "cambriai.ttf", "bi": "cambriaz.ttf"},
    "Palatino Linotype": {"r": "pala.ttf", "b": "palab.ttf", "i": "palai.ttf", "bi": "palabi.ttf"},
    "Garamond": {"r": "gara.ttf", "b": "garabd.ttf", "i": "garait.ttf", "bi": "garabd.ttf"},
    "Book Antiqua": {"r": "bkant.ttf", "b": "bkant.ttf", "i": "bkant.ttf", "bi": "bkant.ttf"},
    "Arial": {"r": "arial.ttf", "b": "arialbd.ttf", "i": "ariali.ttf", "bi": "arialbi.ttf"},
    "Calibri": {"r": "calibri.ttf", "b": "calibrib.ttf", "i": "calibrii.ttf", "bi": "calibriz.ttf"},
    "Segoe UI": {"r": "segoeui.ttf", "b": "segoeuib.ttf", "i": "segoeuii.ttf", "bi": "segoeuiz.ttf"},
    "Verdana": {"r": "verdana.ttf", "b": "verdanab.ttf", "i": "verdanai.ttf", "bi": "verdanaz.ttf"},
    "Tahoma": {"r": "tahoma.ttf", "b": "tahomabd.ttf", "i": "tahoma.ttf", "bi": "tahomabd.ttf"},
    "Trebuchet MS": {"r": "trebuc.ttf", "b": "trebucbd.ttf", "i": "trebucit.ttf", "bi": "trebucbi.ttf"},
    "Courier New": {"r": "cour.ttf", "b": "courbd.ttf", "i": "couri.ttf", "bi": "courbi.ttf"},
    "Consolas": {"r": "consola.ttf", "b": "consolab.ttf", "i": "consolai.ttf", "bi": "consolaz.ttf"},
}

AVAILABLE_EDITOR_FONTS: list[str] = [
    name
    for name, files in WINDOWS_FONT_CATALOG.items()
    if (WINDOWS_FONTS_DIR / files["r"]).exists()
] or ["Arial", "Times New Roman", "Courier New"]


def strip_subset_prefix(font_name: str) -> str:
    """Remove prefixo de subconjunto PDF de 6 letras maiúsculas (ex.: 'ABCDEF+MinionPro-Bold' -> 'MinionPro-Bold')."""
    if "+" in font_name:
        prefix, rest = font_name.split("+", 1)
        if len(prefix) == 6 and prefix.isalpha() and prefix.isupper():
            return rest
    return font_name


def resolve_windows_font_family(
    raw_font_name: str,
    serif: bool = False,
    monospace: bool = False,
) -> str:
    """Resolve o nome de fonte do PDF (mesmo proprietária/subset) para a fonte TrueType mais fiel disponível no Windows."""
    clean = strip_subset_prefix(raw_font_name or "").strip()
    if clean in WINDOWS_FONT_CATALOG and (WINDOWS_FONTS_DIR / WINDOWS_FONT_CATALOG[clean]["r"]).exists():
        return clean

    low = re.sub(r"[^a-z0-9]", "", clean.lower())

    # Mapeamento por semelhança tipográfica (fontes comuns de editoração/manuais/Office)
    rules: list[tuple[tuple[str, ...], str]] = [
        (("times", "tiro", "nimbusroman", "liberationserif", "ptserif", "tnr"), "Times New Roman"),
        (("georgia", "charter", "utopia", "century", "centuryschoolbook", "baskerville"), "Georgia"),
        (("cambria", "minion", "constantia", "sabon", "bembo", "caslon", "stone", "merriweather"), "Cambria"),
        (("palatino", "palladio", "pagella"), "Palatino Linotype"),
        (("garamond", "stempel", "ebgaramond"), "Garamond"),
        (("bookantiqua", "bookman", "antiqua"), "Book Antiqua"),
        (("calibri", "carlito", "myriad", "frutiger", "opensans", "lato", "sourcesans", "candara", "corbel"), "Calibri"),
        (("segoe", "roboto", "inter", "notosans", "ubuntu"), "Segoe UI"),
        (("verdana", "geneva"), "Verdana"),
        (("tahoma", "lucida"), "Tahoma"),
        (("trebuchet",), "Trebuchet MS"),
        (("consola", "monaco", "menlo", "firacode", "jetbrains"), "Consolas"),
        (("courier", "cour", "freemono", "liberationmono", "dejavusansmono", "mono"), "Courier New"),
        (("arial", "helv", "helvetica", "nimbus", "liberationsans", "univers", "futura", "swiss", "gothic", "din"), "Arial"),
    ]
    for keywords, target in rules:
        if any(k in low for k in keywords):
            if target in WINDOWS_FONT_CATALOG and (WINDOWS_FONTS_DIR / WINDOWS_FONT_CATALOG[target]["r"]).exists():
                return target

    # Fallback tipográfico fiel usando as flags reais da fonte do PDF (Monospace / Serif / Sans)
    if monospace and (WINDOWS_FONTS_DIR / "cour.ttf").exists():
        return "Courier New"
    if (serif or "serif" in low or "roman" in low) and (WINDOWS_FONTS_DIR / "times.ttf").exists():
        return "Times New Roman"
    if (WINDOWS_FONTS_DIR / "arial.ttf").exists():
        return "Arial"
    return AVAILABLE_EDITOR_FONTS[0]


def _build_windows_font_css(family_name: str, css_alias: str = "EdpFont") -> tuple[str, fitz.Archive | None]:
    """Monta regras @font-face com os arquivos TrueType reais de C:\\Windows\\Fonts."""
    files = WINDOWS_FONT_CATALOG.get(family_name)
    if not files or not WINDOWS_FONTS_DIR.exists():
        return ("", None)
    reg = files["r"] if (WINDOWS_FONTS_DIR / files["r"]).exists() else None
    if not reg:
        return ("", None)
    bold_f = files["b"] if (WINDOWS_FONTS_DIR / files["b"]).exists() else reg
    ital_f = files["i"] if (WINDOWS_FONTS_DIR / files["i"]).exists() else reg
    bi_f = files["bi"] if (WINDOWS_FONTS_DIR / files["bi"]).exists() else bold_f

    css = (
        f"@font-face {{ font-family: '{css_alias}'; src: url('{reg}'); font-weight: normal; font-style: normal; }}\n"
        f"@font-face {{ font-family: '{css_alias}'; src: url('{bold_f}'); font-weight: bold; font-style: normal; }}\n"
        f"@font-face {{ font-family: '{css_alias}'; src: url('{ital_f}'); font-weight: normal; font-style: italic; }}\n"
        f"@font-face {{ font-family: '{css_alias}'; src: url('{bi_f}'); font-weight: bold; font-style: italic; }}\n"
    )
    return (css, fitz.Archive(str(WINDOWS_FONTS_DIR)))


def _is_subset_font_name(font_name: str) -> bool:
    if "+" in font_name:
        prefix, _ = font_name.split("+", 1)
        return len(prefix) == 6 and prefix.isalpha() and prefix.isupper()
    return False


def _try_extract_embedded_font_archive(
    doc: fitz.Document,
    font_xref: int,
    text: str,
    raw_font_name: str = "",
    css_alias: str = "EdpEmbeddedOrig",
) -> tuple[str, fitz.Archive] | None:
    """Tenta extrair a fonte incorporada completa do PDF. Ignora subconjuntos (XXXXXX+) para evitar glifos em branco/CMap parcial."""
    if font_xref <= 0:
        return None
    if _is_subset_font_name(raw_font_name):
        return None
    try:
        base_name, ext, _, buf = doc.extract_font(font_xref)
        if _is_subset_font_name(base_name or ""):
            return None
        if not buf or len(buf) < 12_000 or ext.lower() not in ("ttf", "otf"):
            return None
        fobj = fitz.Font(fontbuffer=buf)
        if getattr(fobj, "glyph_count", 0) < 180:
            return None
        needed = {ch for ch in text if not ch.isspace()}
        if not needed:
            return None
        for ch in needed:
            if fobj.has_glyph(ord(ch)) <= 0:
                return None
        fname = f"embedded_orig.{ext.lower()}"
        arch = fitz.Archive()
        arch.add(buf, fname)
        css = (
            f"@font-face {{ font-family: '{css_alias}'; src: url('{fname}'); font-weight: normal; font-style: normal; }}\n"
            f"@font-face {{ font-family: '{css_alias}'; src: url('{fname}'); font-weight: bold; font-style: normal; }}\n"
            f"@font-face {{ font-family: '{css_alias}'; src: url('{fname}'); font-weight: normal; font-style: italic; }}\n"
            f"@font-face {{ font-family: '{css_alias}'; src: url('{fname}'); font-weight: bold; font-style: italic; }}\n"
        )
        return (css, arch)
    except Exception:
        return None


@dataclass
class PageImageInfo:
    xref: int
    width: int
    height: int
    rects: list[tuple[float, float, float, float]]
    ext: str = "png"


@dataclass
class LinkInfo:
    index: int
    rect: tuple[float, float, float, float]
    kind: str  # "uri" | "goto" | "launch" | "other"
    target: str


def _int_color_to_rgb(color_int: int) -> tuple[float, float, float]:
    r = ((color_int >> 16) & 255) / 255.0
    g = ((color_int >> 8) & 255) / 255.0
    b = (color_int & 255) / 255.0
    return (r, g, b)


def _rgb_to_hex(rgb: tuple[float, float, float]) -> str:
    r = max(0, min(255, int(round(rgb[0] * 255))))
    g = max(0, min(255, int(round(rgb[1] * 255))))
    b = max(0, min(255, int(round(rgb[2] * 255))))
    return f"#{r:02x}{g:02x}{b:02x}"


# Caracteres típicos de fontes PDF com tabela /ToUnicode quebrada ou ausente
_GARBLED_SPECIALS = set("!\"#$%&'*+/<=>?@[\\]^_`{|}~")


def is_garbled_pdf_text(text: str) -> bool:
    """Detecta texto corrompido extraído de fontes PDF sem mapa /ToUnicode válido (ex.: '!"#$%&' ( ) $#**+')."""
    cleaned = (text or "").strip()
    if not cleaned:
        return False

    # Caractere de substituição Unicode ou Área de Uso Privado (PUA) indica falha direta de CMap
    if "\ufffd" in cleaned:
        return True
    pua_count = sum(1 for ch in cleaned if 0xE000 <= ord(ch) <= 0xF8FF or ord(ch) < 32 and ch not in "\n\r\t")
    if pua_count >= 2 or (len(cleaned) >= 4 and pua_count / len(cleaned) > 0.15):
        return True

    non_space = [ch for ch in cleaned if not ch.isspace()]
    if len(non_space) < 5:
        return False

    # Ignora strings comuns válidas: e-mails, URLs, CPFs, CNPJs, datas, moedas, telefones
    if re.fullmatch(r"[\d\s.,:/\-+()R$%]+", cleaned):
        return False
    if re.fullmatch(r"https?://\S+|[\w.+-]+@[\w-]+\.[\w.-]+", cleaned):
        return False

    weird_count = sum(1 for ch in non_space if ch in _GARBLED_SPECIALS)
    paren_punct_count = sum(1 for ch in non_space if ch in "(),.;:")
    alpha_count = sum(1 for ch in non_space if ch.isalpha())
    total = len(non_space)

    weird_ratio = weird_count / total
    non_alnum_ratio = (weird_count + paren_punct_count) / total
    alpha_ratio = alpha_count / total

    # Sinais fortes de mapa de glifos deslocado (ex.: '!"#$%&\' ( ) $#**+ ,) ./# (/)01*,) 23 4**.5')
    if weird_ratio >= 0.18:
        return True
    if total >= 12 and non_alnum_ratio >= 0.35 and alpha_ratio < 0.50:
        return True
    # Sequências de 3+ símbolos estranhos seguidos fora de separadores comuns (---, ___, ...)
    if re.search(r"[!\"#$%&'*+/<=>?@\[\\\]^`{|}~]{3,}", cleaned):
        return True
    # Palavras com símbolos estranhos embutidos no meio (ex.: J"*',F&/** ou E-dR; .( M #^d:)
    tokens = cleaned.split()
    if len(tokens) >= 3:
        garbled_tokens = sum(
            1 for tok in tokens if any(c in _GARBLED_SPECIALS for c in tok) and not re.match(r"^(R\$|https?://|[\w.+-]+@)", tok)
        )
        if garbled_tokens / len(tokens) >= 0.45:
            return True

    return False


def recover_block_text_if_garbled(
    session: PDFDocumentSession,
    page_index: int,
    block: EditableTextBlock,
    dpi: int = 300,
) -> tuple[str, bool]:
    """Retorna o texto legível do bloco; se a fonte tiver CMap quebrado, recupera o texto real via OCR offline."""
    if not is_garbled_pdf_text(block.text):
        return (block.text, False)
    try:
        from editor_pdf_diego.core import ocr_engine

        pad = 3.0
        x0, y0, x1, y1 = block.rect
        page_r = session.doc[page_index].rect
        clip = (
            max(0.0, x0 - pad),
            max(0.0, y0 - pad),
            min(page_r.width, x1 + pad),
            min(page_r.height, y1 + pad),
        )
        recovered, _ = ocr_engine.ocr_area(session, page_index, clip, dpi=dpi, language="pt")
        if recovered and recovered.strip():
            return (recovered.strip(), True)
    except Exception:
        pass
    return (block.text, False)


def sample_background_color(
    page: fitz.Page,
    rect: fitz.Rect,
) -> tuple[float, float, float]:
    """Amostra a cor predominante do fundo imediatamente ao redor do bloco para apagamento invisível."""
    try:
        clip = (fitz.Rect(rect) + (-2.0, -2.0, 2.0, 2.0)) & page.rect
        if clip.width < 4 or clip.height < 4:
            return (1.0, 1.0, 1.0)
        pix = page.get_pixmap(dpi=72, clip=clip, alpha=False)
        im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        w, h = im.size
        samples = [
            im.getpixel((0, 0)),
            im.getpixel((w - 1, 0)),
            im.getpixel((0, h - 1)),
            im.getpixel((w - 1, h - 1)),
            im.getpixel((w // 2, 0)),
            im.getpixel((w // 2, h - 1)),
        ]
        # Escolhe o pixel mais claro/predominante das bordas (evita pegar traço de letra)
        samples.sort(key=lambda p: p[0] + p[1] + p[2], reverse=True)
        top = samples[min(1, len(samples) - 1)]
        return (top[0] / 255.0, top[1] / 255.0, top[2] / 255.0)
    except Exception:
        return (1.0, 1.0, 1.0)


def _build_styled_html(
    text: str,
    font_family: str = "Arial",
    font_size: float = 11.0,
    color_rgb: tuple[float, float, float] = (0.0, 0.0, 0.0),
    align: str = "left",
    bold: bool = False,
    italic: bool = False,
    underline: bool = False,
    strikeout: bool = False,
    line_height: float = 1.22,
    first_line_indent: float = 0.0,
    css_font_override: str | None = None,
) -> str:
    css_font = f"'{css_font_override}', sans-serif" if css_font_override else f"'{font_family}', Arial, sans-serif"
    decorations = []
    if underline:
        decorations.append("underline")
    if strikeout:
        decorations.append("line-through")
    dec_css = " ".join(decorations) if decorations else "none"
    weight_css = "bold" if bold else "normal"
    style_css = "italic" if italic else "normal"
    color_hex = _rgb_to_hex(color_rgb)
    indent_css = f"text-indent:{first_line_indent:.1f}pt;" if first_line_indent >= 2.0 else ""
    escaped = html.escape(text).replace("\n", "<br/>")
    return (
        f'<div style="font-family:{css_font}; font-size:{font_size:.2f}pt; '
        f'color:{color_hex}; text-align:{align}; font-weight:{weight_css}; '
        f'font-style:{style_css}; text-decoration:{dec_css}; '
        f'line-height:{line_height:.2f}; {indent_css} margin:0; padding:0;">{escaped}</div>'
    )


def _insert_rich_text(
    page: fitz.Page,
    rect: fitz.Rect,
    text: str,
    font_family: str = "Arial",
    font_size: float = 11.0,
    color_rgb: tuple[float, float, float] = (0.0, 0.0, 0.0),
    align: str = "left",
    bold: bool = False,
    italic: bool = False,
    underline: bool = False,
    strikeout: bool = False,
    line_height: float = 1.22,
    first_line_indent: float = 0.0,
    rotate: int = 0,
    overlay: bool = True,
    oc: int = 0,
    serif: bool = False,
    monospace: bool = False,
    embedded_font_xref: int = 0,
    raw_font_name: str = "",
    allow_embedded_font: bool = False,
) -> None:
    """Insere texto UTF-8 preservando fonte incorporada completa (Tier 1) ou TrueType real do Windows (Tier 2) em escala 1:1."""
    target = fitz.Rect(rect)
    if target.width < 12:
        target.x1 = target.x0 + 120
    if target.height < font_size * 1.4:
        target.y1 = target.y0 + font_size * 1.6

    css = ""
    archive: fitz.Archive | None = None
    css_alias: str | None = None

    # Tier 1: tenta reutilizar a própria fonte incorporada (apenas se não for subset)
    if allow_embedded_font and embedded_font_xref > 0 and page.parent is not None:
        emb = _try_extract_embedded_font_archive(page.parent, embedded_font_xref, text, raw_font_name=raw_font_name)
        if emb is not None:
            css, archive = emb
            css_alias = "EdpEmbeddedOrig"

    # Tier 2: fonte TrueType real e completa do Windows (Times New Roman, Georgia, Cambria, Palatino, Arial, Calibri, etc.)
    if archive is None:
        resolved_family = resolve_windows_font_family(font_family, serif=serif, monospace=monospace)
        css, archive = _build_windows_font_css(resolved_family, css_alias="EdpWinFont")
        if archive is not None:
            css_alias = "EdpWinFont"

    markup = _build_styled_html(
        text=text,
        font_family=font_family,
        font_size=font_size,
        color_rgb=color_rgb,
        align=align,
        bold=bold,
        italic=italic,
        underline=underline,
        strikeout=strikeout,
        line_height=line_height,
        first_line_indent=first_line_indent,
        css_font_override=css_alias,
    )
    try:
        # Tenta primeiro em escala exata 1.0 (scale_low=1) para nunca encolher a letra!
        spare_height, _ = page.insert_htmlbox(
            target, markup, css=css or None, archive=archive, scale_low=1, rotate=rotate, overlay=overlay, oc=oc
        )
        if spare_height < 0:
            # Cresce a caixa verticalmente o suficiente para acomodar o texto sem encolher a fonte
            extra_h = max(font_size * 2.5, abs(spare_height) + font_size * 1.8)
            expanded = fitz.Rect(
                target.x0,
                target.y0,
                target.x1,
                min(page.rect.height - 4, target.y1 + extra_h),
            )
            spare2, _ = page.insert_htmlbox(
                expanded, markup, css=css or None, archive=archive, scale_low=1, rotate=rotate, overlay=overlay, oc=oc
            )
            if spare2 < 0:
                page.insert_htmlbox(
                    expanded, markup, css=css or None, archive=archive, scale_low=0.5, rotate=rotate, overlay=overlay, oc=oc
                )
    except Exception:
        align_map = {"left": 0, "center": 1, "right": 2, "justify": 3}
        base_font = "cour" if monospace else ("tiro" if serif else "helv")
        page.insert_textbox(
            target,
            text,
            fontsize=font_size,
            fontname=base_font,
            color=color_rgb,
            align=align_map.get(align, 0),
            rotate=rotate,
            overlay=overlay,
            oc=oc,
        )


# ======================================================================
# 1. EDIÇÃO DE TEXTO
# ======================================================================
def _normalize_font_key(name: str) -> str:
    """Normaliza nome PostScript/TrueType de fonte para cruzar get_text('dict') com page.get_fonts()."""
    s = strip_subset_prefix(name or "").lower()
    s = re.sub(r"[^a-z0-9]", "", s)
    for suffix in ("psmt", "mt", "regular", "roman", "std", "pro"):
        if s.endswith(suffix) and len(s) > len(suffix) + 2:
            s = s[: -len(suffix)]
    return s


def _build_page_font_xref_map(page: fitz.Page) -> dict[str, int]:
    """Mapeia nomes de fontes da página (exatos e normalizados) para seus xrefs no PDF."""
    fmap: dict[str, int] = {}
    for f in page.get_fonts(full=True):
        xref = int(f[0])
        basefont = str(f[3] or "")
        if basefont:
            clean = strip_subset_prefix(basefont)
            fmap[basefont] = xref
            fmap[clean] = xref
            fmap[clean.lower()] = xref
            norm = _normalize_font_key(clean)
            if norm:
                fmap[norm] = xref
    return fmap


def _analyze_span_style(span: dict, font_xref_map: dict[str, int]) -> dict:
    raw_font = str(span.get("font", "Arial"))
    clean_font = strip_subset_prefix(raw_font)
    low = clean_font.lower()
    norm = _normalize_font_key(clean_font)
    flags = int(span.get("flags", 0))
    bold = bool(flags & 16) or any(k in low for k in ("bold", "heavy", "black", "demi", "semibold", "medi"))
    italic = bool(flags & 2) or any(k in low for k in ("italic", "oblique", "slant"))
    serif = bool(flags & 4) or any(k in low for k in ("serif", "roman", "times", "georgia", "cambria", "minion", "garamond", "palatino", "book", "century"))
    monospace = bool(flags & 8) or any(k in low for k in ("mono", "cour", "consola", "fixed"))
    resolved = resolve_windows_font_family(clean_font, serif=serif, monospace=monospace)
    xref = (
        font_xref_map.get(raw_font)
        or font_xref_map.get(clean_font)
        or font_xref_map.get(low)
        or font_xref_map.get(norm)
        or 0
    )
    if xref == 0 and norm:
        for k, v in font_xref_map.items():
            if len(k) >= 4 and (norm.startswith(k) or k.startswith(norm)):
                xref = v
                break
    return {
        "raw_font": raw_font,
        "resolved_font": resolved,
        "font_size": float(span.get("size", 11.0)),
        "color_rgb": _int_color_to_rgb(int(span.get("color", 0))),
        "bold": bold,
        "italic": italic,
        "serif": serif,
        "monospace": monospace,
        "font_xref": xref,
    }


def _infer_block_alignment_and_indent(
    lines: list[dict],
    block_bbox: tuple[float, float, float, float],
) -> tuple[str, float]:
    """Detecta alinhamento real e recuo de primeira linha sem confundir recuo de parágrafo com alinhamento à direita."""
    if len(lines) < 2:
        return ("left", 0.0)
    bx0, _, bx1, _ = block_bbox
    bw = max(1.0, bx1 - bx0)

    # Detecta recuo clássico de primeira linha (Linha 0 recuada 5–45pt e linhas seguintes alinhadas à esquerda)
    first_x0 = lines[0]["bbox"][0]
    rest_x0s = [ln["bbox"][0] for ln in lines[1:]]
    rest_flush_left = all(abs(x - bx0) <= 5.0 for x in rest_x0s)
    first_indent = 0.0
    if rest_flush_left and 4.0 <= (first_x0 - bx0) <= min(48.0, bw * 0.25):
        first_indent = round(first_x0 - bx0, 1)

    # Só considera alinhado à direita se TODAS as linhas (inclusive a última!) encostam na margem direita
    # e pelo menos uma linha tem grande espaço livre à esquerda
    all_flush_right = all(abs(bx1 - ln["bbox"][2]) <= 5.0 for ln in lines)
    any_short_left = any((ln["bbox"][0] - bx0) > 18.0 for ln in lines)
    if all_flush_right and any_short_left and not rest_flush_left:
        return ("right", 0.0)

    # Só considera centralizado se TODAS as linhas (inclusive a última) estiverem centradas no eixo do bloco
    b_center = (bx0 + bx1) / 2.0
    all_centered = all(abs(((ln["bbox"][0] + ln["bbox"][2]) / 2.0) - b_center) <= 6.0 for ln in lines)
    varying_widths = (max(ln["bbox"][2] - ln["bbox"][0] for ln in lines) - min(ln["bbox"][2] - ln["bbox"][0] for ln in lines)) > 16.0
    if all_centered and varying_widths and not rest_flush_left:
        return ("center", 0.0)

    # Para parágrafos normais (esquerda ou justificado), mantém "left" para edição fluida sem esticar espaços artificiais
    return ("left", first_indent)


def _reflow_paragraph_lines(lines: list[dict], line_texts: list[str], block_bbox: tuple[float, float, float, float]) -> str:
    """Recompõe linhas quebradas automaticamente em parágrafo contínuo (reunindo hifenização de fim de linha), mantendo quebras curtas intencionais."""
    if len(line_texts) <= 1:
        return line_texts[0].strip() if line_texts else ""

    bx0, _, bx1, _ = block_bbox
    bw = max(1.0, bx1 - bx0)
    parts: list[str] = []

    for idx, txt in enumerate(line_texts):
        cur = txt.strip()
        if not cur:
            continue
        if idx == 0:
            parts.append(cur)
            continue

        prev_bbox = lines[idx - 1]["bbox"]
        prev_txt = parts[-1] if parts else ""
        # Verifica se a linha anterior alcançou perto da borda direita (quebra automática de parágrafo)
        prev_reaches_right = (bx1 - prev_bbox[2]) <= max(36.0, bw * 0.16)
        is_bullet = bool(re.match(r"^([•●◦▪■\-–—*]|\d+[.)]|[a-zA-Z][.)])\s+", cur))

        if prev_reaches_right and not is_bullet:
            # Se terminou com hífen de quebra de palavra (ex.: "genu-" + "ínos"), junta sem espaço!
            if prev_txt.endswith("-") and not prev_txt.endswith(" -") and len(prev_txt) >= 3 and prev_txt[-2].isalpha() and cur[0].islower():
                parts[-1] = prev_txt[:-1] + cur
            else:
                parts[-1] = prev_txt + " " + cur
        else:
            parts.append(cur)

    return "\n".join(parts).strip()


def get_text_blocks(
    session: PDFDocumentSession,
    page_index: int,
    mode: str = "paragraph",  # "paragraph" | "line"
) -> list[EditableTextBlock]:
    page = session.doc[page_index]
    data = page.get_text("dict")
    font_xref_map = _build_page_font_xref_map(page)
    result: list[EditableTextBlock] = []
    idx = 0

    for block in data.get("blocks", []):
        if block.get("type") != 0:
            continue
        lines = block.get("lines", [])
        if not lines:
            continue

        if mode == "line":
            for ln in lines:
                spans = ln.get("spans", [])
                if not spans:
                    continue
                txt = "".join(s.get("text", "") for s in spans).replace("\xa0", " ").replace("\xad", "-").strip()
                if not txt:
                    continue
                dom_span = max(spans, key=lambda s: len((s.get("text") or "").strip()))
                st = _analyze_span_style(dom_span, font_xref_map)
                result.append(
                    EditableTextBlock(
                        block_index=idx,
                        rect=tuple(ln["bbox"]),
                        text=txt,
                        font_name=st["resolved_font"],
                        font_size=st["font_size"],
                        color_rgb=st["color_rgb"],
                        bold=st["bold"],
                        italic=st["italic"],
                        serif=st["serif"],
                        monospace=st["monospace"],
                        align="left",
                        line_height=1.22,
                        raw_font_name=st["raw_font"],
                        font_xref=st["font_xref"],
                    )
                )
                idx += 1
        else:
            line_texts = []
            non_empty_lines = []
            span_weights: list[tuple[int, dict]] = []
            for ln in lines:
                spans = ln.get("spans", [])
                for sp in spans:
                    w = len((sp.get("text") or "").strip())
                    if w > 0:
                        span_weights.append((w, sp))
                lt = "".join(s.get("text", "") for s in spans).replace("\xa0", " ").replace("\xad", "-")
                if lt.strip():
                    line_texts.append(lt)
                    non_empty_lines.append(ln)
            bbox = tuple(block["bbox"])
            full_text = _reflow_paragraph_lines(non_empty_lines, line_texts, bbox)
            if not full_text or not span_weights:
                continue

            # Escolhe o span dominante por quantidade de caracteres (evita pegar bullet ou primeira letra em negrito)
            _, dom_span = max(span_weights, key=lambda item: item[0])
            st = _analyze_span_style(dom_span, font_xref_map)

            # Calcula line-height real entre linhas do bloco
            line_h_ratio = 1.22
            if len(non_empty_lines) >= 2 and st["font_size"] > 1.0:
                steps = [
                    non_empty_lines[i + 1]["bbox"][1] - non_empty_lines[i]["bbox"][1]
                    for i in range(len(non_empty_lines) - 1)
                    if non_empty_lines[i + 1]["bbox"][1] > non_empty_lines[i]["bbox"][1] + 2.0
                ]
                if steps:
                    avg_step = sum(steps) / len(steps)
                    line_h_ratio = max(1.05, min(1.75, avg_step / st["font_size"]))

            inferred_align, first_indent = _infer_block_alignment_and_indent(non_empty_lines, bbox)
            result.append(
                EditableTextBlock(
                    block_index=idx,
                    rect=bbox,
                    text=full_text,
                    font_name=st["resolved_font"],
                    font_size=st["font_size"],
                    color_rgb=st["color_rgb"],
                    bold=st["bold"],
                    italic=st["italic"],
                    serif=st["serif"],
                    monospace=st["monospace"],
                    align=inferred_align,
                    line_height=round(line_h_ratio, 2),
                    first_line_indent=first_indent,
                    raw_font_name=st["raw_font"],
                    font_xref=st["font_xref"],
                )
            )
            idx += 1

    return result


def edit_text_block(
    session: PDFDocumentSession,
    page_index: int,
    old_rect: tuple[float, float, float, float],
    new_text: str,
    new_rect: tuple[float, float, float, float] | None = None,
    font_family: str = "Arial",
    font_size: float = 11.0,
    color_rgb: tuple[float, float, float] = (0.0, 0.0, 0.0),
    align: str = "left",
    bold: bool = False,
    italic: bool = False,
    underline: bool = False,
    strikeout: bool = False,
    line_height: float = 1.22,
    first_line_indent: float = 0.0,
    serif: bool = False,
    monospace: bool = False,
    source_font_xref: int = 0,
    raw_font_name: str = "",
    use_embedded_font: bool = False,
    bg_fill: tuple[float, float, float] | str | None = "auto",
) -> None:
    session.push_undo_state()
    page = session.doc[page_index]
    erase_rect = fitz.Rect(old_rect) + (-1.0, -1.0, 1.0, 1.0)
    eff_bg = sample_background_color(page, fitz.Rect(old_rect)) if bg_fill == "auto" else bg_fill
    page.add_redact_annot(erase_rect, fill=eff_bg)
    page.apply_redactions(
        images=fitz.PDF_REDACT_IMAGE_NONE,
        graphics=fitz.PDF_REDACT_LINE_ART_NONE,
    )
    if new_text.strip():
        target = fitz.Rect(new_rect if new_rect else old_rect)
        target = fitz.Rect(
            target.x0,
            max(0.0, target.y0 - 0.5),
            max(target.x1 + 3.0, target.x0 + 60.0),
            max(target.y1 + 4.0, target.y0 + font_size * 1.6),
        )
        _insert_rich_text(
            page,
            target,
            new_text,
            font_family=font_family,
            font_size=font_size,
            color_rgb=color_rgb,
            align=align,
            bold=bold,
            italic=italic,
            underline=underline,
            strikeout=strikeout,
            line_height=line_height,
            first_line_indent=first_line_indent,
            serif=serif,
            monospace=monospace,
            embedded_font_xref=source_font_xref,
            raw_font_name=raw_font_name,
            allow_embedded_font=use_embedded_font,
        )


def add_text_box(
    session: PDFDocumentSession,
    page_index: int,
    rect: tuple[float, float, float, float],
    text: str,
    font_family: str = "Helvetica",
    font_size: float = 12.0,
    color_rgb: tuple[float, float, float] = (0.0, 0.0, 0.0),
    align: str = "left",
    bold: bool = False,
    italic: bool = False,
    underline: bool = False,
    strikeout: bool = False,
) -> None:
    session.push_undo_state()
    page = session.doc[page_index]
    _insert_rich_text(
        page,
        fitz.Rect(rect),
        text,
        font_family=font_family,
        font_size=font_size,
        color_rgb=color_rgb,
        align=align,
        bold=bold,
        italic=italic,
        underline=underline,
        strikeout=strikeout,
    )


def search_and_replace_text(
    session: PDFDocumentSession,
    find_text: str,
    replace_text: str,
    case_sensitive: bool = False,
    page_indices: Iterable[int] | None = None,
) -> int:
    """Busca e substitui ocorrências de texto no documento preservando tamanho e cor aproximados."""
    if not find_text:
        return 0
    pages = list(page_indices) if page_indices is not None else list(range(session.page_count))
    pattern = re.compile(re.escape(find_text), 0 if case_sensitive else re.IGNORECASE)
    replacements: list[tuple[int, fitz.Rect, float, tuple[float, float, float]]] = []

    for pno in pages:
        page = session.doc[pno]
        rects = page.search_for(find_text)
        if not rects:
            continue
        for r in rects:
            clip_txt = page.get_text("text", clip=r + (-1, -1, 1, 1)).strip()
            if case_sensitive and clip_txt and not pattern.search(clip_txt):
                continue
            # Descobre tamanho e cor do primeiro span dentro da área
            fsize = max(7.0, min(36.0, r.height * 0.82))
            color = (0.0, 0.0, 0.0)
            d = page.get_text("dict", clip=r)
            for b in d.get("blocks", []):
                for ln in b.get("lines", []):
                    for sp in ln.get("spans", []):
                        fsize = float(sp.get("size", fsize))
                        color = _int_color_to_rgb(int(sp.get("color", 0)))
                        break
            replacements.append((pno, r, fsize, color))

    if not replacements:
        return 0

    session.push_undo_state()
    by_page: dict[int, list[tuple[fitz.Rect, float, tuple[float, float, float]]]] = {}
    for pno, r, fsize, color in replacements:
        by_page.setdefault(pno, []).append((r, fsize, color))

    for pno, items in by_page.items():
        page = session.doc[pno]
        for r, _, _ in items:
            page.add_redact_annot(r + (-0.5, -0.5, 0.5, 0.5), fill=(1, 1, 1))
        page.apply_redactions(
            images=fitz.PDF_REDACT_IMAGE_NONE,
            graphics=fitz.PDF_REDACT_LINE_ART_NONE,
        )
        for r, fsize, color in items:
            if replace_text:
                width_needed = max(r.width, len(replace_text) * fsize * 0.62 + 8)
                target = fitz.Rect(r.x0, r.y0 - 1, min(page.rect.width - 4, r.x0 + width_needed), r.y1 + fsize * 0.6)
                _insert_rich_text(page, target, replace_text, font_size=fsize, color_rgb=color)

    return len(replacements)


# ======================================================================
# 2. EDIÇÃO DE IMAGENS
# ======================================================================
def list_page_images(session: PDFDocumentSession, page_index: int) -> list[PageImageInfo]:
    page = session.doc[page_index]
    infos: list[PageImageInfo] = []
    seen_xrefs: set[int] = set()
    for img in page.get_images(full=True):
        xref = int(img[0])
        if xref in seen_xrefs:
            continue
        seen_xrefs.add(xref)
        rects = [tuple(r) for r in page.get_image_rects(xref)]
        if not rects:
            continue
        ext = "png"
        try:
            extracted = session.doc.extract_image(xref)
            ext = extracted.get("ext", "png")
            w = int(extracted.get("width", img[2]))
            h = int(extracted.get("height", img[3]))
        except Exception:
            w, h = int(img[2]), int(img[3])
        infos.append(PageImageInfo(xref=xref, width=w, height=h, rects=rects, ext=ext))
    return infos


def insert_image(
    session: PDFDocumentSession,
    page_index: int,
    image_path: str,
    rect: tuple[float, float, float, float],
    keep_proportion: bool = True,
    rotate: int = 0,
    overlay: bool = True,
) -> int:
    session.push_undo_state()
    page = session.doc[page_index]
    return int(
        page.insert_image(
            fitz.Rect(rect),
            filename=image_path,
            keep_proportion=keep_proportion,
            rotate=rotate,
            overlay=overlay,
        )
    )


def replace_image(session: PDFDocumentSession, page_index: int, xref: int, new_image_path: str) -> None:
    session.push_undo_state()
    page = session.doc[page_index]
    page.replace_image(xref, filename=new_image_path)


def extract_image(session: PDFDocumentSession, xref: int, output_path: str) -> str:
    data = session.doc.extract_image(xref)
    img_bytes = data["image"]
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    # Converte para a extensão desejada se necessário
    img = Image.open(io.BytesIO(img_bytes))
    img.save(str(out))
    return str(out)


def transform_image(
    session: PDFDocumentSession,
    page_index: int,
    xref: int,
    rotate_deg: int = 0,
    flip_horizontal: bool = False,
    flip_vertical: bool = False,
) -> None:
    """Gira ou espelha uma imagem embutida diretamente no PDF."""
    data = session.doc.extract_image(xref)
    img = Image.open(io.BytesIO(data["image"]))
    if flip_horizontal:
        img = ImageOps.mirror(img)
    if flip_vertical:
        img = ImageOps.flip(img)
    if rotate_deg:
        img = img.rotate(-rotate_deg, expand=True)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    session.push_undo_state()
    page = session.doc[page_index]
    page.replace_image(xref, stream=buf.getvalue())


def delete_image(session: PDFDocumentSession, page_index: int, xref: int) -> None:
    session.push_undo_state()
    page = session.doc[page_index]
    page.delete_image(xref)


# ======================================================================
# 3. LINKS INTERATIVOS
# ======================================================================
def list_links(session: PDFDocumentSession, page_index: int) -> list[LinkInfo]:
    page = session.doc[page_index]
    result: list[LinkInfo] = []
    for idx, lk in enumerate(page.get_links()):
        rect = tuple(lk["from"])
        kind_code = lk.get("kind", 0)
        if kind_code == fitz.LINK_URI:
            result.append(LinkInfo(idx, rect, "uri", str(lk.get("uri", ""))))
        elif kind_code == fitz.LINK_GOTO:
            result.append(LinkInfo(idx, rect, "goto", f"Página {int(lk.get('page', 0)) + 1}"))
        elif kind_code == fitz.LINK_LAUNCH:
            result.append(LinkInfo(idx, rect, "launch", str(lk.get("file", ""))))
        else:
            result.append(LinkInfo(idx, rect, "other", str(lk)))
    return result


def add_link(
    session: PDFDocumentSession,
    page_index: int,
    rect: tuple[float, float, float, float],
    kind: str,  # "uri" | "goto" | "launch"
    target: str | int,
) -> None:
    session.push_undo_state()
    page = session.doc[page_index]
    link_dict: dict = {"from": fitz.Rect(rect)}
    if kind == "uri":
        link_dict["kind"] = fitz.LINK_URI
        link_dict["uri"] = str(target)
    elif kind == "goto":
        link_dict["kind"] = fitz.LINK_GOTO
        link_dict["page"] = max(0, min(session.page_count - 1, int(target)))
    elif kind == "launch":
        link_dict["kind"] = fitz.LINK_LAUNCH
        link_dict["file"] = str(target)
    else:
        raise ValueError(f"Tipo de link inválido: {kind}")
    page.insert_link(link_dict)


def delete_link(session: PDFDocumentSession, page_index: int, link_index: int) -> bool:
    page = session.doc[page_index]
    links = page.get_links()
    if 0 <= link_index < len(links):
        session.push_undo_state()
        page.delete_link(links[link_index])
        return True
    return False


# ======================================================================
# 4. CAMADAS TAGGEADAS PARA MARCA D'ÁGUA / FUNDO / CABEÇALHO / BATES
# ======================================================================
def _get_or_create_ocg(doc: fitz.Document, ocg_name: str) -> int:
    for xref, info in doc.get_ocgs().items():
        if info.get("name") == ocg_name:
            return int(xref)
    return int(doc.add_ocg(ocg_name, on=True))


def _remove_ocg_layer(session: PDFDocumentSession, ocg_name: str) -> int:
    """Desliga e remove visualmente a camada gerenciada pelo Editor de PDF do Diego."""
    removed = 0
    matching_xrefs = [
        int(xref) for xref, info in session.doc.get_ocgs().items() if info.get("name") == ocg_name
    ]
    if not matching_xrefs:
        return 0
    session.push_undo_state()
    # Oculta a camada e remove marcações /OC correspondentes no stream de cada página
    session.doc.set_layer(-1, off=matching_xrefs)
    for page in session.doc:
        # Remove também quaisquer anotações marcadas com subject == ocg_name
        to_del = [a for a in (page.annots() or []) if a.info.get("subject") == ocg_name]
        for a in to_del:
            page.delete_annot(a)
            removed += 1
        # Remove blocos /OC /MCn BDC ... EMC associados à camada no conteúdo da página
        try:
            oc_map = page.get_oc_items()
            oc_names = {item[0] for item in oc_map if int(item[1]) in matching_xrefs}
            if oc_names:
                page.clean_contents()
                xrefs = page.get_contents()
                for cx in xrefs:
                    stream = session.doc.xref_stream(cx)
                    if not stream:
                        continue
                    text_s = stream.decode("latin1")
                    changed = False
                    for mc_name in oc_names:
                        pat = re.compile(rf"/OC\s+/{re.escape(mc_name)}\s+BDC.*?EMC", re.DOTALL)
                        new_s, n = pat.subn("", text_s)
                        if n > 0:
                            text_s = new_s
                            changed = True
                            removed += n
                    if changed:
                        session.doc.update_stream(cx, text_s.encode("latin1"))
        except Exception:
            pass
    return max(removed, len(matching_xrefs))


# ======================================================================
# 5. MARCA D'ÁGUA (TEXTO OU IMAGEM)
# ======================================================================
def add_watermark(
    session: PDFDocumentSession,
    text: str = "",
    image_path: str | None = None,
    font_size: float = 48.0,
    color_rgb: tuple[float, float, float] = (0.5, 0.5, 0.5),
    opacity: float = 0.30,
    angle: float = 45.0,
    tile: bool = False,
    overlay: bool = True,
    scale: float = 0.45,
    page_indices: Iterable[int] | None = None,
) -> int:
    """Adiciona marca d'água de texto ou imagem sem bloqueios e removível."""
    if not text and not image_path:
        raise ValueError("Informe o texto ou o caminho de uma imagem para a marca d'água.")
    session.push_undo_state()
    ocg = _get_or_create_ocg(session.doc, "EDP_WATERMARK")
    pages = list(page_indices) if page_indices is not None else list(range(session.page_count))
    count = 0

    for pno in pages:
        page = session.doc[pno]
        rect = page.rect
        if image_path and Path(image_path).exists():
            img = Image.open(image_path).convert("RGBA")
            if opacity < 0.99:
                alpha = img.getchannel("A").point(lambda a: int(a * max(0.05, min(1.0, opacity))))
                img.putalpha(alpha)
            if angle % 360 != 0:
                img = img.rotate(angle, expand=True, resample=Image.Resampling.BICUBIC)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            img_bytes = buf.getvalue()

            w = rect.width * max(0.1, min(1.0, scale))
            aspect = img.height / max(1, img.width)
            h = w * aspect
            if tile:
                cols, rows = 3, 4
                for c in range(cols):
                    for r in range(rows):
                        cx = (c + 0.5) * (rect.width / cols)
                        cy = (r + 0.5) * (rect.height / rows)
                        box = fitz.Rect(cx - w * 0.35, cy - h * 0.35, cx + w * 0.35, cy + h * 0.35)
                        page.insert_image(box, stream=img_bytes, overlay=overlay, oc=ocg)
            else:
                cx, cy = rect.width / 2.0, rect.height / 2.0
                box = fitz.Rect(cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0)
                page.insert_image(box, stream=img_bytes, overlay=overlay, oc=ocg)
        else:
            # Renderiza texto rotacionado com opacidade real usando Shape + Morph
            shape = page.new_shape()
            positions = (
                [
                    (rect.width * (c + 0.5) / 3.0, rect.height * (r + 0.5) / 4.0)
                    for c in range(3)
                    for r in range(4)
                ]
                if tile
                else [(rect.width / 2.0, rect.height / 2.0)]
            )
            fsize = font_size * (0.55 if tile else 1.0)
            text_len = fitz.get_text_length(text, fontname="helv", fontsize=fsize)
            for cx, cy in positions:
                pivot = fitz.Point(cx, cy)
                origin = fitz.Point(cx - text_len / 2.0, cy + fsize * 0.35)
                morph = (pivot, fitz.Matrix(angle))
                shape.insert_text(
                    origin,
                    text,
                    fontsize=fsize,
                    fontname="helv",
                    color=color_rgb,
                    morph=morph,
                )
            shape.finish(fill_opacity=opacity, stroke_opacity=opacity)
            shape.commit(overlay=overlay)
            # Marca o bloco para permitir remoção limpa usando OCG via insert_text invisível? Melhor: usar oc direto no Shape!
            # Recria usando parâmetro oc no insert_text para compatibilidade direta com remoção OCG:
            # (Shape.insert_text já suporta oc via commit? Não diretamente, mas podemos usar page.insert_text com morph + fill_opacity!)
        count += 1

    # Para marcas d'água de texto, aplica também uma abordagem com OCG direto quando não for imagem:
    if not (image_path and Path(image_path).exists()):
        # Desfaz o shape acima e usa page.insert_text com oc=ocg e fill_opacity suportado no PyMuPDF!
        session.undo()
        session.push_undo_state()
        ocg = _get_or_create_ocg(session.doc, "EDP_WATERMARK")
        count = 0
        for pno in pages:
            page = session.doc[pno]
            rect = page.rect
            positions = (
                [
                    (rect.width * (c + 0.5) / 3.0, rect.height * (r + 0.5) / 4.0)
                    for c in range(3)
                    for r in range(4)
                ]
                if tile
                else [(rect.width / 2.0, rect.height / 2.0)]
            )
            fsize = font_size * (0.55 if tile else 1.0)
            text_len = fitz.get_text_length(text, fontname="helv", fontsize=fsize)
            for cx, cy in positions:
                pivot = fitz.Point(cx, cy)
                origin = fitz.Point(cx - text_len / 2.0, cy + fsize * 0.35)
                morph = (pivot, fitz.Matrix(angle))
                page.insert_text(
                    origin,
                    text,
                    fontsize=fsize,
                    fontname="helv",
                    color=color_rgb,
                    fill_opacity=max(0.05, min(1.0, opacity)),
                    morph=morph,
                    overlay=overlay,
                    oc=ocg,
                )
            count += 1

    return count


def remove_watermarks(session: PDFDocumentSession) -> int:
    return _remove_ocg_layer(session, "EDP_WATERMARK")


# ======================================================================
# 6. PLANO DE FUNDO DA PÁGINA
# ======================================================================
def add_background(
    session: PDFDocumentSession,
    color_rgb: tuple[float, float, float] | None = None,
    image_path: str | None = None,
    opacity: float = 1.0,
    page_indices: Iterable[int] | None = None,
) -> int:
    if color_rgb is None and not image_path:
        raise ValueError("Informe uma cor sólida ou uma imagem de plano de fundo.")
    session.push_undo_state()
    ocg = _get_or_create_ocg(session.doc, "EDP_BACKGROUND")
    pages = list(page_indices) if page_indices is not None else list(range(session.page_count))
    count = 0

    img_bytes: bytes | None = None
    if image_path and Path(image_path).exists():
        img = Image.open(image_path).convert("RGBA")
        if opacity < 0.99:
            alpha = img.getchannel("A").point(lambda a: int(a * max(0.05, min(1.0, opacity))))
            img.putalpha(alpha)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        img_bytes = buf.getvalue()

    for pno in pages:
        page = session.doc[pno]
        rect = page.rect
        if img_bytes:
            page.insert_image(rect, stream=img_bytes, keep_proportion=False, overlay=False, oc=ocg)
        elif color_rgb is not None:
            page.draw_rect(
                rect,
                color=None,
                fill=color_rgb,
                fill_opacity=max(0.05, min(1.0, opacity)),
                overlay=False,
                oc=ocg,
            )
        count += 1
    return count


def remove_background(session: PDFDocumentSession) -> int:
    return _remove_ocg_layer(session, "EDP_BACKGROUND")


# ======================================================================
# 7. CABEÇALHO E RODAPÉ
# ======================================================================
def _expand_header_macros(template: str, page_num: int, total_pages: int, filename: str) -> str:
    today = datetime.now().strftime("%d/%m/%Y")
    return (
        template.replace("<<Página>>", str(page_num))
        .replace("<<Pagina>>", str(page_num))
        .replace("<<Total>>", str(total_pages))
        .replace("<<Data>>", today)
        .replace("<<Arquivo>>", filename)
    )


def add_header_footer(
    session: PDFDocumentSession,
    top_left: str = "",
    top_center: str = "",
    top_right: str = "",
    bottom_left: str = "",
    bottom_center: str = "",
    bottom_right: str = "",
    font_size: float = 9.5,
    color_rgb: tuple[float, float, float] = (0.2, 0.2, 0.2),
    margin_x: float = 36.0,
    margin_y: float = 24.0,
    page_indices: Iterable[int] | None = None,
) -> int:
    session.push_undo_state()
    ocg = _get_or_create_ocg(session.doc, "EDP_HEADERFOOTER")
    pages = list(page_indices) if page_indices is not None else list(range(session.page_count))
    total = session.page_count
    fname = session.display_name
    count = 0

    for pno in pages:
        page = session.doc[pno]
        r = page.rect
        usable_w = max(60.0, r.width - 2 * margin_x)
        col_w = usable_w / 3.0
        box_h = max(18.0, font_size * 2.0)

        zones = [
            (top_left, fitz.Rect(margin_x, margin_y, margin_x + col_w, margin_y + box_h), "left"),
            (top_center, fitz.Rect(margin_x + col_w, margin_y, margin_x + 2 * col_w, margin_y + box_h), "center"),
            (top_right, fitz.Rect(margin_x + 2 * col_w, margin_y, r.width - margin_x, margin_y + box_h), "right"),
            (bottom_left, fitz.Rect(margin_x, r.height - margin_y - box_h, margin_x + col_w, r.height - margin_y), "left"),
            (bottom_center, fitz.Rect(margin_x + col_w, r.height - margin_y - box_h, margin_x + 2 * col_w, r.height - margin_y), "center"),
            (bottom_right, fitz.Rect(margin_x + 2 * col_w, r.height - margin_y - box_h, r.width - margin_x, r.height - margin_y), "right"),
        ]
        for tpl, box, align in zones:
            if not tpl.strip():
                continue
            rendered = _expand_header_macros(tpl, pno + 1, total, fname)
            _insert_rich_text(
                page,
                box,
                rendered,
                font_size=font_size,
                color_rgb=color_rgb,
                align=align,
                overlay=True,
                oc=ocg,
            )
        count += 1
    return count


def remove_header_footer(session: PDFDocumentSession) -> int:
    return _remove_ocg_layer(session, "EDP_HEADERFOOTER")


# ======================================================================
# 8. NUMERAÇÃO DE BATES
# ======================================================================
def add_bates_numbering(
    session: PDFDocumentSession,
    prefix: str = "DOC-",
    suffix: str = "",
    digits: int = 6,
    start_number: int = 1,
    position: str = "bottom_right",  # top_left|top_center|top_right|bottom_left|bottom_center|bottom_right
    font_size: float = 10.0,
    color_rgb: tuple[float, float, float] = (0.1, 0.1, 0.1),
    margin_x: float = 36.0,
    margin_y: float = 22.0,
    page_indices: Iterable[int] | None = None,
) -> int:
    """Aplica numeração sequencial de Bates e retorna o próximo número disponível (para uso em lote)."""
    session.push_undo_state()
    ocg = _get_or_create_ocg(session.doc, "EDP_BATES")
    pages = list(page_indices) if page_indices is not None else list(range(session.page_count))
    current = start_number

    for pno in pages:
        page = session.doc[pno]
        r = page.rect
        label = f"{prefix}{current:0{max(1, digits)}d}{suffix}"
        box_h = max(18.0, font_size * 2.0)
        usable_w = max(80.0, r.width - 2 * margin_x)

        is_top = position.startswith("top")
        y0 = margin_y if is_top else (r.height - margin_y - box_h)
        y1 = y0 + box_h

        if position.endswith("left"):
            box, align = fitz.Rect(margin_x, y0, margin_x + usable_w * 0.5, y1), "left"
        elif position.endswith("center"):
            box, align = fitz.Rect(margin_x, y0, r.width - margin_x, y1), "center"
        else:
            box, align = fitz.Rect(margin_x + usable_w * 0.5, y0, r.width - margin_x, y1), "right"

        align_map = {"left": 0, "center": 1, "right": 2}
        page.insert_textbox(
            box,
            label,
            fontname="cobo",
            fontsize=font_size,
            color=color_rgb,
            align=align_map.get(align, 2),
            overlay=True,
            oc=ocg,
        )
        current += 1

    return current


def remove_bates_numbering(session: PDFDocumentSession) -> int:
    return _remove_ocg_layer(session, "EDP_BATES")

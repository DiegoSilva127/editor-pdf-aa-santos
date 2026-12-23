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
    cell_rect: tuple[float, float, float, float] | None = None


# Mapeamento de fontes TrueType reais do Windows (Regular, Bold, Italic, BoldItalic)
WINDOWS_FONTS_DIR = Path(r"C:\Windows\Fonts")

WINDOWS_FONT_CATALOG: dict[str, dict[str, str]] = {
    "Arial": {"r": "arial.ttf", "b": "arialbd.ttf", "i": "ariali.ttf", "bi": "arialbi.ttf"},
    "Arial Narrow": {"r": "ARIALN.TTF", "b": "ARIALNB.TTF", "i": "ARIALNI.TTF", "bi": "ARIALNBI.TTF"},
    "Arial Black": {"r": "ariblk.ttf", "b": "ariblk.ttf", "i": "ariblk.ttf", "bi": "ariblk.ttf"},
    "Calibri": {"r": "calibri.ttf", "b": "calibrib.ttf", "i": "calibrii.ttf", "bi": "calibriz.ttf"},
    "Tahoma": {"r": "tahoma.ttf", "b": "tahomabd.ttf", "i": "tahoma.ttf", "bi": "tahomabd.ttf"},
    "Verdana": {"r": "verdana.ttf", "b": "verdanab.ttf", "i": "verdanai.ttf", "bi": "verdanaz.ttf"},
    "Segoe UI": {"r": "segoeui.ttf", "b": "segoeuib.ttf", "i": "segoeuii.ttf", "bi": "segoeuiz.ttf"},
    "Microsoft Sans Serif": {"r": "micross.ttf", "b": "micross.ttf", "i": "micross.ttf", "bi": "micross.ttf"},
    "Trebuchet MS": {"r": "trebuc.ttf", "b": "trebucbd.ttf", "i": "trebucit.ttf", "bi": "trebucbi.ttf"},
    "Candara": {"r": "Candara.ttf", "b": "Candarab.ttf", "i": "Candarai.ttf", "bi": "Candaraz.ttf"},
    "Corbel": {"r": "corbel.ttf", "b": "corbelb.ttf", "i": "corbeli.ttf", "bi": "corbelz.ttf"},
    "Century Gothic": {"r": "GOTHIC.TTF", "b": "GOTHICB.TTF", "i": "GOTHICI.TTF", "bi": "GOTHICBI.TTF"},
    "Franklin Gothic": {"r": "framd.ttf", "b": "FRADM.TTF", "i": "framdit.ttf", "bi": "FRADMIT.TTF"},
    "Gill Sans MT": {"r": "GIL_____.TTF", "b": "GILB____.TTF", "i": "GILI____.TTF", "bi": "GILBI___.TTF"},
    "Lucida Sans": {"r": "LSANS.TTF", "b": "LSANSD.TTF", "i": "LSANSI.TTF", "bi": "LSANSDI.TTF"},
    "Bahnschrift": {"r": "bahnschrift.ttf", "b": "bahnschrift.ttf", "i": "bahnschrift.ttf", "bi": "bahnschrift.ttf"},
    "Times New Roman": {"r": "times.ttf", "b": "timesbd.ttf", "i": "timesi.ttf", "bi": "timesbi.ttf"},
    "Georgia": {"r": "georgia.ttf", "b": "georgiab.ttf", "i": "georgiai.ttf", "bi": "georgiaz.ttf"},
    "Cambria": {"r": "cambria.ttc", "b": "cambriab.ttf", "i": "cambriai.ttf", "bi": "cambriaz.ttf"},
    "Constantia": {"r": "constan.ttf", "b": "constanb.ttf", "i": "constani.ttf", "bi": "constanz.ttf"},
    "Palatino Linotype": {"r": "pala.ttf", "b": "palab.ttf", "i": "palai.ttf", "bi": "palabi.ttf"},
    "Garamond": {"r": "GARA.TTF", "b": "GARABD.TTF", "i": "GARAIT.TTF", "bi": "GARABD.TTF"},
    "Book Antiqua": {"r": "BKANT.TTF", "b": "ANTQUAB.TTF", "i": "ANTQUAI.TTF", "bi": "ANTQUABI.TTF"},
    "Bookman Old Style": {"r": "BOOKOS.TTF", "b": "BOOKOSB.TTF", "i": "BOOKOSI.TTF", "bi": "BOOKOSBI.TTF"},
    "Century Schoolbook": {"r": "CENSCBK.TTF", "b": "SCHLBKB.TTF", "i": "SCHLBKI.TTF", "bi": "SCHLBKBI.TTF"},
    "Courier New": {"r": "cour.ttf", "b": "courbd.ttf", "i": "couri.ttf", "bi": "courbi.ttf"},
    "Consolas": {"r": "consola.ttf", "b": "consolab.ttf", "i": "consolai.ttf", "bi": "consolaz.ttf"},
    "Lucida Console": {"r": "lucon.ttf", "b": "lucon.ttf", "i": "lucon.ttf", "bi": "lucon.ttf"},
    "Impact": {"r": "impact.ttf", "b": "impact.ttf", "i": "impact.ttf", "bi": "impact.ttf"},
    "Comic Sans MS": {"r": "comic.ttf", "b": "comicbd.ttf", "i": "comici.ttf", "bi": "comicz.ttf"},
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


def _has_exact_windows_font_match(raw_font_name: str) -> bool:
    """Retorna True se o nome da fonte do PDF corresponde diretamente a uma família instalada em C:\\Windows\\Fonts."""
    clean = strip_subset_prefix(raw_font_name or "").strip()
    if not clean:
        return False
    low = re.sub(r"[^a-z0-9]", "", clean.lower())
    for suf in ("bolditalic", "boldoblique", "semibold", "demibold", "bold", "italic", "oblique", "regular", "psmt", "mt"):
        if low.endswith(suf) and len(low) > len(suf) + 2:
            low = low[: -len(suf)]
    exact_map = {
        "arialnarrow": "Arial Narrow",
        "arialblack": "Arial Black",
        "arial": "Arial",
        "calibri": "Calibri",
        "tahoma": "Tahoma",
        "verdana": "Verdana",
        "segoeui": "Segoe UI",
        "microsoftsansserif": "Microsoft Sans Serif",
        "mssansserif": "Microsoft Sans Serif",
        "trebuchetms": "Trebuchet MS",
        "candara": "Candara",
        "corbel": "Corbel",
        "centurygothic": "Century Gothic",
        "franklingothic": "Franklin Gothic",
        "gillsansmt": "Gill Sans MT",
        "lucidasans": "Lucida Sans",
        "bahnschrift": "Bahnschrift",
        "timesnewroman": "Times New Roman",
        "georgia": "Georgia",
        "cambria": "Cambria",
        "constantia": "Constantia",
        "palatinolinotype": "Palatino Linotype",
        "garamond": "Garamond",
        "bookantiqua": "Book Antiqua",
        "bookmanoldstyle": "Bookman Old Style",
        "centuryschoolbook": "Century Schoolbook",
        "couriernew": "Courier New",
        "consolas": "Consolas",
        "lucidaconsole": "Lucida Console",
        "impact": "Impact",
        "comicsansms": "Comic Sans MS",
    }
    target = exact_map.get(low)
    return bool(target and target in WINDOWS_FONT_CATALOG and (WINDOWS_FONTS_DIR / WINDOWS_FONT_CATALOG[target]["r"]).exists())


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

    # Mapeamento por semelhança tipográfica (regras específicas como Arial Narrow e MS Sans Serif vêm antes de Arial!)
    rules: list[tuple[tuple[str, ...], str]] = [
        (("arialnarrow", "arialcondensed", "helveticanarrow", "helveticacondensed", "narrow", "condensed"), "Arial Narrow"),
        (("arialblack",), "Arial Black"),
        (("microsoftsansserif", "mssansserif", "micross"), "Microsoft Sans Serif"),
        (("centurygothic", "avantgarde"), "Century Gothic"),
        (("centuryschoolbook", "schoolbook"), "Century Schoolbook"),
        (("franklingothic", "framd"), "Franklin Gothic"),
        (("gillsans",), "Gill Sans MT"),
        (("lucidaconsole",), "Lucida Console"),
        (("lucidasans", "lucida"), "Lucida Sans"),
        (("bahnschrift", "din"), "Bahnschrift"),
        (("candara",), "Candara"),
        (("corbel",), "Corbel"),
        (("constantia",), "Constantia"),
        (("bookman",), "Bookman Old Style"),
        (("bookantiqua", "antiqua"), "Book Antiqua"),
        (("impact",), "Impact"),
        (("comicsans",), "Comic Sans MS"),
        (("times", "tiro", "nimbusroman", "liberationserif", "ptserif", "tnr"), "Times New Roman"),
        (("georgia", "charter", "utopia", "century", "baskerville"), "Georgia"),
        (("cambria", "minion", "sabon", "bembo", "caslon", "stone", "merriweather"), "Cambria"),
        (("palatino", "palladio", "pagella"), "Palatino Linotype"),
        (("garamond", "stempel", "ebgaramond"), "Garamond"),
        (("calibri", "carlito", "myriad", "frutiger", "opensans", "lato", "sourcesans"), "Calibri"),
        (("segoe", "roboto", "inter", "notosans", "ubuntu"), "Segoe UI"),
        (("verdana", "geneva"), "Verdana"),
        (("tahoma",), "Tahoma"),
        (("trebuchet",), "Trebuchet MS"),
        (("consola", "monaco", "menlo", "firacode", "jetbrains"), "Consolas"),
        (("courier", "cour", "freemono", "liberationmono", "dejavusansmono", "mono"), "Courier New"),
        (("arial", "helv", "helvetica", "nimbus", "liberationsans", "univers", "futura", "swiss", "gothic"), "Arial"),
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


_DIGIT_GLYPH_NAMES = {
    "0": "zero",
    "1": "one",
    "2": "two",
    "3": "three",
    "4": "four",
    "5": "five",
    "6": "six",
    "7": "seven",
    "8": "eight",
    "9": "nine",
}
_STD_ASCII_GLYPH_TO_CHAR = {
    **{v: k for k, v in _DIGIT_GLYPH_NAMES.items()},
    **{chr(c): chr(c) for c in range(ord("A"), ord("Z") + 1)},
    **{chr(c): chr(c) for c in range(ord("a"), ord("z") + 1)},
}


def _is_embedded_font_cmap_sane(fobj: fitz.Font, needed_chars: set[str]) -> bool:
    """Garante que a tabela Unicode/glifo de uma fonte embutida (mesmo subset) não está deslocada nem com glifos vazios."""
    for ch in needed_chars:
        gid = fobj.has_glyph(ord(ch))
        if gid <= 0:
            return False
        try:
            gname = (fobj.glyph_name(gid) or "").strip()
            if gname == ".notdef":
                return False
            # Se o nome PostScript do glifo aponta para OUTRO caractere ASCII diferente, o CMap está corrompido!
            if ch in _STD_ASCII_GLYPH_TO_CHAR.values() and gname in _STD_ASCII_GLYPH_TO_CHAR:
                if _STD_ASCII_GLYPH_TO_CHAR[gname] != ch:
                    return False
        except Exception:
            pass
    try:
        sample = "".join(sorted(needed_chars))[:32]
        if sample and fobj.text_length(sample, fontsize=10.0) <= 0.5:
            return False
    except Exception:
        return False
    return True


def _try_extract_embedded_font_archive(
    doc: fitz.Document,
    font_xref: int,
    text: str,
    raw_font_name: str = "",
    css_alias: str = "EdpEmbeddedOrig",
) -> tuple[str, fitz.Archive] | None:
    """Reutiliza a fonte incorporada exata do PDF (inclusive subsets válidos de fontes personalizadas), preferindo TrueType completa do Windows quando houver correspondência exata."""
    if font_xref <= 0:
        return None
    is_subset = _is_subset_font_name(raw_font_name)
    # Quando a fonte do PDF já existe completa no Windows (ex.: Tahoma, Arial, Times New Roman, Arial Narrow),
    # usar a família TrueType completa do Windows garante todas as variantes (Normal/Negrito/Itálico) e 100% dos glifos.
    if _has_exact_windows_font_match(raw_font_name):
        return None
    try:
        base_name, ext, _, buf = doc.extract_font(font_xref)
        if not buf or ext.lower() not in ("ttf", "otf"):
            return None
        if _has_exact_windows_font_match(base_name or raw_font_name):
            return None
        base_is_subset = is_subset or _is_subset_font_name(base_name or "")
        min_buf = 2_500 if base_is_subset else 10_000
        if len(buf) < min_buf:
            return None
        fobj = fitz.Font(fontbuffer=buf)
        if not base_is_subset and getattr(fobj, "glyph_count", 0) < 120:
            return None
        needed = {ch for ch in text if not ch.isspace()}
        if not needed:
            return None
        if not _is_embedded_font_cmap_sane(fobj, needed):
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
        if align == "right":
            target.x0 = max(4.0, target.x1 - 120.0)
        else:
            target.x1 = target.x0 + 120.0
    if target.height < font_size * 1.35:
        target.y1 = target.y0 + font_size * 1.55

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
            k_low = k.lower()
            k_bold = any(w in k_low for w in ("bold", "heavy", "black", "demi", "semibold"))
            k_ital = any(w in k_low for w in ("italic", "oblique", "slant"))
            if k_bold != bold or k_ital != italic:
                continue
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


def _merge_collinear_segments(
    raw: list[tuple[float, float, float]],
    coord_tol: float = 1.5,
    gap_tol: float = 2.0,
) -> list[tuple[float, float, float]]:
    """Agrupa segmentos colineares (coord, start, end) contínuos ou sobrepostos em linhas únicas."""
    if not raw:
        return []
    ordered = sorted(raw, key=lambda s: (s[0], s[1], s[2]))
    clusters: list[list[tuple[float, float, float]]] = []
    for seg in ordered:
        if clusters and abs(seg[0] - clusters[-1][0][0]) <= coord_tol:
            clusters[-1].append(seg)
        else:
            clusters.append([seg])

    merged: list[tuple[float, float, float]] = []
    for cl in clusters:
        cl.sort(key=lambda s: (s[1], s[2]))
        cur_c_sum = cl[0][0]
        cur_cnt = 1
        cur_s, cur_e = cl[0][1], cl[0][2]
        for c, s, e in cl[1:]:
            if s <= cur_e + gap_tol:
                cur_e = max(cur_e, e)
                cur_c_sum += c
                cur_cnt += 1
            else:
                merged.append((cur_c_sum / cur_cnt, cur_s, cur_e))
                cur_c_sum = c
                cur_cnt = 1
                cur_s, cur_e = s, e
        merged.append((cur_c_sum / cur_cnt, cur_s, cur_e))
    return merged


def _extract_page_dividers(
    page: fitz.Page,
) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]]]:
    """Extrai linhas horizontais (y, x0, x1) e verticais (x, y0, y1) de grades, tabelas e caixas da página."""
    h_raw: list[tuple[float, float, float]] = []
    v_raw: list[tuple[float, float, float]] = []
    pw, ph = page.rect.width, page.rect.height

    try:
        drawings = page.get_drawings()
    except Exception:
        return ([], [])

    for g in drawings:
        has_stroke = g.get("color") is not None
        fill = g.get("fill")
        has_visible_fill = fill is not None and not (
            isinstance(fill, (tuple, list)) and len(fill) >= 3 and all(c >= 0.98 for c in fill[:3])
        )
        if not has_stroke and not has_visible_fill:
            continue

        for it in g.get("items", []):
            kind = it[0]
            if kind == "l":
                p1, p2 = it[1], it[2]
                dx = abs(p2.x - p1.x)
                dy = abs(p2.y - p1.y)
                if dy <= 1.5 and dx >= 12.0:
                    h_raw.append(((p1.y + p2.y) / 2.0, min(p1.x, p2.x), max(p1.x, p2.x)))
                elif dx <= 1.5 and dy >= 6.0:
                    v_raw.append(((p1.x + p2.x) / 2.0, min(p1.y, p2.y), max(p1.y, p2.y)))
            elif kind == "re":
                rr = it[1]
                if rr.width >= pw * 0.96 and rr.height >= ph * 0.96:
                    continue
                if rr.height <= 2.5 and rr.width >= 12.0:
                    h_raw.append(((rr.y0 + rr.y1) / 2.0, rr.x0, rr.x1))
                elif rr.width <= 2.5 and rr.height >= 6.0:
                    v_raw.append(((rr.x0 + rr.x1) / 2.0, rr.y0, rr.y1))
                elif rr.width >= 12.0 and rr.height >= 6.0:
                    h_raw.append((rr.y0, rr.x0, rr.x1))
                    h_raw.append((rr.y1, rr.x0, rr.x1))
                    v_raw.append((rr.x0, rr.y0, rr.y1))
                    v_raw.append((rr.x1, rr.y0, rr.y1))

    return (_merge_collinear_segments(h_raw), _merge_collinear_segments(v_raw))


def _has_vertical_divider_between(
    v_lines: list[tuple[float, float, float]],
    x_left: float,
    x_right: float,
    y0: float,
    y1: float,
) -> float | None:
    """Retorna o X de uma divisória vertical que separa horizontalmente dois textos na mesma faixa Y."""
    if x_right < x_left:
        x_left, x_right = x_right, x_left
    min_ov = min(4.0, max(1.5, (y1 - y0) * 0.35))
    for vx, vy0, vy1 in v_lines:
        if x_left - 0.5 <= vx <= x_right + 0.5:
            ov = min(y1, vy1) - max(y0, vy0)
            if ov >= min_ov:
                return vx
    return None


def _has_horizontal_divider_between(
    h_lines: list[tuple[float, float, float]],
    cy_top: float,
    cy_bottom: float,
    x0: float,
    x1: float,
) -> float | None:
    """Retorna o Y de uma divisória horizontal que separa verticalmente dois textos na mesma coluna X."""
    if cy_bottom < cy_top:
        cy_top, cy_bottom = cy_bottom, cy_top
    min_ov = min(10.0, max(3.0, (x1 - x0) * 0.30))
    for hy, hx0, hx1 in h_lines:
        if cy_top < hy < cy_bottom:
            ov = min(x1, hx1) - max(x0, hx0)
            if ov >= min_ov:
                return hy
    return None


def _find_enclosing_cell(
    bbox: tuple[float, float, float, float],
    h_lines: list[tuple[float, float, float]],
    v_lines: list[tuple[float, float, float]],
    page_rect: fitz.Rect,
) -> tuple[float, float, float, float] | None:
    """Detecta a célula de tabela/quadro (cx0, cy0, cx1, cy1) que envolve um bloco de texto, se existir."""
    x0, y0, x1, y1 = bbox
    cx = (x0 + x1) / 2.0
    cy = (y0 + y1) / 2.0
    min_y_ov = min(4.0, max(1.5, (y1 - y0) * 0.35))
    min_x_ov = min(10.0, max(3.0, (x1 - x0) * 0.30))

    left_x: float | None = None
    right_x: float | None = None
    for vx, vy0, vy1 in v_lines:
        if min(y1, vy1) - max(y0, vy0) < min_y_ov:
            continue
        if vx <= x0 + 1.5 and vx < cx:
            if left_x is None or vx > left_x:
                left_x = vx
        elif vx >= x1 - 1.5 and vx > cx:
            if right_x is None or vx < right_x:
                right_x = vx

    top_y: float | None = None
    bot_y: float | None = None
    for hy, hx0, hx1 in h_lines:
        if min(x1, hx1) - max(x0, hx0) < min_x_ov:
            continue
        if hy <= cy and hy <= y0 + 2.0:
            if top_y is None or hy > top_y:
                top_y = hy
        elif hy >= cy and hy >= y1 - 2.0:
            if bot_y is None or hy < bot_y:
                bot_y = hy

    # Considera célula real quando há bordas esquerda+direita ou topo+base formando um campo delimitado
    has_lr = left_x is not None and right_x is not None and (right_x - left_x) >= 14.0
    has_tb = top_y is not None and bot_y is not None and (bot_y - top_y) >= 7.0
    if not has_lr and not has_tb:
        return None

    res_x0 = left_x if left_x is not None else max(0.0, x0 - 4.0)
    res_x1 = right_x if right_x is not None else min(page_rect.width, x1 + 4.0)
    res_y0 = top_y if top_y is not None else max(0.0, y0 - 2.0)
    res_y1 = bot_y if bot_y is not None else min(page_rect.height, y1 + 2.0)

    # Evita capturar caixas externas gigantes que englobam a página toda como se fossem uma célula
    if (res_x1 - res_x0) > page_rect.width * 0.97 and (res_y1 - res_y0) > page_rect.height * 0.50:
        return None
    return (round(res_x0, 2), round(res_y0, 2), round(res_x1, 2), round(res_y1, 2))


def _infer_block_alignment_and_indent(
    lines: list[dict],
    block_bbox: tuple[float, float, float, float],
    cell_rect: tuple[float, float, float, float] | None = None,
    has_row_sibling_in_cell: bool = False,
) -> tuple[str, float]:
    """Detecta alinhamento real (inclusive valores alinhados à direita em células de tabela) e recuo de 1ª linha."""
    bx0, _, bx1, _ = block_bbox
    bw = max(1.0, bx1 - bx0)

    if len(lines) < 2:
        if cell_rect is not None and not has_row_sibling_in_cell:
            cx0, _, cx1, _ = cell_rect
            cell_w = cx1 - cx0
            left_gap = bx0 - cx0
            right_gap = cx1 - bx1
            if cell_w >= 25.0:
                if left_gap >= 12.0 and right_gap <= max(10.0, cell_w * 0.14) and left_gap >= max(12.0, right_gap * 2.2):
                    return ("right", 0.0)
                if left_gap >= 12.0 and right_gap >= 12.0 and abs(left_gap - right_gap) <= min(8.0, cell_w * 0.06):
                    return ("center", 0.0)
        return ("left", 0.0)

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


_NUMERIC_VALUE_RE = re.compile(
    r"^\s*[+-]?\s*(?:R\$\s*|US\$\s*)?(?:\d{1,3}(?:[.,]\d{3})+|\d+)(?:[.,]\d{1,4})?\s*%?\s*[CD]?\s*$"
)
_STANDALONE_FIELD_VALUE_RE = re.compile(
    r"^\s*(?:"
    r"\d{2}/\d{2}/\d{2,4}"
    r"|\d{4}-\d{2}-\d{2}"
    r"|\d{3}\.\d{3}\.\d{3}-\d{2}"
    r"|\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}"
    r"|\d{1,4}:\d{2}(?::\d{2})?"
    r"|[-–—/|]+"
    r")\s*$"
)


def _is_numeric_or_currency_value(text: str) -> bool:
    t = (text or "").strip()
    return bool(t) and bool(_NUMERIC_VALUE_RE.fullmatch(t))


def _is_standalone_field_value(text: str) -> bool:
    """Identifica valores isolados de formulário/tabela (moeda, números, datas, CPF/CNPJ, horas, códigos) que nunca devem fundir verticalmente."""
    t = (text or "").strip()
    if not t:
        return False
    return bool(_NUMERIC_VALUE_RE.fullmatch(t) or _STANDALONE_FIELD_VALUE_RE.fullmatch(t))


def _split_raw_span_into_subspans(
    sp: dict,
    v_lines: list[tuple[float, float, float]],
) -> list[dict]:
    """Converte um span de rawdict em 1 ou mais spans atômicos, quebrando múltiplos espaços/tabs ou divisórias internas."""
    chars = sp.get("chars") or []
    if not chars:
        return []

    fs = max(4.0, float(sp.get("size", 10.0)))
    gap_thresh = max(11.0, fs * 1.45)

    # Filtra caracteres visíveis preservando espaços simples entre palavras; quebra quando há lacuna de coluna ou divisória vertical
    chunks: list[list[dict]] = []
    cur_chunk: list[dict] = []
    last_vis: dict | None = None
    space_run = 0

    for ch in chars:
        c = ch.get("c", "")
        if c == "\xa0":
            c = " "
        elif c == "\xad":
            c = "-"
        if c == "\t":
            if cur_chunk:
                chunks.append(cur_chunk)
                cur_chunk = []
                last_vis = None
            space_run = 0
            continue
        if c.isspace():
            space_run += 1
            if cur_chunk:
                cur_chunk.append({"c": " ", "bbox": ch["bbox"]})
            continue

        # Caractere visível
        if last_vis is not None:
            prev_x1 = float(last_vis["bbox"][2])
            cur_x0 = float(ch["bbox"][0])
            gap = cur_x0 - prev_x1
            y0 = min(float(last_vis["bbox"][1]), float(ch["bbox"][1]))
            y1 = max(float(last_vis["bbox"][3]), float(ch["bbox"][3]))
            has_vdiv = _has_vertical_divider_between(v_lines, prev_x1, cur_x0, y0, y1) is not None
            if has_vdiv or gap > gap_thresh or space_run >= 3:
                chunks.append(cur_chunk)
                cur_chunk = []
        space_run = 0
        item = {"c": c, "bbox": ch["bbox"]}
        cur_chunk.append(item)
        last_vis = item

    if cur_chunk:
        chunks.append(cur_chunk)

    subspans: list[dict] = []
    for ch_list in chunks:
        # Remove espaços à esquerda/direita para bbox justo aos glifos reais
        vis = [x for x in ch_list if not x["c"].isspace()]
        if not vis:
            continue
        first_i = next(i for i, x in enumerate(ch_list) if not x["c"].isspace())
        last_i = len(ch_list) - 1 - next(i for i, x in enumerate(reversed(ch_list)) if not x["c"].isspace())
        trimmed = ch_list[first_i : last_i + 1]
        txt = "".join(x["c"] for x in trimmed)
        txt = re.sub(r" {2,}", " ", txt).strip()
        if not txt:
            continue
        x0 = min(float(x["bbox"][0]) for x in vis)
        y0 = min(float(x["bbox"][1]) for x in vis)
        x1 = max(float(x["bbox"][2]) for x in vis)
        y1 = max(float(x["bbox"][3]) for x in vis)
        subspans.append(
            {
                "text": txt,
                "bbox": (x0, y0, x1, y1),
                "font": sp.get("font", "Arial"),
                "size": float(sp.get("size", 10.0)),
                "flags": int(sp.get("flags", 0)),
                "color": int(sp.get("color", 0)),
            }
        )
    return subspans


def _extract_atomic_segments(
    page: fitz.Page,
    font_xref_map: dict[str, int],
    h_lines: list[tuple[float, float, float]],
    v_lines: list[tuple[float, float, float]],
) -> list[dict]:
    """Quebra linhas e spans (inclusive com múltiplos espaços/tabs) em segmentos horizontais atômicos, respeitando divisórias e colunas."""
    data = page.get_text("rawdict")
    raw_segs: list[dict] = []

    for block in data.get("blocks", []):
        if block.get("type") != 0:
            continue
        for ln in block.get("lines", []):
            spans: list[dict] = []
            for raw_sp in ln.get("spans", []):
                spans.extend(_split_raw_span_into_subspans(raw_sp, v_lines))
            if not spans:
                continue
            spans.sort(key=lambda s: float(s["bbox"][0]))

            groups: list[list[dict]] = [[spans[0]]]
            for sp in spans[1:]:
                prev = groups[-1][-1]
                prev_x1 = float(prev["bbox"][2])
                cur_x0 = float(sp["bbox"][0])
                gap = cur_x0 - prev_x1
                fs = max(float(prev.get("size", 10.0)), float(sp.get("size", 10.0)))
                y0 = min(float(prev["bbox"][1]), float(sp["bbox"][1]))
                y1 = max(float(prev["bbox"][3]), float(sp["bbox"][3]))
                has_vdiv = _has_vertical_divider_between(v_lines, prev_x1, cur_x0, y0, y1) is not None
                if has_vdiv or gap > max(11.0, fs * 1.55):
                    groups.append([sp])
                else:
                    groups[-1].append(sp)

            for grp in groups:
                x0 = min(float(s["bbox"][0]) for s in grp)
                y0 = min(float(s["bbox"][1]) for s in grp)
                x1 = max(float(s["bbox"][2]) for s in grp)
                y1 = max(float(s["bbox"][3]) for s in grp)
                parts: list[str] = []
                for gi, sp in enumerate(grp):
                    t = (sp.get("text") or "").replace("\xa0", " ").replace("\xad", "-")
                    if gi > 0:
                        g_gap = float(sp["bbox"][0]) - float(grp[gi - 1]["bbox"][2])
                        if g_gap > float(sp.get("size", 10.0)) * 0.16 and not (parts[-1].endswith(" ") or t.startswith(" ")):
                            parts.append(" ")
                    parts.append(t)
                txt = "".join(parts).strip()
                if not txt:
                    continue
                dom_span = max(grp, key=lambda s: len((s.get("text") or "").strip()))
                st = _analyze_span_style(dom_span, font_xref_map)
                raw_segs.append(
                    {
                        "bbox": (x0, y0, x1, y1),
                        "text": txt,
                        "spans": grp,
                        "style": st,
                        "cy": (y0 + y1) / 2.0,
                    }
                )

    if not raw_segs:
        return []

    # Reagrupa fragmentos contíguos na mesma linha visual (ex.: palavra em negrito no meio de frase) sem cruzar divisórias/colunas
    raw_segs.sort(key=lambda s: (round(s["cy"], 1), s["bbox"][0]))
    merged: list[dict] = []
    for seg in raw_segs:
        if merged:
            prev = merged[-1]
            p_b = prev["bbox"]
            c_b = seg["bbox"]
            min_h = min(p_b[3] - p_b[1], c_b[3] - c_b[1])
            same_baseline = abs(seg["cy"] - prev["cy"]) <= max(2.0, min_h * 0.45)
            gap = c_b[0] - p_b[2]
            fs = max(prev["style"]["font_size"], seg["style"]["font_size"])
            if same_baseline and -2.0 <= gap <= max(8.0, fs * 1.15) and abs(prev["style"]["font_size"] - seg["style"]["font_size"]) <= 2.0:
                y0 = min(p_b[1], c_b[1])
                y1 = max(p_b[3], c_b[3])
                if _has_vertical_divider_between(v_lines, p_b[2], c_b[0], y0, y1) is None:
                    joiner = " " if gap > fs * 0.15 else ""
                    new_spans = prev["spans"] + seg["spans"]
                    dom_span = max(new_spans, key=lambda s: len((s.get("text") or "").strip()))
                    merged[-1] = {
                        "bbox": (min(p_b[0], c_b[0]), y0, max(p_b[2], c_b[2]), y1),
                        "text": (prev["text"] + joiner + seg["text"]).strip(),
                        "spans": new_spans,
                        "style": _analyze_span_style(dom_span, font_xref_map),
                        "cy": (y0 + y1) / 2.0,
                    }
                    continue
        merged.append(seg)

    for seg in merged:
        seg["cell_rect"] = _find_enclosing_cell(seg["bbox"], h_lines, v_lines, page.rect)
        seg["has_row_sibling"] = False
        seg["left_sibling_x1"] = None
        seg["right_sibling_x0"] = None

    # Mapeia vizinhos horizontais na mesma linha visual (protege tabelas sem bordas contra fusão vertical entre linhas!)
    n = len(merged)
    for i in range(n):
        a = merged[i]
        ab = a["bbox"]
        ah = max(4.0, ab[3] - ab[1])
        for j in range(n):
            if i == j:
                continue
            b = merged[j]
            bb = b["bbox"]
            bh = max(4.0, bb[3] - bb[1])
            if abs(a["cy"] - b["cy"]) > max(2.5, min(ah, bh) * 0.65):
                continue
            if bb[2] <= ab[0] + 1.0:
                a["has_row_sibling"] = True
                if a["left_sibling_x1"] is None or bb[2] > a["left_sibling_x1"]:
                    a["left_sibling_x1"] = bb[2]
            elif bb[0] >= ab[2] - 1.0:
                a["has_row_sibling"] = True
                if a["right_sibling_x0"] is None or bb[0] < a["right_sibling_x0"]:
                    a["right_sibling_x0"] = bb[0]

    return merged


def _can_merge_vertical_segments(
    group: list[dict],
    cand: dict,
    h_lines: list[tuple[float, float, float]],
    v_lines: list[tuple[float, float, float]],
) -> bool:
    """Decide se `cand` é continuação natural de parágrafo do último segmento de `group`, sem mesclar colunas, linhas de tabela nem rótulo+valor."""
    prev = group[-1]
    pb = prev["bbox"]
    cb = cand["bbox"]

    # Deve estar abaixo do segmento anterior
    if cand["cy"] <= prev["cy"] + 2.0:
        return False

    ps = prev["style"]
    cs = cand["style"]
    max_fs = max(ps["font_size"], cs["font_size"], 6.0)
    dy_gap = cb[1] - pb[3]
    dy_step = cb[1] - pb[1]
    if dy_gap < -2.5 or dy_gap > max(5.5, max_fs * 0.72) or dy_step > max_fs * 1.95:
        return False

    # Valores isolados (moeda, números, datas, CPF/CNPJ, códigos) NUNCA se fundem verticalmente em nenhum tipo de PDF
    prev_txt = prev["text"].strip()
    cand_txt = cand["text"].strip()
    if _is_standalone_field_value(prev_txt) or _is_standalone_field_value(cand_txt):
        return False

    # Tipografia compatível (família, tamanho, negrito, itálico e cor)
    if ps["resolved_font"] != cs["resolved_font"]:
        return False
    if abs(ps["font_size"] - cs["font_size"]) > 1.2:
        return False
    if ps["bold"] != cs["bold"] or ps["italic"] != cs["italic"]:
        return False
    if sum(abs(a - b) for a, b in zip(ps["color_rgb"], cs["color_rgb"])) > 0.15:
        return False

    # Não pode cruzar divisória horizontal de tabela
    x_min = min(pb[0], cb[0])
    x_max = max(pb[2], cb[2])
    if _has_horizontal_divider_between(h_lines, prev["cy"], cand["cy"], x_min, x_max) is not None:
        return False

    # Se um dos dois está dentro de célula delimitada, ambos precisam estar na mesma célula [cx0, cy0, cx1, cy1]
    p_cell = prev.get("cell_rect")
    c_cell = cand.get("cell_rect")
    if (p_cell is None) != (c_cell is None):
        return False
    if p_cell is not None and c_cell is not None:
        if abs(p_cell[0] - c_cell[0]) > 3.0 or abs(p_cell[2] - c_cell[2]) > 3.0:
            return False
        if abs(p_cell[1] - c_cell[1]) > 3.0 or abs(p_cell[3] - c_cell[3]) > 3.0:
            return False

    # Proteção para tabelas SEM bordas: se a linha candidata possui outra coluna na mesma linha horizontal, ela inicia um novo registro!
    if cand.get("has_row_sibling"):
        return False

    # Precisa haver sobreposição horizontal e alinhamento compatível
    h_overlap = min(pb[2], cb[2]) - max(pb[0], cb[0])
    if h_overlap <= 0.0:
        return False
    if _has_vertical_divider_between(v_lines, min(pb[0], cb[0]), max(pb[0], cb[0]), pb[1], cb[3]) is not None:
        return False

    left_diff = abs(cb[0] - pb[0])
    right_diff = abs(cb[2] - pb[2])
    center_diff = abs(((cb[0] + cb[2]) / 2.0) - ((pb[0] + pb[2]) / 2.0))
    # Permite recuo clássico de 1ª linha (até 48pt) apenas quando a 1ª linha é larga e realmente quebrou
    is_first_line_indent = (
        len(group) == 1
        and 4.0 <= (pb[0] - cb[0]) <= 48.0
        and (pb[2] - pb[0]) >= 120.0
    )
    if not (left_diff <= max(20.0, max_fs * 2.5) or is_first_line_indent or right_diff <= 5.0 or center_diff <= 7.0):
        return False

    # Não mescla rótulo terminado em ":" com o valor abaixo, nem novo item numerado de tabela
    if prev_txt.endswith(":"):
        return False
    if (p_cell is not None or prev.get("has_row_sibling")) and re.match(r"^\d+\.\s+", cand_txt):
        return False

    # Regra anti-fusão de Rótulo + Valor dentro de célula ou coluna tabular (com ou sem bordas):
    # Só agrupa verticalmente se a linha anterior realmente alcançou perto do limite direito da coluna (quebra automática).
    col_right_limit: float | None = None
    if p_cell is not None:
        col_right_limit = p_cell[2]
    elif prev.get("right_sibling_x0") is not None:
        col_right_limit = float(prev["right_sibling_x0"]) - 6.0

    if col_right_limit is not None:
        # Continuação evidente de frase (linha seguinte começa com letra minúscula) nunca é um par Rótulo+Valor
        is_sentence_continuation = bool(cand_txt) and cand_txt[0].islower() and not prev_txt.endswith((".", "!", "?", ":"))
        if not is_sentence_continuation:
            avail_w = max(10.0, col_right_limit - pb[0])
            fill_ratio = (pb[2] - pb[0]) / avail_w
            first_word = cand_txt.split()[0] if cand_txt.split() else ""
            est_first_w = len(first_word) * max_fs * 0.52
            remaining = (col_right_limit - 4.0) - pb[2]
            if fill_ratio < 0.48:
                return False
            if fill_ratio < 0.72 and remaining > max(est_first_w + 10.0, avail_w * 0.24):
                return False

    return True


def get_text_blocks(
    session: PDFDocumentSession,
    page_index: int,
    mode: str = "paragraph",  # "paragraph" | "line"
) -> list[EditableTextBlock]:
    page = session.doc[page_index]
    font_xref_map = _build_page_font_xref_map(page)
    h_lines, v_lines = _extract_page_dividers(page)
    segments = _extract_atomic_segments(page, font_xref_map, h_lines, v_lines)
    if not segments:
        return []

    groups: list[list[dict]] = []
    if mode == "line":
        groups = [[seg] for seg in segments]
    else:
        for seg in segments:
            placed = False
            # Procura o grupo aberto mais próximo verticalmente acima na mesma coluna
            best_gi = -1
            best_dy = 1e9
            for gi in range(len(groups) - 1, -1, -1):
                g_last = groups[gi][-1]
                dy = seg["bbox"][1] - g_last["bbox"][3]
                if dy > 45.0:
                    continue
                if _can_merge_vertical_segments(groups[gi], seg, h_lines, v_lines):
                    if dy < best_dy:
                        best_dy = dy
                        best_gi = gi
            if best_gi >= 0:
                groups[best_gi].append(seg)
                placed = True
            if not placed:
                groups.append([seg])

    # Ordena blocos em ordem de leitura limpa (topo -> base, esquerda -> direita)
    groups.sort(key=lambda grp: (round(grp[0]["bbox"][1] / 3.0), grp[0]["bbox"][0]))

    # Coleta as bordas direitas de blocos numéricos/monetários de linha única para detectar colunas alinhadas à direita mesmo SEM bordas
    numeric_right_edges: list[tuple[int, float]] = []
    for g_idx, grp in enumerate(groups):
        if len(grp) == 1 and _is_numeric_or_currency_value(grp[0]["text"]):
            numeric_right_edges.append((g_idx, grp[0]["bbox"][2]))

    result: list[EditableTextBlock] = []
    for idx, grp in enumerate(groups):
        bbox = (
            min(s["bbox"][0] for s in grp),
            min(s["bbox"][1] for s in grp),
            max(s["bbox"][2] for s in grp),
            max(s["bbox"][3] for s in grp),
        )
        line_texts = [s["text"] for s in grp]
        full_text = _reflow_paragraph_lines(grp, line_texts, bbox)
        if not full_text:
            continue

        span_weights: list[tuple[int, dict]] = []
        for s in grp:
            for sp in s["spans"]:
                w = len((sp.get("text") or "").strip())
                if w > 0:
                    span_weights.append((w, sp))
        if not span_weights:
            continue

        _, dom_span = max(span_weights, key=lambda item: item[0])
        st = _analyze_span_style(dom_span, font_xref_map)

        line_h_ratio = 1.22
        if len(grp) >= 2 and st["font_size"] > 1.0:
            steps = [
                grp[i + 1]["bbox"][1] - grp[i]["bbox"][1]
                for i in range(len(grp) - 1)
                if grp[i + 1]["bbox"][1] > grp[i]["bbox"][1] + 2.0
            ]
            if steps:
                avg_step = sum(steps) / len(steps)
                line_h_ratio = max(1.05, min(1.75, avg_step / st["font_size"]))

        cell_rect = grp[0].get("cell_rect")
        if cell_rect is not None and any(s.get("cell_rect") != cell_rect for s in grp[1:]):
            cell_rect = None

        # Verifica se existe outro campo na mesma linha horizontal dentro da mesma célula (ex.: "EXERCÍCIO:" e "2027")
        has_row_sibling_in_cell = False
        if cell_rect is not None and len(grp) == 1:
            g_cy = grp[0]["cy"]
            g_h = max(4.0, bbox[3] - bbox[1])
            for other_idx, other_grp in enumerate(groups):
                if other_idx == idx:
                    continue
                if other_grp[0].get("cell_rect") == cell_rect:
                    o_cy = other_grp[0]["cy"]
                    if abs(o_cy - g_cy) <= g_h * 0.65:
                        has_row_sibling_in_cell = True
                        break

        inferred_align, first_indent = _infer_block_alignment_and_indent(
            grp,
            bbox,
            cell_rect=cell_rect,
            has_row_sibling_in_cell=has_row_sibling_in_cell,
        )

        # Em tabelas SEM bordas, infere alinhamento à direita para colunas de valores numéricos/monetários e cria limites virtuais seguros
        if cell_rect is None and len(grp) == 1:
            seg0 = grp[0]
            left_sib = seg0.get("left_sibling_x1")
            right_sib = seg0.get("right_sibling_x0")
            if _is_numeric_or_currency_value(full_text):
                col_aligned_peers = sum(1 for oi, rx in numeric_right_edges if oi != idx and abs(rx - bbox[2]) <= 2.5)
                if col_aligned_peers >= 1 or (left_sib is not None and (bbox[0] - left_sib) >= 25.0):
                    inferred_align = "right"
                    v_x0 = (left_sib + 6.0) if left_sib is not None else max(4.0, bbox[2] - max(120.0, (bbox[2] - bbox[0]) * 2.5))
                    v_x1 = min(page.rect.width - 2.0, (right_sib - 6.0) if right_sib is not None else (bbox[2] + 2.0))
                    if v_x1 > v_x0 + 14.0:
                        cell_rect = (round(v_x0, 2), round(bbox[1] - 1.0, 2), round(v_x1, 2), round(bbox[3] + 1.0, 2))
            elif right_sib is not None and (right_sib - bbox[2]) >= 10.0:
                # Limite virtual direito impede que texto da coluna esquerda invada a coluna da direita em tabelas sem bordas
                v_x0 = (left_sib + 6.0) if left_sib is not None else max(0.0, bbox[0] - 2.0)
                v_x1 = right_sib - 6.0
                if v_x1 > v_x0 + 14.0:
                    cell_rect = (round(v_x0, 2), round(bbox[1] - 1.0, 2), round(v_x1, 2), round(bbox[3] + 1.0, 2))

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
                cell_rect=cell_rect,
            )
        )

    return result


def _needs_opaque_bg_fill(page: fitz.Page, rect: fitz.Rect) -> bool:
    """Retorna True apenas se a área for texto OCR invisível sobre imagem digitalizada (evita pintar retângulo branco sobre bordas de tabela)."""
    try:
        area = max(1.0, rect.width * rect.height)
        covered_by_image = False
        for img in page.get_images(full=True):
            xref = img[0]
            for ir in page.get_image_rects(xref):
                inter = ir & rect
                if not inter.is_empty and (inter.width * inter.height) / area >= 0.55:
                    covered_by_image = True
                    break
            if covered_by_image:
                break
        if not covered_by_image:
            return False

        # Se há imagem atrás, só pinta fundo opaco caso o texto na área seja camada OCR invisível (type == 3)
        traces = page.get_texttrace()
        saw_any = False
        saw_visible = False
        for tr in traces:
            tb = fitz.Rect(tr["bbox"])
            if not (tb & rect).is_empty:
                saw_any = True
                if tr.get("type", 0) != 3:
                    saw_visible = True
                    break
        if saw_any and saw_visible:
            return False
        return True
    except Exception:
        return False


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
    cell_rect: tuple[float, float, float, float] | None = None,
    exact_box: bool = False,
) -> None:
    session.push_undo_state()
    page = session.doc[page_index]
    old_r = fitz.Rect(old_rect)

    # Detecta célula envolvente caso não tenha sido fornecida (para manter bordas e alinhamento perfeitos)
    eff_cell = cell_rect
    if eff_cell is None:
        h_lines, v_lines = _extract_page_dividers(page)
        eff_cell = _find_enclosing_cell(old_rect, h_lines, v_lines, page.rect)

    # Apagamento justo ao redor do texto antigo (nunca invade linhas vizinhas nem bordas da célula)
    erase_rect = fitz.Rect(old_r.x0 - 0.6, old_r.y0 - 0.35, old_r.x1 + 0.6, old_r.y1 + 0.35)
    if eff_cell is not None:
        cx0, cy0, cx1, cy1 = eff_cell
        erase_rect = fitz.Rect(
            max(cx0 + 0.4, erase_rect.x0) if old_r.x0 >= cx0 else erase_rect.x0,
            max(cy0 + 0.3, erase_rect.y0) if old_r.y0 >= cy0 else erase_rect.y0,
            min(cx1 - 0.4, erase_rect.x1) if old_r.x1 <= cx1 else erase_rect.x1,
            min(cy1 - 0.3, erase_rect.y1) if old_r.y1 <= cy1 else erase_rect.y1,
        )

    # Em PDFs digitais usa fill=False (remoção vetorial transparente que preserva 100% das bordas e fundos da tabela!)
    if bg_fill == "auto":
        eff_bg: tuple[float, float, float] | bool | None = (
            sample_background_color(page, old_r) if _needs_opaque_bg_fill(page, old_r) else False
        )
    else:
        eff_bg = False if bg_fill is None else bg_fill

    page.add_redact_annot(erase_rect, fill=eff_bg)
    page.apply_redactions(
        images=fitz.PDF_REDACT_IMAGE_NONE,
        graphics=fitz.PDF_REDACT_LINE_ART_NONE,
    )

    if new_text.strip():
        base = fitz.Rect(new_rect if new_rect else old_rect)
        moved = new_rect is not None and (
            abs(base.x0 - old_r.x0) > 0.5
            or abs(base.y0 - old_r.y0) > 0.5
            or abs(base.x1 - old_r.x1) > 0.5
            or abs(base.y1 - old_r.y1) > 0.5
        )
        # Se o bloco foi movido/redimensionado livremente, não trava nas bordas da célula antiga!
        place_cell = None if (moved or exact_box) else eff_cell
        is_single_line = (not exact_box) and ("\n" not in new_text.strip()) and (base.height <= font_size * 1.85)
        eff_lh = 1.05 if is_single_line else line_height

        if exact_box:
            tx0 = max(1.0, base.x0)
            tx1 = min(page.rect.width - 1.0, max(tx0 + 16.0, base.x1))
            ty0 = max(1.0, base.y0)
            ty1 = min(page.rect.height - 1.0, max(base.y1, ty0 + font_size * 1.45))
        elif align == "right":
            tx1 = min(page.rect.width - 1.5, base.x1 + 1.0)
            if place_cell is not None and place_cell[0] < base.x0:
                tx0 = max(2.0, min(base.x0, place_cell[0] + 2.5))
            elif moved:
                tx0 = max(2.0, min(base.x0 - 1.5, tx1 - max(base.width + 6.0, 140.0 if is_single_line else base.width + 6.0)))
            else:
                tx0 = max(4.0, min(base.x0, tx1 - max(140.0, base.width * 2.5)))
            ty0 = max(0.0, base.y0 + (0.35 if is_single_line else -0.5))
            ty1 = max(base.y1 + (2.5 if is_single_line else 4.0), ty0 + font_size * (1.45 if is_single_line else 1.6))
        elif align == "center":
            if place_cell is not None and (place_cell[2] - place_cell[0]) >= base.width + 4.0:
                tx0 = max(2.0, place_cell[0] + 2.5)
                tx1 = min(page.rect.width - 2.0, place_cell[2] - 2.5)
            else:
                half = max(base.width / 2.0 + 4.0, 40.0) if moved else max(base.width / 2.0 + 12.0, 40.0)
                mid = (base.x0 + base.x1) / 2.0
                tx0 = max(2.0, mid - half)
                tx1 = min(page.rect.width - 2.0, mid + half)
            ty0 = max(0.0, base.y0 + (0.35 if is_single_line else -0.5))
            ty1 = max(base.y1 + (2.5 if is_single_line else 4.0), ty0 + font_size * (1.45 if is_single_line else 1.6))
        else:
            tx0 = max(0.0, base.x0 - (1.0 if is_single_line else 0.0))
            if place_cell is not None and place_cell[2] > base.x1:
                tx1 = min(page.rect.width - 2.0, max(base.x1 + 2.0, place_cell[2] - 2.5))
            else:
                tx1 = min(page.rect.width - 2.0, max(base.x1 + 3.0, base.x0 + 60.0))
            ty0 = max(0.0, base.y0 + (0.35 if is_single_line else -0.5))
            ty1 = max(base.y1 + (2.5 if is_single_line else 4.0), ty0 + font_size * (1.45 if is_single_line else 1.6))

        if place_cell is not None and is_single_line:
            ty1 = min(max(ty1, place_cell[3] - 0.3), ty0 + max(font_size * 1.65, place_cell[3] - ty0 + 2.0))

        target = fitz.Rect(tx0, ty0, max(tx0 + 16.0, tx1), ty1)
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
            line_height=eff_lh,
            first_line_indent=first_line_indent,
            serif=serif,
            monospace=monospace,
            embedded_font_xref=source_font_xref,
            raw_font_name=raw_font_name,
            allow_embedded_font=use_embedded_font,
        )


def move_text_block(
    session: PDFDocumentSession,
    page_index: int,
    block: EditableTextBlock,
    new_rect: tuple[float, float, float, float],
) -> None:
    """Move um bloco de texto livremente para outra posição na página preservando fonte, cor, alinhamento e bordas originais."""
    readable_text, was_recovered = recover_block_text_if_garbled(session, page_index, block, dpi=300)
    edit_text_block(
        session,
        page_index,
        old_rect=block.rect,
        new_text=readable_text,
        new_rect=new_rect,
        font_family=block.font_name,
        font_size=block.font_size,
        color_rgb=block.color_rgb,
        align=block.align,
        bold=block.bold,
        italic=block.italic,
        serif=block.serif,
        monospace=block.monospace,
        line_height=block.line_height,
        first_line_indent=block.first_line_indent,
        source_font_xref=block.font_xref,
        raw_font_name=block.raw_font_name,
        use_embedded_font=not was_recovered,
        cell_rect=block.cell_rect,
    )


def resize_text_block(
    session: PDFDocumentSession,
    page_index: int,
    block: EditableTextBlock,
    new_rect: tuple[float, float, float, float],
    scale_font: bool = False,
) -> float:
    """Redimensiona uma caixa de texto no PDF (reflow automático de linhas ou escala proporcional da fonte com Shift)."""
    readable_text, was_recovered = recover_block_text_if_garbled(session, page_index, block, dpi=300)
    new_font_size = float(block.font_size)
    if scale_font:
        orig_w = max(8.0, block.rect[2] - block.rect[0])
        orig_h = max(8.0, block.rect[3] - block.rect[1])
        new_w = max(16.0, new_rect[2] - new_rect[0])
        new_h = max(10.0, new_rect[3] - new_rect[1])
        ratio = ((new_w / orig_w) * (new_h / orig_h)) ** 0.5
        new_font_size = round(max(4.0, min(144.0, block.font_size * ratio)), 1)

    edit_text_block(
        session,
        page_index,
        old_rect=block.rect,
        new_text=readable_text,
        new_rect=new_rect,
        font_family=block.font_name,
        font_size=new_font_size,
        color_rgb=block.color_rgb,
        align=block.align,
        bold=block.bold,
        italic=block.italic,
        serif=block.serif,
        monospace=block.monospace,
        line_height=block.line_height,
        first_line_indent=block.first_line_indent,
        source_font_xref=block.font_xref,
        raw_font_name=block.raw_font_name,
        use_embedded_font=not was_recovered,
        cell_rect=block.cell_rect,
        exact_box=True,
    )
    return new_font_size


def delete_text_block(
    session: PDFDocumentSession,
    page_index: int,
    block: EditableTextBlock,
) -> None:
    """Remove um bloco de texto preservando bordas e fundos da página (desfazível via Ctrl+Z)."""
    edit_text_block(
        session,
        page_index,
        old_rect=block.rect,
        new_text="",
        cell_rect=block.cell_rect,
    )


def _erase_blocks_transparent(page: fitz.Page, blocks: list[EditableTextBlock]) -> None:
    """Apaga uma lista de blocos vetorialmente sem danificar bordas nem fundos."""
    for blk in blocks:
        old_r = fitz.Rect(blk.rect)
        erase_r = fitz.Rect(old_r.x0 - 0.6, old_r.y0 - 0.35, old_r.x1 + 0.6, old_r.y1 + 0.35)
        if blk.cell_rect is not None:
            cx0, cy0, cx1, cy1 = blk.cell_rect
            erase_r = fitz.Rect(
                max(cx0 + 0.4, erase_r.x0) if old_r.x0 >= cx0 else erase_r.x0,
                max(cy0 + 0.3, erase_r.y0) if old_r.y0 >= cy0 else erase_r.y0,
                min(cx1 - 0.4, erase_r.x1) if old_r.x1 <= cx1 else erase_r.x1,
                min(cy1 - 0.3, erase_r.y1) if old_r.y1 <= cy1 else erase_r.y1,
            )
        eff_bg: tuple[float, float, float] | bool = (
            sample_background_color(page, old_r) if _needs_opaque_bg_fill(page, old_r) else False
        )
        page.add_redact_annot(erase_r, fill=eff_bg)
    page.apply_redactions(
        images=fitz.PDF_REDACT_IMAGE_NONE,
        graphics=fitz.PDF_REDACT_LINE_ART_NONE,
    )


def _reinsert_block_at(
    page: fitz.Page,
    blk: EditableTextBlock,
    new_rect: tuple[float, float, float, float],
    readable_text: str,
    was_recovered: bool,
) -> None:
    base = fitz.Rect(new_rect)
    is_single = ("\n" not in readable_text.strip()) and (base.height <= blk.font_size * 1.85)
    eff_lh = 1.05 if is_single else blk.line_height
    tx0 = max(1.0, base.x0 - (0.5 if is_single and blk.align == "left" else 0.0))
    tx1 = min(page.rect.width - 1.0, max(tx0 + 18.0, base.x1 + (2.5 if is_single else 3.0)))
    ty0 = max(1.0, base.y0 + (0.35 if is_single else -0.5))
    ty1 = min(page.rect.height - 1.0, max(base.y1 + 3.0, ty0 + blk.font_size * 1.5))
    _insert_rich_text(
        page,
        fitz.Rect(tx0, ty0, tx1, ty1),
        readable_text,
        font_family=blk.font_name,
        font_size=blk.font_size,
        color_rgb=blk.color_rgb,
        align=blk.align,
        bold=blk.bold,
        italic=blk.italic,
        line_height=eff_lh,
        first_line_indent=blk.first_line_indent,
        serif=blk.serif,
        monospace=blk.monospace,
        embedded_font_xref=blk.font_xref,
        raw_font_name=blk.raw_font_name,
        allow_embedded_font=not was_recovered,
    )


def move_text_blocks_batch(
    session: PDFDocumentSession,
    page_index: int,
    blocks: list[EditableTextBlock],
    dx: float,
    dy: float,
) -> int:
    """Move vários blocos de texto selecionados juntos em um único passo desfazível (Ctrl+Z)."""
    if not blocks:
        return 0
    prepared = [(b, *recover_block_text_if_garbled(session, page_index, b, dpi=300)) for b in blocks]
    session.push_undo_state()
    page = session.doc[page_index]
    _erase_blocks_transparent(page, blocks)
    for blk, txt, rec in prepared:
        if not txt.strip():
            continue
        x0, y0, x1, y1 = blk.rect
        bw, bh = x1 - x0, y1 - y0
        nx0 = max(2.0, min(page.rect.width - bw - 2.0, x0 + dx))
        ny0 = max(2.0, min(page.rect.height - bh - 2.0, y0 + dy))
        _reinsert_block_at(page, blk, (nx0, ny0, nx0 + bw, ny0 + bh), txt, rec)
    return len(blocks)


def delete_text_blocks_batch(
    session: PDFDocumentSession,
    page_index: int,
    blocks: list[EditableTextBlock],
) -> int:
    """Exclui vários blocos de texto selecionados em um único passo (Ctrl+Z), preservando bordas."""
    if not blocks:
        return 0
    session.push_undo_state()
    page = session.doc[page_index]
    _erase_blocks_transparent(page, blocks)
    return len(blocks)


def align_text_blocks(
    session: PDFDocumentSession,
    page_index: int,
    blocks: list[EditableTextBlock],
    mode: str = "left",  # "left" | "right" | "top" | "bottom" | "hcenter" | "vcenter"
) -> int:
    """Alinha múltiplos blocos selecionados entre si (esquerda, direita, topo, base ou centro) em 1 passo de Undo."""
    if len(blocks) < 2:
        return 0
    prepared = [(b, *recover_block_text_if_garbled(session, page_index, b, dpi=300)) for b in blocks]
    target_left = min(b.rect[0] for b in blocks)
    target_right = max(b.rect[2] for b in blocks)
    target_top = min(b.rect[1] for b in blocks)
    target_bottom = max(b.rect[3] for b in blocks)
    target_cx = (target_left + target_right) / 2.0
    target_cy = (target_top + target_bottom) / 2.0

    session.push_undo_state()
    page = session.doc[page_index]
    _erase_blocks_transparent(page, blocks)
    for blk, txt, rec in prepared:
        if not txt.strip():
            continue
        x0, y0, x1, y1 = blk.rect
        bw, bh = x1 - x0, y1 - y0
        nx0, ny0 = x0, y0
        if mode == "left":
            nx0 = target_left
        elif mode == "right":
            nx0 = max(2.0, target_right - bw)
        elif mode == "hcenter":
            nx0 = max(2.0, min(page.rect.width - bw - 2.0, target_cx - bw / 2.0))
        elif mode == "top":
            ny0 = target_top
        elif mode == "bottom":
            ny0 = max(2.0, target_bottom - bh)
        elif mode == "vcenter":
            ny0 = max(2.0, min(page.rect.height - bh - 2.0, target_cy - bh / 2.0))
        _reinsert_block_at(page, blk, (nx0, ny0, nx0 + bw, ny0 + bh), txt, rec)
    return len(blocks)


def duplicate_text_block(
    session: PDFDocumentSession,
    page_index: int,
    block: EditableTextBlock,
    dx: float = 0.0,
    dy: float = 14.0,
    text_override: str | None = None,
) -> tuple[float, float, float, float]:
    """Duplica um bloco de texto mantendo fonte, tamanho, cor e estilo originais, deslocado por (dx, dy)."""
    page = session.doc[page_index]
    if text_override is not None:
        readable_text, was_recovered = (text_override, False)
    else:
        readable_text, was_recovered = recover_block_text_if_garbled(session, page_index, block, dpi=300)

    ox0, oy0, ox1, oy1 = block.rect
    bw = max(20.0, ox1 - ox0)
    bh = max(block.font_size * 1.4, oy1 - oy0)
    nx0 = max(2.0, min(page.rect.width - bw - 2.0, ox0 + dx))
    ny0 = oy0 + dy
    if ny0 + bh > page.rect.height - 4.0:
        ny0 = max(2.0, oy0 - max(14.0, bh + 4.0))
    new_rect = (round(nx0, 2), round(ny0, 2), round(nx0 + bw, 2), round(ny0 + bh, 2))

    session.push_undo_state()
    is_single_line = ("\n" not in readable_text.strip()) and (bh <= block.font_size * 1.85)
    target = fitz.Rect(
        max(0.0, new_rect[0] - (1.0 if is_single_line else 0.0)),
        max(0.0, new_rect[1] + (0.35 if is_single_line else -0.5)),
        min(page.rect.width - 2.0, max(new_rect[2] + 3.0, new_rect[0] + 60.0)),
        min(page.rect.height - 2.0, max(new_rect[3] + 3.0, new_rect[1] + block.font_size * 1.6)),
    )
    _insert_rich_text(
        page,
        target,
        readable_text,
        font_family=block.font_name,
        font_size=block.font_size,
        color_rgb=block.color_rgb,
        align=block.align,
        bold=block.bold,
        italic=block.italic,
        line_height=1.05 if is_single_line else block.line_height,
        first_line_indent=block.first_line_indent,
        serif=block.serif,
        monospace=block.monospace,
        embedded_font_xref=block.font_xref,
        raw_font_name=block.raw_font_name,
        allow_embedded_font=not was_recovered,
    )
    return new_rect


def detect_empty_click_defaults(
    session: PDFDocumentSession,
    page_index: int,
    pt: tuple[float, float],
    cached_blocks: list[EditableTextBlock] | None = None,
) -> dict:
    """Detecta a fonte/tamanho/cor mais fiel da página e o retângulo ideal ao clicar num quadro/espaço vazio."""
    page = session.doc[page_index]
    px, py = pt
    blocks = cached_blocks if cached_blocks is not None else get_text_blocks(session, page_index, mode="paragraph")

    # Escolhe o bloco mais próximo do clique para herdar fonte/tamanho/cor exatos daquela região do PDF
    ref: EditableTextBlock | None = None
    if blocks:
        def _dist2(b: EditableTextBlock) -> float:
            x0, y0, x1, y1 = b.rect
            dx = max(x0 - px, 0.0, px - x1)
            dy = max(y0 - py, 0.0, py - y1)
            return dx * dx + dy * dy

        ref = min(blocks, key=_dist2)

    font_family = ref.font_name if ref else "Arial"
    font_size = ref.font_size if ref else 10.0
    color_rgb = ref.color_rgb if ref else (0.0, 0.0, 0.0)
    # Evita herdar texto branco se o usuário clicou fora de faixa colorida
    if (0.299 * color_rgb[0] + 0.587 * color_rgb[1] + 0.114 * color_rgb[2]) > 0.85:
        bg = sample_background_color(page, fitz.Rect(max(0, px - 6), max(0, py - 6), min(page.rect.width, px + 6), min(page.rect.height, py + 6)))
        if (0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]) > 0.7:
            color_rgb = (0.0, 0.0, 0.0)

    h_lines, v_lines = _extract_page_dividers(page)
    probe = (max(0.0, px - 2.5), max(0.0, py - 2.5), min(page.rect.width, px + 2.5), min(page.rect.height, py + 2.5))
    cell = _find_enclosing_cell(probe, h_lines, v_lines, page.rect)

    if cell is not None:
        cx0, cy0, cx1, cy1 = cell
        tx0 = max(cx0 + 3.0, min(px, cx1 - 24.0))
        ty0 = max(cy0 + 1.5, min(py - font_size * 0.55, cy1 - font_size * 1.15))
        tx1 = max(tx0 + 24.0, cx1 - 3.0)
        ty1 = max(ty0 + font_size * 1.35, cy1 - 1.5)
        target_rect = (round(tx0, 2), round(ty0, 2), round(tx1, 2), round(ty1, 2))
    else:
        tx0 = max(4.0, min(px, page.rect.width - 80.0))
        ty0 = max(4.0, min(py - font_size * 0.55, page.rect.height - font_size * 1.6))
        tx1 = min(page.rect.width - 6.0, tx0 + 220.0)
        ty1 = min(page.rect.height - 6.0, ty0 + max(18.0, font_size * 1.6))
        target_rect = (round(tx0, 2), round(ty0, 2), round(tx1, 2), round(ty1, 2))

    return {
        "target_rect": target_rect,
        "cell_rect": cell,
        "font_family": font_family,
        "font_size": font_size,
        "color_rgb": color_rgb,
        "bold": False,
        "italic": False,
        "serif": ref.serif if ref else False,
        "monospace": ref.monospace if ref else False,
        "line_height": ref.line_height if ref else 1.2,
        "raw_font_name": ref.raw_font_name if ref else "",
        "font_xref": ref.font_xref if ref else 0,
    }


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
    line_height: float = 1.22,
    serif: bool = False,
    monospace: bool = False,
    source_font_xref: int = 0,
    raw_font_name: str = "",
    use_embedded_font: bool = False,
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
        line_height=line_height,
        serif=serif,
        monospace=monospace,
        embedded_font_xref=source_font_xref,
        raw_font_name=raw_font_name,
        allow_embedded_font=use_embedded_font,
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
        # Ignora placeholders transparentes 1x1 deixados internamente pelo PyMuPDF após delete_image()
        if w <= 1 and h <= 1:
            continue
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


def _extract_image_png_bytes_with_alpha(doc: fitz.Document, xref: int) -> bytes:
    """Extrai os bytes da imagem preservando canal alfa (SMask) — essencial para assinaturas transparentes."""
    info = doc.extract_image(xref)
    smask = int(info.get("smask") or 0)
    if smask > 0:
        pix_rgb = fitz.Pixmap(doc, xref)
        if pix_rgb.n - pix_rgb.alpha > 3:
            pix_rgb = fitz.Pixmap(fitz.csRGB, pix_rgb)
        pix_mask = fitz.Pixmap(doc, smask)
        pix_rgba = fitz.Pixmap(pix_rgb, pix_mask)
        return pix_rgba.tobytes("png")
    return bytes(info["image"])


def move_or_resize_image(
    session: PDFDocumentSession,
    page_index: int,
    xref: int,
    old_rect: tuple[float, float, float, float],
    new_rect: tuple[float, float, float, float],
) -> int:
    """Move ou redimensiona uma imagem/assinatura diretamente na página preservando transparência, texto e bordas."""
    page = session.doc[page_index]
    img_bytes = _extract_image_png_bytes_with_alpha(session.doc, xref)
    occurrences = page.get_image_rects(xref)

    session.push_undo_state()
    page = session.doc[page_index]
    if len(occurrences) <= 1:
        page.delete_image(xref)
    else:
        page.add_redact_annot(fitz.Rect(old_rect), fill=False)
        page.apply_redactions(
            images=fitz.PDF_REDACT_IMAGE_REMOVE,
            text=fitz.PDF_REDACT_TEXT_NONE,
            graphics=fitz.PDF_REDACT_LINE_ART_NONE,
        )

    new_xref = int(
        page.insert_image(
            fitz.Rect(new_rect),
            stream=img_bytes,
            keep_proportion=False,
            overlay=True,
        )
    )
    return new_xref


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

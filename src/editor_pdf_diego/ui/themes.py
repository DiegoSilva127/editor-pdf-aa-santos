"""Temas Claro/Escuro modernos em QSS, ícones vetoriais SVG próprios e gerador do ícone do aplicativo."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


ICON_PATHS: dict[str, str] = {
    "file_open": '<path d="M3 7v10a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-6l-2-2H5a2 2 0 0 0-2 2z"/>',
    "file_new": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="12" y1="18" x2="12" y2="12"/><line x1="9" y1="15" x2="15" y2="15"/>',
    "save": '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><polyline points="17 21 17 13 7 13 7 21"/><polyline points="7 3 7 8 15 8"/>',
    "print": '<polyline points="6 9 6 2 18 2 18 9"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/>',
    "undo": '<polyline points="9 14 4 9 9 4"/><path d="M20 20v-7a4 4 0 0 0-4-4H4"/>',
    "redo": '<polyline points="15 14 20 9 15 4"/><path d="M4 20v-7a4 4 0 0 1 4-4h12"/>',
    "theme": '<circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/>',
    "hand": '<path d="M18 11V6a2 2 0 0 0-4 0v4"/><path d="M14 10V4a2 2 0 0 0-4 0v6"/><path d="M10 10.5V6a2 2 0 0 0-4 0v8"/><path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2a8 8 0 0 1-7-4l-2.5-4.3a2 2 0 0 1 3.3-2.2L6 13"/>',
    "select": '<path d="M4 4l7.07 17 2.51-7.39L21 11.07z"/>',
    "zoom_in": '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/><line x1="11" y1="8" x2="11" y2="14"/><line x1="8" y1="11" x2="14" y2="11"/>',
    "zoom_out": '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/><line x1="8" y1="11" x2="14" y2="11"/>',
    "fit": '<polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/>',
    "search": '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>',
    "edit_text": '<polyline points="4 7 4 4 20 4 20 7"/><line x1="9" y1="20" x2="15" y2="20"/><line x1="12" y1="4" x2="12" y2="20"/>',
    "add_text": '<rect x="3" y="3" width="18" height="18" rx="2"/><line x1="8" y1="8" x2="16" y2="8"/><line x1="12" y1="8" x2="12" y2="16"/>',
    "image": '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/>',
    "link": '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
    "watermark": '<path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z"/>',
    "header": '<rect x="3" y="3" width="18" height="18" rx="2"/><line x1="3" y1="8" x2="21" y2="8"/><line x1="3" y1="16" x2="21" y2="16"/>',
    "bates": '<line x1="4" y1="9" x2="20" y2="9"/><line x1="4" y1="15" x2="20" y2="15"/><line x1="10" y1="3" x2="8" y2="21"/><line x1="16" y1="3" x2="14" y2="21"/>',
    "highlight": '<path d="M9 11l-6 6v3h9l3-3"/><path d="M22 12l-4.6 4.6a2 2 0 0 1-2.8 0l-5.2-5.2a2 2 0 0 1 0-2.8L14 4"/>',
    "underline": '<path d="M6 3v7a6 6 0 0 0 6 6 6 6 0 0 0 6-6V3"/><line x1="4" y1="21" x2="20" y2="21"/>',
    "strike": '<line x1="4" y1="12" x2="20" y2="12"/><path d="M16 6C16 4 14.2 3 12 3s-4 1.2-4 3.2c0 2 1.8 2.8 4 3.3"/><path d="M8 18c0 2 1.8 3 4 3s4-1.2 4-3.2"/>',
    "note": '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    "shape": '<rect x="3" y="3" width="8" height="8" rx="1"/><circle cx="17" cy="17" r="4"/><line x1="14" y1="4" x2="21" y2="11"/>',
    "pencil": '<path d="M12 19l7-7 3 3-7 7-3-3z"/><path d="M18 13l-1.5-7.5L2 2l3.5 14.5L13 18l5-5z"/>',
    "eraser": '<path d="M20 20H7L3 16c-.8-.8-.8-2 0-2.8l9.2-9.2c.8-.8 2-.8 2.8 0l6 6c.8.8.8 2 0 2.8L14 20"/>',
    "stamp": '<path d="M5 20h14"/><path d="M7 16h10l1-4H6l1 4z"/><path d="M10 12V7a2 2 0 1 1 4 0v5"/>',
    "signature": '<path d="M2 17c2-3 4-7 6-7s1 5 3 5 3-6 5-6 2 5 6 4"/><line x1="2" y1="21" x2="22" y2="21"/>',
    "measure": '<path d="M21.3 15.3a2.4 2.4 0 0 1 0 3.4l-2.6 2.6a2.4 2.4 0 0 1-3.4 0L2.7 8.7a2.4 2.4 0 0 1 0-3.4l2.6-2.6a2.4 2.4 0 0 1 3.4 0z"/><path d="M14.5 12.5l2-2"/><path d="M11.5 9.5l2-2"/><path d="M8.5 6.5l2-2"/>',
    "pages": '<rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/>',
    "rotate_left": '<polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/>',
    "rotate_right": '<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>',
    "crop": '<path d="M6.13 1L6 16a2 2 0 0 0 2 2h15"/><path d="M1 6.13L16 6a2 2 0 0 1 2 2v15"/>',
    "split": '<line x1="12" y1="3" x2="12" y2="21"/><polyline points="8 8 4 12 8 16"/><polyline points="16 8 20 12 16 16"/>',
    "merge": '<polyline points="16 3 21 3 21 8"/><line x1="4" y1="20" x2="21" y2="3"/><polyline points="21 16 21 21 16 21"/><line x1="15" y1="15" x2="21" y2="21"/>',
    "trash": '<polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/>',
    "convert": '<polyline points="17 1 21 5 17 9"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/><polyline points="7 23 3 19 7 15"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/>',
    "ocr": '<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/><path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/><line x1="7" y1="12" x2="17" y2="12"/><line x1="9" y1="9" x2="15" y2="9"/><line x1="9" y1="15" x2="13" y2="15"/>',
    "form": '<rect x="3" y="4" width="18" height="16" rx="2"/><line x1="7" y1="9" x2="17" y2="9"/><line x1="7" y1="14" x2="13" y2="14"/>',
    "lock": '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    "redact": '<rect x="3" y="5" width="18" height="14" rx="2"/><line x1="6" y1="10" x2="18" y2="10"/><line x1="6" y1="14" x2="14" y2="14"/>',
    "shield": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    "validate": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><polyline points="9 12 11 14 15 10"/>',
    "compress": '<polyline points="4 14 10 14 10 20"/><polyline points="20 10 14 10 14 4"/><line x1="14" y1="10" x2="21" y2="3"/><line x1="3" y1="21" x2="10" y2="14"/>',
    "compare": '<rect x="2" y="3" width="8" height="18" rx="1"/><rect x="14" y="3" width="8" height="18" rx="1"/>',
    "batch": '<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>',
    "bookmark": '<path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/>',
    "attachment": '<path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/>',
    "layers": '<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 12 12 17 22 12"/>',
    "speaker": '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/>',
    "camera": '<path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/>',
    "info": '<circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/>',
    "home": '<path d="M3 9.5L12 3l9 6.5V20a2 2 0 0 1-2 2h-4v-6H9v6H5a2 2 0 0 1-2-2V9.5z"/>',
    "file_plus": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="12" y1="18" x2="12" y2="12"/><line x1="9" y1="15" x2="15" y2="15"/>',
    "pdf_doc": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/>',
    "upload_cloud": '<polyline points="16 16 12 12 8 16"/><line x1="12" y1="12" x2="12" y2="21"/><path d="M20.39 18.39A5 5 0 0 0 18 9h-1.26A8 8 0 1 0 3 16.3"/>',
    "sidebar_left": '<rect x="3" y="3" width="18" height="18" rx="2"/><line x1="9" y1="3" x2="9" y2="21"/>',
    "sliders": '<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/>',
    "chevron_left": '<polyline points="15 18 9 12 15 6"/>',
    "chevron_right": '<polyline points="9 18 15 12 9 6"/>',
    "chevron_up": '<polyline points="18 15 12 9 6 15"/>',
    "chevron_down": '<polyline points="6 9 12 15 18 9"/>',
    "first_page": '<polyline points="17 18 11 12 17 6"/><line x1="7" y1="6" x2="7" y2="18"/>',
    "last_page": '<polyline points="7 18 13 12 7 6"/><line x1="17" y1="6" x2="17" y2="18"/>',
    "star": '<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>',
    "pdfa": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><path d="M9 18l3-7 3 7"/><line x1="10" y1="16" x2="14" y2="16"/>',
    "ofx": '<path d="M3 21h18"/><path d="M3 10h18"/><path d="M5 6l7-3 7 3"/><path d="M4 10v11"/><path d="M20 10v11"/><path d="M8 14v3"/><path d="M12 14v3"/><path d="M16 14v3"/>',
    "excel": '<rect x="3" y="3" width="18" height="18" rx="2"/><line x1="3" y1="9" x2="21" y2="9"/><line x1="3" y1="15" x2="21" y2="15"/><line x1="9" y1="3" x2="9" y2="21"/>',
    "check_circle": '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/>',
    "alert_triangle": '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
    "eye": '<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/>',
    "refresh": '<polyline points="23 4 23 10 17 10"/><polyline points="1 20 1 14 7 14"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/>',
}


def get_icon(name: str, color: str = "#1E293B", size: int = 20) -> QIcon:
    body = ICON_PATHS.get(name, ICON_PATHS["file_new"])
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    renderer.render(painter)
    painter.end()
    return QIcon(pm)


def build_app_icon_pixmap(size: int = 256) -> QPixmap:
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 256 256">
      <defs>
        <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stop-color="#F97316"/>
          <stop offset="100%" stop-color="#C2410C"/>
        </linearGradient>
        <linearGradient id="accent" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stop-color="#EA580C"/>
          <stop offset="100%" stop-color="#9A3412"/>
        </linearGradient>
      </defs>
      <rect x="12" y="12" width="232" height="232" rx="44" fill="url(#bg)"/>
      <path d="M68 48h76l44 44v116a12 12 0 0 1-12 12H68a12 12 0 0 1-12-12V60a12 12 0 0 1 12-12z" fill="#FFFFFF"/>
      <path d="M144 48v34a10 10 0 0 0 10 10h34z" fill="#FED7AA"/>
      <rect x="44" y="138" width="114" height="46" rx="10" fill="url(#accent)"/>
      <text x="101" y="170" font-family="Segoe UI, Arial" font-size="28" font-weight="800" fill="#FFFFFF" text-anchor="middle">PDF</text>
      <circle cx="179" cy="161" r="26" fill="#0F172A"/>
      <text x="179" y="169" font-family="Segoe UI, Arial" font-size="21" font-weight="800" fill="#FFFFFF" text-anchor="middle">AA</text>
    </svg>"""
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    renderer.render(painter)
    painter.end()
    return pm


def generate_app_ico_file(output_ico_path: str) -> str:
    """Gera o arquivo .ico multi-resolução original do Editor PDF AA Santos."""
    out = Path(output_ico_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Cartão laranja corporativo arredondado
    draw.rounded_rectangle([12, 12, 244, 244], radius=46, fill=(234, 88, 12, 255))
    # Página branca interna
    draw.rounded_rectangle([54, 42, 198, 218], radius=16, fill=(255, 255, 255, 255))
    # Faixa laranja escuro PDF
    draw.rounded_rectangle([34, 132, 162, 186], radius=12, fill=(194, 65, 12, 255))
    # Selo circular escuro com iniciais AA
    draw.ellipse([152, 132, 218, 198], fill=(15, 23, 42, 255), outline=(255, 255, 255, 255), width=4)
    try:
        f_pdf = ImageFont.truetype("arialbd.ttf", 34)
        f_aa = ImageFont.truetype("arialbd.ttf", 27)
    except Exception:
        f_pdf = ImageFont.load_default()
        f_aa = ImageFont.load_default()
    draw.text((62, 141), "PDF", fill=(255, 255, 255, 255), font=f_pdf)
    draw.text((165, 149), "AA", fill=(255, 255, 255, 255), font=f_aa)
    # Linhas estilizadas no topo do documento
    draw.rounded_rectangle([76, 70, 174, 82], radius=4, fill=(253, 186, 116, 255))
    draw.rounded_rectangle([76, 94, 152, 106], radius=4, fill=(254, 215, 170, 255))
    img.save(str(out), format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    return str(out)


LIGHT_QSS = """
QMainWindow, QDialog, QWidget {
    background-color: #FFFFFF;
    color: #1C1917;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 9.5pt;
}
QMenuBar, QMenu {
    background-color: #FFFFFF;
    color: #1C1917;
    border: 1px solid #FED7AA;
    border-radius: 8px;
    padding: 4px;
}
QMenu::item {
    padding: 6px 14px;
    border-radius: 5px;
}
QMenu::item:selected {
    background-color: #FFF7ED;
    color: #C2410C;
}
QTabWidget::pane {
    border: none;
    background-color: #FFFDFB;
}
QTabBar::tab {
    background: transparent;
    color: #78716C;
    padding: 7px 14px;
    font-weight: 600;
    border-bottom: 2px solid transparent;
}
QTabBar::tab:selected {
    color: #EA580C;
    border-bottom: 2px solid #EA580C;
}
QTabBar::tab:hover:!selected {
    color: #1C1917;
    background-color: #FFF7ED;
}
#RibbonContainer {
    background-color: #FFFFFF;
    border-bottom: 1px solid #F1E5DC;
}
#RibbonTabBar QTabBar::tab {
    background: transparent;
    color: #57534E;
    padding: 7px 14px;
    font-weight: 600;
    border-bottom: 2px solid transparent;
}
#RibbonTabBar QTabBar::tab:selected {
    color: #EA580C;
    border-bottom: 2px solid #EA580C;
    background-color: transparent;
}
#RibbonTabBar QTabBar::tab:hover:!selected {
    color: #C2410C;
    background-color: #FFF7ED;
    border-radius: 6px;
}
#RibbonToolStrip {
    background-color: #FFFFFF;
    border-top: 1px solid #FFF7ED;
}
QToolButton.RibbonBtn {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px 8px;
    color: #292524;
    font-size: 8.5pt;
}
QToolButton.RibbonBtn:hover {
    background-color: #FFF7ED;
    border-color: #FED7AA;
    color: #C2410C;
}
QToolButton.RibbonBtn:checked {
    background-color: #FFEDD5;
    border-color: #F97316;
    color: #C2410C;
    font-weight: 600;
}
QToolButton.StatusIconBtn, QToolButton.SidebarRailBtn {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 5px;
    color: #57534E;
}
QToolButton.StatusIconBtn:hover, QToolButton.SidebarRailBtn:hover {
    background-color: #FFF7ED;
    border-color: #FED7AA;
    color: #EA580C;
}
QToolButton.StatusIconBtn:checked, QToolButton.SidebarRailBtn:checked {
    background-color: #FFEDD5;
    border-color: #F97316;
    color: #C2410C;
}
QGroupBox {
    background-color: #FFFFFF;
    border: 1px solid #F1E5DC;
    border-radius: 10px;
    margin-top: 10px;
    padding: 12px 8px 8px 8px;
    font-weight: 600;
    color: #292524;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QPushButton {
    background-color: #FFFFFF;
    border: 1px solid #E7DDD6;
    border-radius: 8px;
    padding: 6px 14px;
    color: #1C1917;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #FFF7ED;
    border-color: #FDBA74;
    color: #C2410C;
}
QPushButton.PrimaryBtn {
    background-color: #EA580C;
    border-color: #EA580C;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton.PrimaryBtn:hover {
    background-color: #C2410C;
    border-color: #C2410C;
    color: #FFFFFF;
}
QPushButton.DangerBtn {
    background-color: #DC2626;
    border-color: #DC2626;
    color: #FFFFFF;
    font-weight: 600;
}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTextEdit, QPlainTextEdit {
    background-color: #FFFFFF;
    border: 1px solid #E7DDD6;
    border-radius: 6px;
    padding: 4px 8px;
    color: #1C1917;
}
QLineEdit:focus, QComboBox:focus, QTextEdit:focus {
    border-color: #EA580C;
}
QDockWidget {
    background-color: #FFFFFF;
    border: 1px solid #F1E5DC;
}
QDockWidget::title {
    background-color: #FFFFFF;
    padding: 7px 12px;
    font-weight: 600;
    color: #292524;
    border-bottom: 1px solid #FFF7ED;
}
QListWidget, QTreeWidget, QTableWidget {
    background-color: #FFFFFF;
    border: 1px solid #F1E5DC;
    border-radius: 8px;
    alternate-background-color: #FFFBF7;
    gridline-color: #F5EBE3;
    outline: none;
}
QHeaderView::section {
    background-color: #FFF7ED;
    color: #9A3412;
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid #FED7AA;
    border-right: 1px solid #F5EBE3;
    font-weight: 600;
}
QTableWidget::item:selected {
    background-color: #FFEDD5;
    color: #1C1917;
}
QListWidget::item {
    padding: 6px 8px;
    border-radius: 6px;
}
QListWidget::item:selected, QTreeWidget::item:selected {
    background-color: #FFF7ED;
    color: #C2410C;
}
QListWidget::item:hover:!selected, QTreeWidget::item:hover:!selected {
    background-color: #FFFBF7;
}
QStatusBar {
    background-color: #FFFFFF;
    border-top: 1px solid #F1E5DC;
    color: #78716C;
}
QStatusBar::item {
    border: none;
}
QFrame.HomeCard {
    background-color: #FFFFFF;
    border: 1px solid #F1E5DC;
    border-radius: 14px;
}
QFrame.QuickToolCard {
    background-color: #FFFFFF;
    border: 1px solid #F1E5DC;
    border-radius: 12px;
}
QFrame.QuickToolCard:hover {
    background-color: #FFF7ED;
    border-color: #F97316;
}
QFrame.OcrBanner {
    background-color: #FFF7ED;
    border: 1px solid #F97316;
    border-radius: 8px;
}
QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #E7DDD6;
    border-radius: 4px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #FDBA74;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""

DARK_QSS = """
QMainWindow, QDialog, QWidget {
    background-color: #0B1120;
    color: #F1F5F9;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 9.5pt;
}
QMenuBar, QMenu {
    background-color: #131C2E;
    color: #F1F5F9;
    border: 1px solid #1E293B;
    border-radius: 8px;
    padding: 4px;
}
QMenu::item {
    padding: 6px 14px;
    border-radius: 5px;
}
QMenu::item:selected {
    background-color: #1E3A8A;
    color: #FFFFFF;
}
QTabWidget::pane {
    border: none;
    background-color: #0B1120;
}
QTabBar::tab {
    background: transparent;
    color: #94A3B8;
    padding: 7px 14px;
    font-weight: 600;
    border-bottom: 2px solid transparent;
}
QTabBar::tab:selected {
    color: #F8FAFC;
    border-bottom: 2px solid #3B82F6;
}
QTabBar::tab:hover:!selected {
    color: #E2E8F0;
    background-color: #131C2E;
}
#RibbonContainer {
    background-color: #111827;
    border-bottom: 1px solid #1E293B;
}
#RibbonTabBar QTabBar::tab {
    background: transparent;
    color: #94A3B8;
    padding: 7px 14px;
    font-weight: 600;
    border-bottom: 2px solid transparent;
}
#RibbonTabBar QTabBar::tab:selected {
    color: #60A5FA;
    border-bottom: 2px solid #3B82F6;
    background-color: transparent;
}
#RibbonTabBar QTabBar::tab:hover:!selected {
    color: #F8FAFC;
    background-color: #1E293B;
    border-radius: 6px;
}
#RibbonToolStrip {
    background-color: #111827;
    border-top: 1px solid #1E293B;
}
QToolButton.RibbonBtn {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px 8px;
    color: #CBD5E1;
    font-size: 8.5pt;
}
QToolButton.RibbonBtn:hover {
    background-color: #1E293B;
    border-color: #334155;
    color: #93C5FD;
}
QToolButton.RibbonBtn:checked {
    background-color: #1E3A8A;
    border-color: #3B82F6;
    color: #FFFFFF;
    font-weight: 600;
}
QToolButton.StatusIconBtn, QToolButton.SidebarRailBtn {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 5px;
    color: #94A3B8;
}
QToolButton.StatusIconBtn:hover, QToolButton.SidebarRailBtn:hover {
    background-color: #1E293B;
    border-color: #334155;
    color: #93C5FD;
}
QToolButton.StatusIconBtn:checked, QToolButton.SidebarRailBtn:checked {
    background-color: #1E3A8A;
    border-color: #3B82F6;
    color: #FFFFFF;
}
QGroupBox {
    background-color: #131C2E;
    border: 1px solid #1E293B;
    border-radius: 10px;
    margin-top: 10px;
    padding: 12px 8px 8px 8px;
    font-weight: 600;
    color: #CBD5E1;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QPushButton {
    background-color: #131C2E;
    border: 1px solid #293548;
    border-radius: 8px;
    padding: 6px 14px;
    color: #F1F5F9;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #1E293B;
    border-color: #475569;
}
QPushButton.PrimaryBtn {
    background-color: #2563EB;
    border-color: #3B82F6;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton.PrimaryBtn:hover {
    background-color: #1D4ED8;
}
QPushButton.DangerBtn {
    background-color: #DC2626;
    border-color: #EF4444;
    color: #FFFFFF;
    font-weight: 600;
}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTextEdit, QPlainTextEdit {
    background-color: #0F172A;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 4px 8px;
    color: #F1F5F9;
}
QLineEdit:focus, QComboBox:focus, QTextEdit:focus {
    border-color: #60A5FA;
}
QDockWidget {
    background-color: #111827;
    border: 1px solid #1E293B;
}
QDockWidget::title {
    background-color: #111827;
    padding: 7px 12px;
    font-weight: 600;
    color: #CBD5E1;
    border-bottom: 1px solid #1E293B;
}
QListWidget, QTreeWidget, QTableWidget {
    background-color: #131C2E;
    border: 1px solid #1E293B;
    border-radius: 8px;
    color: #F1F5F9;
    alternate-background-color: #0F172A;
    gridline-color: #1E293B;
    outline: none;
}
QHeaderView::section {
    background-color: #111827;
    color: #CBD5E1;
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid #1E293B;
    border-right: 1px solid #1E293B;
    font-weight: 600;
}
QTableWidget::item:selected {
    background-color: #1E3A8A;
    color: #FFFFFF;
}
QListWidget::item {
    padding: 6px 8px;
    border-radius: 6px;
}
QListWidget::item:selected, QTreeWidget::item:selected {
    background-color: #1E3A8A;
    color: #FFFFFF;
}
QListWidget::item:hover:!selected, QTreeWidget::item:hover:!selected {
    background-color: #1E293B;
}
QStatusBar {
    background-color: #111827;
    border-top: 1px solid #1E293B;
    color: #94A3B8;
}
QStatusBar::item {
    border: none;
}
QFrame.HomeCard {
    background-color: #131C2E;
    border: 1px solid #1E293B;
    border-radius: 14px;
}
QFrame.QuickToolCard {
    background-color: #131C2E;
    border: 1px solid #1E293B;
    border-radius: 12px;
}
QFrame.QuickToolCard:hover {
    background-color: #19253D;
    border-color: #3B82F6;
}
QFrame.OcrBanner {
    background-color: #451A03;
    border: 1px solid #D97706;
    border-radius: 8px;
}
QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #334155;
    border-radius: 4px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #475569;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""


def get_theme_qss(theme_name: str) -> str:
    return DARK_QSS if theme_name == "dark" else LIGHT_QSS


def get_icon_color(theme_name: str) -> str:
    return "#E2E8F0" if theme_name == "dark" else "#1E293B"

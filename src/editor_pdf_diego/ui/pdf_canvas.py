"""Canvas interativo PySide6 (QGraphicsView) para renderização HiDPI, edição direta inline de texto, anotações, redação, recorte e formulários."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTextOption,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QColorDialog,
    QFrame,
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsProxyWidget,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from editor_pdf_diego.core import edit_engine, form_engine
from editor_pdf_diego.core.document_engine import PDFDocumentSession, SearchMatch


@dataclass
class PageLayoutItem:
    page_index: int
    scene_rect: QRectF
    scale: float
    pdf_width: float
    pdf_height: float


class _InlinePdfTextEditor(QWidget):
    """Editor de texto direto embutido sobre a página PDF (sem popup modal)."""

    committed = Signal(dict)
    cancelled = Signal()
    moved_by_view_delta = Signal(float, float)
    duplicate_requested = Signal(dict)
    delete_requested = Signal()

    ALIGNS = [("left", "Esq"), ("center", "Cen"), ("right", "Dir"), ("justify", "Just")]

    def __init__(
        self,
        initial_text: str,
        font_family: str,
        font_size_pt: float,
        scale: float,
        color_rgb: tuple[float, float, float],
        bold: bool = False,
        italic: bool = False,
        underline: bool = False,
        strikeout: bool = False,
        align: str = "left",
        serif: bool = False,
        monospace: bool = False,
        line_height: float = 1.22,
        first_line_indent: float = 0.0,
        raw_font_name: str = "",
        source_font_xref: int = 0,
        recovered_via_ocr: bool = False,
        cell_rect: tuple[float, float, float, float] | None = None,
        is_existing: bool = True,
        min_box_w: int = 180,
        min_box_h: int = 34,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._resolved_font = edit_engine.resolve_windows_font_family(font_family, serif=serif, monospace=monospace)
        self._font_family = self._resolved_font
        self._raw_font_name = raw_font_name
        self._source_font_xref = source_font_xref
        self._source_bold = bold
        self._source_italic = italic
        self._serif = serif
        self._monospace = monospace
        self._line_height = line_height
        self._first_line_indent = first_line_indent
        self._recovered_via_ocr = recovered_via_ocr
        self._cell_rect = cell_rect
        self._is_existing = is_existing
        self._user_changed_font = False
        self._font_size_pt = max(4.0, min(144.0, float(font_size_pt)))
        self._scale = max(0.3, float(scale))
        self._color = QColor(
            max(0, min(255, int(color_rgb[0] * 255))),
            max(0, min(255, int(color_rgb[1] * 255))),
            max(0, min(255, int(color_rgb[2] * 255))),
        )
        self._bold = bold
        self._italic = italic
        self._underline = underline
        self._strikeout = strikeout
        self._align_idx = next((i for i, (k, _) in enumerate(self.ALIGNS) if k == align), 0)
        self._min_box_w = max(395, min_box_w)
        self._min_box_h = max(32, min_box_h)
        self._grip_dragging = False
        self._grip_last_global: QPointF | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)

        # Barra flutuante compacta acima da caixa de texto
        self.toolbar = QFrame()
        self.toolbar.setFixedHeight(30)
        self.toolbar.setStyleSheet(
            "QFrame { background-color: #1E293B; border: 1px solid #3B82F6; border-radius: 6px; }"
            "QPushButton { background: transparent; color: #F8FAFC; border: 1px solid transparent; "
            "border-radius: 4px; padding: 2px 6px; font-size: 8.5pt; font-weight: 600; }"
            "QPushButton:hover { background-color: #334155; }"
            "QPushButton:checked { background-color: #2563EB; color: #FFFFFF; }"
        )
        tb = QHBoxLayout(self.toolbar)
        tb.setContentsMargins(4, 2, 4, 2)
        tb.setSpacing(2)

        self.btn_move = QPushButton("✥")
        self.btn_move.setFixedWidth(24)
        self.btn_move.setCursor(Qt.CursorShape.SizeAllCursor)
        self.btn_move.setToolTip("Arraste para mover este bloco livremente na página")
        self.btn_move.setStyleSheet(
            "QPushButton { background-color: #334155; color: #FDBA74; border: 1px solid #475569; "
            "border-radius: 4px; padding: 1px 4px; font-size: 9.5pt; font-weight: 700; }"
            "QPushButton:hover { background-color: #475569; color: #FFFFFF; }"
        )
        tb.addWidget(self.btn_move)

        font_btn_label = f"Original ({self._font_family})" if (source_font_xref > 0 and not recovered_via_ocr) else self._font_family
        self.btn_font = QPushButton(font_btn_label)
        self.btn_font.setToolTip(
            f"Fonte original do PDF: {edit_engine.strip_subset_prefix(raw_font_name) or self._font_family} — clique para trocar"
        )
        self.btn_font.clicked.connect(self._pick_font_menu)
        tb.addWidget(self.btn_font)

        btn_sm = QPushButton("A-")
        btn_sm.setToolTip("Diminuir fonte")
        btn_sm.clicked.connect(lambda: self._adjust_size(-0.5))
        size_txt = f"{self._font_size_pt:.1f}pt" if abs(self._font_size_pt - round(self._font_size_pt)) >= 0.05 else f"{self._font_size_pt:.0f}pt"
        self.lbl_size = QLabel(size_txt)
        self.lbl_size.setStyleSheet("color:#CBD5E1; font-size:8.5pt; padding:0 3px; border:none; background:transparent;")
        btn_lg = QPushButton("A+")
        btn_lg.setToolTip("Aumentar fonte")
        btn_lg.clicked.connect(lambda: self._adjust_size(0.5))
        tb.addWidget(btn_sm)
        tb.addWidget(self.lbl_size)
        tb.addWidget(btn_lg)

        self.btn_b = QPushButton("N")
        self.btn_b.setCheckable(True)
        self.btn_b.setChecked(self._bold)
        self.btn_b.setToolTip("Negrito")
        self.btn_b.clicked.connect(self._sync_editor_style)

        self.btn_i = QPushButton("I")
        self.btn_i.setCheckable(True)
        self.btn_i.setChecked(self._italic)
        self.btn_i.setToolTip("Itálico")
        self.btn_i.clicked.connect(self._sync_editor_style)

        self.btn_u = QPushButton("S")
        self.btn_u.setCheckable(True)
        self.btn_u.setChecked(self._underline)
        self.btn_u.setToolTip("Sublinhado")
        self.btn_u.clicked.connect(self._sync_editor_style)

        self.btn_s = QPushButton("T")
        self.btn_s.setCheckable(True)
        self.btn_s.setChecked(self._strikeout)
        self.btn_s.setToolTip("Tachado")
        self.btn_s.clicked.connect(self._sync_editor_style)

        self.btn_align = QPushButton(self.ALIGNS[self._align_idx][1])
        self.btn_align.setToolTip("Alternar alinhamento")
        self.btn_align.clicked.connect(self._cycle_align)

        self.btn_color = QPushButton("Cor")
        self.btn_color.setToolTip("Cor do texto")
        self.btn_color.clicked.connect(self._pick_color)

        for b in (self.btn_b, self.btn_i, self.btn_u, self.btn_s, self.btn_align, self.btn_color):
            tb.addWidget(b)

        if recovered_via_ocr:
            ocr_tag = QLabel("OCR")
            ocr_tag.setToolTip("Fonte com codificação especial: texto recuperado automaticamente via OCR offline.")
            ocr_tag.setStyleSheet(
                "background:#F59E0B; color:#0F172A; font-weight:700; font-size:7.5pt; "
                "border-radius:3px; padding:1px 4px; border:none;"
            )
            tb.addWidget(ocr_tag)

        self.btn_dup = QPushButton("⧉")
        self.btn_dup.setFixedWidth(24)
        self.btn_dup.setToolTip("Duplicar este campo mantendo fonte e estilo (Ctrl+D)")
        self.btn_dup.clicked.connect(lambda: self.duplicate_requested.emit(self.get_payload()))
        tb.addWidget(self.btn_dup)

        if self._is_existing:
            self.btn_del = QPushButton("🗑")
            self.btn_del.setFixedWidth(24)
            self.btn_del.setToolTip("Excluir este campo do PDF (Ctrl+Delete)")
            self.btn_del.clicked.connect(self.delete_requested.emit)
            tb.addWidget(self.btn_del)

        tb.addStretch()

        btn_ok = QPushButton("✔ Aplicar")
        btn_ok.setToolTip("Aplicar edição no PDF (Ctrl+Enter)")
        btn_ok.setStyleSheet(
            "QPushButton { background:#16A34A; color:#FFFFFF; border:none; border-radius:4px; padding:2px 8px; font-weight:700; }"
            "QPushButton:hover { background:#15803D; }"
        )
        btn_ok.clicked.connect(self.commit)

        btn_cancel = QPushButton("✖")
        btn_cancel.setToolTip("Cancelar edição (Esc)")
        btn_cancel.setStyleSheet(
            "QPushButton { background:#DC2626; color:#FFFFFF; border:none; border-radius:4px; padding:2px 6px; font-weight:700; }"
            "QPushButton:hover { background:#B91C1C; }"
        )
        btn_cancel.clicked.connect(self.cancelled.emit)

        tb.addWidget(btn_ok)
        tb.addWidget(btn_cancel)
        lay.addWidget(self.toolbar)

        # Caixa de edição direta posicionada exatamente sobre o texto da página
        self.editor = QPlainTextEdit(initial_text)
        self.editor.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.editor.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.editor.installEventFilter(self)
        self.btn_move.installEventFilter(self)
        self.editor.textChanged.connect(self._auto_resize_height)
        lay.addWidget(self.editor)

        self._sync_editor_style()
        self.resize(self._min_box_w, self._min_box_h + 36)
        self._auto_resize_height()

    def _pick_font_menu(self) -> None:
        menu = QMenu(self)
        if self._source_font_xref > 0 and not self._recovered_via_ocr:
            act_orig = menu.addAction(f"Original do PDF ({self._resolved_font})")
            act_orig.triggered.connect(lambda _=False: self._set_font_family(self._resolved_font, keep_original=True))
            menu.addSeparator()
        for fname in edit_engine.AVAILABLE_EDITOR_FONTS:
            act = menu.addAction(fname)
            act.triggered.connect(lambda _=False, f=fname: self._set_font_family(f, keep_original=False))
        menu.exec(self.btn_font.mapToGlobal(self.btn_font.rect().bottomLeft()))

    def _set_font_family(self, fname: str, keep_original: bool = False) -> None:
        self._font_family = fname
        self._user_changed_font = not keep_original
        self.btn_font.setText(f"Original ({fname})" if keep_original else fname)
        self._sync_editor_style()

    def _adjust_size(self, delta: float) -> None:
        self._font_size_pt = max(4.0, min(144.0, round(self._font_size_pt + delta, 1)))
        size_txt = f"{self._font_size_pt:.1f}pt" if abs(self._font_size_pt - round(self._font_size_pt)) >= 0.05 else f"{self._font_size_pt:.0f}pt"
        self.lbl_size.setText(size_txt)
        self._sync_editor_style()
        self._auto_resize_height()

    def _cycle_align(self) -> None:
        self._align_idx = (self._align_idx + 1) % len(self.ALIGNS)
        self.btn_align.setText(self.ALIGNS[self._align_idx][1])
        self._sync_editor_alignment()

    def _sync_editor_alignment(self) -> None:
        align_key = self.ALIGNS[self._align_idx][0]
        qt_align = {
            "left": Qt.AlignmentFlag.AlignLeft,
            "center": Qt.AlignmentFlag.AlignHCenter,
            "right": Qt.AlignmentFlag.AlignRight,
            "justify": Qt.AlignmentFlag.AlignJustify,
        }.get(align_key, Qt.AlignmentFlag.AlignLeft)
        opt = self.editor.document().defaultTextOption()
        opt.setAlignment(qt_align)
        self.editor.document().setDefaultTextOption(opt)
        cursor = self.editor.textCursor()
        pos = cursor.position()
        cursor.select(cursor.SelectionType.Document)
        bf = cursor.blockFormat()
        bf.setAlignment(qt_align)
        cursor.setBlockFormat(bf)
        cursor.setPosition(pos)
        self.editor.setTextCursor(cursor)

    def _pick_color(self) -> None:
        c = QColorDialog.getColor(self._color, self, "Cor do Texto")
        if c.isValid():
            self._color = c
            self._sync_editor_style()

    def _sync_editor_style(self) -> None:
        self._bold = self.btn_b.isChecked()
        self._italic = self.btn_i.isChecked()
        self._underline = self.btn_u.isChecked()
        self._strikeout = self.btn_s.isChecked()

        px_size = max(9, int(round(self._font_size_pt * self._scale)))
        f = QFont(self._font_family)
        f.setPixelSize(px_size)
        f.setBold(self._bold)
        f.setItalic(self._italic)
        f.setUnderline(self._underline)
        f.setStrikeOut(self._strikeout)
        self.editor.setFont(f)
        self._sync_editor_alignment()

        # Mantém contraste legível tanto para texto escuro quanto para texto branco/claro sobre faixas coloridas (ex.: DARF)
        lum = 0.299 * self._color.red() + 0.587 * self._color.green() + 0.114 * self._color.blue()
        editor_bg = "rgba(30, 41, 59, 245)" if lum > 205 else "rgba(255, 255, 255, 248)"
        sel_bg = "#3B82F6" if lum > 205 else "#BFDBFE"
        self.editor.setStyleSheet(
            f"QPlainTextEdit {{ background-color: {editor_bg}; "
            f"color: {self._color.name()}; border: 2px solid #2563EB; "
            f"border-radius: 3px; padding: 2px 4px; selection-background-color: {sel_bg}; }}"
        )
        btn_fg = "#0F172A" if lum > 190 else "#FFFFFF"
        self.btn_color.setStyleSheet(
            f"QPushButton {{ background:{self._color.name()}; color:{btn_fg}; border:1px solid #94A3B8; "
            f"border-radius:4px; padding:2px 6px; font-weight:700; }}"
        )

    def _auto_resize_height(self) -> None:
        doc = self.editor.document()
        doc.setTextWidth(max(120, self._min_box_w - 14))
        doc_h = int(doc.size().height()) + 16
        target_h = max(self._min_box_h, min(420, doc_h))
        self.editor.setFixedHeight(target_h)
        self.resize(self._min_box_w, target_h + 36)

    def eventFilter(self, watched, event) -> bool:
        btn_move = getattr(self, "btn_move", None)
        if btn_move is not None and watched is btn_move:
            et = event.type()
            if et == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._grip_dragging = True
                self._grip_last_global = event.globalPosition()
                btn_move.setCursor(Qt.CursorShape.ClosedHandCursor)
                return True
            if et == QEvent.Type.MouseMove and self._grip_dragging and self._grip_last_global is not None:
                cur = event.globalPosition()
                dx = cur.x() - self._grip_last_global.x()
                dy = cur.y() - self._grip_last_global.y()
                self._grip_last_global = cur
                if abs(dx) > 0.01 or abs(dy) > 0.01:
                    self.moved_by_view_delta.emit(dx, dy)
                return True
            if et == QEvent.Type.MouseButtonRelease and self._grip_dragging:
                self._grip_dragging = False
                self._grip_last_global = None
                btn_move.setCursor(Qt.CursorShape.SizeAllCursor)
                return True
        editor = getattr(self, "editor", None)
        if editor is not None and watched is editor and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            mods = event.modifiers()
            if key == Qt.Key.Key_Escape:
                self.cancelled.emit()
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (mods & Qt.KeyboardModifier.ControlModifier):
                self.commit()
                return True
            if key == Qt.Key.Key_D and (mods & Qt.KeyboardModifier.ControlModifier):
                self.duplicate_requested.emit(self.get_payload())
                return True
            if self._is_existing and key == Qt.Key.Key_Delete and (mods & Qt.KeyboardModifier.ControlModifier):
                self.delete_requested.emit()
                return True
            # Alt+Setas: ajuste fino de posição em 1pt (Alt+Shift+Setas: 5pt)
            if mods & Qt.KeyboardModifier.AltModifier:
                step_pt = 5.0 if (mods & Qt.KeyboardModifier.ShiftModifier) else 1.0
                dx_pt = -step_pt if key == Qt.Key.Key_Left else (step_pt if key == Qt.Key.Key_Right else 0.0)
                dy_pt = -step_pt if key == Qt.Key.Key_Up else (step_pt if key == Qt.Key.Key_Down else 0.0)
                if dx_pt != 0.0 or dy_pt != 0.0:
                    self.moved_by_view_delta.emit(dx_pt * self._scale, dy_pt * self._scale)
                    return True
        return super().eventFilter(watched, event)

    def get_payload(self) -> dict[str, Any]:
        # Só reutiliza a fonte binária incorporada do PDF se o usuário manteve fonte/peso/estilo originais e não veio de CMap quebrado
        can_use_embedded = (
            self._source_font_xref > 0
            and not self._recovered_via_ocr
            and not self._user_changed_font
            and self._bold == self._source_bold
            and self._italic == self._source_italic
        )
        return {
            "text": self.editor.toPlainText(),
            "font_family": self._font_family,
            "font_size": self._font_size_pt,
            "color_rgb": (self._color.red() / 255.0, self._color.green() / 255.0, self._color.blue() / 255.0),
            "bold": self._bold,
            "italic": self._italic,
            "underline": self._underline,
            "strikeout": self._strikeout,
            "align": self.ALIGNS[self._align_idx][0],
            "serif": self._serif,
            "monospace": self._monospace,
            "line_height": self._line_height,
            "first_line_indent": self._first_line_indent,
            "raw_font_name": self._raw_font_name,
            "source_font_xref": self._source_font_xref,
            "use_embedded_font": can_use_embedded,
            "cell_rect": self._cell_rect,
        }

    def commit(self) -> None:
        self.committed.emit(self.get_payload())


class PDFCanvasView(QGraphicsView):
    """Área principal de visualização e interação direta sobre páginas PDF."""

    page_changed = Signal(int)
    zoom_changed = Signal(int)
    region_selected = Signal(int, tuple)  # (page_index, (x0, y0, x1, y1))
    line_drawn = Signal(int, tuple, tuple)  # (page_index, (x0, y0), (x1, y1))
    point_clicked = Signal(int, tuple)  # (page_index, (x, y))
    ink_finished = Signal(int, list)  # (page_index, [(x, y), ...])
    text_block_clicked = Signal(int, object)  # (page_index, EditableTextBlock)
    text_block_moved = Signal(int, object, tuple)  # (page_index, EditableTextBlock, new_rect_pdf)
    text_block_deleted = Signal(int, tuple, object)  # (page_index, old_rect, cell_rect_or_None)
    text_block_duplicated = Signal(int, tuple, dict)  # (page_index, target_rect, payload)
    image_moved_or_resized = Signal(int, int, tuple, tuple)  # (page_index, xref, old_rect, new_rect)
    image_deleted = Signal(int, int)  # (page_index, xref)
    inline_text_committed = Signal(int, object, tuple, dict)  # (page_index, old_rect_or_None, target_rect, payload)
    form_field_clicked = Signal(int, object)  # (page_index, FormFieldInfo)
    text_selected = Signal(int, tuple, str)  # (page_index, pdf_rect, extracted_text)

    REGION_TOOLS = {
        "select",
        "add_text",
        "add_image",
        "add_link",
        "highlight",
        "area_highlight",
        "underline",
        "strikeout",
        "squiggly",
        "textbox",
        "typewriter",
        "callout",
        "rect",
        "circle",
        "cloud",
        "stamp",
        "signature",
        "crop_tool",
        "ocr_area",
        "redact_mark",
        "snapshot",
        "form_text",
        "form_checkbox",
        "form_radio",
        "form_combobox",
        "form_listbox",
        "form_button",
        "form_signature",
        "form_image",
        "form_date",
    }
    LINE_TOOLS = {"line", "arrow", "measure_distance"}
    POINT_TOOLS = {"note", "attachment_annot", "eraser", "edit_text", "form_fill"}

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        self.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.setBackgroundBrush(QBrush(QColor("#CBD5E1")))
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

        self.session: PDFDocumentSession | None = None
        self.zoom: float = 1.0
        self.layout_mode: str = "single_continuous"
        self.current_page: int = 0
        self.active_tool: str = "hand"
        self.night_reading: bool = False
        self.show_annots: bool = True
        self.search_matches: list[SearchMatch] = []
        self.active_match_index: int = -1

        self._page_layouts: list[PageLayoutItem] = []
        self._text_block_cache: dict[int, list[edit_engine.EditableTextBlock]] = {}
        self._image_rects_cache: dict[int, list[tuple[int, tuple[float, float, float, float]]]] = {}
        self._form_field_cache: dict[int, list[form_engine.FormFieldInfo]] = {}

        # Editor de texto direto inline na página
        self._inline_proxy: QGraphicsProxyWidget | None = None
        self._inline_widget: _InlinePdfTextEditor | None = None
        self._inline_context: tuple[int, tuple[float, float, float, float] | None, tuple[float, float, float, float]] | None = None
        self._inline_target_preview: QGraphicsRectItem | None = None

        # Estado de arraste livre de blocos de texto (quadrados azuis) + guias magnéticas
        self._pending_block_press: tuple[PageLayoutItem, edit_engine.EditableTextBlock, QPointF, QPointF] | None = None
        self._moving_block_active: bool = False
        self._move_origin_rect: QGraphicsRectItem | None = None
        self._move_ghost_rect: QGraphicsRectItem | None = None
        self._move_ghost_label: QGraphicsSimpleTextItem | None = None
        self._move_current_pdf_rect: tuple[float, float, float, float] | None = None
        self._snap_guide_items: list[QGraphicsLineItem] = []

        # Seleção, movimentação e redimensionamento direto de imagens/assinaturas no canvas
        self._selected_image: tuple[int, int, tuple[float, float, float, float]] | None = None  # (page, xref, rect)
        self._image_sel_items: list[QGraphicsRectItem] = []
        self._image_drag_state: tuple[PageLayoutItem, int, tuple[float, float, float, float], str, QPointF] | None = None
        self._image_ghost_rect: QGraphicsRectItem | None = None
        self._image_current_pdf_rect: tuple[float, float, float, float] | None = None

        # Estado de arraste interativo
        self._dragging: bool = False
        self._drag_page: int = -1
        self._drag_start_scene: QPointF | None = None
        self._rubber_item: QGraphicsRectItem | None = None
        self._ink_item: QGraphicsPathItem | None = None
        self._ink_points_pdf: list[tuple[float, float]] = []

        self.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)

    def has_active_inline_editor(self) -> bool:
        return self._inline_proxy is not None and self._inline_widget is not None

    def begin_inline_text_edit(
        self,
        page_index: int,
        target_rect: tuple[float, float, float, float],
        old_rect: tuple[float, float, float, float] | None = None,
        initial_text: str = "",
        font_family: str = "Arial",
        font_size: float = 11.0,
        color_rgb: tuple[float, float, float] = (0.0, 0.0, 0.0),
        bold: bool = False,
        italic: bool = False,
        underline: bool = False,
        strikeout: bool = False,
        align: str = "left",
        serif: bool = False,
        monospace: bool = False,
        line_height: float = 1.22,
        first_line_indent: float = 0.0,
        raw_font_name: str = "",
        source_font_xref: int = 0,
        recovered_via_ocr: bool = False,
        cell_rect: tuple[float, float, float, float] | None = None,
    ) -> bool:
        """Abre edição direta inline sobre a página PDF (sem janela popup)."""
        self.cancel_inline_text_edit()
        page_info = next((p for p in self._page_layouts if p.page_index == page_index), None)
        if page_info is None:
            return False

        sr = self._pdf_rect_to_scene(page_info, target_rect)
        min_w = max(320, int(sr.width()) + 16)
        min_h = max(34, int(sr.height()) + 14)

        widget = _InlinePdfTextEditor(
            initial_text=initial_text,
            font_family=font_family,
            font_size_pt=font_size,
            scale=page_info.scale,
            color_rgb=color_rgb,
            bold=bold,
            italic=italic,
            underline=underline,
            strikeout=strikeout,
            align=align,
            serif=serif,
            monospace=monospace,
            line_height=line_height,
            first_line_indent=first_line_indent,
            raw_font_name=raw_font_name,
            source_font_xref=source_font_xref,
            recovered_via_ocr=recovered_via_ocr,
            cell_rect=cell_rect,
            is_existing=old_rect is not None,
            min_box_w=min_w,
            min_box_h=min_h,
        )
        widget.committed.connect(self._on_inline_committed)
        widget.cancelled.connect(self.cancel_inline_text_edit)
        widget.moved_by_view_delta.connect(self._on_inline_editor_dragged)
        widget.duplicate_requested.connect(self._on_inline_duplicate_requested)
        widget.delete_requested.connect(self._on_inline_delete_requested)

        proxy = self._scene.addWidget(widget)
        proxy.setZValue(500)
        # Posiciona a caixa de texto exatamente sobre o bloco, ancorada à direita quando o campo é alinhado à direita
        if align == "right":
            pos_x = sr.right() + 6 - widget.width()
        else:
            pos_x = sr.left() - 2
        pos_x = min(pos_x, page_info.scene_rect.right() - widget.width() + 20)
        pos_x = max(page_info.scene_rect.left() - 10, pos_x)
        pos_y = sr.top() - 33
        proxy.setPos(pos_x, pos_y)

        self._inline_proxy = proxy
        self._inline_widget = widget
        self._inline_context = (page_index, old_rect, target_rect)
        widget.editor.setFocus()
        cursor = widget.editor.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        widget.editor.setTextCursor(cursor)
        self.ensureVisible(proxy.sceneBoundingRect().adjusted(-20, -20, 20, 20), 24, 24)
        return True

    def commit_inline_text_edit(self) -> None:
        if self._inline_widget is not None:
            self._inline_widget.commit()

    def cancel_inline_text_edit(self) -> None:
        if self._inline_target_preview is not None:
            try:
                self._scene.removeItem(self._inline_target_preview)
            except Exception:
                pass
            self._inline_target_preview = None
        if self._inline_widget is not None:
            try:
                self._inline_widget.btn_move.removeEventFilter(self._inline_widget)
                self._inline_widget.editor.removeEventFilter(self._inline_widget)
            except Exception:
                pass
        if self._inline_proxy is not None:
            try:
                self._scene.removeItem(self._inline_proxy)
            except Exception:
                pass
            self._inline_proxy.deleteLater()
        self._clear_snap_guides()
        self._inline_proxy = None
        self._inline_widget = None
        self._inline_context = None

    def _on_inline_duplicate_requested(self, payload: dict[str, Any]) -> None:
        ctx = self._inline_context
        self.cancel_inline_text_edit()
        if ctx is not None:
            page_index, _, target_rect = ctx
            self.text_block_duplicated.emit(page_index, target_rect, payload)

    def _on_inline_delete_requested(self) -> None:
        ctx = self._inline_context
        cell_rect = self._inline_widget._cell_rect if self._inline_widget is not None else None
        self.cancel_inline_text_edit()
        if ctx is not None and ctx[1] is not None:
            self.text_block_deleted.emit(ctx[0], ctx[1], cell_rect)

    def _clear_snap_guides(self) -> None:
        for item in self._snap_guide_items:
            try:
                self._scene.removeItem(item)
            except Exception:
                pass
        self._snap_guide_items.clear()

    def _snap_rect_to_peers(
        self,
        page_info: PageLayoutItem,
        cand_rect: tuple[float, float, float, float],
        exclude_rect: tuple[float, float, float, float] | None = None,
        tolerance_pt: float = 3.5,
    ) -> tuple[tuple[float, float, float, float], list[tuple[tuple[float, float], tuple[float, float]]]]:
        """Aplica imã magnético (snap) em X e Y contra outros campos/imagens da página e retorna linhas-guia."""
        x0, y0, x1, y1 = cand_rect
        w = x1 - x0
        h = y1 - y0
        cx = (x0 + x1) / 2.0
        cy = (y0 + y1) / 2.0

        peer_rects: list[tuple[float, float, float, float]] = []
        for blk in self._text_block_cache.get(page_info.page_index, []):
            if exclude_rect is not None and all(abs(a - b) < 0.5 for a, b in zip(blk.rect, exclude_rect)):
                continue
            peer_rects.append(blk.rect)
        for _, irec in self._image_rects_cache.get(page_info.page_index, []):
            if exclude_rect is not None and all(abs(a - b) < 0.5 for a, b in zip(irec, exclude_rect)):
                continue
            peer_rects.append(irec)

        best_dx: float | None = None
        best_x_dist = tolerance_pt + 0.01
        best_x_line: tuple[tuple[float, float], tuple[float, float]] | None = None

        best_dy: float | None = None
        best_y_dist = tolerance_pt + 0.01
        best_y_line: tuple[tuple[float, float], tuple[float, float]] | None = None

        for px0, py0, px1, py1 in peer_rects:
            pcx = (px0 + px1) / 2.0
            pcy = (py0 + py1) / 2.0
            # Snaps verticais (alinhamento em X: esquerda, direita, centro)
            for cur_x, target_x in ((x0, px0), (x1, px1), (cx, pcx)):
                d = abs(target_x - cur_x)
                if d < best_x_dist:
                    best_x_dist = d
                    best_dx = target_x - cur_x
                    ly0 = max(0.0, min(y0, py0) - 10.0)
                    ly1 = min(page_info.pdf_height, max(y1, py1) + 10.0)
                    best_x_line = ((target_x, ly0), (target_x, ly1))
            # Snaps horizontais (alinhamento em Y: topo, base, centro)
            for cur_y, target_y in ((y0, py0), (y1, py1), (cy, pcy)):
                d = abs(target_y - cur_y)
                if d < best_y_dist:
                    best_y_dist = d
                    best_dy = target_y - cur_y
                    lx0 = max(0.0, min(x0, px0) - 10.0)
                    lx1 = min(page_info.pdf_width, max(x1, px1) + 10.0)
                    best_y_line = ((lx0, target_y), (lx1, target_y))

        guides: list[tuple[tuple[float, float], tuple[float, float]]] = []
        if best_dx is not None:
            x0 = max(2.0, min(page_info.pdf_width - w - 2.0, x0 + best_dx))
            if best_x_line is not None:
                guides.append(best_x_line)
        if best_dy is not None:
            y0 = max(2.0, min(page_info.pdf_height - h - 2.0, y0 + best_dy))
            if best_y_line is not None:
                guides.append(best_y_line)
        return ((round(x0, 2), round(y0, 2), round(x0 + w, 2), round(y0 + h, 2)), guides)

    def _show_snap_guides(
        self,
        page_info: PageLayoutItem,
        guides: list[tuple[tuple[float, float], tuple[float, float]]],
    ) -> None:
        self._clear_snap_guides()
        if not guides:
            return
        pen = QPen(QColor("#EA580C"), 1.2, Qt.PenStyle.DashLine)
        for (ax, ay), (bx, by) in guides:
            p0 = QPointF(page_info.scene_rect.left() + ax * page_info.scale, page_info.scene_rect.top() + ay * page_info.scale)
            p1 = QPointF(page_info.scene_rect.left() + bx * page_info.scale, page_info.scene_rect.top() + by * page_info.scale)
            ln = QGraphicsLineItem(p0.x(), p0.y(), p1.x(), p1.y())
            ln.setPen(pen)
            ln.setZValue(484)
            self._scene.addItem(ln)
            self._snap_guide_items.append(ln)

    def _on_inline_editor_dragged(self, dx_view: float, dy_view: float) -> None:
        """Reposiciona livremente o editor inline e atualiza o retângulo destino em coordenadas PDF."""
        if self._inline_proxy is None or self._inline_context is None:
            return
        page_index, old_rect, target_rect = self._inline_context
        page_info = next((p for p in self._page_layouts if p.page_index == page_index), None)
        if page_info is None:
            return
        sc = max(0.001, page_info.scale)
        tx0, ty0, tx1, ty1 = target_rect
        w = tx1 - tx0
        h = ty1 - ty0
        nx0 = max(2.0, min(page_info.pdf_width - w - 2.0, tx0 + dx_view / sc))
        ny0 = max(2.0, min(page_info.pdf_height - h - 2.0, ty0 + dy_view / sc))
        cand_target = (nx0, ny0, nx0 + w, ny0 + h)
        # Snap suave apenas ao arrastar com mouse (deltas > 1.2pt) para não interferir no nudge de 1pt via Alt+Setas
        if abs(dx_view / sc) > 1.2 or abs(dy_view / sc) > 1.2:
            snapped, guides = self._snap_rect_to_peers(page_info, cand_target, exclude_rect=old_rect, tolerance_pt=2.5)
            new_target = snapped
            self._show_snap_guides(page_info, guides)
        else:
            new_target = cand_target
            self._clear_snap_guides()
        actual_dx_pdf = new_target[0] - tx0
        actual_dy_pdf = new_target[1] - ty0
        self._inline_context = (page_index, old_rect, new_target)
        cur_pos = self._inline_proxy.pos()
        self._inline_proxy.setPos(cur_pos.x() + actual_dx_pdf * sc, cur_pos.y() + actual_dy_pdf * sc)

        # Mostra contorno laranja de destino exato do bloco na página
        sr = self._pdf_rect_to_scene(page_info, new_target)
        if self._inline_target_preview is None:
            self._inline_target_preview = QGraphicsRectItem(sr)
            self._inline_target_preview.setPen(QPen(QColor("#EA580C"), 1.6, Qt.PenStyle.DashLine))
            self._inline_target_preview.setBrush(QBrush(QColor(234, 88, 12, 24)))
            self._inline_target_preview.setZValue(490)
            self._scene.addItem(self._inline_target_preview)
        else:
            self._inline_target_preview.setRect(sr)

    def has_active_block_move(self) -> bool:
        return self._pending_block_press is not None or self._moving_block_active or self._image_drag_state is not None

    def cancel_block_move(self) -> None:
        self._clear_block_move_preview()
        self._clear_image_drag_preview()
        self._clear_image_selection()
        if self.active_tool == "edit_text":
            self.viewport().setCursor(Qt.CursorShape.IBeamCursor)

    def _clear_block_move_preview(self) -> None:
        for attr in ("_move_origin_rect", "_move_ghost_rect", "_move_ghost_label"):
            item = getattr(self, attr, None)
            if item is not None:
                try:
                    self._scene.removeItem(item)
                except Exception:
                    pass
                setattr(self, attr, None)
        self._clear_snap_guides()
        self._pending_block_press = None
        self._moving_block_active = False
        self._move_current_pdf_rect = None

    def _clear_image_selection(self) -> None:
        for item in self._image_sel_items:
            try:
                self._scene.removeItem(item)
            except Exception:
                pass
        self._image_sel_items.clear()
        self._selected_image = None

    def _clear_image_drag_preview(self) -> None:
        if self._image_ghost_rect is not None:
            try:
                self._scene.removeItem(self._image_ghost_rect)
            except Exception:
                pass
            self._image_ghost_rect = None
        self._clear_snap_guides()
        self._image_drag_state = None
        self._image_current_pdf_rect = None

    def _select_image_overlay(
        self,
        page_info: PageLayoutItem,
        xref: int,
        pdf_rect: tuple[float, float, float, float],
    ) -> None:
        self._clear_image_selection()
        self._selected_image = (page_info.page_index, xref, pdf_rect)
        sr = self._pdf_rect_to_scene(page_info, pdf_rect)
        frame = QGraphicsRectItem(sr)
        frame.setPen(QPen(QColor("#10B981"), 2.0, Qt.PenStyle.SolidLine))
        frame.setBrush(QBrush(QColor(16, 185, 129, 26)))
        frame.setZValue(470)
        self._scene.addItem(frame)
        self._image_sel_items.append(frame)

        hs = 8.0
        for cx, cy in (
            (sr.left(), sr.top()),
            (sr.right(), sr.top()),
            (sr.left(), sr.bottom()),
            (sr.right(), sr.bottom()),
        ):
            h_item = QGraphicsRectItem(QRectF(cx - hs / 2, cy - hs / 2, hs, hs))
            h_item.setPen(QPen(QColor("#065F46"), 1.2))
            h_item.setBrush(QBrush(QColor("#FFFFFF")))
            h_item.setZValue(475)
            self._scene.addItem(h_item)
            self._image_sel_items.append(h_item)

    def _hit_test_image_handle(
        self,
        page_info: PageLayoutItem,
        pdf_rect: tuple[float, float, float, float],
        scene_pt: QPointF,
    ) -> str | None:
        sr = self._pdf_rect_to_scene(page_info, pdf_rect)
        tol = 7.0
        corners = (
            ("tl", sr.left(), sr.top()),
            ("tr", sr.right(), sr.top()),
            ("bl", sr.left(), sr.bottom()),
            ("br", sr.right(), sr.bottom()),
        )
        for name, cx, cy in corners:
            if abs(scene_pt.x() - cx) <= tol and abs(scene_pt.y() - cy) <= tol:
                return name
        return None

    def _hit_test_image(
        self,
        page_info: PageLayoutItem,
        pdf_pt: tuple[float, float],
    ) -> tuple[int, tuple[float, float, float, float]] | None:
        imgs = self._image_rects_cache.get(page_info.page_index, [])
        if not imgs:
            return None
        px, py = pdf_pt
        hits = [
            (xref, r) for xref, r in imgs
            if r[0] - 2.0 <= px <= r[2] + 2.0 and r[1] - 2.0 <= py <= r[3] + 2.0
        ]
        if not hits:
            return None
        return min(hits, key=lambda it: (it[1][2] - it[1][0]) * (it[1][3] - it[1][1]))

    def _on_inline_committed(self, payload: dict[str, Any]) -> None:
        ctx = self._inline_context
        self.cancel_inline_text_edit()
        if ctx is not None:
            page_index, old_rect, target_rect = ctx
            self.inline_text_committed.emit(page_index, old_rect, target_rect, payload)

    def set_theme_backdrop(self, theme_name: str) -> None:
        self.setBackgroundBrush(QBrush(QColor("#0B1120" if theme_name == "dark" else "#F5F2EE")))

    def set_session(self, session: PDFDocumentSession | None, reset_page: bool = True) -> None:
        self.cancel_inline_text_edit()
        self.session = session
        if reset_page:
            self.current_page = 0
        self.search_matches = []
        self.active_match_index = -1
        self.render_document()

    def set_tool(self, tool_id: str) -> None:
        if self.has_active_inline_editor() and tool_id != self.active_tool:
            self.commit_inline_text_edit()
        self._clear_block_move_preview()
        self.active_tool = tool_id
        if tool_id == "hand":
            self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            if tool_id in ("select", "edit_text"):
                self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
            elif tool_id in self.POINT_TOOLS:
                self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        if self.session is not None:
            self.render_document(preserve_scroll=True)

    def set_zoom(self, new_zoom: float) -> None:
        if self.has_active_inline_editor():
            self.commit_inline_text_edit()
        clamped = max(0.25, min(4.0, round(new_zoom, 2)))
        if abs(clamped - self.zoom) < 0.01:
            return
        self.zoom = clamped
        self.render_document(preserve_scroll=True)
        self.zoom_changed.emit(int(round(self.zoom * 100)))

    def fit_width(self) -> None:
        if not self.session or self.session.page_count == 0:
            return
        rect = self.session.doc[min(self.current_page, self.session.page_count - 1)].rect
        avail_w = max(240, self.viewport().width() - 48)
        base_w = rect.width * (96.0 / 72.0)
        if self.layout_mode in ("facing", "facing_continuous") and self.session.page_count > 1:
            base_w = base_w * 2 + 18
        self.set_zoom(avail_w / max(1.0, base_w))

    def fit_page(self) -> None:
        if not self.session or self.session.page_count == 0:
            return
        rect = self.session.doc[min(self.current_page, self.session.page_count - 1)].rect
        avail_w = max(240, self.viewport().width() - 48)
        avail_h = max(240, self.viewport().height() - 48)
        zx = avail_w / max(1.0, rect.width * (96.0 / 72.0))
        zy = avail_h / max(1.0, rect.height * (96.0 / 72.0))
        self.set_zoom(min(zx, zy))

    def cycle_layout_mode(self) -> str:
        order = ["single_continuous", "single", "facing_continuous", "facing"]
        nxt = order[(order.index(self.layout_mode) + 1) % len(order)] if self.layout_mode in order else "single_continuous"
        self.layout_mode = nxt
        self.render_document()
        return nxt

    def go_to_page(self, page_index: int) -> None:
        if not self.session or self.session.page_count == 0:
            return
        if self.has_active_inline_editor():
            self.commit_inline_text_edit()
        target = max(0, min(self.session.page_count - 1, page_index))
        self.current_page = target
        visible_indices = {it.page_index for it in self._page_layouts}
        if self.layout_mode in ("single", "facing") or target not in visible_indices:
            self.render_document()
        for item in self._page_layouts:
            if item.page_index == target:
                self.ensureVisible(item.scene_rect, 20, 20)
                self.verticalScrollBar().setValue(int(max(0, item.scene_rect.top() - 16)))
                break
        self.page_changed.emit(self.current_page)

    def set_search_matches(self, matches: list[SearchMatch], active_idx: int = 0) -> None:
        self.search_matches = matches
        self.active_match_index = active_idx if matches else -1
        if matches and 0 <= active_idx < len(matches):
            self.current_page = matches[active_idx].page_index
        self.render_document(preserve_scroll=False)
        if matches and 0 <= active_idx < len(matches):
            self.go_to_page(matches[active_idx].page_index)

    # ------------------------------------------------------------------
    # Renderização principal do documento no QGraphicsScene
    # ------------------------------------------------------------------
    def render_document(self, preserve_scroll: bool = False) -> None:
        v_scroll = self.verticalScrollBar().value() if preserve_scroll else 0
        h_scroll = self.horizontalScrollBar().value() if preserve_scroll else 0

        self.cancel_inline_text_edit()
        self._clear_block_move_preview()
        self._clear_image_drag_preview()
        self._clear_image_selection()
        self._scene.clear()
        self._page_layouts.clear()
        self._text_block_cache.clear()
        self._image_rects_cache.clear()
        self._form_field_cache.clear()
        self._rubber_item = None
        self._ink_item = None

        if not self.session or self.session.page_count == 0:
            return

        total = self.session.page_count
        self.current_page = max(0, min(total - 1, self.current_page))

        if self.layout_mode == "single":
            pages_to_render = [self.current_page]
        elif self.layout_mode == "facing":
            pair_start = (self.current_page // 2) * 2
            pages_to_render = [p for p in (pair_start, pair_start + 1) if p < total]
        else:
            # Janela deslizante rápida para PDFs extensos (>40 páginas), garantindo edição instantânea!
            if total <= 40:
                pages_to_render = list(range(total))
            else:
                start = max(0, self.current_page - 5)
                end = min(total, self.current_page + 8)
                pages_to_render = list(range(start, end))

        gap_y = 20.0
        gap_x = 18.0
        y_cursor = 18.0
        facing = self.layout_mode in ("facing", "facing_continuous")

        rendered_items = [
            self.session.render_page(
                pno,
                zoom=self.zoom,
                dpi=96,
                invert_night=self.night_reading,
                show_annots=self.show_annots,
            )
            for pno in pages_to_render
        ]

        idx = 0
        while idx < len(rendered_items):
            row = rendered_items[idx : idx + 2] if facing else [rendered_items[idx]]
            row_w = sum(r.width for r in row) + gap_x * (len(row) - 1)
            row_h = max(r.height for r in row)
            x_cursor = -row_w / 2.0

            for r in row:
                qimg = QImage(r.samples, r.width, r.height, r.stride, QImage.Format.Format_RGB888).copy()
                pm = QPixmap.fromImage(qimg)
                page_rect = QRectF(x_cursor, y_cursor, r.width, r.height)

                shadow = QGraphicsRectItem(page_rect.adjusted(4, 5, 4, 5))
                shadow.setBrush(QBrush(QColor(15, 23, 42, 42)))
                shadow.setPen(QPen(Qt.PenStyle.NoPen))
                self._scene.addItem(shadow)

                pix_item = QGraphicsPixmapItem(pm)
                pix_item.setPos(x_cursor, y_cursor)
                self._scene.addItem(pix_item)

                border = QGraphicsRectItem(page_rect)
                border.setPen(QPen(QColor(148, 163, 184, 150), 1))
                border.setBrush(QBrush(Qt.BrushStyle.NoBrush))
                self._scene.addItem(border)

                layout_info = PageLayoutItem(
                    page_index=r.page_index,
                    scene_rect=page_rect,
                    scale=r.scale,
                    pdf_width=r.pdf_width,
                    pdf_height=r.pdf_height,
                )
                self._page_layouts.append(layout_info)
                self._draw_page_overlays(layout_info)

                x_cursor += r.width + gap_x

            y_cursor += row_h + gap_y
            idx += len(row)

        bounds = self._scene.itemsBoundingRect().adjusted(-40, -24, 40, 40)
        self._scene.setSceneRect(bounds)

        if preserve_scroll:
            self.verticalScrollBar().setValue(v_scroll)
            self.horizontalScrollBar().setValue(h_scroll)

    def _draw_page_overlays(self, info: PageLayoutItem) -> None:
        if not self.session:
            return
        pno = info.page_index

        for m_idx, match in enumerate(self.search_matches):
            if match.page_index != pno:
                continue
            r = self._pdf_rect_to_scene(info, match.rect)
            is_active = m_idx == self.active_match_index
            hl = QGraphicsRectItem(r)
            hl.setBrush(QBrush(QColor(249, 115, 22, 125) if is_active else QColor(250, 204, 21, 105)))
            hl.setPen(QPen(QColor(234, 88, 12) if is_active else QColor(202, 138, 4), 1.5))
            self._scene.addItem(hl)

        if self.active_tool == "edit_text":
            blocks = edit_engine.get_text_blocks(self.session, pno, mode="paragraph")
            self._text_block_cache[pno] = blocks
            pen = QPen(QColor(37, 99, 235, 165), 1.0, Qt.PenStyle.DashLine)
            for blk in blocks:
                sr = self._pdf_rect_to_scene(info, blk.rect)
                box = QGraphicsRectItem(sr)
                box.setPen(pen)
                box.setBrush(QBrush(QColor(37, 99, 235, 14)))
                self._scene.addItem(box)

            # Destaca imagens/assinaturas editáveis (ignora fundos escaneados que cobrem a página inteira)
            img_entries: list[tuple[int, tuple[float, float, float, float]]] = []
            page_area = max(1.0, info.pdf_width * info.pdf_height)
            img_pen = QPen(QColor(16, 185, 129, 170), 1.0, Qt.PenStyle.DashLine)
            for img_info in edit_engine.list_page_images(self.session, pno):
                for r in img_info.rects:
                    rw, rh = r[2] - r[0], r[3] - r[1]
                    if rw < 6.0 or rh < 6.0:
                        continue
                    if (rw * rh) / page_area >= 0.85:
                        continue
                    img_entries.append((img_info.xref, r))
                    sr = self._pdf_rect_to_scene(info, r)
                    ibox = QGraphicsRectItem(sr)
                    ibox.setPen(img_pen)
                    ibox.setBrush(QBrush(QColor(16, 185, 129, 12)))
                    self._scene.addItem(ibox)
            self._image_rects_cache[pno] = img_entries

        if self.active_tool == "form_fill" or self.active_tool.startswith("form_"):
            fields = form_engine.list_form_fields(self.session, pno)
            self._form_field_cache[pno] = fields
            pen = QPen(QColor(16, 185, 129, 210), 1.4)
            for fld in fields:
                sr = self._pdf_rect_to_scene(info, fld.rect)
                box = QGraphicsRectItem(sr)
                box.setPen(pen)
                box.setBrush(QBrush(QColor(16, 185, 129, 32)))
                self._scene.addItem(box)

    # ------------------------------------------------------------------
    # Conversão de coordenadas Scene <-> PDF
    # ------------------------------------------------------------------
    def _find_page_at_scene(self, pt: QPointF) -> PageLayoutItem | None:
        for info in self._page_layouts:
            if info.scene_rect.contains(pt):
                return info
        return None

    @staticmethod
    def _scene_to_pdf(info: PageLayoutItem, pt: QPointF) -> tuple[float, float]:
        x = (pt.x() - info.scene_rect.left()) / max(0.001, info.scale)
        y = (pt.y() - info.scene_rect.top()) / max(0.001, info.scale)
        x = max(0.0, min(info.pdf_width, x))
        y = max(0.0, min(info.pdf_height, y))
        return (x, y)

    @staticmethod
    def _pdf_rect_to_scene(info: PageLayoutItem, rect: tuple[float, float, float, float]) -> QRectF:
        x0, y0, x1, y1 = rect
        return QRectF(
            info.scene_rect.left() + x0 * info.scale,
            info.scene_rect.top() + y0 * info.scale,
            max(2.0, (x1 - x0) * info.scale),
            max(2.0, (y1 - y0) * info.scale),
        )

    # ------------------------------------------------------------------
    # Eventos de Mouse e Roda (Zoom / Pan / Edição Inline / Desenho)
    # ------------------------------------------------------------------
    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            factor = 1.12 if delta > 0 else 0.89
            self.set_zoom(self.zoom * factor)
            event.accept()
            return
        super().wheelEvent(event)

    def _on_scroll_changed(self) -> None:
        if not self._page_layouts or self.layout_mode in ("single", "facing"):
            return
        center_scene = self.mapToScene(self.viewport().rect().center())
        best = min(self._page_layouts, key=lambda it: abs(it.scene_rect.center().y() - center_scene.y()))
        if best.page_index != self.current_page:
            self.current_page = best.page_index
            self.page_changed.emit(self.current_page)

    def _hit_test_text_block(
        self,
        page_info: PageLayoutItem,
        pdf_pt: tuple[float, float],
    ) -> edit_engine.EditableTextBlock | None:
        """Retorna o bloco de texto clicado/apontado com prioridade exata -> célula -> tolerância curta."""
        blocks = self._text_block_cache.get(page_info.page_index, [])
        if not blocks:
            return None
        px, py = pdf_pt
        exact_hits = [
            blk for blk in blocks
            if blk.rect[0] <= px <= blk.rect[2] and blk.rect[1] <= py <= blk.rect[3]
        ]
        if exact_hits:
            return min(exact_hits, key=lambda b: (b.rect[2] - b.rect[0]) * (b.rect[3] - b.rect[1]))

        cell_hits = [
            blk for blk in blocks
            if blk.cell_rect is not None
            and blk.cell_rect[0] <= px <= blk.cell_rect[2]
            and blk.cell_rect[1] <= py <= blk.cell_rect[3]
        ]
        if cell_hits:
            def _dist_to_rect(b: edit_engine.EditableTextBlock) -> float:
                x0, y0, x1, y1 = b.rect
                dx = max(x0 - px, 0.0, px - x1)
                dy = max(y0 - py, 0.0, py - y1)
                return dx * dx + dy * dy

            best = min(cell_hits, key=_dist_to_rect)
            if len(cell_hits) == 1 or (best.rect[1] - 3.0 <= py <= best.rect[3] + 3.0):
                return best

        near_best = None
        near_d2 = 2.5 * 2.5
        for blk in blocks:
            x0, y0, x1, y1 = blk.rect
            dx = max(x0 - px, 0.0, px - x1)
            dy = max(y0 - py, 0.0, py - y1)
            d2 = dx * dx + dy * dy
            if d2 <= near_d2:
                near_d2 = d2
                near_best = blk
        return near_best

    def _is_near_block_border(
        self,
        page_info: PageLayoutItem,
        blk: edit_engine.EditableTextBlock,
        scene_pt: QPointF,
    ) -> bool:
        sr = self._pdf_rect_to_scene(page_info, blk.rect)
        if not sr.adjusted(-5, -5, 5, 5).contains(scene_pt):
            return False
        inner = sr.adjusted(4, 4, -4, -4)
        return inner.width() <= 0 or inner.height() <= 0 or not inner.contains(scene_pt)

    def _update_block_move_ghost(
        self,
        page_info: PageLayoutItem,
        blk: edit_engine.EditableTextBlock,
        new_pdf_rect: tuple[float, float, float, float],
    ) -> None:
        orig_sr = self._pdf_rect_to_scene(page_info, blk.rect)
        new_sr = self._pdf_rect_to_scene(page_info, new_pdf_rect)

        if self._move_origin_rect is None:
            self._move_origin_rect = QGraphicsRectItem(orig_sr)
            self._move_origin_rect.setPen(QPen(QColor(100, 116, 139, 170), 1.0, Qt.PenStyle.DotLine))
            self._move_origin_rect.setBrush(QBrush(QColor(148, 163, 184, 30)))
            self._move_origin_rect.setZValue(480)
            self._scene.addItem(self._move_origin_rect)

        if self._move_ghost_rect is None:
            self._move_ghost_rect = QGraphicsRectItem(new_sr)
            self._move_ghost_rect.setPen(QPen(QColor("#EA580C"), 1.8, Qt.PenStyle.SolidLine))
            self._move_ghost_rect.setBrush(QBrush(QColor(255, 247, 237, 215)))
            self._move_ghost_rect.setZValue(485)
            self._scene.addItem(self._move_ghost_rect)
        else:
            self._move_ghost_rect.setRect(new_sr)

        if self._move_ghost_label is None:
            preview_txt = blk.text.replace("\n", " ")
            if len(preview_txt) > 90:
                preview_txt = preview_txt[:87] + "..."
            lbl = QGraphicsSimpleTextItem(preview_txt)
            f = QFont(blk.font_name)
            f.setPixelSize(max(8, int(round(blk.font_size * page_info.scale))))
            f.setBold(blk.bold)
            f.setItalic(blk.italic)
            lbl.setFont(f)
            r, g, b = blk.color_rgb
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            txt_col = QColor("#1E293B") if lum > 0.8 else QColor(int(r * 255), int(g * 255), int(b * 255))
            lbl.setBrush(QBrush(txt_col))
            lbl.setZValue(486)
            self._scene.addItem(lbl)
            self._move_ghost_label = lbl
        self._move_ghost_label.setPos(new_sr.left() + 1, new_sr.top() - 1)

    def mousePressEvent(self, event) -> None:
        scene_pt = self.mapToScene(event.position().toPoint())

        # Se o editor inline estiver aberto:
        # - clique dentro dele deixa o QPlainTextEdit / toolbar receber o evento normalmente!
        # - clique fora dele aplica (commita) a edição atual suavemente!
        if self.has_active_inline_editor() and self._inline_proxy is not None:
            if self._inline_proxy.sceneBoundingRect().contains(scene_pt):
                super().mousePressEvent(event)
                return
            self.commit_inline_text_edit()
            return

        if event.button() != Qt.MouseButton.LeftButton or self.active_tool == "hand" or not self.session:
            super().mousePressEvent(event)
            return

        page_info = self._find_page_at_scene(scene_pt)
        if page_info is None:
            super().mousePressEvent(event)
            return

        self.current_page = page_info.page_index
        self.page_changed.emit(self.current_page)
        pdf_pt = self._scene_to_pdf(page_info, scene_pt)

        if self.active_tool == "edit_text":
            self._clear_block_move_preview()
            self._clear_image_drag_preview()

            # 1) Se há imagem selecionada e o usuário clicou numa alça de canto -> redimensiona
            if self._selected_image is not None and self._selected_image[0] == page_info.page_index:
                _, sel_xref, sel_rect = self._selected_image
                corner = self._hit_test_image_handle(page_info, sel_rect, scene_pt)
                if corner is not None:
                    self._image_drag_state = (page_info, sel_xref, sel_rect, corner, scene_pt)
                    return

            # 2) Clique em bloco de texto (prioridade sobre imagem de fundo)
            hit = self._hit_test_text_block(page_info, pdf_pt)
            if hit is not None:
                self._clear_image_selection()
                # Aguarda soltar (clique rápido = edita texto) ou arrastar >=5px (move bloco livremente!)
                self._pending_block_press = (page_info, hit, scene_pt, event.position())
                return

            # 3) Clique em imagem/assinatura -> seleciona e permite arrastar ou redimensionar pelos cantos
            img_hit = self._hit_test_image(page_info, pdf_pt)
            if img_hit is not None:
                xref, irec = img_hit
                self._select_image_overlay(page_info, xref, irec)
                self._image_drag_state = (page_info, xref, irec, "move", scene_pt)
                return

            # 4) Clique em espaço/quadro vazio -> limpa seleção e abre inserção de texto herdando fonte do PDF
            self._clear_image_selection()
            self.point_clicked.emit(page_info.page_index, pdf_pt)
            return

        if self.active_tool == "form_fill":
            fields = self._form_field_cache.get(page_info.page_index, [])
            for fld in fields:
                x0, y0, x1, y1 = fld.rect
                if x0 - 3 <= pdf_pt[0] <= x1 + 3 and y0 - 3 <= pdf_pt[1] <= y1 + 3:
                    self.form_field_clicked.emit(page_info.page_index, fld)
                    return
            return

        if self.active_tool in ("note", "attachment_annot", "eraser"):
            self.point_clicked.emit(page_info.page_index, pdf_pt)
            return

        if self.active_tool == "pencil":
            self._dragging = True
            self._drag_page = page_info.page_index
            self._ink_points_pdf = [pdf_pt]
            path = QPainterPath(scene_pt)
            self._ink_item = QGraphicsPathItem(path)
            self._ink_item.setPen(QPen(QColor("#2563EB"), 2.2))
            self._scene.addItem(self._ink_item)
            return

        if self.active_tool in self.REGION_TOOLS or self.active_tool in self.LINE_TOOLS:
            self._dragging = True
            self._drag_page = page_info.page_index
            self._drag_start_scene = scene_pt
            self._rubber_item = QGraphicsRectItem(QRectF(scene_pt, scene_pt))
            col = QColor("#DC2626") if self.active_tool == "redact_mark" else QColor("#2563EB")
            self._rubber_item.setPen(QPen(col, 1.8, Qt.PenStyle.DashLine))
            fill = QColor(col)
            fill.setAlpha(38)
            self._rubber_item.setBrush(QBrush(fill))
            self._scene.addItem(self._rubber_item)
            return

        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if (
            self.active_tool == "edit_text"
            and not self.has_active_inline_editor()
            and self._selected_image is not None
            and event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)
        ):
            pno, xref, _ = self._selected_image
            self._clear_image_selection()
            self.image_deleted.emit(pno, xref)
            event.accept()
            return
        super().keyPressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        scene_pt = self.mapToScene(event.position().toPoint())

        # Arraste ou redimensionamento de imagem/assinatura
        if self._image_drag_state is not None and self.session:
            page_info, xref, orig_rect, mode, start_scene = self._image_drag_state
            sc = max(0.001, page_info.scale)
            dx_pdf = (scene_pt.x() - start_scene.x()) / sc
            dy_pdf = (scene_pt.y() - start_scene.y()) / sc
            ox0, oy0, ox1, oy1 = orig_rect
            ow, oh = max(8.0, ox1 - ox0), max(8.0, oy1 - oy0)

            if mode == "move":
                if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    if abs(dx_pdf) >= abs(dy_pdf):
                        dy_pdf = 0.0
                    else:
                        dx_pdf = 0.0
                nx0 = max(2.0, min(page_info.pdf_width - ow - 2.0, ox0 + dx_pdf))
                ny0 = max(2.0, min(page_info.pdf_height - oh - 2.0, oy0 + dy_pdf))
                cand = (round(nx0, 2), round(ny0, 2), round(nx0 + ow, 2), round(ny0 + oh, 2))
                if not (event.modifiers() & Qt.KeyboardModifier.AltModifier):
                    cand, guides = self._snap_rect_to_peers(page_info, cand, exclude_rect=orig_rect)
                    self._show_snap_guides(page_info, guides)
                else:
                    self._clear_snap_guides()
                new_rect = cand
                self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            else:
                nx0, ny0, nx1, ny1 = ox0, oy0, ox1, oy1
                if "l" in mode:
                    nx0 = min(ox1 - 12.0, max(2.0, ox0 + dx_pdf))
                if "r" in mode:
                    nx1 = max(ox0 + 12.0, min(page_info.pdf_width - 2.0, ox1 + dx_pdf))
                if "t" in mode:
                    ny0 = min(oy1 - 12.0, max(2.0, oy0 + dy_pdf))
                if "b" in mode:
                    ny1 = max(oy0 + 12.0, min(page_info.pdf_height - 2.0, oy1 + dy_pdf))
                # Mantém proporção por padrão; Shift libera esticamento livre
                if not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                    aspect = ow / oh
                    nw = max(12.0, nx1 - nx0)
                    nh = max(12.0, nw / aspect)
                    if "t" in mode:
                        ny0 = max(2.0, ny1 - nh)
                    else:
                        ny1 = min(page_info.pdf_height - 2.0, ny0 + nh)
                new_rect = (round(nx0, 2), round(ny0, 2), round(nx1, 2), round(ny1, 2))

            self._image_current_pdf_rect = new_rect
            sr = self._pdf_rect_to_scene(page_info, new_rect)
            if self._image_ghost_rect is None:
                self._image_ghost_rect = QGraphicsRectItem(sr)
                self._image_ghost_rect.setPen(QPen(QColor("#EA580C"), 1.8, Qt.PenStyle.DashLine))
                self._image_ghost_rect.setBrush(QBrush(QColor(234, 88, 12, 30)))
                self._image_ghost_rect.setZValue(485)
                self._scene.addItem(self._image_ghost_rect)
            else:
                self._image_ghost_rect.setRect(sr)
            return

        # Movimentação livre de um bloco de texto (quadrado azul) ao arrastar >= 5px + guias magnéticas
        if self._pending_block_press is not None and self.session:
            page_info, blk, start_scene, start_view = self._pending_block_press
            dx_v = event.position().x() - start_view.x()
            dy_v = event.position().y() - start_view.y()
            if not self._moving_block_active and math.hypot(dx_v, dy_v) >= 5.0:
                self._moving_block_active = True
                self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._moving_block_active:
                dx_scene = scene_pt.x() - start_scene.x()
                dy_scene = scene_pt.y() - start_scene.y()
                # Shift trava no eixo horizontal ou vertical para alinhamentos retos opcionais
                if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    if abs(dx_scene) >= abs(dy_scene):
                        dy_scene = 0.0
                    else:
                        dx_scene = 0.0
                sc = max(0.001, page_info.scale)
                bx0, by0, bx1, by1 = blk.rect
                bw = bx1 - bx0
                bh = by1 - by0
                nx0 = max(2.0, min(page_info.pdf_width - bw - 2.0, bx0 + dx_scene / sc))
                ny0 = max(2.0, min(page_info.pdf_height - bh - 2.0, by0 + dy_scene / sc))
                cand_rect = (round(nx0, 2), round(ny0, 2), round(nx0 + bw, 2), round(ny0 + bh, 2))
                # Guias magnéticas de alinhamento (segurar Alt desativa o ímã temporariamente)
                if not (event.modifiers() & Qt.KeyboardModifier.AltModifier):
                    new_pdf_rect, guides = self._snap_rect_to_peers(page_info, cand_rect, exclude_rect=blk.rect)
                    self._show_snap_guides(page_info, guides)
                else:
                    new_pdf_rect = cand_rect
                    self._clear_snap_guides()
                self._move_current_pdf_rect = new_pdf_rect
                self._update_block_move_ghost(page_info, blk, new_pdf_rect)
            return

        # Dica visual de cursor ao passar o mouse sobre quadrados azuis ou imagens no modo Editar Texto
        if not self._dragging and self.active_tool == "edit_text" and self.session and not self.has_active_inline_editor():
            page_info = self._find_page_at_scene(scene_pt)
            if page_info is not None:
                if self._selected_image is not None and self._selected_image[0] == page_info.page_index:
                    corner = self._hit_test_image_handle(page_info, self._selected_image[2], scene_pt)
                    if corner in ("tl", "br"):
                        self.viewport().setCursor(Qt.CursorShape.SizeFDiagCursor)
                        super().mouseMoveEvent(event)
                        return
                    if corner in ("tr", "bl"):
                        self.viewport().setCursor(Qt.CursorShape.SizeBDiagCursor)
                        super().mouseMoveEvent(event)
                        return
                pdf_pt = self._scene_to_pdf(page_info, scene_pt)
                hit = self._hit_test_text_block(page_info, pdf_pt)
                if hit is not None:
                    if self._is_near_block_border(page_info, hit, scene_pt):
                        self.viewport().setCursor(Qt.CursorShape.SizeAllCursor)
                    else:
                        self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
                elif self._hit_test_image(page_info, pdf_pt) is not None:
                    self.viewport().setCursor(Qt.CursorShape.SizeAllCursor)
                else:
                    self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
            super().mouseMoveEvent(event)
            return

        if not self._dragging or not self.session:
            super().mouseMoveEvent(event)
            return
        page_info = next((p for p in self._page_layouts if p.page_index == self._drag_page), None)
        if page_info is None:
            return

        if self.active_tool == "pencil" and self._ink_item is not None:
            path = self._ink_item.path()
            path.lineTo(scene_pt)
            self._ink_item.setPath(path)
            self._ink_points_pdf.append(self._scene_to_pdf(page_info, scene_pt))
            return

        if self._rubber_item is not None and self._drag_start_scene is not None:
            rect = QRectF(self._drag_start_scene, scene_pt).normalized()
            self._rubber_item.setRect(rect)

    def mouseReleaseEvent(self, event) -> None:
        if self._image_drag_state is not None and self.session:
            page_info, xref, orig_rect, _, _ = self._image_drag_state
            new_rect = self._image_current_pdf_rect
            self._clear_image_drag_preview()
            self.viewport().setCursor(Qt.CursorShape.SizeAllCursor)
            if new_rect is not None and any(abs(a - b) >= 1.5 for a, b in zip(new_rect, orig_rect)):
                self._clear_image_selection()
                self.image_moved_or_resized.emit(page_info.page_index, xref, orig_rect, new_rect)
            return

        if self._pending_block_press is not None and self.session:
            page_info, blk, _, _ = self._pending_block_press
            was_moving = self._moving_block_active
            new_pdf_rect = self._move_current_pdf_rect
            self._clear_block_move_preview()
            self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
            if was_moving and new_pdf_rect is not None:
                if abs(new_pdf_rect[0] - blk.rect[0]) >= 1.0 or abs(new_pdf_rect[1] - blk.rect[1]) >= 1.0:
                    self.text_block_moved.emit(page_info.page_index, blk, new_pdf_rect)
            else:
                self.text_block_clicked.emit(page_info.page_index, blk)
            return

        if not self._dragging or not self.session:
            super().mouseReleaseEvent(event)
            return
        self._dragging = False
        scene_pt = self.mapToScene(event.position().toPoint())
        page_info = next((p for p in self._page_layouts if p.page_index == self._drag_page), None)

        if self._rubber_item is not None:
            self._scene.removeItem(self._rubber_item)
            self._rubber_item = None

        if self.active_tool == "pencil":
            if self._ink_item is not None:
                self._scene.removeItem(self._ink_item)
                self._ink_item = None
            pts = list(self._ink_points_pdf)
            self._ink_points_pdf.clear()
            if page_info is not None and len(pts) >= 2:
                self.ink_finished.emit(page_info.page_index, pts)
            return

        if page_info is None or self._drag_start_scene is None:
            return

        p0 = self._scene_to_pdf(page_info, self._drag_start_scene)
        p1 = self._scene_to_pdf(page_info, scene_pt)
        self._drag_start_scene = None

        if self.active_tool in self.LINE_TOOLS:
            if abs(p1[0] - p0[0]) > 2 or abs(p1[1] - p0[1]) > 2:
                self.line_drawn.emit(page_info.page_index, p0, p1)
            return

        x0, x1 = min(p0[0], p1[0]), max(p0[0], p1[0])
        y0, y1 = min(p0[1], p1[1]), max(p0[1], p1[1])
        if (x1 - x0) < 8 and (y1 - y0) < 8:
            if self.active_tool in ("stamp", "signature", "add_text", "textbox", "typewriter", "callout") or self.active_tool.startswith("form_"):
                w_def = 220.0 if self.active_tool == "add_text" else (18.0 if self.active_tool == "form_checkbox" else 160.0)
                h_def = 48.0 if self.active_tool not in ("form_checkbox", "form_text", "form_date") else (18.0 if self.active_tool == "form_checkbox" else 24.0)
                x1 = min(page_info.pdf_width - 4, x0 + w_def)
                y1 = min(page_info.pdf_height - 4, y0 + h_def)
            else:
                return

        pdf_rect = (x0, y0, x1, y1)
        if self.active_tool == "select":
            import fitz

            txt = self.session.doc[page_info.page_index].get_text("text", clip=fitz.Rect(pdf_rect)).strip()
            if txt:
                self.text_selected.emit(page_info.page_index, pdf_rect, txt)
            return

        self.region_selected.emit(page_info.page_index, pdf_rect)

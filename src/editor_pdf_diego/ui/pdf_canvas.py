"""Canvas interativo PySide6 (QGraphicsView) para renderização HiDPI, edição direta inline de texto, anotações, redação, recorte e formulários."""

from __future__ import annotations

from dataclasses import dataclass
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
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsProxyWidget,
    QGraphicsRectItem,
    QGraphicsScene,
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
        self._min_box_w = max(320, min_box_w)
        self._min_box_h = max(32, min_box_h)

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

        # Sempre mantém fundo claro estilo papel PDF sobre a página, mesmo no tema escuro!
        self.editor.setStyleSheet(
            f"QPlainTextEdit {{ background-color: rgba(255, 255, 255, 248); "
            f"color: {self._color.name()}; border: 2px solid #2563EB; "
            f"border-radius: 3px; padding: 2px 4px; selection-background-color: #BFDBFE; }}"
        )
        self.btn_color.setStyleSheet(
            f"QPushButton {{ background:{self._color.name()}; color:#FFFFFF; border:1px solid #94A3B8; "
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
        if watched is self.editor and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            mods = event.modifiers()
            if key == Qt.Key.Key_Escape:
                self.cancelled.emit()
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (mods & Qt.KeyboardModifier.ControlModifier):
                self.commit()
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
        self._form_field_cache: dict[int, list[form_engine.FormFieldInfo]] = {}

        # Editor de texto direto inline na página
        self._inline_proxy: QGraphicsProxyWidget | None = None
        self._inline_widget: _InlinePdfTextEditor | None = None
        self._inline_context: tuple[int, tuple[float, float, float, float] | None, tuple[float, float, float, float]] | None = None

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
            min_box_w=min_w,
            min_box_h=min_h,
        )
        widget.committed.connect(self._on_inline_committed)
        widget.cancelled.connect(self.cancel_inline_text_edit)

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
        if self._inline_proxy is not None:
            try:
                self._scene.removeItem(self._inline_proxy)
            except Exception:
                pass
            self._inline_proxy.deleteLater()
        self._inline_proxy = None
        self._inline_widget = None
        self._inline_context = None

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
        self._scene.clear()
        self._page_layouts.clear()
        self._text_block_cache.clear()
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
            blocks = self._text_block_cache.get(page_info.page_index, [])
            px, py = pdf_pt
            # 1) Clique exatamente dentro da caixa do texto (menor área vence em tabelas densas)
            exact_hits = [
                blk for blk in blocks
                if blk.rect[0] <= px <= blk.rect[2] and blk.rect[1] <= py <= blk.rect[3]
            ]
            if exact_hits:
                best = min(exact_hits, key=lambda b: (b.rect[2] - b.rect[0]) * (b.rect[3] - b.rect[1]))
                self.text_block_clicked.emit(page_info.page_index, best)
                return

            # 2) Clique dentro da mesma célula de tabela de um campo (ex.: espaço vazio à esquerda de "0,00")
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
                # Só seleciona se a célula for exclusiva ou o clique estiver na mesma faixa vertical do campo
                if len(cell_hits) == 1 or (best.rect[1] - 3.0 <= py <= best.rect[3] + 3.0):
                    self.text_block_clicked.emit(page_info.page_index, best)
                    return

            # 3) Tolerância curta (2.5pt) pelo bloco mais próximo sem invadir a linha de cima/baixo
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
            if near_best is not None:
                self.text_block_clicked.emit(page_info.page_index, near_best)
                return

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

    def mouseMoveEvent(self, event) -> None:
        if not self._dragging or not self.session:
            super().mouseMoveEvent(event)
            return
        scene_pt = self.mapToScene(event.position().toPoint())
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

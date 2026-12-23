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
    resized_by_view_delta = Signal(float, float)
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
        self._toolbar_min_w = 420
        self._box_w_px = max(72, int(min_box_w))
        self._min_box_w = max(self._toolbar_min_w, self._box_w_px + 8)
        self._min_box_h = max(32, int(min_box_h))
        self._manual_height_px: int | None = None
        self._box_resized = False
        self._grip_dragging = False
        self._grip_last_global: QPointF | None = None
        self._resize_grip_mode: str = ""  # "r" | "b" | "br"
        self._resize_last_global: QPointF | None = None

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

        # Caixa de edição direta posicionada exatamente sobre o texto da página + alças de redimensionamento (direita/base/canto)
        self._editor_row = QWidget()
        self._editor_row.setStyleSheet("background: transparent;")
        row_lay = QHBoxLayout(self._editor_row)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.setSpacing(0)

        self._editor_box_wrap = QWidget()
        self._editor_box_wrap.setStyleSheet("background: transparent;")
        box_vlay = QVBoxLayout(self._editor_box_wrap)
        box_vlay.setContentsMargins(0, 0, 0, 0)
        box_vlay.setSpacing(0)

        top_edit_row = QWidget()
        top_edit_row.setStyleSheet("background: transparent;")
        top_edit_lay = QHBoxLayout(top_edit_row)
        top_edit_lay.setContentsMargins(0, 0, 0, 0)
        top_edit_lay.setSpacing(0)

        self.editor = QPlainTextEdit(initial_text)
        self.editor.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.editor.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        top_edit_lay.addWidget(self.editor, 1)

        self.grip_right = QFrame()
        self.grip_right.setFixedWidth(7)
        self.grip_right.setCursor(Qt.CursorShape.SizeHorCursor)
        self.grip_right.setToolTip("Arraste para redimensionar a largura da caixa de texto")
        self.grip_right.setStyleSheet(
            "QFrame { background-color: rgba(37, 99, 235, 165); border-top-right-radius: 3px; border-bottom-right-radius: 3px; }"
            "QFrame:hover { background-color: #EA580C; }"
        )
        top_edit_lay.addWidget(self.grip_right)
        box_vlay.addWidget(top_edit_row, 1)

        bot_grip_row = QWidget()
        bot_grip_row.setFixedHeight(8)
        bot_grip_row.setStyleSheet("background: transparent;")
        bot_grip_lay = QHBoxLayout(bot_grip_row)
        bot_grip_lay.setContentsMargins(0, 0, 0, 0)
        bot_grip_lay.setSpacing(0)

        self.grip_bottom = QFrame()
        self.grip_bottom.setFixedHeight(7)
        self.grip_bottom.setCursor(Qt.CursorShape.SizeVerCursor)
        self.grip_bottom.setToolTip("Arraste para redimensionar a altura da caixa de texto")
        self.grip_bottom.setStyleSheet(
            "QFrame { background-color: rgba(37, 99, 235, 130); border-bottom-left-radius: 3px; }"
            "QFrame:hover { background-color: #EA580C; }"
        )
        bot_grip_lay.addWidget(self.grip_bottom, 1)

        self.grip_corner = QLabel("◢")
        self.grip_corner.setFixedSize(12, 10)
        self.grip_corner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.grip_corner.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self.grip_corner.setToolTip("Arraste para redimensionar largura e altura da caixa de texto")
        self.grip_corner.setStyleSheet(
            "QLabel { background-color: #EA580C; color: #FFFFFF; font-size: 7pt; font-weight: 700; "
            "border-bottom-right-radius: 3px; padding: 0; }"
            "QLabel:hover { background-color: #C2410C; }"
        )
        bot_grip_lay.addWidget(self.grip_corner)
        box_vlay.addWidget(bot_grip_row)

        if self.ALIGNS[self._align_idx][0] == "right":
            row_lay.addStretch(1)
            row_lay.addWidget(self._editor_box_wrap)
        else:
            row_lay.addWidget(self._editor_box_wrap)
            row_lay.addStretch(1)

        self.editor.installEventFilter(self)
        self.btn_move.installEventFilter(self)
        self.grip_right.installEventFilter(self)
        self.grip_bottom.installEventFilter(self)
        self.grip_corner.installEventFilter(self)
        self.editor.textChanged.connect(self._auto_resize_height)
        lay.addWidget(self._editor_row)

        self._sync_editor_style()
        self.set_box_pixel_size(self._box_w_px, self._min_box_h, mark_resized=False)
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

    def set_box_pixel_size(self, box_w_px: int, box_h_px: int | None = None, mark_resized: bool = True) -> None:
        """Atualiza visualmente a largura/altura da caixa de edição sincronizada com o retângulo no PDF."""
        self._box_w_px = max(64, int(box_w_px))
        if mark_resized:
            self._box_resized = True
        if box_h_px is not None:
            h_clamped = max(28, min(600, int(box_h_px)))
            self._min_box_h = h_clamped
            if mark_resized:
                self._manual_height_px = h_clamped
        self._min_box_w = max(self._toolbar_min_w, self._box_w_px + 10)
        self._editor_box_wrap.setFixedWidth(self._box_w_px + 7)
        self._auto_resize_height()

    def _auto_resize_height(self) -> None:
        doc = self.editor.document()
        doc.setTextWidth(max(50, self._box_w_px - 12))
        doc_h = int(doc.size().height()) + 14
        base_h = self._manual_height_px if self._manual_height_px is not None else self._min_box_h
        target_h = max(base_h, min(600, doc_h))
        self.editor.setFixedHeight(target_h)
        self._editor_box_wrap.setFixedHeight(target_h + 8)
        self.resize(self._min_box_w, target_h + 44)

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

        grip_map = {
            getattr(self, "grip_right", None): "r",
            getattr(self, "grip_bottom", None): "b",
            getattr(self, "grip_corner", None): "br",
        }
        mode = grip_map.get(watched)
        if mode is not None:
            et = event.type()
            if et == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._resize_grip_mode = mode
                self._resize_last_global = event.globalPosition()
                return True
            if et == QEvent.Type.MouseMove and self._resize_grip_mode and self._resize_last_global is not None:
                cur = event.globalPosition()
                dx = cur.x() - self._resize_last_global.x()
                dy = cur.y() - self._resize_last_global.y()
                self._resize_last_global = cur
                dw = dx if "r" in self._resize_grip_mode else 0.0
                dh = dy if "b" in self._resize_grip_mode else 0.0
                if abs(dw) > 0.01 or abs(dh) > 0.01:
                    self.resized_by_view_delta.emit(dw, dh)
                return True
            if et == QEvent.Type.MouseButtonRelease and self._resize_grip_mode:
                self._resize_grip_mode = ""
                self._resize_last_global = None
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
            "box_resized": self._box_resized,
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
    text_block_resized = Signal(int, object, tuple, bool)  # (page_index, EditableTextBlock, new_rect_pdf, scale_font)
    text_block_deleted = Signal(int, tuple, object)  # (page_index, old_rect, cell_rect_or_None)
    text_block_duplicated = Signal(int, tuple, dict)  # (page_index, target_rect, payload)
    text_blocks_moved_batch = Signal(int, list, float, float)  # (page_index, [blocks], dx_pdf, dy_pdf)
    text_blocks_deleted_batch = Signal(int, list)  # (page_index, [blocks])
    text_blocks_align_requested = Signal(int, list, str)  # (page_index, [blocks], mode)
    canvas_context_action = Signal(str, dict)  # (action_id, context_payload)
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

        # Estado de arraste livre e redimensionamento de blocos de texto (quadrados azuis) + guias magnéticas
        self._pending_block_press: tuple[PageLayoutItem, edit_engine.EditableTextBlock, QPointF, QPointF] | None = None
        self._moving_block_active: bool = False
        self._move_origin_rect: QGraphicsRectItem | None = None
        self._move_ghost_rect: QGraphicsRectItem | None = None
        self._move_ghost_label: QGraphicsSimpleTextItem | None = None
        self._move_current_pdf_rect: tuple[float, float, float, float] | None = None
        self._snap_guide_items: list[QGraphicsLineItem] = []

        # Alças de redimensionamento direto em blocos de texto ao passar o mouse
        self._hovered_block: tuple[int, edit_engine.EditableTextBlock] | None = None
        self._hover_handle_items: list[QGraphicsRectItem] = []
        self._resizing_block_state: tuple[PageLayoutItem, edit_engine.EditableTextBlock, str, QPointF] | None = None
        self._resize_current_pdf_rect: tuple[float, float, float, float] | None = None
        self._resize_scale_font: bool = False
        self._resize_dim_label: QGraphicsSimpleTextItem | None = None

        # Seleção múltipla de blocos (Ctrl+Clique ou retângulo marquee) + menu de contexto
        self._selected_blocks: list[tuple[int, edit_engine.EditableTextBlock]] = []
        self._selected_block_items: list[QGraphicsRectItem] = []
        self._batch_move_ghosts: list[QGraphicsRectItem] = []
        self._batch_move_delta: tuple[float, float] = (0.0, 0.0)
        self._marquee_state: tuple[PageLayoutItem, QPointF, QPointF] | None = None
        self._marquee_rect_item: QGraphicsRectItem | None = None
        self._last_click_pdf: tuple[int, tuple[float, float]] | None = None
        self.favorite_stamps_provider: Any = None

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
        self._clear_hovered_block_handles()
        page_info = next((p for p in self._page_layouts if p.page_index == page_index), None)
        if page_info is None:
            return False

        sr = self._pdf_rect_to_scene(page_info, target_rect)
        min_w = max(96, int(sr.width()) + 14)
        min_h = max(34, int(sr.height()) + 12)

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
        widget.resized_by_view_delta.connect(self._on_inline_editor_resized)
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
        if self._resize_dim_label is not None:
            try:
                self._scene.removeItem(self._resize_dim_label)
            except Exception:
                pass
            self._resize_dim_label = None
        if self._inline_widget is not None:
            for child_attr in ("btn_move", "editor", "grip_right", "grip_bottom", "grip_corner"):
                child = getattr(self._inline_widget, child_attr, None)
                if child is not None:
                    try:
                        child.removeEventFilter(self._inline_widget)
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

    def _on_inline_editor_resized(self, dw_view: float, dh_view: float) -> None:
        """Redimensiona largura/altura da caixa de texto em tempo real enquanto o editor inline está aberto."""
        if self._inline_proxy is None or self._inline_widget is None or self._inline_context is None:
            return
        page_index, old_rect, target_rect = self._inline_context
        page_info = next((p for p in self._page_layouts if p.page_index == page_index), None)
        if page_info is None:
            return
        sc = max(0.001, page_info.scale)
        tx0, ty0, tx1, ty1 = target_rect
        min_w_pt = 24.0
        min_h_pt = max(12.0, self._inline_widget._font_size_pt * 1.25)

        nx1 = max(tx0 + min_w_pt, min(page_info.pdf_width - 2.0, tx1 + dw_view / sc))
        ny1 = max(ty0 + min_h_pt, min(page_info.pdf_height - 2.0, ty1 + dh_view / sc))
        new_target = (round(tx0, 2), round(ty0, 2), round(nx1, 2), round(ny1, 2))
        self._inline_context = (page_index, old_rect, new_target)

        new_w_px = max(68, int(round((nx1 - tx0) * sc)))
        new_h_px = max(28, int(round((ny1 - ty0) * sc))) if abs(dh_view) > 0.01 else None
        old_widget_w = self._inline_widget.width()
        self._inline_widget.set_box_pixel_size(new_w_px, new_h_px, mark_resized=True)
        if self._inline_widget.ALIGNS[self._inline_widget._align_idx][0] == "right":
            delta_w = self._inline_widget.width() - old_widget_w
            if abs(delta_w) > 0:
                cur_pos = self._inline_proxy.pos()
                self._inline_proxy.setPos(cur_pos.x() - delta_w, cur_pos.y())

        sr = self._pdf_rect_to_scene(page_info, new_target)
        if self._inline_target_preview is None:
            self._inline_target_preview = QGraphicsRectItem(sr)
            self._inline_target_preview.setPen(QPen(QColor("#EA580C"), 1.6, Qt.PenStyle.DashLine))
            self._inline_target_preview.setBrush(QBrush(QColor(234, 88, 12, 22)))
            self._inline_target_preview.setZValue(490)
            self._scene.addItem(self._inline_target_preview)
        else:
            self._inline_target_preview.setRect(sr)

        dim_txt = f"{nx1 - tx0:.0f} × {ny1 - ty0:.0f} pt"
        if self._resize_dim_label is None:
            lbl = QGraphicsSimpleTextItem(dim_txt)
            f = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
            lbl.setFont(f)
            lbl.setBrush(QBrush(QColor("#C2410C")))
            lbl.setZValue(505)
            self._scene.addItem(lbl)
            self._resize_dim_label = lbl
        else:
            self._resize_dim_label.setText(dim_txt)
        self._resize_dim_label.setPos(sr.right() + 6, sr.bottom() - 12)

    def has_active_block_move(self) -> bool:
        return (
            self._pending_block_press is not None
            or self._moving_block_active
            or self._resizing_block_state is not None
            or self._image_drag_state is not None
            or self._marquee_state is not None
            or bool(self._selected_blocks)
        )

    def cancel_block_move(self) -> None:
        self._clear_block_move_preview()
        self._clear_hovered_block_handles()
        self._clear_selected_blocks()
        self._clear_marquee_preview()
        self._clear_image_drag_preview()
        self._clear_image_selection()
        if self.active_tool == "edit_text":
            self.viewport().setCursor(Qt.CursorShape.IBeamCursor)

    def _clear_block_move_preview(self) -> None:
        for attr in ("_move_origin_rect", "_move_ghost_rect", "_move_ghost_label", "_resize_dim_label"):
            item = getattr(self, attr, None)
            if item is not None:
                try:
                    self._scene.removeItem(item)
                except Exception:
                    pass
                setattr(self, attr, None)
        for g in self._batch_move_ghosts:
            try:
                self._scene.removeItem(g)
            except Exception:
                pass
        self._batch_move_ghosts.clear()
        self._batch_move_delta = (0.0, 0.0)
        self._clear_snap_guides()
        self._pending_block_press = None
        self._moving_block_active = False
        self._move_current_pdf_rect = None
        self._resizing_block_state = None
        self._resize_current_pdf_rect = None
        self._resize_scale_font = False

    def _clear_marquee_preview(self) -> None:
        if self._marquee_rect_item is not None:
            try:
                self._scene.removeItem(self._marquee_rect_item)
            except Exception:
                pass
            self._marquee_rect_item = None
        self._marquee_state = None

    def _clear_selected_blocks(self) -> None:
        for item in self._selected_block_items:
            try:
                self._scene.removeItem(item)
            except Exception:
                pass
        self._selected_block_items.clear()
        self._selected_blocks.clear()

    def _refresh_selected_blocks_overlay(self) -> None:
        for item in self._selected_block_items:
            try:
                self._scene.removeItem(item)
            except Exception:
                pass
        self._selected_block_items.clear()
        pen = QPen(QColor("#EA580C"), 1.8, Qt.PenStyle.SolidLine)
        brush = QBrush(QColor(234, 88, 12, 26))
        for pno, blk in self._selected_blocks:
            pinfo = next((p for p in self._page_layouts if p.page_index == pno), None)
            if pinfo is None:
                continue
            sr = self._pdf_rect_to_scene(pinfo, blk.rect)
            it = QGraphicsRectItem(sr)
            it.setPen(pen)
            it.setBrush(brush)
            it.setZValue(474)
            self._scene.addItem(it)
            self._selected_block_items.append(it)

    def _toggle_block_in_selection(self, page_index: int, blk: edit_engine.EditableTextBlock) -> None:
        # Mantém seleção na mesma página para operações de alinhamento/arraste consistentes
        self._selected_blocks = [(p, b) for p, b in self._selected_blocks if p == page_index]
        for idx, (_, existing) in enumerate(self._selected_blocks):
            if existing is blk or existing.rect == blk.rect:
                self._selected_blocks.pop(idx)
                self._refresh_selected_blocks_overlay()
                return
        self._selected_blocks.append((page_index, blk))
        self._refresh_selected_blocks_overlay()

    def _is_block_selected(self, page_index: int, blk: edit_engine.EditableTextBlock) -> bool:
        return any(p == page_index and (b is blk or b.rect == blk.rect) for p, b in self._selected_blocks)

    def get_selected_blocks(self, page_index: int | None = None) -> list[edit_engine.EditableTextBlock]:
        if page_index is None:
            return [b for _, b in self._selected_blocks]
        return [b for p, b in self._selected_blocks if p == page_index]

    def _clear_hovered_block_handles(self) -> None:
        for item in self._hover_handle_items:
            try:
                self._scene.removeItem(item)
            except Exception:
                pass
        self._hover_handle_items.clear()
        self._hovered_block = None

    def _text_block_handle_positions(
        self,
        page_info: PageLayoutItem,
        blk: edit_engine.EditableTextBlock,
    ) -> list[tuple[str, float, float]]:
        """Retorna as alças de redimensionamento visuais (código, x_scene, y_scene) para um bloco de texto."""
        sr = self._pdf_rect_to_scene(page_info, blk.rect)
        handles: list[tuple[str, float, float]] = []
        if sr.width() >= 18.0 and sr.height() >= 12.0:
            handles.extend(
                [
                    ("tl", sr.left(), sr.top()),
                    ("tr", sr.right(), sr.top()),
                    ("bl", sr.left(), sr.bottom()),
                    ("br", sr.right(), sr.bottom()),
                ]
            )
            if sr.height() >= 22.0:
                handles.append(("l", sr.left(), sr.center().y()))
                handles.append(("r", sr.right(), sr.center().y()))
            if sr.width() >= 48.0 and sr.height() >= 22.0:
                handles.append(("t", sr.center().x(), sr.top()))
                handles.append(("b", sr.center().x(), sr.bottom()))
        else:
            handles.append(("l", sr.left(), sr.center().y()))
            handles.append(("r", sr.right(), sr.center().y()))
        return handles

    def _show_hovered_block_handles(
        self,
        page_info: PageLayoutItem,
        blk: edit_engine.EditableTextBlock,
    ) -> None:
        if self._hovered_block is not None and self._hovered_block[0] == page_info.page_index and self._hovered_block[1] is blk:
            return
        self._clear_hovered_block_handles()
        self._hovered_block = (page_info.page_index, blk)
        sr = self._pdf_rect_to_scene(page_info, blk.rect)
        border = QGraphicsRectItem(sr)
        border.setPen(QPen(QColor("#2563EB"), 1.35, Qt.PenStyle.SolidLine))
        border.setBrush(QBrush(QColor(37, 99, 235, 18)))
        border.setZValue(471)
        self._scene.addItem(border)
        self._hover_handle_items.append(border)

        hs = 6.5
        for _, hx, hy in self._text_block_handle_positions(page_info, blk):
            h_item = QGraphicsRectItem(QRectF(hx - hs / 2.0, hy - hs / 2.0, hs, hs))
            h_item.setPen(QPen(QColor("#EA580C"), 1.2))
            h_item.setBrush(QBrush(QColor("#FFFFFF")))
            h_item.setZValue(473)
            self._scene.addItem(h_item)
            self._hover_handle_items.append(h_item)

    def _hit_test_text_block_handle(
        self,
        page_info: PageLayoutItem,
        blk: edit_engine.EditableTextBlock,
        scene_pt: QPointF,
    ) -> str | None:
        """Retorna o código da alça de redimensionamento sob o ponteiro (nunca rouba cliques no centro do bloco)."""
        sr = self._pdf_rect_to_scene(page_info, blk.rect)
        # Protege o miolo central para que clique rápido sempre edite e arraste no centro sempre mova
        if abs(scene_pt.x() - sr.center().x()) <= 4.5 and abs(scene_pt.y() - sr.center().y()) <= 4.5:
            return None
        tol = 5.5
        for code, hx, hy in self._text_block_handle_positions(page_info, blk):
            if abs(scene_pt.x() - hx) <= tol and abs(scene_pt.y() - hy) <= tol:
                return code
        # Em blocos de linha única largos, permite puxar a borda esquerda/direita diretamente
        if sr.width() >= 28.0 and sr.height() < 22.0 and (sr.top() - 2.0 <= scene_pt.y() <= sr.bottom() + 2.0):
            if abs(scene_pt.x() - sr.right()) <= 4.0:
                return "r"
            if abs(scene_pt.x() - sr.left()) <= 4.0:
                return "l"
        return None

    @staticmethod
    def _cursor_for_resize_handle(code: str) -> Qt.CursorShape:
        if code in ("l", "r"):
            return Qt.CursorShape.SizeHorCursor
        if code in ("t", "b"):
            return Qt.CursorShape.SizeVerCursor
        if code in ("tl", "br"):
            return Qt.CursorShape.SizeFDiagCursor
        return Qt.CursorShape.SizeBDiagCursor

    def _snap_resized_edges_to_peers(
        self,
        page_info: PageLayoutItem,
        cand_rect: tuple[float, float, float, float],
        handle_code: str,
        exclude_rect: tuple[float, float, float, float] | None = None,
        tolerance_pt: float = 3.5,
    ) -> tuple[tuple[float, float, float, float], list[tuple[tuple[float, float], tuple[float, float]]]]:
        """Alinha magneticamente apenas as bordas sendo redimensionadas com outros blocos/imagens da página."""
        x0, y0, x1, y1 = cand_rect
        peer_rects: list[tuple[float, float, float, float]] = []
        for blk in self._text_block_cache.get(page_info.page_index, []):
            if exclude_rect is not None and all(abs(a - b) < 0.5 for a, b in zip(blk.rect, exclude_rect)):
                continue
            peer_rects.append(blk.rect)
        for _, irec in self._image_rects_cache.get(page_info.page_index, []):
            peer_rects.append(irec)

        guides: list[tuple[tuple[float, float], tuple[float, float]]] = []

        if "l" in handle_code or "r" in handle_code:
            best_x_dist = tolerance_pt + 0.01
            best_x_val: float | None = None
            best_x_line: tuple[tuple[float, float], tuple[float, float]] | None = None
            edge_x = x0 if "l" in handle_code else x1
            for px0, py0, px1, py1 in peer_rects:
                for target_x in (px0, px1):
                    d = abs(target_x - edge_x)
                    if d < best_x_dist:
                        best_x_dist = d
                        best_x_val = target_x
                        best_x_line = ((target_x, max(0.0, min(y0, py0) - 10.0)), (target_x, min(page_info.pdf_height, max(y1, py1) + 10.0)))
            if best_x_val is not None:
                if "l" in handle_code and best_x_val <= x1 - 18.0:
                    x0 = best_x_val
                    if best_x_line:
                        guides.append(best_x_line)
                elif "r" in handle_code and best_x_val >= x0 + 18.0:
                    x1 = best_x_val
                    if best_x_line:
                        guides.append(best_x_line)

        if "t" in handle_code or "b" in handle_code:
            best_y_dist = tolerance_pt + 0.01
            best_y_val: float | None = None
            best_y_line: tuple[tuple[float, float], tuple[float, float]] | None = None
            edge_y = y0 if "t" in handle_code else y1
            for px0, py0, px1, py1 in peer_rects:
                for target_y in (py0, py1):
                    d = abs(target_y - edge_y)
                    if d < best_y_dist:
                        best_y_dist = d
                        best_y_val = target_y
                        best_y_line = ((max(0.0, min(x0, px0) - 10.0), target_y), (min(page_info.pdf_width, max(x1, px1) + 10.0), target_y))
            if best_y_val is not None:
                if "t" in handle_code and best_y_val <= y1 - 10.0:
                    y0 = best_y_val
                    if best_y_line:
                        guides.append(best_y_line)
                elif "b" in handle_code and best_y_val >= y0 + 10.0:
                    y1 = best_y_val
                    if best_y_line:
                        guides.append(best_y_line)

        return ((round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)), guides)

    def _update_block_resize_ghost(
        self,
        page_info: PageLayoutItem,
        blk: edit_engine.EditableTextBlock,
        new_pdf_rect: tuple[float, float, float, float],
        scale_font: bool,
    ) -> None:
        orig_sr = self._pdf_rect_to_scene(page_info, blk.rect)
        new_sr = self._pdf_rect_to_scene(page_info, new_pdf_rect)

        if self._move_origin_rect is None:
            self._move_origin_rect = QGraphicsRectItem(orig_sr)
            self._move_origin_rect.setPen(QPen(QColor(100, 116, 139, 170), 1.0, Qt.PenStyle.DotLine))
            self._move_origin_rect.setBrush(QBrush(QColor(148, 163, 184, 24)))
            self._move_origin_rect.setZValue(480)
            self._scene.addItem(self._move_origin_rect)

        if self._move_ghost_rect is None:
            self._move_ghost_rect = QGraphicsRectItem(new_sr)
            self._move_ghost_rect.setPen(QPen(QColor("#EA580C"), 1.8, Qt.PenStyle.DashLine))
            self._move_ghost_rect.setBrush(QBrush(QColor(255, 247, 237, 175)))
            self._move_ghost_rect.setZValue(485)
            self._scene.addItem(self._move_ghost_rect)
        else:
            self._move_ghost_rect.setRect(new_sr)

        nw = new_pdf_rect[2] - new_pdf_rect[0]
        nh = new_pdf_rect[3] - new_pdf_rect[1]
        if scale_font:
            ow = max(8.0, blk.rect[2] - blk.rect[0])
            oh = max(8.0, blk.rect[3] - blk.rect[1])
            fs_preview = max(4.0, min(144.0, blk.font_size * (((nw / ow) * (nh / oh)) ** 0.5)))
            tag = f"{nw:.0f} × {nh:.0f} pt • Fonte {fs_preview:.1f}pt (Shift)"
        else:
            tag = f"{nw:.0f} × {nh:.0f} pt • Reflow"

        if self._resize_dim_label is None:
            lbl = QGraphicsSimpleTextItem(tag)
            lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
            lbl.setBrush(QBrush(QColor("#C2410C")))
            lbl.setZValue(488)
            self._scene.addItem(lbl)
            self._resize_dim_label = lbl
        else:
            self._resize_dim_label.setText(tag)
        self._resize_dim_label.setPos(new_sr.left(), max(page_info.scene_rect.top(), new_sr.top() - 16))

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
        self._clear_hovered_block_handles()
        self._clear_selected_blocks()
        self._clear_marquee_preview()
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
        self._last_click_pdf = (page_info.page_index, pdf_pt)

        if self.active_tool == "edit_text":
            self._clear_block_move_preview()
            self._clear_marquee_preview()
            self._clear_image_drag_preview()

            # 1) Se há imagem selecionada e o usuário clicou numa alça de canto -> redimensiona imagem
            if self._selected_image is not None and self._selected_image[0] == page_info.page_index:
                _, sel_xref, sel_rect = self._selected_image
                corner = self._hit_test_image_handle(page_info, sel_rect, scene_pt)
                if corner is not None:
                    self._image_drag_state = (page_info, sel_xref, sel_rect, corner, scene_pt)
                    return

            # 2) Se clicou em uma alça de redimensionamento do bloco de texto sob o mouse -> redimensiona a caixa!
            if (
                len(self._selected_blocks) <= 1
                and self._hovered_block is not None
                and self._hovered_block[0] == page_info.page_index
            ):
                h_blk = self._hovered_block[1]
                h_code = self._hit_test_text_block_handle(page_info, h_blk, scene_pt)
                if h_code is not None:
                    self._clear_image_selection()
                    self._clear_selected_blocks()
                    self._resizing_block_state = (page_info, h_blk, h_code, scene_pt)
                    self.viewport().setCursor(self._cursor_for_resize_handle(h_code))
                    return

            # 3) Clique em bloco de texto (prioridade sobre imagem de fundo)
            hit = self._hit_test_text_block(page_info, pdf_pt)
            if hit is not None:
                self._clear_image_selection()
                # Ctrl+Clique alterna seleção múltipla do bloco!
                if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                    self._toggle_block_in_selection(page_info.page_index, hit)
                    return
                if not self._is_block_selected(page_info.page_index, hit):
                    self._clear_selected_blocks()
                # Permite também agarrar diretamente uma alça do bloco mesmo sem hover prévio
                if len(self._selected_blocks) <= 1:
                    h_code = self._hit_test_text_block_handle(page_info, hit, scene_pt)
                    if h_code is not None:
                        self._show_hovered_block_handles(page_info, hit)
                        self._resizing_block_state = (page_info, hit, h_code, scene_pt)
                        self.viewport().setCursor(self._cursor_for_resize_handle(h_code))
                        return
                # Aguarda soltar (clique rápido = edita texto) ou arrastar >=5px (move bloco ou lote selecionado!)
                self._pending_block_press = (page_info, hit, scene_pt, event.position())
                return

            # 4) Clique em imagem/assinatura -> seleciona e permite arrastar ou redimensionar pelos cantos
            img_hit = self._hit_test_image(page_info, pdf_pt)
            if img_hit is not None:
                self._clear_selected_blocks()
                xref, irec = img_hit
                self._select_image_overlay(page_info, xref, irec)
                self._image_drag_state = (page_info, xref, irec, "move", scene_pt)
                return

            # 5) Área vazia: aguarda soltar (<6px = inserir texto herdando fonte) ou arrastar (>=6px = seleção múltipla marquee)
            self._clear_image_selection()
            self._clear_selected_blocks()
            self._marquee_state = (page_info, scene_pt, event.position())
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
            and event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)
        ):
            if self._selected_blocks:
                pno = self._selected_blocks[0][0]
                blks = [b for p, b in self._selected_blocks if p == pno]
                self._clear_selected_blocks()
                if blks:
                    self.text_blocks_deleted_batch.emit(pno, blks)
                event.accept()
                return
            if self._selected_image is not None:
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

        # Redimensionamento direto de um bloco de texto (quadrado azul) pelas alças de borda/canto
        if self._resizing_block_state is not None and self.session:
            page_info, blk, h_code, start_scene = self._resizing_block_state
            sc = max(0.001, page_info.scale)
            dx_pdf = (scene_pt.x() - start_scene.x()) / sc
            dy_pdf = (scene_pt.y() - start_scene.y()) / sc
            ox0, oy0, ox1, oy1 = blk.rect
            ow = max(8.0, ox1 - ox0)
            oh = max(8.0, oy1 - oy0)
            min_w = 18.0
            min_h = max(10.0, blk.font_size * 1.05)

            nx0, ny0, nx1, ny1 = ox0, oy0, ox1, oy1
            if "l" in h_code:
                nx0 = min(ox1 - min_w, max(2.0, ox0 + dx_pdf))
            if "r" in h_code:
                nx1 = max(ox0 + min_w, min(page_info.pdf_width - 2.0, ox1 + dx_pdf))
            if "t" in h_code:
                ny0 = min(oy1 - min_h, max(2.0, oy0 + dy_pdf))
            if "b" in h_code:
                ny1 = max(oy0 + min_h, min(page_info.pdf_height - 2.0, oy1 + dy_pdf))

            is_corner = h_code in ("tl", "tr", "bl", "br")
            scale_font = is_corner and bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if scale_font:
                aspect = ow / oh
                nw = max(min_w, nx1 - nx0)
                nh = max(min_h, nw / aspect)
                if "t" in h_code:
                    ny0 = max(2.0, ny1 - nh)
                else:
                    ny1 = min(page_info.pdf_height - 2.0, ny0 + nh)

            cand = (round(nx0, 2), round(ny0, 2), round(nx1, 2), round(ny1, 2))
            if not (event.modifiers() & Qt.KeyboardModifier.AltModifier):
                new_pdf_rect, guides = self._snap_resized_edges_to_peers(page_info, cand, h_code, exclude_rect=blk.rect)
                self._show_snap_guides(page_info, guides)
            else:
                new_pdf_rect = cand
                self._clear_snap_guides()

            self._resize_current_pdf_rect = new_pdf_rect
            self._resize_scale_font = scale_font
            self._update_block_resize_ghost(page_info, blk, new_pdf_rect, scale_font)
            self.viewport().setCursor(self._cursor_for_resize_handle(h_code))
            return

        # Seleção por retângulo (marquee) em área vazia no modo Editar Texto
        if self._marquee_state is not None and self.session:
            page_info, start_scene, start_view = self._marquee_state
            if math.hypot(event.position().x() - start_view.x(), event.position().y() - start_view.y()) >= 6.0:
                rect = QRectF(start_scene, scene_pt).normalized()
                if self._marquee_rect_item is None:
                    self._marquee_rect_item = QGraphicsRectItem(rect)
                    self._marquee_rect_item.setPen(QPen(QColor("#EA580C"), 1.5, Qt.PenStyle.DashLine))
                    self._marquee_rect_item.setBrush(QBrush(QColor(234, 88, 12, 28)))
                    self._marquee_rect_item.setZValue(482)
                    self._scene.addItem(self._marquee_rect_item)
                else:
                    self._marquee_rect_item.setRect(rect)
                self.viewport().setCursor(Qt.CursorShape.CrossCursor)
            return

        # Movimentação livre de um bloco (ou lote de blocos selecionados) ao arrastar >= 5px + guias magnéticas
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
                sel_blks = self.get_selected_blocks(page_info.page_index)
                if len(sel_blks) >= 2 and self._is_block_selected(page_info.page_index, blk):
                    dx_pdf = round(dx_scene / sc, 2)
                    dy_pdf = round(dy_scene / sc, 2)
                    self._batch_move_delta = (dx_pdf, dy_pdf)
                    if not self._batch_move_ghosts:
                        pen_g = QPen(QColor("#EA580C"), 1.6, Qt.PenStyle.DashLine)
                        brush_g = QBrush(QColor(255, 247, 237, 145))
                        for sb in sel_blks:
                            sr_g = self._pdf_rect_to_scene(page_info, sb.rect)
                            g_item = QGraphicsRectItem(sr_g)
                            g_item.setPen(pen_g)
                            g_item.setBrush(brush_g)
                            g_item.setZValue(485)
                            self._scene.addItem(g_item)
                            self._batch_move_ghosts.append(g_item)
                    for sb, g_item in zip(sel_blks, self._batch_move_ghosts):
                        bx0, by0, bx1, by1 = sb.rect
                        shifted = (bx0 + dx_pdf, by0 + dy_pdf, bx1 + dx_pdf, by1 + dy_pdf)
                        g_item.setRect(self._pdf_rect_to_scene(page_info, shifted))
                else:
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

        # Dica visual de cursor e alças de redimensionamento ao passar o mouse sobre quadrados azuis ou imagens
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
                # Mantém as alças ativas se o ponteiro estiver sobre uma alça do bloco atualmente focado
                if self._hovered_block is not None and self._hovered_block[0] == page_info.page_index:
                    h_blk = self._hovered_block[1]
                    h_code = self._hit_test_text_block_handle(page_info, h_blk, scene_pt)
                    if h_code is not None:
                        self.viewport().setCursor(self._cursor_for_resize_handle(h_code))
                        super().mouseMoveEvent(event)
                        return
                pdf_pt = self._scene_to_pdf(page_info, scene_pt)
                hit = self._hit_test_text_block(page_info, pdf_pt)
                if hit is not None:
                    self._show_hovered_block_handles(page_info, hit)
                    h_code = self._hit_test_text_block_handle(page_info, hit, scene_pt)
                    if h_code is not None:
                        self.viewport().setCursor(self._cursor_for_resize_handle(h_code))
                    elif self._is_near_block_border(page_info, hit, scene_pt):
                        self.viewport().setCursor(Qt.CursorShape.SizeAllCursor)
                    else:
                        self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
                else:
                    self._clear_hovered_block_handles()
                    if self._hit_test_image(page_info, pdf_pt) is not None:
                        self.viewport().setCursor(Qt.CursorShape.SizeAllCursor)
                    else:
                        self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
            else:
                self._clear_hovered_block_handles()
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

    def leaveEvent(self, event) -> None:
        if self._resizing_block_state is None and not self._moving_block_active:
            self._clear_hovered_block_handles()
        super().leaveEvent(event)

    def build_context_menu(self, scene_pt: QPointF) -> QMenu | None:
        """Constrói o menu de contexto inteligente do botão direito conforme o elemento clicado na página."""
        if not self.session:
            return None
        page_info = self._find_page_at_scene(scene_pt)
        if page_info is None:
            return None
        pno = page_info.page_index
        pdf_pt = self._scene_to_pdf(page_info, scene_pt)
        self._last_click_pdf = (pno, pdf_pt)

        # Garante cache populado mesmo se o usuário estiver na ferramenta Mão ou Selecionar
        if pno not in self._text_block_cache:
            self._text_block_cache[pno] = edit_engine.get_text_blocks(self.session, pno, mode="paragraph")
        if pno not in self._image_rects_cache:
            page_area = max(1.0, page_info.pdf_width * page_info.pdf_height)
            self._image_rects_cache[pno] = [
                (im.xref, r)
                for im in edit_engine.list_page_images(self.session, pno)
                for r in im.rects
                if (r[2] - r[0]) >= 6.0 and (r[3] - r[1]) >= 6.0 and ((r[2] - r[0]) * (r[3] - r[1])) / page_area < 0.85
            ]

        menu = QMenu(self)
        sel_blks = self.get_selected_blocks(pno)
        hit_blk = self._hit_test_text_block(page_info, pdf_pt)
        hit_img = self._hit_test_image(page_info, pdf_pt)

        # Caso 1: Múltiplos blocos selecionados
        if len(sel_blks) >= 2 and (hit_blk is None or self._is_block_selected(pno, hit_blk)):
            hdr = menu.addAction(f"{len(sel_blks)} blocos selecionados")
            hdr.setEnabled(False)
            align_sub = menu.addMenu("Alinhar selecionados")
            for lbl, mode in (
                ("Alinhar à Esquerda", "left"),
                ("Alinhar à Direita", "right"),
                ("Centralizar Horizontalmente", "hcenter"),
                ("Alinhar pelo Topo", "top"),
                ("Alinhar pela Base", "bottom"),
                ("Centralizar Verticalmente", "vcenter"),
            ):
                act = align_sub.addAction(lbl)
                act.triggered.connect(lambda _=False, m=mode, bs=list(sel_blks): self.text_blocks_align_requested.emit(pno, bs, m))
            act_copy_all = menu.addAction("Copiar texto dos selecionados")
            act_copy_all.triggered.connect(
                lambda _=False, bs=list(sel_blks): self.canvas_context_action.emit("copy_text", {"text": "\n".join(b.text for b in bs)})
            )
            act_del_all = menu.addAction(f"Excluir {len(sel_blks)} blocos")
            act_del_all.triggered.connect(lambda _=False, bs=list(sel_blks): self.text_blocks_deleted_batch.emit(pno, bs))
            menu.addSeparator()
            act_clr = menu.addAction("Limpar seleção")
            act_clr.triggered.connect(self._clear_selected_blocks)
            return menu

        # Caso 2: Clique direito sobre um bloco de texto
        if hit_blk is not None:
            act_ed = menu.addAction("Editar texto")
            act_ed.triggered.connect(lambda _=False, b=hit_blk: self.canvas_context_action.emit("edit_block", {"page": pno, "block": b}))
            act_cp = menu.addAction("Copiar texto")
            act_cp.triggered.connect(lambda _=False, b=hit_blk: self.canvas_context_action.emit("copy_text", {"text": b.text}))
            act_dp = menu.addAction("Duplicar bloco")
            act_dp.triggered.connect(lambda _=False, b=hit_blk: self.canvas_context_action.emit("duplicate_block", {"page": pno, "block": b}))
            act_dl = menu.addAction("Excluir bloco")
            act_dl.triggered.connect(lambda _=False, b=hit_blk: self.text_block_deleted.emit(pno, b.rect, b.cell_rect))
            menu.addSeparator()
            act_ins = menu.addAction("Inserir novo texto aqui")
            act_ins.triggered.connect(lambda _=False: self.canvas_context_action.emit("insert_text_at", {"page": pno, "pt": pdf_pt}))
            return menu

        # Caso 3: Clique direito sobre imagem / assinatura
        if hit_img is not None:
            xref, irec = hit_img
            act_rep = menu.addAction("Substituir imagem...")
            act_rep.triggered.connect(lambda _=False: self.canvas_context_action.emit("replace_image", {"page": pno, "xref": xref}))
            act_ext = menu.addAction("Extrair imagem (PNG)...")
            act_ext.triggered.connect(lambda _=False: self.canvas_context_action.emit("extract_image", {"page": pno, "xref": xref}))
            act_rot = menu.addAction("Girar imagem 90°")
            act_rot.triggered.connect(lambda _=False: self.canvas_context_action.emit("rotate_image", {"page": pno, "xref": xref}))
            menu.addSeparator()
            act_del = menu.addAction("Remover imagem")
            act_del.triggered.connect(lambda _=False: self.image_deleted.emit(pno, xref))
            return menu

        # Caso 4: Clique direito em área vazia da página
        act_add = menu.addAction("Inserir texto aqui")
        act_add.triggered.connect(lambda _=False: self.canvas_context_action.emit("insert_text_at", {"page": pno, "pt": pdf_pt}))
        act_paste = menu.addAction("Colar imagem ou texto (Ctrl+V)")
        act_paste.triggered.connect(lambda _=False: self.canvas_context_action.emit("paste_at", {"page": pno, "pt": pdf_pt}))

        stamps = self.favorite_stamps_provider() if callable(self.favorite_stamps_provider) else []
        if stamps:
            st_menu = menu.addMenu("Aplicar carimbo favorito")
            for st in stamps[:12]:
                st_act = st_menu.addAction(str(st.get("name") or "Carimbo"))
                st_act.triggered.connect(
                    lambda _=False, s=dict(st): self.canvas_context_action.emit("place_favorite_stamp", {"page": pno, "pt": pdf_pt, "stamp": s})
                )

        menu.addSeparator()
        act_r90 = menu.addAction("Girar esta página 90°")
        act_r90.triggered.connect(lambda _=False: self.canvas_context_action.emit("rotate_page_90", {"page": pno}))
        act_blk = menu.addAction("Inserir página em branco após esta")
        act_blk.triggered.connect(lambda _=False: self.canvas_context_action.emit("insert_blank_after", {"page": pno}))
        act_exp = menu.addAction("Extrair esta página...")
        act_exp.triggered.connect(lambda _=False: self.canvas_context_action.emit("extract_this_page", {"page": pno}))
        return menu

    def contextMenuEvent(self, event) -> None:
        if self.has_active_inline_editor():
            super().contextMenuEvent(event)
            return
        scene_pt = self.mapToScene(event.pos())
        menu = self.build_context_menu(scene_pt)
        if menu is not None:
            menu.exec(event.globalPos())
            event.accept()
            return
        super().contextMenuEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._marquee_state is not None and self.session:
            page_info, start_scene, start_view = self._marquee_state
            scene_pt = self.mapToScene(event.position().toPoint())
            dist = math.hypot(event.position().x() - start_view.x(), event.position().y() - start_view.y())
            self._clear_marquee_preview()
            self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
            if dist < 6.0:
                pdf_pt = self._scene_to_pdf(page_info, start_scene)
                self.point_clicked.emit(page_info.page_index, pdf_pt)
            else:
                p0 = self._scene_to_pdf(page_info, start_scene)
                p1 = self._scene_to_pdf(page_info, scene_pt)
                rx0, rx1 = min(p0[0], p1[0]), max(p0[0], p1[0])
                ry0, ry1 = min(p0[1], p1[1]), max(p0[1], p1[1])
                picked: list[tuple[int, edit_engine.EditableTextBlock]] = []
                for blk in self._text_block_cache.get(page_info.page_index, []):
                    bx0, by0, bx1, by1 = blk.rect
                    if bx1 >= rx0 and bx0 <= rx1 and by1 >= ry0 and by0 <= ry1:
                        picked.append((page_info.page_index, blk))
                self._selected_blocks = picked
                self._refresh_selected_blocks_overlay()
            return

        if self._resizing_block_state is not None and self.session:
            page_info, blk, _, _ = self._resizing_block_state
            new_pdf_rect = self._resize_current_pdf_rect
            scale_font = self._resize_scale_font
            self._clear_block_move_preview()
            self._clear_hovered_block_handles()
            self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
            if new_pdf_rect is not None and any(abs(a - b) >= 1.5 for a, b in zip(new_pdf_rect, blk.rect)):
                self.text_block_resized.emit(page_info.page_index, blk, new_pdf_rect, scale_font)
            return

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
            batch_dx, batch_dy = self._batch_move_delta
            sel_blks = self.get_selected_blocks(page_info.page_index)
            is_batch = was_moving and len(sel_blks) >= 2 and self._is_block_selected(page_info.page_index, blk)
            self._clear_block_move_preview()
            self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
            if is_batch:
                self._clear_selected_blocks()
                if abs(batch_dx) >= 1.0 or abs(batch_dy) >= 1.0:
                    self.text_blocks_moved_batch.emit(page_info.page_index, sel_blks, batch_dx, batch_dy)
            elif was_moving and new_pdf_rect is not None:
                if abs(new_pdf_rect[0] - blk.rect[0]) >= 1.0 or abs(new_pdf_rect[1] - blk.rect[1]) >= 1.0:
                    self.text_block_moved.emit(page_info.page_index, blk, new_pdf_rect)
            else:
                self._clear_selected_blocks()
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

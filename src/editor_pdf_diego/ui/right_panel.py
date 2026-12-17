"""Painel direito de propriedades contextuais (Tipografia, Cor, Opacidade, Borda, Carimbo, Medição e Info da Página)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from editor_pdf_diego.core.annot_engine import BUILTIN_STAMPS, list_custom_stamps
from editor_pdf_diego.core.document_engine import PDFDocumentSession
from editor_pdf_diego.core.edit_engine import AVAILABLE_EDITOR_FONTS


class RightPropertiesPanel(QWidget):
    """Painel contextual à direita para ajustar fonte, cor, opacidade, layout e propriedades de objetos."""

    quick_action_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(235)
        self.setMaximumWidth(310)

        self._stroke_color = QColor("#E11D48")
        self._text_color = QColor("#0F172A")
        self._fill_color = QColor("#FEF08A")
        self._active_tool = "hand"

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(10)

        self.lbl_context = QLabel("Ferramenta ativa: Mão")
        self.lbl_context.setStyleSheet("font-weight: 700; color: #EA580C;")
        lay.addWidget(self.lbl_context)

        # Grupo 1: Tipografia (Edição / Caixa de Texto / Formulário)
        grp_text = QGroupBox("Texto e Fonte")
        ft = QFormLayout(grp_text)

        self.font_combo = QComboBox()
        self.font_combo.addItems(AVAILABLE_EDITOR_FONTS)
        ft.addRow("Fonte:", self.font_combo)

        self.font_size = QSpinBox()
        self.font_size.setRange(6, 72)
        self.font_size.setValue(12)
        ft.addRow("Tamanho:", self.font_size)

        style_row = QHBoxLayout()
        self.chk_bold = QCheckBox("N")
        self.chk_bold.setStyleSheet("font-weight:bold;")
        self.chk_italic = QCheckBox("I")
        self.chk_italic.setStyleSheet("font-style:italic;")
        self.chk_underline = QCheckBox("S")
        self.chk_underline.setStyleSheet("text-decoration:underline;")
        self.chk_strike = QCheckBox("T")
        self.chk_strike.setStyleSheet("text-decoration:line-through;")
        for c in (self.chk_bold, self.chk_italic, self.chk_underline, self.chk_strike):
            style_row.addWidget(c)
        ft.addRow("Estilo:", style_row)

        self.align_combo = QComboBox()
        self.align_combo.addItems(["left", "center", "right", "justify"])
        ft.addRow("Alinhamento:", self.align_combo)

        self.btn_text_color = QPushButton("Cor do Texto")
        self.btn_text_color.clicked.connect(lambda: self._pick_color("text"))
        ft.addRow("Cor:", self.btn_text_color)
        lay.addWidget(grp_text)

        # Grupo 2: Aparência de Anotação / Forma / Desenho
        grp_style = QGroupBox("Aparência e Revisão")
        fs = QFormLayout(grp_style)

        self.btn_stroke_color = QPushButton("Cor da Borda / Traço")
        self.btn_stroke_color.clicked.connect(lambda: self._pick_color("stroke"))
        fs.addRow("Traço:", self.btn_stroke_color)

        self.btn_fill_color = QPushButton("Cor de Destaque / Fundo")
        self.btn_fill_color.clicked.connect(lambda: self._pick_color("fill"))
        fs.addRow("Preench.:", self.btn_fill_color)

        self.chk_use_fill = QCheckBox("Usar preenchimento em formas")
        self.chk_use_fill.setChecked(False)
        fs.addRow(self.chk_use_fill)

        self.border_width = QDoubleSpinBox()
        self.border_width.setRange(0.5, 12.0)
        self.border_width.setSingleStep(0.5)
        self.border_width.setValue(2.0)
        fs.addRow("Espessura:", self.border_width)

        self.chk_dashed = QCheckBox("Linha tracejada")
        fs.addRow(self.chk_dashed)

        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(15, 100)
        self.opacity_slider.setValue(85)
        self.lbl_opacity = QLabel("85%")
        self.opacity_slider.valueChanged.connect(lambda v: self.lbl_opacity.setText(f"{v}%"))
        op_row = QHBoxLayout()
        op_row.addWidget(self.opacity_slider)
        op_row.addWidget(self.lbl_opacity)
        fs.addRow("Opacidade:", op_row)
        lay.addWidget(grp_style)

        # Grupo 3: Carimbo e Medição
        grp_extra = QGroupBox("Carimbo e Medição")
        fe = QFormLayout(grp_extra)

        self.stamp_combo = QComboBox()
        self.refresh_stamps()
        fe.addRow("Carimbo:", self.stamp_combo)

        self.chk_stamp_dynamic = QCheckBox("Incluir autor e data/hora")
        self.chk_stamp_dynamic.setChecked(True)
        fe.addRow(self.chk_stamp_dynamic)

        self.unit_combo = QComboBox()
        self.unit_combo.addItems(["mm", "cm", "in", "pt"])
        fe.addRow("Unidade:", self.unit_combo)
        lay.addWidget(grp_extra)

        # Grupo 4: Informações da Página Atual
        grp_page = QGroupBox("Página Atual")
        fp = QVBoxLayout(grp_page)
        self.lbl_page_info = QLabel("Nenhum documento aberto.")
        self.lbl_page_info.setWordWrap(True)
        fp.addWidget(self.lbl_page_info)

        qrow = QHBoxLayout()
        b_rl = QPushButton("↺ 90°")
        b_rl.clicked.connect(lambda: self.quick_action_requested.emit("rotate_left"))
        b_rr = QPushButton("↻ 90°")
        b_rr.clicked.connect(lambda: self.quick_action_requested.emit("rotate_right"))
        b_ocr = QPushButton("OCR")
        b_ocr.clicked.connect(lambda: self.quick_action_requested.emit("run_ocr"))
        for b in (b_rl, b_rr, b_ocr):
            qrow.addWidget(b)
        fp.addLayout(qrow)
        lay.addWidget(grp_page)

        lay.addStretch()
        scroll.setWidget(inner)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        self._update_color_swatches()

    def refresh_stamps(self) -> None:
        self.stamp_combo.clear()
        for name in BUILTIN_STAMPS:
            self.stamp_combo.addItem(name, ("builtin", name))
        for custom in list_custom_stamps():
            self.stamp_combo.addItem(f"★ {custom['name']}", ("custom", custom["path"]))

    def refresh_theme(self, theme_name: str) -> None:
        col = "#60A5FA" if theme_name == "dark" else "#EA580C"
        self.lbl_context.setStyleSheet(f"font-weight: 700; color: {col};")

    def set_active_tool(self, tool_id: str) -> None:
        self._active_tool = tool_id
        friendly = {
            "hand": "Mão (Navegar)",
            "select": "Selecionar Texto",
            "edit_text": "Editar Texto Direto",
            "add_text": "Adicionar Texto",
            "add_image": "Adicionar Imagem",
            "add_link": "Adicionar Link",
            "highlight": "Destaque (Marca-texto)",
            "underline": "Sublinhar",
            "strikeout": "Tachado",
            "squiggly": "Linha Ondulada",
            "note": "Nota Autoadesiva",
            "textbox": "Caixa de Texto",
            "typewriter": "Texto Livre",
            "rect": "Retângulo",
            "circle": "Oval / Círculo",
            "arrow": "Seta",
            "cloud": "Nuvem",
            "pencil": "Lápis (Desenho Livre)",
            "eraser": "Borracha",
            "stamp": "Carimbo",
            "signature": "Assinatura Visual",
            "crop_tool": "Recortar Página (Crop)",
            "ocr_area": "Área de OCR",
            "redact_mark": "Marcar para Redação",
            "form_fill": "Preencher Formulário",
        }.get(tool_id, tool_id)
        self.lbl_context.setText(f"Ferramenta: {friendly}")

    def update_page_info(self, session: PDFDocumentSession | None, page_index: int) -> None:
        if session is None or session.page_count == 0 or page_index >= session.page_count:
            self.lbl_page_info.setText("Nenhum documento aberto.")
            return
        page = session.doc[page_index]
        r = page.rect
        w_mm = r.width * 25.4 / 72.0
        h_mm = r.height * 25.4 / 72.0
        self.lbl_page_info.setText(
            f"Página {page_index + 1} de {session.page_count}\n"
            f"Tamanho: {w_mm:.1f} × {h_mm:.1f} mm\n"
            f"Rotação: {page.rotation}°  |  Criptografado: {'Sim' if session.doc.is_encrypted else 'Não'}"
        )

    def _pick_color(self, target: str) -> None:
        current = {"text": self._text_color, "stroke": self._stroke_color, "fill": self._fill_color}[target]
        chosen = QColorDialog.getColor(current, self, "Escolher Cor")
        if chosen.isValid():
            if target == "text":
                self._text_color = chosen
            elif target == "stroke":
                self._stroke_color = chosen
            else:
                self._fill_color = chosen
            self._update_color_swatches()

    def _update_color_swatches(self) -> None:
        def style_for(col: QColor) -> str:
            lum = 0.299 * col.red() + 0.587 * col.green() + 0.114 * col.blue()
            fg = "#0F172A" if lum > 140 else "#FFFFFF"
            return f"background-color: {col.name()}; color: {fg}; font-weight: 600;"

        self.btn_text_color.setStyleSheet(style_for(self._text_color))
        self.btn_stroke_color.setStyleSheet(style_for(self._stroke_color))
        self.btn_fill_color.setStyleSheet(style_for(self._fill_color))

    @staticmethod
    def _qcolor_to_rgb01(c: QColor) -> tuple[float, float, float]:
        return (c.red() / 255.0, c.green() / 255.0, c.blue() / 255.0)

    def get_props(self) -> dict[str, Any]:
        stamp_data = self.stamp_combo.currentData() or ("builtin", "APROVADO")
        return {
            "font_family": self.font_combo.currentText(),
            "font_size": float(self.font_size.value()),
            "bold": self.chk_bold.isChecked(),
            "italic": self.chk_italic.isChecked(),
            "underline": self.chk_underline.isChecked(),
            "strikeout": self.chk_strike.isChecked(),
            "align": self.align_combo.currentText(),
            "text_color": self._qcolor_to_rgb01(self._text_color),
            "stroke_color": self._qcolor_to_rgb01(self._stroke_color),
            "fill_color": self._qcolor_to_rgb01(self._fill_color),
            "use_fill": self.chk_use_fill.isChecked(),
            "border_width": float(self.border_width.value()),
            "dashed": self.chk_dashed.isChecked(),
            "opacity": self.opacity_slider.value() / 100.0,
            "stamp_kind": stamp_data[0],
            "stamp_value": stamp_data[1],
            "stamp_dynamic": self.chk_stamp_dynamic.isChecked(),
            "unit": self.unit_combo.currentText(),
        }

"""Diálogos modulares completos do Editor PDF AA Santos."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from editor_pdf_diego import (
    APP_AUTHOR,
    APP_DESCRIPTION,
    APP_LICENSE,
    APP_NAME,
    APP_VERSION,
    GITHUB_REPO_URL,
)
from editor_pdf_diego.config import AppSettings, PAGE_SIZES_PT
from editor_pdf_diego.core import (
    annot_engine,
    compare_engine,
    edit_engine,
    ocr_engine,
    page_engine,
    security_engine,
)
from editor_pdf_diego.core.document_engine import PDFDocumentSession
from editor_pdf_diego.ui.themes import build_app_icon_pixmap


def _rgb01_to_qcolor(rgb: tuple[float, float, float]) -> QColor:
    return QColor(int(rgb[0] * 255), int(rgb[1] * 255), int(rgb[2] * 255))


def _qcolor_to_rgb01(c: QColor) -> tuple[float, float, float]:
    return (c.red() / 255.0, c.green() / 255.0, c.blue() / 255.0)


# ======================================================================
# 1. EDITOR DE BLOCO DE TEXTO
# ======================================================================
class TextBlockEditorDialog(QDialog):
    def __init__(
        self,
        title: str = "Editar Texto",
        initial_text: str = "",
        font_family: str = "Helvetica",
        font_size: float = 12.0,
        color_rgb: tuple[float, float, float] = (0, 0, 0),
        bold: bool = False,
        italic: bool = False,
        underline: bool = False,
        strikeout: bool = False,
        align: str = "left",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(500, 340)
        self._color = _rgb01_to_qcolor(color_rgb)

        lay = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.font_cb = QComboBox()
        self.font_cb.addItems(["Helvetica", "Arial", "Segoe UI", "Times New Roman", "Courier New"])
        idx = self.font_cb.findText(font_family)
        if idx >= 0:
            self.font_cb.setCurrentIndex(idx)
        self.size_sp = QDoubleSpinBox()
        self.size_sp.setRange(6.0, 96.0)
        self.size_sp.setValue(max(6.0, min(96.0, font_size)))
        self.chk_b = QCheckBox("Negrito")
        self.chk_b.setChecked(bold)
        self.chk_i = QCheckBox("Itálico")
        self.chk_i.setChecked(italic)
        self.chk_u = QCheckBox("Subl.")
        self.chk_u.setChecked(underline)
        self.chk_s = QCheckBox("Tach.")
        self.chk_s.setChecked(strikeout)
        self.align_cb = QComboBox()
        self.align_cb.addItems(["left", "center", "right", "justify"])
        self.align_cb.setCurrentText(align)
        self.btn_col = QPushButton("Cor")
        self.btn_col.clicked.connect(self._pick)
        self._sync_color()

        for w in (self.font_cb, self.size_sp, self.chk_b, self.chk_i, self.chk_u, self.chk_s, self.align_cb, self.btn_col):
            bar.addWidget(w)
        lay.addLayout(bar)

        self.editor = QPlainTextEdit(initial_text)
        lay.addWidget(self.editor, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _pick(self) -> None:
        c = QColorDialog.getColor(self._color, self, "Cor do Texto")
        if c.isValid():
            self._color = c
            self._sync_color()

    def _sync_color(self) -> None:
        self.btn_col.setStyleSheet(f"background:{self._color.name()}; color:#fff; font-weight:600;")

    def get_values(self) -> dict[str, Any]:
        return {
            "text": self.editor.toPlainText(),
            "font_family": self.font_cb.currentText(),
            "font_size": float(self.size_sp.value()),
            "color_rgb": _qcolor_to_rgb01(self._color),
            "bold": self.chk_b.isChecked(),
            "italic": self.chk_i.isChecked(),
            "underline": self.chk_u.isChecked(),
            "strikeout": self.chk_s.isChecked(),
            "align": self.align_cb.currentText(),
        }


# ======================================================================
# 2. MARCA D'ÁGUA, PLANO DE FUNDO, CABEÇALHO/RODAPÉ E BATES
# ======================================================================
class WatermarkDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Marca d'Água — {APP_NAME}")
        self.resize(440, 340)
        self.remove_requested = False
        self._color = QColor("#64748B")

        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.txt_edit = QLineEdit("CONFIDENCIAL")
        form.addRow("Texto:", self.txt_edit)

        img_row = QHBoxLayout()
        self.img_edit = QLineEdit()
        self.img_edit.setPlaceholderText("Opcional: caminho de imagem PNG/JPG")
        btn_img = QPushButton("Procurar...")
        btn_img.clicked.connect(self._browse_img)
        img_row.addWidget(self.img_edit)
        img_row.addWidget(btn_img)
        form.addRow("Ou Imagem:", img_row)

        self.size_sp = QSpinBox()
        self.size_sp.setRange(12, 140)
        self.size_sp.setValue(48)
        form.addRow("Tamanho Fonte:", self.size_sp)

        self.angle_sp = QSpinBox()
        self.angle_sp.setRange(-180, 180)
        self.angle_sp.setValue(45)
        form.addRow("Ângulo (°):", self.angle_sp)

        self.opacity_sp = QDoubleSpinBox()
        self.opacity_sp.setRange(0.05, 1.0)
        self.opacity_sp.setSingleStep(0.05)
        self.opacity_sp.setValue(0.30)
        form.addRow("Opacidade:", self.opacity_sp)

        self.btn_col = QPushButton("Escolher Cor")
        self.btn_col.clicked.connect(self._pick_col)
        form.addRow("Cor do Texto:", self.btn_col)

        self.chk_tile = QCheckBox("Repetir em mosaico na página")
        self.chk_under = QCheckBox("Posicionar atrás do conteúdo (underlay)")
        self.range_edit = QLineEdit("todas")
        form.addRow(self.chk_tile)
        form.addRow(self.chk_under)
        form.addRow("Páginas:", self.range_edit)
        lay.addLayout(form)

        row = QHBoxLayout()
        btn_rem = QPushButton("Remover Marcas d'Água Existentes")
        btn_rem.setProperty("class", "DangerBtn")
        btn_rem.clicked.connect(self._on_remove)
        row.addWidget(btn_rem)
        row.addStretch()
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        row.addWidget(btns)
        lay.addLayout(row)

    def _browse_img(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(self, "Selecionar Imagem", "", "Imagens (*.png *.jpg *.jpeg *.bmp *.webp)")
        if fp:
            self.img_edit.setText(fp)

    def _pick_col(self) -> None:
        c = QColorDialog.getColor(self._color, self, "Cor da Marca d'Água")
        if c.isValid():
            self._color = c

    def _on_remove(self) -> None:
        self.remove_requested = True
        self.accept()

    def get_values(self) -> dict[str, Any]:
        return {
            "text": self.txt_edit.text().strip(),
            "image_path": self.img_edit.text().strip() or None,
            "font_size": float(self.size_sp.value()),
            "color_rgb": _qcolor_to_rgb01(self._color),
            "opacity": float(self.opacity_sp.value()),
            "angle": float(self.angle_sp.value()),
            "tile": self.chk_tile.isChecked(),
            "overlay": not self.chk_under.isChecked(),
            "page_range": self.range_edit.text().strip(),
        }


class BackgroundDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Plano de Fundo da Página")
        self.remove_requested = False
        self._color = QColor("#FFFBEB")

        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.btn_col = QPushButton("Cor Sólida de Fundo")
        self.btn_col.setStyleSheet(f"background:{self._color.name()};")
        self.btn_col.clicked.connect(self._pick_col)
        form.addRow("Cor:", self.btn_col)

        img_row = QHBoxLayout()
        self.img_edit = QLineEdit()
        btn_b = QPushButton("Imagem...")
        btn_b.clicked.connect(self._browse)
        img_row.addWidget(self.img_edit)
        img_row.addWidget(btn_b)
        form.addRow("Ou Imagem:", img_row)

        self.opacity_sp = QDoubleSpinBox()
        self.opacity_sp.setRange(0.05, 1.0)
        self.opacity_sp.setValue(0.85)
        form.addRow("Opacidade:", self.opacity_sp)
        self.range_edit = QLineEdit("todas")
        form.addRow("Páginas:", self.range_edit)
        lay.addLayout(form)

        row = QHBoxLayout()
        btn_rem = QPushButton("Remover Plano de Fundo")
        btn_rem.setProperty("class", "DangerBtn")
        btn_rem.clicked.connect(self._on_remove)
        row.addWidget(btn_rem)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        row.addWidget(btns)
        lay.addLayout(row)

    def _pick_col(self) -> None:
        c = QColorDialog.getColor(self._color, self, "Cor de Fundo")
        if c.isValid():
            self._color = c
            self.btn_col.setStyleSheet(f"background:{c.name()};")

    def _browse(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(self, "Imagem de Fundo", "", "Imagens (*.png *.jpg *.jpeg *.bmp)")
        if fp:
            self.img_edit.setText(fp)

    def _on_remove(self) -> None:
        self.remove_requested = True
        self.accept()

    def get_values(self) -> dict[str, Any]:
        img = self.img_edit.text().strip() or None
        return {
            "color_rgb": None if img else _qcolor_to_rgb01(self._color),
            "image_path": img,
            "opacity": float(self.opacity_sp.value()),
            "page_range": self.range_edit.text().strip(),
        }


class HeaderFooterDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Cabeçalho e Rodapé")
        self.resize(520, 360)
        self.remove_requested = False

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Macros disponíveis: <<Página>>, <<Total>>, <<Data>>, <<Arquivo>>"))
        form = QFormLayout()
        self.tl = QLineEdit()
        self.tc = QLineEdit()
        self.tr = QLineEdit("<<Data>>")
        self.bl = QLineEdit("<<Arquivo>>")
        self.bc = QLineEdit("Página <<Página>> de <<Total>>")
        self.br = QLineEdit()
        form.addRow("Topo Esquerda:", self.tl)
        form.addRow("Topo Centro:", self.tc)
        form.addRow("Topo Direita:", self.tr)
        form.addRow("Rodapé Esquerda:", self.bl)
        form.addRow("Rodapé Centro:", self.bc)
        form.addRow("Rodapé Direita:", self.br)
        self.size_sp = QDoubleSpinBox()
        self.size_sp.setRange(6.0, 24.0)
        self.size_sp.setValue(9.5)
        form.addRow("Tamanho Fonte:", self.size_sp)
        self.range_edit = QLineEdit("todas")
        form.addRow("Páginas:", self.range_edit)
        lay.addLayout(form)

        row = QHBoxLayout()
        btn_rem = QPushButton("Remover Existentes")
        btn_rem.setProperty("class", "DangerBtn")
        btn_rem.clicked.connect(self._on_remove)
        row.addWidget(btn_rem)
        row.addStretch()
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        row.addWidget(btns)
        lay.addLayout(row)

    def _on_remove(self) -> None:
        self.remove_requested = True
        self.accept()

    def get_values(self) -> dict[str, Any]:
        return {
            "top_left": self.tl.text(),
            "top_center": self.tc.text(),
            "top_right": self.tr.text(),
            "bottom_left": self.bl.text(),
            "bottom_center": self.bc.text(),
            "bottom_right": self.br.text(),
            "font_size": float(self.size_sp.value()),
            "page_range": self.range_edit.text().strip(),
        }


class BatesDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Numeração de Bates")
        self.remove_requested = False

        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.prefix = QLineEdit("DOC-")
        self.suffix = QLineEdit("")
        self.digits = QSpinBox()
        self.digits.setRange(1, 12)
        self.digits.setValue(6)
        self.start_num = QSpinBox()
        self.start_num.setRange(1, 9_999_999)
        self.start_num.setValue(1)
        self.pos_cb = QComboBox()
        self.pos_cb.addItems(["bottom_right", "bottom_center", "bottom_left", "top_right", "top_center", "top_left"])
        self.size_sp = QDoubleSpinBox()
        self.size_sp.setRange(6.0, 24.0)
        self.size_sp.setValue(10.0)
        form.addRow("Prefixo:", self.prefix)
        form.addRow("Sufixo:", self.suffix)
        form.addRow("Nº de Dígitos:", self.digits)
        form.addRow("Número Inicial:", self.start_num)
        form.addRow("Posição:", self.pos_cb)
        form.addRow("Tamanho Fonte:", self.size_sp)
        lay.addLayout(form)

        row = QHBoxLayout()
        btn_rem = QPushButton("Remover Bates")
        btn_rem.setProperty("class", "DangerBtn")
        btn_rem.clicked.connect(self._on_remove)
        row.addWidget(btn_rem)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        row.addWidget(btns)
        lay.addLayout(row)

    def _on_remove(self) -> None:
        self.remove_requested = True
        self.accept()

    def get_values(self) -> dict[str, Any]:
        return {
            "prefix": self.prefix.text(),
            "suffix": self.suffix.text(),
            "digits": self.digits.value(),
            "start_number": self.start_num.value(),
            "position": self.pos_cb.currentText(),
            "font_size": float(self.size_sp.value()),
        }


# ======================================================================
# 3. PAD DE ASSINATURA MANUSCRITA / DIGITADA / IMAGEM
# ======================================================================
class _DrawPadWidget(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(460, 170)
        self._img = QImage(460, 170, QImage.Format.Format_ARGB32)
        self._img.fill(Qt.GlobalColor.transparent)
        self._last_pt: QPoint | None = None
        self._pen_color = QColor("#0F172A")

    def clear(self) -> None:
        self._img.fill(Qt.GlobalColor.transparent)
        self.update()

    def set_pen_color(self, c: QColor) -> None:
        self._pen_color = c

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._last_pt = event.position().toPoint()

    def mouseMoveEvent(self, event) -> None:
        if self._last_pt is not None:
            cur = event.position().toPoint()
            p = QPainter(self._img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(self._pen_color, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawLine(self._last_pt, cur)
            p.end()
            self._last_pt = cur
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        self._last_pt = None

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#FFFFFF"))
        p.setPen(QPen(QColor("#CBD5E1"), 1, Qt.PenStyle.DashLine))
        p.drawRect(self.rect().adjusted(1, 1, -2, -2))
        p.drawLine(24, self.height() - 28, self.width() - 24, self.height() - 28)
        p.drawImage(0, 0, self._img)
        p.end()

    def to_png_bytes(self) -> bytes:
        from PySide6.QtCore import QBuffer, QIODevice

        qbuf = QBuffer()
        qbuf.open(QIODevice.OpenModeFlag.WriteOnly)
        self._img.save(qbuf, "PNG")
        return bytes(qbuf.data())


class SignaturePadDialog(QDialog):
    """Cria ou seleciona assinatura manuscrita/digitada/imagem para aplicar no PDF."""

    def __init__(self, default_name: str = "Diego", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Assinatura Manuscrita e Visual")
        self.resize(520, 380)
        self.selected_png_bytes: bytes | None = None
        self._color = QColor("#0F172A")

        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()

        # Aba 1: Desenhar
        tab_draw = QWidget()
        dl = QVBoxLayout(tab_draw)
        self.pad = _DrawPadWidget()
        dl.addWidget(self.pad)
        drow = QHBoxLayout()
        btn_clr = QPushButton("Limpar")
        btn_clr.clicked.connect(self.pad.clear)
        btn_col = QPushButton("Cor da Tinta")
        btn_col.clicked.connect(self._pick_col)
        drow.addWidget(btn_clr)
        drow.addWidget(btn_col)
        drow.addStretch()
        dl.addLayout(drow)
        self.tabs.addTab(tab_draw, "Desenhar")

        # Aba 2: Digitar
        tab_type = QWidget()
        tl = QVBoxLayout(tab_type)
        self.type_edit = QLineEdit(default_name)
        self.type_edit.setPlaceholderText("Digite seu nome para gerar assinatura caligráfica")
        tl.addWidget(QLabel("Nome na Assinatura:"))
        tl.addWidget(self.type_edit)
        self.type_preview = QLabel()
        self.type_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.type_preview.setMinimumHeight(120)
        self.type_edit.textChanged.connect(self._refresh_typed_preview)
        tl.addWidget(self.type_preview)
        self.tabs.addTab(tab_type, "Digitar")

        # Aba 3: Imagem
        tab_img = QWidget()
        il = QVBoxLayout(tab_img)
        irow = QHBoxLayout()
        self.img_path_edit = QLineEdit()
        btn_pick = QPushButton("Selecionar Imagem...")
        btn_pick.clicked.connect(self._pick_img)
        irow.addWidget(self.img_path_edit)
        irow.addWidget(btn_pick)
        il.addLayout(irow)
        self.chk_rm_bg = QCheckBox("Remover fundo branco automaticamente")
        self.chk_rm_bg.setChecked(True)
        il.addWidget(self.chk_rm_bg)
        il.addStretch()
        self.tabs.addTab(tab_img, "Imagem")

        # Aba 4: Salvas
        tab_saved = QWidget()
        sl = QVBoxLayout(tab_saved)
        self.saved_list = QListWidget()
        for s in annot_engine.list_visual_signatures():
            it = QListWidgetItem(s["name"])
            it.setData(Qt.ItemDataRole.UserRole, s["path"])
            self.saved_list.addItem(it)
        sl.addWidget(self.saved_list)
        self.tabs.addTab(tab_saved, "Minhas Assinaturas")

        lay.addWidget(self.tabs)

        save_row = QHBoxLayout()
        self.chk_save = QCheckBox("Salvar assinatura na biblioteca local como:")
        self.chk_save.setChecked(True)
        self.save_name = QLineEdit(f"Assinatura_{default_name}")
        save_row.addWidget(self.chk_save)
        save_row.addWidget(self.save_name)
        lay.addLayout(save_row)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self._on_ok)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        self._refresh_typed_preview()

    def _pick_col(self) -> None:
        c = QColorDialog.getColor(self._color, self, "Cor da Assinatura")
        if c.isValid():
            self._color = c
            self.pad.set_pen_color(c)
            self._refresh_typed_preview()

    def _pick_img(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(self, "Imagem de Assinatura", "", "Imagens (*.png *.jpg *.jpeg *.bmp)")
        if fp:
            self.img_path_edit.setText(fp)

    def _refresh_typed_preview(self) -> None:
        name = self.type_edit.text().strip() or "Diego"
        png = annot_engine.create_typed_signature_png(name, (self._color.red(), self._color.green(), self._color.blue()))
        pm = QPixmap()
        pm.loadFromData(png, "PNG")
        self.type_preview.setPixmap(pm.scaledToHeight(100, Qt.TransformationMode.SmoothTransformation))

    def _on_ok(self) -> None:
        idx = self.tabs.currentIndex()
        if idx == 0:
            png = self.pad.to_png_bytes()
        elif idx == 1:
            name = self.type_edit.text().strip() or "Diego"
            png = annot_engine.create_typed_signature_png(name, (self._color.red(), self._color.green(), self._color.blue()))
        elif idx == 2:
            fp = self.img_path_edit.text().strip()
            if not fp or not Path(fp).exists():
                QMessageBox.warning(self, "Assinatura", "Selecione um arquivo de imagem válido.")
                return
            png = annot_engine.remove_white_background(fp) if self.chk_rm_bg.isChecked() else Path(fp).read_bytes()
        else:
            cur = self.saved_list.currentItem()
            if not cur:
                QMessageBox.warning(self, "Assinatura", "Selecione uma assinatura salva.")
                return
            png = Path(cur.data(Qt.ItemDataRole.UserRole)).read_bytes()

        if idx in (0, 1, 2) and self.chk_save.isChecked():
            annot_engine.save_visual_signature(self.save_name.text().strip() or "Assinatura", png)
        self.selected_png_bytes = png
        self.accept()


# ======================================================================
# 4. CARIMBO PERSONALIZADO
# ======================================================================
class CustomStampDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Criar Carimbo Personalizado")
        self._color = QColor("#1D4ED8")

        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name_edit = QLineEdit("MEU CARIMBO")
        self.text_edit = QLineEdit("CONFERIDO")
        self.btn_col = QPushButton("Cor do Carimbo")
        self.btn_col.clicked.connect(self._pick)
        img_row = QHBoxLayout()
        self.img_edit = QLineEdit()
        self.img_edit.setPlaceholderText("Opcional: importar imagem PNG/JPG")
        btn_b = QPushButton("Procurar...")
        btn_b.clicked.connect(self._browse)
        img_row.addWidget(self.img_edit)
        img_row.addWidget(btn_b)
        form.addRow("Nome:", self.name_edit)
        form.addRow("Texto:", self.text_edit)
        form.addRow("Cor:", self.btn_col)
        form.addRow("Ou Imagem:", img_row)
        lay.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _pick(self) -> None:
        c = QColorDialog.getColor(self._color, self, "Cor")
        if c.isValid():
            self._color = c

    def _browse(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(self, "Imagem de Carimbo", "", "Imagens (*.png *.jpg *.jpeg *.bmp)")
        if fp:
            self.img_edit.setText(fp)

    def save_stamp(self) -> str:
        return annot_engine.save_custom_stamp(
            name=self.name_edit.text().strip() or "Carimbo",
            text=self.text_edit.text().strip() or self.name_edit.text().strip(),
            color_rgb_255=(self._color.red(), self._color.green(), self._color.blue()),
            image_path=self.img_edit.text().strip() or None,
        )


# ======================================================================
# 5. DIVIDIR & MESCLAR PDFs
# ======================================================================
class SplitDialog(QDialog):
    def __init__(self, total_pages: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Dividir PDF (Split)")
        self.resize(440, 260)

        lay = QVBoxLayout(self)
        self.rb_count = QRadioButton("Por número fixo de páginas por arquivo:")
        self.rb_count.setChecked(True)
        self.sp_pages = QSpinBox()
        self.sp_pages.setRange(1, max(1, total_pages))
        self.sp_pages.setValue(max(1, min(2, total_pages)))

        self.rb_size = QRadioButton("Por tamanho máximo aproximado (MB):")
        self.sp_mb = QDoubleSpinBox()
        self.sp_mb.setRange(0.2, 500.0)
        self.sp_mb.setValue(5.0)

        self.rb_bm = QRadioButton("Por marcadores de 1º nível (Bookmarks)")
        self.rb_ranges = QRadioButton("Por intervalos personalizados (ex.: 1-2; 3-5; 6):")
        self.ranges_edit = QLineEdit(f"1-{max(1, total_pages // 2)}; {min(total_pages, total_pages // 2 + 1)}-{total_pages}")

        for w in (self.rb_count, self.sp_pages, self.rb_size, self.sp_mb, self.rb_bm, self.rb_ranges, self.ranges_edit):
            lay.addWidget(w)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def get_values(self) -> dict[str, Any]:
        if self.rb_count.isChecked():
            return {"mode": "count", "pages": self.sp_pages.value()}
        if self.rb_size.isChecked():
            return {"mode": "size", "max_mb": float(self.sp_mb.value())}
        if self.rb_bm.isChecked():
            return {"mode": "bookmarks"}
        return {"mode": "ranges", "ranges": [s.strip() for s in self.ranges_edit.text().split(";") if s.strip()]}


class SmartSplitDialog(QDialog):
    """Dividir PDF renomeando cada arquivo automaticamente pelo Nome ou CPF/CNPJ encontrado na página."""

    def __init__(self, session: PDFDocumentSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Dividir PDF por Nome / CPF (Holerites, Informes e Guias)")
        self.resize(650, 500)
        self.session = session

        lay = QVBoxLayout(self)
        info = QLabel(
            "Separa um PDF com vários documentos (ex.: 30 Informes ou Holerites) e renomeia cada arquivo "
            "automaticamente pelo Nome ou CPF/CNPJ lido na própria página."
        )
        info.setWordWrap(True)
        lay.addWidget(info)

        form = QFormLayout()
        self.split_mode_cb = QComboBox()
        self.split_mode_cb.addItem("Por número fixo de páginas (ex.: 1 pág. por pessoa)", "per_n_pages")
        self.split_mode_cb.addItem("Quebrar toda vez que encontrar palavra-chave", "keyword")
        self.sp_pages = QSpinBox()
        self.sp_pages.setRange(1, max(1, session.page_count))
        self.sp_pages.setValue(1)
        self.ed_keyword = QLineEdit()
        self.ed_keyword.setPlaceholderText("Ex.: Comprovante de Rendimentos ou Recibo de Pagamento")

        self.naming_cb = QComboBox()
        self.naming_cb.addItem("Automático (Nome + CPF/CNPJ encontrado)", "auto_name_cpf")
        self.naming_cb.addItem("Apenas CPF / CNPJ", "cpf_cnpj")
        self.naming_cb.addItem("Texto após rótulo personalizado", "after_label")
        self.naming_cb.addItem("Prefixo + Numeração sequencial", "prefix_seq")

        self.ed_label = QLineEdit()
        self.ed_label.setPlaceholderText("Opcional — ex.: Nome Completo, Funcionário, Beneficiário")
        self.ed_prefix = QLineEdit()
        self.ed_prefix.setPlaceholderText("Opcional — ex.: Informe_2026 ou Holerite_12-2026")

        form.addRow("Como dividir:", self.split_mode_cb)
        form.addRow("Páginas por arquivo:", self.sp_pages)
        form.addRow("Palavra-chave (opcional):", self.ed_keyword)
        form.addRow("Regra de nome:", self.naming_cb)
        form.addRow("Rótulo do nome:", self.ed_label)
        form.addRow("Prefixo (opcional):", self.ed_prefix)
        lay.addLayout(form)

        self.preview_table = QTableWidget(0, 2)
        self.preview_table.setHorizontalHeaderLabels(["Páginas", "Nome do arquivo que será gerado"])
        self.preview_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.preview_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.preview_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(QLabel("Pré-visualização dos arquivos:"))
        lay.addWidget(self.preview_table, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("Escolher Pasta e Dividir")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

        for sig in (
            self.split_mode_cb.currentIndexChanged,
            self.sp_pages.valueChanged,
            self.ed_keyword.textChanged,
            self.naming_cb.currentIndexChanged,
            self.ed_label.textChanged,
            self.ed_prefix.textChanged,
        ):
            sig.connect(self.refresh_preview)
        self.refresh_preview()

    def get_values(self) -> dict[str, Any]:
        return {
            "split_mode": str(self.split_mode_cb.currentData()),
            "pages_per_file": self.sp_pages.value(),
            "keyword": self.ed_keyword.text().strip(),
            "naming_mode": str(self.naming_cb.currentData()),
            "custom_label": self.ed_label.text().strip(),
            "prefix": self.ed_prefix.text().strip(),
        }

    def refresh_preview(self) -> None:
        v = self.get_values()
        is_kw = v["split_mode"] == "keyword"
        self.sp_pages.setEnabled(not is_kw)
        self.ed_keyword.setEnabled(is_kw)
        plan = page_engine.plan_smart_split(self.session.doc, **v)
        self.preview_table.setRowCount(len(plan))
        for r, item in enumerate(plan):
            pgs = item["pages"]
            pg_txt = f"Pág. {pgs[0] + 1}" if len(pgs) == 1 else f"Págs. {pgs[0] + 1}–{pgs[-1] + 1}"
            self.preview_table.setItem(r, 0, QTableWidgetItem(pg_txt))
            self.preview_table.setItem(r, 1, QTableWidgetItem(item["filename"]))


class FavoriteStampsDialog(QDialog):
    """Gerenciador e seletor rápido de Carimbos e Assinaturas Favoritos em 1 clique."""

    def __init__(self, settings: AppSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Carimbos e Assinaturas Favoritos (1 Clique)")
        self.resize(520, 380)
        self.settings = settings
        self.selected_stamp: dict[str, Any] | None = None
        self._new_color = QColor("#EA580C")

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Selecione um carimbo salvo para aplicar na página ou crie um novo perfil reutilizável (ex.: CRC / AA Santos):"))

        self.list_w = QListWidget()
        self.list_w.itemDoubleClicked.connect(self._apply_selected)
        lay.addWidget(self.list_w, 1)

        add_box = QGroupBox("Novo Perfil Favorito")
        af = QFormLayout(add_box)
        self.ed_name = QLineEdit()
        self.ed_name.setPlaceholderText("Ex.: AA SANTOS — CRC/SP")
        self.ed_text = QLineEdit()
        self.ed_text.setPlaceholderText("Texto do carimbo (use \\n para 2 linhas)")
        self.chk_dyn = QCheckBox("Incluir data e autor automaticamente")
        self.chk_dyn.setChecked(True)

        row_opt = QHBoxLayout()
        self.btn_col = QPushButton("Cor")
        self.btn_col.clicked.connect(self._pick_color)
        self.ed_img = QLineEdit()
        self.ed_img.setPlaceholderText("Opcional: PNG de assinatura/carimbo")
        btn_img = QPushButton("Imagem...")
        btn_img.clicked.connect(self._browse_img)
        btn_add = QPushButton("+ Salvar Favorito")
        btn_add.clicked.connect(self._add_profile)
        for w in (self.btn_col, self.ed_img, btn_img, btn_add):
            row_opt.addWidget(w)

        af.addRow("Nome:", self.ed_name)
        af.addRow("Texto:", self.ed_text)
        af.addRow(self.chk_dyn)
        af.addRow("Estilo/Img:", row_opt)
        lay.addWidget(add_box)

        bottom = QHBoxLayout()
        btn_del = QPushButton("Remover Selecionado")
        btn_del.clicked.connect(self._remove_selected)
        btn_use = QPushButton("Aplicar na Página")
        btn_use.setProperty("class", "PrimaryBtn")
        btn_use.clicked.connect(self._apply_selected)
        btn_close = QPushButton("Fechar")
        btn_close.clicked.connect(self.reject)
        bottom.addWidget(btn_del)
        bottom.addStretch()
        bottom.addWidget(btn_use)
        bottom.addWidget(btn_close)
        lay.addLayout(bottom)

        self._reload()

    def _reload(self) -> None:
        self.list_w.clear()
        for st in self.settings.get_favorite_stamps():
            tag = "[Imagem]" if st.get("image_path") else ("[Data+Autor]" if st.get("dynamic") else "[Texto]")
            it = QListWidgetItem(f"{st.get('name')}  {tag}")
            it.setData(Qt.ItemDataRole.UserRole, st)
            self.list_w.addItem(it)
        if self.list_w.count() > 0:
            self.list_w.setCurrentRow(0)

    def _pick_color(self) -> None:
        c = QColorDialog.getColor(self._new_color, self, "Cor do Carimbo")
        if c.isValid():
            self._new_color = c

    def _browse_img(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(self, "Selecionar Imagem PNG/JPG", self.settings.get_last_dir("pdf"), "Imagens (*.png *.jpg *.jpeg *.bmp)")
        if fp:
            self.ed_img.setText(fp)

    def _add_profile(self) -> None:
        name = self.ed_name.text().strip()
        text = self.ed_text.text().strip().replace("\\n", "\n")
        img = self.ed_img.text().strip()
        if not name and not text and not img:
            return
        self.settings.add_favorite_stamp(
            name=name or text.splitlines()[0],
            text=text or name,
            color_rgb=(self._new_color.red(), self._new_color.green(), self._new_color.blue()),
            dynamic=self.chk_dyn.isChecked(),
            image_path=img,
        )
        self.ed_name.clear()
        self.ed_text.clear()
        self.ed_img.clear()
        self._reload()

    def _remove_selected(self) -> None:
        it = self.list_w.currentItem()
        if not it:
            return
        st = it.data(Qt.ItemDataRole.UserRole)
        self.settings.remove_favorite_stamp(str(st.get("name") or ""))
        self._reload()

    def _apply_selected(self) -> None:
        it = self.list_w.currentItem()
        if not it:
            return
        self.selected_stamp = dict(it.data(Qt.ItemDataRole.UserRole))
        self.accept()


class MergeDialog(QDialog):
    def __init__(self, initial_files: list[str] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Mesclar / Combinar PDFs e Imagens")
        self.resize(560, 400)

        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        btn_add = QPushButton("+ Adicionar Arquivos...")
        btn_add.clicked.connect(self._add_files)
        btn_up = QPushButton("↑ Subir")
        btn_up.clicked.connect(lambda: self._move(-1))
        btn_dn = QPushButton("↓ Descer")
        btn_dn.clicked.connect(lambda: self._move(1))
        btn_rm = QPushButton("Remover")
        btn_rm.clicked.connect(self._remove)
        for b in (btn_add, btn_up, btn_dn, btn_rm):
            top.addWidget(b)
        top.addStretch()
        lay.addLayout(top)

        self.list_w = QListWidget()
        for fp in initial_files or []:
            self.list_w.addItem(fp)
        lay.addWidget(self.list_w, 1)

        self.chk_bm = QCheckBox("Gerar marcadores (bookmarks) automaticamente com o nome de cada arquivo")
        self.chk_bm.setChecked(True)
        lay.addWidget(self.chk_bm)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _add_files(self) -> None:
        fps, _ = QFileDialog.getOpenFileNames(
            self, "Selecionar PDFs ou Imagens", "", "PDF e Imagens (*.pdf *.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp)"
        )
        for fp in fps:
            self.list_w.addItem(fp)

    def _move(self, delta: int) -> None:
        r = self.list_w.currentRow()
        if r < 0:
            return
        nr = r + delta
        if 0 <= nr < self.list_w.count():
            item = self.list_w.takeItem(r)
            self.list_w.insertItem(nr, item)
            self.list_w.setCurrentRow(nr)

    def _remove(self) -> None:
        r = self.list_w.currentRow()
        if r >= 0:
            self.list_w.takeItem(r)

    def get_files(self) -> tuple[list[str], bool]:
        return ([self.list_w.item(i).text() for i in range(self.list_w.count())], self.chk_bm.isChecked())


# ======================================================================
# 6. OCR, CRIPTOGRAFIA, SMART REDACT, ASSINATURA DIGITAL, COMPRESSÃO
# ======================================================================
class OcrDialog(QDialog):
    def __init__(self, total_pages: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("OCR — Reconhecimento Óptico de Caracteres (Offline)")
        self.resize(450, 300)

        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.range_edit = QLineEdit("todas")
        form.addRow(f"Páginas (1-{total_pages} ou 'todas'):", self.range_edit)

        self.lang_cb = QComboBox()
        self.lang_cb.addItems(["Português (pt)", "Inglês (en)", "Espanhol (es)"])
        form.addRow("Idioma:", self.lang_cb)

        self.engine_cb = QComboBox()
        self.engine_cb.addItem("RapidOCR ONNX (Offline Embarcado — Recomendado)", "rapidocr")
        if ocr_engine.is_tesseract_available():
            self.engine_cb.addItem("Tesseract OCR (Sistema)", "tesseract")
        form.addRow("Motor OCR:", self.engine_cb)

        self.dpi_sp = QSpinBox()
        self.dpi_sp.setRange(150, 400)
        self.dpi_sp.setValue(220)
        form.addRow("Qualidade (DPI):", self.dpi_sp)

        self.mode_cb = QComboBox()
        self.mode_cb.addItems(
            [
                "PDF Pesquisável (camada de texto invisível preservando layout original)",
                "Exportar texto reconhecido para .TXT",
                "Exportar texto reconhecido para Word (.DOCX)",
            ]
        )
        form.addRow("Modo de Saída:", self.mode_cb)

        self.chk_enhance = QCheckBox("Aprimorar contraste e nitidez antes do OCR")
        self.chk_enhance.setChecked(True)
        self.chk_deskew = QCheckBox("Corrigir inclinação automaticamente (Deskew)")
        form.addRow(self.chk_enhance)
        form.addRow(self.chk_deskew)
        lay.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def get_values(self) -> dict[str, Any]:
        lang_map = {0: "pt", 1: "en", 2: "es"}
        return {
            "page_range": self.range_edit.text().strip(),
            "language": lang_map.get(self.lang_cb.currentIndex(), "pt"),
            "engine": self.engine_cb.currentData(),
            "dpi": self.dpi_sp.value(),
            "mode_index": self.mode_cb.currentIndex(),
            "enhance": self.chk_enhance.isChecked(),
            "deskew": self.chk_deskew.isChecked(),
        }


class EncryptDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Criptografia AES-256 e Permissões")
        self.resize(440, 340)

        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.user_pw = QLineEdit()
        self.user_pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.user_pw.setPlaceholderText("Opcional: senha exigida para abrir o PDF")
        self.owner_pw = QLineEdit()
        self.owner_pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.owner_pw.setPlaceholderText("Opcional: senha para alterar permissões")
        form.addRow("Senha de Abertura:", self.user_pw)
        form.addRow("Senha de Permissões:", self.owner_pw)
        lay.addLayout(form)

        grp = QGroupBox("Permissões do Documento")
        gl = QVBoxLayout(grp)
        self.chk_print_hq = QCheckBox("Permitir impressão em alta resolução")
        self.chk_print_hq.setChecked(True)
        self.chk_copy = QCheckBox("Permitir copiar texto e imagens")
        self.chk_copy.setChecked(False)
        self.chk_modify = QCheckBox("Permitir modificar conteúdo do documento")
        self.chk_annot = QCheckBox("Permitir adicionar comentários e anotações")
        self.chk_annot.setChecked(True)
        self.chk_forms = QCheckBox("Permitir preencher formulários e assinar")
        self.chk_forms.setChecked(True)
        self.chk_assemble = QCheckBox("Permitir inserir, girar e excluir páginas")
        for c in (self.chk_print_hq, self.chk_copy, self.chk_modify, self.chk_annot, self.chk_forms, self.chk_assemble):
            gl.addWidget(c)
        lay.addWidget(grp)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def get_values(self) -> dict[str, Any]:
        perms = security_engine.build_permissions_flags(
            allow_print_high=self.chk_print_hq.isChecked(),
            allow_print_low=self.chk_print_hq.isChecked(),
            allow_copy=self.chk_copy.isChecked(),
            allow_modify=self.chk_modify.isChecked(),
            allow_annotate=self.chk_annot.isChecked(),
            allow_forms=self.chk_forms.isChecked(),
            allow_assemble=self.chk_assemble.isChecked(),
        )
        return {
            "user_password": self.user_pw.text(),
            "owner_password": self.owner_pw.text(),
            "permissions": perms,
        }


class SmartRedactDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Pesquisar e Redigir (Tarja Preta Inteligente)")
        self.resize(450, 340)

        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.query_edit = QLineEdit()
        self.query_edit.setPlaceholderText("Palavra ou frase exata para ocultar")
        self.regex_edit = QLineEdit()
        self.regex_edit.setPlaceholderText("Expressão regular opcional (ex.: \\b\\d{6}\\b)")
        self.overlay_edit = QLineEdit("CONFIDENCIAL")
        form.addRow("Texto exato:", self.query_edit)
        form.addRow("Regex customizada:", self.regex_edit)
        form.addRow("Texto sobre a tarja:", self.overlay_edit)
        lay.addLayout(form)

        grp = QGroupBox("Detecção Automática de Dados Sensíveis (LGPD / Brasil)")
        gl = QVBoxLayout(grp)
        self.preset_checks: dict[str, QCheckBox] = {}
        for pname in security_engine.SMART_REDACT_PRESETS:
            cb = QCheckBox(pname)
            self.preset_checks[pname] = cb
            gl.addWidget(cb)
        lay.addWidget(grp)

        self.chk_apply_now = QCheckBox("Aplicar redação definitivamente agora (irreversível)")
        self.chk_apply_now.setChecked(False)
        lay.addWidget(self.chk_apply_now)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def get_values(self) -> dict[str, Any]:
        return {
            "query": self.query_edit.text().strip(),
            "regex": self.regex_edit.text().strip() or None,
            "presets": [k for k, cb in self.preset_checks.items() if cb.isChecked()],
            "overlay_text": self.overlay_edit.text().strip(),
            "apply_now": self.chk_apply_now.isChecked(),
        }


class DigitalSignDialog(QDialog):
    def __init__(self, total_pages: int, default_author: str = "Diego", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Assinatura Digital Criptográfica (PKCS#12 / A1)")
        self.resize(490, 350)
        self._default_author = default_author

        lay = QVBoxLayout(self)
        form = QFormLayout()

        pfx_row = QHBoxLayout()
        self.pfx_edit = QLineEdit()
        self.pfx_edit.setPlaceholderText("Selecione um arquivo .pfx / .p12 ou gere um novo")
        btn_b = QPushButton("Procurar...")
        btn_b.clicked.connect(self._browse_pfx)
        btn_gen = QPushButton("Gerar Certificado Local")
        btn_gen.clicked.connect(self._generate_cert)
        pfx_row.addWidget(self.pfx_edit)
        pfx_row.addWidget(btn_b)
        pfx_row.addWidget(btn_gen)
        form.addRow("Certificado (.pfx):", pfx_row)

        self.pw_edit = QLineEdit()
        self.pw_edit.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Senha do Certificado:", self.pw_edit)

        self.reason_edit = QLineEdit("Aprovação e autenticidade do documento")
        self.loc_edit = QLineEdit("Brasil")
        self.page_sp = QSpinBox()
        self.page_sp.setRange(1, max(1, total_pages))
        self.chk_vis = QCheckBox("Inserir selo visual da assinatura na página")
        self.chk_vis.setChecked(True)
        self.pos_cb = QComboBox()
        self.pos_cb.addItem("Canto Inferior Direito", "bottom_right")
        self.pos_cb.addItem("Canto Inferior Esquerdo", "bottom_left")
        self.pos_cb.addItem("Canto Superior Direito", "top_right")
        self.pos_cb.addItem("Canto Superior Esquerdo", "top_left")
        self.chk_vis.toggled.connect(self.pos_cb.setEnabled)

        form.addRow("Motivo:", self.reason_edit)
        form.addRow("Localização:", self.loc_edit)
        form.addRow("Página:", self.page_sp)
        form.addRow(self.chk_vis)
        form.addRow("Posição do selo:", self.pos_cb)
        lay.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _browse_pfx(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(self, "Selecionar Certificado PKCS#12", "", "Certificado (*.pfx *.p12)")
        if fp:
            self.pfx_edit.setText(fp)

    def _generate_cert(self) -> None:
        pw = self.pw_edit.text() or "diego2026"
        path = security_engine.generate_self_signed_pkcs12(
            common_name=self._default_author or "Diego",
            password=pw,
        )
        self.pfx_edit.setText(path)
        self.pw_edit.setText(pw)
        QMessageBox.information(
            self,
            "Certificado Gerado",
            f"Certificado digital RSA-2048 local criado com sucesso!\n\nArquivo: {path}\nSenha: {pw}",
        )

    def get_values(self) -> dict[str, Any]:
        return {
            "pfx_path": self.pfx_edit.text().strip(),
            "pfx_password": self.pw_edit.text(),
            "reason": self.reason_edit.text().strip(),
            "location": self.loc_edit.text().strip(),
            "page_index": self.page_sp.value() - 1,
            "visible": self.chk_vis.isChecked(),
            "stamp_position": str(self.pos_cb.currentData()),
        }


class CompressDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Comprimir / Otimizar PDF")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Escolha o nível de compressão do arquivo PDF:"))
        self.combo = QComboBox()
        self.combo.addItem("Baixa (Máxima Qualidade — 200 DPI, JPEG 85%)", "low")
        self.combo.addItem("Média (Padrão Recomendado — 150 DPI, JPEG 70%)", "medium")
        self.combo.addItem("Alta (Arquivo Pequeno — 110 DPI, JPEG 52%)", "high")
        self.combo.addItem("Ultra (Compressão Máxima — 85 DPI, JPEG 38%)", "ultra")
        self.combo.setCurrentIndex(1)
        lay.addWidget(self.combo)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def get_profile(self) -> str:
        return str(self.combo.currentData())


# ======================================================================
# 7. COMPARAR DOIS PDFs, BUSCA E SUBSTITUIÇÃO, BUSCA AVANÇADA
# ======================================================================
class CompareDialog(QDialog):
    def __init__(self, initial_old: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Comparar Dois Arquivos PDF")
        self.resize(740, 520)
        self._last_report: compare_engine.ComparisonReport | None = None

        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.old_edit = QLineEdit(initial_old)
        b1 = QPushButton("Procurar...")
        b1.clicked.connect(lambda: self._pick(self.old_edit))
        r1 = QHBoxLayout()
        r1.addWidget(self.old_edit)
        r1.addWidget(b1)
        form.addRow("PDF Antigo:", r1)

        self.new_edit = QLineEdit()
        b2 = QPushButton("Procurar...")
        b2.clicked.connect(lambda: self._pick(self.new_edit))
        r2 = QHBoxLayout()
        r2.addWidget(self.new_edit)
        r2.addWidget(b2)
        form.addRow("PDF Novo:", r2)
        lay.addLayout(form)

        arow = QHBoxLayout()
        btn_cmp = QPushButton("Comparar Agora")
        btn_cmp.setProperty("class", "PrimaryBtn")
        btn_cmp.clicked.connect(self._run_compare)
        self.btn_export = QPushButton("Exportar Relatório PDF...")
        self.btn_export.setEnabled(False)
        self.btn_export.clicked.connect(self._export_pdf)
        arow.addWidget(btn_cmp)
        arow.addWidget(self.btn_export)
        arow.addStretch()
        lay.addLayout(arow)

        self.lbl_summary = QLabel("Selecione dois PDFs e clique em 'Comparar Agora'.")
        lay.addWidget(self.lbl_summary)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Página", "Status", "Diff Visual (%)", "Alterações de Texto"])
        self.table.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.table, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _pick(self, edit: QLineEdit) -> None:
        fp, _ = QFileDialog.getOpenFileName(self, "Selecionar PDF", "", "Arquivos PDF (*.pdf)")
        if fp:
            edit.setText(fp)

    def _run_compare(self) -> None:
        p1, p2 = self.old_edit.text().strip(), self.new_edit.text().strip()
        if not p1 or not p2 or not Path(p1).exists() or not Path(p2).exists():
            QMessageBox.warning(self, "Comparar", "Selecione dois arquivos PDF válidos.")
            return
        rep = compare_engine.compare_pdfs(p1, p2)
        self._last_report = rep
        self.btn_export.setEnabled(True)
        self.lbl_summary.setText(
            f"Concluído: {rep.old_pages} pág. (Antigo) vs {rep.new_pages} pág. (Novo) • "
            f"{rep.total_differences} alteração(ões) detectada(s)."
        )
        self.table.setRowCount(len(rep.page_diffs))
        for r, pd in enumerate(rep.page_diffs):
            self.table.setItem(r, 0, QTableWidgetItem(str(pd.page_number)))
            self.table.setItem(r, 1, QTableWidgetItem(pd.status.upper()))
            self.table.setItem(r, 2, QTableWidgetItem(f"{pd.visual_diff_percent:.2f}%"))
            details = []
            if pd.removed_lines:
                details.append(f"- {len(pd.removed_lines)} removida(s): {pd.removed_lines[0][:50]}")
            if pd.added_lines:
                details.append(f"+ {len(pd.added_lines)} adicionada(s): {pd.added_lines[0][:50]}")
            self.table.setItem(r, 3, QTableWidgetItem(" | ".join(details) or "Sem diferenças de texto"))

    def _export_pdf(self) -> None:
        if not self._last_report:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Salvar Relatório de Comparação", "relatorio_comparacao.pdf", "PDF (*.pdf)")
        if out:
            compare_engine.generate_comparison_report_pdf(self._last_report, out)
            QMessageBox.information(self, "Comparar", f"Relatório salvo em:\n{out}")


class SearchReplaceDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Buscar e Substituir Texto")
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.find_edit = QLineEdit()
        self.rep_edit = QLineEdit()
        self.chk_case = QCheckBox("Diferenciar maiúsculas e minúsculas")
        form.addRow("Localizar:", self.find_edit)
        form.addRow("Substituir por:", self.rep_edit)
        form.addRow(self.chk_case)
        lay.addLayout(form)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)


class AdvancedSearchDialog(QDialog):
    def __init__(self, on_open_match=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Pesquisa Avançada em Pasta de PDFs")
        self.resize(680, 440)
        self._on_open_match = on_open_match

        lay = QVBoxLayout(self)
        form = QFormLayout()
        frow = QHBoxLayout()
        self.folder_edit = QLineEdit()
        btn_f = QPushButton("Pasta...")
        btn_f.clicked.connect(self._browse)
        frow.addWidget(self.folder_edit)
        frow.addWidget(btn_f)
        form.addRow("Pasta:", frow)
        self.query_edit = QLineEdit()
        form.addRow("Buscar termo:", self.query_edit)
        self.chk_case = QCheckBox("Diferenciar maiúsculas")
        form.addRow(self.chk_case)
        lay.addLayout(form)

        btn_go = QPushButton("Pesquisar em Todos os PDFs")
        btn_go.setProperty("class", "PrimaryBtn")
        btn_go.clicked.connect(self._run_search)
        lay.addWidget(btn_go)

        self.results_list = QListWidget()
        self.results_list.itemDoubleClicked.connect(self._open_item)
        lay.addWidget(self.results_list, 1)

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Selecionar Pasta com PDFs")
        if d:
            self.folder_edit.setText(d)

    def _run_search(self) -> None:
        folder = self.folder_edit.text().strip()
        q = self.query_edit.text().strip()
        if not folder or not q:
            return
        self.results_list.clear()
        matches = PDFDocumentSession.search_in_folder(folder, q, case_sensitive=self.chk_case.isChecked())
        for m in matches:
            it = QListWidgetItem(f"{Path(m.file_path).name} — Pág. {m.page_index + 1}: {m.snippet}")
            it.setData(Qt.ItemDataRole.UserRole, (m.file_path, m.page_index))
            self.results_list.addItem(it)
        if not matches:
            self.results_list.addItem("Nenhuma ocorrência encontrada.")

    def _open_item(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if data and self._on_open_match:
            self._on_open_match(data[0], data[1])
            self.accept()


# ======================================================================
# 8. PROPRIEDADES, PREFERÊNCIAS, IMPRESSÃO E SOBRE
# ======================================================================
class DocumentPropertiesDialog(QDialog):
    def __init__(self, session: PDFDocumentSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Propriedades — {session.display_name}")
        self.resize(540, 420)
        md = session.get_metadata()

        lay = QVBoxLayout(self)
        tabs = QTabWidget()

        tab_desc = QWidget()
        fl = QFormLayout(tab_desc)
        self.title_e = QLineEdit(md.title)
        self.author_e = QLineEdit(md.author)
        self.subject_e = QLineEdit(md.subject)
        self.keywords_e = QLineEdit(md.keywords)
        fl.addRow("Título:", self.title_e)
        fl.addRow("Autor:", self.author_e)
        fl.addRow("Assunto:", self.subject_e)
        fl.addRow("Palavras-chave:", self.keywords_e)
        fl.addRow("Páginas:", QLabel(str(md.page_count)))
        fl.addRow("Tamanho:", QLabel(f"{md.file_size_bytes / 1024.0:.1f} KB"))
        fl.addRow("Versão:", QLabel(md.pdf_version))
        fl.addRow("Criptografia:", QLabel("Protegido por senha" if md.is_encrypted else "Sem proteção"))
        xmp_raw = session.doc.get_xml_metadata() or ""
        pdfa_badge = "Não (PDF padrão)"
        if "pdfaid:part" in xmp_raw.lower():
            import re as _re
            mp = _re.search(r"pdfaid:part[>\s=\"']*(\d+)", xmp_raw, _re.IGNORECASE)
            mc = _re.search(r"pdfaid:conformance[>\s=\"']*([A-Za-z]+)", xmp_raw, _re.IGNORECASE)
            if mp and mc:
                pdfa_badge = f"Sim — PDF/A-{mp.group(1)}{mc.group(1).lower()} (ISO 19005)"
        fl.addRow("Arquivamento PDF/A:", QLabel(pdfa_badge))
        tabs.addTab(tab_desc, "Descrição")

        tab_fonts = QWidget()
        ft_lay = QVBoxLayout(tab_fonts)
        tbl = QTableWidget(len(md.fonts), 4)
        tbl.setHorizontalHeaderLabels(["Fonte", "Tipo", "Codificação", "Incorporada"])
        for r, f in enumerate(md.fonts):
            tbl.setItem(r, 0, QTableWidgetItem(str(f["name"])))
            tbl.setItem(r, 1, QTableWidgetItem(str(f["type"])))
            tbl.setItem(r, 2, QTableWidgetItem(str(f["encoding"])))
            tbl.setItem(r, 3, QTableWidgetItem("Sim" if f["embedded"] else "Não"))
        tbl.horizontalHeader().setStretchLastSection(True)
        ft_lay.addWidget(tbl)
        tabs.addTab(tab_fonts, f"Fontes ({len(md.fonts)})")

        lay.addWidget(tabs)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def apply_to(self, session: PDFDocumentSession) -> None:
        session.set_metadata(
            title=self.title_e.text().strip(),
            author=self.author_e.text().strip(),
            subject=self.subject_e.text().strip(),
            keywords=self.keywords_e.text().strip(),
        )


class PdfAConvertDialog(QDialog):
    """Diálogo clean para configuração da conversão para PDF/A (ISO 19005)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Converter para PDF/A — {APP_NAME}")
        self.setMinimumWidth(470)

        lay = QVBoxLayout(self)
        lay.setSpacing(12)

        intro = QLabel(
            "Gera um documento PDF/A em conformidade com a norma ISO 19005, ideal para "
            "protocolo jurídico (PJe, e-SAJ, SEI, Gov.br), cartórios e arquivamento de longo prazo."
        )
        intro.setWordWrap(True)
        lay.addWidget(intro)

        grp = QGroupBox("Padrão e Conformidade")
        form = QFormLayout(grp)
        form.setSpacing(10)

        self.standard_cb = QComboBox()
        self.standard_cb.addItem("PDF/A-2b  (Recomendado — Junta Comercial, PJe, SEI, Gov.br)", "PDF/A-2b")
        self.standard_cb.addItem("PDF/A-1b  (Compatibilidade clássica — ISO 19005-1)", "PDF/A-1b")
        self.standard_cb.addItem("PDF/A-2u  (PDF/A-2 com mapeamento Unicode)", "PDF/A-2u")
        self.standard_cb.addItem("PDF/A-3b  (Arquivamento com anexos — ISO 19005-3)", "PDF/A-3b")
        form.addRow("Perfil PDF/A:", self.standard_cb)

        self.dpi_spin = QSpinBox()
        self.dpi_spin.setRange(150, 300)
        self.dpi_spin.setValue(220)
        self.dpi_spin.setSuffix(" DPI")
        form.addRow("Resolução arquivável:", self.dpi_spin)

        self.chk_strict_archival = QCheckBox(
            "Normalização estrita (Recomendado — Junta Comercial, PJe e SEI)"
        )
        self.chk_strict_archival.setChecked(True)
        self.chk_strict_archival.setToolTip(
            "Elimina conflitos de cor CMYK, transparências, fontes corrompidas e objetos legados,\n"
            "mantendo texto pesquisável 100% com fonte TrueType embutida."
        )
        form.addRow(self.chk_strict_archival)

        self.chk_flatten = QCheckBox("Achatar anotações e campos de formulário interativos")
        self.chk_flatten.setChecked(True)
        form.addRow(self.chk_flatten)

        self.chk_embed_fonts = QCheckBox("Garantir 100% das fontes incorporadas (mantém texto pesquisável)")
        self.chk_embed_fonts.setChecked(True)
        form.addRow(self.chk_embed_fonts)

        self.chk_open_after = QCheckBox("Abrir o arquivo PDF/A gerado em uma nova aba")
        self.chk_open_after.setChecked(True)
        form.addRow(self.chk_open_after)

        lay.addWidget(grp)

        note = QLabel(
            "✔ Perfil ICC sRGB v2.1 (GTS_PDFA1), /CIDToGIDMap /Identity e /CapHeight garantidos\n"
            "✔ Metadados RDF/XMP 100% sincronizados com /Info e scripts/criptografia removidos"
        )
        note.setStyleSheet("color: #64748B; font-size: 8.8pt;")
        lay.addWidget(note)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok_btn = btns.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("Converter para PDF/A...")
            ok_btn.setProperty("class", "PrimaryBtn")
        cancel_btn = btns.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_btn is not None:
            cancel_btn.setText("Cancelar")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def get_values(self) -> dict[str, Any]:
        return {
            "standard": str(self.standard_cb.currentData()),
            "dpi": int(self.dpi_spin.value()),
            "strict_archival": self.chk_strict_archival.isChecked(),
            "flatten_annotations": self.chk_flatten.isChecked(),
            "ensure_embedded_fonts": self.chk_embed_fonts.isChecked(),
            "open_after": self.chk_open_after.isChecked(),
        }


class PreferencesDialog(QDialog):
    def __init__(self, settings: AppSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Preferências — {APP_NAME}")
        self.settings = settings
        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.theme_cb = QComboBox()
        self.theme_cb.addItem("Claro", "light")
        self.theme_cb.addItem("Escuro", "dark")
        self.theme_cb.setCurrentIndex(1 if settings.theme == "dark" else 0)

        self.author_e = QLineEdit(settings.author)
        self.unit_cb = QComboBox()
        self.unit_cb.addItems(["mm", "cm", "in", "pt"])
        self.unit_cb.setCurrentText(settings.unit)
        self.ocr_dpi = QSpinBox()
        self.ocr_dpi.setRange(150, 400)
        self.ocr_dpi.setValue(settings.ocr_dpi)

        self.chk_auto_update = QCheckBox("Verificar atualizações automaticamente ao iniciar")
        self.chk_auto_update.setChecked(bool(settings.auto_check_updates))

        self.chk_autosave = QCheckBox("Salvar rascunho automático a cada 2 minutos (recuperação em queda de energia)")
        self.chk_autosave.setChecked(bool(settings.autosave_enabled))

        form.addRow("Tema:", self.theme_cb)
        form.addRow("Autor padrão (anotações/carimbos):", self.author_e)
        form.addRow("Unidade de medição:", self.unit_cb)
        form.addRow("DPI padrão do OCR:", self.ocr_dpi)
        form.addRow(self.chk_auto_update)
        form.addRow(self.chk_autosave)
        lay.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def apply_settings(self) -> None:
        self.settings.theme = str(self.theme_cb.currentData())
        self.settings.author = self.author_e.text().strip() or "AA Santos"
        self.settings.unit = self.unit_cb.currentText()
        self.settings.ocr_dpi = self.ocr_dpi.value()
        self.settings.auto_check_updates = self.chk_auto_update.isChecked()
        self.settings.autosave_enabled = self.chk_autosave.isChecked()
        self.settings.save()


def print_pdf_session(session: PDFDocumentSession, parent: QWidget | None = None) -> bool:
    """Impressão nativa Windows via QPrinter com diálogo de seleção de impressora e intervalo de páginas."""
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    dlg = QPrintDialog(printer, parent)
    dlg.setWindowTitle(f"Imprimir — {session.display_name}")
    dlg.setMinMax(1, max(1, session.page_count))
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return False

    start_p = max(1, printer.fromPage()) - 1 if printer.fromPage() > 0 else 0
    end_p = min(session.page_count, printer.toPage()) - 1 if printer.toPage() > 0 else (session.page_count - 1)
    painter = QPainter()
    if not painter.begin(printer):
        return False
    try:
        page_rect = printer.pageRect(QPrinter.Unit.DevicePixel).toRect()
        for idx, pno in enumerate(range(start_p, end_p + 1)):
            if idx > 0:
                printer.newPage()
            rendered = session.render_page(pno, zoom=1.0, dpi=200)
            qimg = QImage(rendered.samples, rendered.width, rendered.height, rendered.stride, QImage.Format.Format_RGB888).copy()
            scaled = qimg.scaled(
                page_rect.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (page_rect.width() - scaled.width()) // 2
            y = (page_rect.height() - scaled.height()) // 2
            painter.drawImage(x, y, scaled)
    finally:
        painter.end()
    return True


class AboutDialog(QDialog):
    def __init__(self, parent: QWidget | None = None, on_check_updates=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Sobre o {APP_NAME}")
        self.setFixedWidth(480)
        lay = QVBoxLayout(self)
        lay.setSpacing(12)

        hdr = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(build_app_icon_pixmap(72))
        hdr.addWidget(logo)
        info_col = QVBoxLayout()
        t = QLabel(APP_NAME)
        t.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        v = QLabel(f"Versão {APP_VERSION}  •  Desenvolvido para {APP_AUTHOR}")
        info_col.addWidget(t)
        info_col.addWidget(v)
        hdr.addLayout(info_col, 1)
        lay.addLayout(hdr)

        desc = QLabel(f"{APP_DESCRIPTION}\n\n{APP_LICENSE}")
        desc.setWordWrap(True)
        lay.addWidget(desc)

        stack = QLabel(
            "Construído 100% com código-fonte original e bibliotecas open-source:\n"
            "• PySide6 (Qt 6) • PyMuPDF (MuPDF) • pdfplumber • pypdf\n"
            "• python-docx • openpyxl • python-pptx • Pillow\n"
            "• RapidOCR (ONNX Offline) • cryptography • pyHanko"
        )
        stack.setStyleSheet("color: #475569; font-size: 8.8pt;")
        lay.addWidget(stack)

        btn_row = QHBoxLayout()
        if on_check_updates is not None:
            btn_upd = QPushButton("Verificar Atualizações...")
            btn_upd.clicked.connect(lambda: (self.accept(), on_check_updates()))
            btn_row.addWidget(btn_upd)
        btn_row.addStretch(1)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        btns.accepted.connect(self.accept)
        btn_row.addWidget(btns)
        lay.addLayout(btn_row)

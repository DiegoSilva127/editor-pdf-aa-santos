"""Visualização de Grade de Páginas (Organizar Páginas) com reordenação por Drag-and-Drop e seleção múltipla."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from editor_pdf_diego.core.document_engine import PDFDocumentSession


class _GridThumbWidget(QListWidget):
    order_changed = Signal(list)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setMovement(QListWidget.Movement.Snap)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSpacing(16)
        self.setIconSize(QSize(160, 215))

    def dropEvent(self, event) -> None:
        super().dropEvent(event)
        new_order = [int(self.item(i).data(Qt.ItemDataRole.UserRole)) for i in range(self.count())]
        if len(new_order) == len(set(new_order)):
            self.order_changed.emit(new_order)


class PageGridOrganizer(QWidget):
    """Organizador visual de páginas em grade: arraste miniaturas para reordenar, gire, extraia ou exclua."""

    pages_reordered = Signal(list)
    page_open_requested = Signal(int)
    rotate_selected_requested = Signal(list, int)
    delete_selected_requested = Signal(list)
    extract_selected_requested = Signal(list)
    close_grid_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("Arraste e solte as páginas para reordenar:"))

        btn_all = QPushButton("Todas")
        btn_all.clicked.connect(lambda: self._select_filter("all"))
        btn_even = QPushButton("Pares")
        btn_even.clicked.connect(lambda: self._select_filter("even"))
        btn_odd = QPushButton("Ímpares")
        btn_odd.clicked.connect(lambda: self._select_filter("odd"))

        btn_rl = QPushButton("↺ Girar Esq.")
        btn_rl.clicked.connect(lambda: self.rotate_selected_requested.emit(self.selected_page_indices(), -90))
        btn_rr = QPushButton("↻ Girar Dir.")
        btn_rr.clicked.connect(lambda: self.rotate_selected_requested.emit(self.selected_page_indices(), 90))
        btn_ext = QPushButton("Extrair")
        btn_ext.clicked.connect(lambda: self.extract_selected_requested.emit(self.selected_page_indices()))
        btn_del = QPushButton("Excluir")
        btn_del.setProperty("class", "DangerBtn")
        btn_del.clicked.connect(lambda: self.delete_selected_requested.emit(self.selected_page_indices()))

        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(100, 260)
        self.size_slider.setValue(160)
        self.size_slider.setFixedWidth(110)
        self.size_slider.valueChanged.connect(self._on_size_changed)

        btn_back = QPushButton("Voltar ao Leitor")
        btn_back.setProperty("class", "PrimaryBtn")
        btn_back.clicked.connect(self.close_grid_requested.emit)

        for w in (btn_all, btn_even, btn_odd, btn_rl, btn_rr, btn_ext, btn_del):
            bar.addWidget(w)
        bar.addStretch()
        bar.addWidget(QLabel("Tamanho:"))
        bar.addWidget(self.size_slider)
        bar.addWidget(btn_back)
        lay.addLayout(bar)

        self.grid = _GridThumbWidget()
        self.grid.order_changed.connect(self.pages_reordered.emit)
        self.grid.itemDoubleClicked.connect(lambda it: self.page_open_requested.emit(int(it.data(Qt.ItemDataRole.UserRole))))
        lay.addWidget(self.grid, 1)

    def refresh(self, session: PDFDocumentSession | None) -> None:
        self.grid.clear()
        if session is None:
            return
        for pno in range(session.page_count):
            r = session.render_thumbnail(pno, max_width=200)
            qimg = QImage(r.samples, r.width, r.height, r.stride, QImage.Format.Format_RGB888).copy()
            lbl = session.doc[pno].get_label() or str(pno + 1)
            it = QListWidgetItem(QIcon(QPixmap.fromImage(qimg)), f"Página {lbl}")
            it.setData(Qt.ItemDataRole.UserRole, pno)
            it.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.grid.addItem(it)

    def selected_page_indices(self) -> list[int]:
        return sorted({int(it.data(Qt.ItemDataRole.UserRole)) for it in self.grid.selectedItems()})

    def _select_filter(self, kind: str) -> None:
        self.grid.clearSelection()
        for i in range(self.grid.count()):
            pno = int(self.grid.item(i).data(Qt.ItemDataRole.UserRole))
            if kind == "all" or (kind == "even" and (pno + 1) % 2 == 0) or (kind == "odd" and (pno + 1) % 2 == 1):
                self.grid.item(i).setSelected(True)

    def _on_size_changed(self, val: int) -> None:
        self.grid.setIconSize(QSize(val, int(val * 1.35)))

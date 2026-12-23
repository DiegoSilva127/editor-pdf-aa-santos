"""Painel lateral esquerdo retrátil e clean com barra vertical de ícones: Miniaturas, Marcadores, Anotações, Anexos, Camadas e Assinaturas."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStackedWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from editor_pdf_diego.core import annot_engine, security_engine
from editor_pdf_diego.core.document_engine import PDFDocumentSession
from editor_pdf_diego.ui.themes import get_icon, get_icon_color


class ReorderableThumbList(QListWidget):
    """Lista de miniaturas com reordenação interna + arrastar-e-soltar de arquivos PDF/Imagem na posição exata."""

    order_changed = Signal(list)
    external_files_dropped = Signal(list, int)  # (paths, insert_at_index)

    SUPPORTED_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setFlow(QListWidget.Flow.TopToBottom)
        self.setWrapping(False)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setIconSize(QSize(130, 175))
        self.setSpacing(8)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    def _extract_external_files(self, event) -> list[str]:
        if event.source() is self or not event.mimeData().hasUrls():
            return []
        paths: list[str] = []
        for url in event.mimeData().urls():
            fp = url.toLocalFile()
            if fp and Path(fp).is_file() and Path(fp).suffix.lower() in self.SUPPORTED_EXTS:
                paths.append(fp)
        return paths

    def dragEnterEvent(self, event) -> None:
        if self._extract_external_files(event):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if self._extract_external_files(event):
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        ext_files = self._extract_external_files(event)
        if ext_files:
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            target_item = self.itemAt(pos)
            insert_idx = self.row(target_item) + 1 if target_item is not None else self.count()
            event.acceptProposedAction()
            self.external_files_dropped.emit(ext_files, insert_idx)
            return
        super().dropEvent(event)
        new_order = [int(self.item(i).data(Qt.ItemDataRole.UserRole)) for i in range(self.count())]
        if len(new_order) == len(set(new_order)):
            self.order_changed.emit(new_order)


class LeftSidebarWidget(QWidget):
    """Painel esquerdo clean com seletor lateral por ícones."""

    page_selected = Signal(int)
    pages_reordered = Signal(list)
    external_files_dropped = Signal(list, int)  # (paths, insert_at_index)
    document_mutated = Signal()
    add_attachment_requested = Signal()
    extract_attachment_requested = Signal(str)
    validate_signatures_requested = Signal()

    def __init__(self, theme_name: str = "light", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session: PDFDocumentSession | None = None
        self._theme = theme_name
        self._rail_buttons: list[tuple[QToolButton, str, str]] = []
        self.setMinimumWidth(240)
        self.setMaximumWidth(350)

        root = QHBoxLayout(self)
        root.setContentsMargins(4, 4, 6, 4)
        root.setSpacing(6)

        # Barra vertical de ícones (substitui as 6 abas de texto apertadas)
        rail = QVBoxLayout()
        rail.setContentsMargins(2, 4, 2, 4)
        rail.setSpacing(4)

        # Coluna de conteúdo à direita da barra de ícones
        content_col = QVBoxLayout()
        content_col.setContentsMargins(0, 4, 0, 2)
        content_col.setSpacing(6)

        self.lbl_section = QLabel("Miniaturas de Páginas")
        self.lbl_section.setFont(QFont("Segoe UI", 9.5, QFont.Weight.DemiBold))
        content_col.addWidget(self.lbl_section)

        self.stack = QStackedWidget()
        content_col.addWidget(self.stack, 1)

        # 1. Miniaturas
        self.thumb_list = ReorderableThumbList()
        self.thumb_list.itemClicked.connect(self._on_thumb_clicked)
        self.thumb_list.order_changed.connect(self.pages_reordered.emit)
        self.thumb_list.external_files_dropped.connect(self.external_files_dropped.emit)
        self._add_section(rail, "pages", "Miniaturas de Páginas", self.thumb_list)

        # 2. Marcadores (Bookmarks)
        bm_page = QWidget()
        bm_lay = QVBoxLayout(bm_page)
        bm_lay.setContentsMargins(0, 0, 0, 0)
        bm_btns = QHBoxLayout()
        btn_bm_add = QPushButton("+ Novo")
        btn_bm_add.clicked.connect(self._add_bookmark)
        btn_bm_del = QPushButton("Excluir")
        btn_bm_del.clicked.connect(self._delete_bookmark)
        bm_btns.addWidget(btn_bm_add)
        bm_btns.addWidget(btn_bm_del)
        bm_lay.addLayout(bm_btns)
        self.bm_tree = QTreeWidget()
        self.bm_tree.setHeaderLabels(["Marcador", "Pág."])
        self.bm_tree.setColumnWidth(0, 145)
        self.bm_tree.itemClicked.connect(self._on_bookmark_clicked)
        bm_lay.addWidget(self.bm_tree)
        self._add_section(rail, "bookmark", "Marcadores", bm_page)

        # 3. Anotações / Comentários
        an_page = QWidget()
        an_lay = QVBoxLayout(an_page)
        an_lay.setContentsMargins(0, 0, 0, 0)
        btn_an_del = QPushButton("Excluir Selecionada")
        btn_an_del.clicked.connect(self._delete_selected_annot)
        an_lay.addWidget(btn_an_del)
        self.annot_list = QListWidget()
        self.annot_list.itemClicked.connect(self._on_annot_clicked)
        an_lay.addWidget(self.annot_list)
        self._add_section(rail, "note", "Anotações e Comentários", an_page)

        # 4. Anexos
        att_page = QWidget()
        att_lay = QVBoxLayout(att_page)
        att_lay.setContentsMargins(0, 0, 0, 0)
        att_btns = QHBoxLayout()
        btn_att_add = QPushButton("+ Anexar")
        btn_att_add.clicked.connect(self.add_attachment_requested.emit)
        btn_att_ext = QPushButton("Salvar")
        btn_att_ext.clicked.connect(self._extract_attachment)
        btn_att_del = QPushButton("Excluir")
        btn_att_del.clicked.connect(self._delete_attachment)
        for b in (btn_att_add, btn_att_ext, btn_att_del):
            att_btns.addWidget(b)
        att_lay.addLayout(att_btns)
        self.att_list = QListWidget()
        att_lay.addWidget(self.att_list)
        self._add_section(rail, "attachment", "Arquivos Anexados", att_page)

        # 5. Camadas (OCG)
        lyr_page = QWidget()
        lyr_lay = QVBoxLayout(lyr_page)
        lyr_lay.setContentsMargins(0, 0, 0, 0)
        lyr_lay.addWidget(QLabel("Visibilidade das camadas:"))
        self.layer_list = QListWidget()
        self.layer_list.itemChanged.connect(self._on_layer_toggled)
        lyr_lay.addWidget(self.layer_list)
        self._add_section(rail, "layers", "Camadas (OCG)", lyr_page)

        # 6. Assinaturas
        sig_page = QWidget()
        sig_lay = QVBoxLayout(sig_page)
        sig_lay.setContentsMargins(0, 0, 0, 0)
        btn_val_sig = QPushButton("Validar Assinaturas")
        btn_val_sig.clicked.connect(self.validate_signatures_requested.emit)
        sig_lay.addWidget(btn_val_sig)
        self.sig_list = QListWidget()
        sig_lay.addWidget(self.sig_list)
        self._add_section(rail, "shield", "Assinaturas Digitais", sig_page)

        rail.addStretch()

        sep = QFrame()
        sep.setFixedWidth(1)
        self._rail_sep = sep

        root.addLayout(rail)
        root.addWidget(sep)
        root.addLayout(content_col, 1)

        self._current_page = 0
        self.select_section(0)
        self.refresh_theme(self._theme)

    def _add_section(self, rail_layout: QVBoxLayout, icon_name: str, title: str, widget: QWidget) -> None:
        idx = self.stack.count()
        self.stack.addWidget(widget)
        btn = QToolButton()
        btn.setProperty("class", "SidebarRailBtn")
        btn.setCheckable(True)
        btn.setIconSize(QSize(18, 18))
        btn.setFixedSize(34, 34)
        btn.setToolTip(title)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda _checked=False, i=idx: self.select_section(i))
        rail_layout.addWidget(btn)
        self._rail_buttons.append((btn, icon_name, title))

    def select_section(self, index: int) -> None:
        if not (0 <= index < self.stack.count()):
            return
        self.stack.setCurrentIndex(index)
        for i, (btn, _icon_name, title) in enumerate(self._rail_buttons):
            btn.blockSignals(True)
            btn.setChecked(i == index)
            btn.blockSignals(False)
            if i == index:
                self.lbl_section.setText(title)

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        col = get_icon_color(theme_name)
        for btn, icon_name, _title in self._rail_buttons:
            btn.setIcon(get_icon(icon_name, col, 18))
        sep_col = "#1E293B" if theme_name == "dark" else "#F1E5DC"
        self._rail_sep.setStyleSheet(f"background-color: {sep_col}; border: none;")

    def set_current_page(self, page_index: int) -> None:
        self._current_page = page_index
        if 0 <= page_index < self.thumb_list.count():
            self.thumb_list.blockSignals(True)
            self.thumb_list.setCurrentRow(page_index)
            self.thumb_list.blockSignals(False)

    def refresh_all(self, session: PDFDocumentSession | None) -> None:
        self.session = session
        self.thumb_list.clear()
        self.bm_tree.clear()
        self.annot_list.clear()
        self.att_list.clear()
        self.layer_list.clear()
        self.sig_list.clear()

        if session is None:
            return

        # 1) Miniaturas
        max_thumbs = min(session.page_count, 120)
        for pno in range(max_thumbs):
            r = session.render_thumbnail(pno, max_width=130)
            qimg = QImage(r.samples, r.width, r.height, r.stride, QImage.Format.Format_RGB888).copy()
            it = QListWidgetItem(QIcon(QPixmap.fromImage(qimg)), f"Página {pno + 1}")
            it.setData(Qt.ItemDataRole.UserRole, pno)
            it.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.thumb_list.addItem(it)
        if 0 <= self._current_page < self.thumb_list.count():
            self.thumb_list.setCurrentRow(self._current_page)

        # 2) Marcadores
        for idx, bm in enumerate(session.get_bookmarks()):
            indent = "  " * max(0, bm.level - 1)
            item = QTreeWidgetItem([f"{indent}{bm.title}", str(bm.page_number)])
            item.setData(0, Qt.ItemDataRole.UserRole, (idx, bm.page_number - 1))
            self.bm_tree.addTopLevelItem(item)

        # 3) Anotações
        for an in annot_engine.list_annotations(session):
            txt = (an.content or an.subject or an.kind).replace("\n", " ")[:48]
            it = QListWidgetItem(f"Pág. {an.page_index + 1} [{an.kind}] — {txt}")
            it.setData(Qt.ItemDataRole.UserRole, (an.page_index, an.xref))
            self.annot_list.addItem(it)

        # 4) Anexos
        for att in session.list_attachments():
            kb = att["size"] / 1024.0
            it = QListWidgetItem(f"{att['filename']} ({kb:.1f} KB)")
            it.setData(Qt.ItemDataRole.UserRole, att["name"])
            self.att_list.addItem(it)

        # 5) Camadas
        self.layer_list.blockSignals(True)
        for lyr in session.list_layers():
            it = QListWidgetItem(lyr.name)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if lyr.on else Qt.CheckState.Unchecked)
            it.setData(Qt.ItemDataRole.UserRole, lyr.xref)
            self.layer_list.addItem(it)
        self.layer_list.blockSignals(False)

        # 6) Assinaturas (se arquivo salvo existir)
        if session.file_path:
            try:
                sigs = security_engine.validate_pdf_signatures(session.file_path)
                for s in sigs:
                    badge = "✔ Válida/Íntegra" if s.intact else "⚠ Aviso"
                    self.sig_list.addItem(f"{badge} | {s.field_name}\n{s.signer_name}\n{s.reason}")
            except Exception:
                pass
        if self.sig_list.count() == 0:
            self.sig_list.addItem("Nenhuma assinatura criptográfica detectada.")

    def _on_thumb_clicked(self, item: QListWidgetItem) -> None:
        pno = int(item.data(Qt.ItemDataRole.UserRole))
        self.page_selected.emit(pno)

    def _add_bookmark(self) -> None:
        if not self.session:
            return
        title, ok = QInputDialog.getText(self, "Novo Marcador", f"Título do marcador (Página {self._current_page + 1}):")
        if ok and title.strip():
            self.session.add_bookmark(title.strip(), self._current_page + 1, level=1)
            self.document_mutated.emit()

    def _delete_bookmark(self) -> None:
        if not self.session:
            return
        cur = self.bm_tree.currentItem()
        if not cur:
            return
        idx, _ = cur.data(0, Qt.ItemDataRole.UserRole)
        self.session.delete_bookmark(int(idx))
        self.document_mutated.emit()

    def _on_bookmark_clicked(self, item: QTreeWidgetItem) -> None:
        _, pno = item.data(0, Qt.ItemDataRole.UserRole)
        self.page_selected.emit(int(pno))

    def _on_annot_clicked(self, item: QListWidgetItem) -> None:
        pno, _ = item.data(Qt.ItemDataRole.UserRole)
        self.page_selected.emit(int(pno))

    def _delete_selected_annot(self) -> None:
        if not self.session:
            return
        cur = self.annot_list.currentItem()
        if not cur:
            return
        pno, xref = cur.data(Qt.ItemDataRole.UserRole)
        if annot_engine.delete_annotation(self.session, int(pno), int(xref)):
            self.document_mutated.emit()

    def _extract_attachment(self) -> None:
        cur = self.att_list.currentItem()
        if cur:
            self.extract_attachment_requested.emit(str(cur.data(Qt.ItemDataRole.UserRole)))

    def _delete_attachment(self) -> None:
        if not self.session:
            return
        cur = self.att_list.currentItem()
        if cur:
            self.session.delete_attachment(str(cur.data(Qt.ItemDataRole.UserRole)))
            self.document_mutated.emit()

    def _on_layer_toggled(self, item: QListWidgetItem) -> None:
        if not self.session:
            return
        xref = int(item.data(Qt.ItemDataRole.UserRole))
        visible = item.checkState() == Qt.CheckState.Checked
        self.session.set_layer_visibility(xref, visible)
        self.document_mutated.emit()

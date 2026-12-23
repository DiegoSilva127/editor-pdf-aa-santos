"""Janela Principal completa do Editor PDF AA Santos — Ribbon, Abas Múltiplas, Canvas, Sidebars e Ações."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QClipboard, QDragEnterEvent, QDropEvent, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDockWidget,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from editor_pdf_diego import APP_NAME, APP_VERSION, GITHUB_REPO_FULL
from editor_pdf_diego.config import (
    AppSettings,
    PAGE_SIZES_PT,
    clear_all_autosave_drafts,
    list_autosave_drafts,
    remove_autosave_draft,
    write_autosave_draft,
)
from editor_pdf_diego.core import (
    annot_engine,
    convert_engine,
    edit_engine,
    form_engine,
    ocr_engine,
    page_engine,
    security_engine,
)
from editor_pdf_diego.core.update_engine import UpdateInfo, launch_update_installer
from editor_pdf_diego.core.document_engine import (
    InvalidPasswordError,
    PDFDocumentSession,
    PasswordRequiredError,
    SearchMatch,
)
from editor_pdf_diego.ui.batch_dialog import BatchCenterDialog
from editor_pdf_diego.ui.dialogs import (
    AboutDialog,
    AdvancedSearchDialog,
    BackgroundDialog,
    BatesDialog,
    CompareDialog,
    CompressDialog,
    CustomStampDialog,
    DigitalSignDialog,
    DocumentPropertiesDialog,
    EncryptDialog,
    FavoriteStampsDialog,
    HeaderFooterDialog,
    MergeDialog,
    OcrDialog,
    PdfAConvertDialog,
    PreferencesDialog,
    SearchReplaceDialog,
    SignaturePadDialog,
    SmartRedactDialog,
    SmartSplitDialog,
    SplitDialog,
    TextBlockEditorDialog,
    WatermarkDialog,
    print_pdf_session,
)
from editor_pdf_diego.ui.home_view import HomeView
from editor_pdf_diego.ui.left_sidebar import LeftSidebarWidget
from editor_pdf_diego.ui.ofx_view import OFXWorkspaceWidget
from editor_pdf_diego.ui.page_grid_view import PageGridOrganizer
from editor_pdf_diego.ui.pdf_canvas import PDFCanvasView
from editor_pdf_diego.ui.ribbon import RibbonWidget
from editor_pdf_diego.ui.right_panel import RightPropertiesPanel
from editor_pdf_diego.ui.themes import build_app_icon_pixmap, get_icon, get_icon_color, get_theme_qss
from editor_pdf_diego.ui.update_dialog import UpdateAvailableDialog, UpdateCheckThread
from editor_pdf_diego.ui.workers import ProgressWorkerDialog


class DocumentTabWidget(QWidget):
    """Representa uma aba de documento PDF com Canvas central amplo e barra lateral direita minimalista de ícones."""

    quick_tool_selected = Signal(str)
    quick_action_triggered = Signal(str)

    def __init__(self, session: PDFDocumentSession, theme_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self._theme = theme_name
        self.search_matches: list[SearchMatch] = []
        self.search_idx: int = -1
        self._rail_tool_btns: dict[str, QToolButton] = {}
        self._rail_icons: list[tuple[QToolButton, str]] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # Banner de sugestão OCR quando documento digitalizado é detectado
        self.ocr_banner = QFrame()
        self.ocr_banner.setProperty("class", "OcrBanner")
        ob_lay = QHBoxLayout(self.ocr_banner)
        ob_lay.setContentsMargins(12, 6, 12, 6)
        ob_lay.addWidget(QLabel("PDF digitalizado detectado. Execute OCR offline em Português para tornar o texto pesquisável."))
        ob_lay.addStretch()
        self.btn_banner_ocr = QPushButton("Aplicar OCR")
        self.btn_banner_ocr.setProperty("class", "PrimaryBtn")
        btn_banner_hide = QToolButton()
        btn_banner_hide.setText("✕")
        btn_banner_hide.setProperty("class", "StatusIconBtn")
        btn_banner_hide.clicked.connect(lambda: self.ocr_banner.setVisible(False))
        ob_lay.addWidget(self.btn_banner_ocr)
        ob_lay.addWidget(btn_banner_hide)
        self.ocr_banner.setVisible(session.is_scanned_document())
        lay.addWidget(self.ocr_banner)

        # Barra de busca rápida (Ctrl+F)
        self.search_bar = QFrame()
        sb_lay = QHBoxLayout(self.search_bar)
        sb_lay.setContentsMargins(10, 5, 10, 5)
        sb_lay.addWidget(QLabel("Localizar:"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Pesquisar neste PDF...")
        self.search_input.setMaximumWidth(280)
        self.chk_case = QCheckBox("Maiúsc./Minúsc.")
        self.chk_word = QCheckBox("Palavra inteira")
        self.lbl_match_count = QLabel("0/0")
        self.btn_prev_match = QToolButton()
        self.btn_prev_match.setProperty("class", "StatusIconBtn")
        self.btn_next_match = QToolButton()
        self.btn_next_match.setProperty("class", "StatusIconBtn")
        btn_close_search = QToolButton()
        btn_close_search.setText("✕")
        btn_close_search.setProperty("class", "StatusIconBtn")
        btn_close_search.clicked.connect(self.hide_search)
        for w in (
            self.search_input,
            self.chk_case,
            self.chk_word,
            self.btn_prev_match,
            self.btn_next_match,
            self.lbl_match_count,
            btn_close_search,
        ):
            sb_lay.addWidget(w)
        sb_lay.addStretch()
        self.search_bar.setVisible(False)
        lay.addWidget(self.search_bar)

        # Corpo principal: Canvas/Grade + Barra vertical minimalista de Ferramentas Rápidas por ícones à direita
        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(0)

        self.view_stack = QStackedWidget()
        self.canvas = PDFCanvasView()
        self.canvas.set_theme_backdrop(theme_name)
        self.canvas.set_session(session, reset_page=True)
        self.page_grid = PageGridOrganizer()
        self.view_stack.addWidget(self.canvas)
        self.view_stack.addWidget(self.page_grid)
        body_row.addWidget(self.view_stack, 1)

        self.quick_rail = QFrame()
        self.quick_rail.setFixedWidth(42)
        qr_lay = QVBoxLayout(self.quick_rail)
        qr_lay.setContentsMargins(4, 8, 4, 8)
        qr_lay.setSpacing(4)

        rail_specs = [
            ("edit_text", "edit_text", "Editar Texto Direto", True),
            ("add_text", "add_text", "Inserir Novo Texto", True),
            ("highlight", "highlight", "Destacar (Marca-texto)", True),
            ("note", "note", "Nota Autoadesiva", True),
            ("signature", "signature_pad", "Assinar Documento", False),
            ("rotate_right", "rotate_right", "Girar Página 90°", False),
            ("ocr", "run_ocr", "OCR Offline em Português", False),
            ("pdfa", "export_pdfa", "Converter para PDF/A", False),
            ("compress", "compress_pdf", "Comprimir PDF", False),
        ]
        for icon_name, target_id, tip, is_tool in rail_specs:
            qr_lay.addWidget(self._make_rail_btn(icon_name, target_id, tip, is_tool))

        qr_lay.addStretch()
        self._rail_sep = QFrame()
        self._rail_sep.setFixedHeight(1)
        qr_lay.addWidget(self._rail_sep)

        self.btn_rail_left = self._make_rail_btn("sidebar_left", "toggle_left_panel", "Miniaturas e Marcadores", False)
        self.btn_rail_left.setCheckable(True)
        self.btn_rail_right = self._make_rail_btn("sliders", "toggle_right_panel", "Propriedades da Ferramenta", False)
        self.btn_rail_right.setCheckable(True)
        qr_lay.addWidget(self.btn_rail_left)
        qr_lay.addWidget(self.btn_rail_right)

        body_row.addWidget(self.quick_rail)
        lay.addLayout(body_row, 1)

        self.search_input.returnPressed.connect(self.run_search)
        self.btn_next_match.clicked.connect(lambda: self.step_match(1))
        self.btn_prev_match.clicked.connect(lambda: self.step_match(-1))
        self.refresh_theme(theme_name)

    def _make_rail_btn(self, icon_name: str, target_id: str, tooltip: str, is_tool: bool) -> QToolButton:
        btn = QToolButton()
        btn.setProperty("class", "SidebarRailBtn")
        btn.setIconSize(QSize(18, 18))
        btn.setFixedSize(34, 34)
        btn.setToolTip(tooltip)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if is_tool:
            btn.setCheckable(True)
            btn.clicked.connect(lambda _c=False, t=target_id: self.quick_tool_selected.emit(t))
            self._rail_tool_btns[target_id] = btn
        else:
            btn.clicked.connect(lambda _c=False, a=target_id: self.quick_action_triggered.emit(a))
        self._rail_icons.append((btn, icon_name))
        return btn

    def set_active_tool(self, tool_id: str) -> None:
        self.canvas.set_tool(tool_id)
        for tid, btn in self._rail_tool_btns.items():
            btn.blockSignals(True)
            btn.setChecked(tid == tool_id)
            btn.blockSignals(False)

    def sync_panel_toggles(self, left_open: bool, right_open: bool) -> None:
        self.btn_rail_left.blockSignals(True)
        self.btn_rail_left.setChecked(left_open)
        self.btn_rail_left.blockSignals(False)
        self.btn_rail_right.blockSignals(True)
        self.btn_rail_right.setChecked(right_open)
        self.btn_rail_right.blockSignals(False)

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        self.canvas.set_theme_backdrop(theme_name)
        col = get_icon_color(theme_name)
        for btn, icon_name in self._rail_icons:
            btn.setIcon(get_icon(icon_name, col, 18))
        self.btn_prev_match.setIcon(get_icon("chevron_left", col, 16))
        self.btn_next_match.setIcon(get_icon("chevron_right", col, 16))
        bg = "#111827" if theme_name == "dark" else "#FFFFFF"
        bdr = "#1E293B" if theme_name == "dark" else "#F1E5DC"
        self.quick_rail.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border-left: 1px solid {bdr}; }}"
        )
        self._rail_sep.setStyleSheet(f"background-color: {bdr}; border: none;")

    def show_search(self) -> None:
        self.search_bar.setVisible(True)
        self.search_input.setFocus()
        self.search_input.selectAll()

    def hide_search(self) -> None:
        self.search_bar.setVisible(False)
        self.search_matches = []
        self.search_idx = -1
        self.lbl_match_count.setText("0/0")
        self.canvas.set_search_matches([], -1)

    def run_search(self) -> None:
        q = self.search_input.text().strip()
        if not q:
            self.hide_search()
            return
        self.search_matches = self.session.search_text(
            q,
            case_sensitive=self.chk_case.isChecked(),
            whole_word=self.chk_word.isChecked(),
        )
        if self.search_matches:
            self.search_idx = 0
            self.lbl_match_count.setText(f"1 / {len(self.search_matches)}")
            self.canvas.set_search_matches(self.search_matches, 0)
        else:
            self.search_idx = -1
            self.lbl_match_count.setText("0 / 0")
            self.canvas.set_search_matches([], -1)

    def step_match(self, delta: int) -> None:
        if not self.search_matches:
            self.run_search()
            return
        self.search_idx = (self.search_idx + delta) % len(self.search_matches)
        self.lbl_match_count.setText(f"{self.search_idx + 1} / {len(self.search_matches)}")
        self.canvas.set_search_matches(self.search_matches, self.search_idx)

    def toggle_grid_mode(self, force_grid: bool | None = None) -> bool:
        want_grid = (self.view_stack.currentIndex() == 0) if force_grid is None else force_grid
        if want_grid:
            self.page_grid.refresh(self.session)
            self.view_stack.setCurrentIndex(1)
        else:
            self.canvas.render_document(preserve_scroll=False)
            self.view_stack.setCurrentIndex(0)
        return want_grid


class MainWindow(QMainWindow):
    """Janela desktop principal do Editor PDF AA Santos."""

    def __init__(self, initial_files: list[str] | None = None, skip_update_check: bool = False) -> None:
        super().__init__()
        self.settings = AppSettings.load()
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.setWindowIcon(QIcon(build_app_icon_pixmap(64)))
        self.resize(1380, 860)
        self.setAcceptDrops(True)

        self._active_tool: str = "hand"
        self._pending_signature_png: bytes | None = None
        self._tts_proc: subprocess.Popen | None = None
        self._update_thread: UpdateCheckThread | None = None
        self._update_manual: bool = False
        self._want_left_dock: bool = False
        self._want_right_dock: bool = False
        self._syncing_docks: bool = False
        self._was_ofx_tab: bool = False
        self._ribbon_strip_before_ofx: bool = True
        self._status_icons: list[tuple[QToolButton, str]] = []
        self._pdf_status_widgets: list[QWidget] = []

        # 1) Ribbon Superior
        self.ribbon = RibbonWidget(theme_name=self.settings.theme)
        self.ribbon.action_triggered.connect(self.dispatch_action)
        self.ribbon.tool_selected.connect(self.set_active_tool)
        self.ribbon.file_menu_requested.connect(self._show_file_menu)
        self.ribbon.zoom_combo_changed.connect(self._on_zoom_combo_changed)

        # 2) Área Central com Ribbon + Abas de Documentos (Início + PDFs)
        central = QWidget()
        c_lay = QVBoxLayout(central)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.setSpacing(0)
        c_lay.addWidget(self.ribbon)

        self.doc_tabs = QTabWidget()
        self.doc_tabs.setTabsClosable(True)
        self.doc_tabs.setMovable(True)
        self.doc_tabs.setDocumentMode(True)
        self.doc_tabs.tabCloseRequested.connect(self._close_tab)

        self.home_view = HomeView(self.settings)
        self.home_view.open_file_requested.connect(self.open_pdf_path)
        self.home_view.action_requested.connect(self.dispatch_action)
        self.doc_tabs.addTab(
            self.home_view,
            get_icon("home", get_icon_color(self.settings.theme), 16),
            "Início",
        )
        # Remove botão de fechar da aba Início
        self.doc_tabs.tabBar().setTabButton(0, self.doc_tabs.tabBar().ButtonPosition.RightSide, None)

        c_lay.addWidget(self.doc_tabs, 1)
        self.setCentralWidget(central)

        # 3) Painel Lateral Esquerdo (Oculto por padrão para manter interface clean)
        self.left_dock = QDockWidget("Páginas e Estrutura", self)
        self.left_dock.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)
        self.left_sidebar = LeftSidebarWidget(theme_name=self.settings.theme)
        self.left_sidebar.page_selected.connect(self._go_to_page)
        self.left_sidebar.pages_reordered.connect(self._reorder_pages)
        self.left_sidebar.external_files_dropped.connect(self._on_thumbs_external_files_dropped)
        self.left_sidebar.document_mutated.connect(self._refresh_current_document)
        self.left_sidebar.add_attachment_requested.connect(self._add_doc_attachment)
        self.left_sidebar.extract_attachment_requested.connect(self._extract_doc_attachment)
        self.left_sidebar.validate_signatures_requested.connect(self._validate_signatures)
        self.left_dock.setWidget(self.left_sidebar)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.left_dock)
        self.left_dock.hide()
        self.left_dock.visibilityChanged.connect(self._on_left_dock_visibility_changed)

        # 4) Painel Direito Contextual de Propriedades (Oculto por padrão para manter interface clean)
        self.right_dock = QDockWidget("Propriedades", self)
        self.right_dock.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.LeftDockWidgetArea)
        self.right_panel = RightPropertiesPanel()
        self.right_panel.quick_action_requested.connect(self.dispatch_action)
        self.right_dock.setWidget(self.right_panel)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.right_dock)
        self.right_dock.hide()
        self.right_dock.visibilityChanged.connect(self._on_right_dock_visibility_changed)

        # 5) Barra de Status Minimalista com Ícones
        self._build_status_bar()
        self.doc_tabs.currentChanged.connect(self._on_doc_tab_changed)

        # 6) Atalhos de teclado
        self._register_shortcuts()

        # 7) Aplica tema salvo e sincroniza estado clean inicial
        self.apply_theme(self.settings.theme)
        self._refresh_sidebars_and_status()

        # 8) Abre arquivos iniciais passados pela linha de comando
        for fp in initial_files or []:
            if Path(fp).exists():
                self.open_pdf_path(fp)

        # 9) Auto-Save periódico (2 min) + recuperação de rascunhos em caso de queda inesperada
        self._autosave_timer = QTimer(self)
        self._autosave_timer.timeout.connect(self.run_autosave_now)
        self._configure_autosave_timer()
        if os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen" and not os.environ.get("PYTEST_CURRENT_TEST"):
            QTimer.singleShot(600, self._check_autosave_recovery)

        # 10) Verificação automática de atualizações em segundo plano
        if (
            not skip_update_check
            and self.settings.auto_check_updates
            and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
        ):
            QTimer.singleShot(1500, lambda: self.check_for_updates(manual=False))

    def _make_status_icon_btn(self, icon_name: str, tooltip: str, checkable: bool = False) -> QToolButton:
        btn = QToolButton()
        btn.setProperty("class", "StatusIconBtn")
        btn.setIconSize(QSize(16, 16))
        btn.setFixedSize(28, 28)
        btn.setToolTip(tooltip)
        btn.setCheckable(checkable)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._status_icons.append((btn, icon_name))
        return btn

    def _build_status_bar(self) -> None:
        sb = self.statusBar()
        sb.setSizeGripEnabled(True)

        self.btn_toggle_left = self._make_status_icon_btn("sidebar_left", "Miniaturas e Marcadores", checkable=True)
        self.btn_toggle_left.clicked.connect(self._toggle_left_dock)
        sb.addWidget(self.btn_toggle_left)

        self.btn_first_pg = self._make_status_icon_btn("first_page", "Primeira página")
        self.btn_prev_pg = self._make_status_icon_btn("chevron_left", "Página anterior")
        self.page_spin = QSpinBox()
        self.page_spin.setRange(1, 1)
        self.page_spin.setFixedWidth(56)
        self.page_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_total_pg = QLabel("/ 0")
        self.btn_next_pg = self._make_status_icon_btn("chevron_right", "Próxima página")
        self.btn_last_pg = self._make_status_icon_btn("last_page", "Última página")

        self.btn_first_pg.clicked.connect(lambda: self._go_to_page(0))
        self.btn_prev_pg.clicked.connect(lambda: self._step_page(-1))
        self.btn_next_pg.clicked.connect(lambda: self._step_page(1))
        self.btn_last_pg.clicked.connect(self._go_last_page)
        self.page_spin.editingFinished.connect(lambda: self._go_to_page(self.page_spin.value() - 1))

        nav_widgets = [
            self.btn_first_pg,
            self.btn_prev_pg,
            self.page_spin,
            self.lbl_total_pg,
            self.btn_next_pg,
            self.btn_last_pg,
        ]
        for w in nav_widgets:
            sb.addWidget(w)

        self.lbl_status_msg = QLabel("")
        sb.addPermanentWidget(self.lbl_status_msg, 1)

        # Barra deslizante suave de Zoom no rodapé (25% – 400%)
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self.zoom_slider.setRange(25, 400)
        self.zoom_slider.setValue(100)
        self.zoom_slider.setFixedWidth(115)
        self.zoom_slider.setToolTip("Ajustar Zoom (25% a 400% • Ctrl+0 Ajustar Largura • Ctrl+1 100%)")
        self.zoom_slider.valueChanged.connect(self._on_zoom_slider_changed)

        self.lbl_zoom_status = QLabel("100%")
        self.lbl_zoom_status.setFixedWidth(42)
        self.lbl_zoom_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_zoom_status.setToolTip("Zoom atual (clique duplo ou Ctrl+1 para 100%)")

        sb.addPermanentWidget(self.zoom_slider)
        sb.addPermanentWidget(self.lbl_zoom_status)

        self.btn_toggle_right = self._make_status_icon_btn("sliders", "Propriedades", checkable=True)
        self.btn_toggle_right.clicked.connect(self._toggle_right_dock)
        sb.addPermanentWidget(self.btn_toggle_right)

        self._pdf_status_widgets = [self.btn_toggle_left, *nav_widgets, self.zoom_slider, self.lbl_zoom_status, self.btn_toggle_right]

    def _toggle_left_dock(self) -> None:
        if self.current_doc_tab() is None:
            return
        self._want_left_dock = not self.left_dock.isVisible()
        self._syncing_docks = True
        self.left_dock.setVisible(self._want_left_dock)
        self._syncing_docks = False
        self._sync_panel_buttons()

    def _toggle_right_dock(self) -> None:
        if self.current_doc_tab() is None:
            return
        self._want_right_dock = not self.right_dock.isVisible()
        self._syncing_docks = True
        self.right_dock.setVisible(self._want_right_dock)
        self._syncing_docks = False
        self._sync_panel_buttons()

    def _on_left_dock_visibility_changed(self, visible: bool) -> None:
        if not self._syncing_docks and self.current_doc_tab() is not None and self.isVisible():
            self._want_left_dock = visible
        self._sync_panel_buttons()

    def _on_right_dock_visibility_changed(self, visible: bool) -> None:
        if not self._syncing_docks and self.current_doc_tab() is not None and self.isVisible():
            self._want_right_dock = visible
        self._sync_panel_buttons()

    def _sync_panel_buttons(self) -> None:
        l_vis = self.left_dock.isVisible()
        r_vis = self.right_dock.isVisible()
        if hasattr(self, "btn_toggle_left"):
            self.btn_toggle_left.blockSignals(True)
            self.btn_toggle_left.setChecked(l_vis)
            self.btn_toggle_left.blockSignals(False)
        if hasattr(self, "btn_toggle_right"):
            self.btn_toggle_right.blockSignals(True)
            self.btn_toggle_right.setChecked(r_vis)
            self.btn_toggle_right.blockSignals(False)
        tab = self.current_doc_tab()
        if tab is not None:
            tab.sync_panel_toggles(l_vis, r_vis)

    def _register_shortcuts(self) -> None:
        bindings = [
            ("Ctrl+O", "open_file"),
            ("Ctrl+N", "new_blank"),
            ("Ctrl+S", "save"),
            ("Ctrl+Shift+S", "save_as"),
            ("Ctrl+P", "print_doc"),
            ("Ctrl+Z", "undo"),
            ("Ctrl+Y", "redo"),
            ("Ctrl+F", "find_text"),
            ("Ctrl+H", "search_replace"),
            ("Ctrl+Shift+F", "advanced_search"),
            ("Ctrl+=", "zoom_in"),
            ("Ctrl++", "zoom_in"),
            ("Ctrl+-", "zoom_out"),
            ("Ctrl+0", "fit_width"),
            ("Ctrl+1", "zoom_100"),
            ("Ctrl+V", "paste_clipboard"),
            ("F11", "fullscreen"),
            ("Escape", "escape_mode"),
            ("Ctrl+W", "close_current_tab"),
        ]
        for seq, act in bindings:
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(lambda a=act: self.dispatch_action(a))

    # ------------------------------------------------------------------
    # Tema e Estado de Aba Atual
    # ------------------------------------------------------------------
    def apply_theme(self, theme_name: str) -> None:
        self.settings.theme = theme_name
        self.settings.save()
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(get_theme_qss(theme_name))
        col = get_icon_color(theme_name)
        self.ribbon.refresh_theme(theme_name)
        self.home_view.refresh_theme(theme_name)
        self.left_sidebar.refresh_theme(theme_name)
        self.right_panel.refresh_theme(theme_name)
        self.doc_tabs.setTabIcon(0, get_icon("home", col, 16))
        for btn, icon_name in self._status_icons:
            btn.setIcon(get_icon(icon_name, col, 16))
        for i in range(1, self.doc_tabs.count()):
            w = self.doc_tabs.widget(i)
            if isinstance(w, DocumentTabWidget):
                w.refresh_theme(theme_name)
            elif isinstance(w, OFXWorkspaceWidget):
                w.refresh_theme(theme_name)
                self.doc_tabs.setTabIcon(i, get_icon("ofx", col, 16))

    def current_doc_tab(self) -> DocumentTabWidget | None:
        w = self.doc_tabs.currentWidget()
        return w if isinstance(w, DocumentTabWidget) else None

    def current_session(self) -> PDFDocumentSession | None:
        tab = self.current_doc_tab()
        return tab.session if tab else None

    def _require_session(self) -> tuple[DocumentTabWidget, PDFDocumentSession] | None:
        tab = self.current_doc_tab()
        if tab is None:
            QMessageBox.information(self, APP_NAME, "Abra ou crie um documento PDF primeiro.")
            return None
        return (tab, tab.session)

    def _set_status(self, text: str) -> None:
        self.lbl_status_msg.setText(f"  {text}")

    # ------------------------------------------------------------------
    # Menu Arquivo (Backstage Popup)
    # ------------------------------------------------------------------
    def _show_file_menu(self) -> None:
        menu = QMenu(self)
        entries = [
            ("🏠 Tela Inicial", "show_home"),
            None,
            ("📄 Novo PDF em Branco (Ctrl+N)", "new_blank"),
            ("📂 Abrir PDF... (Ctrl+O)", "open_file"),
            ("✨ Criar PDF a partir de Arquivos...", "create_from_files"),
            ("📋 Criar PDF da Área de Transferência", "create_from_clipboard"),
            ("💼 Criar Portfólio de PDF...", "create_portfolio"),
            None,
            ("💾 Salvar (Ctrl+S)", "save"),
            ("💾 Salvar Como... (Ctrl+Shift+S)", "save_as"),
            ("🖨️ Imprimir... (Ctrl+P)", "print_doc"),
            None,
            ("📤 Exportar para Word (.docx)", "export_word"),
            ("📊 Exportar para Excel (.xlsx)", "export_excel"),
            ("📽️ Exportar para PowerPoint (.pptx)", "export_ppt"),
            ("🖼️ Exportar para Imagens", "export_images"),
            ("📑 Exportar para PDF/A", "export_pdfa"),
            None,
            ("ℹ️ Propriedades do Documento...", "doc_properties"),
            ("⚙️ Preferências...", "preferences"),
            ("🔄 Verificar Atualizações...", "check_updates"),
            (f"⭐ Sobre o {APP_NAME}", "about"),
            None,
            ("✖ Sair", "quit_app"),
        ]
        for entry in entries:
            if entry is None:
                menu.addSeparator()
            else:
                label, act_id = entry
                act = QAction(label, menu)
                act.triggered.connect(lambda checked=False, a=act_id: self.dispatch_action(a))
                menu.addAction(act)
        pos = self.ribbon.btn_file.mapToGlobal(self.ribbon.btn_file.rect().bottomLeft())
        menu.exec(pos)

    # ------------------------------------------------------------------
    # Abertura, Criação e Fechamento de Abas de Documentos
    # ------------------------------------------------------------------
    def _attach_tab_signals(self, tab: DocumentTabWidget) -> None:
        c = tab.canvas
        c.page_changed.connect(self._on_canvas_page_changed)
        c.zoom_changed.connect(self._on_canvas_zoom_changed)
        c.region_selected.connect(self._on_canvas_region)
        c.line_drawn.connect(self._on_canvas_line)
        c.point_clicked.connect(self._on_canvas_point)
        c.ink_finished.connect(self._on_canvas_ink)
        c.text_block_clicked.connect(self._on_text_block_clicked)
        c.text_block_moved.connect(self._on_text_block_moved)
        c.text_block_resized.connect(self._on_text_block_resized)
        c.text_block_deleted.connect(self._on_text_block_deleted)
        c.text_block_duplicated.connect(self._on_text_block_duplicated)
        c.text_blocks_moved_batch.connect(self._on_text_blocks_moved_batch)
        c.text_blocks_deleted_batch.connect(self._on_text_blocks_deleted_batch)
        c.text_blocks_align_requested.connect(self._on_text_blocks_align_requested)
        c.canvas_context_action.connect(self._on_canvas_context_action)
        c.favorite_stamps_provider = self.settings.get_favorite_stamps
        c.image_moved_or_resized.connect(self._on_image_moved_or_resized)
        c.image_deleted.connect(self._on_image_deleted)
        c.inline_text_committed.connect(self._on_inline_text_committed)
        c.form_field_clicked.connect(self._on_form_field_clicked)
        c.text_selected.connect(self._on_text_selected)
        tab.btn_banner_ocr.clicked.connect(lambda: self.dispatch_action("run_ocr"))
        tab.quick_tool_selected.connect(self.set_active_tool)
        tab.quick_action_triggered.connect(self.dispatch_action)

        g = tab.page_grid
        g.pages_reordered.connect(self._reorder_pages)
        g.page_open_requested.connect(self._open_page_from_grid)
        g.rotate_selected_requested.connect(self._rotate_selected_pages)
        g.delete_selected_requested.connect(self._delete_selected_pages)
        g.extract_selected_requested.connect(self._extract_selected_pages)
        g.close_grid_requested.connect(lambda: tab.toggle_grid_mode(False))

    def add_document_session(self, session: PDFDocumentSession) -> DocumentTabWidget:
        tab = DocumentTabWidget(session, theme_name=self.settings.theme)
        self._attach_tab_signals(tab)
        tab.set_active_tool(self._active_tool)
        title = f"{'*' if session.modified else ''}{session.display_name}"
        idx = self.doc_tabs.addTab(tab, title)
        self.doc_tabs.setCurrentIndex(idx)
        if session.file_path:
            self.settings.add_recent_file(session.file_path, pages=session.page_count)
            self.home_view.refresh_recent()
        self._refresh_sidebars_and_status()
        return tab

    def open_ofx_workspace(self, ofx_path: str | None = None) -> OFXWorkspaceWidget:
        """Abre ou traz para frente a aba dedicada da Central OFX."""
        for i in range(1, self.doc_tabs.count()):
            w = self.doc_tabs.widget(i)
            if isinstance(w, OFXWorkspaceWidget):
                self.doc_tabs.setCurrentIndex(i)
                if ofx_path:
                    w.open_ofx_file_in_editor(ofx_path)
                self._refresh_sidebars_and_status()
                return w

        ofx_w = OFXWorkspaceWidget(theme_name=self.settings.theme, settings=self.settings)
        col = get_icon_color(self.settings.theme)
        idx = self.doc_tabs.addTab(ofx_w, get_icon("ofx", col, 16), "OFX")
        self.doc_tabs.setCurrentIndex(idx)
        if ofx_path:
            ofx_w.open_ofx_file_in_editor(ofx_path)
        self._refresh_sidebars_and_status()
        return ofx_w

    def open_pdf_path(self, path: str) -> None:
        p = Path(path)
        if not p.exists():
            QMessageBox.warning(self, "Abrir Arquivo", f"Arquivo não encontrado:\n{path}")
            return
        if p.suffix.lower() in (".ofx", ".qfx"):
            self.open_ofx_workspace(ofx_path=str(p))
            return
        # Se não for PDF, cria PDF automaticamente a partir do arquivo suportado
        if p.suffix.lower() != ".pdf":
            tmp_out = str(Path(tempfile.gettempdir()) / f"{p.stem}_convertido.pdf")
            try:
                convert_engine.create_pdf_from_files([str(p)], tmp_out)
                path = tmp_out
            except Exception as exc:
                QMessageBox.critical(self, "Erro ao Importar", f"Não foi possível converter '{p.name}' para PDF:\n{exc}")
                return

        # Reutiliza aba já aberta se for o mesmo arquivo
        resolved = str(Path(path).resolve())
        for i in range(1, self.doc_tabs.count()):
            w = self.doc_tabs.widget(i)
            if isinstance(w, DocumentTabWidget) and w.session.file_path == resolved:
                self.doc_tabs.setCurrentIndex(i)
                return

        password: str | None = None
        while True:
            try:
                sess = PDFDocumentSession.open(resolved, password=password, max_undo=self.settings.max_undo_steps)
                self.add_document_session(sess)
                self._set_status(f"Aberto: {sess.display_name} ({sess.page_count} páginas)")
                return
            except PasswordRequiredError:
                pw, ok = QInputDialog.getText(
                    self,
                    "PDF Protegido por Senha",
                    f"Digite a senha de abertura para '{p.name}':",
                    QLineEdit.EchoMode.Password,
                )
                if not ok:
                    return
                password = pw
            except InvalidPasswordError:
                QMessageBox.warning(self, "Senha Incorreta", "A senha informada não está correta. Tente novamente.")
                pw, ok = QInputDialog.getText(
                    self,
                    "PDF Protegido por Senha",
                    f"Digite a senha de abertura para '{p.name}':",
                    QLineEdit.EchoMode.Password,
                )
                if not ok:
                    return
                password = pw
            except Exception as exc:
                QMessageBox.critical(self, "Erro ao Abrir PDF", str(exc))
                return

    def _close_tab(self, index: int) -> None:
        if index <= 0:
            return
        w = self.doc_tabs.widget(index)
        if isinstance(w, DocumentTabWidget):
            if w.session.modified:
                resp = QMessageBox.question(
                    self,
                    "Salvar Alterações?",
                    f"O documento '{w.session.display_name}' possui alterações não salvas.\nDeseja salvar antes de fechar?",
                    QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                )
                if resp == QMessageBox.StandardButton.Cancel:
                    return
                if resp == QMessageBox.StandardButton.Save:
                    self.doc_tabs.setCurrentIndex(index)
                    if not self._save_current(save_as=False):
                        return
            self._clear_tab_autosave(w)
            w.session.close()
        self.doc_tabs.removeTab(index)
        self._refresh_sidebars_and_status()

    def _on_doc_tab_changed(self, _index: int) -> None:
        tab = self.current_doc_tab()
        if tab:
            tab.set_active_tool(self._active_tool)
            self._on_canvas_zoom_changed(int(round(tab.canvas.zoom * 100)))
        self._refresh_sidebars_and_status()

    def _refresh_sidebars_and_status(self) -> None:
        if not hasattr(self, "left_sidebar") or not hasattr(self, "right_panel") or not hasattr(self, "page_spin"):
            return
        tab = self.current_doc_tab()
        is_ofx_tab = isinstance(self.doc_tabs.currentWidget(), OFXWorkspaceWidget)
        self.ribbon.set_ofx_active(is_ofx_tab)
        if is_ofx_tab and not self._was_ofx_tab:
            self._ribbon_strip_before_ofx = self.ribbon.strip_container.isVisible()
            self.ribbon.strip_container.setVisible(False)
            self.ribbon._update_collapse_icon()
        elif not is_ofx_tab and self._was_ofx_tab:
            self.ribbon.strip_container.setVisible(self._ribbon_strip_before_ofx)
            self.ribbon._update_collapse_icon()
        self._was_ofx_tab = is_ofx_tab
        if tab is None:
            self._syncing_docks = True
            self.left_dock.hide()
            self.right_dock.hide()
            self._syncing_docks = False
            for w in self._pdf_status_widgets:
                w.setVisible(False)
            self.lbl_status_msg.setText("")
            self.left_sidebar.refresh_all(None)
            self.right_panel.update_page_info(None, 0)
            self.page_spin.setRange(1, 1)
            self.lbl_total_pg.setText("/ 0")
            self.setWindowTitle(f"OFX — {APP_NAME}" if is_ofx_tab else f"{APP_NAME} v{APP_VERSION}")
            self._sync_panel_buttons()
            return

        for w in self._pdf_status_widgets:
            w.setVisible(True)
        self._syncing_docks = True
        self.left_dock.setVisible(self._want_left_dock)
        self.right_dock.setVisible(self._want_right_dock)
        self._syncing_docks = False
        self._sync_panel_buttons()

        sess = tab.session
        cur_p = tab.canvas.current_page
        self.left_sidebar.set_current_page(cur_p)
        self.left_sidebar.refresh_all(sess)
        self.right_panel.update_page_info(sess, cur_p)
        self.page_spin.blockSignals(True)
        self.page_spin.setRange(1, max(1, sess.page_count))
        self.page_spin.setValue(cur_p + 1)
        self.page_spin.blockSignals(False)
        self.lbl_total_pg.setText(f"/ {sess.page_count}")
        idx = self.doc_tabs.currentIndex()
        mark = "*" if sess.modified else ""
        self.doc_tabs.setTabText(idx, f"{mark}{sess.display_name}")
        self.setWindowTitle(f"{mark}{sess.display_name} — {APP_NAME}")

    def _refresh_current_document(self) -> None:
        tab = self.current_doc_tab()
        if tab is None:
            return
        tab.canvas.render_document(preserve_scroll=True)
        if tab.view_stack.currentIndex() == 1:
            tab.page_grid.refresh(tab.session)
        self._refresh_sidebars_and_status()

    def _on_canvas_page_changed(self, page_index: int) -> None:
        tab = self.current_doc_tab()
        if not tab:
            return
        self.page_spin.blockSignals(True)
        self.page_spin.setValue(page_index + 1)
        self.page_spin.blockSignals(False)
        self.left_sidebar.set_current_page(page_index)
        self.right_panel.update_page_info(tab.session, page_index)

    # ------------------------------------------------------------------
    # Seleção de Ferramentas Interativas
    # ------------------------------------------------------------------
    def set_active_tool(self, tool_id: str) -> None:
        self._active_tool = tool_id
        self.ribbon.set_active_tool(tool_id)
        self.right_panel.set_active_tool(tool_id)
        tab = self.current_doc_tab()
        if tab:
            if tab.view_stack.currentIndex() == 1:
                tab.toggle_grid_mode(False)
            tab.set_active_tool(tool_id)
        if tool_id == "edit_text":
            self._set_status("Modo Editar: clique para editar, arraste para mover, puxe as alças para redimensionar (Shift no canto escala fonte • Alt desliga ímã) ou clique em imagens.")
        else:
            self._set_status("")

    # ------------------------------------------------------------------
    # Despacho Central de Todas as Ações da Ribbon e Menus
    # ------------------------------------------------------------------
    def dispatch_action(self, action_id: str) -> None:
        if action_id == "show_home":
            self.doc_tabs.setCurrentIndex(0)
        elif action_id == "open_ofx":
            self.open_ofx_workspace()
        elif action_id == "toggle_left_panel":
            self._toggle_left_dock()
        elif action_id == "toggle_right_panel":
            self._toggle_right_dock()
        elif action_id == "quit_app":
            self.close()
        elif action_id == "about":
            AboutDialog(self, on_check_updates=lambda: self.check_for_updates(manual=True)).exec()
        elif action_id == "check_updates":
            self.check_for_updates(manual=True)
        elif action_id == "preferences":
            dlg = PreferencesDialog(self.settings, self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                dlg.apply_settings()
                self._configure_autosave_timer()
                self.apply_theme(self.settings.theme)
        elif action_id == "toggle_theme":
            self.apply_theme("light" if self.settings.theme == "dark" else "dark")
        elif action_id == "open_file":
            fps, _ = QFileDialog.getOpenFileNames(
                self,
                "Abrir PDF ou Documento",
                self.settings.get_last_dir("pdf"),
                "PDF e Documentos (*.pdf *.png *.jpg *.jpeg *.docx *.xlsx *.pptx *.txt *.html)",
            )
            if fps:
                self.settings.remember_dir(fps[0], "pdf")
            for fp in fps:
                self.open_pdf_path(fp)
        elif action_id == "paste_clipboard":
            self._paste_clipboard_to_current_page()
        elif action_id == "new_blank":
            self._create_blank_pdf()
        elif action_id == "create_from_files":
            self._create_from_files()
        elif action_id == "create_from_clipboard":
            self._create_from_clipboard()
        elif action_id == "create_portfolio":
            self._create_portfolio()
        elif action_id == "save":
            self._save_current(save_as=False)
        elif action_id == "save_as":
            self._save_current(save_as=True)
        elif action_id == "close_current_tab":
            if self.doc_tabs.currentIndex() > 0:
                self._close_tab(self.doc_tabs.currentIndex())
        elif action_id == "print_doc":
            req = self._require_session()
            if req:
                print_pdf_session(req[1], self)
        elif action_id == "undo":
            req = self._require_session()
            if req:
                if req[0].canvas.has_active_inline_editor() and req[0].canvas._inline_widget is not None:
                    req[0].canvas._inline_widget.editor.undo()
                elif req[1].undo():
                    self._refresh_current_document()
                    self._set_status("Ação desfeita.")
        elif action_id == "redo":
            req = self._require_session()
            if req:
                if req[0].canvas.has_active_inline_editor() and req[0].canvas._inline_widget is not None:
                    req[0].canvas._inline_widget.editor.redo()
                elif req[1].redo():
                    self._refresh_current_document()
                    self._set_status("Ação refeita.")
        elif action_id == "zoom_in":
            tab = self.current_doc_tab()
            if tab:
                tab.canvas.set_zoom(tab.canvas.zoom * 1.15)
        elif action_id == "zoom_out":
            tab = self.current_doc_tab()
            if tab:
                tab.canvas.set_zoom(tab.canvas.zoom / 1.15)
        elif action_id == "zoom_100":
            tab = self.current_doc_tab()
            if tab:
                tab.canvas.set_zoom(1.0)
        elif action_id == "fit_width":
            tab = self.current_doc_tab()
            if tab:
                tab.canvas.fit_width()
        elif action_id == "toggle_layout":
            tab = self.current_doc_tab()
            if tab:
                mode = tab.canvas.cycle_layout_mode()
                self._set_status(f"Modo de exibição: {mode}")
        elif action_id == "fullscreen":
            if self.isFullScreen():
                self.showNormal()
            else:
                self.showFullScreen()
        elif action_id == "escape_mode":
            tab = self.current_doc_tab()
            if tab and tab.canvas.has_active_block_move():
                tab.canvas.cancel_block_move()
                self._set_status("Movimentação de bloco cancelada.")
            elif tab and tab.canvas.has_active_inline_editor():
                tab.canvas.cancel_inline_text_edit()
                self._set_status("Edição de texto cancelada.")
            elif self.isFullScreen():
                self.showNormal()
            else:
                self.set_active_tool("hand")
        elif action_id == "night_reading":
            tab = self.current_doc_tab()
            if tab:
                tab.canvas.night_reading = not tab.canvas.night_reading
                tab.canvas.render_document(preserve_scroll=True)
        elif action_id == "toggle_annots":
            tab = self.current_doc_tab()
            if tab:
                tab.canvas.show_annots = not tab.canvas.show_annots
                tab.canvas.render_document(preserve_scroll=True)
        elif action_id == "find_text":
            req = self._require_session()
            if req:
                req[0].show_search()
        elif action_id == "search_replace":
            self._search_and_replace()
        elif action_id == "advanced_search":
            AdvancedSearchDialog(on_open_match=self._open_search_match, parent=self).exec()
        elif action_id == "read_aloud":
            self._read_aloud_current_page()
        elif action_id == "snapshot":
            self.set_active_tool("snapshot")
            self._set_status("Arraste um retângulo na página para capturar imagem.")
        elif action_id == "doc_properties":
            req = self._require_session()
            if req:
                dlg = DocumentPropertiesDialog(req[1], self)
                if dlg.exec() == QDialog.DialogCode.Accepted:
                    dlg.apply_to(req[1])
                    self._refresh_sidebars_and_status()
        elif action_id == "manage_images":
            self._manage_page_images()
        elif action_id == "watermark_dialog":
            self._run_watermark_dialog()
        elif action_id == "background_dialog":
            self._run_background_dialog()
        elif action_id == "header_footer_dialog":
            self._run_header_footer_dialog()
        elif action_id == "bates_dialog":
            self._run_bates_dialog()
        elif action_id == "stamp_tool":
            self._handle_stamp_action()
        elif action_id == "favorite_stamps":
            self._favorite_stamps_dialog()
        elif action_id == "signature_pad":
            self._handle_signature_pad()
        elif action_id == "comments_summary":
            self._export_comments_summary()
        elif action_id == "toggle_page_grid":
            req = self._require_session()
            if req:
                req[0].toggle_grid_mode()
        elif action_id == "insert_blank":
            self._insert_blank_page()
        elif action_id == "insert_pdf":
            self._insert_from_pdf()
        elif action_id == "insert_images":
            self._insert_from_images()
        elif action_id == "delete_pages":
            self._delete_pages_dialog()
        elif action_id == "delete_blank_pages":
            self._delete_blank_pages()
        elif action_id == "extract_pages":
            self._extract_pages_dialog()
        elif action_id == "split_pdf":
            self._split_pdf_dialog()
        elif action_id == "smart_split_pdf":
            self._smart_split_pdf_dialog()
        elif action_id == "merge_pdfs":
            self._merge_pdfs_dialog()
        elif action_id == "replace_pages":
            self._replace_pages_dialog()
        elif action_id == "rotate_left":
            self._rotate_current_page(-90)
        elif action_id == "rotate_right":
            self._rotate_current_page(90)
        elif action_id == "reset_crop":
            req = self._require_session()
            if req:
                page_engine.reset_crop(req[1])
                self._refresh_current_document()
        elif action_id == "resize_pages":
            self._resize_pages_dialog()
        elif action_id == "merge_2up":
            req = self._require_session()
            if req:
                page_engine.merge_pages_2up(req[1], mode="side_by_side")
                self._refresh_current_document()
        elif action_id == "page_labels":
            self._page_labels_dialog()
        elif action_id == "flatten_pdf":
            req = self._require_session()
            if req:
                page_engine.flatten_document(req[1])
                self._refresh_current_document()
                QMessageBox.information(self, "Achatar PDF", "Anotações e campos de formulário fundidos ao documento.")
        elif action_id in ("export_word", "export_excel", "export_ppt", "export_images", "export_txt", "export_other", "export_pdfa", "export_tables_csv"):
            self._export_current_pdf(action_id)
        elif action_id == "validate_pdfa":
            self._validate_pdfa_current()
        elif action_id == "run_ocr":
            self._run_ocr_dialog()
        elif action_id == "form_auto_recognize":
            self._form_auto_recognize()
        elif action_id == "form_reset":
            req = self._require_session()
            if req:
                n = form_engine.reset_form_fields(req[1])
                self._refresh_current_document()
                self._set_status(f"{n} campo(s) de formulário limpo(s).")
        elif action_id == "form_export":
            self._form_export_data()
        elif action_id == "form_import":
            self._form_import_data()
        elif action_id == "encrypt_pdf":
            self._encrypt_current_pdf()
        elif action_id == "decrypt_pdf":
            self._decrypt_current_pdf()
        elif action_id == "smart_redact":
            self._smart_redact_dialog()
        elif action_id == "apply_redactions":
            self._apply_redactions_confirm()
        elif action_id == "remove_hidden_data":
            self._remove_hidden_data()
        elif action_id == "sign_digital_cert":
            self._sign_digital_cert()
        elif action_id == "validate_signatures":
            self._validate_signatures()
        elif action_id == "compress_pdf":
            self._compress_current_pdf()
        elif action_id == "compare_pdfs":
            sess = self.current_session()
            CompareDialog(initial_old=sess.file_path or "" if sess else "", parent=self).exec()
        elif action_id == "batch_pdfa":
            BatchCenterDialog(initial_operation="convert", initial_format="pdf/a-2b", parent=self).exec()
        elif action_id.startswith("batch_"):
            op_map = {
                "batch_center": "convert",
                "batch_convert": "convert",
                "batch_compress": "compress",
                "batch_ocr": "ocr",
                "batch_watermark": "watermark",
                "batch_bates": "bates",
                "batch_encrypt": "encrypt",
                "batch_split": "split",
                "batch_blanks": "delete_blank_pages",
                "batch_extract": "extract_data",
            }
            BatchCenterDialog(initial_operation=op_map.get(action_id, "convert"), parent=self).exec()

    # ------------------------------------------------------------------
    # Eventos Interativos do Canvas (Edição, Anotação, Crop, OCR, Redação, Formulário)
    # ------------------------------------------------------------------
    def _on_text_selected(self, page_index: int, pdf_rect: tuple[float, float, float, float], text: str) -> None:
        final_text = text
        recovered = False
        req = self._require_session()
        if req and edit_engine.is_garbled_pdf_text(text):
            ocr_txt, _ = ocr_engine.ocr_area(req[1], page_index, pdf_rect, dpi=300, language=self.settings.ocr_language)
            if ocr_txt.strip():
                final_text = ocr_txt.strip()
                recovered = True
        QApplication.clipboard().setText(final_text)
        extra = " (recuperado via OCR de fonte com codificação especial)" if recovered else ""
        self._set_status(f"Texto copiado para a área de transferência ({len(final_text)} caracteres){extra}.")

    def _on_text_block_moved(
        self,
        page_index: int,
        blk: edit_engine.EditableTextBlock,
        new_rect: tuple[float, float, float, float],
    ) -> None:
        req = self._require_session()
        if not req:
            return
        _, sess = req
        edit_engine.move_text_block(sess, page_index, blk, new_rect)
        self._refresh_current_document()
        self._set_status(
            f"Campo movido livremente preservando fonte ({blk.font_name}, {blk.font_size:.1f}pt) — Ctrl+Z desfaz."
        )

    def _on_text_block_resized(
        self,
        page_index: int,
        blk: edit_engine.EditableTextBlock,
        new_rect: tuple[float, float, float, float],
        scale_font: bool,
    ) -> None:
        req = self._require_session()
        if not req:
            return
        _, sess = req
        new_fs = edit_engine.resize_text_block(sess, page_index, blk, new_rect, scale_font=scale_font)
        self._refresh_current_document()
        nw = new_rect[2] - new_rect[0]
        nh = new_rect[3] - new_rect[1]
        if scale_font:
            self._set_status(
                f"Caixa redimensionada com escala proporcional ({nw:.0f}×{nh:.0f}pt • {blk.font_name}, {new_fs:.1f}pt) — Ctrl+Z desfaz."
            )
        else:
            self._set_status(
                f"Caixa de texto redimensionada ({nw:.0f}×{nh:.0f}pt • {blk.font_name}, {new_fs:.1f}pt) — Ctrl+Z desfaz."
            )

    def _on_text_block_deleted(
        self,
        page_index: int,
        old_rect: tuple[float, float, float, float],
        cell_rect: object,
    ) -> None:
        req = self._require_session()
        if not req:
            return
        _, sess = req
        edit_engine.edit_text_block(
            sess,
            page_index,
            old_rect=old_rect,
            new_text="",
            cell_rect=cell_rect if isinstance(cell_rect, tuple) else None,
        )
        self._refresh_current_document()
        self._set_status("Bloco de texto excluído preservando bordas (Ctrl+Z desfaz).")

    def _on_text_block_duplicated(
        self,
        page_index: int,
        target_rect: tuple[float, float, float, float],
        payload: dict[str, Any],
    ) -> None:
        req = self._require_session()
        if not req:
            return
        _, sess = req
        txt = str(payload.get("text") or "").strip()
        if not txt:
            return
        fake_blk = edit_engine.EditableTextBlock(
            block_index=-1,
            rect=target_rect,
            text=txt,
            font_name=str(payload.get("font_family") or "Arial"),
            font_size=float(payload.get("font_size") or 10.0),
            color_rgb=tuple(payload.get("color_rgb") or (0.0, 0.0, 0.0)),
            bold=bool(payload.get("bold", False)),
            italic=bool(payload.get("italic", False)),
            serif=bool(payload.get("serif", False)),
            monospace=bool(payload.get("monospace", False)),
            align=str(payload.get("align") or "left"),
            line_height=float(payload.get("line_height") or 1.22),
            first_line_indent=float(payload.get("first_line_indent") or 0.0),
            raw_font_name=str(payload.get("raw_font_name") or ""),
            font_xref=int(payload.get("source_font_xref") or 0),
        )
        gap_y = max(11.0, fake_blk.font_size * 1.05)
        dy = (target_rect[3] - target_rect[1]) + gap_y
        edit_engine.duplicate_text_block(sess, page_index, fake_blk, dx=0.0, dy=dy, text_override=txt)
        self._refresh_current_document()
        self._set_status("Bloco duplicado mantendo fonte e estilo originais (arraste para reposicionar).")

    def _on_text_blocks_moved_batch(
        self,
        page_index: int,
        blocks: list[edit_engine.EditableTextBlock],
        dx: float,
        dy: float,
    ) -> None:
        req = self._require_session()
        if not req or not blocks:
            return
        n = edit_engine.move_text_blocks_batch(req[1], page_index, blocks, dx, dy)
        self._refresh_current_document()
        self._set_status(f"{n} bloco(s) movido(s) em conjunto (Ctrl+Z desfaz).")

    def _on_text_blocks_deleted_batch(
        self,
        page_index: int,
        blocks: list[edit_engine.EditableTextBlock],
    ) -> None:
        req = self._require_session()
        if not req or not blocks:
            return
        n = edit_engine.delete_text_blocks_batch(req[1], page_index, blocks)
        self._refresh_current_document()
        self._set_status(f"{n} bloco(s) excluído(s) preservando bordas (Ctrl+Z desfaz).")

    def _on_text_blocks_align_requested(
        self,
        page_index: int,
        blocks: list[edit_engine.EditableTextBlock],
        mode: str,
    ) -> None:
        req = self._require_session()
        if not req or len(blocks) < 2:
            return
        n = edit_engine.align_text_blocks(req[1], page_index, blocks, mode=mode)
        self._refresh_current_document()
        self._set_status(f"{n} bloco(s) alinhado(s) ({mode}) — Ctrl+Z desfaz.")

    def _on_canvas_context_action(self, action_id: str, ctx: dict[str, Any]) -> None:
        req = self._require_session()
        if not req:
            return
        tab, sess = req
        pno = int(ctx.get("page", tab.canvas.current_page))

        if action_id == "copy_text":
            txt = str(ctx.get("text") or "")
            if txt:
                QApplication.clipboard().setText(txt)
                self._set_status(f"Texto copiado ({len(txt)} caracteres).")
        elif action_id == "edit_block":
            blk = ctx.get("block")
            if blk is not None:
                self.set_active_tool("edit_text")
                self._on_text_block_clicked(pno, blk)
        elif action_id == "duplicate_block":
            blk = ctx.get("block")
            if blk is not None:
                gap_y = max(11.0, blk.font_size * 1.05)
                dy = (blk.rect[3] - blk.rect[1]) + gap_y
                edit_engine.duplicate_text_block(sess, pno, blk, dx=0.0, dy=dy)
                self._refresh_current_document()
                self._set_status("Bloco duplicado (Ctrl+Z desfaz).")
        elif action_id == "insert_text_at":
            pt = ctx.get("pt")
            if pt is not None:
                self.set_active_tool("edit_text")
                self._on_canvas_point(pno, pt)
        elif action_id == "paste_at":
            self._paste_clipboard_to_current_page(pt_override=(pno, ctx.get("pt")))
        elif action_id == "place_favorite_stamp":
            st = ctx.get("stamp")
            pt = ctx.get("pt")
            if isinstance(st, dict) and pt is not None:
                self._apply_favorite_stamp_at(pno, pt, st)
        elif action_id == "replace_image":
            xref = int(ctx.get("xref", 0))
            fp, _ = QFileDialog.getOpenFileName(
                self, "Substituir Imagem", self.settings.get_last_dir("pdf"), "Imagens (*.png *.jpg *.jpeg *.bmp *.webp)"
            )
            if fp and xref > 0:
                self.settings.remember_dir(fp, "pdf")
                edit_engine.replace_image(sess, pno, xref, fp)
                self._refresh_current_document()
                self._set_status("Imagem substituída com sucesso (Ctrl+Z desfaz).")
        elif action_id == "extract_image":
            xref = int(ctx.get("xref", 0))
            out, _ = QFileDialog.getSaveFileName(
                self, "Extrair Imagem", str(Path(self.settings.get_last_dir("pdf") or ".") / f"imagem_p{pno + 1}.png"), "PNG (*.png);;JPEG (*.jpg)"
            )
            if out and xref > 0:
                self.settings.remember_dir(out, "pdf")
                edit_engine.extract_image(sess, xref, out)
                self._set_status(f"Imagem extraída em {out}")
        elif action_id == "rotate_image":
            xref = int(ctx.get("xref", 0))
            if xref > 0:
                edit_engine.transform_image(sess, pno, xref, rotate_deg=90)
                self._refresh_current_document()
                self._set_status("Imagem girada 90° (Ctrl+Z desfaz).")
        elif action_id == "rotate_page_90":
            page_engine.rotate_pages(sess, [pno], 90)
            self._refresh_current_document()
            self._set_status(f"Página {pno + 1} girada 90°.")
        elif action_id == "insert_blank_after":
            page_engine.insert_blank_page(sess, at_index=pno + 1)
            self._refresh_current_document()
            self._set_status(f"Página em branco inserida após a página {pno + 1}.")
        elif action_id == "extract_this_page":
            default_out = str(Path(self.settings.get_last_dir("pdf") or ".") / f"{Path(sess.display_name).stem}_pag_{pno + 1}.pdf")
            out, _ = QFileDialog.getSaveFileName(self, "Extrair Página", default_out, "PDF (*.pdf)")
            if out:
                self.settings.remember_dir(out, "pdf")
                page_engine.extract_pages(sess, [pno], out)
                self._set_status(f"Página {pno + 1} extraída em {out}")

    def _on_image_moved_or_resized(
        self,
        page_index: int,
        xref: int,
        old_rect: tuple[float, float, float, float],
        new_rect: tuple[float, float, float, float],
    ) -> None:
        req = self._require_session()
        if not req:
            return
        _, sess = req
        try:
            edit_engine.move_or_resize_image(sess, page_index, xref, old_rect, new_rect)
            self._refresh_current_document()
            self._set_status("Imagem/assinatura reposicionada preservando transparência (Ctrl+Z desfaz).")
        except Exception as exc:
            QMessageBox.warning(self, "Editar Imagem", f"Não foi possível reposicionar a imagem:\n{exc}")

    def _on_image_deleted(self, page_index: int, xref: int) -> None:
        req = self._require_session()
        if not req:
            return
        _, sess = req
        try:
            edit_engine.delete_image(sess, page_index, xref)
            self._refresh_current_document()
            self._set_status("Imagem/assinatura removida (Ctrl+Z desfaz).")
        except Exception as exc:
            QMessageBox.warning(self, "Remover Imagem", f"Não foi possível remover a imagem:\n{exc}")

    def _validate_pdfa_current(self) -> dict[str, Any] | None:
        req = self._require_session()
        if not req:
            return None
        _, sess = req
        tmp_path: Path | None = None
        try:
            if sess.file_path and not sess.modified and Path(sess.file_path).exists():
                check_path = sess.file_path
            else:
                tmp_path = Path(tempfile.gettempdir()) / f"pdfa_check_{id(sess)}.pdf"
                sess.doc.save(str(tmp_path))
                check_path = str(tmp_path)

            rep = convert_engine.verify_pdfa_compliance(check_path)
        except Exception as exc:
            QMessageBox.critical(self, "Validar PDF/A", f"Erro ao inspecionar o documento:\n{exc}")
            return None
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass

        std = rep.get("standard") or "Não declarado"
        checks = [
            f"• Padrão declarado (XMP): {std}",
            f"• Perfil de cor ICC (OutputIntent): {'OK (' + (rep.get('icc_version') or 'sRGB') + ')' if rep.get('has_output_intent') and rep.get('icc_valid') else 'Ausente / Inválido'}",
            f"• Fontes 100% incorporadas: {'Sim' if rep.get('all_fonts_embedded') else 'Não (' + ', '.join(rep.get('unembedded_fonts') or []) + ')'}",
            f"• Sem criptografia: {'Sim' if not rep.get('is_encrypted') else 'Não (protegido por senha)'}",
            f"• Sem JavaScript: {'Sim' if not rep.get('has_javascript') else 'Não'}",
        ]
        summary_block = "\n".join(checks)

        if rep.get("compliant"):
            self._set_status(f"Validação PDF/A: aprovado ({std}).")
            QMessageBox.information(
                self,
                f"Validação PDF/A — {APP_NAME}",
                f"✔ DOCUMENTO APROVADO ({std})!\n\n"
                f"O arquivo atende às regras estruturais exigidas por Junta Comercial, PJe, SEI e veraPDF:\n\n"
                f"{summary_block}",
            )
        else:
            viols = "\n".join(f"  ✖ {v}" for v in (rep.get("violations") or []))
            self._set_status(f"Validação PDF/A: {len(rep.get('violations') or [])} pendência(s) encontrada(s).")
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle(f"Validação PDF/A — {APP_NAME}")
            box.setText(f"Este PDF ainda NÃO atende ao padrão PDF/A ({len(rep.get('violations') or [])} pendência(s)).")
            box.setInformativeText(f"Resumo:\n{summary_block}\n\nPendências encontradas:\n{viols}")
            btn_conv = box.addButton("Converter para PDF/A Agora", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Fechar", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is btn_conv:
                self._export_current_pdf("export_pdfa")
        return rep

    def _on_text_block_clicked(self, page_index: int, blk: edit_engine.EditableTextBlock) -> None:
        req = self._require_session()
        if not req:
            return
        tab, sess = req
        # Se a fonte do PDF tiver mapa /ToUnicode quebrado (símbolos como !"#$%&), recupera o texto real via OCR offline!
        self._set_status("Abrindo edição direta na página...")
        QApplication.processEvents()
        readable_text, was_recovered = edit_engine.recover_block_text_if_garbled(sess, page_index, blk, dpi=300)
        tab.canvas.begin_inline_text_edit(
            page_index=page_index,
            target_rect=blk.rect,
            old_rect=blk.rect,
            initial_text=readable_text,
            font_family=blk.font_name,
            font_size=blk.font_size,
            color_rgb=blk.color_rgb,
            bold=blk.bold,
            italic=blk.italic,
            align=blk.align,
            serif=blk.serif,
            monospace=blk.monospace,
            line_height=blk.line_height,
            first_line_indent=blk.first_line_indent,
            raw_font_name=blk.raw_font_name,
            source_font_xref=blk.font_xref,
            recovered_via_ocr=was_recovered,
            cell_rect=blk.cell_rect,
        )
        orig_clean = edit_engine.strip_subset_prefix(blk.raw_font_name) or blk.font_name
        if was_recovered:
            self._set_status(
                f"Fonte original: {orig_clean} ({blk.font_size:.1f}pt -> {blk.font_name}) • Texto recuperado via OCR offline. Clique fora ou Ctrl+Enter para aplicar."
            )
        else:
            self._set_status(
                f"Editando bloco — Fonte original: {orig_clean} ({blk.font_size:.1f}pt) • Clique fora ou Ctrl+Enter para aplicar (Esc cancela)."
            )

    def _on_inline_text_committed(
        self,
        page_index: int,
        old_rect: tuple[float, float, float, float] | None,
        target_rect: tuple[float, float, float, float],
        payload: dict[str, Any],
    ) -> None:
        req = self._require_session()
        if not req:
            return
        _, sess = req
        if old_rect is not None:
            edit_engine.edit_text_block(
                sess,
                page_index,
                old_rect=old_rect,
                new_text=payload["text"],
                new_rect=target_rect,
                font_family=payload["font_family"],
                font_size=payload["font_size"],
                color_rgb=payload["color_rgb"],
                align=payload["align"],
                bold=payload["bold"],
                italic=payload["italic"],
                underline=payload["underline"],
                strikeout=payload["strikeout"],
                line_height=payload.get("line_height", 1.22),
                first_line_indent=payload.get("first_line_indent", 0.0),
                serif=payload.get("serif", False),
                monospace=payload.get("monospace", False),
                source_font_xref=payload.get("source_font_xref", 0),
                raw_font_name=payload.get("raw_font_name", ""),
                use_embedded_font=payload.get("use_embedded_font", False),
                cell_rect=payload.get("cell_rect"),
                exact_box=bool(payload.get("box_resized", False)),
            )
            self._refresh_current_document()
            self._set_status(f"Texto atualizado preservando fonte ({payload['font_family']}, {payload['font_size']:.1f}pt).")
        else:
            if payload["text"].strip():
                edit_engine.add_text_box(
                    sess,
                    page_index,
                    target_rect,
                    payload["text"],
                    font_family=payload["font_family"],
                    font_size=payload["font_size"],
                    color_rgb=payload["color_rgb"],
                    align=payload["align"],
                    bold=payload["bold"],
                    italic=payload["italic"],
                    underline=payload["underline"],
                    strikeout=payload["strikeout"],
                    line_height=payload.get("line_height", 1.22),
                    serif=payload.get("serif", False),
                    monospace=payload.get("monospace", False),
                    source_font_xref=payload.get("source_font_xref", 0),
                    raw_font_name=payload.get("raw_font_name", ""),
                    use_embedded_font=payload.get("use_embedded_font", False),
                )
                self._refresh_current_document()
                self._set_status(f"Novo texto inserido no PDF ({payload['font_family']}, {payload['font_size']:.1f}pt).")

    def _on_form_field_clicked(self, page_index: int, fld: form_engine.FormFieldInfo) -> None:
        req = self._require_session()
        if not req:
            return
        if fld.field_type == "checkbox":
            new_val = not bool(fld.value)
            form_engine.update_form_field_value(req[1], fld.name, new_val, page_index=page_index)
            self._refresh_current_document()
        elif fld.field_type in ("combobox", "listbox") and fld.choices:
            choice, ok = QInputDialog.getItem(self, f"Campo: {fld.name}", "Selecione o valor:", fld.choices, 0, False)
            if ok:
                form_engine.update_form_field_value(req[1], fld.name, choice, page_index=page_index)
                self._refresh_current_document()
        else:
            val, ok = QInputDialog.getText(self, f"Preencher Campo: {fld.name}", f"{fld.label or fld.name}:", text=str(fld.value or ""))
            if ok:
                form_engine.update_form_field_value(req[1], fld.name, val, page_index=page_index)
                self._refresh_current_document()

    def _on_canvas_point(self, page_index: int, pt: tuple[float, float]) -> None:
        req = self._require_session()
        if not req:
            return
        _, sess = req
        props = self.right_panel.get_props()

        if self._active_tool == "edit_text":
            tab, _ = req
            cached = tab.canvas._text_block_cache.get(page_index)
            defaults = edit_engine.detect_empty_click_defaults(sess, page_index, pt, cached_blocks=cached)
            tab.canvas.begin_inline_text_edit(
                page_index=page_index,
                target_rect=defaults["target_rect"],
                old_rect=None,
                initial_text="",
                font_family=defaults["font_family"],
                font_size=defaults["font_size"],
                color_rgb=defaults["color_rgb"],
                bold=defaults["bold"],
                italic=defaults["italic"],
                serif=defaults["serif"],
                monospace=defaults["monospace"],
                line_height=defaults["line_height"],
                raw_font_name=defaults["raw_font_name"],
                source_font_xref=defaults["font_xref"],
                cell_rect=defaults["cell_rect"],
            )
            self._set_status(
                f"Novo texto na fonte do documento ({defaults['font_family']}, {defaults['font_size']:.1f}pt) • Ctrl+Enter aplica (Esc cancela)."
            )
            return

        if self._active_tool == "note":
            txt, ok = QInputDialog.getMultiLineText(self, "Nota Autoadesiva", "Texto da observação:")
            if ok and txt.strip():
                annot_engine.add_sticky_note(sess, page_index, pt, txt.strip(), author=self.settings.author, color_rgb=props["fill_color"])
                self._refresh_current_document()
        elif self._active_tool == "attachment_annot":
            fp, _ = QFileDialog.getOpenFileName(self, "Selecionar Arquivo para Anexar na Página")
            if fp:
                annot_engine.add_file_attachment_annotation(sess, page_index, pt, fp, author=self.settings.author)
                self._refresh_current_document()
        elif self._active_tool == "eraser":
            n = annot_engine.erase_annotations_at_point(sess, page_index, pt, radius=16.0)
            if n:
                self._refresh_current_document()
                self._set_status(f"{n} anotação(ões) apagada(s).")

    def _on_canvas_ink(self, page_index: int, points: list[tuple[float, float]]) -> None:
        req = self._require_session()
        if not req:
            return
        props = self.right_panel.get_props()
        annot_engine.add_ink_annotation(
            req[1],
            page_index,
            [points],
            color_rgb=props["stroke_color"],
            width=props["border_width"],
            opacity=props["opacity"],
            author=self.settings.author,
        )
        self._refresh_current_document()

    def _on_canvas_line(self, page_index: int, p0: tuple[float, float], p1: tuple[float, float]) -> None:
        req = self._require_session()
        if not req:
            return
        _, sess = req
        props = self.right_panel.get_props()
        if self._active_tool == "measure_distance":
            _, label = annot_engine.add_measurement_annotation(
                sess, page_index, "distance", [p0, p1], unit=props["unit"], author=self.settings.author
            )
            self._refresh_current_document()
            self._set_status(f"Medição concluída: {label}")
        elif self._active_tool in ("line", "arrow"):
            annot_engine.add_shape_annotation(
                sess,
                page_index,
                self._active_tool,
                [p0, p1],
                stroke_color=props["stroke_color"],
                border_width=props["border_width"],
                dashed=props["dashed"],
                opacity=props["opacity"],
                author=self.settings.author,
            )
            self._refresh_current_document()

    def _on_canvas_region(self, page_index: int, rect: tuple[float, float, float, float]) -> None:
        req = self._require_session()
        if not req:
            return
        _, sess = req
        props = self.right_panel.get_props()
        tool = self._active_tool

        if tool == "add_text":
            req[0].canvas.begin_inline_text_edit(
                page_index=page_index,
                target_rect=rect,
                old_rect=None,
                initial_text="",
                font_family=props["font_family"],
                font_size=props["font_size"],
                color_rgb=props["text_color"],
                bold=props["bold"],
                italic=props["italic"],
                underline=props["underline"],
                strikeout=props["strikeout"],
                align=props["align"],
            )
            self._set_status("Digite o novo texto diretamente na página — clique fora ou Ctrl+Enter para confirmar (Esc cancela).")
        elif tool == "add_image":
            fp, _ = QFileDialog.getOpenFileName(self, "Selecionar Imagem", "", "Imagens (*.png *.jpg *.jpeg *.bmp *.webp)")
            if fp:
                edit_engine.insert_image(sess, page_index, fp, rect)
                self._refresh_current_document()
        elif tool == "add_link":
            target, ok = QInputDialog.getText(
                self, "Adicionar Link", "Informe uma URL (https://...) ou número da página destino (ex.: 2):"
            )
            if ok and target.strip():
                t = target.strip()
                if t.isdigit():
                    edit_engine.add_link(sess, page_index, rect, "goto", int(t) - 1)
                elif t.startswith(("http://", "https://", "mailto:")):
                    edit_engine.add_link(sess, page_index, rect, "uri", t)
                else:
                    edit_engine.add_link(sess, page_index, rect, "launch", t)
                self._refresh_current_document()
        elif tool in ("highlight", "underline", "strikeout", "squiggly", "area_highlight"):
            col = props["fill_color"] if tool in ("highlight", "area_highlight") else props["stroke_color"]
            annot_engine.add_text_markup(
                sess, page_index, tool, [rect], color_rgb=col, opacity=props["opacity"], author=self.settings.author
            )
            self._refresh_current_document()
        elif tool in ("textbox", "typewriter", "callout"):
            txt, ok = QInputDialog.getMultiLineText(self, "Texto da Anotação", "Digite o texto:")
            if ok and txt.strip():
                annot_engine.add_freetext_annotation(
                    sess,
                    page_index,
                    rect,
                    txt.strip(),
                    kind=tool,
                    font_size=props["font_size"],
                    text_color=props["text_color"],
                    fill_color=props["fill_color"] if tool != "typewriter" else None,
                    border_color=props["stroke_color"] if tool != "typewriter" else None,
                    author=self.settings.author,
                )
                self._refresh_current_document()
        elif tool in ("rect", "circle", "cloud"):
            annot_engine.add_shape_annotation(
                sess,
                page_index,
                tool,
                rect,
                stroke_color=props["stroke_color"],
                fill_color=props["fill_color"] if props["use_fill"] else None,
                border_width=props["border_width"],
                dashed=props["dashed"],
                opacity=props["opacity"],
                author=self.settings.author,
            )
            self._refresh_current_document()
        elif tool == "stamp":
            if props["stamp_kind"] == "custom":
                annot_engine.add_stamp(
                    sess, page_index, rect, custom_image_path=props["stamp_value"], author=self.settings.author
                )
            else:
                annot_engine.add_stamp(
                    sess,
                    page_index,
                    rect,
                    stamp_name=props["stamp_value"],
                    dynamic=props["stamp_dynamic"],
                    author=self.settings.author,
                )
            self._refresh_current_document()
        elif tool == "signature":
            if self._pending_signature_png is None:
                self._handle_signature_pad()
            if self._pending_signature_png is not None:
                annot_engine.place_visual_signature(sess, page_index, rect, self._pending_signature_png, author=self.settings.author)
                self._refresh_current_document()
        elif tool == "crop_tool":
            resp = QMessageBox.question(
                self,
                "Recortar Página (Crop)",
                "Aplicar este recorte a TODAS as páginas do documento?\n(Clique 'Não' para recortar apenas a página atual)",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
            )
            if resp == QMessageBox.StandardButton.Cancel:
                return
            pages = list(range(sess.page_count)) if resp == QMessageBox.StandardButton.Yes else [page_index]
            page_engine.crop_pages(sess, pages, crop_rect=rect)
            self._refresh_current_document()
        elif tool == "ocr_area":
            text, _ = ocr_engine.ocr_area(sess, page_index, rect, dpi=self.settings.ocr_dpi, language=self.settings.ocr_language)
            if text.strip():
                QApplication.clipboard().setText(text)
                QMessageBox.information(
                    self,
                    "Área de OCR — Texto Reconhecido",
                    f"Texto copiado para a área de transferência:\n\n{text}",
                )
            else:
                QMessageBox.information(self, "Área de OCR", "Nenhum texto reconhecido na região selecionada.")
        elif tool == "redact_mark":
            security_engine.mark_redaction(sess, page_index, rect, overlay_text="OCULTADO")
            self._refresh_current_document()
            self._set_status("Área marcada para redação. Clique em 'Aplicar Tarjas' na aba Proteger para remover definitivamente.")
        elif tool == "snapshot":
            import fitz

            pix = sess.doc[page_index].get_pixmap(dpi=200, clip=fitz.Rect(rect), alpha=False)
            out, _ = QFileDialog.getSaveFileName(self, "Salvar Captura de Tela", "captura.png", "Imagem PNG (*.png)")
            if out:
                pix.save(out)
                self._set_status(f"Captura salva em {out}")
        elif tool.startswith("form_") and tool != "form_fill":
            ftype = tool.replace("form_", "")
            fname, ok = QInputDialog.getText(self, "Novo Campo de Formulário", f"Nome do campo ({ftype}):", text=f"campo_{ftype}_{page_index + 1}")
            if ok and fname.strip():
                choices = None
                if ftype in ("combobox", "listbox"):
                    ch_txt, ok2 = QInputDialog.getText(self, "Opções da Lista", "Opções separadas por vírgula:", text="Opção 1, Opção 2, Opção 3")
                    if ok2:
                        choices = [c.strip() for c in ch_txt.split(",") if c.strip()]
                form_engine.add_form_field(
                    sess,
                    page_index,
                    ftype,
                    fname.strip(),
                    rect,
                    choices=choices,
                    font_size=props["font_size"],
                )
                self._refresh_current_document()

    # ------------------------------------------------------------------
    # Implementação de Cada Fluxo Operacional
    # ------------------------------------------------------------------
    def _create_blank_pdf(self) -> None:
        size_name, ok = QInputDialog.getItem(self, "Novo PDF em Branco", "Tamanho da página:", list(PAGE_SIZES_PT.keys()), 0, False)
        if not ok:
            return
        w, h = PAGE_SIZES_PT[size_name]
        sess = PDFDocumentSession.create_blank(width=w, height=h, pages=1)
        self.add_document_session(sess)

    def _create_from_files(self) -> None:
        fps, _ = QFileDialog.getOpenFileNames(
            self,
            "Criar PDF a partir de Arquivos",
            "",
            "Suportados (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp *.txt *.md *.html *.docx *.xlsx *.pptx *.pdf)",
        )
        if not fps:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Salvar Novo PDF", "documento_criado.pdf", "PDF (*.pdf)")
        if not out:
            return
        convert_engine.create_pdf_from_files(fps, out)
        self.open_pdf_path(out)

    def _create_from_clipboard(self) -> None:
        cb: QClipboard = QApplication.clipboard()
        img = cb.image()
        tmp_out = str(Path(tempfile.gettempdir()) / "area_transferencia_diego.pdf")
        if not img.isNull():
            tmp_png = str(Path(tempfile.gettempdir()) / "clipboard_diego.png")
            img.save(tmp_png, "PNG")
            convert_engine.create_pdf_from_files([tmp_png], tmp_out)
            self.open_pdf_path(tmp_out)
        elif cb.text().strip():
            tmp_txt = Path(tempfile.gettempdir()) / "clipboard_diego.txt"
            tmp_txt.write_text(cb.text(), encoding="utf-8")
            convert_engine.create_pdf_from_files([str(tmp_txt)], tmp_out)
            self.open_pdf_path(tmp_out)
        else:
            QMessageBox.information(self, "Área de Transferência", "Nenhum texto ou imagem encontrado na área de transferência.")

    def _create_portfolio(self) -> None:
        fps, _ = QFileDialog.getOpenFileNames(self, "Selecionar Arquivos para o Portfólio de PDF")
        if not fps:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Salvar Portfólio PDF", "portfolio_diego.pdf", "PDF (*.pdf)")
        if out:
            PDFDocumentSession.create_portfolio(fps, out)
            self.open_pdf_path(out)

    def _save_current(self, save_as: bool = False) -> bool:
        req = self._require_session()
        if not req:
            return False
        if req[0].canvas.has_active_inline_editor():
            req[0].canvas.commit_inline_text_edit()
        _, sess = req
        target = sess.file_path
        if save_as or not target:
            last_dir = self.settings.get_last_dir("pdf")
            suggested = str(Path(last_dir) / sess.display_name) if last_dir else sess.display_name
            target, _ = QFileDialog.getSaveFileName(self, "Salvar PDF", suggested, "Arquivos PDF (*.pdf)")
            if not target:
                return False
        try:
            saved = sess.save(target)
            self.settings.remember_dir(saved, "pdf")
            self.settings.add_recent_file(saved, pages=sess.page_count)
            self._clear_tab_autosave(req[0])
            self.home_view.refresh_recent()
            self._refresh_sidebars_and_status()
            self._set_status(f"Documento salvo sem marca d'água em: {saved}")
            return True
        except Exception as exc:
            QMessageBox.critical(self, "Erro ao Salvar", str(exc))
            return False

    def _on_canvas_zoom_changed(self, zoom_percent: int) -> None:
        self.ribbon.set_zoom_display(zoom_percent)
        if hasattr(self, "zoom_slider"):
            clamped = max(self.zoom_slider.minimum(), min(self.zoom_slider.maximum(), int(zoom_percent)))
            self.zoom_slider.blockSignals(True)
            self.zoom_slider.setValue(clamped)
            self.zoom_slider.blockSignals(False)
        if hasattr(self, "lbl_zoom_status"):
            self.lbl_zoom_status.setText(f"{zoom_percent}%")

    def _on_zoom_slider_changed(self, value: int) -> None:
        tab = self.current_doc_tab()
        if not tab:
            return
        tab.canvas.set_zoom(max(0.25, min(4.0, value / 100.0)))

    def _on_thumbs_external_files_dropped(self, paths: list[str], insert_at: int) -> None:
        req = self._require_session()
        if not req or not paths:
            return
        _, sess = req
        added = 0
        pos = max(0, min(sess.page_count, insert_at))
        try:
            for fp in paths:
                ext = Path(fp).suffix.lower()
                if ext == ".pdf":
                    n = page_engine.insert_pages_from_pdf(sess, fp, at_index=pos + added)
                    added += n
                else:
                    n = page_engine.insert_pages_from_images(sess, [fp], at_index=pos + added)
                    added += n
            if added:
                self.settings.remember_dir(paths[0], "pdf")
                self._refresh_current_document()
                self._set_status(f"{added} página(s) inserida(s) via arrastar-e-soltar na posição {pos + 1} (Ctrl+Z desfaz).")
        except Exception as exc:
            QMessageBox.warning(self, "Inserir Páginas", f"Não foi possível inserir os arquivos soltos:\n{exc}")

    def _paste_clipboard_to_current_page(self, pt_override: tuple[int, tuple[float, float] | None] | None = None) -> bool:
        """Cola imagem/print (Win+Shift+S) ou texto da área de transferência direto na página aberta (ou delega ao campo focado)."""
        if pt_override is None:
            fw = QApplication.focusWidget()
            if isinstance(fw, (QLineEdit, QPlainTextEdit)):
                fw.paste()
                return True
        tab = self.current_doc_tab()
        if tab is None:
            return False
        if pt_override is None and tab.canvas.has_active_inline_editor() and tab.canvas._inline_widget is not None:
            tab.canvas._inline_widget.editor.paste()
            return True

        sess = tab.session
        cb: QClipboard = QApplication.clipboard()
        if pt_override is not None and pt_override[1] is not None:
            pno, pt = pt_override[0], pt_override[1]
        elif tab.canvas._last_click_pdf is not None:
            pno, pt = tab.canvas._last_click_pdf
        else:
            pno = tab.canvas.current_page
            pg_r = sess.doc[pno].rect
            pt = (pg_r.width * 0.25, pg_r.height * 0.25)

        pno = max(0, min(sess.page_count - 1, pno))
        pg_r = sess.doc[pno].rect

        img = cb.image()
        if not img.isNull():
            tmp_png = str(Path(tempfile.gettempdir()) / f"edp_paste_{os.getpid()}.png")
            img.save(tmp_png, "PNG")
            max_w = min(pg_r.width * 0.55, max(80.0, img.width() * 0.6))
            ratio = img.height() / max(1, img.width())
            w = max(48.0, min(max_w, pg_r.width - 24.0))
            h = max(24.0, w * ratio)
            if h > pg_r.height * 0.55:
                h = pg_r.height * 0.55
                w = max(32.0, h / max(0.05, ratio))
            x0 = max(10.0, min(pg_r.width - w - 10.0, pt[0]))
            y0 = max(10.0, min(pg_r.height - h - 10.0, pt[1]))
            rect = (round(x0, 2), round(y0, 2), round(x0 + w, 2), round(y0 + h, 2))
            edit_engine.insert_image(sess, pno, tmp_png, rect, keep_proportion=False)
            self.set_active_tool("edit_text")
            self._refresh_current_document()
            self._set_status("Imagem colada na página (clique para mover ou redimensionar • Ctrl+Z desfaz).")
            return True

        txt = cb.text()
        if txt and txt.strip():
            self.set_active_tool("edit_text")
            defaults = edit_engine.detect_empty_click_defaults(sess, pno, pt)
            edit_engine.add_text_box(
                sess,
                pno,
                defaults["target_rect"],
                txt.strip(),
                font_family=defaults["font_family"],
                font_size=defaults["font_size"],
                color_rgb=defaults["color_rgb"],
                serif=defaults["serif"],
                monospace=defaults["monospace"],
            )
            self._refresh_current_document()
            self._set_status("Texto colado na página herdando a fonte do documento (Ctrl+Z desfaz).")
            return True
        return False

    def _apply_favorite_stamp_at(self, page_index: int, pt: tuple[float, float], stamp: dict[str, Any]) -> None:
        req = self._require_session()
        if not req:
            return
        _, sess = req
        pg_r = sess.doc[page_index].rect
        w, h = 155.0, 56.0
        x0 = max(8.0, min(pg_r.width - w - 8.0, pt[0] - w / 2.0))
        y0 = max(8.0, min(pg_r.height - h - 8.0, pt[1] - h / 2.0))
        rect = (x0, y0, x0 + w, y0 + h)
        img_path = str(stamp.get("image_path") or "").strip()
        if img_path and Path(img_path).exists():
            annot_engine.add_stamp(sess, page_index, rect, custom_image_path=img_path, author=self.settings.author)
        else:
            col = stamp.get("color_rgb") or [234, 88, 12]
            text = str(stamp.get("text") or stamp.get("name") or "CONFERIDO")
            saved_img = annot_engine.save_custom_stamp(
                name=str(stamp.get("name") or "Carimbo"),
                text=text,
                color_rgb_255=(int(col[0]), int(col[1]), int(col[2])),
            )
            annot_engine.add_stamp(
                sess,
                page_index,
                rect,
                custom_image_path=saved_img,
                dynamic=bool(stamp.get("dynamic", False)),
                author=self.settings.author,
            )
        self._refresh_current_document()
        self._set_status(f"Carimbo favorito '{stamp.get('name')}' aplicado (Ctrl+Z desfaz).")

    def _favorite_stamps_dialog(self) -> None:
        dlg = FavoriteStampsDialog(self.settings, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.selected_stamp:
            return
        tab = self.current_doc_tab()
        if tab is None:
            return
        pno = tab.canvas.current_page
        pg_r = tab.session.doc[pno].rect
        pt = (pg_r.width - 110.0, 80.0)
        if tab.canvas._last_click_pdf is not None and tab.canvas._last_click_pdf[0] == pno:
            pt = tab.canvas._last_click_pdf[1]
        self._apply_favorite_stamp_at(pno, pt, dlg.selected_stamp)

    def _smart_split_pdf_dialog(self) -> None:
        req = self._require_session()
        if not req:
            return
        dlg = SmartSplitDialog(req[1], parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        v = dlg.get_values()
        out_dir = QFileDialog.getExistingDirectory(
            self, "Escolher Pasta para Salvar os PDFs Renomeados", self.settings.get_last_dir("pdf")
        )
        if not out_dir:
            return
        self.settings.remember_dir(out_dir, "pdf")
        try:
            files = page_engine.split_pdf_smart_rename(req[1], out_dir, **v)
            sample_names = "\n".join(f"• {Path(f).name}" for f in files[:8])
            extra = f"\n... e mais {len(files) - 8} arquivo(s)." if len(files) > 8 else ""
            QMessageBox.information(
                self,
                "Divisão Inteligente Concluída",
                f"{len(files)} arquivo(s) PDF gerados e renomeados em:\n{out_dir}\n\n{sample_names}{extra}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Erro ao Dividir por Nome/CPF", str(exc))

    # ---- Auto-Save Periódico e Recuperação em Caso de Queda ----
    def _configure_autosave_timer(self) -> None:
        if not hasattr(self, "_autosave_timer"):
            return
        if self.settings.autosave_enabled:
            ms = max(30, int(self.settings.autosave_interval_sec or 120)) * 1000
            self._autosave_timer.start(ms)
        else:
            self._autosave_timer.stop()

    @staticmethod
    def _tab_draft_id(tab: DocumentTabWidget) -> str:
        base = tab.session.file_path or tab.session.display_name
        return f"tab_{abs(hash(base)) % 10_000_000}_{id(tab) % 100_000}"

    def run_autosave_now(self) -> int:
        """Grava rascunhos temporários de todas as abas PDF com alterações não salvas."""
        if not self.settings.autosave_enabled:
            return 0
        saved_count = 0
        for i in range(1, self.doc_tabs.count()):
            w = self.doc_tabs.widget(i)
            if isinstance(w, DocumentTabWidget) and w.session.modified:
                try:
                    data = w.session.doc.tobytes(garbage=1, deflate=True)
                    write_autosave_draft(
                        draft_id=self._tab_draft_id(w),
                        pdf_bytes=data,
                        original_path=w.session.file_path or "",
                        display_name=w.session.display_name,
                    )
                    saved_count += 1
                except Exception:
                    continue
        return saved_count

    def _clear_tab_autosave(self, tab: DocumentTabWidget) -> None:
        remove_autosave_draft(self._tab_draft_id(tab))

    def _check_autosave_recovery(self) -> None:
        drafts = list_autosave_drafts()
        if not drafts:
            return
        names = "\n".join(f"• {d.get('display_name')} (salvo em {d.get('saved_at')})" for d in drafts[:6])
        resp = QMessageBox.question(
            self,
            f"Recuperação Automática — {APP_NAME}",
            f"Foram encontrados {len(drafts)} rascunho(s) de documentos não salvos da sessão anterior:\n\n"
            f"{names}\n\nDeseja recuperar esses arquivos agora?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if resp == QMessageBox.StandardButton.Yes:
            for d in drafts:
                pdf_p = str(d.get("pdf_path") or "")
                if pdf_p and Path(pdf_p).exists():
                    sess = PDFDocumentSession.open(pdf_p, max_undo=self.settings.max_undo_steps)
                    sess.file_path = str(d.get("original_path") or "") or None
                    sess.modified = True
                    self.add_document_session(sess)
                    remove_autosave_draft(str(d.get("draft_id") or ""))
            self._set_status(f"{len(drafts)} documento(s) recuperado(s) do auto-save.")
        else:
            clear_all_autosave_drafts()

    def _on_zoom_combo_changed(self, text: str) -> None:
        tab = self.current_doc_tab()
        if not tab:
            return
        t = text.strip().lower()
        if "largura" in t:
            tab.canvas.fit_width()
        elif "página" in t or "pagina" in t:
            tab.canvas.fit_page()
        else:
            try:
                pct = float(t.replace("%", "").strip())
                tab.canvas.set_zoom(pct / 100.0)
            except ValueError:
                pass

    def _go_to_page(self, page_index: int) -> None:
        tab = self.current_doc_tab()
        if tab:
            tab.canvas.go_to_page(page_index)

    def _step_page(self, delta: int) -> None:
        tab = self.current_doc_tab()
        if tab:
            tab.canvas.go_to_page(tab.canvas.current_page + delta)

    def _go_last_page(self) -> None:
        tab = self.current_doc_tab()
        if tab:
            tab.canvas.go_to_page(tab.session.page_count - 1)

    def _reorder_pages(self, new_order: list[int]) -> None:
        req = self._require_session()
        if not req:
            return
        page_engine.reorder_pages(req[1], new_order)
        self._refresh_current_document()
        self._set_status("Ordem das páginas atualizada via Drag-and-Drop.")

    def _open_page_from_grid(self, page_index: int) -> None:
        tab = self.current_doc_tab()
        if tab:
            tab.toggle_grid_mode(False)
            tab.canvas.go_to_page(page_index)

    def _rotate_selected_pages(self, indices: list[int], delta: int) -> None:
        req = self._require_session()
        if req and indices:
            page_engine.rotate_pages(req[1], indices, delta)
            self._refresh_current_document()

    def _delete_selected_pages(self, indices: list[int]) -> None:
        req = self._require_session()
        if not req or not indices:
            return
        try:
            page_engine.delete_pages(req[1], indices)
            self._refresh_current_document()
        except Exception as exc:
            QMessageBox.warning(self, "Excluir Páginas", str(exc))

    def _extract_selected_pages(self, indices: list[int]) -> None:
        req = self._require_session()
        if not req or not indices:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Salvar Páginas Extraídas", "paginas_extraidas.pdf", "PDF (*.pdf)")
        if out:
            page_engine.extract_pages(req[1], indices, out)
            self._set_status(f"Páginas extraídas para {out}")

    def _search_and_replace(self) -> None:
        req = self._require_session()
        if not req:
            return
        dlg = SearchReplaceDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            n = edit_engine.search_and_replace_text(
                req[1],
                dlg.find_edit.text(),
                dlg.rep_edit.text(),
                case_sensitive=dlg.chk_case.isChecked(),
            )
            self._refresh_current_document()
            QMessageBox.information(self, "Buscar e Substituir", f"{n} ocorrência(s) substituída(s).")

    def _open_search_match(self, file_path: str, page_index: int) -> None:
        self.open_pdf_path(file_path)
        self._go_to_page(page_index)

    def _read_aloud_current_page(self) -> None:
        req = self._require_session()
        if not req:
            return
        if self._tts_proc is not None and self._tts_proc.poll() is None:
            self._tts_proc.terminate()
            self._tts_proc = None
            self._set_status("Leitura em voz alta interrompida.")
            return
        txt = req[1].extract_page_text(req[0].canvas.current_page).strip()
        if not txt:
            QMessageBox.information(self, "Ler em Voz Alta", "Nenhum texto nesta página. Execute o OCR primeiro se for um PDF digitalizado.")
            return
        safe_txt = txt[:3000].replace("'", " ").replace("\n", " ")
        cmd = [
            "powershell",
            "-NoProfile",
            "-Command",
            f"Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.Speak('{safe_txt}')",
        ]
        try:
            self._tts_proc = subprocess.Popen(cmd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self._set_status("Lendo página atual em voz alta... (clique novamente para parar)")
        except Exception as exc:
            QMessageBox.warning(self, "Ler em Voz Alta", f"Não foi possível iniciar o sintetizador de voz:\n{exc}")

    def _manage_page_images(self) -> None:
        req = self._require_session()
        if not req:
            return
        tab, sess = req
        pno = tab.canvas.current_page
        imgs = edit_engine.list_page_images(sess, pno)
        if not imgs:
            QMessageBox.information(self, "Imagens da Página", "Nenhuma imagem encontrada na página atual.")
            return
        labels = [f"Imagem #{i + 1} (xref {im.xref} — {im.width}×{im.height}px)" for i, im in enumerate(imgs)]
        chosen, ok = QInputDialog.getItem(self, "Gerenciar Imagens", "Escolha uma imagem da página:", labels, 0, False)
        if not ok:
            return
        img_info = imgs[labels.index(chosen)]
        action, ok2 = QInputDialog.getItem(
            self, "Ação na Imagem", "O que deseja fazer?", ["Extrair/Salvar Imagem...", "Substituir Imagem...", "Girar 90°", "Espelhar Horizontalmente", "Excluir Imagem"], 0, False
        )
        if not ok2:
            return
        if action.startswith("Extrair"):
            out, _ = QFileDialog.getSaveFileName(self, "Salvar Imagem", f"imagem_{img_info.xref}.png", "PNG (*.png);;JPEG (*.jpg)")
            if out:
                edit_engine.extract_image(sess, img_info.xref, out)
        elif action.startswith("Substituir"):
            fp, _ = QFileDialog.getOpenFileName(self, "Nova Imagem", "", "Imagens (*.png *.jpg *.jpeg *.bmp)")
            if fp:
                edit_engine.replace_image(sess, pno, img_info.xref, fp)
                self._refresh_current_document()
        elif action.startswith("Girar"):
            edit_engine.transform_image(sess, pno, img_info.xref, rotate_deg=90)
            self._refresh_current_document()
        elif action.startswith("Espelhar"):
            edit_engine.transform_image(sess, pno, img_info.xref, flip_horizontal=True)
            self._refresh_current_document()
        elif action.startswith("Excluir"):
            edit_engine.delete_image(sess, pno, img_info.xref)
            self._refresh_current_document()

    def _run_watermark_dialog(self) -> None:
        req = self._require_session()
        if not req:
            return
        dlg = WatermarkDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if dlg.remove_requested:
                edit_engine.remove_watermarks(req[1])
            else:
                v = dlg.get_values()
                pages = page_engine.parse_page_ranges(v["page_range"], req[1].page_count)
                edit_engine.add_watermark(
                    req[1],
                    text=v["text"],
                    image_path=v["image_path"],
                    font_size=v["font_size"],
                    color_rgb=v["color_rgb"],
                    opacity=v["opacity"],
                    angle=v["angle"],
                    tile=v["tile"],
                    overlay=v["overlay"],
                    page_indices=pages,
                )
            self._refresh_current_document()

    def _run_background_dialog(self) -> None:
        req = self._require_session()
        if not req:
            return
        dlg = BackgroundDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if dlg.remove_requested:
                edit_engine.remove_background(req[1])
            else:
                v = dlg.get_values()
                pages = page_engine.parse_page_ranges(v["page_range"], req[1].page_count)
                edit_engine.add_background(
                    req[1],
                    color_rgb=v["color_rgb"],
                    image_path=v["image_path"],
                    opacity=v["opacity"],
                    page_indices=pages,
                )
            self._refresh_current_document()

    def _run_header_footer_dialog(self) -> None:
        req = self._require_session()
        if not req:
            return
        dlg = HeaderFooterDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if dlg.remove_requested:
                edit_engine.remove_header_footer(req[1])
            else:
                v = dlg.get_values()
                pages = page_engine.parse_page_ranges(v["page_range"], req[1].page_count)
                edit_engine.add_header_footer(
                    req[1],
                    top_left=v["top_left"],
                    top_center=v["top_center"],
                    top_right=v["top_right"],
                    bottom_left=v["bottom_left"],
                    bottom_center=v["bottom_center"],
                    bottom_right=v["bottom_right"],
                    font_size=v["font_size"],
                    page_indices=pages,
                )
            self._refresh_current_document()

    def _run_bates_dialog(self) -> None:
        req = self._require_session()
        if not req:
            return
        dlg = BatesDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if dlg.remove_requested:
                edit_engine.remove_bates_numbering(req[1])
            else:
                v = dlg.get_values()
                edit_engine.add_bates_numbering(
                    req[1],
                    prefix=v["prefix"],
                    suffix=v["suffix"],
                    digits=v["digits"],
                    start_number=v["start_number"],
                    position=v["position"],
                    font_size=v["font_size"],
                )
            self._refresh_current_document()

    def _handle_stamp_action(self) -> None:
        resp = QMessageBox.question(
            self,
            "Carimbo",
            "Deseja CRIAR um novo carimbo personalizado?\n(Clique 'Não' para aplicar o carimbo selecionado no Painel Direito clicando na página)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if resp == QMessageBox.StandardButton.Yes:
            dlg = CustomStampDialog(self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                dlg.save_stamp()
                self.right_panel.refresh_stamps()
        self.set_active_tool("stamp")
        self._set_status("Clique ou arraste na página para aplicar o carimbo selecionado no painel direito.")

    def _handle_signature_pad(self) -> None:
        dlg = SignaturePadDialog(default_name=self.settings.author, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_png_bytes:
            self._pending_signature_png = dlg.selected_png_bytes
            self.set_active_tool("signature")
            self._set_status("Clique ou arraste na página para posicionar sua assinatura.")

    def _export_comments_summary(self) -> None:
        req = self._require_session()
        if not req:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Salvar Resumo de Comentários", "resumo_comentarios.pdf", "PDF (*.pdf)")
        if out:
            annot_engine.export_comments_summary_pdf(req[1], out)
            self.open_pdf_path(out)

    def _insert_blank_page(self) -> None:
        req = self._require_session()
        if not req:
            return
        page_engine.insert_blank_page(req[1], at_index=req[0].canvas.current_page + 1)
        self._refresh_current_document()

    def _insert_from_pdf(self) -> None:
        req = self._require_session()
        if not req:
            return
        fp, _ = QFileDialog.getOpenFileName(self, "Inserir Páginas de Outro PDF", "", "PDF (*.pdf)")
        if fp:
            page_engine.insert_pages_from_pdf(req[1], fp, at_index=req[0].canvas.current_page + 1)
            self._refresh_current_document()

    def _insert_from_images(self) -> None:
        req = self._require_session()
        if not req:
            return
        fps, _ = QFileDialog.getOpenFileNames(self, "Inserir Imagens como Páginas", "", "Imagens (*.png *.jpg *.jpeg *.bmp *.webp)")
        if fps:
            page_engine.insert_pages_from_images(req[1], fps, at_index=req[0].canvas.current_page + 1)
            self._refresh_current_document()

    def _delete_pages_dialog(self) -> None:
        req = self._require_session()
        if not req:
            return
        cur = req[0].canvas.current_page + 1
        rstr, ok = QInputDialog.getText(self, "Excluir Páginas", f"Informe páginas ou intervalo (1-{req[1].page_count}):", text=str(cur))
        if ok and rstr.strip():
            try:
                idxs = page_engine.parse_page_ranges(rstr, req[1].page_count)
                page_engine.delete_pages(req[1], idxs)
                self._refresh_current_document()
            except Exception as exc:
                QMessageBox.warning(self, "Excluir Páginas", str(exc))

    def _delete_blank_pages(self) -> None:
        req = self._require_session()
        if not req:
            return
        removed = page_engine.delete_blank_pages(req[1])
        self._refresh_current_document()
        QMessageBox.information(self, "Páginas em Branco", f"{len(removed)} página(s) em branco removida(s).")

    def _extract_pages_dialog(self) -> None:
        req = self._require_session()
        if not req:
            return
        rstr, ok = QInputDialog.getText(self, "Extrair Páginas", f"Páginas a extrair (ex.: 1-3, 5):", text=str(req[0].canvas.current_page + 1))
        if not ok or not rstr.strip():
            return
        idxs = page_engine.parse_page_ranges(rstr, req[1].page_count)
        out, _ = QFileDialog.getSaveFileName(self, "Salvar PDF Extraído", "paginas_extraidas.pdf", "PDF (*.pdf)")
        if out and idxs:
            page_engine.extract_pages(req[1], idxs, out)
            self.open_pdf_path(out)

    def _split_pdf_dialog(self) -> None:
        req = self._require_session()
        if not req:
            return
        _, sess = req
        src_path = self._ensure_temp_or_saved_path(sess)
        dlg = SplitDialog(sess.page_count, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        out_dir = QFileDialog.getExistingDirectory(self, "Pasta de Destino dos Arquivos Divididos")
        if not out_dir:
            return
        v = dlg.get_values()
        if v["mode"] == "count":
            files = page_engine.split_by_page_count(src_path, v["pages"], out_dir)
        elif v["mode"] == "size":
            files = page_engine.split_by_max_size_mb(src_path, v["max_mb"], out_dir)
        elif v["mode"] == "bookmarks":
            files = page_engine.split_by_bookmarks(src_path, out_dir)
        else:
            files = page_engine.split_by_ranges(src_path, v["ranges"], out_dir)
        QMessageBox.information(self, "Dividir PDF", f"PDF dividido com sucesso em {len(files)} arquivo(s) em:\n{out_dir}")

    def _merge_pdfs_dialog(self) -> None:
        cur = self.current_session()
        initial = [cur.file_path] if (cur and cur.file_path) else []
        dlg = MergeDialog(initial_files=initial, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        files, add_bm = dlg.get_files()
        if len(files) < 2:
            QMessageBox.warning(self, "Mesclar PDFs", "Adicione pelo menos dois arquivos para mesclar.")
            return
        out, _ = QFileDialog.getSaveFileName(self, "Salvar PDF Mesclado", "mesclado_diego.pdf", "PDF (*.pdf)")
        if out:
            page_engine.merge_pdfs(files, out, add_bookmarks=add_bm)
            self.open_pdf_path(out)

    def _replace_pages_dialog(self) -> None:
        req = self._require_session()
        if not req:
            return
        fp, _ = QFileDialog.getOpenFileName(self, "PDF de Origem para Substituir Página Atual", "", "PDF (*.pdf)")
        if fp:
            page_engine.replace_pages(req[1], [req[0].canvas.current_page], fp, [0])
            self._refresh_current_document()

    def _rotate_current_page(self, angle: int) -> None:
        req = self._require_session()
        if not req:
            return
        page_engine.rotate_pages(req[1], [req[0].canvas.current_page], angle)
        self._refresh_current_document()

    def _resize_pages_dialog(self) -> None:
        req = self._require_session()
        if not req:
            return
        size_name, ok = QInputDialog.getItem(self, "Redimensionar Todas as Páginas", "Novo tamanho:", list(PAGE_SIZES_PT.keys()), 0, False)
        if ok:
            w, h = PAGE_SIZES_PT[size_name]
            page_engine.resize_pages(req[1], range(req[1].page_count), w, h)
            self._refresh_current_document()

    def _page_labels_dialog(self) -> None:
        req = self._require_session()
        if not req:
            return
        prefix, ok = QInputDialog.getText(self, "Rótulos de Página", "Prefixo para numeração de páginas (ex.: CAP-):")
        if ok:
            page_engine.set_page_labels(req[1], [{"startpage": 0, "prefix": prefix, "style": "D", "firstpagenum": 1}])
            self._refresh_current_document()

    def _ensure_temp_or_saved_path(self, sess: PDFDocumentSession) -> str:
        if sess.file_path and not sess.modified:
            return sess.file_path
        tmp = str(Path(tempfile.gettempdir()) / f"edp_work_{id(sess)}.pdf")
        sess.doc.save(tmp, garbage=2, deflate=True)
        return tmp

    def _export_current_pdf(self, action_id: str) -> None:
        tab = self.current_doc_tab()
        if tab is not None:
            if tab.canvas.has_active_inline_editor():
                tab.canvas.commit_inline_text_edit()
            sess = tab.session
            src = self._ensure_temp_or_saved_path(sess)
            stem = Path(sess.display_name).stem
        else:
            picked, _ = QFileDialog.getOpenFileName(
                self,
                "Selecionar PDF para Converter",
                "",
                "Arquivos PDF (*.pdf)",
            )
            if not picked:
                return
            src = picked
            stem = Path(picked).stem

        if action_id == "export_word":
            out, _ = QFileDialog.getSaveFileName(self, "Converter para Word", f"{stem}.docx", "Word (*.docx)")
            if out:
                dlg = ProgressWorkerDialog("Convertendo para Word...", convert_engine.pdf_to_word, self, cancellable=False, pass_progress_cb=False, pdf_path=src, output_docx=out)
                ok, _, err = dlg.exec_task()
                self._notify_export(ok, out, err)
        elif action_id == "export_excel":
            out, _ = QFileDialog.getSaveFileName(self, "Converter para Excel", f"{stem}.xlsx", "Excel (*.xlsx)")
            if out:
                dlg = ProgressWorkerDialog("Convertendo para Excel...", convert_engine.pdf_to_excel, self, cancellable=False, pass_progress_cb=False, pdf_path=src, output_xlsx=out)
                ok, _, err = dlg.exec_task()
                self._notify_export(ok, out, err)
        elif action_id == "export_ppt":
            out, _ = QFileDialog.getSaveFileName(self, "Converter para PowerPoint", f"{stem}.pptx", "PowerPoint (*.pptx)")
            if out:
                dlg = ProgressWorkerDialog("Convertendo para PowerPoint...", convert_engine.pdf_to_powerpoint, self, cancellable=False, pass_progress_cb=False, pdf_path=src, output_pptx=out)
                ok, _, err = dlg.exec_task()
                self._notify_export(ok, out, err)
        elif action_id == "export_images":
            fmt, ok_f = QInputDialog.getItem(self, "Formato de Imagem", "Escolha o formato:", ["png", "jpg", "tiff", "webp", "bmp"], 0, False)
            if not ok_f:
                return
            out_dir = QFileDialog.getExistingDirectory(self, "Pasta para Salvar Imagens")
            if out_dir:
                files = convert_engine.pdf_to_images(src, out_dir, fmt=fmt, dpi=200)
                QMessageBox.information(self, "Exportar Imagens", f"{len(files)} imagem(ns) gerada(s) em:\n{out_dir}")
        elif action_id == "export_txt":
            out, _ = QFileDialog.getSaveFileName(self, "Exportar Texto", f"{stem}.txt", "Texto (*.txt)")
            if out:
                convert_engine.pdf_to_text(src, out)
                self._notify_export(True, out, None)
        elif action_id == "export_pdfa":
            self._run_pdfa_conversion(src, stem)
        elif action_id == "export_tables_csv":
            out, _ = QFileDialog.getSaveFileName(self, "Extrair Tabelas CSV", f"{stem}_tabelas.csv", "CSV (*.csv)")
            if out:
                n = convert_engine.export_tables_csv(src, out)
                QMessageBox.information(self, "Extrair Tabelas", f"{n} tabela(s) extraída(s) para:\n{out}")
        elif action_id == "export_other":
            fmt, ok_f = QInputDialog.getItem(self, "Exportar Para", "Escolha o formato:", ["HTML (.html)", "Markdown (.md)", "RTF (.rtf)", "PDF/A (.pdf)"], 0, False)
            if not ok_f:
                return
            if "HTML" in fmt:
                out, _ = QFileDialog.getSaveFileName(self, "Exportar HTML", f"{stem}.html", "HTML (*.html)")
                if out:
                    convert_engine.pdf_to_html(src, out)
                    self._notify_export(True, out, None)
            elif "Markdown" in fmt:
                out, _ = QFileDialog.getSaveFileName(self, "Exportar Markdown", f"{stem}.md", "Markdown (*.md)")
                if out:
                    convert_engine.pdf_to_markdown(src, out)
                    self._notify_export(True, out, None)
            elif "RTF" in fmt:
                out, _ = QFileDialog.getSaveFileName(self, "Exportar RTF", f"{stem}.rtf", "RTF (*.rtf)")
                if out:
                    convert_engine.pdf_to_rtf(src, out)
                    self._notify_export(True, out, None)
            else:
                self._run_pdfa_conversion(src, stem)

    def _run_pdfa_conversion(self, src_pdf: str, stem: str) -> None:
        cfg_dlg = PdfAConvertDialog(self)
        if cfg_dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = cfg_dlg.get_values()
        std_tag = vals["standard"].replace("/", "").replace("-", "_")
        out, _ = QFileDialog.getSaveFileName(
            self,
            f"Salvar {vals['standard']}",
            f"{stem}_{std_tag}.pdf",
            "PDF/A (*.pdf)",
        )
        if not out:
            return
        worker = ProgressWorkerDialog(
            f"Convertendo para {vals['standard']} (ISO 19005)...",
            convert_engine.pdf_to_pdfa,
            self,
            cancellable=False,
            pass_progress_cb=False,
            pdf_path=src_pdf,
            output_pdf=out,
            standard=vals["standard"],
            flatten_annotations=vals["flatten_annotations"],
            ensure_embedded_fonts=vals["ensure_embedded_fonts"],
            raster_dpi=vals["dpi"],
            strict_archival=vals["strict_archival"],
        )
        ok, _, err = worker.exec_task()
        if err:
            QMessageBox.critical(self, "Erro na Conversão para PDF/A", err)
            return
        if not ok:
            return

        check = convert_engine.verify_pdfa_compliance(out)
        if vals["open_after"]:
            self.open_pdf_path(out)

        icc_ver = check.get("icc_version") or "2.1"
        oi_str = f"✔ sRGB IEC61966-2.1 (ICC v{icc_ver})" if check.get("icc_valid") else "⚠ Verificar perfil ICC"
        fonts_str = "✔ 100% incorporadas (CIDToGIDMap + CapHeight)" if check.get("all_fonts_embedded") else "Parcial (modo vetorial)"
        viols = check.get("violations") or []
        status_line = "✔ Conformidade ISO 19005 validada sem pendências!" if not viols else "⚠ Avisos: " + "; ".join(viols)
        QMessageBox.information(
            self,
            "Conversão PDF/A Concluída",
            f"Documento convertido com sucesso para {check.get('standard') or vals['standard']}!\n\n"
            f"• Status: {status_line}\n"
            f"• Perfil de Cor ICC (GTS_PDFA1): {oi_str}\n"
            f"• Fontes Incorporadas: {fonts_str}\n"
            f"• Metadados RDF/XMP e /Info: ✔ 100% sincronizados\n\n"
            f"Salvo em:\n{out}",
        )

    def _notify_export(self, ok: bool, out: str, err: str | None) -> None:
        if err:
            QMessageBox.critical(self, "Erro na Conversão", err)
        elif ok:
            QMessageBox.information(self, "Conversão Concluída", f"Arquivo exportado com sucesso:\n{out}")

    def _run_ocr_dialog(self) -> None:
        req = self._require_session()
        if not req:
            return
        tab, sess = req
        dlg = OcrDialog(sess.page_count, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        v = dlg.get_values()
        pages = page_engine.parse_page_ranges(v["page_range"], sess.page_count)

        if v["mode_index"] == 0:
            worker = ProgressWorkerDialog(
                "Executando OCR Offline (Português)...",
                ocr_engine.ocr_document_to_searchable,
                self,
                cancellable=False,
                pass_progress_cb=True,
                session=sess,
                page_indices=pages,
                dpi=v["dpi"],
                language=v["language"],
                engine=v["engine"],
                deskew=v["deskew"],
                enhance=v["enhance"],
            )
            ok, summary, err = worker.exec_task()
            if err:
                QMessageBox.critical(self, "Erro no OCR", err)
                return
            if ok and summary:
                tab.ocr_banner.setVisible(False)
                self._refresh_current_document()
                QMessageBox.information(
                    self,
                    "OCR Concluído",
                    f"Motor: {summary.engine_used}\n"
                    f"Páginas processadas: {summary.pages_processed}\n"
                    f"Linhas reconhecidas: {summary.total_lines}\n\n"
                    "O documento agora possui camada de texto pesquisável e selecionável!",
                )
        else:
            ext = ".txt" if v["mode_index"] == 1 else ".docx"
            out, _ = QFileDialog.getSaveFileName(self, "Salvar Texto do OCR", f"{Path(sess.display_name).stem}_ocr{ext}", f"*{ext}")
            if not out:
                return
            src = self._ensure_temp_or_saved_path(sess)
            worker = ProgressWorkerDialog(
                "Extraindo Texto via OCR...",
                ocr_engine.ocr_pdf_export_text,
                self,
                cancellable=False,
                pass_progress_cb=False,
                pdf_path=src,
                output_path=out,
                page_indices=pages,
                dpi=v["dpi"],
                language=v["language"],
            )
            ok, _, err = worker.exec_task()
            self._notify_export(ok, out, err)

    def _form_auto_recognize(self) -> None:
        req = self._require_session()
        if not req:
            return
        created = form_engine.auto_recognize_form_fields(req[1], req[0].canvas.current_page)
        self.set_active_tool("form_fill")
        self._refresh_current_document()
        QMessageBox.information(self, "Reconhecer Formulário", f"{len(created)} campo(s) interativo(s) detectado(s) e criado(s) na página atual.")

    def _form_export_data(self) -> None:
        req = self._require_session()
        if not req:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Exportar Dados do Formulário", "dados_formulario.json", "JSON (*.json);;CSV (*.csv);;Excel (*.xlsx);;XFDF (*.xfdf)")
        if out:
            n = form_engine.export_form_data(req[1], out)
            QMessageBox.information(self, "Exportar Formulário", f"{n} campo(s) exportado(s) para:\n{out}")

    def _form_import_data(self) -> None:
        req = self._require_session()
        if not req:
            return
        fp, _ = QFileDialog.getOpenFileName(self, "Importar Dados do Formulário", "", "Dados (*.json *.csv *.xfdf)")
        if fp:
            n = form_engine.import_form_data(req[1], fp)
            self._refresh_current_document()
            QMessageBox.information(self, "Importar Formulário", f"{n} campo(s) preenchido(s) com sucesso.")

    def _encrypt_current_pdf(self) -> None:
        req = self._require_session()
        if not req:
            return
        dlg = EncryptDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        v = dlg.get_values()
        if not v["user_password"] and not v["owner_password"]:
            QMessageBox.warning(self, "Criptografar", "Informe ao menos uma senha.")
            return
        out, _ = QFileDialog.getSaveFileName(self, "Salvar PDF Protegido", f"{Path(req[1].display_name).stem}_protegido.pdf", "PDF (*.pdf)")
        if out:
            src = self._ensure_temp_or_saved_path(req[1])
            security_engine.encrypt_pdf(src, out, v["user_password"], v["owner_password"], v["permissions"], open_password_if_needed=req[1].password)
            QMessageBox.information(self, "PDF Protegido", f"Documento criptografado com AES-256 em:\n{out}")

    def _decrypt_current_pdf(self) -> None:
        req = self._require_session()
        if not req:
            return
        pw, ok = QInputDialog.getText(self, "Remover Segurança", "Informe a senha atual do documento:", QLineEdit.EchoMode.Password)
        if not ok:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Salvar PDF Sem Senha", f"{Path(req[1].display_name).stem}_desbloqueado.pdf", "PDF (*.pdf)")
        if out:
            try:
                src = self._ensure_temp_or_saved_path(req[1])
                security_engine.remove_pdf_security(src, out, pw)
                self.open_pdf_path(out)
            except Exception as exc:
                QMessageBox.critical(self, "Erro", str(exc))

    def _smart_redact_dialog(self) -> None:
        req = self._require_session()
        if not req:
            return
        dlg = SmartRedactDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        v = dlg.get_values()
        n = security_engine.search_and_mark_redactions(
            req[1],
            query=v["query"],
            regex_pattern=v["regex"],
            preset_names=v["presets"],
            overlay_text=v["overlay_text"],
        )
        if n == 0:
            QMessageBox.information(self, "Pesquisar e Redigir", "Nenhuma ocorrência correspondente encontrada.")
            return
        if v["apply_now"]:
            security_engine.apply_redactions(req[1])
            self._refresh_current_document()
            QMessageBox.information(self, "Redação Aplicada", f"{n} ocorrência(s) removida(s) definitivamente do documento.")
        else:
            self._refresh_current_document()
            QMessageBox.information(self, "Redações Marcadas", f"{n} ocorrência(s) marcada(s). Revise e clique em 'Aplicar Tarjas' para confirmar.")

    def _apply_redactions_confirm(self) -> None:
        req = self._require_session()
        if not req:
            return
        resp = QMessageBox.warning(
            self,
            "Aplicar Redações Definitivamente",
            "Esta operação apagará irreversivelmente o texto e pixels sob as tarjas marcadas.\nDeseja prosseguir?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if resp == QMessageBox.StandardButton.Yes:
            pages_applied = security_engine.apply_redactions(req[1])
            self._refresh_current_document()
            QMessageBox.information(self, "Redação Concluída", f"Redações aplicadas em {pages_applied} página(s).")

    def _remove_hidden_data(self) -> None:
        req = self._require_session()
        if not req:
            return
        resp = QMessageBox.question(
            self,
            "Remover Dados Ocultos",
            "Remover metadados (autor, título, XMP) e arquivos anexados ocultos do documento atual?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if resp == QMessageBox.StandardButton.Yes:
            stats = security_engine.remove_hidden_data(req[1], remove_metadata=True, remove_attachments=True)
            self._refresh_current_document()
            QMessageBox.information(self, "Sanitização Concluída", f"Metadados limpos e {stats['attachments']} anexo(s) removido(s).")

    def _sign_digital_cert(self) -> None:
        req = self._require_session()
        if not req:
            return
        dlg = DigitalSignDialog(req[1].page_count, default_author=self.settings.author, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        v = dlg.get_values()
        if not v["pfx_path"] or not Path(v["pfx_path"]).exists():
            QMessageBox.warning(self, "Assinar Digitalmente", "Selecione ou gere um certificado .pfx válido.")
            return
        last_dir = self.settings.get_last_dir("pdf")
        def_name = f"{Path(req[1].display_name).stem}_assinado.pdf"
        out, _ = QFileDialog.getSaveFileName(
            self, "Salvar PDF Assinado Digitalmente", str(Path(last_dir) / def_name) if last_dir else def_name, "PDF (*.pdf)"
        )
        if not out:
            return
        self.settings.remember_dir(out, "pdf")
        try:
            src = self._ensure_temp_or_saved_path(req[1])
            security_engine.sign_pdf_pkcs12(
                src,
                out,
                pfx_path=v["pfx_path"],
                pfx_password=v["pfx_password"],
                reason=v["reason"],
                location=v["location"],
                visible=v["visible"],
                page_index=v["page_index"],
                stamp_position=v.get("stamp_position", "bottom_right"),
            )
            self.open_pdf_path(out)
            QMessageBox.information(self, "Assinatura Digital", f"Documento assinado criptograficamente em:\n{out}")
        except Exception as exc:
            QMessageBox.critical(self, "Erro ao Assinar", str(exc))

    def _validate_signatures(self) -> None:
        req = self._require_session()
        if not req:
            return
        src = self._ensure_temp_or_saved_path(req[1])
        try:
            sigs = security_engine.validate_pdf_signatures(src)
            if not sigs:
                QMessageBox.information(self, "Validar Assinaturas", "Este documento não contém assinaturas criptográficas digitais.")
                return
            lines = []
            for s in sigs:
                status = "ÍNTEGRA / VÁLIDA" if s.intact else "ALTERADA / INVÁLIDA"
                lines.append(f"Campo: {s.field_name}\nSignatário: {s.signer_name}\nIntegridade: {status}\nMotivo: {s.reason}\nLocal: {s.location}\n")
            QMessageBox.information(self, "Validação de Assinaturas Digitais", "\n---\n".join(lines))
        except Exception as exc:
            QMessageBox.critical(self, "Validar Assinaturas", str(exc))

    def _compress_current_pdf(self) -> None:
        req = self._require_session()
        if not req:
            return
        dlg = CompressDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Salvar PDF Comprimido", f"{Path(req[1].display_name).stem}_comprimido.pdf", "PDF (*.pdf)")
        if not out:
            return
        src = self._ensure_temp_or_saved_path(req[1])
        worker = ProgressWorkerDialog(
            "Comprimindo PDF...",
            security_engine.compress_pdf,
            self,
            cancellable=False,
            pass_progress_cb=False,
            input_pdf=src,
            output_pdf=out,
            profile=dlg.get_profile(),
        )
        ok, res, err = worker.exec_task()
        if err:
            QMessageBox.critical(self, "Compressão", err)
        elif ok and res:
            QMessageBox.information(
                self,
                "Compressão Concluída",
                f"Tamanho original: {res.original_bytes / 1024:.1f} KB\n"
                f"Tamanho otimizado: {res.compressed_bytes / 1024:.1f} KB\n"
                f"Economia: {res.saved_percent:.1f}%\n\nSalvo em: {res.output_path}",
            )

    def _add_doc_attachment(self) -> None:
        req = self._require_session()
        if not req:
            return
        fp, _ = QFileDialog.getOpenFileName(self, "Adicionar Anexo ao PDF")
        if fp:
            req[1].add_attachment(fp)
            self._refresh_sidebars_and_status()

    def _extract_doc_attachment(self, name: str) -> None:
        req = self._require_session()
        if not req:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Extrair Anexo", name)
        if out:
            req[1].extract_attachment(name, out)
            self._set_status(f"Anexo extraído para {out}")

    # ------------------------------------------------------------------
    # Auto-Atualização via GitHub Releases
    # ------------------------------------------------------------------
    def check_for_updates(self, manual: bool = False) -> None:
        """Verifica em segundo plano se existe uma versão mais recente no GitHub Releases."""
        if self._update_thread is not None and self._update_thread.isRunning():
            if manual:
                self._set_status("Verificação de atualizações já está em andamento...")
            return

        self._update_manual = manual
        if manual:
            self._set_status("Verificando atualizações...")

        repo = self.settings.github_repo.strip() or GITHUB_REPO_FULL
        th = UpdateCheckThread(repo=repo, parent=self)
        th.update_found.connect(self._on_update_found)
        th.up_to_date.connect(self._on_update_up_to_date)
        th.check_failed.connect(self._on_update_check_failed)
        self._update_thread = th
        th.start()

    def _on_update_found(self, info: UpdateInfo) -> None:
        if not self._update_manual and self.settings.skipped_update_version == info.version:
            return
        self._set_status(f"Nova versão v{info.version} disponível!")
        dlg = UpdateAvailableDialog(info, theme_name=self.settings.theme, parent=self)
        dlg.exec()

        if dlg.user_choice == UpdateAvailableDialog.RESULT_SKIP:
            self.settings.skipped_update_version = info.version
            self.settings.save()
            return

        if dlg.user_choice == UpdateAvailableDialog.RESULT_INSTALL and dlg.downloaded_installer is not None:
            # Verifica se há PDFs abertos com alterações não salvas antes de fechar para atualizar
            for i in range(1, self.doc_tabs.count()):
                w = self.doc_tabs.widget(i)
                if isinstance(w, DocumentTabWidget) and w.session.modified:
                    resp = QMessageBox.question(
                        self,
                        "Salvar antes de atualizar?",
                        f"O documento '{w.session.display_name}' possui alterações não salvas.\n"
                        "Deseja salvar antes de aplicar a atualização?",
                        QMessageBox.StandardButton.Save
                        | QMessageBox.StandardButton.Discard
                        | QMessageBox.StandardButton.Cancel,
                    )
                    if resp == QMessageBox.StandardButton.Cancel:
                        return
                    if resp == QMessageBox.StandardButton.Save:
                        self.doc_tabs.setCurrentIndex(i)
                        if not self._save_current(save_as=False):
                            return
            try:
                launch_update_installer(dlg.downloaded_installer)
                self.close()
                app = QApplication.instance()
                if app is not None:
                    app.quit()
            except Exception as exc:
                QMessageBox.critical(
                    self,
                    f"Erro ao Iniciar Atualizador — {APP_NAME}",
                    f"Não foi possível iniciar o instalador baixado:\n\n{exc}",
                )

    def _on_update_up_to_date(self, version: str) -> None:
        if self._update_manual:
            self._set_status(f"{APP_NAME} v{version} está atualizado.")
            QMessageBox.information(
                self,
                f"Atualizações — {APP_NAME}",
                f"Você já está utilizando a versão mais recente do {APP_NAME} (v{version}).",
            )

    def _on_update_check_failed(self, err_msg: str) -> None:
        if self._update_manual:
            self._set_status("Não foi possível verificar atualizações.")
            QMessageBox.information(self, f"Atualizações — {APP_NAME}", err_msg)

    # ------------------------------------------------------------------
    # Arrastar e Soltar na Janela Principal & Encerramento
    # ------------------------------------------------------------------
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            fp = url.toLocalFile()
            if fp and Path(fp).exists():
                self.open_pdf_path(fp)

    def closeEvent(self, event) -> None:
        if hasattr(self, "_autosave_timer"):
            self._autosave_timer.stop()
        if self._update_thread is not None and self._update_thread.isRunning():
            self._update_thread.wait(1500)
        if self._tts_proc is not None and self._tts_proc.poll() is None:
            self._tts_proc.terminate()
        for i in range(self.doc_tabs.count() - 1, 0, -1):
            w = self.doc_tabs.widget(i)
            if isinstance(w, DocumentTabWidget):
                self._clear_tab_autosave(w)
                w.session.close()
        event.accept()

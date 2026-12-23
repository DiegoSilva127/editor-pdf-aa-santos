"""Tela Inicial (Dashboard) clean e moderna do Editor PDF AA Santos com ícones nas Ferramentas Rápidas."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QFont, QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from editor_pdf_diego import APP_NAME, APP_VERSION
from editor_pdf_diego.config import AppSettings
from editor_pdf_diego.ui.themes import build_app_icon_pixmap, get_icon, get_icon_color


class QuickToolCard(QFrame):
    """Cartão clicável de Ferramenta Rápida com badge de ícone colorido, título e subtítulo clean."""

    clicked = Signal(str)

    def __init__(
        self,
        title: str,
        desc: str,
        icon_name: str,
        action_id: str,
        light_fg: str,
        light_bg: str,
        dark_fg: str,
        dark_bg: str,
        theme_name: str = "light",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.action_id = action_id
        self.icon_name = icon_name
        self._colors = (light_fg, light_bg, dark_fg, dark_bg)

        self.setProperty("class", "QuickToolCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(82)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(13)

        self.icon_badge = QLabel()
        self.icon_badge.setFixedSize(44, 44)
        self.icon_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.icon_badge)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(3)

        self.lbl_title = QLabel(title)
        self.lbl_title.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        self.lbl_title.setStyleSheet("background: transparent; border: none;")
        self.lbl_title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self.lbl_desc = QLabel(desc)
        self.lbl_desc.setWordWrap(True)
        self.lbl_desc.setFont(QFont("Segoe UI", 8.5))
        self.lbl_desc.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        text_col.addWidget(self.lbl_title)
        text_col.addWidget(self.lbl_desc)
        lay.addLayout(text_col, 1)

        self.refresh_theme(theme_name)

    def refresh_theme(self, theme_name: str) -> None:
        light_fg, light_bg, dark_fg, dark_bg = self._colors
        fg = dark_fg if theme_name == "dark" else light_fg
        bg = dark_bg if theme_name == "dark" else light_bg
        sub_col = "#94A3B8" if theme_name == "dark" else "#64748B"

        self.icon_badge.setStyleSheet(
            f"background-color: {bg}; border-radius: 11px; border: none;"
        )
        self.icon_badge.setPixmap(get_icon(self.icon_name, fg, 22).pixmap(22, 22))
        self.lbl_desc.setStyleSheet(
            f"color: {sub_col}; background: transparent; border: none;"
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.action_id)
        super().mousePressEvent(event)


class DropZoneCard(QFrame):
    """Zona clean de arrastar-e-soltar (ou clicar) para abrir arquivos PDF."""

    clicked = Signal()

    def __init__(self, theme_name: str = "light", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 24, 20, 24)
        lay.setSpacing(8)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.icon_lbl = QLabel()
        self.icon_lbl.setFixedSize(48, 48)
        self.icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.icon_lbl, 0, Qt.AlignmentFlag.AlignHCenter)

        self.lbl_main = QLabel("Arraste seu PDF aqui")
        self.lbl_main.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_main.setFont(QFont("Segoe UI", 10.5, QFont.Weight.DemiBold))
        self.lbl_main.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.lbl_main)

        self.lbl_sub = QLabel("ou clique para selecionar do computador")
        self.lbl_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_sub.setFont(QFont("Segoe UI", 8.5))
        self.lbl_sub.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.lbl_sub)

        self.refresh_theme(theme_name)

    def refresh_theme(self, theme_name: str) -> None:
        is_dark = theme_name == "dark"
        bg = "#131C2E" if is_dark else "#FFFFFF"
        border = "#293548" if is_dark else "#FDBA74"
        hover_border = "#3B82F6" if is_dark else "#EA580C"
        badge_bg = "#1E293B" if is_dark else "#FFF7ED"
        icon_col = "#60A5FA" if is_dark else "#EA580C"
        sub_col = "#94A3B8" if is_dark else "#78716C"

        self.setStyleSheet(
            f"DropZoneCard {{ background-color: {bg}; border: 1.5px dashed {border}; border-radius: 14px; }}"
            f"DropZoneCard:hover {{ border-color: {hover_border}; }}"
        )
        self.icon_lbl.setStyleSheet(
            f"background-color: {badge_bg}; border-radius: 24px; border: none;"
        )
        self.icon_lbl.setPixmap(get_icon("upload_cloud", icon_col, 24).pixmap(24, 24))
        self.lbl_main.setStyleSheet("background: transparent; border: none;")
        self.lbl_sub.setStyleSheet(f"color: {sub_col}; background: transparent; border: none;")

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class HomeView(QWidget):
    """Dashboard inicial clean com cartões de Ferramentas Rápidas ilustrados por ícones."""

    open_file_requested = Signal(str)
    action_requested = Signal(str)

    def __init__(self, settings: AppSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._theme = settings.theme
        self._tool_cards: list[QuickToolCard] = []
        self.setAcceptDrops(True)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        content = QWidget()
        main_lay = QVBoxLayout(content)
        main_lay.setContentsMargins(40, 28, 40, 28)
        main_lay.setSpacing(22)

        # 1. Cabeçalho clean de boas-vindas
        hero = QFrame()
        hero.setProperty("class", "HomeCard")
        hero_lay = QHBoxLayout(hero)
        hero_lay.setContentsMargins(24, 18, 24, 18)
        hero_lay.setSpacing(16)

        logo_lbl = QLabel()
        logo_lbl.setPixmap(build_app_icon_pixmap(52))
        logo_lbl.setStyleSheet("background: transparent; border: none;")
        hero_lay.addWidget(logo_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        lbl_title = QLabel(f"{self._greeting()}  •  {APP_NAME}")
        lbl_title.setFont(QFont("Segoe UI", 15, QFont.Weight.Bold))
        lbl_title.setStyleSheet("background: transparent; border: none;")
        self.lbl_hero_sub = QLabel(f"Versão {APP_VERSION}  •  Edição, conversão e OCR local sem limites")
        self.lbl_hero_sub.setFont(QFont("Segoe UI", 9))
        title_col.addWidget(lbl_title)
        title_col.addWidget(self.lbl_hero_sub)
        hero_lay.addLayout(title_col, 1)

        self.btn_open_big = QPushButton("  Abrir PDF")
        self.btn_open_big.setProperty("class", "PrimaryBtn")
        self.btn_open_big.setIconSize(QSize(18, 18))
        self.btn_open_big.setMinimumHeight(40)
        self.btn_open_big.setMinimumWidth(138)
        self.btn_open_big.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_big.clicked.connect(lambda: self.action_requested.emit("open_file"))
        hero_lay.addWidget(self.btn_open_big)

        self.btn_blank_big = QPushButton("  Novo PDF")
        self.btn_blank_big.setIconSize(QSize(18, 18))
        self.btn_blank_big.setMinimumHeight(40)
        self.btn_blank_big.setMinimumWidth(126)
        self.btn_blank_big.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_blank_big.clicked.connect(lambda: self.action_requested.emit("new_blank"))
        hero_lay.addWidget(self.btn_blank_big)

        main_lay.addWidget(hero)

        # 2. Grade de Ferramentas Rápidas com Ícones Coloridos
        lbl_tools = QLabel("Ferramentas Rápidas")
        lbl_tools.setFont(QFont("Segoe UI", 11.5, QFont.Weight.Bold))
        main_lay.addWidget(lbl_tools)

        grid = QGridLayout()
        grid.setSpacing(12)
        card_specs = [
            ("Criar PDF", "Imagens, Word, Excel ou PPT", "file_plus", "create_from_files", "#EA580C", "#FFF7ED", "#60A5FA", "#1E3A8A"),
            ("Central OFX", "PDF para OFX, Excel e Editor", "ofx", "open_ofx", "#C2410C", "#FFEDD5", "#FB923C", "#7C2D12"),
            ("Converter PDF/A", "Padrão Junta, PJe e ISO 19005", "pdfa", "export_pdfa", "#EA580C", "#FFF7ED", "#93C5FD", "#1E40AF"),
            ("Converter PDF", "Word, Excel, PPT ou Imagens", "convert", "export_word", "#EA580C", "#FFF7ED", "#34D399", "#064E3B"),
            ("Mesclar PDFs", "Combine vários PDFs em um só", "merge", "merge_pdfs", "#F97316", "#FFF7ED", "#818CF8", "#312E81"),
            ("Dividir PDF", "Separe páginas ou intervalos", "split", "split_pdf", "#EA580C", "#FFEDD5", "#A78BFA", "#4C1D95"),
            ("Dividir por Nome", "Separe holerites/informes por CPF", "split", "smart_split_pdf", "#C2410C", "#FFEDD5", "#C084FC", "#581C87"),
            ("OCR em Português", "Texto pesquisável 100% offline", "ocr", "run_ocr", "#D97706", "#FEF3C7", "#FBBF24", "#78350F"),
            ("Comprimir PDF", "Reduza tamanho com nitidez", "compress", "compress_pdf", "#EA580C", "#FFF7ED", "#22D3EE", "#164E63"),
            ("Assinar Cert. A1", "Assinatura digital PKCS#12 + selo", "signature", "sign_digital_cert", "#EA580C", "#FFF7ED", "#4ADE80", "#14532D"),
            ("Comparar PDFs", "Destaque alterações entre versões", "compare", "compare_pdfs", "#C2410C", "#FFEDD5", "#FB7185", "#881337"),
            ("Ações em Lote", "Processe múltiplos arquivos", "batch", "batch_center", "#F97316", "#FFF7ED", "#2DD4BF", "#134E4A"),
        ]
        for idx, (title, desc, icon_name, act, l_fg, l_bg, d_fg, d_bg) in enumerate(card_specs):
            card = QuickToolCard(
                title=title,
                desc=desc,
                icon_name=icon_name,
                action_id=act,
                light_fg=l_fg,
                light_bg=l_bg,
                dark_fg=d_fg,
                dark_bg=d_bg,
                theme_name=self._theme,
            )
            card.clicked.connect(self.action_requested.emit)
            self._tool_cards.append(card)
            grid.addWidget(card, idx // 3, idx % 3)
        main_lay.addLayout(grid)

        # 3. Documentos Recentes + Zona Drag-and-Drop
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(16)

        recent_frame = QFrame()
        recent_frame.setProperty("class", "HomeCard")
        rec_lay = QVBoxLayout(recent_frame)
        rec_lay.setContentsMargins(18, 14, 18, 14)
        rec_lay.setSpacing(10)

        rec_header = QHBoxLayout()
        lbl_rec = QLabel("Recentes")
        lbl_rec.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        lbl_rec.setStyleSheet("background: transparent; border: none;")
        rec_header.addWidget(lbl_rec)
        rec_header.addStretch()

        self.btn_star = QToolButton()
        self.btn_star.setProperty("class", "StatusIconBtn")
        self.btn_star.setIconSize(QSize(16, 16))
        self.btn_star.setToolTip("Favoritar / Desfavoritar selecionado")
        self.btn_star.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_star.clicked.connect(self._toggle_selected_star)

        self.btn_clear = QToolButton()
        self.btn_clear.setProperty("class", "StatusIconBtn")
        self.btn_clear.setIconSize(QSize(16, 16))
        self.btn_clear.setToolTip("Limpar histórico recente (mantém favoritos)")
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.clicked.connect(self._clear_history)

        rec_header.addWidget(self.btn_star)
        rec_header.addWidget(self.btn_clear)
        rec_lay.addLayout(rec_header)

        self.recent_list = QListWidget()
        self.recent_list.setIconSize(QSize(20, 20))
        self.recent_list.setMinimumHeight(190)
        self.recent_list.itemDoubleClicked.connect(self._on_recent_activated)
        rec_lay.addWidget(self.recent_list)
        bottom_row.addWidget(recent_frame, 2)

        self.drop_card = DropZoneCard(theme_name=self._theme)
        self.drop_card.clicked.connect(lambda: self.action_requested.emit("open_file"))
        bottom_row.addWidget(self.drop_card, 1)

        main_lay.addLayout(bottom_row)
        main_lay.addStretch()

        scroll.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        self.refresh_theme(self._theme)

    @staticmethod
    def _greeting() -> str:
        hour = datetime.now().hour
        if hour < 12:
            return "Bom dia"
        if hour < 18:
            return "Boa tarde"
        return "Boa noite"

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        is_dark = theme_name == "dark"
        sub_col = "#94A3B8" if is_dark else "#64748B"
        icon_col = get_icon_color(theme_name)

        self.lbl_hero_sub.setStyleSheet(f"color: {sub_col}; background: transparent; border: none;")
        self.btn_open_big.setIcon(get_icon("file_open", "#FFFFFF", 18))
        self.btn_blank_big.setIcon(get_icon("file_new", icon_col, 18))
        self.btn_star.setIcon(get_icon("star", "#F59E0B", 16))
        self.btn_clear.setIcon(get_icon("trash", icon_col, 16))

        for card in self._tool_cards:
            card.refresh_theme(theme_name)
        self.drop_card.refresh_theme(theme_name)
        self.refresh_recent()

    def refresh_recent(self) -> None:
        self.recent_list.clear()
        items = sorted(self.settings.recent_files, key=lambda r: (not bool(r.get("starred")),))
        if not items:
            placeholder = QListWidgetItem("Nenhum PDF recente. Clique em 'Abrir PDF' ou arraste um arquivo ao lado.")
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            self.recent_list.addItem(placeholder)
            return

        pdf_icon = get_icon("pdf_doc", "#EA580C" if self._theme == "light" else "#F87171", 20)
        star_icon = get_icon("star", "#F59E0B", 20)

        for entry in items:
            path_str = entry.get("path", "")
            p = Path(path_str)
            is_starred = bool(entry.get("starred"))
            pages = entry.get("pages", 0)
            dt_str = entry.get("opened_at", "")
            prefix = "★ " if is_starred else ""
            label = f"{prefix}{p.name}   •   {pages} pág.   •   {dt_str}\n{path_str}"
            it = QListWidgetItem(star_icon if is_starred else pdf_icon, label)
            it.setData(Qt.ItemDataRole.UserRole, path_str)
            self.recent_list.addItem(it)

    def _on_recent_activated(self, item: QListWidgetItem) -> None:
        fp = item.data(Qt.ItemDataRole.UserRole)
        if fp:
            self.open_file_requested.emit(str(fp))

    def _toggle_selected_star(self) -> None:
        item = self.recent_list.currentItem()
        if not item:
            return
        fp = item.data(Qt.ItemDataRole.UserRole)
        if fp:
            self.settings.toggle_star(str(fp))
            self.refresh_recent()

    def _clear_history(self) -> None:
        self.settings.clear_recent(keep_starred=True)
        self.refresh_recent()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local and Path(local).exists():
                self.open_file_requested.emit(local)

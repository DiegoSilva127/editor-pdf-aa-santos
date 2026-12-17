"""Diálogo e threads em segundo plano para detecção, download e instalação automática de atualizações via GitHub Releases."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from editor_pdf_diego import APP_NAME, APP_VERSION, GITHUB_REPO_FULL
from editor_pdf_diego.core.update_engine import (
    UpdateCheckError,
    UpdateInfo,
    check_for_updates,
    download_update_installer,
    format_bytes,
)
from editor_pdf_diego.ui.themes import build_app_icon_pixmap


class UpdateCheckThread(QThread):
    """Consulta o GitHub Releases em segundo plano sem travar a interface."""

    update_found = Signal(object)  # UpdateInfo
    up_to_date = Signal(str)
    check_failed = Signal(str)

    def __init__(self, repo: str = GITHUB_REPO_FULL, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._repo = repo or GITHUB_REPO_FULL

    def run(self) -> None:
        try:
            info = check_for_updates(current_version=APP_VERSION, repo=self._repo, timeout=6.0)
            if info is not None:
                self.update_found.emit(info)
            else:
                self.up_to_date.emit(APP_VERSION)
        except UpdateCheckError as exc:
            self.check_failed.emit(str(exc))
        except Exception as exc:
            self.check_failed.emit(f"Erro ao verificar atualizações: {exc}")


class _UpdateDownloadThread(QThread):
    """Baixa o instalador da nova versão com progresso em tempo real."""

    progress = Signal(int, int)  # downloaded_bytes, total_bytes
    finished_ok = Signal(str)  # path to downloaded installer
    failed = Signal(str)

    def __init__(self, info: UpdateInfo, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._info = info
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        try:
            path = download_update_installer(
                self._info,
                progress_cb=lambda d, t: self.progress.emit(d, t),
                cancel_check=lambda: self._cancelled,
            )
            self.finished_ok.emit(str(path))
        except Exception as exc:
            self.failed.emit(str(exc))


class UpdateAvailableDialog(QDialog):
    """Janela limpa para apresentar a nova versão encontrada no GitHub e baixar/instalar em 1 clique."""

    RESULT_LATER = 0
    RESULT_INSTALL = 1
    RESULT_SKIP = 2

    def __init__(
        self,
        info: UpdateInfo,
        theme_name: str = "light",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.info = info
        self._theme = theme_name
        self.downloaded_installer: Path | None = None
        self._dl_thread: _UpdateDownloadThread | None = None
        self.user_choice: int = self.RESULT_LATER

        self.setWindowTitle(f"Atualização Disponível — {APP_NAME}")
        self.setMinimumWidth(520)
        self.setMaximumWidth(620)
        self.setModal(True)

        is_dark = theme_name == "dark"
        sub_col = "#94A3B8" if is_dark else "#57534E"
        pill_bg = "#1E3A8A" if is_dark else "#FFF7ED"
        pill_bdr = "#3B82F6" if is_dark else "#FDBA74"
        pill_fg = "#93C5FD" if is_dark else "#C2410C"

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(12)

        # Cabeçalho com ícone do app + título + badge de versão
        hdr = QHBoxLayout()
        hdr.setSpacing(14)

        logo = QLabel()
        logo.setPixmap(build_app_icon_pixmap(54))
        logo.setFixedSize(54, 54)
        logo.setStyleSheet("background: transparent; border: none;")
        hdr.addWidget(logo)

        t_col = QVBoxLayout()
        t_col.setSpacing(4)
        lbl_title = QLabel(f"Nova versão do {APP_NAME} disponível!")
        lbl_title.setFont(QFont("Segoe UI", 12.5, QFont.Weight.Bold))

        meta_parts = [f"v{APP_VERSION}  →  v{info.version}"]
        if info.published_at:
            meta_parts.append(f"Publicada em {info.published_at}")
        if info.installer_size > 0:
            meta_parts.append(format_bytes(info.installer_size))

        lbl_ver = QLabel("   •   ".join(meta_parts))
        lbl_ver.setFont(QFont("Segoe UI", 8.8, QFont.Weight.DemiBold))
        lbl_ver.setStyleSheet(
            f"background-color: {pill_bg}; border: 1px solid {pill_bdr}; color: {pill_fg}; "
            f"border-radius: 6px; padding: 3px 9px;"
        )

        t_col.addWidget(lbl_title)
        t_col.addWidget(lbl_ver, 0, Qt.AlignmentFlag.AlignLeft)
        hdr.addLayout(t_col, 1)
        lay.addLayout(hdr)

        # Notas da versão (changelog)
        lbl_notes_hdr = QLabel(f"Novidades ({info.title}):")
        lbl_notes_hdr.setFont(QFont("Segoe UI", 9.2, QFont.Weight.DemiBold))
        lay.addWidget(lbl_notes_hdr)

        self.notes_box = QTextEdit()
        self.notes_box.setReadOnly(True)
        self.notes_box.setPlainText(info.release_notes or "Melhorias gerais e correções.")
        self.notes_box.setMinimumHeight(130)
        self.notes_box.setMaximumHeight(220)
        lay.addWidget(self.notes_box)

        # Área de progresso do download (visível ao baixar)
        self.progress_frame = QFrame()
        p_lay = QVBoxLayout(self.progress_frame)
        p_lay.setContentsMargins(0, 4, 0, 0)
        p_lay.setSpacing(5)

        self.lbl_dl_status = QLabel("Preparando download...")
        self.lbl_dl_status.setFont(QFont("Segoe UI", 8.8))
        self.lbl_dl_status.setStyleSheet(f"color: {sub_col};")

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(18)

        p_lay.addWidget(self.lbl_dl_status)
        p_lay.addWidget(self.progress_bar)
        self.progress_frame.setVisible(False)
        lay.addWidget(self.progress_frame)

        # Botões de ação
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.btn_skip = QPushButton("Pular esta versão")
        self.btn_skip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_skip.clicked.connect(self._on_skip)

        self.btn_open_web = QPushButton("Ver no GitHub")
        self.btn_open_web.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_web.clicked.connect(self._open_release_page)
        self.btn_open_web.setVisible(bool(info.html_url))

        self.btn_later = QPushButton("Lembrar depois")
        self.btn_later.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_later.clicked.connect(self._on_later_or_cancel)

        self.btn_install = QPushButton("Baixar e Instalar Agora")
        self.btn_install.setProperty("class", "PrimaryBtn")
        self.btn_install.setMinimumHeight(34)
        self.btn_install.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_install.clicked.connect(self._start_download)

        if not info.installer_url:
            self.btn_install.setText("Abrir Página de Download")

        btn_row.addWidget(self.btn_skip)
        btn_row.addWidget(self.btn_open_web)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_later)
        btn_row.addWidget(self.btn_install)
        lay.addLayout(btn_row)

    def _open_release_page(self) -> None:
        if self.info.html_url:
            QDesktopServices.openUrl(QUrl(self.info.html_url))

    def _on_skip(self) -> None:
        self.user_choice = self.RESULT_SKIP
        self.reject()

    def _on_later_or_cancel(self) -> None:
        if self._dl_thread is not None and self._dl_thread.isRunning():
            self._dl_thread.cancel()
            self.lbl_dl_status.setText("Cancelando download...")
            self.btn_later.setEnabled(False)
            return
        self.user_choice = self.RESULT_LATER
        self.reject()

    def _start_download(self) -> None:
        if not self.info.installer_url:
            self._open_release_page()
            self.reject()
            return

        self.btn_install.setEnabled(False)
        self.btn_skip.setEnabled(False)
        self.btn_later.setText("Cancelar")
        self.progress_frame.setVisible(True)
        self.progress_bar.setValue(0)
        self.lbl_dl_status.setText(f"Baixando {self.info.installer_name}...")

        self._dl_thread = _UpdateDownloadThread(self.info, self)
        self._dl_thread.progress.connect(self._on_dl_progress)
        self._dl_thread.finished_ok.connect(self._on_dl_finished)
        self._dl_thread.failed.connect(self._on_dl_failed)
        self._dl_thread.start()

    def _on_dl_progress(self, downloaded: int, total: int) -> None:
        if total > 0:
            pct = min(100, int((downloaded * 100) / total))
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(pct)
            self.lbl_dl_status.setText(
                f"Baixando atualização... {pct}%  ({format_bytes(downloaded)} / {format_bytes(total)})"
            )
        else:
            self.progress_bar.setRange(0, 0)
            self.lbl_dl_status.setText(f"Baixando atualização... {format_bytes(downloaded)}")

    def _on_dl_finished(self, file_path: str) -> None:
        self.downloaded_installer = Path(file_path)
        self.user_choice = self.RESULT_INSTALL
        self.accept()

    def _on_dl_failed(self, err_msg: str) -> None:
        self.progress_frame.setVisible(False)
        self.btn_install.setEnabled(True)
        self.btn_skip.setEnabled(True)
        self.btn_later.setEnabled(True)
        self.btn_later.setText("Lembrar depois")
        if "cancelado" not in err_msg.lower():
            QMessageBox.warning(self, f"Erro na Atualização — {APP_NAME}", err_msg)

    def closeEvent(self, event) -> None:
        if self._dl_thread is not None and self._dl_thread.isRunning():
            self._dl_thread.cancel()
            self._dl_thread.wait(3000)
        super().closeEvent(event)

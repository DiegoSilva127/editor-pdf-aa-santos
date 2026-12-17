"""Ponto de entrada desktop do Editor PDF AA Santos."""

from __future__ import annotations

import sys
from pathlib import Path

# Garante resolução do pacote src/ tanto em desenvolvimento quanto empacotado via PyInstaller
_ROOT = Path(__file__).resolve().parent
_SRC = _ROOT / "src"
if _SRC.exists() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from editor_pdf_diego import APP_AUTHOR, APP_NAME, APP_VERSION
from editor_pdf_diego.config import AppSettings
from editor_pdf_diego.ui.main_window import MainWindow
from editor_pdf_diego.ui.splash import DiegoSplashScreen
from editor_pdf_diego.ui.themes import build_app_icon_pixmap


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(APP_AUTHOR)
    app.setWindowIcon(QIcon(build_app_icon_pixmap(64)))

    # Modo headless/verificação rápida para CI ou smoke check de executável
    smoke_exit = "--smoke-test" in args
    files_to_open = [a for a in args if not a.startswith("--") and Path(a).exists()]

    splash = None
    if not smoke_exit:
        saved_theme = AppSettings.load().theme
        splash = DiegoSplashScreen(theme_name=saved_theme)
        splash.show()
        splash.set_status("Carregando motores PDF, PDF/A e interface...")
        app.processEvents()

    window = MainWindow(initial_files=files_to_open, skip_update_check=smoke_exit)
    if splash is not None:
        splash.set_status("Pronto!")
        app.processEvents()
        window.show()
        splash.finish(window)
    else:
        window.show()
        QTimer.singleShot(300, app.quit)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

"""Tela de abertura (Splash Screen) do Editor PDF AA Santos."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QSplashScreen

from editor_pdf_diego import APP_LICENSE, APP_NAME, APP_VERSION
from editor_pdf_diego.ui.themes import build_app_icon_pixmap


class DiegoSplashScreen(QSplashScreen):
    """Splash screen clean: branco e laranja no tema claro; padrão escuro no tema escuro."""

    def __init__(self, theme_name: str = "light") -> None:
        self._theme = theme_name
        w, h = 540, 290
        pm = QPixmap(w, h)
        pm.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if theme_name == "dark":
            grad = QLinearGradient(0, 0, w, h)
            grad.setColorAt(0.0, QColor("#0F172A"))
            grad.setColorAt(0.55, QColor("#1E3A8A"))
            grad.setColorAt(1.0, QColor("#1D4ED8"))
            painter.setBrush(grad)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(0, 0, w, h, 18, 18)

            logo = build_app_icon_pixmap(84)
            painter.drawPixmap(36, 52, logo)

            painter.setPen(QColor("#FFFFFF"))
            painter.setFont(QFont("Segoe UI", 21, QFont.Weight.Bold))
            painter.drawText(142, 92, APP_NAME)

            painter.setPen(QColor("#BFDBFE"))
            painter.setFont(QFont("Segoe UI", 10.5))
            painter.drawText(144, 120, f"Versão {APP_VERSION}  •  Suíte Desktop Profissional de PDF")

            painter.setPen(QColor("#93C5FD"))
            painter.setFont(QFont("Segoe UI", 9))
            painter.drawText(36, 188, APP_LICENSE)

            painter.setPen(QColor(255, 255, 255, 45))
            painter.drawLine(36, 218, w - 36, 218)
        else:
            # Tema Claro: Branco e Laranja clean
            painter.setBrush(QColor("#FFFFFF"))
            painter.setPen(QPen(QColor("#FDBA74"), 2))
            painter.drawRoundedRect(1, 1, w - 2, h - 2, 18, 18)

            # Faixa superior laranja vibrante
            bar_grad = QLinearGradient(0, 0, w, 0)
            bar_grad.setColorAt(0.0, QColor("#F97316"))
            bar_grad.setColorAt(1.0, QColor("#EA580C"))
            painter.setBrush(bar_grad)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(2, 2, w - 4, 10, 6, 6)

            logo = build_app_icon_pixmap(84)
            painter.drawPixmap(36, 52, logo)

            painter.setPen(QColor("#1C1917"))
            painter.setFont(QFont("Segoe UI", 21, QFont.Weight.Bold))
            painter.drawText(142, 92, APP_NAME)

            painter.setPen(QColor("#EA580C"))
            painter.setFont(QFont("Segoe UI", 10.5, QFont.Weight.DemiBold))
            painter.drawText(144, 120, f"Versão {APP_VERSION}  •  Suíte Desktop Profissional de PDF")

            painter.setPen(QColor("#78716C"))
            painter.setFont(QFont("Segoe UI", 9))
            painter.drawText(36, 188, APP_LICENSE)

            painter.setPen(QColor("#FED7AA"))
            painter.drawLine(36, 218, w - 36, 218)

        painter.end()
        super().__init__(pm, Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.FramelessWindowHint)

    def set_status(self, message: str) -> None:
        fg = QColor("#E2E8F0") if self._theme == "dark" else QColor("#C2410C")
        self.showMessage(
            f"  {message}",
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
            fg,
        )

"""Módulo visual OFX do Editor PDF AA Santos — PDF para OFX (edição completa), PDF para Excel/CSV, Excel/CSV para OFX, OFX para Excel e Editor OFX."""

from __future__ import annotations

from copy import deepcopy
import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QDragEnterEvent, QDropEvent, QFont, QMouseEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from editor_pdf_diego import APP_NAME
from editor_pdf_diego.config import AppSettings
from editor_pdf_diego.core.ofx import (
    OFXStatement,
    OFXTransaction,
    PDFParseError,
    PDFScannedError,
    apply_memo_replacement_rules,
    export_statement_to_csv,
    export_statement_to_excel,
    find_duplicate_transactions,
    import_statement_from_tabular,
    merge_ofx_statements,
    parse_br_amount,
    parse_br_date,
    parse_ofx_file,
    read_tabular_preview,
    sanitize_ofx_memo,
    standardize_ofx_memo,
    write_ofx_file,
)
from editor_pdf_diego.core.ofx.models import format_brl
from editor_pdf_diego.core.ofx.parsers import DEFAULT_BANK_REGISTRY
from editor_pdf_diego.ui.themes import get_icon, get_icon_color

_ACCT_TYPES: tuple[tuple[str, str], ...] = (
    ("CHECKING", "CHECKING (Conta Corrente)"),
    ("SAVINGS", "SAVINGS (Poupança)"),
    ("MONEYMRKT", "MONEYMRKT (Investimento)"),
    ("CREDITLINE", "CREDITLINE (Crédito)"),
)
_CURRENCIES: tuple[str, ...] = ("BRL", "USD", "EUR", "GBP")


# ==============================================================================
# Componentes Reutilizáveis (DropZone, KPIs Compactos, Aviso, Cabeçalho Conta, Tabela Editável)
# ==============================================================================


def _find_ofx_settings(widget: QWidget | None) -> AppSettings | None:
    cur = widget
    while cur is not None:
        st = getattr(cur, "settings", None)
        if isinstance(st, AppSettings):
            return st
        cur = cur.parentWidget()
    return None


class _MemoRulesDialog(QDialog):
    """Gerenciador de regras personalizadas De -> Para para padronizar históricos (MEMO) do OFX."""

    def __init__(self, rules: list[dict[str, Any]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Regras de Substituição de Histórico (De → Para)")
        self.resize(560, 380)

        lay = QVBoxLayout(self)
        info = QLabel(
            "Configure substituições reutilizáveis (ex.: 'PIX TRANSF' → 'PIX' ou 'PAGAMENTO BOLETO' → 'PGTO BOLETO'). "
            "As regras ficam salvas automaticamente para os próximos extratos."
        )
        info.setWordWrap(True)
        lay.addWidget(info)

        self.tbl = QTableWidget(0, 3)
        self.tbl.setHorizontalHeaderLabels(["Substituir (De)", "Por (Para)", "Regex"])
        self.tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(self.tbl, 1)

        btn_row = QHBoxLayout()
        btn_add = QPushButton("+ Nova Regra")
        btn_add.clicked.connect(lambda: self._add_row("", "", False))
        btn_del = QPushButton("Remover Selecionada")
        btn_del.clicked.connect(self._remove_row)
        btn_row.addWidget(btn_add)
        btn_row.addWidget(btn_del)
        btn_row.addStretch()
        lay.addLayout(btn_row)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("Salvar e Aplicar na Tabela")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

        for r in rules:
            self._add_row(str(r.get("find") or ""), str(r.get("replace") or ""), bool(r.get("regex", False)))
        if self.tbl.rowCount() == 0:
            self._add_row("PIX TRANSF", "PIX", False)

    def _add_row(self, src: str, dst: str, is_regex: bool) -> None:
        r = self.tbl.rowCount()
        self.tbl.insertRow(r)
        self.tbl.setItem(r, 0, QTableWidgetItem(src))
        self.tbl.setItem(r, 1, QTableWidgetItem(dst))
        chk = QCheckBox()
        chk.setChecked(is_regex)
        self.tbl.setCellWidget(r, 2, chk)

    def _remove_row(self) -> None:
        r = self.tbl.currentRow()
        if r >= 0:
            self.tbl.removeRow(r)

    def get_rules(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for r in range(self.tbl.rowCount()):
            src = self.tbl.item(r, 0).text().strip() if self.tbl.item(r, 0) else ""
            dst = self.tbl.item(r, 1).text().strip() if self.tbl.item(r, 1) else ""
            chk = self.tbl.cellWidget(r, 2)
            if src:
                out.append({"find": src, "replace": dst, "regex": bool(isinstance(chk, QCheckBox) and chk.isChecked())})
        return out


class _OFXDropZone(QFrame):
    """Área de Drag & Drop (e clique) reutilizável para PDF, Excel/CSV ou OFX."""

    files_dropped = Signal(list)

    def __init__(
        self,
        title: str,
        subtitle: str,
        extensions: tuple[str, ...],
        dialog_filter: str,
        multi: bool = True,
        theme_name: str = "light",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._extensions = tuple(e.lower() for e in extensions)
        self._dialog_filter = dialog_filter
        self._multi = multi
        self._theme = theme_name
        self._drag_active = False

        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(64)
        self.setMaximumHeight(78)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 8, 16, 8)
        lay.setSpacing(12)

        self.icon_badge = QLabel()
        self.icon_badge.setFixedSize(40, 40)
        self.icon_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.icon_badge)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)

        self.lbl_title = QLabel(title)
        self.lbl_title.setFont(QFont("Segoe UI", 9.8, QFont.Weight.DemiBold))
        self.lbl_title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self.lbl_sub = QLabel(subtitle)
        self.lbl_sub.setFont(QFont("Segoe UI", 8.3))
        self.lbl_sub.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_sub.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        text_col.addWidget(self.lbl_title)
        text_col.addWidget(self.lbl_sub)
        lay.addLayout(text_col, 1)

        self.btn_pick = QPushButton("Selecionar Arquivo(s)..." if multi else "Selecionar Arquivo...")
        self.btn_pick.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pick.clicked.connect(self.open_file_dialog)
        lay.addWidget(self.btn_pick)

        self.refresh_theme(theme_name)

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        is_dark = theme_name == "dark"
        if self._drag_active:
            bg = "#172554" if is_dark else "#FFF7ED"
            bdr = "#60A5FA" if is_dark else "#EA580C"
        else:
            bg = "#131C2E" if is_dark else "#FFFFFF"
            bdr = "#334155" if is_dark else "#FDBA74"
        hover_bdr = "#3B82F6" if is_dark else "#EA580C"
        badge_bg = "#1E293B" if is_dark else "#FFF7ED"
        icon_col = "#60A5FA" if is_dark else "#EA580C"
        sub_col = "#94A3B8" if is_dark else "#78716C"

        self.setStyleSheet(
            f"_OFXDropZone {{ background-color: {bg}; border: 1.5px dashed {bdr}; border-radius: 10px; }}"
            f"_OFXDropZone:hover {{ border-color: {hover_bdr}; }}"
        )
        self.icon_badge.setStyleSheet(f"background-color: {badge_bg}; border-radius: 20px; border: none;")
        self.icon_badge.setPixmap(get_icon("upload_cloud", icon_col, 20).pixmap(20, 20))
        self.lbl_title.setStyleSheet("background: transparent; border: none;")
        self.lbl_sub.setStyleSheet(f"color: {sub_col}; background: transparent; border: none;")

    def open_file_dialog(self) -> None:
        st = _find_ofx_settings(self)
        start_dir = st.get_last_dir("ofx") if st else ""
        if self._multi:
            paths, _ = QFileDialog.getOpenFileNames(self, "Selecionar Arquivos", start_dir, self._dialog_filter)
        else:
            fp, _ = QFileDialog.getOpenFileName(self, "Selecionar Arquivo", start_dir, self._dialog_filter)
            paths = [fp] if fp else []
        if paths:
            if st:
                st.remember_dir(paths[0], "ofx")
            self.files_dropped.emit(paths)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.open_file_dialog()
        super().mousePressEvent(event)

    def _extract_valid_paths(self, event: QDragEnterEvent | QDropEvent) -> list[str]:
        if not event.mimeData().hasUrls():
            return []
        result: list[str] = []
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local and Path(local).is_file() and Path(local).suffix.lower() in self._extensions:
                result.append(local)
        return result if self._multi else result[:1]

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._extract_valid_paths(event):
            self._drag_active = True
            self.refresh_theme(self._theme)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event: Any) -> None:
        self._drag_active = False
        self.refresh_theme(self._theme)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._drag_active = False
        self.refresh_theme(self._theme)
        paths = self._extract_valid_paths(event)
        if paths:
            event.acceptProposedAction()
            self.files_dropped.emit(paths)


class _KpiCard(QFrame):
    """Cartão enxuto de métrica financeira (altura compacta para dar máximo espaço à tabela)."""

    def __init__(self, label: str, role: str = "neutral", theme_name: str = "light", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._role = role
        self._theme = theme_name

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 5, 10, 5)
        lay.setSpacing(6)

        self.lbl_caption = QLabel(label)
        self.lbl_caption.setFont(QFont("Segoe UI", 8.0, QFont.Weight.DemiBold))

        self.lbl_value = QLabel("0")
        self.lbl_value.setFont(QFont("Segoe UI", 10.0, QFont.Weight.Bold))
        self.lbl_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        lay.addWidget(self.lbl_caption)
        lay.addStretch(1)
        lay.addWidget(self.lbl_value)
        self.refresh_theme(theme_name)

    def set_value(self, text: str) -> None:
        self.lbl_value.setText(text)

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        is_dark = theme_name == "dark"
        bg = "#131C2E" if is_dark else "#FFFFFF"
        bdr = "#1E293B" if is_dark else "#F1E5DC"
        cap_col = "#94A3B8" if is_dark else "#78716C"

        if self._role == "credit":
            val_col = "#4ADE80" if is_dark else "#15803D"
        elif self._role == "debit":
            val_col = "#F87171" if is_dark else "#B91C1C"
        elif self._role == "accent":
            val_col = "#60A5FA" if is_dark else "#EA580C"
        else:
            val_col = "#F8FAFC" if is_dark else "#1C1917"

        self.setStyleSheet(f"_KpiCard {{ background-color: {bg}; border: 1px solid {bdr}; border-radius: 8px; }}")
        self.lbl_caption.setStyleSheet(f"color: {cap_col}; background: transparent; border: none;")
        self.lbl_value.setStyleSheet(f"color: {val_col}; background: transparent; border: none;")


class _SummaryKpiBar(QWidget):
    """Faixa compacta em 1 linha com os 4 KPIs + selo de conferência de saldo."""

    def __init__(self, theme_name: str = "light", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme_name
        self._reconcile_state: bool | None = None

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        self.kpi_count = _KpiCard("Lançamentos:", "accent", theme_name)
        self.kpi_credits = _KpiCard("Créditos:", "credit", theme_name)
        self.kpi_debits = _KpiCard("Débitos:", "debit", theme_name)
        self.kpi_net = _KpiCard("Líquido:", "neutral", theme_name)

        row.addWidget(self.kpi_count, 0)
        row.addWidget(self.kpi_credits, 1)
        row.addWidget(self.kpi_debits, 1)
        row.addWidget(self.kpi_net, 1)

        self.lbl_reconcile = QLabel("")
        self.lbl_reconcile.setFont(QFont("Segoe UI", 8.2, QFont.Weight.DemiBold))
        self.lbl_reconcile.setVisible(False)
        self.lbl_reconcile.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        row.addWidget(self.lbl_reconcile)

        self.refresh_theme(theme_name)

    def update_from_statement(self, stmt: OFXStatement | None) -> None:
        if stmt is None:
            self.kpi_count.set_value("0")
            self.kpi_credits.set_value("R$ 0,00")
            self.kpi_debits.set_value("R$ 0,00")
            self.kpi_net.set_value("R$ 0,00")
            self._reconcile_state = None
            self.lbl_reconcile.setVisible(False)
            return

        self.kpi_count.set_value(str(stmt.count))
        self.kpi_credits.set_value(f"+ R$ {format_brl(stmt.total_credits)}")
        self.kpi_debits.set_value(f"- R$ {format_brl(stmt.total_debits)}")
        net = stmt.net_amount
        prefix = "+ " if net > 0 else ""
        self.kpi_net.set_value(f"{prefix}R$ {format_brl(net)}")

        ok, msg = stmt.balance_reconciliation()
        self._reconcile_state = ok
        if ok is True:
            self.lbl_reconcile.setText("✔ Saldo conferido")
            self.lbl_reconcile.setToolTip(msg)
            self.lbl_reconcile.setVisible(True)
        elif ok is False:
            self.lbl_reconcile.setText("⚠ Divergência no saldo")
            self.lbl_reconcile.setToolTip(msg)
            self.lbl_reconcile.setVisible(True)
        else:
            if stmt.closing_balance is not None and stmt.count > 0:
                self.lbl_reconcile.setText(f"Saldo: R$ {format_brl(stmt.closing_balance)}")
                self.lbl_reconcile.setToolTip(msg)
                self.lbl_reconcile.setVisible(True)
            else:
                self.lbl_reconcile.setVisible(False)
        self._style_reconcile()

    def _style_reconcile(self) -> None:
        is_dark = self._theme == "dark"
        if self._reconcile_state is True:
            bg = "#052E16" if is_dark else "#F0FDF4"
            bdr = "#16A34A" if is_dark else "#86EFAC"
            fg = "#86EFAC" if is_dark else "#166534"
        elif self._reconcile_state is False:
            bg = "#451A03" if is_dark else "#FEF2F2"
            bdr = "#F59E0B" if is_dark else "#FCA5A5"
            fg = "#FDE68A" if is_dark else "#991B1B"
        else:
            bg = "#131C2E" if is_dark else "#FFF7ED"
            bdr = "#1E293B" if is_dark else "#FED7AA"
            fg = "#94A3B8" if is_dark else "#9A3412"
        self.lbl_reconcile.setStyleSheet(
            f"background-color: {bg}; border: 1px solid {bdr}; color: {fg}; "
            f"border-radius: 7px; padding: 4px 9px;"
        )

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        for card in (self.kpi_count, self.kpi_credits, self.kpi_debits, self.kpi_net):
            card.refresh_theme(theme_name)
        self._style_reconcile()


class _WarningBanner(QFrame):
    """Banner amigável para PDF escaneado, senha incorreta, sem lançamentos ou erros de validação."""

    def __init__(self, theme_name: str = "light", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme_name
        self._severity = "warning"

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(8)

        self.icon_lbl = QLabel()
        self.icon_lbl.setFixedSize(18, 18)
        lay.addWidget(self.icon_lbl, 0, Qt.AlignmentFlag.AlignTop)

        self.lbl_msg = QLabel("")
        self.lbl_msg.setWordWrap(True)
        self.lbl_msg.setFont(QFont("Segoe UI", 8.6))
        lay.addWidget(self.lbl_msg, 1)

        self.setVisible(False)
        self.refresh_theme(theme_name)

    def show_message(self, message: str, severity: str = "warning") -> None:
        self._severity = severity
        self.lbl_msg.setText(message)
        self.setVisible(bool(message.strip()))
        self.refresh_theme(self._theme)

    def clear(self) -> None:
        self.lbl_msg.setText("")
        self.setVisible(False)

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        is_dark = theme_name == "dark"
        if self._severity == "error":
            bg = "#450A0A" if is_dark else "#FEF2F2"
            bdr = "#EF4444" if is_dark else "#FCA5A5"
            fg = "#FECACA" if is_dark else "#991B1B"
            ic_col = "#F87171" if is_dark else "#DC2626"
        else:
            bg = "#451A03" if is_dark else "#FFF7ED"
            bdr = "#D97706" if is_dark else "#FDBA74"
            fg = "#FDE68A" if is_dark else "#9A3412"
            ic_col = "#FBBF24" if is_dark else "#EA580C"

        self.setStyleSheet(f"_WarningBanner {{ background-color: {bg}; border: 1px solid {bdr}; border-radius: 8px; }}")
        self.lbl_msg.setStyleSheet(f"color: {fg}; background: transparent; border: none;")
        self.icon_lbl.setStyleSheet("background: transparent; border: none;")
        self.icon_lbl.setPixmap(get_icon("alert_triangle", ic_col, 16).pixmap(16, 16))


class _AccountMetaBar(QFrame):
    """Cabeçalho editável completo da conta OFX (BANKID, Banco, Agência, Conta, Tipo, Moeda, Datas e Saldo Final)."""

    changed = Signal()

    def __init__(self, theme_name: str = "light", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme_name
        self._loading = False
        self._labels: list[QLabel] = []

        grid = QGridLayout(self)
        grid.setContentsMargins(10, 6, 10, 6)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(5)

        def _lbl(txt: str) -> QLabel:
            l = QLabel(txt)
            l.setFont(QFont("Segoe UI", 8.2, QFont.Weight.DemiBold))
            self._labels.append(l)
            return l

        # Linha 1: BANKID | Banco / Instituição | Agência | Conta / ACCTID
        self.ed_bank_id = QLineEdit()
        self.ed_bank_id.setPlaceholderText("341")
        self.ed_bank_id.setFixedWidth(58)

        self.ed_bank_name = QLineEdit()
        self.ed_bank_name.setPlaceholderText("Nome do Banco / Instituição")

        self.ed_branch = QLineEdit()
        self.ed_branch.setPlaceholderText("0001")
        self.ed_branch.setFixedWidth(78)

        self.ed_acct = QLineEdit()
        self.ed_acct.setPlaceholderText("00000-0")
        self.ed_acct.setFixedWidth(124)

        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(6)
        row1.addWidget(_lbl("BANKID:"))
        row1.addWidget(self.ed_bank_id)
        row1.addWidget(_lbl("Banco:"))
        row1.addWidget(self.ed_bank_name, 1)
        row1.addWidget(_lbl("Agência:"))
        row1.addWidget(self.ed_branch)
        row1.addWidget(_lbl("Conta (ACCTID):"))
        row1.addWidget(self.ed_acct)
        grid.addLayout(row1, 0, 0)

        # Linha 2: Tipo de Conta | Moeda | Data Inicial | Data Final | Saldo Final
        self.cmb_acct_type = QComboBox()
        for code, label in _ACCT_TYPES:
            self.cmb_acct_type.addItem(label, code)
        self.cmb_acct_type.setMinimumWidth(182)

        self.cmb_currency = QComboBox()
        self.cmb_currency.setEditable(True)
        for cur in _CURRENCIES:
            self.cmb_currency.addItem(cur)
        self.cmb_currency.setFixedWidth(68)

        self.ed_dt_start = QLineEdit()
        self.ed_dt_start.setPlaceholderText("DD/MM/AAAA")
        self.ed_dt_start.setFixedWidth(92)

        self.ed_dt_end = QLineEdit()
        self.ed_dt_end.setPlaceholderText("DD/MM/AAAA")
        self.ed_dt_end.setFixedWidth(92)

        self.ed_closing = QLineEdit()
        self.ed_closing.setPlaceholderText("Automático")
        self.ed_closing.setFixedWidth(104)

        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(6)
        row2.addWidget(_lbl("Tipo:"))
        row2.addWidget(self.cmb_acct_type)
        row2.addWidget(_lbl("Moeda:"))
        row2.addWidget(self.cmb_currency)
        row2.addWidget(_lbl("Início:"))
        row2.addWidget(self.ed_dt_start)
        row2.addWidget(_lbl("Fim:"))
        row2.addWidget(self.ed_dt_end)
        row2.addWidget(_lbl("Saldo Final:"))
        row2.addWidget(self.ed_closing)
        row2.addStretch(1)
        grid.addLayout(row2, 1, 0)

        for ed in (
            self.ed_bank_id,
            self.ed_bank_name,
            self.ed_branch,
            self.ed_acct,
            self.ed_dt_start,
            self.ed_dt_end,
            self.ed_closing,
        ):
            ed.textChanged.connect(self._on_edited)
        self.cmb_acct_type.currentIndexChanged.connect(self._on_edited)
        self.cmb_currency.currentTextChanged.connect(self._on_edited)

        self.refresh_theme(theme_name)

    def _on_edited(self) -> None:
        if not self._loading:
            self.changed.emit()

    def load_from_statement(self, stmt: OFXStatement | None) -> None:
        self._loading = True
        try:
            if stmt is None:
                self.ed_bank_id.clear()
                self.ed_bank_name.clear()
                self.ed_branch.clear()
                self.ed_acct.clear()
                self.cmb_acct_type.setCurrentIndex(0)
                self.cmb_currency.setCurrentText("BRL")
                self.ed_dt_start.clear()
                self.ed_dt_end.clear()
                self.ed_closing.clear()
            else:
                self.ed_bank_id.setText(stmt.bank_id)
                self.ed_bank_name.setText(stmt.bank_name)
                self.ed_branch.setText(stmt.branch_id)
                self.ed_acct.setText(stmt.acct_id)

                t_idx = self.cmb_acct_type.findData((stmt.acct_type or "CHECKING").upper())
                self.cmb_acct_type.setCurrentIndex(t_idx if t_idx >= 0 else 0)

                cur = (stmt.currency or "BRL").strip().upper() or "BRL"
                self.cmb_currency.setCurrentText(cur)

                dt_s = stmt.dt_start or (stmt.effective_dt_start if stmt.transactions else None)
                dt_e = stmt.dt_end or (stmt.effective_dt_end if stmt.transactions else None)
                self.ed_dt_start.setText(dt_s.strftime("%d/%m/%Y") if dt_s else "")
                self.ed_dt_end.setText(dt_e.strftime("%d/%m/%Y") if dt_e else "")
                self.ed_closing.setText(format_brl(stmt.closing_balance) if stmt.closing_balance is not None else "")
        finally:
            self._loading = False

    def validate(self) -> list[str]:
        """Valida os campos do cabeçalho da conta e retorna lista de erros amigáveis."""
        errors: list[str] = []
        if not self.ed_bank_id.text().strip():
            errors.append("Cabeçalho da conta: informe o código do banco (BANKID), ex.: 341, 260, 461.")
        if not self.ed_acct.text().strip():
            errors.append("Cabeçalho da conta: informe o número da conta (ACCTID).")

        cur = self.cmb_currency.currentText().strip().upper()
        if len(cur) != 3 or not cur.isalpha():
            errors.append(f"Cabeçalho da conta: moeda '{cur}' inválida (use 3 letras, ex.: BRL).")

        dt_s_raw = self.ed_dt_start.text().strip()
        dt_e_raw = self.ed_dt_end.text().strip()
        dt_s = parse_br_date(dt_s_raw) if dt_s_raw else None
        dt_e = parse_br_date(dt_e_raw) if dt_e_raw else None
        if dt_s_raw and dt_s is None:
            errors.append(f"Cabeçalho da conta: Data inicial '{dt_s_raw}' inválida (use DD/MM/AAAA).")
        if dt_e_raw and dt_e is None:
            errors.append(f"Cabeçalho da conta: Data final '{dt_e_raw}' inválida (use DD/MM/AAAA).")
        if dt_s is not None and dt_e is not None and dt_s > dt_e:
            errors.append("Cabeçalho da conta: a Data inicial não pode ser maior que a Data final.")

        cl_raw = self.ed_closing.text().strip()
        if cl_raw and parse_br_amount(cl_raw) is None:
            errors.append(f"Cabeçalho da conta: Saldo final '{cl_raw}' inválido (ex.: 1.250,00).")
        return errors

    def apply_to_statement(self, stmt: OFXStatement) -> None:
        bid = self.ed_bank_id.text().strip()
        if bid:
            stmt.bank_id = bid
        bname = self.ed_bank_name.text().strip()
        if bname:
            stmt.bank_name = bname
        stmt.branch_id = self.ed_branch.text().strip()
        acct = self.ed_acct.text().strip()
        if acct:
            stmt.acct_id = acct
        stmt.acct_type = str(self.cmb_acct_type.currentData() or "CHECKING")
        cur = self.cmb_currency.currentText().strip().upper()
        if cur:
            stmt.currency = cur

        dt_s = parse_br_date(self.ed_dt_start.text().strip())
        dt_e = parse_br_date(self.ed_dt_end.text().strip())
        if dt_s is not None:
            stmt.dt_start = dt_s
        if dt_e is not None:
            stmt.dt_end = dt_e

        cl_raw = self.ed_closing.text().strip()
        if cl_raw:
            parsed = parse_br_amount(cl_raw)
            if parsed is not None:
                stmt.closing_balance = parsed
        else:
            stmt.closing_balance = None

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        is_dark = theme_name == "dark"
        bg = "#131C2E" if is_dark else "#FFFFFF"
        bdr = "#1E293B" if is_dark else "#F1E5DC"
        lbl_col = "#94A3B8" if is_dark else "#57534E"
        self.setStyleSheet(f"_AccountMetaBar {{ background-color: {bg}; border: 1px solid {bdr}; border-radius: 9px; }}")
        for lbl in self._labels:
            lbl.setStyleSheet(f"color: {lbl_col}; background: transparent; border: none;")


class _TransactionPreviewTable(QTableWidget):
    """Tabela somente leitura para pré-visualização rápida (abas de exportação Excel/CSV)."""

    def __init__(self, theme_name: str = "light", parent: QWidget | None = None) -> None:
        super().__init__(0, 5, parent)
        self._theme = theme_name
        self._statement: OFXStatement | None = None

        self.setHorizontalHeaderLabels(["Data", "Descrição / Histórico", "Tipo", "Valor (R$)", "Doc / FITID"])
        self.setAlternatingRowColors(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(28)
        self.setMinimumHeight(210)
        self.setShowGrid(True)

        hdr = self.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.setColumnWidth(0, 96)
        self.setColumnWidth(2, 64)
        self.setColumnWidth(3, 126)
        self.setColumnWidth(4, 118)

    def populate(self, stmt: OFXStatement | None) -> None:
        self._statement = stmt
        self.setRowCount(0)
        if stmt is None or not stmt.transactions:
            return

        is_dark = self._theme == "dark"
        c_col = QColor("#4ADE80" if is_dark else "#15803D")
        d_col = QColor("#F87171" if is_dark else "#B91C1C")
        bold_font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)

        self.setRowCount(len(stmt.transactions))
        for row_idx, tx in enumerate(stmt.transactions):
            it_date = QTableWidgetItem(tx.date.strftime("%d/%m/%Y"))
            it_date.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            it_memo = QTableWidgetItem(tx.memo)
            it_memo.setToolTip(tx.memo)

            it_type = QTableWidgetItem(tx.type_code)
            it_type.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it_type.setForeground(QBrush(c_col if tx.is_credit else d_col))
            it_type.setFont(bold_font)

            val_str = f"+ {format_brl(abs(tx.amount))}" if tx.is_credit else f"- {format_brl(abs(tx.amount))}"
            it_val = QTableWidgetItem(val_str)
            it_val.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_val.setForeground(QBrush(c_col if tx.is_credit else d_col))
            it_val.setFont(bold_font)

            it_fit = QTableWidgetItem(tx.fitid)
            it_fit.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            self.setItem(row_idx, 0, it_date)
            self.setItem(row_idx, 1, it_memo)
            self.setItem(row_idx, 2, it_type)
            self.setItem(row_idx, 3, it_val)
            self.setItem(row_idx, 4, it_fit)

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        if self._statement is not None:
            self.populate(self._statement)


class _EditableOfxTable(QTableWidget):
    """Tabela 100% editável de lançamentos OFX com C/D inline, botão de exclusão por linha e validação precisa."""

    data_changed = Signal()
    validation_warning = Signal(str)

    def __init__(self, theme_name: str = "light", parent: QWidget | None = None) -> None:
        super().__init__(0, 6, parent)
        self._theme = theme_name
        self._updating = False

        self.setHorizontalHeaderLabels(["Data (DD/MM/AAAA)", "Descrição / Histórico (MEMO)", "Tipo (C/D)", "Valor (R$)", "Doc / FITID", ""])
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalHeader().setVisible(True)
        self.verticalHeader().setDefaultSectionSize(30)
        self.verticalHeader().setMinimumWidth(34)
        self.setMinimumHeight(230)
        self.setShowGrid(True)

        hdr = self.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.setColumnWidth(0, 114)
        self.setColumnWidth(2, 112)
        self.setColumnWidth(3, 122)
        self.setColumnWidth(4, 116)
        self.setColumnWidth(5, 36)

        self.itemChanged.connect(self._on_item_changed)

    def load_transactions(self, transactions: list[OFXTransaction]) -> None:
        self._updating = True
        try:
            self.setRowCount(0)
            for tx in transactions:
                self._append_tx_row(tx)
        finally:
            self._updating = False

    def _make_type_combo(self, is_credit: bool) -> QComboBox:
        cmb = QComboBox()
        cmb.addItem("C — Crédito", "CREDIT")
        cmb.addItem("D — Débito", "DEBIT")
        cmb.setCurrentIndex(0 if is_credit else 1)
        cmb.currentIndexChanged.connect(self._on_type_combo_changed)
        return cmb

    def _make_delete_btn(self) -> QToolButton:
        btn = QToolButton()
        btn.setProperty("class", "StatusIconBtn")
        btn.setIcon(get_icon("trash", "#DC2626" if self._theme == "light" else "#F87171", 14))
        btn.setIconSize(QSize(14, 14))
        btn.setToolTip("Excluir este lançamento")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(self._on_row_delete_btn_clicked)
        return btn

    def _on_row_delete_btn_clicked(self) -> None:
        sender = self.sender()
        if not isinstance(sender, QWidget):
            return
        for r in range(self.rowCount()):
            if self.cellWidget(r, 5) is sender:
                self.removeRow(r)
                self.data_changed.emit()
                return

    def _append_tx_row(self, tx: OFXTransaction) -> int:
        row = self.rowCount()
        self.insertRow(row)

        it_date = QTableWidgetItem(tx.date.strftime("%d/%m/%Y"))
        it_date.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

        it_memo = QTableWidgetItem(tx.memo)
        it_memo.setToolTip(tx.memo)

        cmb_type = self._make_type_combo(tx.is_credit)

        it_val = QTableWidgetItem(format_brl(abs(tx.amount)))
        it_val.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        it_fit = QTableWidgetItem(tx.fitid)
        it_fit.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

        btn_del = self._make_delete_btn()

        self.setItem(row, 0, it_date)
        self.setItem(row, 1, it_memo)
        self.setCellWidget(row, 2, cmb_type)
        self.setItem(row, 3, it_val)
        self.setItem(row, 4, it_fit)
        self.setCellWidget(row, 5, btn_del)
        self._style_row_amount(row)
        return row

    def row_is_credit(self, row: int) -> bool:
        w = self.cellWidget(row, 2)
        if isinstance(w, QComboBox):
            return str(w.currentData()) == "CREDIT"
        return True

    def _style_row_amount(self, row: int) -> None:
        it_val = self.item(row, 3)
        if it_val is None:
            return
        is_dark = self._theme == "dark"
        is_credit = self.row_is_credit(row)
        col = QColor("#4ADE80" if is_dark else "#15803D") if is_credit else QColor("#F87171" if is_dark else "#B91C1C")
        it_val.setForeground(QBrush(col))
        it_val.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))

    def _on_type_combo_changed(self) -> None:
        if self._updating:
            return
        for r in range(self.rowCount()):
            self._style_row_amount(r)
        self.data_changed.emit()

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating:
            return
        row = item.row()
        col = item.column()
        self._updating = True
        try:
            if col == 0:
                parsed_d = parse_br_date(item.text())
                if parsed_d is not None:
                    item.setText(parsed_d.strftime("%d/%m/%Y"))
                    self.validation_warning.emit("")
                else:
                    self.validation_warning.emit(
                        f"Linha {row + 1}: data '{item.text()}' inválida. Use o formato DD/MM/AAAA."
                    )
            elif col == 1:
                item.setToolTip(item.text())
                if item.text().strip():
                    self.validation_warning.emit("")
            elif col == 3:
                parsed_v = parse_br_amount(item.text())
                if parsed_v is not None:
                    # Se o usuário digitar um valor negativo (ex.: -250,00), muda automaticamente para Débito
                    if parsed_v < 0:
                        w = self.cellWidget(row, 2)
                        if isinstance(w, QComboBox):
                            w.blockSignals(True)
                            w.setCurrentIndex(1)
                            w.blockSignals(False)
                    item.setText(format_brl(abs(parsed_v)))
                    self._style_row_amount(row)
                    self.validation_warning.emit("")
                else:
                    self.validation_warning.emit(
                        f"Linha {row + 1}: valor '{item.text()}' inválido. Exemplo: 1.250,00."
                    )
        finally:
            self._updating = False
        self.data_changed.emit()

    def add_blank_row(self) -> int:
        default_date = dt.date.today()
        if self.rowCount() > 0:
            last_it = self.item(self.rowCount() - 1, 0)
            if last_it is not None:
                last_d = parse_br_date(last_it.text())
                if last_d is not None:
                    default_date = last_d
        self._updating = True
        try:
            tx = OFXTransaction(date=default_date, amount=Decimal("0.00"), memo="NOVO LANCAMENTO", trntype="CREDIT")
            row = self._append_tx_row(tx)
        finally:
            self._updating = False
        self.selectRow(row)
        self.scrollToBottom()
        self.data_changed.emit()
        return row

    def delete_selected_rows(self) -> None:
        rows = sorted({idx.row() for idx in self.selectionModel().selectedRows()}, reverse=True)
        if not rows:
            cur = self.currentRow()
            if cur >= 0:
                rows = [cur]
        for r in rows:
            self.removeRow(r)
        if rows:
            self.data_changed.emit()

    def invert_selected_signs(self) -> None:
        rows = sorted({idx.row() for idx in self.selectionModel().selectedRows()})
        if not rows:
            cur = self.currentRow()
            if cur >= 0:
                rows = [cur]
        if not rows:
            return
        self._updating = True
        try:
            for r in rows:
                w = self.cellWidget(r, 2)
                if isinstance(w, QComboBox):
                    w.setCurrentIndex(1 if w.currentIndex() == 0 else 0)
                self._style_row_amount(r)
        finally:
            self._updating = False
        self.data_changed.emit()

    def sanitize_all_memos(self) -> None:
        self._updating = True
        try:
            for r in range(self.rowCount()):
                it = self.item(r, 1)
                if it is not None:
                    clean = sanitize_ofx_memo(it.text())
                    it.setText(clean)
                    it.setToolTip(clean)
        finally:
            self._updating = False
        self.data_changed.emit()

    def standardize_all_memos(
        self,
        uppercase: bool = True,
        strip_accents: bool = True,
        remove_redundant_prefixes: bool = False,
    ) -> None:
        """Padroniza todos os históricos (MEMO) da tabela em lote (ex.: MAIÚSCULAS sem acentos para o Domínio)."""
        self._updating = True
        try:
            for r in range(self.rowCount()):
                it = self.item(r, 1)
                if it is not None:
                    clean = standardize_ofx_memo(
                        it.text(),
                        uppercase=uppercase,
                        strip_accents=strip_accents,
                        remove_redundant_prefixes=remove_redundant_prefixes,
                    )
                    it.setText(clean)
                    it.setToolTip(clean)
        finally:
            self._updating = False
        self.data_changed.emit()

    def apply_filter(self, query: str) -> tuple[int, int]:
        """Filtra visualmente linhas por data, descrição, tipo (C/D), valor ou FITID sem remover linhas ocultas."""
        q = (query or "").strip().lower()
        total = self.rowCount()
        visible = 0
        for r in range(total):
            if not q:
                self.setRowHidden(r, False)
                visible += 1
                continue
            d_txt = self.item(r, 0).text().lower() if self.item(r, 0) else ""
            m_txt = self.item(r, 1).text().lower() if self.item(r, 1) else ""
            t_txt = "c credito crédito" if self.row_is_credit(r) else "d debito débito"
            v_txt = self.item(r, 3).text().lower() if self.item(r, 3) else ""
            f_txt = self.item(r, 4).text().lower() if self.item(r, 4) else ""
            match = q in d_txt or q in m_txt or q in t_txt or q in v_txt or q in f_txt
            self.setRowHidden(r, not match)
            if match:
                visible += 1
        return (visible, total)

    def apply_replacement_rules(self, rules: list[dict[str, Any]]) -> int:
        """Aplica regras De -> Para em todos os históricos (MEMO) da tabela e retorna quantas linhas foram alteradas."""
        if not rules:
            return 0
        changed = 0
        self._updating = True
        try:
            for r in range(self.rowCount()):
                it = self.item(r, 1)
                if it is None:
                    continue
                old_txt = it.text()
                new_txt = apply_memo_replacement_rules(old_txt, rules)
                if new_txt != old_txt:
                    it.setText(new_txt)
                    it.setToolTip(new_txt)
                    changed += 1
        finally:
            self._updating = False
        if changed:
            self.data_changed.emit()
        return changed

    def highlight_duplicates(self) -> list[int]:
        """Destaca visualmente linhas duplicadas (mesma data, valor e histórico) e retorna os índices excedentes."""
        txs, _ = self.extract_transactions(strict=False)
        info = find_duplicate_transactions(txs)
        dup_set = set(info["duplicate_indices"])
        inv_set = set(info["all_involved_indices"])
        dup_bg = QBrush(QColor("#78350F" if self._theme == "dark" else "#FEF3C7"))
        clear_bg = QBrush()

        self._updating = True
        try:
            for r in range(self.rowCount()):
                is_dup = r in dup_set
                is_inv = r in inv_set
                for c in (0, 1, 3, 4):
                    it = self.item(r, c)
                    if it is not None:
                        it.setBackground(dup_bg if is_inv else clear_bg)
                        if is_dup:
                            it.setToolTip("Possível lançamento duplicado (mesma data, valor e histórico)")
        finally:
            self._updating = False
        return list(info["duplicate_indices"])

    def remove_duplicate_rows(self) -> int:
        """Remove lançamentos duplicados mantendo a 1ª ocorrência de cada grupo."""
        dup_rows = self.highlight_duplicates()
        if not dup_rows:
            return 0
        for r in sorted(dup_rows, reverse=True):
            self.removeRow(r)
        # Limpa destaque das linhas restantes
        self.highlight_duplicates()
        self.data_changed.emit()
        return len(dup_rows)

    def set_fitids(self, fitids: list[str]) -> None:
        self._updating = True
        try:
            for r, fid in enumerate(fitids):
                if r < self.rowCount():
                    it = self.item(r, 4)
                    if it is not None:
                        it.setText(fid)
        finally:
            self._updating = False

    def extract_transactions(self, strict: bool = False) -> tuple[list[OFXTransaction], list[tuple[int, int, str]]]:
        """Extrai todos os lançamentos da tabela; em modo strict retorna lista de (row, col, msg) de erros."""
        txs: list[OFXTransaction] = []
        errors: list[tuple[int, int, str]] = []
        for row in range(self.rowCount()):
            d_txt = self.item(row, 0).text().strip() if self.item(row, 0) else ""
            m_txt = self.item(row, 1).text().strip() if self.item(row, 1) else ""
            v_txt = self.item(row, 3).text().strip() if self.item(row, 3) else ""
            f_txt = self.item(row, 4).text().strip() if self.item(row, 4) else ""

            parsed_d = parse_br_date(d_txt)
            parsed_v = parse_br_amount(v_txt)

            if strict:
                row_bad = False
                if parsed_d is None:
                    errors.append((row, 0, f"Linha {row + 1}: data '{d_txt or '(vazia)'}' inválida (use DD/MM/AAAA)."))
                    row_bad = True
                if not m_txt:
                    errors.append((row, 1, f"Linha {row + 1}: preencha a Descrição / Histórico (MEMO)."))
                    row_bad = True
                if parsed_v is None or parsed_v == 0:
                    errors.append((row, 3, f"Linha {row + 1}: valor '{v_txt or '(vazio)'}' inválido ou zerado."))
                    row_bad = True
                if row_bad:
                    continue
            else:
                if parsed_d is None or parsed_v is None:
                    continue

            is_credit = self.row_is_credit(row)
            signed = abs(parsed_v) if is_credit else -abs(parsed_v)
            txs.append(
                OFXTransaction(
                    date=parsed_d,
                    amount=signed,
                    memo=m_txt or "LANCAMENTO",
                    trntype="CREDIT" if is_credit else "DEBIT",
                    fitid=f_txt,
                    checknum=f_txt,
                )
            )
        return (txs, errors)

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        del_col = "#DC2626" if theme_name == "light" else "#F87171"
        for r in range(self.rowCount()):
            self._style_row_amount(r)
            btn = self.cellWidget(r, 5)
            if isinstance(btn, QToolButton):
                btn.setIcon(get_icon("trash", del_col, 14))


# ==============================================================================
# Sub-aba 1: PDF para OFX (Edição completa na tela + Upload recolhível + Download confiável)
# ==============================================================================


class _PdfToOfxTab(QWidget):
    """Fluxo principal PDF -> OFX com edição completa de conta e lançamentos + download confiável."""

    send_to_editor = Signal(object)

    def __init__(self, theme_name: str = "light", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme_name
        self._loaded_paths: list[str] = []
        # Cada item: {"path", "statement", "opening_balance", "error", "severity"}
        self._records: list[dict[str, Any]] = []
        self._active_record_idx: int = -1
        self._loading_ui: bool = False
        self._upload_expanded: bool = True

        self.setAcceptDrops(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        # 1. Área de Upload (recolhe automaticamente após carregar PDF para dar espaço máximo à tabela!)
        self.drop_zone = _OFXDropZone(
            title="Arraste extratos bancários em PDF aqui para converter em OFX",
            subtitle="Suporta lote • Itaú (Consolidado e Extrato por Período), Banco Inter, Asaas, Nubank e extratos tabulares",
            extensions=(".pdf",),
            dialog_filter="Extratos em PDF (*.pdf)",
            multi=True,
            theme_name=theme_name,
        )
        self.drop_zone.files_dropped.connect(self._on_files_added)
        root.addWidget(self.drop_zone)

        # 2. Barra Única Compacta de Controle (Adicionar PDF, Arquivo em Lote, Banco, Senha, Reprocessar, Limpar)
        ctrl_bar = QHBoxLayout()
        ctrl_bar.setContentsMargins(0, 0, 0, 0)
        ctrl_bar.setSpacing(6)

        self.btn_add_pdfs = QPushButton("+ PDFs")
        self.btn_add_pdfs.setToolTip("Adicionar um ou mais extratos em PDF")
        self.btn_add_pdfs.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add_pdfs.clicked.connect(self.drop_zone.open_file_dialog)
        self.btn_add_pdfs.setVisible(False)

        self.file_combo = QComboBox()
        self.file_combo.setMinimumWidth(160)
        self.file_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.file_combo.setMinimumContentsLength(16)
        self.file_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.file_combo.currentIndexChanged.connect(self._on_selected_file_changed)
        self.file_combo.setVisible(False)

        self.lbl_queue_badge = QLabel("")
        self.lbl_queue_badge.setFont(QFont("Segoe UI", 8.2, QFont.Weight.DemiBold))
        self.lbl_queue_badge.setVisible(False)

        self.lbl_bank = QLabel("Banco:")
        self.lbl_bank.setFont(QFont("Segoe UI", 8.5, QFont.Weight.DemiBold))
        self.bank_combo = QComboBox()
        self.bank_combo.setMinimumWidth(150)
        self.bank_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.bank_combo.setMinimumContentsLength(14)
        self.bank_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for pid, label in DEFAULT_BANK_REGISTRY.list_parsers():
            self.bank_combo.addItem(label, pid)

        self.pw_edit = QLineEdit()
        self.pw_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw_edit.setPlaceholderText("Senha PDF (opcional)")
        self.pw_edit.setFixedWidth(138)

        self.btn_pw_eye = QToolButton()
        self.btn_pw_eye.setCheckable(True)
        self.btn_pw_eye.setProperty("class", "StatusIconBtn")
        self.btn_pw_eye.setToolTip("Mostrar / ocultar senha")
        self.btn_pw_eye.setFixedSize(26, 26)
        self.btn_pw_eye.toggled.connect(
            lambda checked: self.pw_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )

        self.btn_process = QPushButton("Reprocessar")
        self.btn_process.setToolTip("Reextrair os PDFs com o banco/senha selecionado")
        self.btn_process.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_process.clicked.connect(self.reprocess_all)

        self.btn_toggle_upload = QToolButton()
        self.btn_toggle_upload.setProperty("class", "StatusIconBtn")
        self.btn_toggle_upload.setToolTip("Mostrar / recolher área de arraste de PDF")
        self.btn_toggle_upload.setFixedSize(26, 26)
        self.btn_toggle_upload.setVisible(False)
        self.btn_toggle_upload.clicked.connect(self._toggle_upload_zone)

        self.btn_clear = QPushButton("Limpar")
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.clicked.connect(self.clear_all)

        ctrl_bar.addWidget(self.btn_add_pdfs)
        ctrl_bar.addWidget(self.file_combo, 2)
        ctrl_bar.addWidget(self.lbl_queue_badge)
        ctrl_bar.addWidget(self.lbl_bank)
        ctrl_bar.addWidget(self.bank_combo, 1)
        ctrl_bar.addWidget(self.pw_edit)
        ctrl_bar.addWidget(self.btn_pw_eye)
        ctrl_bar.addWidget(self.btn_process)
        ctrl_bar.addWidget(self.btn_toggle_upload)
        ctrl_bar.addWidget(self.btn_clear)
        root.addLayout(ctrl_bar)

        # 3. Banner de Avisos / Erros de Validação
        self.warning_banner = _WarningBanner(theme_name)
        root.addWidget(self.warning_banner)

        # 4. Cabeçalho da Conta (100% Editável: BANKID, Banco, Agência, Conta, Tipo, Moeda, Datas, Saldo Final)
        self.meta_bar = _AccountMetaBar(theme_name)
        self.meta_bar.changed.connect(self._on_screen_edited)
        root.addWidget(self.meta_bar)

        # 5. Faixa Compacta de KPIs + Selo de Conferência de Saldo (recalcula ao vivo!)
        self.kpi_bar = _SummaryKpiBar(theme_name)
        root.addWidget(self.kpi_bar)

        # 6. Barra de Edição de Lançamentos + Botão "Baixar OFX" SEMPRE VISÍVEL em destaque!
        edit_tb = QHBoxLayout()
        edit_tb.setContentsMargins(0, 0, 0, 0)
        edit_tb.setSpacing(6)

        self.btn_add_row = QPushButton("+ Lançamento")
        self.btn_add_row.setToolTip("Adicionar um lançamento manual na tabela")
        self.btn_add_row.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add_row.clicked.connect(self._add_manual_row)

        self.btn_del_rows = QPushButton("Excluir Sel.")
        self.btn_del_rows.setToolTip("Excluir as linhas selecionadas")
        self.btn_del_rows.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_del_rows.clicked.connect(self.table_delete_selected)

        self.btn_invert = QPushButton("Inverter C/D")
        self.btn_invert.setToolTip("Alternar Crédito ↔ Débito nos lançamentos selecionados")
        self.btn_invert.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_invert.clicked.connect(self.table_invert_selected)

        self.btn_regen_fitid = QPushButton("Regenerar FITIDs")
        self.btn_regen_fitid.setToolTip("Gerar códigos FITID únicos (YYYYMMDDNN) sem duplicidade")
        self.btn_regen_fitid.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_regen_fitid.clicked.connect(self._regenerate_fitids)

        self.btn_clean_memo = QPushButton("Padronizar MEMO ▾")
        self.btn_clean_memo.setToolTip("Limpar caracteres inválidos, padronizar MAIÚSCULAS sem acentos ou remover prefixos bancários")
        self.btn_clean_memo.setCursor(Qt.CursorShape.PointingHandCursor)
        memo_menu = QMenu(self)
        memo_menu.addAction("Limpar caracteres inválidos (OFX SGML)", self._clean_memos)
        memo_menu.addAction(
            "MAIÚSCULAS sem acentos (padrão Domínio)",
            lambda: self.table.standardize_all_memos(uppercase=True, strip_accents=True, remove_redundant_prefixes=False),
        )
        memo_menu.addAction(
            "MAIÚSCULAS + remover prefixos repetitivos (PIX/PAGTO)",
            lambda: self.table.standardize_all_memos(uppercase=True, strip_accents=True, remove_redundant_prefixes=True),
        )
        memo_menu.addSeparator()
        memo_menu.addAction("Regras De → Para...", self._open_memo_rules_dialog)
        self.btn_clean_memo.setMenu(memo_menu)

        self.btn_dups = QPushButton("Duplicidades")
        self.btn_dups.setToolTip("Detectar e remover lançamentos duplicados (mesma data, valor e histórico)")
        self.btn_dups.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_dups.clicked.connect(self._check_and_remove_duplicates)

        self.ed_filter = QLineEdit()
        self.ed_filter.setPlaceholderText("Filtrar lançamentos...")
        self.ed_filter.setClearButtonEnabled(True)
        self.ed_filter.setMinimumWidth(145)
        self.ed_filter.setMaximumWidth(210)
        self.ed_filter.textChanged.connect(self._on_filter_changed)

        self.lbl_filter_count = QLabel("")
        self.lbl_filter_count.setFont(QFont("Segoe UI", 8.0, QFont.Weight.DemiBold))
        self.lbl_filter_count.setVisible(False)

        self.btn_toggle_meta = QToolButton()
        self.btn_toggle_meta.setCheckable(True)
        self.btn_toggle_meta.setChecked(True)
        self.btn_toggle_meta.setText("Dados da Conta")
        self.btn_toggle_meta.setToolTip("Expandir ou recolher o cabeçalho da conta para ampliar ainda mais a tabela")
        self.btn_toggle_meta.setProperty("class", "RibbonBtn")
        self.btn_toggle_meta.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_meta.toggled.connect(self.meta_bar.setVisible)

        self.btn_export_merged = QPushButton("Unificar em 1 OFX...")
        self.btn_export_merged.setToolTip("Juntar todos os meses/PDFs carregados em um único arquivo OFX anual/consolidado")
        self.btn_export_merged.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export_merged.clicked.connect(self._export_merged_ofx)
        self.btn_export_merged.setVisible(False)

        self.btn_export_batch = QPushButton("Baixar Lote (.ofx)...")
        self.btn_export_batch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export_batch.clicked.connect(self._export_batch_ofx)
        self.btn_export_batch.setVisible(False)

        self.btn_export_primary = QPushButton("  Baixar OFX")
        self.btn_export_primary.setObjectName("BtnDownloadOfx")
        self.btn_export_primary.setProperty("class", "PrimaryBtn")
        self.btn_export_primary.setMinimumHeight(32)
        self.btn_export_primary.setMinimumWidth(130)
        self.btn_export_primary.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export_primary.clicked.connect(self._export_current_ofx)

        for b in (
            self.btn_add_row,
            self.btn_del_rows,
            self.btn_invert,
            self.btn_regen_fitid,
            self.btn_clean_memo,
            self.btn_dups,
            self.btn_toggle_meta,
        ):
            edit_tb.addWidget(b)
        edit_tb.addWidget(self.ed_filter)
        edit_tb.addWidget(self.lbl_filter_count)
        edit_tb.addStretch(1)
        edit_tb.addWidget(self.btn_export_merged)
        edit_tb.addWidget(self.btn_export_batch)
        edit_tb.addWidget(self.btn_export_primary)
        root.addLayout(edit_tb)

        # 7. Tabela 100% Editável ocupando o máximo de espaço da tela!
        self.table = _EditableOfxTable(theme_name)
        self.table.data_changed.connect(self._on_screen_edited)
        self.table.validation_warning.connect(self._on_table_validation_warning)
        root.addWidget(self.table, 1)

        self.refresh_theme(theme_name)

    # ---- Drag & Drop direto em qualquer ponto da aba (mesmo com DropZone recolhida!) ----
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                fp = url.toLocalFile()
                if fp and Path(fp).is_file() and Path(fp).suffix.lower() == ".pdf":
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        pdfs = [
            url.toLocalFile()
            for url in event.mimeData().urls()
            if url.toLocalFile() and Path(url.toLocalFile()).is_file() and Path(url.toLocalFile()).suffix.lower() == ".pdf"
        ]
        if pdfs:
            event.acceptProposedAction()
            self._on_files_added(pdfs)

    def _set_upload_expanded(self, expanded: bool) -> None:
        self._upload_expanded = expanded
        self.drop_zone.setVisible(expanded)
        self.btn_add_pdfs.setVisible(not expanded)
        self.btn_toggle_upload.setVisible(bool(self._records))
        ic = "chevron_up" if expanded else "chevron_down"
        self.btn_toggle_upload.setIcon(get_icon(ic, get_icon_color(self._theme), 15))

    def _toggle_upload_zone(self) -> None:
        self._set_upload_expanded(not self._upload_expanded)

    def _on_files_added(self, paths: list[str]) -> None:
        for p in paths:
            if p not in self._loaded_paths:
                self._loaded_paths.append(p)
        self.reprocess_all()

    def clear_all(self) -> None:
        self._loaded_paths.clear()
        self._records.clear()
        self._active_record_idx = -1
        self._loading_ui = True
        try:
            self.file_combo.blockSignals(True)
            self.file_combo.clear()
            self.file_combo.blockSignals(False)
            self.file_combo.setVisible(False)
            self.lbl_queue_badge.setVisible(False)
            self.warning_banner.clear()
            self.meta_bar.load_from_statement(None)
            self.kpi_bar.update_from_statement(None)
            self.table.load_transactions([])
        finally:
            self._loading_ui = False
        self._set_upload_expanded(True)
        self._update_batch_button()

    def reprocess_all(self) -> None:
        if not self._loaded_paths:
            return
        parser_id = str(self.bank_combo.currentData() or "auto")
        password = self.pw_edit.text()

        prev_idx = max(0, self.file_combo.currentIndex())
        self._records.clear()
        self._active_record_idx = -1
        self.file_combo.blockSignals(True)
        self.file_combo.clear()

        ok_count = 0
        for fp in self._loaded_paths:
            name = Path(fp).name
            try:
                stmt = DEFAULT_BANK_REGISTRY.parse_pdf(fp, parser_id=parser_id, password=password)
                if stmt.count > 0:
                    ok_count += 1
                    rec_ok, _ = stmt.balance_reconciliation()
                    bal_tag = " • ✔ saldo" if rec_ok is True else (" • ⚠ saldo" if rec_ok is False else "")
                    label = f"✔  {name}  —  {stmt.count} lanç. ({stmt.parser_label}{bal_tag})"
                    sev = "warning" if stmt.warnings else ""
                else:
                    label = f"⚠  {name}  —  0 lançamentos encontrados"
                    sev = "warning"
                self._records.append(
                    {
                        "path": fp,
                        "statement": stmt,
                        "opening_balance": stmt.opening_balance,
                        "error": "",
                        "severity": sev,
                    }
                )
            except PDFScannedError as exc:
                label = f"⚠  {name}  —  PDF digitalizado (sem texto pesquisável)"
                self._records.append({"path": fp, "statement": None, "opening_balance": None, "error": str(exc), "severity": "error"})
            except PDFParseError as exc:
                label = f"✖  {name}  —  {str(exc).splitlines()[0]}"
                self._records.append({"path": fp, "statement": None, "opening_balance": None, "error": str(exc), "severity": "error"})
            except Exception as exc:
                label = f"✖  {name}  —  Erro ao processar"
                self._records.append({"path": fp, "statement": None, "opening_balance": None, "error": str(exc), "severity": "error"})
            self.file_combo.addItem(label)

        self.file_combo.blockSignals(False)
        has_files = bool(self._records)
        self.file_combo.setVisible(has_files)
        self.lbl_queue_badge.setVisible(has_files)
        self.lbl_queue_badge.setText(f"{ok_count}/{len(self._records)}")

        # Recolhe automaticamente a DropZone após carregar para liberar espaço máximo para a tabela!
        if has_files:
            self._set_upload_expanded(False)
            target_idx = min(prev_idx, len(self._records) - 1)
            self.file_combo.setCurrentIndex(target_idx)
            self._display_record(target_idx)
        self._update_batch_button()

    def _save_active_edits_to_record(self) -> None:
        """Persiste na memória as edições feitas na tela antes de trocar de arquivo no lote."""
        if not (0 <= self._active_record_idx < len(self._records)):
            return
        rec = self._records[self._active_record_idx]
        stmt = self.build_statement_from_screen(strict=False)[0]
        if stmt is not None and (stmt.count > 0 or rec.get("statement") is not None):
            rec["statement"] = stmt
            name = Path(rec["path"]).name
            rec_ok, _ = stmt.balance_reconciliation()
            bal_tag = " • ✔ saldo" if rec_ok is True else (" • ⚠ saldo" if rec_ok is False else "")
            tag = f"✔  {name}  —  {stmt.count} lanç."
            if stmt.parser_label:
                tag += f" ({stmt.parser_label}{bal_tag})"
            elif bal_tag:
                tag += bal_tag
            self.file_combo.blockSignals(True)
            self.file_combo.setItemText(self._active_record_idx, tag)
            self.file_combo.blockSignals(False)

    def _on_selected_file_changed(self, idx: int) -> None:
        if self._loading_ui:
            return
        if self._active_record_idx >= 0 and self._active_record_idx != idx:
            self._save_active_edits_to_record()
        self._display_record(idx)

    def _display_record(self, idx: int) -> None:
        self._active_record_idx = idx
        if not (0 <= idx < len(self._records)):
            return
        rec = self._records[idx]
        stmt: OFXStatement | None = rec["statement"]
        err: str = rec["error"]

        self._loading_ui = True
        try:
            if err:
                self.warning_banner.show_message(err, severity=rec["severity"] or "error")
            elif stmt is not None and stmt.warnings:
                self.warning_banner.show_message("\n".join(stmt.warnings), severity="warning")
            else:
                self.warning_banner.clear()

            self.meta_bar.load_from_statement(stmt)
            self.table.load_transactions(stmt.transactions if stmt is not None else [])
            self._on_filter_changed(self.ed_filter.text())
            self.kpi_bar.update_from_statement(stmt)
        finally:
            self._loading_ui = False
        self._update_batch_button()

    def _on_table_validation_warning(self, msg: str) -> None:
        if msg:
            self.warning_banner.show_message(msg, severity="warning")
        else:
            self.warning_banner.clear()

    def _on_screen_edited(self) -> None:
        """Recalcula totais e sincroniza edições no registro atual em tempo real."""
        if self._loading_ui:
            return
        stmt, _ = self.build_statement_from_screen(strict=False)
        self.kpi_bar.update_from_statement(stmt)
        if 0 <= self._active_record_idx < len(self._records) and stmt is not None:
            self._records[self._active_record_idx]["statement"] = stmt
            rec = self._records[self._active_record_idx]
            name = Path(rec["path"]).name
            tag = f"✔  {name}  —  {stmt.count} lanç. (editado)"
            self.file_combo.blockSignals(True)
            self.file_combo.setItemText(self._active_record_idx, tag)
            self.file_combo.blockSignals(False)
        self._update_batch_button()

    def _add_manual_row(self) -> None:
        if not self.meta_bar.ed_bank_id.text().strip():
            self.meta_bar.ed_bank_id.setText("000")
        if not self.meta_bar.ed_bank_name.text().strip():
            self.meta_bar.ed_bank_name.setText("Banco")
        if not self.meta_bar.ed_acct.text().strip():
            self.meta_bar.ed_acct.setText("00000-0")
        self.table.add_blank_row()

    def table_delete_selected(self) -> None:
        self.table.delete_selected_rows()

    def table_invert_selected(self) -> None:
        self.table.invert_selected_signs()

    def _regenerate_fitids(self) -> None:
        stmt, _ = self.build_statement_from_screen(strict=False, force_fitids=True)
        if stmt is not None:
            self.table.set_fitids([tx.fitid for tx in stmt.transactions])
            self._on_screen_edited()

    def _clean_memos(self) -> None:
        self.table.sanitize_all_memos()

    def _on_filter_changed(self, text: str) -> None:
        vis, tot = self.table.apply_filter(text)
        if text.strip() and tot > 0:
            self.lbl_filter_count.setText(f"{vis}/{tot}")
            self.lbl_filter_count.setVisible(True)
        else:
            self.lbl_filter_count.setVisible(False)

    def build_statement_from_screen(
        self,
        strict: bool = False,
        force_fitids: bool = False,
    ) -> tuple[OFXStatement | None, list[str]]:
        """Constrói o OFXStatement usando EXATAMENTE os dados editados na tela, com validação detalhada."""
        errors: list[str] = []
        if strict:
            errors.extend(self.meta_bar.validate())

        txs, tx_errors = self.table.extract_transactions(strict=strict)
        if strict and tx_errors:
            # Destaca a primeira célula com problema para o usuário corrigir imediatamente
            first_row, first_col, _ = tx_errors[0]
            self.table.setCurrentCell(first_row, first_col)
            self.table.scrollToItem(self.table.item(first_row, first_col))
            errors.extend(msg for _, _, msg in tx_errors[:8])
            if len(tx_errors) > 8:
                errors.append(f"... e mais {len(tx_errors) - 8} linha(s) com pendência.")

        if strict and not txs and not tx_errors:
            errors.append(
                "Não há lançamentos na tabela para gerar o OFX. Carregue um extrato PDF válido ou clique em '+ Lançamento'."
            )

        if strict and errors:
            return (None, errors)

        rec = self._records[self._active_record_idx] if (0 <= self._active_record_idx < len(self._records)) else None
        base_stmt: OFXStatement | None = rec["statement"] if rec else None
        opening_bal = rec["opening_balance"] if rec else (base_stmt.opening_balance if base_stmt else None)

        stmt = OFXStatement(
            bank_id=self.meta_bar.ed_bank_id.text().strip() or "000",
            bank_name=self.meta_bar.ed_bank_name.text().strip() or "Banco",
            branch_id=self.meta_bar.ed_branch.text().strip(),
            acct_id=self.meta_bar.ed_acct.text().strip() or "00000-0",
            acct_type=str(self.cmb_acct_type_value()),
            currency=self.meta_bar.cmb_currency.currentText().strip().upper() or "BRL",
            opening_balance=opening_bal,
            source_file=rec["path"] if rec else "",
            parser_id=base_stmt.parser_id if base_stmt else "manual",
            parser_label=base_stmt.parser_label if base_stmt else "Editado na Tela",
            transactions=txs,
        )
        self.meta_bar.apply_to_statement(stmt)

        if stmt.transactions:
            if stmt.dt_start is None:
                stmt.dt_start = min(tx.date for tx in stmt.transactions)
            if stmt.dt_end is None:
                stmt.dt_end = max(tx.date for tx in stmt.transactions)
            stmt.assign_unique_fitids(force=force_fitids)

        return (stmt, [])

    def cmb_acct_type_value(self) -> str:
        return str(self.meta_bar.cmb_acct_type.currentData() or "CHECKING")

    def _valid_batch_statements(self) -> list[tuple[str, OFXStatement]]:
        out: list[tuple[str, OFXStatement]] = []
        for idx, rec in enumerate(self._records):
            st = rec.get("statement")
            if idx == self._active_record_idx:
                cur_st, _ = self.build_statement_from_screen(strict=False)
                if cur_st is not None and cur_st.count > 0:
                    st = cur_st
            if st is not None and st.count > 0:
                out.append((rec["path"], st))
        return out

    def _update_batch_button(self) -> None:
        valid = self._valid_batch_statements()
        multi = len(self._records) >= 2
        self.btn_export_batch.setVisible(multi)
        self.btn_export_batch.setText(f"Baixar Lote ({len(valid)} OFX)...")
        self.btn_export_merged.setVisible(multi and len(valid) >= 2)
        if self._records:
            self.lbl_queue_badge.setText(f"{len(valid)}/{len(self._records)}")

    def export_merged_to_path(self, out_path: str) -> tuple[bool, str]:
        """Unifica todos os extratos válidos da fila em um único OFX consolidado e grava no destino."""
        self._save_active_edits_to_record()
        valid = self._valid_batch_statements()
        if len(valid) < 2:
            return (False, "Carregue ao menos 2 extratos PDF válidos para unificar em 1 único OFX.")
        merged = merge_ofx_statements([st for _, st in valid])
        target = out_path.strip()
        if not target.lower().endswith(".ofx"):
            target += ".ofx"
        saved = write_ofx_file(merged, target)
        return (True, saved)

    def _export_merged_ofx(self) -> None:
        self._save_active_edits_to_record()
        valid = self._valid_batch_statements()
        if len(valid) < 2:
            QMessageBox.warning(self, APP_NAME, "Carregue ao menos 2 extratos válidos para unificar em 1 OFX.")
            return
        merged = merge_ofx_statements([st for _, st in valid])
        dups_info = find_duplicate_transactions(merged.transactions)
        dup_idxs = dups_info["duplicate_indices"]
        if dup_idxs:
            resp = QMessageBox.question(
                self,
                APP_NAME,
                f"Foram encontrados {len(dup_idxs)} possível(is) lançamento(s) duplicado(s) entre os extratos unificados "
                f"(mesma data, valor e histórico).\n\nDeseja remover automaticamente as duplicatas mantendo a 1ª ocorrência?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if resp == QMessageBox.StandardButton.Yes:
                dup_set = set(dup_idxs)
                merged.transactions = [t for i, t in enumerate(merged.transactions) if i not in dup_set]
                merged.assign_unique_fitids(force=True)
        first_src = Path(valid[0][0])
        st = _find_ofx_settings(self)
        base_dir = Path(st.get_last_dir("ofx")) if (st and st.get_last_dir("ofx")) else first_src.parent
        default_name = str(
            base_dir
            / f"consolidado_{merged.bank_id}_{merged.effective_dt_start.strftime('%Y-%m')}_a_{merged.effective_dt_end.strftime('%Y-%m')}.ofx"
        )
        out_path, _ = QFileDialog.getSaveFileName(self, "Salvar OFX Consolidado (Unificado)", default_name, "Arquivo OFX (*.ofx)")
        if not out_path:
            return
        if st:
            st.remember_dir(out_path, "ofx")
        if not out_path.lower().endswith(".ofx"):
            out_path += ".ofx"
        try:
            saved = write_ofx_file(merged, out_path)
            QMessageBox.information(
                self,
                APP_NAME,
                f"OFX consolidado gerado com sucesso ({len(valid)} extratos unificados)!\n\n"
                f"• Período: {merged.effective_dt_start.strftime('%d/%m/%Y')} a {merged.effective_dt_end.strftime('%d/%m/%Y')}\n"
                f"• Total de lançamentos: {merged.count}\n"
                f"• Créditos: R$ {format_brl(merged.total_credits)}\n"
                f"• Débitos: R$ {format_brl(merged.total_debits)}\n"
                f"• Arquivo salvo em: {saved}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Erro ao Unificar OFX", str(exc))

    def export_current_to_path(self, out_path: str) -> tuple[bool, str]:
        """Valida os dados editados na tela e grava o arquivo OFX no caminho indicado."""
        stmt, errors = self.build_statement_from_screen(strict=True, force_fitids=False)
        if errors or stmt is None:
            err_text = "\n".join(f"• {e}" for e in errors)
            self.warning_banner.show_message(err_text, severity="error")
            return (False, err_text)

        target = out_path.strip()
        if not target.lower().endswith(".ofx"):
            target += ".ofx"

        saved = write_ofx_file(stmt, target)
        self.warning_banner.clear()
        return (True, saved)

    def _export_current_ofx(self) -> None:
        # 1) Valida TODOS os dados editados na tela antes mesmo de abrir o diálogo de salvar!
        stmt, errors = self.build_statement_from_screen(strict=True, force_fitids=False)
        if errors or stmt is None:
            err_text = "\n".join(f"• {e}" for e in errors)
            self.warning_banner.show_message(err_text, severity="error")
            QMessageBox.warning(
                self,
                f"Ajuste necessário — {APP_NAME}",
                "Corrija os campos abaixo antes de baixar o arquivo OFX:\n\n" + err_text,
            )
            return

        # 2) Sugere nome limpo e pasta gravável (lembrando última pasta OFX usada)
        st = _find_ofx_settings(self)
        if stmt.source_file:
            src = Path(stmt.source_file)
            default_out = str(src.with_suffix(".ofx"))
        else:
            last_dir = Path(st.get_last_dir("ofx")) if (st and st.get_last_dir("ofx")) else (Path.home() / "Documents")
            default_out = str(last_dir / f"extrato_{stmt.bank_id}_{stmt.effective_dt_start.strftime('%Y-%m')}.ofx")

        out_path, _ = QFileDialog.getSaveFileName(self, "Baixar Arquivo OFX", default_out, "Arquivo OFX (*.ofx)")
        if not out_path:
            return
        if st:
            st.remember_dir(out_path, "ofx")
        if not out_path.lower().endswith(".ofx"):
            out_path += ".ofx"

        try:
            saved = write_ofx_file(stmt, out_path)
            self.warning_banner.clear()
            QMessageBox.information(
                self,
                APP_NAME,
                f"Arquivo OFX gerado com os dados editados na tela!\n\n"
                f"• Banco / Conta: {stmt.bank_id} ({stmt.bank_name})  •  Ag {stmt.branch_id or '—'} / Cc {stmt.acct_id}\n"
                f"• Lançamentos: {stmt.count}\n"
                f"• Créditos: R$ {format_brl(stmt.total_credits)}\n"
                f"• Débitos: R$ {format_brl(stmt.total_debits)}\n"
                f"• Saldo Líquido: R$ {format_brl(stmt.net_amount)}\n"
                f"• Arquivo salvo em: {saved}",
            )
        except Exception as exc:
            self.warning_banner.show_message(f"Erro ao gravar arquivo OFX: {exc}", severity="error")
            QMessageBox.critical(self, "Erro ao Baixar OFX", f"Não foi possível salvar o arquivo OFX:\n\n{exc}")

    def _export_batch_ofx(self) -> None:
        self._save_active_edits_to_record()
        valid = self._valid_batch_statements()
        if not valid:
            QMessageBox.warning(
                self,
                APP_NAME,
                "Nenhum arquivo da fila possui lançamentos válidos para exportar em lote.",
            )
            return
        out_dir = QFileDialog.getExistingDirectory(self, "Escolher Pasta para Salvar Todos os OFXs")
        if not out_dir:
            return
        saved_files: list[str] = []
        errors: list[str] = []
        for src_path, stmt in valid:
            st_copy = deepcopy(stmt)
            target = Path(out_dir) / f"{Path(src_path).stem}.ofx"
            try:
                write_ofx_file(st_copy, str(target))
                rec_ok, _ = st_copy.balance_reconciliation()
                selo = " • ✔ saldo conferido" if rec_ok is True else (" • ⚠ divergência no saldo" if rec_ok is False else "")
                saved_files.append(f"• {target.name} ({st_copy.count} lanç.{selo})")
            except Exception as exc:
                errors.append(f"• {Path(src_path).name}: {exc}")

        skipped = len(self._records) - len(valid)
        msg = f"Download em lote concluído!\n\nArquivos OFX salvos ({len(saved_files)}):\n" + "\n".join(saved_files)
        if skipped > 0:
            msg += f"\n\nArquivos ignorados (sem lançamentos ou erro): {skipped}"
        if errors:
            msg += "\n\nErros ao gravar:\n" + "\n".join(errors)
        QMessageBox.information(self, APP_NAME, msg)

    def _open_memo_rules_dialog(self) -> None:
        st = _find_ofx_settings(self)
        cur_rules = list(st.ofx_memo_rules) if st else []
        dlg = _MemoRulesDialog(cur_rules, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            new_rules = dlg.get_rules()
            if st is not None:
                st.ofx_memo_rules = new_rules
                st.save()
            changed = self.table.apply_replacement_rules(new_rules)
            self.warning_banner.show_message(
                f"Regras De → Para aplicadas ({changed} lançamento(s) atualizado(s)).",
                severity="warning" if changed == 0 else "info",
            )

    def _check_and_remove_duplicates(self) -> None:
        dups = self.table.highlight_duplicates()
        if not dups:
            QMessageBox.information(self, APP_NAME, "Nenhum lançamento duplicado foi encontrado na tabela atual.")
            return
        resp = QMessageBox.question(
            self,
            APP_NAME,
            f"Foram destacados {len(dups)} possível(is) lançamento(s) duplicado(s) (mesma data, valor e histórico).\n\n"
            f"Deseja remover as duplicatas mantendo apenas a 1ª ocorrência de cada lançamento?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if resp == QMessageBox.StandardButton.Yes:
            removed = self.table.remove_duplicate_rows()
            self.warning_banner.show_message(f"{removed} lançamento(s) duplicado(s) removido(s).", severity="info")

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        is_dark = theme_name == "dark"
        accent = "#60A5FA" if is_dark else "#EA580C"
        self.drop_zone.refresh_theme(theme_name)
        self.warning_banner.refresh_theme(theme_name)
        self.meta_bar.refresh_theme(theme_name)
        self.kpi_bar.refresh_theme(theme_name)
        self.table.refresh_theme(theme_name)
        self.btn_pw_eye.setIcon(get_icon("eye", get_icon_color(theme_name), 15))
        self.btn_export_primary.setIcon(get_icon("save", "#FFFFFF", 16))
        self._set_upload_expanded(self._upload_expanded)
        self.lbl_queue_badge.setStyleSheet(f"color: {accent}; background: transparent;")


# ==============================================================================
# Sub-aba 2: PDF para Excel / CSV
# ==============================================================================


class _PdfToExcelCsvTab(QWidget):
    """Converte um ou múltiplos extratos PDF diretamente em Excel (.xlsx) ou CSV (.csv)."""

    def __init__(self, theme_name: str = "light", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme_name
        self._loaded_paths: list[str] = []
        self._records: list[dict[str, Any]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        self.drop_zone = _OFXDropZone(
            title="Arraste extratos bancários em PDF aqui para converter em Excel / CSV",
            subtitle="Suporta múltiplos arquivos (lote) • Exportação em .xlsx formatado ou .csv brasileiro (';')",
            extensions=(".pdf",),
            dialog_filter="Extratos em PDF (*.pdf)",
            multi=True,
            theme_name=theme_name,
        )
        self.drop_zone.files_dropped.connect(self._on_files_added)
        root.addWidget(self.drop_zone)

        ctrl_bar = QHBoxLayout()
        ctrl_bar.setSpacing(6)
        ctrl_bar.addWidget(QLabel("Banco:"))
        self.bank_combo = QComboBox()
        self.bank_combo.setMinimumWidth(160)
        self.bank_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.bank_combo.setMinimumContentsLength(14)
        self.bank_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for pid, label in DEFAULT_BANK_REGISTRY.list_parsers():
            self.bank_combo.addItem(label, pid)
        self.pw_edit = QLineEdit()
        self.pw_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw_edit.setPlaceholderText("Senha PDF (opcional)")
        self.pw_edit.setFixedWidth(145)
        self.btn_process = QPushButton("Processar")
        self.btn_process.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_process.clicked.connect(self.reprocess_all)
        self.btn_clear = QPushButton("Limpar")
        self.btn_clear.clicked.connect(self.clear_all)

        self.btn_export_batch_xlsx = QPushButton("Baixar Lote (.xlsx)...")
        self.btn_export_batch_xlsx.setVisible(False)
        self.btn_export_batch_xlsx.clicked.connect(lambda: self._export_batch("xlsx"))

        self.btn_export_csv = QPushButton("Baixar CSV...")
        self.btn_export_csv.clicked.connect(self._export_current_csv)

        self.btn_export_xlsx = QPushButton("Baixar Excel (.xlsx)")
        self.btn_export_xlsx.setProperty("class", "PrimaryBtn")
        self.btn_export_xlsx.clicked.connect(self._export_current_excel)

        ctrl_bar.addWidget(self.bank_combo, 1)
        ctrl_bar.addWidget(self.pw_edit)
        ctrl_bar.addWidget(self.btn_process)
        ctrl_bar.addWidget(self.btn_clear)
        ctrl_bar.addStretch(1)
        ctrl_bar.addWidget(self.btn_export_batch_xlsx)
        ctrl_bar.addWidget(self.btn_export_csv)
        ctrl_bar.addWidget(self.btn_export_xlsx)
        root.addLayout(ctrl_bar)

        self.file_combo = QComboBox()
        self.file_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.file_combo.setMinimumContentsLength(16)
        self.file_combo.currentIndexChanged.connect(self._display_record)
        self.file_combo.setVisible(False)
        root.addWidget(self.file_combo)

        self.warning_banner = _WarningBanner(theme_name)
        root.addWidget(self.warning_banner)

        self.kpi_bar = _SummaryKpiBar(theme_name)
        root.addWidget(self.kpi_bar)

        self.table = _TransactionPreviewTable(theme_name)
        root.addWidget(self.table, 1)

        self.refresh_theme(theme_name)

    def _on_files_added(self, paths: list[str]) -> None:
        for p in paths:
            if p not in self._loaded_paths:
                self._loaded_paths.append(p)
        self.reprocess_all()

    def clear_all(self) -> None:
        self._loaded_paths.clear()
        self._records.clear()
        self.file_combo.blockSignals(True)
        self.file_combo.clear()
        self.file_combo.blockSignals(False)
        self.file_combo.setVisible(False)
        self.drop_zone.setVisible(True)
        self.warning_banner.clear()
        self.kpi_bar.update_from_statement(None)
        self.table.populate(None)
        self.btn_export_batch_xlsx.setVisible(False)

    def reprocess_all(self) -> None:
        if not self._loaded_paths:
            return
        parser_id = str(self.bank_combo.currentData() or "auto")
        password = self.pw_edit.text()
        self._records.clear()
        self.file_combo.blockSignals(True)
        self.file_combo.clear()
        for fp in self._loaded_paths:
            name = Path(fp).name
            try:
                stmt = DEFAULT_BANK_REGISTRY.parse_pdf(fp, parser_id=parser_id, password=password)
                lbl = f"✔  {name}  —  {stmt.count} lanç. ({stmt.parser_label})" if stmt.count else f"⚠  {name}  —  0 lançamentos"
                self._records.append({"path": fp, "statement": stmt, "error": ""})
            except Exception as exc:
                lbl = f"✖  {name}  —  {str(exc).splitlines()[0]}"
                self._records.append({"path": fp, "statement": None, "error": str(exc)})
            self.file_combo.addItem(lbl)
        self.file_combo.blockSignals(False)
        self.file_combo.setVisible(bool(self._records))
        if self._records:
            self.file_combo.setCurrentIndex(0)
            self._display_record(0)
        valid_n = sum(1 for r in self._records if r["statement"] and r["statement"].count > 0)
        self.btn_export_batch_xlsx.setVisible(len(self._records) >= 2)
        self.btn_export_batch_xlsx.setText(f"Baixar Lote ({valid_n} Excel)...")

    def _display_record(self, idx: int) -> None:
        if not (0 <= idx < len(self._records)):
            return
        rec = self._records[idx]
        stmt: OFXStatement | None = rec["statement"]
        if rec["error"]:
            self.warning_banner.show_message(rec["error"], severity="error")
        elif stmt and stmt.warnings:
            self.warning_banner.show_message("\n".join(stmt.warnings), severity="warning")
        else:
            self.warning_banner.clear()
        self.kpi_bar.update_from_statement(stmt)
        self.table.populate(stmt)

    def _current_statement(self) -> OFXStatement | None:
        idx = self.file_combo.currentIndex()
        if 0 <= idx < len(self._records):
            st = self._records[idx]["statement"]
            if st is not None and st.count > 0:
                return st
        return None

    def _export_current_excel(self) -> None:
        st = self._current_statement()
        if st is None:
            QMessageBox.warning(self, APP_NAME, "Carregue um PDF com lançamentos válidos antes de exportar para Excel.")
            return
        src = Path(st.source_file) if st.source_file else Path("extrato.pdf")
        out_path, _ = QFileDialog.getSaveFileName(self, "Salvar Planilha Excel", str(src.with_suffix(".xlsx")), "Excel (*.xlsx)")
        if not out_path:
            return
        if not out_path.lower().endswith(".xlsx"):
            out_path += ".xlsx"
        try:
            saved = export_statement_to_excel(st, out_path)
            QMessageBox.information(self, APP_NAME, f"Planilha Excel exportada com sucesso!\n\n{saved}")
        except Exception as exc:
            QMessageBox.critical(self, "Erro ao Exportar Excel", str(exc))

    def _export_current_csv(self) -> None:
        st = self._current_statement()
        if st is None:
            QMessageBox.warning(self, APP_NAME, "Carregue um PDF com lançamentos válidos antes de exportar para CSV.")
            return
        src = Path(st.source_file) if st.source_file else Path("extrato.pdf")
        out_path, _ = QFileDialog.getSaveFileName(self, "Salvar CSV", str(src.with_suffix(".csv")), "CSV (*.csv)")
        if not out_path:
            return
        if not out_path.lower().endswith(".csv"):
            out_path += ".csv"
        try:
            saved = export_statement_to_csv(st, out_path)
            QMessageBox.information(self, APP_NAME, f"Arquivo CSV exportado com sucesso!\n\n{saved}")
        except Exception as exc:
            QMessageBox.critical(self, "Erro ao Exportar CSV", str(exc))

    def _export_batch(self, fmt: str) -> None:
        valid = [(r["path"], r["statement"]) for r in self._records if r["statement"] and r["statement"].count > 0]
        if not valid:
            QMessageBox.warning(self, APP_NAME, "Nenhum PDF com lançamentos válidos para exportar em lote.")
            return
        out_dir = QFileDialog.getExistingDirectory(self, "Escolher Pasta de Destino")
        if not out_dir:
            return
        saved_names: list[str] = []
        for fp, st in valid:
            target = Path(out_dir) / f"{Path(fp).stem}.{fmt}"
            export_statement_to_excel(st, str(target))
            saved_names.append(f"• {target.name} ({st.count} lanç.)")
        QMessageBox.information(self, APP_NAME, f"Exportação em lote concluída:\n\n" + "\n".join(saved_names))

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        self.drop_zone.refresh_theme(theme_name)
        self.warning_banner.refresh_theme(theme_name)
        self.kpi_bar.refresh_theme(theme_name)
        self.table.refresh_theme(theme_name)


# ==============================================================================
# Sub-aba 3: Excel / CSV para OFX
# ==============================================================================


class _TabularToOfxTab(QWidget):
    """Importa planilhas Excel (.xlsx) ou CSV (.csv) com mapeamento visual de colunas para OFX."""

    send_to_editor = Signal(object)

    def __init__(self, theme_name: str = "light", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme_name
        self._source_path: str = ""
        self._statement: OFXStatement | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        self.drop_zone = _OFXDropZone(
            title="Arraste uma planilha Excel (.xlsx) ou CSV (.csv) para gerar OFX",
            subtitle="Mapeamento automático de colunas (Data, Descrição, Valor único ou Crédito/Débito separados)",
            extensions=(".xlsx", ".xlsm", ".csv", ".txt"),
            dialog_filter="Planilhas Excel e CSV (*.xlsx *.xlsm *.csv *.txt)",
            multi=False,
            theme_name=theme_name,
        )
        self.drop_zone.files_dropped.connect(self._on_file_selected)
        root.addWidget(self.drop_zone)

        self.map_card = QFrame()
        m_lay = QGridLayout(self.map_card)
        m_lay.setContentsMargins(10, 8, 10, 8)
        m_lay.setHorizontalSpacing(8)
        m_lay.setVerticalSpacing(6)

        self.lbl_file_info = QLabel("Nenhuma planilha carregada.")
        self.lbl_file_info.setFont(QFont("Segoe UI", 8.6, QFont.Weight.DemiBold))
        m_lay.addWidget(self.lbl_file_info, 0, 0, 1, 6)

        self.cmb_date = QComboBox()
        self.cmb_memo = QComboBox()
        self.cmb_val_mode = QComboBox()
        self.cmb_val_mode.addItems(["Valor único (com sinal +/-)", "Crédito e Débito separados"])
        self.cmb_val_mode.currentIndexChanged.connect(self._toggle_value_mode)

        self.cmb_amount = QComboBox()
        self.cmb_credit = QComboBox()
        self.cmb_debit = QComboBox()
        self.cmb_type = QComboBox()

        self.btn_apply_map = QPushButton("Aplicar Mapeamento")
        self.btn_apply_map.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_apply_map.clicked.connect(self._run_import)

        self._map_labels: list[QLabel] = []

        def _mlbl(txt: str) -> QLabel:
            l = QLabel(txt)
            l.setFont(QFont("Segoe UI", 8.3, QFont.Weight.DemiBold))
            self._map_labels.append(l)
            return l

        m_lay.addWidget(_mlbl("Data:"), 1, 0)
        m_lay.addWidget(self.cmb_date, 1, 1)
        m_lay.addWidget(_mlbl("Descrição:"), 1, 2)
        m_lay.addWidget(self.cmb_memo, 1, 3)
        m_lay.addWidget(_mlbl("Modo:"), 1, 4)
        m_lay.addWidget(self.cmb_val_mode, 1, 5)

        self.lbl_col_amount = _mlbl("Valor:")
        self.lbl_col_credit = _mlbl("Crédito:")
        self.lbl_col_debit = _mlbl("Débito:")
        self.lbl_col_type = _mlbl("Tipo C/D:")

        m_lay.addWidget(self.lbl_col_amount, 2, 0)
        m_lay.addWidget(self.cmb_amount, 2, 1)
        m_lay.addWidget(self.lbl_col_credit, 2, 0)
        m_lay.addWidget(self.cmb_credit, 2, 1)
        m_lay.addWidget(self.lbl_col_debit, 2, 2)
        m_lay.addWidget(self.cmb_debit, 2, 3)
        m_lay.addWidget(self.lbl_col_type, 2, 2)
        m_lay.addWidget(self.cmb_type, 2, 3)
        m_lay.addWidget(self.btn_apply_map, 2, 5)

        self.map_card.setVisible(False)
        root.addWidget(self.map_card)

        self.warning_banner = _WarningBanner(theme_name)
        root.addWidget(self.warning_banner)

        self.meta_bar = _AccountMetaBar(theme_name)
        root.addWidget(self.meta_bar)

        act_bar = QHBoxLayout()
        self.kpi_bar = _SummaryKpiBar(theme_name)
        act_bar.addWidget(self.kpi_bar, 1)

        self.btn_send_edit = QPushButton("Editar Lançamentos")
        self.btn_send_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_send_edit.clicked.connect(self._emit_send_to_editor)

        self.btn_export_ofx = QPushButton("Baixar OFX")
        self.btn_export_ofx.setProperty("class", "PrimaryBtn")
        self.btn_export_ofx.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export_ofx.clicked.connect(self._export_ofx)

        act_bar.addWidget(self.btn_send_edit)
        act_bar.addWidget(self.btn_export_ofx)
        root.addLayout(act_bar)

        self.table = _TransactionPreviewTable(theme_name)
        root.addWidget(self.table, 1)

        self._toggle_value_mode()
        self.refresh_theme(theme_name)

    def _toggle_value_mode(self) -> None:
        split_mode = self.cmb_val_mode.currentIndex() == 1
        self.lbl_col_amount.setVisible(not split_mode)
        self.cmb_amount.setVisible(not split_mode)
        self.lbl_col_type.setVisible(not split_mode)
        self.cmb_type.setVisible(not split_mode)
        self.lbl_col_credit.setVisible(split_mode)
        self.cmb_credit.setVisible(split_mode)
        self.lbl_col_debit.setVisible(split_mode)
        self.cmb_debit.setVisible(split_mode)

    def _on_file_selected(self, paths: list[str]) -> None:
        if not paths:
            return
        fp = paths[0]
        self._source_path = fp
        try:
            prev = read_tabular_preview(fp)
        except Exception as exc:
            self.warning_banner.show_message(f"Não foi possível ler a planilha: {exc}", severity="error")
            return

        headers: list[str] = prev["headers"]
        sug: dict[str, int] = prev["suggested"]
        if not headers:
            self.warning_banner.show_message("A planilha selecionada está vazia.", severity="warning")
            return

        self.lbl_file_info.setText(f"Planilha: {Path(fp).name}  •  {prev['total_rows']} linha(s)")
        for cmb in (self.cmb_date, self.cmb_memo, self.cmb_amount, self.cmb_credit, self.cmb_debit):
            cmb.clear()
            for i, h in enumerate(headers):
                cmb.addItem(f"{i + 1}. {h}", i)

        self.cmb_type.clear()
        self.cmb_type.addItem("(Automático pelo sinal +/-)", -1)
        for i, h in enumerate(headers):
            self.cmb_type.addItem(f"{i + 1}. {h}", i)

        if sug["date"] >= 0:
            self.cmb_date.setCurrentIndex(sug["date"])
        if sug["memo"] >= 0:
            self.cmb_memo.setCurrentIndex(sug["memo"])
        if sug["amount"] >= 0:
            self.cmb_val_mode.setCurrentIndex(0)
            self.cmb_amount.setCurrentIndex(sug["amount"])
        elif sug["credit"] >= 0 and sug["debit"] >= 0:
            self.cmb_val_mode.setCurrentIndex(1)
            self.cmb_credit.setCurrentIndex(sug["credit"])
            self.cmb_debit.setCurrentIndex(sug["debit"])
        if sug["type"] >= 0:
            self.cmb_type.setCurrentIndex(sug["type"] + 1)

        self._toggle_value_mode()
        self.map_card.setVisible(True)
        self._run_import()

    def _run_import(self) -> None:
        if not self._source_path:
            return
        split_mode = self.cmb_val_mode.currentIndex() == 1
        col_date = int(self.cmb_date.currentData() if self.cmb_date.currentData() is not None else 0)
        col_memo = int(self.cmb_memo.currentData() if self.cmb_memo.currentData() is not None else 1)
        col_amount = None if split_mode else int(self.cmb_amount.currentData() if self.cmb_amount.currentData() is not None else 2)
        col_credit = int(self.cmb_credit.currentData()) if split_mode and self.cmb_credit.currentData() is not None else None
        col_debit = int(self.cmb_debit.currentData()) if split_mode and self.cmb_debit.currentData() is not None else None
        col_type = None if split_mode else int(self.cmb_type.currentData() if self.cmb_type.currentData() is not None else -1)

        try:
            stmt = import_statement_from_tabular(
                self._source_path,
                col_date=col_date,
                col_memo=col_memo,
                col_amount=col_amount,
                col_credit=col_credit,
                col_debit=col_debit,
                col_type=col_type if (col_type is not None and col_type >= 0) else None,
                bank_id=self.meta_bar.ed_bank_id.text().strip() or "000",
                bank_name=self.meta_bar.ed_bank_name.text().strip() or "Planilha Importada",
                branch_id=self.meta_bar.ed_branch.text().strip(),
                acct_id=self.meta_bar.ed_acct.text().strip() or "00000-0",
            )
        except Exception as exc:
            self.warning_banner.show_message(f"Erro ao converter planilha: {exc}", severity="error")
            self._statement = None
            self.kpi_bar.update_from_statement(None)
            self.table.populate(None)
            return

        self._statement = stmt
        if stmt.warnings:
            self.warning_banner.show_message("\n".join(stmt.warnings), severity="warning")
        else:
            self.warning_banner.clear()
        self.meta_bar.load_from_statement(stmt)
        self.kpi_bar.update_from_statement(stmt)
        self.table.populate(stmt)

    def _prepared_statement(self) -> OFXStatement | None:
        if self._statement is None or self._statement.count == 0:
            return None
        st = deepcopy(self._statement)
        self.meta_bar.apply_to_statement(st)
        st.assign_unique_fitids(force=False)
        return st

    def _emit_send_to_editor(self) -> None:
        st = self._prepared_statement()
        if st is None:
            QMessageBox.warning(self, APP_NAME, "Importe uma planilha com lançamentos válidos primeiro.")
            return
        self.send_to_editor.emit(st)

    def _export_ofx(self) -> None:
        errs = self.meta_bar.validate()
        st = self._prepared_statement()
        if st is None:
            errs.insert(0, "Importe uma planilha Excel/CSV com lançamentos válidos antes de baixar o OFX.")
        if errs:
            msg = "\n".join(f"• {e}" for e in errs)
            self.warning_banner.show_message(msg, severity="error")
            QMessageBox.warning(self, APP_NAME, "Corrija antes de baixar o OFX:\n\n" + msg)
            return
        default_out = str(Path(self._source_path).with_suffix(".ofx")) if self._source_path else "planilha.ofx"
        out_path, _ = QFileDialog.getSaveFileName(self, "Baixar Arquivo OFX", default_out, "Arquivo OFX (*.ofx)")
        if not out_path:
            return
        if not out_path.lower().endswith(".ofx"):
            out_path += ".ofx"
        try:
            saved = write_ofx_file(st, out_path)
            QMessageBox.information(self, APP_NAME, f"Arquivo OFX gerado com sucesso ({st.count} lançamentos)!\n\n{saved}")
        except Exception as exc:
            QMessageBox.critical(self, "Erro ao Salvar OFX", str(exc))

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        is_dark = theme_name == "dark"
        bg = "#131C2E" if is_dark else "#FFFFFF"
        bdr = "#1E293B" if is_dark else "#F1E5DC"
        lbl_col = "#94A3B8" if is_dark else "#57534E"
        accent = "#60A5FA" if is_dark else "#EA580C"

        self.drop_zone.refresh_theme(theme_name)
        self.warning_banner.refresh_theme(theme_name)
        self.meta_bar.refresh_theme(theme_name)
        self.kpi_bar.refresh_theme(theme_name)
        self.table.refresh_theme(theme_name)
        self.map_card.setStyleSheet(f"QFrame {{ background-color: {bg}; border: 1px solid {bdr}; border-radius: 9px; }}")
        self.lbl_file_info.setStyleSheet(f"color: {accent}; background: transparent; border: none;")
        for l in self._map_labels:
            l.setStyleSheet(f"color: {lbl_col}; background: transparent; border: none;")


# ==============================================================================
# Sub-aba 4: OFX para Excel / CSV
# ==============================================================================


class _OfxToExcelTab(QWidget):
    """Converte um ou múltiplos arquivos .ofx em planilhas Excel (.xlsx) ou CSV (.csv)."""

    send_to_editor = Signal(object)

    def __init__(self, theme_name: str = "light", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme_name
        self._records: list[dict[str, Any]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        self.drop_zone = _OFXDropZone(
            title="Arraste arquivos OFX aqui para converter em Excel (.xlsx) ou CSV",
            subtitle="Compatível com OFX 1.x (SGML) e OFX 2.x (XML) • Suporta conversão em lote",
            extensions=(".ofx", ".qfx"),
            dialog_filter="Arquivos OFX (*.ofx *.qfx)",
            multi=True,
            theme_name=theme_name,
        )
        self.drop_zone.files_dropped.connect(self._on_files_added)
        root.addWidget(self.drop_zone)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.file_combo = QComboBox()
        self.file_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.file_combo.setMinimumContentsLength(16)
        self.file_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.file_combo.currentIndexChanged.connect(self._display_record)
        self.file_combo.setVisible(False)
        self.btn_clear = QPushButton("Limpar")
        self.btn_clear.clicked.connect(self.clear_all)
        self.btn_send_edit = QPushButton("Editar OFX")
        self.btn_send_edit.clicked.connect(self._emit_send_to_editor)
        self.btn_batch_xlsx = QPushButton("Baixar Lote (.xlsx)...")
        self.btn_batch_xlsx.setVisible(False)
        self.btn_batch_xlsx.clicked.connect(self._export_batch_excel)
        self.btn_csv = QPushButton("Baixar CSV...")
        self.btn_csv.clicked.connect(self._export_current_csv)
        self.btn_xlsx = QPushButton("Baixar Excel (.xlsx)")
        self.btn_xlsx.setProperty("class", "PrimaryBtn")
        self.btn_xlsx.clicked.connect(self._export_current_excel)

        bar.addWidget(self.file_combo, 1)
        bar.addWidget(self.btn_clear)
        bar.addStretch(1)
        bar.addWidget(self.btn_send_edit)
        bar.addWidget(self.btn_batch_xlsx)
        bar.addWidget(self.btn_csv)
        bar.addWidget(self.btn_xlsx)
        root.addLayout(bar)

        self.warning_banner = _WarningBanner(theme_name)
        root.addWidget(self.warning_banner)

        self.kpi_bar = _SummaryKpiBar(theme_name)
        root.addWidget(self.kpi_bar)

        self.table = _TransactionPreviewTable(theme_name)
        root.addWidget(self.table, 1)

        self.refresh_theme(theme_name)

    def clear_all(self) -> None:
        self._records.clear()
        self.file_combo.blockSignals(True)
        self.file_combo.clear()
        self.file_combo.blockSignals(False)
        self.file_combo.setVisible(False)
        self.warning_banner.clear()
        self.kpi_bar.update_from_statement(None)
        self.table.populate(None)
        self.btn_batch_xlsx.setVisible(False)

    def _on_files_added(self, paths: list[str]) -> None:
        existing = {r["path"] for r in self._records}
        self.file_combo.blockSignals(True)
        for fp in paths:
            if fp in existing:
                continue
            name = Path(fp).name
            try:
                stmt = parse_ofx_file(fp)
                label = f"✔  {name}  —  {stmt.count} lanç. (Banco {stmt.bank_id})"
                self._records.append({"path": fp, "statement": stmt, "error": ""})
            except Exception as exc:
                label = f"✖  {name}  —  Erro ao ler OFX"
                self._records.append({"path": fp, "statement": None, "error": str(exc)})
            self.file_combo.addItem(label)
        self.file_combo.blockSignals(False)
        self.file_combo.setVisible(bool(self._records))
        if self._records:
            self.file_combo.setCurrentIndex(len(self._records) - 1)
            self._display_record(self.file_combo.currentIndex())
        valid_n = sum(1 for r in self._records if r["statement"] and r["statement"].count > 0)
        self.btn_batch_xlsx.setVisible(len(self._records) >= 2)
        self.btn_batch_xlsx.setText(f"Baixar Lote ({valid_n} Excel)...")

    def _display_record(self, idx: int) -> None:
        if not (0 <= idx < len(self._records)):
            return
        rec = self._records[idx]
        stmt: OFXStatement | None = rec["statement"]
        if rec["error"]:
            self.warning_banner.show_message(rec["error"], severity="error")
        elif stmt is not None and stmt.warnings:
            self.warning_banner.show_message("\n".join(stmt.warnings), severity="warning")
        else:
            self.warning_banner.clear()
        self.kpi_bar.update_from_statement(stmt)
        self.table.populate(stmt)

    def _current_statement(self) -> OFXStatement | None:
        idx = self.file_combo.currentIndex()
        if 0 <= idx < len(self._records):
            st = self._records[idx]["statement"]
            if st is not None and st.count > 0:
                return st
        return None

    def _emit_send_to_editor(self) -> None:
        st = self._current_statement()
        if st is None:
            QMessageBox.warning(self, APP_NAME, "Selecione um arquivo OFX válido primeiro.")
            return
        self.send_to_editor.emit(deepcopy(st))

    def _export_current_excel(self) -> None:
        st = self._current_statement()
        if st is None:
            QMessageBox.warning(self, APP_NAME, "Carregue um arquivo OFX válido antes de exportar.")
            return
        src = Path(st.source_file) if st.source_file else Path("extrato.ofx")
        out_path, _ = QFileDialog.getSaveFileName(self, "Salvar Planilha Excel", str(src.with_suffix(".xlsx")), "Excel (*.xlsx)")
        if not out_path:
            return
        if not out_path.lower().endswith(".xlsx"):
            out_path += ".xlsx"
        try:
            saved = export_statement_to_excel(st, out_path)
            QMessageBox.information(self, APP_NAME, f"Planilha Excel exportada com sucesso!\n\n{saved}")
        except Exception as exc:
            QMessageBox.critical(self, "Erro ao Exportar Excel", str(exc))

    def _export_current_csv(self) -> None:
        st = self._current_statement()
        if st is None:
            QMessageBox.warning(self, APP_NAME, "Carregue um arquivo OFX válido antes de exportar.")
            return
        src = Path(st.source_file) if st.source_file else Path("extrato.ofx")
        out_path, _ = QFileDialog.getSaveFileName(self, "Salvar CSV", str(src.with_suffix(".csv")), "CSV (*.csv)")
        if not out_path:
            return
        if not out_path.lower().endswith(".csv"):
            out_path += ".csv"
        try:
            saved = export_statement_to_csv(st, out_path)
            QMessageBox.information(self, APP_NAME, f"Arquivo CSV exportado com sucesso!\n\n{saved}")
        except Exception as exc:
            QMessageBox.critical(self, "Erro ao Exportar CSV", str(exc))

    def _export_batch_excel(self) -> None:
        valid = [(r["path"], r["statement"]) for r in self._records if r["statement"] and r["statement"].count > 0]
        if not valid:
            return
        out_dir = QFileDialog.getExistingDirectory(self, "Escolher Pasta de Destino")
        if not out_dir:
            return
        saved_names: list[str] = []
        for fp, st in valid:
            target = Path(out_dir) / f"{Path(fp).stem}.xlsx"
            export_statement_to_excel(st, str(target))
            saved_names.append(f"• {target.name} ({st.count} lanç.)")
        QMessageBox.information(self, APP_NAME, f"Exportação em lote concluída:\n\n" + "\n".join(saved_names))

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        self.drop_zone.refresh_theme(theme_name)
        self.warning_banner.refresh_theme(theme_name)
        self.kpi_bar.refresh_theme(theme_name)
        self.table.refresh_theme(theme_name)


# ==============================================================================
# Sub-aba 5: Editar OFX (Reutiliza o mesmo cabeçalho completo + tabela 100% editável)
# ==============================================================================


class _EditOfxTab(QWidget):
    """Editor completo de arquivos OFX existentes ou criados manualmente."""

    def __init__(self, theme_name: str = "light", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme_name
        self._source_path: str = ""
        self._base_opening_balance: Decimal | None = None
        self._loading: bool = False

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self.drop_zone = _OFXDropZone(
            title="Arraste um arquivo OFX para editar datas, valores e descrições",
            subtitle="Permite ajustar cabeçalho da conta, lançamentos, tipo C/D e FITIDs antes de salvar",
            extensions=(".ofx", ".qfx"),
            dialog_filter="Arquivos OFX (*.ofx *.qfx)",
            multi=False,
            theme_name=theme_name,
        )
        self.drop_zone.files_dropped.connect(self._on_file_dropped)
        top_row.addWidget(self.drop_zone, 1)

        self.btn_new_empty = QPushButton("Novo Extrato\nVazio")
        self.btn_new_empty.setMinimumHeight(64)
        self.btn_new_empty.setMinimumWidth(110)
        self.btn_new_empty.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_new_empty.clicked.connect(self.create_empty_statement)
        top_row.addWidget(self.btn_new_empty)
        root.addLayout(top_row)

        self.warning_banner = _WarningBanner(theme_name)
        root.addWidget(self.warning_banner)

        self.meta_bar = _AccountMetaBar(theme_name)
        self.meta_bar.changed.connect(self._recalculate_kpis)
        root.addWidget(self.meta_bar)

        self.kpi_bar = _SummaryKpiBar(theme_name)
        root.addWidget(self.kpi_bar)

        tb = QHBoxLayout()
        tb.setSpacing(6)

        self.btn_add_row = QPushButton("+ Lançamento")
        self.btn_add_row.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add_row.clicked.connect(self.add_blank_row)

        self.btn_del_rows = QPushButton("Excluir Sel.")
        self.btn_del_rows.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_del_rows.clicked.connect(self.delete_selected_rows)

        self.btn_invert = QPushButton("Inverter C/D")
        self.btn_invert.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_invert.clicked.connect(self.invert_selected_signs)

        self.btn_regen_fitid = QPushButton("Regenerar FITIDs")
        self.btn_regen_fitid.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_regen_fitid.clicked.connect(self.regenerate_fitids)

        self.btn_clean_memo = QPushButton("Padronizar MEMO ▾")
        self.btn_clean_memo.setCursor(Qt.CursorShape.PointingHandCursor)
        ed_memo_menu = QMenu(self)
        ed_memo_menu.addAction("Limpar caracteres inválidos (OFX SGML)", self.sanitize_all_memos)
        ed_memo_menu.addAction(
            "MAIÚSCULAS sem acentos (padrão Domínio)",
            lambda: self.table.standardize_all_memos(uppercase=True, strip_accents=True, remove_redundant_prefixes=False),
        )
        ed_memo_menu.addAction(
            "MAIÚSCULAS + remover prefixos repetitivos (PIX/PAGTO)",
            lambda: self.table.standardize_all_memos(uppercase=True, strip_accents=True, remove_redundant_prefixes=True),
        )
        ed_memo_menu.addSeparator()
        ed_memo_menu.addAction("Regras De → Para...", self._open_memo_rules_dialog)
        self.btn_clean_memo.setMenu(ed_memo_menu)

        self.btn_dups = QPushButton("Duplicidades")
        self.btn_dups.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_dups.clicked.connect(self._check_and_remove_duplicates)

        self.ed_filter = QLineEdit()
        self.ed_filter.setPlaceholderText("Filtrar lançamentos...")
        self.ed_filter.setClearButtonEnabled(True)
        self.ed_filter.setMinimumWidth(145)
        self.ed_filter.setMaximumWidth(210)
        self.ed_filter.textChanged.connect(self._on_filter_changed)

        self.btn_save_ofx = QPushButton("  Salvar OFX")
        self.btn_save_ofx.setProperty("class", "PrimaryBtn")
        self.btn_save_ofx.setMinimumHeight(32)
        self.btn_save_ofx.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save_ofx.clicked.connect(self._save_ofx_dialog)

        for b in (self.btn_add_row, self.btn_del_rows, self.btn_invert, self.btn_regen_fitid, self.btn_clean_memo, self.btn_dups):
            tb.addWidget(b)
        tb.addWidget(self.ed_filter)
        tb.addStretch(1)
        tb.addWidget(self.btn_save_ofx)
        root.addLayout(tb)

        self.table = _EditableOfxTable(theme_name)
        self.table.data_changed.connect(self._recalculate_kpis)
        self.table.validation_warning.connect(
            lambda m: self.warning_banner.show_message(m, severity="warning") if m else self.warning_banner.clear()
        )
        root.addWidget(self.table, 1)

        self.refresh_theme(theme_name)

    def _on_file_dropped(self, paths: list[str]) -> None:
        if paths:
            self.open_ofx_path(paths[0])

    def open_ofx_path(self, ofx_path: str) -> None:
        try:
            stmt = parse_ofx_file(ofx_path)
        except Exception as exc:
            self.warning_banner.show_message(f"Não foi possível abrir o arquivo OFX: {exc}", severity="error")
            return
        self.load_statement(stmt)

    def create_empty_statement(self) -> None:
        stmt = OFXStatement(
            bank_id="000",
            bank_name="Extrato Manual",
            branch_id="0001",
            acct_id="00000-0",
            transactions=[
                OFXTransaction(
                    date=dt.date.today(),
                    amount=Decimal("100.00"),
                    memo="LANCAMENTO EXEMPLO",
                    trntype="CREDIT",
                )
            ],
        )
        stmt.assign_unique_fitids(force=True)
        self.load_statement(stmt)

    def load_statement(self, stmt: OFXStatement) -> None:
        self._loading = True
        try:
            self._source_path = stmt.source_file
            self._base_opening_balance = stmt.opening_balance
            self.meta_bar.load_from_statement(stmt)
            if stmt.warnings:
                self.warning_banner.show_message("\n".join(stmt.warnings), severity="warning")
            else:
                self.warning_banner.clear()
            self.table.load_transactions(stmt.transactions)
        finally:
            self._loading = False
        self._recalculate_kpis()

    def add_blank_row(self) -> None:
        self.table.add_blank_row()

    def delete_selected_rows(self) -> None:
        self.table.delete_selected_rows()

    def invert_selected_signs(self) -> None:
        self.table.invert_selected_signs()

    def regenerate_fitids(self) -> None:
        stmt = self.build_statement(force_fitids=True)
        self.table.set_fitids([tx.fitid for tx in stmt.transactions])

    def sanitize_all_memos(self) -> None:
        self.table.sanitize_all_memos()

    def _on_filter_changed(self, text: str) -> None:
        self.table.apply_filter(text)

    def _open_memo_rules_dialog(self) -> None:
        st = _find_ofx_settings(self)
        cur_rules = list(st.ofx_memo_rules) if st else []
        dlg = _MemoRulesDialog(cur_rules, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            new_rules = dlg.get_rules()
            if st is not None:
                st.ofx_memo_rules = new_rules
                st.save()
            changed = self.table.apply_replacement_rules(new_rules)
            self.warning_banner.show_message(
                f"Regras De → Para aplicadas ({changed} lançamento(s) atualizado(s)).",
                severity="warning" if changed == 0 else "info",
            )

    def _check_and_remove_duplicates(self) -> None:
        dups = self.table.highlight_duplicates()
        if not dups:
            QMessageBox.information(self, APP_NAME, "Nenhum lançamento duplicado foi encontrado na tabela atual.")
            return
        resp = QMessageBox.question(
            self,
            APP_NAME,
            f"Foram destacados {len(dups)} possível(is) lançamento(s) duplicado(s).\n\nDeseja removê-los mantendo a 1ª ocorrência?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if resp == QMessageBox.StandardButton.Yes:
            removed = self.table.remove_duplicate_rows()
            self.warning_banner.show_message(f"{removed} lançamento(s) duplicado(s) removido(s).", severity="info")

    def build_statement(self, force_fitids: bool = False) -> OFXStatement:
        txs, _ = self.table.extract_transactions(strict=False)
        stmt = OFXStatement(
            bank_id=self.meta_bar.ed_bank_id.text().strip() or "000",
            bank_name=self.meta_bar.ed_bank_name.text().strip() or "Banco",
            branch_id=self.meta_bar.ed_branch.text().strip(),
            acct_id=self.meta_bar.ed_acct.text().strip() or "00000-0",
            acct_type=str(self.meta_bar.cmb_acct_type.currentData() or "CHECKING"),
            currency=self.meta_bar.cmb_currency.currentText().strip().upper() or "BRL",
            opening_balance=self._base_opening_balance,
            source_file=self._source_path,
            transactions=txs,
        )
        self.meta_bar.apply_to_statement(stmt)
        if stmt.transactions:
            if stmt.dt_start is None:
                stmt.dt_start = min(tx.date for tx in stmt.transactions)
            if stmt.dt_end is None:
                stmt.dt_end = max(tx.date for tx in stmt.transactions)
            stmt.assign_unique_fitids(force=force_fitids)
        return stmt

    def _recalculate_kpis(self) -> None:
        if self._loading:
            return
        self.kpi_bar.update_from_statement(self.build_statement(force_fitids=False))

    def _save_ofx_dialog(self) -> None:
        errors = self.meta_bar.validate()
        txs, tx_errors = self.table.extract_transactions(strict=True)
        if tx_errors:
            r0, c0, _ = tx_errors[0]
            self.table.setCurrentCell(r0, c0)
            errors.extend(msg for _, _, msg in tx_errors[:8])
        if not txs and not tx_errors:
            errors.append("Adicione ou carregue ao menos um lançamento válido antes de salvar.")
        if errors:
            err_text = "\n".join(f"• {e}" for e in errors)
            self.warning_banner.show_message(err_text, severity="error")
            QMessageBox.warning(self, APP_NAME, "Corrija antes de salvar o OFX:\n\n" + err_text)
            return

        stmt = self.build_statement(force_fitids=False)
        default_name = (
            str(Path(self._source_path).with_name(f"{Path(self._source_path).stem}_editado.ofx"))
            if self._source_path
            else "extrato_editado.ofx"
        )
        out_path, _ = QFileDialog.getSaveFileName(self, "Salvar OFX Editado", default_name, "Arquivo OFX (*.ofx)")
        if not out_path:
            return
        if not out_path.lower().endswith(".ofx"):
            out_path += ".ofx"
        try:
            saved = write_ofx_file(stmt, out_path)
            self.warning_banner.clear()
            QMessageBox.information(
                self,
                APP_NAME,
                f"Arquivo OFX salvo com sucesso!\n\n"
                f"• Lançamentos: {stmt.count}\n"
                f"• Créditos: R$ {format_brl(stmt.total_credits)}\n"
                f"• Débitos: R$ {format_brl(stmt.total_debits)}\n"
                f"• Arquivo: {saved}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Erro ao Salvar OFX", str(exc))

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        self.drop_zone.refresh_theme(theme_name)
        self.warning_banner.refresh_theme(theme_name)
        self.meta_bar.refresh_theme(theme_name)
        self.kpi_bar.refresh_theme(theme_name)
        self.table.refresh_theme(theme_name)
        self.btn_save_ofx.setIcon(get_icon("save", "#FFFFFF", 16))


# ==============================================================================
# Workspace Principal OFX (Cabeçalho enxuto + 5 Sub-abas com máximo espaço útil)
# ==============================================================================


class OFXWorkspaceWidget(QWidget):
    """Tela principal do módulo OFX com as 5 ferramentas organizadas e máximo espaço para dados."""

    def __init__(
        self,
        theme_name: str = "light",
        settings: AppSettings | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme_name
        self.settings = settings

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 8)
        root.setSpacing(6)

        # Cabeçalho enxuto em 1 única linha (~36px) para deixar o máximo de espaço vertical à tabela!
        self.header_card = QFrame()
        self.header_card.setProperty("class", "HomeCard")
        h_lay = QHBoxLayout(self.header_card)
        h_lay.setContentsMargins(12, 6, 12, 6)
        h_lay.setSpacing(10)

        self.icon_badge = QLabel()
        self.icon_badge.setFixedSize(28, 28)
        self.icon_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h_lay.addWidget(self.icon_badge)

        self.lbl_title = QLabel("Central OFX")
        self.lbl_title.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        self.lbl_title.setStyleSheet("background: transparent; border: none;")
        h_lay.addWidget(self.lbl_title)

        self.lbl_sub = QLabel(
            "•  Extração, edição completa e exportação OFX 102 SGML compatível com sistemas contábeis"
        )
        self.lbl_sub.setFont(QFont("Segoe UI", 8.5))
        self.lbl_sub.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        h_lay.addWidget(self.lbl_sub, 1)

        root.addWidget(self.header_card)

        self.sub_tabs = QTabWidget()
        self.sub_tabs.setDocumentMode(True)

        self.tab_pdf_to_ofx = _PdfToOfxTab(theme_name=theme_name)
        self.tab_pdf_to_excel = _PdfToExcelCsvTab(theme_name=theme_name)
        self.tab_excel_to_ofx = _TabularToOfxTab(theme_name=theme_name)
        self.tab_ofx_to_excel = _OfxToExcelTab(theme_name=theme_name)
        self.tab_edit_ofx = _EditOfxTab(theme_name=theme_name)

        self.sub_tabs.addTab(self.tab_pdf_to_ofx, "PDF para OFX")
        self.sub_tabs.addTab(self.tab_pdf_to_excel, "PDF para Excel / CSV")
        self.sub_tabs.addTab(self.tab_excel_to_ofx, "Excel / CSV para OFX")
        self.sub_tabs.addTab(self.tab_ofx_to_excel, "OFX para Excel")
        self.sub_tabs.addTab(self.tab_edit_ofx, "Editar OFX")

        self.tab_pdf_to_ofx.send_to_editor.connect(self.open_in_editor)
        self.tab_excel_to_ofx.send_to_editor.connect(self.open_in_editor)
        self.tab_ofx_to_excel.send_to_editor.connect(self.open_in_editor)

        root.addWidget(self.sub_tabs, 1)
        self.refresh_theme(theme_name)

    def open_in_editor(self, stmt: OFXStatement) -> None:
        self.tab_edit_ofx.load_statement(stmt)
        self.sub_tabs.setCurrentIndex(4)

    def open_ofx_file_in_editor(self, ofx_path: str) -> None:
        self.tab_edit_ofx.open_ofx_path(ofx_path)
        self.sub_tabs.setCurrentIndex(4)

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        is_dark = theme_name == "dark"
        badge_bg = "#1E3A8A" if is_dark else "#FFF7ED"
        badge_fg = "#60A5FA" if is_dark else "#EA580C"
        sub_col = "#94A3B8" if is_dark else "#78716C"
        tab_ic_col = get_icon_color(theme_name)

        self.icon_badge.setStyleSheet(f"background-color: {badge_bg}; border-radius: 7px; border: none;")
        self.icon_badge.setPixmap(get_icon("ofx", badge_fg, 16).pixmap(16, 16))
        self.lbl_sub.setStyleSheet(f"color: {sub_col}; background: transparent; border: none;")

        tab_icons = ("ofx", "excel", "convert", "excel", "edit_text")
        for idx, ic in enumerate(tab_icons):
            self.sub_tabs.setTabIcon(idx, get_icon(ic, tab_ic_col, 15))

        for tab in (
            self.tab_pdf_to_ofx,
            self.tab_pdf_to_excel,
            self.tab_excel_to_ofx,
            self.tab_ofx_to_excel,
            self.tab_edit_ofx,
        ):
            tab.refresh_theme(theme_name)

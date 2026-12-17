"""Workers assíncronos em thread pool e diálogo de progresso cancelável para operações pesadas."""

from __future__ import annotations

import threading
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class WorkerSignals(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    error = Signal(str)


class CallableWorker(QRunnable):
    def __init__(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.signals = WorkerSignals()

    def run(self) -> None:
        try:
            result = self.fn(*self.args, **self.kwargs)
            self.signals.finished.emit(result)
        except Exception as exc:
            self.signals.error.emit(str(exc))


class ProgressWorkerDialog(QDialog):
    """Diálogo modal de progresso para OCR, Conversão, Compressão, Comparação e Lote."""

    def __init__(
        self,
        title: str,
        fn: Callable[..., Any],
        parent: QWidget | None = None,
        cancellable: bool = True,
        pass_progress_cb: bool = True,
        pass_cancel_event: bool = False,
        **fn_kwargs: Any,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(440)
        self.setModal(True)

        self.result_value: Any = None
        self.error_message: str | None = None
        self.cancel_event = threading.Event()

        layout = QVBoxLayout(self)
        self.lbl_status = QLabel("Iniciando processamento...")
        self.lbl_status.setWordWrap(True)
        layout.addWidget(self.lbl_status)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)  # indeterminado até receber progresso
        layout.addWidget(self.progress)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.btn_cancel = QPushButton("Cancelar")
        self.btn_cancel.setVisible(cancellable)
        self.btn_cancel.clicked.connect(self._on_cancel)
        btn_row.addWidget(self.btn_cancel)
        layout.addLayout(btn_row)

        kwargs = dict(fn_kwargs)
        self._worker = CallableWorker(fn, **kwargs)
        if pass_progress_cb:
            self._worker.kwargs["progress_cb"] = self._emit_progress
        if pass_cancel_event:
            self._worker.kwargs["cancel_event"] = self.cancel_event

        self._worker.signals.progress.connect(self._on_progress)
        self._worker.signals.finished.connect(self._on_finished)
        self._worker.signals.error.connect(self._on_error)

    def _emit_progress(self, current: int, total: int, *msg_parts: str) -> None:
        text = " — ".join(str(p) for p in msg_parts if p)
        self._worker.signals.progress.emit(int(current), int(total), text)

    def _on_progress(self, current: int, total: int, text: str) -> None:
        if total > 0:
            self.progress.setRange(0, total)
            self.progress.setValue(min(current, total))
        if text:
            self.lbl_status.setText(text)

    def _on_cancel(self) -> None:
        self.cancel_event.set()
        self.btn_cancel.setEnabled(False)
        self.lbl_status.setText("Cancelando operação, aguarde...")

    def _on_finished(self, value: Any) -> None:
        self.result_value = value
        self.accept()

    def _on_error(self, msg: str) -> None:
        self.error_message = msg
        self.reject()

    def exec_task(self) -> tuple[bool, Any, str | None]:
        QThreadPool.globalInstance().start(self._worker)
        ok = self.exec() == QDialog.DialogCode.Accepted
        return (ok, self.result_value, self.error_message)

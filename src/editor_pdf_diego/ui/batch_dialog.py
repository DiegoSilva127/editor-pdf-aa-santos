"""Central Completa de Processamento em Lote (Batch) para 14 operações simultâneas."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from editor_pdf_diego import APP_NAME
from editor_pdf_diego.core import batch_engine
from editor_pdf_diego.ui.workers import ProgressWorkerDialog


BATCH_OPERATIONS: list[tuple[str, str]] = [
    ("convert", "Converter PDFs em Lote (Word, Excel, PPT, Imagem, TXT, HTML, PDF/A)"),
    ("create", "Criar PDFs em Lote (Imagens, DOCX, XLSX, PPTX, TXT, HTML)"),
    ("compress", "Comprimir / Otimizar PDFs em Lote"),
    ("ocr", "OCR em Lote (Tornar PDFs Digitalizados Pesquisáveis — Português Offline)"),
    ("watermark", "Aplicar Marca d'Água em Lote"),
    ("background", "Aplicar Plano de Fundo em Lote"),
    ("header_footer", "Aplicar Cabeçalho e Rodapé em Lote"),
    ("bates", "Numeração de Bates Sequencial em Lote"),
    ("encrypt", "Criptografar / Proteger com Senha em Lote"),
    ("crop", "Recortar Margens em Lote"),
    ("split", "Dividir PDFs em Lote"),
    ("delete_blank_pages", "Excluir Páginas em Branco em Lote"),
    ("extract_data", "Extrair Dados de Formulários / Texto para CSV em Lote"),
    ("sign", "Assinar Digitalmente com Certificado PKCS#12 em Lote"),
]


class BatchCenterDialog(QDialog):
    """Interface unificada de processamento em lote com fila, opções contextuais, progresso e relatório."""

    def __init__(
        self,
        initial_operation: str = "convert",
        initial_format: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Central de Processamento em Lote — {APP_NAME}")
        self.resize(820, 620)
        self.setAcceptDrops(True)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        # Operação
        op_row = QHBoxLayout()
        op_row.addWidget(QLabel("Operação em Lote:"))
        self.op_combo = QComboBox()
        for op_id, label in BATCH_OPERATIONS:
            self.op_combo.addItem(label, op_id)
        self.op_combo.currentIndexChanged.connect(self._on_op_changed)
        op_row.addWidget(self.op_combo, 1)
        lay.addLayout(op_row)

        # Lista de arquivos
        file_bar = QHBoxLayout()
        btn_add = QPushButton("+ Adicionar Arquivos...")
        btn_add.clicked.connect(self._add_files)
        btn_dir = QPushButton("+ Adicionar Pasta...")
        btn_dir.clicked.connect(self._add_folder)
        btn_rm = QPushButton("Remover Selecionado")
        btn_rm.clicked.connect(self._remove_selected)
        btn_clr = QPushButton("Limpar Lista")
        btn_clr.clicked.connect(self.file_list_clear_action)
        for b in (btn_add, btn_dir, btn_rm, btn_clr):
            file_bar.addWidget(b)
        file_bar.addStretch()
        lay.addLayout(file_bar)

        self.file_list = QListWidget()
        self.file_list.setMinimumHeight(130)
        lay.addWidget(self.file_list)

        # Painel contextual de opções por operação
        self.opts_stack = QStackedWidget()
        self._build_option_pages()
        lay.addWidget(self.opts_stack)

        # Pasta de destino
        out_row = QHBoxLayout()
        out_row.addWidget(QLabel("Pasta de Saída:"))
        self.out_edit = QLineEdit(str(Path.home() / "Documents" / "EditorPDFAASantos_Lote"))
        btn_out = QPushButton("Escolher Pasta...")
        btn_out.clicked.connect(self._browse_out)
        out_row.addWidget(self.out_edit, 1)
        out_row.addWidget(btn_out)
        lay.addLayout(out_row)

        # Botão executar
        exec_row = QHBoxLayout()
        exec_row.addStretch()
        self.btn_run = QPushButton("Executar Processamento em Lote")
        self.btn_run.setProperty("class", "PrimaryBtn")
        self.btn_run.setMinimumHeight(36)
        self.btn_run.clicked.connect(self._run_batch)
        btn_close = QPushButton("Fechar")
        btn_close.clicked.connect(self.accept)
        exec_row.addWidget(self.btn_run)
        exec_row.addWidget(btn_close)
        lay.addLayout(exec_row)

        # Tabela de resultados
        self.result_table = QTableWidget(0, 4)
        self.result_table.setHorizontalHeaderLabels(["Arquivo", "Status", "Detalhes", "Saída"])
        self.result_table.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.result_table, 1)

        # Seleciona operação inicial
        for idx, (op_id, _) in enumerate(BATCH_OPERATIONS):
            if op_id == initial_operation:
                self.op_combo.setCurrentIndex(idx)
                break
        self._on_op_changed(self.op_combo.currentIndex())
        if initial_format:
            f_idx = self.conv_fmt.findText(initial_format)
            if f_idx >= 0:
                self.conv_fmt.setCurrentIndex(f_idx)

    def file_list_clear_action(self) -> None:
        self.file_list.clear()

    def _build_option_pages(self) -> None:
        # 0: convert
        p_conv = QWidget()
        f = QFormLayout(p_conv)
        self.conv_fmt = QComboBox()
        self.conv_fmt.addItems([
            "pdf/a-2b",
            "pdf/a-1b",
            "pdf/a-2u",
            "pdf/a-3b",
            "docx",
            "xlsx",
            "pptx",
            "png",
            "jpg",
            "txt",
            "html",
            "md",
            "rtf",
        ])
        self.conv_fmt.setCurrentText("docx")
        self.conv_dpi = QSpinBox()
        self.conv_dpi.setRange(100, 400)
        self.conv_dpi.setValue(180)
        f.addRow("Formato destino:", self.conv_fmt)
        f.addRow("DPI (para imagens):", self.conv_dpi)
        self.opts_stack.addWidget(p_conv)

        # 1: create
        p_cr = QWidget()
        f = QFormLayout(p_cr)
        self.create_combine = QCheckBox("Combinar todos os arquivos em um único PDF")
        f.addRow(self.create_combine)
        self.opts_stack.addWidget(p_cr)

        # 2: compress
        p_cmp = QWidget()
        f = QFormLayout(p_cmp)
        self.cmp_prof = QComboBox()
        self.cmp_prof.addItems(["low", "medium", "high", "ultra"])
        self.cmp_prof.setCurrentText("medium")
        f.addRow("Perfil de compressão:", self.cmp_prof)
        self.opts_stack.addWidget(p_cmp)

        # 3: ocr
        p_ocr = QWidget()
        f = QFormLayout(p_ocr)
        self.ocr_dpi = QSpinBox()
        self.ocr_dpi.setRange(150, 350)
        self.ocr_dpi.setValue(200)
        self.ocr_deskew = QCheckBox("Corrigir inclinação (Deskew)")
        f.addRow("DPI do OCR:", self.ocr_dpi)
        f.addRow(self.ocr_deskew)
        self.opts_stack.addWidget(p_ocr)

        # 4: watermark
        p_wm = QWidget()
        f = QFormLayout(p_wm)
        self.wm_text = QLineEdit("CONFIDENCIAL")
        self.wm_op = QDoubleSpinBox()
        self.wm_op.setRange(0.1, 1.0)
        self.wm_op.setValue(0.3)
        self.wm_angle = QSpinBox()
        self.wm_angle.setRange(-180, 180)
        self.wm_angle.setValue(45)
        f.addRow("Texto da Marca d'Água:", self.wm_text)
        f.addRow("Opacidade:", self.wm_op)
        f.addRow("Ângulo:", self.wm_angle)
        self.opts_stack.addWidget(p_wm)

        # 5: background
        p_bg = QWidget()
        f = QFormLayout(p_bg)
        self.bg_hex = QLineEdit("#FFFBEB")
        f.addRow("Cor HEX de fundo:", self.bg_hex)
        self.opts_stack.addWidget(p_bg)

        # 6: header_footer
        p_hf = QWidget()
        f = QFormLayout(p_hf)
        self.hf_top = QLineEdit("<<Arquivo>>")
        self.hf_bot = QLineEdit("Página <<Página>> de <<Total>>")
        f.addRow("Cabeçalho centro:", self.hf_top)
        f.addRow("Rodapé centro:", self.hf_bot)
        self.opts_stack.addWidget(p_hf)

        # 7: bates
        p_bt = QWidget()
        f = QFormLayout(p_bt)
        self.bt_prefix = QLineEdit("DOC-")
        self.bt_digits = QSpinBox()
        self.bt_digits.setRange(1, 10)
        self.bt_digits.setValue(6)
        self.bt_start = QSpinBox()
        self.bt_start.setRange(1, 9_999_999)
        self.bt_start.setValue(1)
        f.addRow("Prefixo:", self.bt_prefix)
        f.addRow("Dígitos:", self.bt_digits)
        f.addRow("Início sequencial:", self.bt_start)
        self.opts_stack.addWidget(p_bt)

        # 8: encrypt
        p_en = QWidget()
        f = QFormLayout(p_en)
        self.en_user = QLineEdit()
        self.en_user.setEchoMode(QLineEdit.EchoMode.Password)
        self.en_owner = QLineEdit()
        self.en_owner.setEchoMode(QLineEdit.EchoMode.Password)
        f.addRow("Senha de Abertura:", self.en_user)
        f.addRow("Senha de Permissões:", self.en_owner)
        self.opts_stack.addWidget(p_en)

        # 9: crop
        p_crp = QWidget()
        f = QFormLayout(p_crp)
        self.crop_margin = QSpinBox()
        self.crop_margin.setRange(0, 200)
        self.crop_margin.setValue(24)
        f.addRow("Margem uniforme a recortar (pt):", self.crop_margin)
        self.opts_stack.addWidget(p_crp)

        # 10: split
        p_spl = QWidget()
        f = QFormLayout(p_spl)
        self.spl_pages = QSpinBox()
        self.spl_pages.setRange(1, 500)
        self.spl_pages.setValue(1)
        f.addRow("Páginas por arquivo:", self.spl_pages)
        self.opts_stack.addWidget(p_spl)

        # 11: delete_blank_pages
        p_blk = QWidget()
        QVBoxLayout(p_blk).addWidget(QLabel("Remove automaticamente páginas em branco de todos os PDFs na fila."))
        self.opts_stack.addWidget(p_blk)

        # 12: extract_data
        p_ext = QWidget()
        QVBoxLayout(p_ext).addWidget(QLabel("Extrai campos de formulário e prévias de texto para um CSV consolidado."))
        self.opts_stack.addWidget(p_ext)

        # 13: sign
        p_sig = QWidget()
        f = QFormLayout(p_sig)
        self.sig_pfx = QLineEdit()
        btn_p = QPushButton("Certificado...")
        btn_p.clicked.connect(self._browse_pfx)
        row = QHBoxLayout()
        row.addWidget(self.sig_pfx)
        row.addWidget(btn_p)
        self.sig_pw = QLineEdit()
        self.sig_pw.setEchoMode(QLineEdit.EchoMode.Password)
        f.addRow("Arquivo .pfx:", row)
        f.addRow("Senha:", self.sig_pw)
        self.opts_stack.addWidget(p_sig)

    def _on_op_changed(self, index: int) -> None:
        if 0 <= index < self.opts_stack.count():
            self.opts_stack.setCurrentIndex(index)

    def _browse_pfx(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(self, "Selecionar Certificado", "", "Certificado (*.pfx *.p12)")
        if fp:
            self.sig_pfx.setText(fp)

    def _add_files(self) -> None:
        fps, _ = QFileDialog.getOpenFileNames(
            self, "Selecionar Arquivos para Lote", "", "Todos Suportados (*.pdf *.png *.jpg *.jpeg *.docx *.xlsx *.pptx *.txt *.html)"
        )
        for fp in fps:
            self.file_list.addItem(fp)

    def _add_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Selecionar Pasta")
        if d:
            for p in sorted(Path(d).glob("*.pdf")):
                self.file_list.addItem(str(p))

    def _remove_selected(self) -> None:
        r = self.file_list.currentRow()
        if r >= 0:
            self.file_list.takeItem(r)

    def _browse_out(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Pasta de Saída")
        if d:
            self.out_edit.setText(d)

    def _collect_options(self, op_id: str) -> dict[str, Any]:
        if op_id == "convert":
            return {"format": self.conv_fmt.currentText(), "dpi": self.conv_dpi.value()}
        if op_id == "create":
            return {"combine_single": self.create_combine.isChecked()}
        if op_id == "compress":
            return {"profile": self.cmp_prof.currentText()}
        if op_id == "ocr":
            return {"dpi": self.ocr_dpi.value(), "deskew": self.ocr_deskew.isChecked(), "language": "pt"}
        if op_id == "watermark":
            return {"text": self.wm_text.text().strip() or "CONFIDENCIAL", "opacity": self.wm_op.value(), "angle": self.wm_angle.value()}
        if op_id == "background":
            hx = self.bg_hex.text().strip().lstrip("#")
            try:
                rgb = (int(hx[0:2], 16) / 255.0, int(hx[2:4], 16) / 255.0, int(hx[4:6], 16) / 255.0)
            except Exception:
                rgb = (1.0, 0.98, 0.92)
            return {"color_rgb": rgb}
        if op_id == "header_footer":
            return {"top_center": self.hf_top.text(), "bottom_center": self.hf_bot.text()}
        if op_id == "bates":
            return {"prefix": self.bt_prefix.text(), "digits": self.bt_digits.value(), "start_number": self.bt_start.value()}
        if op_id == "encrypt":
            return {"user_password": self.en_user.text(), "owner_password": self.en_owner.text()}
        if op_id == "crop":
            m = float(self.crop_margin.value())
            return {"margins": (m, m, m, m)}
        if op_id == "split":
            return {"pages_per_file": self.spl_pages.value()}
        if op_id == "sign":
            return {"pfx_path": self.sig_pfx.text().strip(), "pfx_password": self.sig_pw.text()}
        return {}

    def _run_batch(self) -> None:
        files = [self.file_list.item(i).text() for i in range(self.file_list.count())]
        if not files:
            QMessageBox.warning(self, "Lote", "Adicione pelo menos um arquivo à fila.")
            return
        op_id = str(self.op_combo.currentData())
        out_dir = self.out_edit.text().strip()
        opts = self._collect_options(op_id)

        dlg = ProgressWorkerDialog(
            "Processando em Lote...",
            batch_engine.run_batch_operation,
            parent=self,
            cancellable=True,
            pass_progress_cb=True,
            pass_cancel_event=True,
            operation=op_id,
            input_files=files,
            output_dir=out_dir,
            options=opts,
        )
        ok, report, err = dlg.exec_task()
        if err:
            QMessageBox.critical(self, "Erro no Lote", err)
            return
        if not ok or report is None:
            return

        self.result_table.setRowCount(len(report.items))
        for r, item in enumerate(report.items):
            self.result_table.setItem(r, 0, QTableWidgetItem(Path(item.input_path).name))
            self.result_table.setItem(r, 1, QTableWidgetItem("✔ OK" if item.success else "✖ Erro"))
            self.result_table.setItem(r, 2, QTableWidgetItem(item.message))
            self.result_table.setItem(r, 3, QTableWidgetItem(", ".join(Path(p).name for p in item.output_paths)))

        QMessageBox.information(
            self,
            "Lote Concluído",
            f"Processamento finalizado!\n\nSucesso: {report.succeeded}\nFalhas: {report.failed}\nDestino: {out_dir}",
        )

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            fp = url.toLocalFile()
            if fp and Path(fp).exists():
                self.file_list.addItem(fp)

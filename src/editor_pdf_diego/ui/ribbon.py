"""Barra Ribbon moderna com 8 abas funcionais + Menu Arquivo + Barra de Acesso Rápido."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from editor_pdf_diego.ui.themes import get_icon, get_icon_color


class RibbonWidget(QWidget):
    """Faixa de opções (Ribbon) limpa e responsiva inspirada em editores desktop modernos."""

    action_triggered = Signal(str)
    tool_selected = Signal(str)
    file_menu_requested = Signal()
    zoom_combo_changed = Signal(str)

    def __init__(self, theme_name: str = "light", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("RibbonContainer")
        self._theme = theme_name
        self._tool_buttons: dict[str, QToolButton] = {}
        self._icon_refs: list[tuple[QToolButton, str]] = []
        self._separators: list[QFrame] = []
        self._active_tool = "hand"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Linha superior: Botão Arquivo + Abas Ribbon + Botão recolher/expandir
        top_bar = QWidget()
        top_bar.setObjectName("RibbonTabBar")
        top_lay = QHBoxLayout(top_bar)
        top_lay.setContentsMargins(8, 2, 8, 0)
        top_lay.setSpacing(4)

        self.btn_file = QPushButton("Arquivo")
        self.btn_file.setProperty("class", "PrimaryBtn")
        self.btn_file.setObjectName("FileMenuButton")
        self._style_file_button(self._theme)
        self.btn_file.clicked.connect(self.file_menu_requested.emit)
        top_lay.addWidget(self.btn_file)

        self.tab_bar = QTabBar()
        self.tab_bar.setExpanding(False)
        self.tab_bar.setDrawBase(False)
        for label in ("Início", "Editar", "Anotar", "Páginas", "Converter", "Formulário", "Proteger", "Lote"):
            self.tab_bar.addTab(label)
        self.tab_bar.currentChanged.connect(self._on_tab_changed)
        top_lay.addWidget(self.tab_bar)

        # Único ícone/botão "OFX" na navegação principal
        self.btn_ofx = QToolButton()
        self.btn_ofx.setObjectName("OfxNavButton")
        self.btn_ofx.setText("OFX")
        self.btn_ofx.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_ofx.setIconSize(QSize(16, 16))
        self.btn_ofx.setCheckable(True)
        self.btn_ofx.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ofx.setToolTip("Central OFX — PDF para OFX, Excel/CSV e Editor OFX")
        self.btn_ofx.clicked.connect(lambda: self.action_triggered.emit("open_ofx"))
        self._style_ofx_button(self._theme)
        top_lay.addWidget(self.btn_ofx)
        top_lay.addStretch(1)

        # Controles rápidos à direita na linha das abas
        self.btn_undo_top = self._make_compact_btn("undo", "Desfazer (Ctrl+Z)", "undo")
        self.btn_redo_top = self._make_compact_btn("redo", "Refazer (Ctrl+Y)", "redo")
        self.btn_save_top = self._make_compact_btn("save", "Salvar (Ctrl+S)", "save")
        self.btn_theme_top = self._make_compact_btn("theme", "Alternar Tema Claro / Escuro", "toggle_theme")
        self.btn_collapse = QToolButton()
        self.btn_collapse.setIcon(get_icon("chevron_up", get_icon_color(self._theme), 16))
        self.btn_collapse.setIconSize(QSize(16, 16))
        self.btn_collapse.setToolTip("Recolher/Expandir Faixa de Opções")
        self.btn_collapse.setProperty("class", "RibbonBtn")
        self.btn_collapse.clicked.connect(self._toggle_collapse)

        for b in (self.btn_undo_top, self.btn_redo_top, self.btn_save_top, self.btn_theme_top, self.btn_collapse):
            top_lay.addWidget(b)

        root.addWidget(top_bar)

        # Área de ferramentas (Stack por aba)
        self.strip_container = QWidget()
        self.strip_container.setObjectName("RibbonToolStrip")
        strip_lay = QVBoxLayout(self.strip_container)
        strip_lay.setContentsMargins(0, 0, 0, 0)

        self.stack = QStackedWidget()
        self.stack.setFixedHeight(74)
        strip_lay.addWidget(self.stack)
        root.addWidget(self.strip_container)

        self._build_all_tabs()
        self.set_active_tool("hand")

    def _make_compact_btn(self, icon_name: str, tooltip: str, action_id: str) -> QToolButton:
        btn = QToolButton()
        btn.setIcon(get_icon(icon_name, get_icon_color(self._theme), 17))
        btn.setIconSize(QSize(17, 17))
        btn.setToolTip(tooltip)
        btn.setProperty("class", "RibbonBtn")
        btn.clicked.connect(lambda: self.action_triggered.emit(action_id))
        self._icon_refs.append((btn, icon_name))
        return btn

    def _make_ribbon_btn(
        self,
        label: str,
        icon_name: str,
        action_id: str,
        tooltip: str = "",
        checkable_tool: bool = False,
    ) -> QToolButton:
        btn = QToolButton()
        btn.setText(label)
        btn.setIcon(get_icon(icon_name, get_icon_color(self._theme), 20))
        btn.setIconSize(QSize(20, 20))
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setToolTip(tooltip or label)
        btn.setProperty("class", "RibbonBtn")
        btn.setMinimumWidth(62)
        btn.setFixedHeight(60)
        if checkable_tool:
            btn.setCheckable(True)
            btn.clicked.connect(lambda: self._on_tool_btn_clicked(action_id))
            self._tool_buttons[action_id] = btn
        else:
            btn.clicked.connect(lambda: self.action_triggered.emit(action_id))
        self._icon_refs.append((btn, icon_name))
        return btn

    def _make_sep(self) -> QFrame:
        line = QFrame()
        line.setFixedWidth(1)
        line.setFixedHeight(36)
        sep_col = "#1E293B" if self._theme == "dark" else "#E2E8F0"
        line.setStyleSheet(f"background-color: {sep_col}; border: none;")
        self._separators.append(line)
        return line

    def _wrap_tab_strip(self, widgets: list[QWidget]) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        inner = QWidget()
        lay = QHBoxLayout(inner)
        lay.setContentsMargins(10, 4, 10, 4)
        lay.setSpacing(4)
        for w in widgets:
            lay.addWidget(w)
        lay.addStretch()
        scroll.setWidget(inner)
        return scroll

    def _build_all_tabs(self) -> None:
        # 1. INÍCIO
        self.zoom_combo = QComboBox()
        self.zoom_combo.setEditable(True)
        self.zoom_combo.addItems(["50%", "75%", "100%", "125%", "150%", "200%", "300%", "Largura", "Página"])
        self.zoom_combo.setCurrentText("100%")
        self.zoom_combo.setFixedWidth(90)
        self.zoom_combo.currentTextChanged.connect(self.zoom_combo_changed.emit)

        zoom_box = QWidget()
        zlay = QVBoxLayout(zoom_box)
        zlay.setContentsMargins(2, 6, 2, 6)
        zlay.setSpacing(2)
        zlay.addWidget(QLabel("Zoom"))
        zlay.addWidget(self.zoom_combo)

        self.stack.addWidget(
            self._wrap_tab_strip(
                [
                    self._make_ribbon_btn("Abrir", "file_open", "open_file", "Abrir PDF (Ctrl+O)"),
                    self._make_ribbon_btn("Novo PDF", "file_new", "new_blank", "Criar PDF em branco (Ctrl+N)"),
                    self._make_ribbon_btn("Imprimir", "print", "print_doc", "Imprimir PDF (Ctrl+P)"),
                    self._make_sep(),
                    self._make_ribbon_btn("Mão", "hand", "hand", "Ferramenta Mão (arrastar página)", checkable_tool=True),
                    self._make_ribbon_btn("Selecionar", "select", "select", "Selecionar e copiar texto", checkable_tool=True),
                    self._make_sep(),
                    self._make_ribbon_btn("Zoom -", "zoom_out", "zoom_out", "Diminuir Zoom (Ctrl+-)"),
                    zoom_box,
                    self._make_ribbon_btn("Zoom +", "zoom_in", "zoom_in", "Aumentar Zoom (Ctrl++)"),
                    self._make_ribbon_btn("Ajustar", "fit", "fit_width", "Ajustar à Largura"),
                    self._make_ribbon_btn("Contínuo", "pages", "toggle_layout", "Alternar Página Única / Contínua / 2 Páginas"),
                    self._make_ribbon_btn("Tela Cheia", "fit", "fullscreen", "Modo Leitura Tela Cheia (F11)"),
                    self._make_ribbon_btn("Noturno", "theme", "night_reading", "Inverter cores para leitura noturna"),
                    self._make_sep(),
                    self._make_ribbon_btn("Buscar", "search", "find_text", "Pesquisar no documento (Ctrl+F)"),
                    self._make_ribbon_btn("Busca Pasta", "search", "advanced_search", "Pesquisa Avançada em pasta (Ctrl+Shift+F)"),
                    self._make_ribbon_btn("Ler Voz Alta", "speaker", "read_aloud", "Ler página atual em voz alta (TTS)"),
                    self._make_ribbon_btn("Captura", "camera", "snapshot", "Capturar área da página como imagem"),
                    self._make_ribbon_btn("Propriedades", "info", "doc_properties", "Metadados, fontes e segurança"),
                ]
            )
        )

        # 2. EDITAR
        self.stack.addWidget(
            self._wrap_tab_strip(
                [
                    self._make_ribbon_btn("Editar Texto", "edit_text", "edit_text", "Clique em qualquer bloco de texto para editar", checkable_tool=True),
                    self._make_ribbon_btn("Novo Texto", "add_text", "add_text", "Inserir novo bloco de texto formatado", checkable_tool=True),
                    self._make_ribbon_btn("Add Imagem", "image", "add_image", "Inserir imagem na página", checkable_tool=True),
                    self._make_ribbon_btn("Gerir Imagens", "image", "manage_images", "Extrair, substituir, girar ou remover imagens da página"),
                    self._make_ribbon_btn("Link", "link", "add_link", "Adicionar link (URL, página ou arquivo)", checkable_tool=True),
                    self._make_sep(),
                    self._make_ribbon_btn("Substituir", "search", "search_replace", "Buscar e substituir texto no PDF (Ctrl+H)"),
                    self._make_sep(),
                    self._make_ribbon_btn("Marca d'Água", "watermark", "watermark_dialog", "Adicionar ou remover marca d'água"),
                    self._make_ribbon_btn("Fundo", "shape", "background_dialog", "Adicionar ou remover plano de fundo"),
                    self._make_ribbon_btn("Cabeç./Rodapé", "header", "header_footer_dialog", "Adicionar ou remover cabeçalho e rodapé"),
                    self._make_ribbon_btn("Bates", "bates", "bates_dialog", "Adicionar ou remover numeração de Bates"),
                ]
            )
        )

        # 3. ANOTAR
        self.stack.addWidget(
            self._wrap_tab_strip(
                [
                    self._make_ribbon_btn("Destacar", "highlight", "highlight", "Marca-texto em texto ou área", checkable_tool=True),
                    self._make_ribbon_btn("Sublinhar", "underline", "underline", "Sublinhar texto", checkable_tool=True),
                    self._make_ribbon_btn("Tachado", "strike", "strikeout", "Tachar / rasurar texto", checkable_tool=True),
                    self._make_ribbon_btn("Ondulado", "underline", "squiggly", "Linha ondulada", checkable_tool=True),
                    self._make_sep(),
                    self._make_ribbon_btn("Nota", "note", "note", "Adicionar nota autoadesiva", checkable_tool=True),
                    self._make_ribbon_btn("Caixa Texto", "add_text", "textbox", "Adicionar caixa de texto", checkable_tool=True),
                    self._make_ribbon_btn("Texto Livre", "edit_text", "typewriter", "Máquina de escrever (texto sem borda)", checkable_tool=True),
                    self._make_sep(),
                    self._make_ribbon_btn("Retângulo", "shape", "rect", "Desenhar retângulo", checkable_tool=True),
                    self._make_ribbon_btn("Oval", "shape", "circle", "Desenhar oval/círculo", checkable_tool=True),
                    self._make_ribbon_btn("Seta", "shape", "arrow", "Desenhar seta", checkable_tool=True),
                    self._make_ribbon_btn("Nuvem", "shape", "cloud", "Desenhar nuvem de revisão", checkable_tool=True),
                    self._make_ribbon_btn("Lápis", "pencil", "pencil", "Desenho livre com lápis", checkable_tool=True),
                    self._make_ribbon_btn("Borracha", "eraser", "eraser", "Apagar anotações sob o cursor", checkable_tool=True),
                    self._make_sep(),
                    self._make_ribbon_btn("Carimbo", "stamp", "stamp_tool", "Escolher ou criar carimbo e aplicar na página"),
                    self._make_ribbon_btn("Favoritos", "stamp", "favorite_stamps", "Carimbos e assinaturas favoritos em 1 clique (AA Santos, CRC, Pago...)"),
                    self._make_ribbon_btn("Assinar", "signature", "signature_pad", "Criar/aplicar assinatura manuscrita ou imagem"),
                    self._make_ribbon_btn("Anexo", "attachment", "attachment_annot", "Anexar arquivo na página", checkable_tool=True),
                    self._make_ribbon_btn("Medir", "measure", "measure_distance", "Medir distância em mm/cm/in", checkable_tool=True),
                    self._make_ribbon_btn("Resumo", "note", "comments_summary", "Exportar PDF de Resumo de Comentários"),
                    self._make_ribbon_btn("Ocultar/Ver", "theme", "toggle_annots", "Mostrar ou ocultar anotações"),
                ]
            )
        )

        # 4. PÁGINAS
        self.stack.addWidget(
            self._wrap_tab_strip(
                [
                    self._make_ribbon_btn("Grade Págs.", "pages", "toggle_page_grid", "Alternar visualização de grade Drag-and-Drop"),
                    self._make_sep(),
                    self._make_ribbon_btn("Pág. Branco", "file_new", "insert_blank", "Inserir página em branco"),
                    self._make_ribbon_btn("Inserir PDF", "file_open", "insert_pdf", "Inserir páginas de outro PDF"),
                    self._make_ribbon_btn("Inserir Img", "image", "insert_images", "Inserir páginas a partir de imagens"),
                    self._make_sep(),
                    self._make_ribbon_btn("Excluir", "trash", "delete_pages", "Excluir páginas"),
                    self._make_ribbon_btn("Sem Brancas", "trash", "delete_blank_pages", "Detectar e excluir páginas em branco"),
                    self._make_ribbon_btn("Extrair", "split", "extract_pages", "Extrair páginas selecionadas"),
                    self._make_ribbon_btn("Dividir", "split", "split_pdf", "Dividir PDF por páginas, tamanho ou marcadores"),
                    self._make_ribbon_btn("Dividir Nome", "split", "smart_split_pdf", "Dividir PDF renomeando automaticamente pelo Nome ou CPF/CNPJ da página"),
                    self._make_ribbon_btn("Mesclar", "merge", "merge_pdfs", "Combinar vários PDFs e imagens em um único PDF"),
                    self._make_ribbon_btn("Substituir", "convert", "replace_pages", "Substituir páginas a partir de outro PDF"),
                    self._make_sep(),
                    self._make_ribbon_btn("Girar Esq.", "rotate_left", "rotate_left", "Girar página 90° anti-horário"),
                    self._make_ribbon_btn("Girar Dir.", "rotate_right", "rotate_right", "Girar página 90° horário"),
                    self._make_ribbon_btn("Recortar", "crop", "crop_tool", "Arraste na página para recortar (CropBox)", checkable_tool=True),
                    self._make_ribbon_btn("Rest. Corte", "crop", "reset_crop", "Restaurar margens originais da página"),
                    self._make_ribbon_btn("Redimensionar", "fit", "resize_pages", "Alterar tamanho das páginas (A4, Carta, etc.)"),
                    self._make_ribbon_btn("2 em 1", "pages", "merge_2up", "Mesclar duas páginas lado a lado"),
                    self._make_ribbon_btn("Rótulos", "bates", "page_labels", "Configurar rótulos/numeração de páginas"),
                    self._make_ribbon_btn("Achatar", "layers", "flatten_pdf", "Fundir permanentemente anotações e formulários"),
                ]
            )
        )

        # 5. CONVERTER & OCR
        self.stack.addWidget(
            self._wrap_tab_strip(
                [
                    self._make_ribbon_btn("Para Word", "convert", "export_word", "Converter PDF para Word (.docx)"),
                    self._make_ribbon_btn("Para Excel", "convert", "export_excel", "Converter tabelas do PDF para Excel (.xlsx)"),
                    self._make_ribbon_btn("Para PPT", "convert", "export_ppt", "Converter PDF para PowerPoint (.pptx)"),
                    self._make_ribbon_btn("Para PDF/A", "pdfa", "export_pdfa", "Converter para PDF/A (ISO 19005 — PJe, SEI e Arquivamento)"),
                    self._make_ribbon_btn("Validar PDF/A", "validate", "validate_pdfa", "Verificar se o PDF atual atende às exigências de PDF/A (Junta Comercial, PJe e SEI)"),
                    self._make_ribbon_btn("Para Imagem", "image", "export_images", "Exportar páginas para PNG/JPG/TIFF/WEBP"),
                    self._make_ribbon_btn("Para TXT", "edit_text", "export_txt", "Exportar texto simples (.txt)"),
                    self._make_ribbon_btn("HTML / MD", "convert", "export_other", "Exportar para HTML, Markdown, RTF ou PDF/A"),
                    self._make_ribbon_btn("Tabelas CSV", "pages", "export_tables_csv", "Extrair tabelas detectadas para CSV"),
                    self._make_sep(),
                    self._make_ribbon_btn("OCR PDF", "ocr", "run_ocr", "Tornar PDF digitalizado pesquisável (Português offline)"),
                    self._make_ribbon_btn("Área OCR", "ocr", "ocr_area", "Arraste uma área para extrair texto via OCR", checkable_tool=True),
                    self._make_sep(),
                    self._make_ribbon_btn("Criar de Arq.", "file_new", "create_from_files", "Criar PDF a partir de Imagens, DOCX, XLSX, PPTX, TXT, HTML"),
                    self._make_ribbon_btn("Portfólio", "attachment", "create_portfolio", "Criar Portfólio de PDF com arquivos anexados"),
                ]
            )
        )

        # 6. FORMULÁRIO
        self.stack.addWidget(
            self._wrap_tab_strip(
                [
                    self._make_ribbon_btn("Preencher", "form", "form_fill", "Clique nos campos do formulário para preencher", checkable_tool=True),
                    self._make_sep(),
                    self._make_ribbon_btn("Texto", "add_text", "form_text", "Criar campo de texto", checkable_tool=True),
                    self._make_ribbon_btn("Checkbox", "form", "form_checkbox", "Criar caixa de seleção", checkable_tool=True),
                    self._make_ribbon_btn("Radio", "form", "form_radio", "Criar botão de opção", checkable_tool=True),
                    self._make_ribbon_btn("Lista Susp.", "form", "form_combobox", "Criar lista suspensa (ComboBox)", checkable_tool=True),
                    self._make_ribbon_btn("Caixa Lista", "form", "form_listbox", "Criar caixa de listagem", checkable_tool=True),
                    self._make_ribbon_btn("Botão", "shape", "form_button", "Criar botão de ação", checkable_tool=True),
                    self._make_ribbon_btn("Data", "header", "form_date", "Criar campo de data", checkable_tool=True),
                    self._make_ribbon_btn("Assinatura", "signature", "form_signature", "Criar campo de assinatura digital", checkable_tool=True),
                    self._make_sep(),
                    self._make_ribbon_btn("Reconhecer", "ocr", "form_auto_recognize", "Detectar e criar campos automaticamente na página"),
                    self._make_ribbon_btn("Limpar", "trash", "form_reset", "Limpar todos os valores do formulário"),
                    self._make_ribbon_btn("Importar", "file_open", "form_import", "Importar dados de formulário (JSON/CSV/XFDF)"),
                    self._make_ribbon_btn("Exportar", "save", "form_export", "Exportar dados de formulário (JSON/CSV/XLSX/XFDF)"),
                ]
            )
        )

        # 7. PROTEGER
        self.stack.addWidget(
            self._wrap_tab_strip(
                [
                    self._make_ribbon_btn("Criptografar", "lock", "encrypt_pdf", "Proteger PDF com senha AES-256 e permissões"),
                    self._make_ribbon_btn("Remover Senha", "lock", "decrypt_pdf", "Remover senha/restrições do documento"),
                    self._make_sep(),
                    self._make_ribbon_btn("Marcar Tarja", "redact", "redact_mark", "Arraste para marcar área para redação definitiva", checkable_tool=True),
                    self._make_ribbon_btn("Buscar/Tarjar", "search", "smart_redact", "Localizar e tarjar CPF, CNPJ, E-mail, Telefone ou termo"),
                    self._make_ribbon_btn("Aplicar Tarjas", "shield", "apply_redactions", "Aplicar redação permanentemente (irreversível)"),
                    self._make_ribbon_btn("Limpar Dados", "trash", "remove_hidden_data", "Remover metadados, anexos e dados ocultos"),
                    self._make_sep(),
                    self._make_ribbon_btn("Assinar Cert.", "signature", "sign_digital_cert", "Assinar digitalmente com certificado PKCS#12 (.pfx)"),
                    self._make_ribbon_btn("Validar Assin.", "shield", "validate_signatures", "Validar assinaturas criptográficas do PDF"),
                    self._make_sep(),
                    self._make_ribbon_btn("Comprimir", "compress", "compress_pdf", "Reduzir tamanho do arquivo PDF"),
                    self._make_ribbon_btn("Comparar", "compare", "compare_pdfs", "Comparar dois PDFs destacando diferenças"),
                ]
            )
        )

        # 8. LOTE
        self.stack.addWidget(
            self._wrap_tab_strip(
                [
                    self._make_ribbon_btn("Central Lote", "batch", "batch_center", "Abrir Central Completa de Processamento em Lote"),
                    self._make_sep(),
                    self._make_ribbon_btn("PDF/A Lote", "pdfa", "batch_pdfa", "Converter múltiplos PDFs para PDF/A em lote"),
                    self._make_ribbon_btn("Conv. Lote", "convert", "batch_convert", "Converter múltiplos PDFs simultaneamente"),
                    self._make_ribbon_btn("Compr. Lote", "compress", "batch_compress", "Comprimir múltiplos PDFs em lote"),
                    self._make_ribbon_btn("OCR Lote", "ocr", "batch_ocr", "Aplicar OCR pesquisável em vários PDFs"),
                    self._make_ribbon_btn("Marca d'Água", "watermark", "batch_watermark", "Aplicar marca d'água em lote"),
                    self._make_ribbon_btn("Cabeç./Bates", "bates", "batch_bates", "Aplicar numeração de Bates sequencial em lote"),
                    self._make_ribbon_btn("Senha Lote", "lock", "batch_encrypt", "Criptografar múltiplos PDFs com senha"),
                    self._make_ribbon_btn("Dividir Lote", "split", "batch_split", "Dividir múltiplos PDFs em lote"),
                    self._make_ribbon_btn("Sem Brancas", "trash", "batch_blanks", "Excluir páginas em branco em lote"),
                    self._make_ribbon_btn("Extrair Dados", "form", "batch_extract", "Extrair dados de formulários/texto em lote"),
                ]
            )
        )

    def _on_tab_changed(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        if not self.strip_container.isVisible():
            self.strip_container.setVisible(True)
            self._update_collapse_icon()

    def _toggle_collapse(self) -> None:
        vis = not self.strip_container.isVisible()
        self.strip_container.setVisible(vis)
        self._update_collapse_icon()

    def _update_collapse_icon(self) -> None:
        ic = "chevron_up" if self.strip_container.isVisible() else "chevron_down"
        self.btn_collapse.setIcon(get_icon(ic, get_icon_color(self._theme), 16))

    def _on_tool_btn_clicked(self, tool_id: str) -> None:
        self.set_active_tool(tool_id)
        self.tool_selected.emit(tool_id)

    def set_active_tool(self, tool_id: str) -> None:
        self._active_tool = tool_id
        for tid, btn in self._tool_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(tid == tool_id)
            btn.blockSignals(False)

    def set_zoom_display(self, zoom_percent: int) -> None:
        self.zoom_combo.blockSignals(True)
        self.zoom_combo.setCurrentText(f"{zoom_percent}%")
        self.zoom_combo.blockSignals(False)

    def _style_file_button(self, theme_name: str) -> None:
        if theme_name == "dark":
            bg, hov = "#2563EB", "#1D4ED8"
        else:
            bg, hov = "#EA580C", "#C2410C"
        self.btn_file.setStyleSheet(
            f"QPushButton {{ background-color:{bg}; color:#FFFFFF; border:none; border-radius:6px; "
            f"padding:5px 14px; font-weight:700; }} QPushButton:hover {{ background-color:{hov}; }}"
        )

    def _style_ofx_button(self, theme_name: str) -> None:
        if theme_name == "dark":
            fg, bg, bdr = "#93C5FD", "transparent", "#334155"
            hov_bg, hov_fg = "#1E293B", "#FFFFFF"
            chk_bg, chk_bdr, chk_fg = "#1E3A8A", "#3B82F6", "#FFFFFF"
            ic_col = "#FFFFFF" if self.btn_ofx.isChecked() else "#60A5FA"
        else:
            fg, bg, bdr = "#C2410C", "#FFF7ED", "#FDBA74"
            hov_bg, hov_fg = "#FFEDD5", "#9A3412"
            chk_bg, chk_bdr, chk_fg = "#EA580C", "#EA580C", "#FFFFFF"
            ic_col = "#FFFFFF" if self.btn_ofx.isChecked() else "#EA580C"
        self.btn_ofx.setIcon(get_icon("ofx", ic_col, 16))
        self.btn_ofx.setStyleSheet(
            f"QToolButton {{ background-color:{bg}; color:{fg}; border:1px solid {bdr}; "
            f"border-radius:7px; padding:4px 11px; margin-left:6px; font-weight:700; font-size:9pt; }} "
            f"QToolButton:hover {{ background-color:{hov_bg}; color:{hov_fg}; }} "
            f"QToolButton:checked {{ background-color:{chk_bg}; border-color:{chk_bdr}; color:{chk_fg}; }}"
        )

    def set_ofx_active(self, active: bool) -> None:
        self.btn_ofx.blockSignals(True)
        self.btn_ofx.setChecked(active)
        self.btn_ofx.blockSignals(False)
        self._style_ofx_button(self._theme)

    def refresh_theme(self, theme_name: str) -> None:
        self._theme = theme_name
        color = get_icon_color(theme_name)
        self._style_file_button(theme_name)
        self._style_ofx_button(theme_name)
        for btn, icon_name in self._icon_refs:
            sz = btn.iconSize().width() or 20
            btn.setIcon(get_icon(icon_name, color, sz))
        self._update_collapse_icon()
        sep_col = "#1E293B" if theme_name == "dark" else "#F1E5DC"
        for sep in self._separators:
            sep.setStyleSheet(f"background-color: {sep_col}; border: none;")

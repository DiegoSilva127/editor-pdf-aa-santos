"""Testes automatizados de interface gráfica (PySide6 headless/offscreen) do Editor de PDF do Diego."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from editor_pdf_diego import APP_NAME
from editor_pdf_diego.ui.batch_dialog import BatchCenterDialog
from editor_pdf_diego.ui.dialogs import AboutDialog, PdfAConvertDialog
from editor_pdf_diego.ui.main_window import MainWindow
from editor_pdf_diego.ui.splash import DiegoSplashScreen


def test_main_window_full_ui_smoke(qtbot, sample_pdf: Path):
    splash = DiegoSplashScreen()
    splash.set_status("Teste")
    splash.close()

    win = MainWindow()
    qtbot.addWidget(win)
    win.show()

    assert APP_NAME == "Editor PDF AA Santos"
    assert APP_NAME in win.windowTitle()
    assert win.ribbon.tab_bar.count() == 8
    assert win.doc_tabs.count() == 1  # Aba Início

    # Valida tema claro (Branco e Laranja) e tema escuro (padrão azul/escuro)
    from editor_pdf_diego.ui.themes import get_theme_qss

    light_qss = get_theme_qss("light")
    dark_qss = get_theme_qss("dark")
    assert "#EA580C" in light_qss and "#FFFFFF" in light_qss
    assert "#2563EB" in dark_qss and "#EA580C" not in dark_qss

    # Interface clean ao iniciar: painéis laterais ocultos e 12 Ferramentas Rápidas com ícones (incluindo PDF/A e Central OFX)
    assert win.left_dock.isVisible() is False
    assert win.right_dock.isVisible() is False
    assert len(win.home_view._tool_cards) == 12
    card_actions = {c.action_id for c in win.home_view._tool_cards}
    assert {"export_pdfa", "open_ofx", "smart_split_pdf", "sign_digital_cert"}.issubset(card_actions)
    for card in win.home_view._tool_cards:
        pm = card.icon_badge.pixmap()
        assert pm is not None and not pm.isNull()

    # Abre documento em nova aba (painéis continuam recolhidos por padrão + barra rápida de ícones visível)
    win.open_pdf_path(str(sample_pdf))
    assert win.doc_tabs.count() == 2
    assert win.left_dock.isVisible() is False
    assert win.right_dock.isVisible() is False
    assert win.current_doc_tab().quick_rail.isVisible() is True
    assert win.current_session() is not None
    assert win.current_session().page_count == 4
    assert win.left_sidebar.thumb_list.count() == 4
    assert win.left_sidebar.bm_tree.topLevelItemCount() == 3

    # Alternar painéis sob demanda por ícone e ocultar automaticamente ao voltar ao Início
    win.dispatch_action("toggle_left_panel")
    win.dispatch_action("toggle_right_panel")
    assert win.left_dock.isVisible() is True
    assert win.right_dock.isVisible() is True
    win.dispatch_action("show_home")
    assert win.left_dock.isVisible() is False
    assert win.right_dock.isVisible() is False
    win.doc_tabs.setCurrentIndex(1)
    win.dispatch_action("toggle_left_panel")
    win.dispatch_action("toggle_right_panel")
    assert win.left_dock.isVisible() is False
    assert win.right_dock.isVisible() is False

    # Alterna temas Claro <-> Escuro sem erro
    win.dispatch_action("toggle_theme")
    assert win.settings.theme == "dark"
    win.dispatch_action("toggle_theme")
    assert win.settings.theme == "light"

    # Alterna modo de ferramentas e testa edição direta inline na página (sem popup!)
    win.set_active_tool("edit_text")
    assert win.current_doc_tab().canvas.active_tool == "edit_text"
    blocks = win.current_doc_tab().canvas._text_block_cache.get(0, [])
    assert len(blocks) >= 1
    win._on_text_block_clicked(0, blocks[0])
    assert win.current_doc_tab().canvas.has_active_inline_editor() is True
    win.current_doc_tab().canvas._inline_widget.editor.setPlainText("Texto Editado Diretamente na Página")
    win.current_doc_tab().canvas.commit_inline_text_edit()
    assert win.current_doc_tab().canvas.has_active_inline_editor() is False
    assert "Texto Editado Diretamente" in win.current_session().extract_page_text(0)
    win.dispatch_action("undo")

    win.dispatch_action("toggle_page_grid")
    assert win.current_doc_tab().view_stack.currentIndex() == 1
    win.dispatch_action("toggle_page_grid")
    assert win.current_doc_tab().view_stack.currentIndex() == 0

    # Barra de busca rápida
    tab = win.current_doc_tab()
    tab.show_search()
    tab.search_input.setText("Diego Silva")
    tab.run_search()
    assert len(tab.search_matches) >= 1

    # Girar página e desfazer via Ribbon
    win.dispatch_action("rotate_right")
    assert win.current_session().doc[0].rotation == 90
    win.dispatch_action("undo")
    assert win.current_session().doc[0].rotation == 0

    # Diálogo de Lote, PDF/A e Sobre
    batch_dlg = BatchCenterDialog(initial_operation="convert", initial_format="pdf/a-2b", parent=win)
    qtbot.addWidget(batch_dlg)
    assert batch_dlg.op_combo.count() == 14
    assert batch_dlg.conv_fmt.currentText() == "pdf/a-2b"

    pdfa_dlg = PdfAConvertDialog(parent=win)
    qtbot.addWidget(pdfa_dlg)
    assert pdfa_dlg.get_values()["standard"] == "PDF/A-2b"
    assert pdfa_dlg.get_values()["ensure_embedded_fonts"] is True

    about_dlg = AboutDialog(parent=win)
    qtbot.addWidget(about_dlg)
    assert APP_NAME in about_dlg.windowTitle()

    # Módulo OFX: único botão "OFX" na navegação principal e 5 sub-abas completas
    assert win.ribbon.btn_ofx.text() == "OFX"
    win.dispatch_action("open_ofx")
    assert win.ribbon.btn_ofx.isChecked() is True
    assert win.left_dock.isVisible() is False
    assert win.right_dock.isVisible() is False

    from editor_pdf_diego.core.ofx import OFXStatement, OFXTransaction, parse_ofx_file, write_ofx_file
    from editor_pdf_diego.ui.ofx_view import OFXWorkspaceWidget
    import datetime as _dt
    from decimal import Decimal as _Dec

    ofx_widget = win.doc_tabs.currentWidget()
    assert isinstance(ofx_widget, OFXWorkspaceWidget)
    assert ofx_widget.sub_tabs.count() == 5
    sub_titles = [ofx_widget.sub_tabs.tabText(i) for i in range(5)]
    assert sub_titles == [
        "PDF para OFX",
        "PDF para Excel / CSV",
        "Excel / CSV para OFX",
        "OFX para Excel",
        "Editar OFX",
    ]

    # Carrega PDF na aba principal "PDF para OFX", edita cabeçalho e células, testa validação e baixa OFX editado
    import fitz as _fitz
    import tempfile as _tf

    with _tf.TemporaryDirectory() as td:
        tmp_dir = Path(td)
        asaas_pdf = tmp_dir / "extrato_asaas.pdf"
        _d = _fitz.open()
        _p = _d.new_page(width=595, height=842)
        _p.insert_text((40, 42), "Asaas Gestão Financeira Instituição de Pagamento S.A.", fontsize=10)
        _p.insert_text((40, 58), "CNPJ: 19.540.550/0001-21   Agência: 0001   Conta: 5464886-0", fontsize=9)
        _p.insert_text((40, 92), "Saldo inicial: R$ 9,29   Saldo final: R$ 90,39", fontsize=9)
        _p.insert_text((40, 122), "Data", fontsize=8.5)
        _p.insert_text((130, 122), "Movimentações", fontsize=8.5)
        _p.insert_text((470, 122), "Valor", fontsize=8.5)
        _p.insert_text((40, 152), "03/06/2026", fontsize=8.5)
        _p.insert_text((130, 152), "Cobrança recebida fatura 795241058", fontsize=8.5)
        _p.insert_text((470, 152), "R$ 1.351,31", fontsize=8.5)
        _p.insert_text((40, 182), "10/06/2026", fontsize=8.5)
        _p.insert_text((130, 182), "Transação via Pix fornecedor", fontsize=8.5)
        _p.insert_text((470, 182), "R$ -1.270,21", fontsize=8.5)
        _d.save(str(asaas_pdf))
        _d.close()

        pdf_tab = ofx_widget.tab_pdf_to_ofx
        pdf_tab._on_files_added([str(asaas_pdf)])

        # Área de upload recolhe automaticamente após carregar e botão Baixar OFX fica visível
        assert pdf_tab.drop_zone.isVisible() is False
        assert pdf_tab.btn_export_primary.isVisible() is True
        assert pdf_tab.table.rowCount() == 2

        # Edita cabeçalho completo da conta
        pdf_tab.meta_bar.ed_bank_id.setText("341")
        pdf_tab.meta_bar.ed_bank_name.setText("Banco Editado")
        pdf_tab.meta_bar.ed_branch.setText("0447")
        pdf_tab.meta_bar.ed_acct.setText("0016867-5")
        pdf_tab.meta_bar.cmb_acct_type.setCurrentIndex(1)  # SAVINGS
        pdf_tab.meta_bar.cmb_currency.setCurrentText("BRL")
        pdf_tab.meta_bar.ed_dt_start.setText("01/06/2026")
        pdf_tab.meta_bar.ed_dt_end.setText("30/06/2026")

        # Edita descrição e valor diretamente na tabela e verifica recálculo automático de KPIs
        pdf_tab.table.item(0, 1).setText("RECEBIMENTO EDITADO NA TELA")
        pdf_tab.table.item(0, 3).setText("2.000,00")
        assert "2.000,00" in pdf_tab.kpi_bar.kpi_credits.lbl_value.text()

        # Adiciona lançamento manual e verifica erro amigável quando valor está zerado
        pdf_tab._add_manual_row()
        assert pdf_tab.table.rowCount() == 3
        ok_bad, err_msg = pdf_tab.export_current_to_path(str(tmp_dir / "falha.ofx"))
        assert ok_bad is False
        assert "Linha 3" in err_msg

        # Preenche o lançamento manual e baixa o OFX final com os dados editados
        pdf_tab.table.item(2, 0).setText("15/06/2026")
        pdf_tab.table.item(2, 1).setText("TARIFA MANUAL")
        pdf_tab.table.item(2, 3).setText("-50,00")
        out_ofx = tmp_dir / "extrato_editado.ofx"
        ok_good, saved_path = pdf_tab.export_current_to_path(str(out_ofx))
        assert ok_good is True
        assert Path(saved_path).exists()

        reloaded = parse_ofx_file(saved_path)
        assert reloaded.bank_id == "341"
        assert reloaded.branch_id == "0447"
        assert reloaded.acct_id == "0016867-5"
        assert reloaded.acct_type == "SAVINGS"
        assert reloaded.count == 3
        assert reloaded.total_credits == _Dec("2000.00")
        assert reloaded.transactions[0].memo == "RECEBIMENTO EDITADO NA TELA"
        assert reloaded.transactions[2].memo == "TARIFA MANUAL"
        assert reloaded.transactions[2].amount == _Dec("-50.00")

    # Carrega extrato no Editor OFX, altera lançamento, inverte sinal e gera OFX válido
    demo_stmt = OFXStatement(
        bank_id="341",
        bank_name="Itaú Unibanco S.A.",
        branch_id="8552",
        acct_id="99840-6",
        transactions=[
            OFXTransaction(date=_dt.date(2026, 6, 1), amount=_Dec("1000.00"), memo="PIX RECEBIDO"),
            OFXTransaction(date=_dt.date(2026, 6, 2), amount=_Dec("-250.00"), memo="BOLETO PAGO"),
        ],
    )
    demo_stmt.assign_unique_fitids(force=True)
    ofx_widget.open_in_editor(demo_stmt)
    assert ofx_widget.sub_tabs.currentIndex() == 4
    editor_tab = ofx_widget.tab_edit_ofx
    assert editor_tab.table.rowCount() == 2
    editor_tab.table.item(0, 1).setText("PIX CLIENTE EDITADO")
    editor_tab.table.selectRow(1)
    editor_tab.invert_selected_signs()
    edited_stmt = editor_tab.build_statement(force_fitids=True)
    assert edited_stmt.transactions[0].memo == "PIX CLIENTE EDITADO"
    assert edited_stmt.transactions[1].amount == _Dec("250.00")

    # Alterna temas com a aba OFX aberta
    win.dispatch_action("toggle_theme")
    assert win.settings.theme == "dark"
    win.dispatch_action("toggle_theme")
    assert win.settings.theme == "light"

    win.close()


def test_canvas_free_drag_move_text_block_and_inline_grip(qtbot, sample_pdf: Path):
    """Valida na interface real (PDFCanvasView): clique rápido edita, arraste >=5px move livremente, e alça ✥ do editor inline reposiciona o campo."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    win = MainWindow()
    qtbot.addWidget(win)
    win.show()
    win.open_pdf_path(str(sample_pdf))
    win.set_active_tool("edit_text")

    canvas = win.current_doc_tab().canvas
    page_info = canvas._page_layouts[0]
    blocks = canvas._text_block_cache.get(0, [])
    assert len(blocks) >= 1
    blk = blocks[0]
    orig_rect = blk.rect

    # 1) Simula arraste de +60px horizontal e +40px vertical direto sobre o quadrado azul -> deve mover o bloco (sem abrir editor)
    sr = canvas._pdf_rect_to_scene(page_info, blk.rect)
    start_view = QPointF(canvas.mapFromScene(sr.center()))
    end_view = QPointF(start_view.x() + 60.0, start_view.y() + 40.0)

    ev_press = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        start_view,
        start_view,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    ev_move = QMouseEvent(
        QEvent.Type.MouseMove,
        end_view,
        end_view,
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    ev_release = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        end_view,
        end_view,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )

    canvas.mousePressEvent(ev_press)
    canvas.mouseMoveEvent(ev_move)
    assert canvas._moving_block_active is True
    assert canvas._move_ghost_rect is not None
    canvas.mouseReleaseEvent(ev_release)

    assert canvas.has_active_inline_editor() is False
    blocks_moved = canvas._text_block_cache.get(0, [])
    moved_match = [b for b in blocks_moved if b.text == blk.text]
    assert len(moved_match) >= 1
    assert moved_match[0].rect[0] > orig_rect[0] + 20.0
    assert moved_match[0].rect[1] > orig_rect[1] + 10.0

    # 2) Testa alça ✥ de movimentação dentro do editor inline aberto
    win._on_text_block_clicked(0, moved_match[0])
    assert canvas.has_active_inline_editor() is True
    before_target = canvas._inline_context[2]
    canvas._inline_widget.moved_by_view_delta.emit(30.0, 20.0)
    after_target = canvas._inline_context[2]
    assert after_target[0] > before_target[0] + 10.0
    assert after_target[1] > before_target[1] + 5.0
    canvas.cancel_inline_text_edit()

    win.close()


def test_v105_canvas_snap_empty_click_shortcuts_images_pdfa_and_ofx(qtbot, sample_pdf: Path, tmp_path: Path):
    """Valida todas as melhorias da v1.0.5 na UI real: snap magnético, clique em espaço vazio, atalhos inline, imagens no canvas, Validar PDF/A e upgrades OFX."""
    import fitz as _fitz
    from PIL import Image as _Image
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QKeyEvent, QMouseEvent
    from editor_pdf_diego.core import edit_engine
    from editor_pdf_diego.core.ofx import parse_ofx_file

    win = MainWindow()
    qtbot.addWidget(win)
    win.show()

    # 1) Botão "Validar PDF/A" presente na aba Converter da Ribbon
    assert any(btn.text() == "Validar PDF/A" for btn, _ in win.ribbon._icon_refs)

    win.open_pdf_path(str(sample_pdf))
    win.set_active_tool("edit_text")
    canvas = win.current_doc_tab().canvas
    page_info = canvas._page_layouts[0]
    blocks = canvas._text_block_cache.get(0, [])
    assert len(blocks) >= 2

    # 2) Guias magnéticas de alinhamento (_snap_rect_to_peers): alinha a 2pt de outro bloco
    peer = blocks[1]
    cand = (peer.rect[0] + 2.0, peer.rect[1] + 40.0, peer.rect[0] + 82.0, peer.rect[1] + 54.0)
    snapped, guides = canvas._snap_rect_to_peers(page_info, cand)
    assert abs(snapped[0] - peer.rect[0]) <= 0.1
    assert len(guides) >= 1

    # 3) Clique em espaço vazio no modo Editar abre editor inline herdando fonte do PDF e insere texto
    canvas.point_clicked.emit(0, (350.0, 620.0))
    assert canvas.has_active_inline_editor() is True
    assert canvas._inline_context[1] is None  # old_rect None => novo texto
    canvas._inline_widget.editor.setPlainText("Observação Livre no PDF")
    canvas.commit_inline_text_edit()
    assert "Observação Livre no PDF" in win.current_session().extract_page_text(0)

    # 4) Atalhos do editor inline: Alt+Seta (ajuste fino 1pt), Duplicar (Ctrl+D / ⧉) e Excluir (Ctrl+Del / 🗑)
    obs_blk = next(b for b in canvas._text_block_cache.get(0, []) if "Observação Livre" in b.text)
    win._on_text_block_clicked(0, obs_blk)
    assert canvas.has_active_inline_editor() is True
    t_before = canvas._inline_context[2]
    ev_nudge = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.AltModifier)
    canvas._inline_widget.eventFilter(canvas._inline_widget.editor, ev_nudge)
    assert canvas._inline_context[2][0] > t_before[0]

    # Duplicar bloco
    canvas._inline_widget.duplicate_requested.emit(canvas._inline_widget.get_payload())
    dup_matches = [b for b in canvas._text_block_cache.get(0, []) if "Observação Livre" in b.text]
    assert len(dup_matches) == 2

    # Excluir um dos blocos duplicados
    win._on_text_block_clicked(0, dup_matches[0])
    canvas._inline_widget.delete_requested.emit()
    rem_matches = [b for b in canvas._text_block_cache.get(0, []) if "Observação Livre" in b.text]
    assert len(rem_matches) == 1

    # 5) Seleção, redimensionamento por canto e exclusão por tecla Delete de imagem/assinatura no canvas
    sig_png = tmp_path / "logo_ui.png"
    _Image.new("RGBA", (100, 50), (234, 88, 12, 255)).save(str(sig_png))
    edit_engine.insert_image(win.current_session(), 0, str(sig_png), (80.0, 500.0, 180.0, 550.0), keep_proportion=False)
    win._refresh_current_document()
    page_info = canvas._page_layouts[0]
    img_entries = canvas._image_rects_cache.get(0, [])
    assert len(img_entries) >= 1
    xref, irec = img_entries[-1]

    # Clique na imagem seleciona e exibe alças de canto
    img_sr = canvas._pdf_rect_to_scene(page_info, irec)
    click_view = QPointF(canvas.mapFromScene(img_sr.center()))
    canvas.mousePressEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            click_view,
            click_view,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    canvas.mouseReleaseEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            click_view,
            click_view,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert canvas._selected_image is not None
    assert canvas._selected_image[1] == xref

    # Arrasta alça inferior direita (br) +40px para redimensionar proporcionalmente
    br_view = QPointF(canvas.mapFromScene(img_sr.bottomRight()))
    br_end = QPointF(br_view.x() + 40.0, br_view.y() + 20.0)
    canvas.mousePressEvent(
        QMouseEvent(QEvent.Type.MouseButtonPress, br_view, br_view, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    )
    canvas.mouseMoveEvent(
        QMouseEvent(QEvent.Type.MouseMove, br_end, br_end, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    )
    canvas.mouseReleaseEvent(
        QMouseEvent(QEvent.Type.MouseButtonRelease, br_end, br_end, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    )
    resized_imgs = canvas._image_rects_cache.get(0, [])
    assert len(resized_imgs) >= 1
    new_xref, new_irec = resized_imgs[-1]
    assert (new_irec[2] - new_irec[0]) > (irec[2] - irec[0]) + 10.0

    # Seleciona novamente e apaga com tecla Delete
    page_info = canvas._page_layouts[0]
    canvas._select_image_overlay(page_info, new_xref, new_irec)
    canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier))
    assert all(x != new_xref for x, _ in canvas._image_rects_cache.get(0, []))

    # 6) Upgrades OFX na UI: filtro ao vivo sem perder linhas ocultas, padronização MEMO e Unificar em 1 OFX
    win.dispatch_action("open_ofx")
    ofx_widget = win.doc_tabs.currentWidget()
    pdf_tab = ofx_widget.tab_pdf_to_ofx

    def _make_asaas(fname: str, day1: str, day2: str, open_b: str, close_b: str) -> Path:
        p = tmp_path / fname
        d = _fitz.open()
        pg = d.new_page(width=595, height=842)
        pg.insert_text((40, 42), "Asaas Gestão Financeira Instituição de Pagamento S.A.", fontsize=10)
        pg.insert_text((40, 58), "CNPJ: 19.540.550/0001-21   Agência: 0001   Conta: 5464886-0", fontsize=9)
        pg.insert_text((40, 92), f"Saldo inicial: R$ {open_b}   Saldo final: R$ {close_b}", fontsize=9)
        pg.insert_text((40, 122), "Data", fontsize=8.5)
        pg.insert_text((130, 122), "Movimentações", fontsize=8.5)
        pg.insert_text((470, 122), "Valor", fontsize=8.5)
        pg.insert_text((40, 152), day1, fontsize=8.5)
        pg.insert_text((130, 152), "Pix recebido - João & Cia", fontsize=8.5)
        pg.insert_text((470, 152), "R$ 500,00", fontsize=8.5)
        pg.insert_text((40, 182), day2, fontsize=8.5)
        pg.insert_text((130, 182), "Pagamento de boleto - Energia", fontsize=8.5)
        pg.insert_text((470, 182), "R$ -200,00", fontsize=8.5)
        d.save(str(p))
        d.close()
        return p

    pdf_mai = _make_asaas("asaas_05_2026.pdf", "05/05/2026", "12/05/2026", "100,00", "400,00")
    pdf_jun = _make_asaas("asaas_06_2026.pdf", "03/06/2026", "10/06/2026", "400,00", "700,00")
    pdf_tab._on_files_added([str(pdf_mai), str(pdf_jun)])

    # Selo de saldo conferido no seletor de arquivos e botão "Unificar em 1 OFX" visível
    assert "✔ saldo" in pdf_tab.file_combo.itemText(0)
    assert pdf_tab.btn_export_merged.isVisible() is True

    # Filtro ao vivo oculta visualmente 1 linha, mas exportação continua gravando TODAS as 2 linhas
    pdf_tab.ed_filter.setText("Energia")
    assert pdf_tab.table.isRowHidden(0) is True
    assert pdf_tab.table.isRowHidden(1) is False
    out_single = tmp_path / "com_filtro.ofx"
    ok_s, saved_s = pdf_tab.export_current_to_path(str(out_single))
    assert ok_s is True
    assert parse_ofx_file(saved_s).count == 2
    pdf_tab.ed_filter.clear()

    # Padronizar MEMO (Domínio Sistemas: maiúsculas sem acento e sem prefixo redundante)
    pdf_tab.table.standardize_all_memos(uppercase=True, strip_accents=True, remove_redundant_prefixes=True)
    assert pdf_tab.table.item(0, 1).text() == "JOAO E CIA"
    assert pdf_tab.table.item(1, 1).text() == "ENERGIA"

    # Unificar em 1 OFX consolidado (Maio + Junho = 4 lançamentos)
    out_merged = tmp_path / "unificado_mai_jun.ofx"
    ok_m, saved_m = pdf_tab.export_merged_to_path(str(out_merged))
    assert ok_m is True
    merged_parsed = parse_ofx_file(saved_m)
    assert merged_parsed.count == 4
    assert len({t.fitid for t in merged_parsed.transactions}) == 4

    win.close()


def test_canvas_text_box_direct_resize_and_inline_resize(qtbot, tmp_path: Path):
    """Valida redimensionamento de caixa de texto direto nas alças do canvas (reflow + Shift fonte) e dentro do editor inline."""
    import fitz as _fitz
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    pdf_path = tmp_path / "resize_box_demo.pdf"
    doc = _fitz.open()
    pg = doc.new_page(width=595, height=842)
    pg.insert_text(
        (50, 120),
        "Observacao longa de teste para validar quebra automatica ao redimensionar caixa",
        fontsize=11.0,
        fontname="helv",
    )
    doc.save(str(pdf_path))
    doc.close()

    win = MainWindow()
    qtbot.addWidget(win)
    win.show()
    win.open_pdf_path(str(pdf_path))
    win.set_active_tool("edit_text")

    canvas = win.current_doc_tab().canvas
    page_info = canvas._page_layouts[0]
    blocks = canvas._text_block_cache.get(0, [])
    assert len(blocks) == 1
    blk = blocks[0]
    orig_w = blk.rect[2] - blk.rect[0]
    orig_h = blk.rect[3] - blk.rect[1]
    assert orig_w > 280.0

    # 1) Passa o mouse sobre o quadrado azul -> exibe alças de redimensionamento
    sr = canvas._pdf_rect_to_scene(page_info, blk.rect)
    hover_view = QPointF(canvas.mapFromScene(sr.center()))
    canvas.mouseMoveEvent(
        QMouseEvent(
            QEvent.Type.MouseMove,
            hover_view,
            hover_view,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert canvas._hovered_block is not None
    assert len(canvas._hover_handle_items) >= 3

    # 2) Arrasta a alça direita/canto inferior direito (br) para esquerda (-180px) -> estreita a caixa e refaz quebra de linha
    br_view = QPointF(canvas.mapFromScene(sr.bottomRight()))
    br_narrow = QPointF(br_view.x() - 180.0, br_view.y() + 28.0)
    canvas.mousePressEvent(
        QMouseEvent(QEvent.Type.MouseButtonPress, br_view, br_view, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    )
    assert canvas._resizing_block_state is not None
    canvas.mouseMoveEvent(
        QMouseEvent(QEvent.Type.MouseMove, br_narrow, br_narrow, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    )
    canvas.mouseReleaseEvent(
        QMouseEvent(QEvent.Type.MouseButtonRelease, br_narrow, br_narrow, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    )

    blocks_after = canvas._text_block_cache.get(0, [])
    assert len(blocks_after) == 1
    nb = blocks_after[0]
    assert (nb.rect[2] - nb.rect[0]) < orig_w - 80.0
    assert (nb.rect[3] - nb.rect[1]) > orig_h * 1.5

    # 3) Arrasta canto inferior direito segurando Shift -> escala proporcionalmente caixa + tamanho da fonte
    page_info = canvas._page_layouts[0]
    sr2 = canvas._pdf_rect_to_scene(page_info, nb.rect)
    br2_view = QPointF(canvas.mapFromScene(sr2.bottomRight()))
    br2_big = QPointF(br2_view.x() + 90.0, br2_view.y() + 40.0)
    canvas.mousePressEvent(
        QMouseEvent(QEvent.Type.MouseButtonPress, br2_view, br2_view, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier)
    )
    canvas.mouseMoveEvent(
        QMouseEvent(QEvent.Type.MouseMove, br2_big, br2_big, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier)
    )
    canvas.mouseReleaseEvent(
        QMouseEvent(QEvent.Type.MouseButtonRelease, br2_big, br2_big, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.ShiftModifier)
    )
    blocks_scaled = canvas._text_block_cache.get(0, [])
    assert len(blocks_scaled) == 1
    assert blocks_scaled[0].font_size > nb.font_size + 1.5

    # 4) Redimensionamento ao vivo dentro do editor inline aberto
    win._on_text_block_clicked(0, blocks_scaled[0])
    assert canvas.has_active_inline_editor() is True
    w_before = canvas._inline_context[2][2] - canvas._inline_context[2][0]
    canvas._inline_widget.resized_by_view_delta.emit(100.0, 24.0)
    w_after = canvas._inline_context[2][2] - canvas._inline_context[2][0]
    assert w_after > w_before + 40.0
    assert canvas._inline_widget.get_payload()["box_resized"] is True
    canvas.commit_inline_text_edit()
    assert canvas.has_active_inline_editor() is False

    win.close()


def test_v106_context_menu_ctrl_v_multiselect_zoom_slider_thumbs_and_ofx_dups(qtbot, sample_pdf: Path, tmp_path: Path, monkeypatch):
    """Valida todas as melhorias da v1.0.6 na interface real."""
    monkeypatch.setenv("EDITOR_PDF_AA_SANTOS_DATA_DIR", str(tmp_path / "ui_appdata"))
    import datetime as _dt
    from decimal import Decimal as _Dec
    from PIL import Image as _Image
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QApplication
    from editor_pdf_diego.core.ofx import OFXStatement, OFXTransaction
    from editor_pdf_diego.ui.dialogs import FavoriteStampsDialog, SmartSplitDialog

    win = MainWindow()
    qtbot.addWidget(win)
    win.show()
    win.open_pdf_path(str(sample_pdf))
    win.set_active_tool("edit_text")

    tab = win.current_doc_tab()
    canvas = tab.canvas
    page_info = canvas._page_layouts[0]
    blocks = canvas._text_block_cache.get(0, [])
    assert len(blocks) >= 2

    # 1) Menu de botão direito sobre bloco de texto e área vazia
    blk_sr = canvas._pdf_rect_to_scene(page_info, blocks[0].rect)
    menu_blk = canvas.build_context_menu(blk_sr.center())
    assert menu_blk is not None
    blk_labels = [a.text() for a in menu_blk.actions()]
    assert "Editar texto" in blk_labels and "Duplicar bloco" in blk_labels and "Excluir bloco" in blk_labels

    empty_scene = page_info.scene_rect.bottomRight() - (blk_sr.bottomRight() - blk_sr.topLeft()) * 0.1
    menu_empty = canvas.build_context_menu(
        canvas._pdf_rect_to_scene(page_info, (480.0, 740.0, 500.0, 760.0)).center()
    )
    assert menu_empty is not None
    empty_labels = [a.text() for a in menu_empty.actions()]
    assert "Colar imagem ou texto (Ctrl+V)" in empty_labels
    assert "Aplicar carimbo favorito" in empty_labels

    # 2) Seleção múltipla (Ctrl+Clique simulado) + Alinhar selecionados
    canvas._toggle_block_in_selection(0, blocks[0])
    canvas._toggle_block_in_selection(0, blocks[1])
    assert len(canvas.get_selected_blocks(0)) == 2
    menu_multi = canvas.build_context_menu(blk_sr.center())
    assert menu_multi is not None
    assert any("Alinhar selecionados" in a.text() for a in menu_multi.actions())
    win._on_text_blocks_align_requested(0, canvas.get_selected_blocks(0), "left")
    win.dispatch_action("undo")

    # 3) Colar imagem e texto direto na página via Ctrl+V
    cb = QApplication.clipboard()
    qimg = QImage(80, 40, QImage.Format.Format_ARGB32)
    qimg.fill(QColor("#EA580C"))
    cb.setImage(qimg)
    imgs_before = len(canvas._image_rects_cache.get(0, []))
    assert win._paste_clipboard_to_current_page() is True
    assert len(canvas._image_rects_cache.get(0, [])) == imgs_before + 1

    cb.setText("Texto Colado Via CtrlV")
    assert win._paste_clipboard_to_current_page() is True
    assert "Texto Colado Via CtrlV" in win.current_session().extract_page_text(0)

    # 4) Slider de Zoom no rodapé sincronizado com canvas + atalho zoom_100
    win.zoom_slider.setValue(150)
    assert abs(canvas.zoom - 1.5) <= 0.02
    assert win.lbl_zoom_status.text() == "150%"
    win.dispatch_action("zoom_100")
    assert win.zoom_slider.value() == 100

    # 5) Arrastar arquivo de imagem externo nas miniaturas insere nova página na posição exata
    extra_png = tmp_path / "pagina_extra.png"
    _Image.new("RGB", (200, 260), (250, 250, 250)).save(str(extra_png))
    pages_before = win.current_session().page_count
    win.left_sidebar.external_files_dropped.emit([str(extra_png)], 1)
    assert win.current_session().page_count == pages_before + 1

    # 6) Auto-save grava rascunho para aba modificada e limpa ao fechar
    assert win.run_autosave_now() >= 1
    win._clear_tab_autosave(tab)

    # 7) Diálogos de Divisão Inteligente e Carimbos Favoritos
    ss_dlg = SmartSplitDialog(win.current_session(), parent=win)
    qtbot.addWidget(ss_dlg)
    assert ss_dlg.preview_table.rowCount() == win.current_session().page_count

    fav_dlg = FavoriteStampsDialog(win.settings, parent=win)
    qtbot.addWidget(fav_dlg)
    assert fav_dlg.list_w.count() >= 4

    # 8) OFX UI: detector de duplicidades + remoção 1-clique + regras De->Para
    win.dispatch_action("open_ofx")
    ofx_w = win.doc_tabs.currentWidget()
    stmt = OFXStatement(
        bank_id="341",
        bank_name="Itaú",
        acct_id="12345-6",
        transactions=[
            OFXTransaction(date=_dt.date(2026, 6, 1), amount=_Dec("-100.00"), memo="PIX TRANSF ENERGIA"),
            OFXTransaction(date=_dt.date(2026, 6, 1), amount=_Dec("-100.00"), memo="pix transf energia"),
            OFXTransaction(date=_dt.date(2026, 6, 2), amount=_Dec("500.00"), memo="PIX TRANSF CLIENTE"),
        ],
    )
    ofx_w.open_in_editor(stmt)
    ed_tab = ofx_w.tab_edit_ofx
    assert ed_tab.table.highlight_duplicates() == [1]
    assert ed_tab.table.remove_duplicate_rows() == 1
    assert ed_tab.table.rowCount() == 2
    assert ed_tab.table.apply_replacement_rules([{"find": "PIX TRANSF", "replace": "PIX", "regex": False}]) == 2
    assert ed_tab.table.item(0, 1).text() == "PIX ENERGIA"

    win.close()


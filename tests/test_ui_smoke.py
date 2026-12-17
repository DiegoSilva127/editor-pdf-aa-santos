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

    # Interface clean ao iniciar: painéis laterais ocultos e 9 Ferramentas Rápidas com ícones (incluindo PDF/A)
    assert win.left_dock.isVisible() is False
    assert win.right_dock.isVisible() is False
    assert len(win.home_view._tool_cards) == 9
    assert any(c.action_id == "export_pdfa" for c in win.home_view._tool_cards)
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

"""Testes automatizados completos para todos os motores PDF do Editor de PDF do Diego."""

from __future__ import annotations

import json
from pathlib import Path

import fitz
import openpyxl
import pytest
from docx import Document as DocxDocument
from pptx import Presentation

from editor_pdf_diego.core import (
    annot_engine,
    batch_engine,
    compare_engine,
    convert_engine,
    edit_engine,
    form_engine,
    ocr_engine,
    page_engine,
    security_engine,
)
from editor_pdf_diego.core.document_engine import (
    InvalidPasswordError,
    PDFDocumentSession,
    PasswordRequiredError,
)


# ======================================================================
# 1. DOCUMENTO, UNDO/REDO, MARCADORES, BUSCA, ANEXOS E PORTFÓLIO
# ======================================================================
def test_document_session_metadata_bookmarks_search_undo_and_attachments(sample_pdf: Path, tmp_path: Path):
    sess = PDFDocumentSession.open(str(sample_pdf))
    try:
        assert sess.page_count == 4
        assert not sess.is_scanned_document()

        # Renderização de página e miniatura
        rendered = sess.render_page(0, zoom=1.0, dpi=72)
        assert rendered.width > 400 and rendered.height > 600
        thumb = sess.render_thumbnail(0, max_width=120)
        assert 100 <= thumb.width <= 130

        # Metadados
        sess.set_metadata(title="Novo Título Diego", author="Diego Teste", keywords="pdf, editor")
        md = sess.get_metadata()
        assert md.title == "Novo Título Diego"
        assert md.author == "Diego Teste"
        assert len(md.fonts) >= 1

        # Marcadores + Undo/Redo
        initial_bm = len(sess.get_bookmarks())
        sess.add_bookmark("Seção Extra", page_number=4, level=1)
        assert len(sess.get_bookmarks()) == initial_bm + 1
        assert sess.undo() is True
        assert len(sess.get_bookmarks()) == initial_bm
        assert sess.redo() is True
        assert len(sess.get_bookmarks()) == initial_bm + 1

        # Pesquisa
        matches = sess.search_text("Diego Silva")
        assert len(matches) >= 1
        assert matches[0].page_index == 0

        # Pesquisa em pasta
        folder_matches = PDFDocumentSession.search_in_folder(str(sample_pdf.parent), "Caneta Azul")
        assert any(m.page_index == 1 for m in folder_matches)

        # Anexos embutidos
        note_file = tmp_path / "anexo.txt"
        note_file.write_text("Conteúdo anexado", encoding="utf-8")
        att_name = sess.add_attachment(str(note_file), desc="Arquivo de teste")
        assert any(a["name"] == att_name for a in sess.list_attachments())
        extracted = tmp_path / "anexo_extraido.txt"
        sess.extract_attachment(att_name, str(extracted))
        assert extracted.read_text(encoding="utf-8") == "Conteúdo anexado"
        sess.delete_attachment(att_name)
        assert not any(a["name"] == att_name for a in sess.list_attachments())

        # Salvar limpo sem marca d'água
        saved_copy = tmp_path / "salvo_limpo.pdf"
        sess.save(str(saved_copy))
        assert saved_copy.exists() and saved_copy.stat().st_size > 1000
    finally:
        sess.close()

    # Portfólio de PDF
    portfolio_out = tmp_path / "portfolio.pdf"
    PDFDocumentSession.create_portfolio([str(sample_pdf), str(note_file)], str(portfolio_out), title="Meu Portfólio")
    ps = PDFDocumentSession.open(str(portfolio_out))
    try:
        assert len(ps.list_attachments()) == 2
    finally:
        ps.close()


# ======================================================================
# 2. EDIÇÃO: TEXTO, IMAGENS, LINKS, MARCA D'ÁGUA, FUNDO, CABEÇALHO E BATES
# ======================================================================
def test_edit_engine_full_workflow(sample_pdf: Path, sample_image: Path, tmp_path: Path):
    sess = PDFDocumentSession.open(str(sample_pdf))
    try:
        # Blocos de texto e edição direta
        blocks = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        assert len(blocks) >= 1
        edit_engine.add_text_box(
            sess,
            0,
            (50, 400, 450, 460),
            "Parágrafo adicionado com acentuação: revisão, ação e solução!",
            font_size=12,
            bold=True,
        )
        assert "solução" in sess.extract_page_text(0)

        # Buscar e substituir
        replaced = edit_engine.search_and_replace_text(sess, "Caneta Azul", "Caneta Preta")
        assert replaced >= 1
        assert "Caneta Preta" in sess.extract_page_text(1)

        # Imagens: listar, extrair, girar e inserir
        imgs = edit_engine.list_page_images(sess, 0)
        assert len(imgs) >= 1
        out_img = tmp_path / "extraida.png"
        edit_engine.extract_image(sess, imgs[0].xref, str(out_img))
        assert out_img.exists()
        edit_engine.transform_image(sess, 0, imgs[0].xref, rotate_deg=90)
        edit_engine.insert_image(sess, 0, str(sample_image), (350, 180, 520, 290))

        # Links
        edit_engine.add_link(sess, 0, (50, 500, 200, 525), "uri", "https://example.org")
        edit_engine.add_link(sess, 0, (50, 535, 200, 560), "goto", 1)
        links = edit_engine.list_links(sess, 0)
        assert len(links) >= 2
        assert edit_engine.delete_link(sess, 0, 0) is True

        # Marca d'água (adicionar e remover)
        edit_engine.add_watermark(sess, text="CONFIDENCIAL", opacity=0.35, angle=45)
        assert "CONFIDENCIAL" in sess.extract_page_text(0)
        removed_wm = edit_engine.remove_watermarks(sess)
        assert removed_wm >= 1

        # Plano de fundo (adicionar e remover)
        edit_engine.add_background(sess, color_rgb=(0.95, 0.97, 1.0), opacity=0.8)
        assert edit_engine.remove_background(sess) >= 1

        # Cabeçalho e Rodapé com macros
        edit_engine.add_header_footer(
            sess,
            top_left="Editor de PDF do Diego",
            bottom_center="Página <<Página>> de <<Total>>",
        )
        assert "Página 1 de 4" in sess.extract_page_text(0)

        # Numeração de Bates
        next_num = edit_engine.add_bates_numbering(sess, prefix="PROC-", digits=5, start_number=10)
        assert next_num == 14
        assert "PROC-00010" in sess.extract_page_text(0)
        assert "PROC-00013" in sess.extract_page_text(3)
    finally:
        sess.close()


# ======================================================================
# 3. ANOTAÇÕES, CARIMBOS, ASSINATURAS VISUAIS, MEDIÇÃO E RESUMO
# ======================================================================
def test_annot_engine_markups_stamps_signatures_and_measurements(sample_pdf: Path, tmp_path: Path):
    sess = PDFDocumentSession.open(str(sample_pdf))
    try:
        # Marcações de texto
        rects = [(50, 50, 250, 68)]
        annot_engine.add_text_markup(sess, 0, "highlight", rects)
        annot_engine.add_text_markup(sess, 0, "underline", [(50, 90, 250, 102)])
        annot_engine.add_text_markup(sess, 0, "strikeout", [(50, 110, 250, 122)])
        annot_engine.add_sticky_note(sess, 0, (480, 70), "Revisar valores do contrato", author="Diego")
        annot_engine.add_freetext_annotation(sess, 0, (350, 380, 530, 440), "Caixa de observação", kind="textbox")
        annot_engine.add_shape_annotation(sess, 0, "rect", (50, 600, 180, 660))
        annot_engine.add_shape_annotation(sess, 0, "arrow", [(200, 620), (320, 660)])
        annot_engine.add_ink_annotation(sess, 0, [[(100, 700), (140, 710), (180, 705)]])

        # Carimbo dinâmico + carimbo personalizado salvo
        annot_engine.add_stamp(sess, 0, (380, 680, 540, 735), stamp_name="APROVADO", dynamic=True, author="Diego")
        custom_path = annot_engine.save_custom_stamp("Selo Diego", text="VERIFICADO", color_rgb_255=(20, 100, 200))
        assert Path(custom_path).exists()
        assert len(annot_engine.list_custom_stamps()) >= 1

        # Assinatura manuscrita / digitada
        sig_png = annot_engine.create_typed_signature_png("Diego Silva")
        sig_saved = annot_engine.save_visual_signature("Diego_Assinatura", sig_png)
        assert Path(sig_saved).exists()
        annot_engine.place_visual_signature(sess, 0, (350, 740, 530, 795), sig_saved)

        # Medição
        dist_val, dist_label = annot_engine.compute_measurement("distance", [(0, 0), (72, 0)], unit="in")
        assert pytest.approx(dist_val, rel=1e-2) == 1.0
        _, area_lbl = annot_engine.add_measurement_annotation(
            sess, 0, "area", [(50, 500), (150, 500), (150, 580), (50, 580)], unit="mm"
        )
        assert "Área:" in area_lbl

        annots = annot_engine.list_annotations(sess)
        assert len(annots) >= 10

        # Exportar/Importar JSON e Resumo PDF
        json_out = tmp_path / "anotacoes.json"
        assert annot_engine.export_annotations_json(sess, str(json_out)) >= 10
        summary_pdf = tmp_path / "resumo_comentarios.pdf"
        annot_engine.export_comments_summary_pdf(sess, str(summary_pdf))
        assert summary_pdf.exists()
    finally:
        sess.close()


# ======================================================================
# 4. ORGANIZAÇÃO DE PÁGINAS (REORDENAR, DIVIDIR, MESCLAR, RECORTAR, FLATTEN)
# ======================================================================
def test_page_engine_operations(sample_pdf: Path, sample_image: Path, tmp_path: Path):
    assert page_engine.parse_page_ranges("1-2, 4", 5) == [0, 1, 3]
    assert page_engine.parse_page_ranges("pares", 5) == [1, 3]
    assert page_engine.parse_page_ranges("ímpares", 5) == [0, 2, 4]

    sess = PDFDocumentSession.open(str(sample_pdf))
    try:
        # Detectar e remover página em branco (página 4 -> índice 3)
        blanks = page_engine.detect_blank_pages(sess)
        assert 3 in blanks
        removed = page_engine.delete_blank_pages(sess)
        assert 3 in removed
        assert sess.page_count == 3

        # Reordenar (Drag-and-Drop)
        page_engine.reorder_pages(sess, [2, 0, 1])
        assert "Formulario Cadastral" in sess.extract_page_text(0)

        # Inserir página em branco e imagem
        page_engine.insert_blank_page(sess, at_index=1)
        assert sess.page_count == 4
        page_engine.insert_pages_from_images(sess, [str(sample_image)], at_index=4)
        assert sess.page_count == 5

        # Girar e Recortar
        page_engine.rotate_pages(sess, [0], 90)
        assert sess.doc[0].rotation == 90
        orig_w = sess.doc[1].rect.width
        page_engine.crop_pages(sess, [1], margins=(30, 30, 30, 30))
        assert sess.doc[1].rect.width < orig_w
        page_engine.reset_crop(sess, [1])
        assert pytest.approx(sess.doc[1].rect.width, abs=1.0) == orig_w

        # Rótulos de página
        page_engine.set_page_labels(sess, [{"startpage": 0, "prefix": "CAP-", "style": "D", "firstpagenum": 1}])
        assert page_engine.get_page_labels(sess)[0] == "CAP-1"

        # Extrair páginas
        extracted_pdf = tmp_path / "extraidas.pdf"
        page_engine.extract_pages(sess, [0, 1], str(extracted_pdf))
        assert fitz.open(str(extracted_pdf)).page_count == 2

        # Flatten
        annot_engine.add_sticky_note(sess, 0, (100, 100), "Anotação a achatar")
        page_engine.flatten_document(sess)
        assert len(list(sess.doc[0].annots() or [])) == 0
    finally:
        sess.close()

    # Dividir por páginas e por marcadores + Mesclar
    split_dir = tmp_path / "split_count"
    parts = page_engine.split_by_page_count(str(sample_pdf), 2, str(split_dir))
    assert len(parts) == 2

    split_bm_dir = tmp_path / "split_bm"
    bm_parts = page_engine.split_by_bookmarks(str(sample_pdf), str(split_bm_dir))
    assert len(bm_parts) == 3

    merged_pdf = tmp_path / "mesclado.pdf"
    page_engine.merge_pdfs([parts[0], parts[1], str(sample_image)], str(merged_pdf), add_bookmarks=True)
    m_doc = fitz.open(str(merged_pdf))
    assert len(m_doc) == 5
    assert len(m_doc.get_toc()) == 3
    m_doc.close()


# ======================================================================
# 5. CONVERSÃO (WORD, EXCEL, PPT, IMAGENS, TXT, HTML, RTF, MD, PDF/A, CRIAR PDF)
# ======================================================================
def test_convert_engine_all_formats(sample_pdf: Path, sample_image: Path, tmp_path: Path):
    # PDF -> Word
    docx_out = tmp_path / "saida.docx"
    convert_engine.pdf_to_word(str(sample_pdf), str(docx_out))
    assert docx_out.exists()
    d = DocxDocument(str(docx_out))
    full_docx_text = "\n".join(p.text for p in d.paragraphs) + "\n".join(
        c.text for t in d.tables for r in t.rows for c in r.cells
    )
    assert "Diego Silva" in full_docx_text
    assert "Caneta Azul" in full_docx_text

    # PDF -> Excel
    xlsx_out = tmp_path / "saida.xlsx"
    convert_engine.pdf_to_excel(str(sample_pdf), str(xlsx_out))
    wb = openpyxl.load_workbook(str(xlsx_out))
    assert "Pagina_2" in wb.sheetnames
    ws2 = wb["Pagina_2"]
    vals = [str(cell.value or "") for row in ws2.iter_rows() for cell in row]
    assert any("Caneta Azul" in v for v in vals)

    # PDF -> PowerPoint
    pptx_out = tmp_path / "saida.pptx"
    convert_engine.pdf_to_powerpoint(str(sample_pdf), str(pptx_out))
    prs = Presentation(str(pptx_out))
    assert len(prs.slides) == 4

    # PDF -> Imagens (individuais e imagem longa)
    img_dir = tmp_path / "imgs"
    imgs = convert_engine.pdf_to_images(str(sample_pdf), str(img_dir), fmt="png", dpi=100, page_indices=[0, 1])
    assert len(imgs) == 2 and all(Path(p).exists() for p in imgs)
    long_imgs = convert_engine.pdf_to_images(str(sample_pdf), str(img_dir), fmt="jpg", dpi=100, page_indices=[0, 1], long_image=True)
    assert len(long_imgs) == 1 and Path(long_imgs[0]).exists()

    # PDF -> TXT, HTML, MD, RTF, PDF/A
    for fn, name in [
        (convert_engine.pdf_to_text, "saida.txt"),
        (convert_engine.pdf_to_html, "saida.html"),
        (convert_engine.pdf_to_markdown, "saida.md"),
        (convert_engine.pdf_to_rtf, "saida.rtf"),
        (convert_engine.pdf_to_pdfa, "saida_pdfa.pdf"),
    ]:
        out_f = tmp_path / name
        fn(str(sample_pdf), str(out_f))
        assert out_f.exists() and out_f.stat().st_size > 100

    # Criar PDF a partir de imagem + txt + docx + xlsx
    txt_in = tmp_path / "nota.txt"
    txt_in.write_text("Linha 1 de criação de PDF\nLinha 2 com acentuação: coração!", encoding="utf-8")
    created_pdf = tmp_path / "criado_multi.pdf"
    convert_engine.create_pdf_from_files([str(sample_image), str(txt_in), str(docx_out), str(xlsx_out)], str(created_pdf))
    c_doc = fitz.open(str(created_pdf))
    assert len(c_doc) >= 4
    c_doc.close()


# ======================================================================
# 6. OCR OFFLINE EM PORTUGUÊS (PDF PESQUISÁVEL + ÁREA DE OCR)
# ======================================================================
def test_ocr_engine_portuguese_searchable_pdf(scanned_portuguese_pdf: Path, tmp_path: Path):
    sess = PDFDocumentSession.open(str(scanned_portuguese_pdf))
    try:
        assert sess.is_scanned_document() is True
        assert sess.extract_page_text(0).strip() == ""

        # Área de OCR na metade superior
        area_text, area_lines = ocr_engine.ocr_area(sess, 0, (0, 0, 595, 160), dpi=220)
        assert len(area_lines) >= 1
        assert "REVIS" in area_text.upper() or "ATEN" in area_text.upper()

        # OCR completo gerando camada invisível pesquisável em Português
        summary = ocr_engine.ocr_document_to_searchable(sess, dpi=220, language="pt", enhance=True)
        assert summary.pages_processed == 1
        assert summary.total_lines >= 2

        # Salva e reabre para confirmar persistência real do texto pesquisável no PDF
        out_ocr = tmp_path / "escaneado_pesquisavel.pdf"
        sess.save(str(out_ocr))
    finally:
        sess.close()

    reopened = PDFDocumentSession.open(str(out_ocr))
    try:
        extracted = reopened.extract_page_text(0)
        assert "Relatório".lower() in extracted.lower() or "Revisão".lower() in extracted.lower()
        assert "São Paulo".lower() in extracted.lower()
        # Verifica busca nativa por texto pesquisável!
        assert len(reopened.search_text("Protocolo")) >= 1
    finally:
        reopened.close()


# ======================================================================
# 7. FORMULÁRIOS INTERATIVOS (ACROFORM CRUD, AUTO-RECONHECIMENTO, EXPORT/IMPORT)
# ======================================================================
def test_form_engine_crud_recognition_and_data_io(sample_pdf: Path, tmp_path: Path):
    sess = PDFDocumentSession.open(str(sample_pdf))
    try:
        # Reconhecimento automático na página 3 (índice 2)
        detected = form_engine.auto_recognize_form_fields(sess, 2)
        assert len(detected) >= 1

        # Criação manual de vários tipos de campo
        form_engine.add_form_field(sess, 2, "text", "cliente_nome", (50, 200, 260, 224), default_value="Diego")
        form_engine.add_form_field(sess, 2, "checkbox", "aceite_contrato", (50, 240, 68, 258), default_value=True)
        form_engine.add_form_field(
            sess, 2, "combobox", "estado_uf", (50, 270, 200, 294), choices=["SP", "RJ", "MG"], default_value="SP"
        )
        form_engine.add_form_field(sess, 2, "date", "data_assinatura", (50, 310, 180, 334), default_value="16/12/2026")
        form_engine.add_form_field(sess, 2, "signature", "campo_assinatura", (50, 350, 260, 410))

        # Alinhar campos
        assert form_engine.align_form_fields(sess, 2, ["cliente_nome", "estado_uf"], "left") == 2

        # Atualizar valor e exportar JSON / CSV / XFDF / XLSX
        assert form_engine.update_form_field_value(sess, "cliente_nome", "Diego Augusto") is True
        json_data = tmp_path / "form.json"
        xfdf_data = tmp_path / "form.xfdf"
        xlsx_data = tmp_path / "form.xlsx"
        form_engine.export_form_data(sess, str(json_data))
        form_engine.export_form_data(sess, str(xfdf_data))
        form_engine.export_form_data(sess, str(xlsx_data))

        parsed = json.loads(json_data.read_text(encoding="utf-8"))
        assert parsed["cliente_nome"] == "Diego Augusto"

        # Limpar e reimportar via XFDF
        form_engine.reset_form_fields(sess)
        flds_after_reset = {f.name: f.value for f in form_engine.list_form_fields(sess)}
        assert flds_after_reset["cliente_nome"] == ""

        assert form_engine.import_form_data(sess, str(xfdf_data)) >= 2
        flds_reimported = {f.name: f.value for f in form_engine.list_form_fields(sess)}
        assert flds_reimported["cliente_nome"] == "Diego Augusto"
    finally:
        sess.close()


# ======================================================================
# 8. SEGURANÇA (AES-256, REDAÇÃO IRREVERSÍVEL, SANITIZAÇÃO, COMPRESSÃO, PKCS#12) E COMPARAÇÃO
# ======================================================================
def test_security_redaction_compression_signing_and_compare(sample_pdf: Path, tmp_path: Path):
    # A) Criptografia AES-256 e remoção de senha
    enc_pdf = tmp_path / "criptografado.pdf"
    security_engine.encrypt_pdf(
        str(sample_pdf),
        str(enc_pdf),
        user_password="senha123",
        owner_password="admin456",
        permissions=security_engine.build_permissions_flags(allow_print_high=False, allow_copy=False),
    )
    with pytest.raises(PasswordRequiredError):
        PDFDocumentSession.open(str(enc_pdf))
    with pytest.raises(InvalidPasswordError):
        PDFDocumentSession.open(str(enc_pdf), password="errada")

    opened_enc = PDFDocumentSession.open(str(enc_pdf), password="senha123")
    assert opened_enc.page_count == 4
    opened_enc.close()

    dec_pdf = tmp_path / "descriptografado.pdf"
    security_engine.remove_pdf_security(str(enc_pdf), str(dec_pdf), password="admin456")
    opened_dec = PDFDocumentSession.open(str(dec_pdf))
    assert not opened_dec.doc.is_encrypted
    opened_dec.close()

    # B) Redação definitiva (Smart Redact CPF e E-mail) — texto deve sumir fisicamente do PDF!
    sess = PDFDocumentSession.open(str(sample_pdf))
    try:
        marked = security_engine.search_and_mark_redactions(
            sess,
            preset_names=["CPF", "E-mail"],
            overlay_text="OCULTADO",
        )
        assert marked >= 2
        assert security_engine.apply_redactions(sess) >= 1
        redacted_pdf = tmp_path / "redigido.pdf"
        sess.save(str(redacted_pdf))
    finally:
        sess.close()

    check_doc = fitz.open(str(redacted_pdf))
    text_after = check_doc[0].get_text("text")
    check_doc.close()
    assert "123.456.789-00" not in text_after
    assert "diego@exemplo.com.br" not in text_after

    # C) Sanitização de dados ocultos
    sess_san = PDFDocumentSession.open(str(sample_pdf))
    try:
        stats = security_engine.remove_hidden_data(sess_san, remove_metadata=True, remove_bookmarks=True)
        assert stats["metadata"] == 1
        assert sess_san.get_metadata().title == ""
        assert len(sess_san.get_bookmarks()) == 0
    finally:
        sess_san.close()

    # D) Compressão
    comp_pdf = tmp_path / "comprimido.pdf"
    comp_res = security_engine.compress_pdf(str(sample_pdf), str(comp_pdf), profile="high")
    assert Path(comp_res.output_path).exists()
    assert comp_res.compressed_bytes > 0

    # E) Assinatura Digital Criptográfica PKCS#12 + Validação
    pfx_path = security_engine.generate_self_signed_pkcs12("Diego Assinante", "cert2026")
    assert Path(pfx_path).exists()
    signed_pdf = tmp_path / "assinado_digital.pdf"
    security_engine.sign_pdf_pkcs12(
        str(sample_pdf),
        str(signed_pdf),
        pfx_path=pfx_path,
        pfx_password="cert2026",
        reason="Aprovação Oficial",
        location="São Paulo, BR",
        visible=True,
    )
    assert signed_pdf.exists()
    sigs = security_engine.validate_pdf_signatures(str(signed_pdf))
    assert len(sigs) == 1
    assert sigs[0].intact is True
    assert "Diego Assinante" in sigs[0].signer_name

    # F) Comparação de dois PDFs (original vs redigido)
    report = compare_engine.compare_pdfs(str(sample_pdf), str(redacted_pdf))
    assert report.total_differences >= 1
    assert report.page_diffs[0].status == "modificada"
    assert report.page_diffs[1].status == "igual"
    cmp_pdf = tmp_path / "comparacao.pdf"
    compare_engine.generate_comparison_report_pdf(report, str(cmp_pdf))
    assert cmp_pdf.exists()


# ======================================================================
# 9. PROCESSAMENTO EM LOTE (BATCH ENGINE)
# ======================================================================
def test_batch_engine_operations(sample_pdf: Path, tmp_path: Path):
    # Copia segundo arquivo para testar fila real em lote
    pdf2 = tmp_path / "documento_teste_2.pdf"
    pdf2.write_bytes(sample_pdf.read_bytes())

    # Lote 1: Numeração de Bates contínua entre os 2 arquivos (4 págs + 4 págs -> 1..8)
    bates_dir = tmp_path / "batch_bates"
    rep_bates = batch_engine.run_batch_operation(
        "bates",
        [str(sample_pdf), str(pdf2)],
        str(bates_dir),
        options={"prefix": "LOTE-", "digits": 4, "start_number": 1},
    )
    assert rep_bates.succeeded == 2 and rep_bates.failed == 0
    doc_b2 = fitz.open(rep_bates.items[1].output_paths[0])
    assert "LOTE-0005" in doc_b2[0].get_text("text")
    doc_b2.close()

    # Lote 2: Conversão em lote para TXT
    conv_dir = tmp_path / "batch_txt"
    rep_conv = batch_engine.run_batch_operation(
        "convert",
        [str(sample_pdf), str(pdf2)],
        str(conv_dir),
        options={"format": "txt"},
    )
    assert rep_conv.succeeded == 2
    assert all(Path(it.output_paths[0]).exists() for it in rep_conv.items)

    # Lote 3: Compressão em lote + exclusão de páginas em branco em lote
    comp_dir = tmp_path / "batch_comp"
    rep_comp = batch_engine.run_batch_operation(
        "compress",
        [str(sample_pdf), str(pdf2)],
        str(comp_dir),
        options={"profile": "medium"},
    )
    assert rep_comp.succeeded == 2

    blank_dir = tmp_path / "batch_blanks"
    rep_blanks = batch_engine.run_batch_operation(
        "delete_blank_pages",
        [str(sample_pdf), str(pdf2)],
        str(blank_dir),
    )
    assert rep_blanks.succeeded == 2
    d_nb = fitz.open(rep_blanks.items[0].output_paths[0])
    assert len(d_nb) == 3
    d_nb.close()

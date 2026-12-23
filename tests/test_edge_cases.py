"""Testes adicionais de casos de borda: remoção de fundo de assinatura, tabelas, OCR->DOCX, Undo multi-etapa e cancelamento em lote."""

from __future__ import annotations

import io
import threading
from pathlib import Path

from PIL import Image, ImageDraw

from editor_pdf_diego.core import (
    annot_engine,
    batch_engine,
    convert_engine,
    edit_engine,
    ocr_engine,
    page_engine,
    security_engine,
)
from editor_pdf_diego.core.document_engine import PDFDocumentSession


def test_signature_white_background_removal():
    img = Image.new("RGB", (200, 80), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.line([(20, 40), (180, 40)], fill=(10, 20, 120), width=5)
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    transparent_png = annot_engine.remove_white_background(buf.getvalue(), threshold=235)
    out = Image.open(io.BytesIO(transparent_png)).convert("RGBA")
    # Borda branca deve ter sido recortada/transparente e o traço central opaco
    alpha_vals = list(out.getchannel("A").getdata())
    assert max(alpha_vals) == 255
    assert out.height < 60  # crop automático removeu margens brancas


def test_multi_step_undo_redo_across_edits_and_pages(sample_pdf: Path):
    sess = PDFDocumentSession.open(str(sample_pdf))
    try:
        assert sess.page_count == 4
        page_engine.insert_blank_page(sess, at_index=0)
        assert sess.page_count == 5

        edit_engine.add_text_box(sess, 0, (40, 40, 300, 90), "Capa Adicionada")
        assert "Capa Adicionada" in sess.extract_page_text(0)

        page_engine.rotate_pages(sess, [0], 180)
        assert sess.doc[0].rotation == 180

        # Desfaz 3 passos consecutivos
        assert sess.undo() is True
        assert sess.doc[0].rotation == 0
        assert sess.undo() is True
        assert "Capa Adicionada" not in sess.extract_page_text(0)
        assert sess.undo() is True
        assert sess.page_count == 4

        # Refaz 2 passos
        assert sess.redo() is True
        assert sess.page_count == 5
        assert sess.redo() is True
        assert "Capa Adicionada" in sess.extract_page_text(0)
    finally:
        sess.close()


def test_extract_tables_and_ocr_export_docx(sample_pdf: Path, scanned_portuguese_pdf: Path, tmp_path: Path):
    tables = convert_engine.extract_tables_from_page(str(sample_pdf), 1)
    assert len(tables) >= 1
    assert any("Caneta Azul" in cell for row in tables[0] for cell in row)

    csv_out = tmp_path / "tabelas.csv"
    assert convert_engine.export_tables_csv(str(sample_pdf), str(csv_out)) >= 1
    assert csv_out.exists()

    ocr_docx = tmp_path / "ocr_extraido.docx"
    summary = ocr_engine.ocr_pdf_export_text(str(scanned_portuguese_pdf), str(ocr_docx), dpi=200)
    assert summary.total_lines >= 2
    assert ocr_docx.exists()


def test_batch_cancellation_and_batch_sign(sample_pdf: Path, tmp_path: Path):
    # Testa cancelamento imediato seguro
    ev = threading.Event()
    ev.set()
    rep_cancel = batch_engine.run_batch_operation(
        "compress",
        [str(sample_pdf)],
        str(tmp_path / "canceled"),
        cancel_event=ev,
    )
    assert rep_cancel.cancelled is True
    assert rep_cancel.succeeded == 0

    # Testa assinatura digital criptográfica em lote
    pfx = security_engine.generate_self_signed_pkcs12("Diego Lote", "lote2026")
    sign_dir = tmp_path / "batch_sign"
    rep_sign = batch_engine.run_batch_operation(
        "sign",
        [str(sample_pdf)],
        str(sign_dir),
        options={"pfx_path": pfx, "pfx_password": "lote2026", "reason": "Assinado em Lote"},
    )
    assert rep_sign.succeeded == 1
    signed_out = rep_sign.items[0].output_paths[0]
    sigs = security_engine.validate_pdf_signatures(signed_out)
    assert len(sigs) == 1 and sigs[0].intact is True


def test_garbled_cmap_detection_and_ocr_recovery(scanned_portuguese_pdf: Path):
    # Strings reais de PDFs com mapa /ToUnicode quebrado (ex.: manuais automotivos)
    assert edit_engine.is_garbled_pdf_text("!\"#$%&' ( ) $#**+ ,) ./# (/)01*,) 23 4**.5") is True
    assert edit_engine.is_garbled_pdf_text("I) E-dR; .( M #^d: J\"*',F&/** 72; \" 4*\" , ):(#(/(") is True
    assert edit_engine.is_garbled_pdf_text("Texto com \ufffd falha de unicode") is True

    # Textos válidos em Português, números, moeda, telefone, e-mail e CPF NÃO devem ser marcados como corrompidos
    assert edit_engine.is_garbled_pdf_text("Boa leitura, então, e boa viagem!") is False
    assert edit_engine.is_garbled_pdf_text("Cliente: Diego Silva - CPF: 123.456.789-00") is False
    assert edit_engine.is_garbled_pdf_text("Contato: diego@exemplo.com.br | (11) 98765-4321") is False
    assert edit_engine.is_garbled_pdf_text("R$ 1.250,00") is False
    assert edit_engine.is_garbled_pdf_text("16/12/2026") is False

    # Recuperação automática via OCR quando o bloco possui texto corrompido mas visualmente legível
    sess = PDFDocumentSession.open(str(scanned_portuguese_pdf))
    try:
        fake_garbled_block = edit_engine.EditableTextBlock(
            block_index=0,
            rect=(15.0, 15.0, 580.0, 140.0),
            text="!\"#$%&' ( ) $#**+ ,) ./# (/)01*,)",
            font_name="CustomSubset",
            font_size=14.0,
            color_rgb=(0.0, 0.0, 0.0),
        )
        recovered, used_ocr = edit_engine.recover_block_text_if_garbled(sess, 0, fake_garbled_block, dpi=220)
        assert used_ocr is True
        assert "REVIS" in recovered.upper() or "ATEN" in recovered.upper()
    finally:
        sess.close()


def test_font_preservation_embedded_and_windows_truetype(tmp_path: Path):
    # Mapeamento inteligente de fontes subset/proprietárias preservando família tipográfica
    assert edit_engine.resolve_windows_font_family("ABCDEF+TimesNewRomanPSMT", serif=True) == "Times New Roman"
    assert edit_engine.resolve_windows_font_family("XYZABC+MinionPro-Regular", serif=True) in ("Cambria", "Times New Roman", "Georgia")
    assert edit_engine.resolve_windows_font_family("KLMNOP+DesconhecidaManual", serif=True) == "Times New Roman"
    assert edit_engine.resolve_windows_font_family("QRSTUV+DesconhecidaMono", monospace=True) == "Courier New"

    # Cria PDF com parágrafo em Times New Roman real, edita e valida que a fonte serifada Times New Roman é mantida!
    sess = PDFDocumentSession.create_blank(pages=1)
    try:
        edit_engine.add_text_box(
            sess,
            0,
            (50, 60, 480, 120),
            "Parágrafo original em Times New Roman.",
            font_family="Times New Roman",
            font_size=12.0,
        )
        blocks = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        assert len(blocks) == 1
        blk = blocks[0]
        assert blk.font_name == "Times New Roman"
        assert blk.font_xref > 0

        edit_engine.edit_text_block(
            sess,
            0,
            old_rect=blk.rect,
            new_text="Parágrafo editado mantendo a mesma letra serifada!",
            font_family=blk.font_name,
            font_size=blk.font_size,
            color_rgb=blk.color_rgb,
            bold=blk.bold,
            italic=blk.italic,
            serif=blk.serif,
            monospace=blk.monospace,
            line_height=blk.line_height,
            source_font_xref=blk.font_xref,
            use_embedded_font=True,
        )
        blocks_after = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        assert len(blocks_after) == 1
        assert "mesma letra serifada" in blocks_after[0].text
        assert "times" in blocks_after[0].raw_font_name.lower() or blocks_after[0].font_name == "Times New Roman"
    finally:
        sess.close()


def test_first_line_indented_paragraph_stays_left_and_reflows_cleanly():
    """Regressão: parágrafo de 2 linhas com recuo na 1ª linha e hifenização não pode virar alinhamento à direita nem gerar buracos."""
    # Simula exatamente um parágrafo com recuo de 1ª linha (x0=65..500) e 2ª linha alinhada à esquerda (x0=50..240)
    fake_lines = [
        {"bbox": (65.0, 100.0, 500.0, 112.0)},
        {"bbox": (50.0, 114.0, 240.0, 126.0)},
    ]
    block_bbox = (50.0, 100.0, 500.0, 126.0)
    align, indent = edit_engine._infer_block_alignment_and_indent(fake_lines, block_bbox)
    assert align == "left"
    assert 14.0 <= indent <= 16.0

    reflowed = edit_engine._reflow_paragraph_lines(
        fake_lines,
        [
            "Para assegurar a qualidade e o perfeito funcionamento do veículo, recomendamos instalar somente acessórios genu-",
            "ínos, à disposição na Rede de Assistência Fiat.",
        ],
        block_bbox,
    )
    assert "genuínos, à disposição" in reflowed
    assert "\n" not in reflowed

    # Testa o fluxo completo de edição preservando alinhamento à esquerda + recuo de 1ª linha + Times New Roman Bold
    sess = PDFDocumentSession.create_blank(pages=1)
    try:
        edit_engine.edit_text_block(
            sess,
            0,
            old_rect=block_bbox,
            new_text=reflowed.replace("Assistência Fiat", "feeeeat"),
            font_family="Times New Roman",
            font_size=10.0,
            bold=True,
            serif=True,
            align=align,
            first_line_indent=indent,
        )
        # Confirma que a 2ª linha começa à esquerda (perto de x0=50, NÃO empurrada para a margem direita!)
        d = sess.doc[0].get_text("dict")
        text_lines = [ln for b in d["blocks"] if b["type"] == 0 for ln in b["lines"]]
        assert len(text_lines) >= 2
        assert text_lines[0]["bbox"][0] > 58.0  # 1ª linha preservou o recuo!
        assert text_lines[1]["bbox"][0] < 60.0  # 2ª linha começa alinhada à esquerda (sem buraco gigante!)
        full_out = " ".join(sess.extract_page_text(0).split())
        assert "recomendamos instalar somente acessórios genuínos" in full_out
        assert "feeeeat" in full_out
    finally:
        sess.close()


def test_pdfa_iso19005_conversion_and_compliance_verification(sample_pdf: Path, tmp_path: Path):
    """Garante conformidade ISO 19005 real (ICC sRGB GTS_PDFA1, XMP RDF, fontes 100% embutidas e preservação de texto)."""
    import fitz
    from editor_pdf_diego.core import convert_engine

    # 1) O PDF original usa fontes Base-14 não incorporadas e não possui OutputIntent PDF/A
    pre = convert_engine.verify_pdfa_compliance(str(sample_pdf))
    assert pre["is_pdfa"] is False
    assert pre["compliant"] is False

    # Adiciona um anexo embutido para testar remoção em PDF/A-2b vs preservação em PDF/A-3b
    src_with_att = tmp_path / "com_anexo.pdf"
    doc = fitz.open(str(sample_pdf))
    doc.embfile_add("nota.txt", b"conteudo anexo", filename="nota.txt")
    doc.save(str(src_with_att))
    doc.close()

    # 2) Conversão para PDF/A-2b (padrão PJe / SEI / Gov.br)
    out_2b = tmp_path / "saida_2b.pdf"
    convert_engine.pdf_to_pdfa(
        str(src_with_att),
        str(out_2b),
        standard="PDF/A-2b",
        flatten_annotations=True,
        ensure_embedded_fonts=True,
    )
    rep_2b = convert_engine.verify_pdfa_compliance(str(out_2b))
    assert rep_2b["is_pdfa"] is True
    assert rep_2b["standard"] == "PDF/A-2b"
    assert rep_2b["has_output_intent"] is True
    assert rep_2b["icc_valid"] is True
    assert rep_2b["icc_version"] == "2.1"
    assert rep_2b["is_encrypted"] is False
    assert rep_2b["has_javascript"] is False
    assert rep_2b["all_fonts_embedded"] is True
    assert rep_2b["violations"] == []
    assert rep_2b["compliant"] is True
    assert out_2b.read_bytes().startswith(b"%PDF-1.7")

    d2b = fitz.open(str(out_2b))
    try:
        assert len(d2b.embfile_names()) == 0
        assert "/Info" not in d2b.xref_object(d2b.pdf_catalog())
        assert "Diego Silva" in d2b[0].get_text("text")
        for x in range(1, d2b.xref_length()):
            obj = d2b.xref_object(x)
            if "/Subtype /CIDFontType2" in obj:
                assert "/CIDToGIDMap /Identity" in obj
            if "/Type /FontDescriptor" in obj:
                assert "/CapHeight" in obj
                assert "/CIDSet" not in obj
    finally:
        d2b.close()

    # 3) Conversão para PDF/A-1b (cabeçalho %PDF-1.4 + CIDSet exato) e PDF/A-3b (preserva anexo)
    out_1b = tmp_path / "saida_1b.pdf"
    convert_engine.pdf_to_pdfa(str(sample_pdf), str(out_1b), standard="PDF/A-1b")
    rep_1b = convert_engine.verify_pdfa_compliance(str(out_1b))
    assert rep_1b["violations"] == []
    assert rep_1b["compliant"] is True
    assert rep_1b["standard"] == "PDF/A-1b"
    assert out_1b.read_bytes().startswith(b"%PDF-1.4")

    out_3b = tmp_path / "saida_3b.pdf"
    convert_engine.pdf_to_pdfa(str(src_with_att), str(out_3b), standard="PDF/A-3b")
    rep_3b = convert_engine.verify_pdfa_compliance(str(out_3b))
    assert rep_3b["violations"] == []
    assert rep_3b["compliant"] is True
    assert rep_3b["standard"] == "PDF/A-3b"
    d3b = fitz.open(str(out_3b))
    try:
        assert "nota.txt" in d3b.embfile_names()
    finally:
        d3b.close()


def test_table_columns_split_preserve_borders_and_right_alignment():
    """Regressão (Informe de Rendimentos): campos em colunas/linhas de tabela devem ser separados, preservar bordas e manter alinhamento à direita."""
    import fitz

    sess = PDFDocumentSession.create_blank(pages=1)
    try:
        page = sess.doc[0]
        # Desenha grade de tabela igual ao Informe de Rendimentos (Quadros de cabeçalho + 2 linhas de valores)
        # Quadro 1: CNPJ/CPF | Nome Empresarial (rótulo + valor na mesma célula)
        page.draw_rect(fitz.Rect(20, 40, 180, 70), color=(0, 0, 0), width=0.8)
        page.draw_rect(fitz.Rect(180, 40, 560, 70), color=(0, 0, 0), width=0.8)
        page.insert_text((26, 52), "CNPJ/CPF", fontsize=8.0, fontname="helv")
        page.insert_text((26, 64), "64.947.915/0001-91", fontsize=8.0, fontname="helv")
        page.insert_text((186, 52), "Nome Empresarial", fontsize=8.0, fontname="helv")
        page.insert_text((186, 64), "EMPRESA MODELO LTDA", fontsize=8.0, fontname="helv")

        # Quadro de valores: descrição à esquerda [20..480] | divisória vertical x=480 | valor à direita [480..560]
        for row_idx, (desc, val) in enumerate(
            [
                ("1. Total dos rendimentos (inclusive ferias).", "22.363,00"),
                ("5. Lucros e dividendos pagos por pessoa juridica.", "0,00"),
            ]
        ):
            y0 = 100 + row_idx * 16
            y1 = y0 + 16
            page.draw_rect(fitz.Rect(20, y0, 480, y1), color=(0, 0, 0), width=0.8)
            page.draw_rect(fitz.Rect(480, y0, 560, y1), color=(0, 0, 0), width=0.8)
            # Insere o valor ANTES da descrição no stream (exatamente como o PDF real da Receita Federal!)
            val_w = fitz.get_text_length(val, fontname="helv", fontsize=8.0)
            page.insert_text((556 - val_w, y0 + 11), val, fontsize=8.0, fontname="helv")
            page.insert_text((26, y0 + 11), desc, fontsize=8.0, fontname="helv")

        drawings_before = len(page.get_drawings())
        blocks = edit_engine.get_text_blocks(sess, 0, mode="paragraph")

        # 1) Rótulo e valor dentro da célula de cabeçalho devem estar separados
        cnpj_blocks = [b for b in blocks if b.text == "64.947.915/0001-91"]
        label_blocks = [b for b in blocks if b.text == "CNPJ/CPF"]
        assert len(cnpj_blocks) == 1 and len(label_blocks) == 1

        # 2) Descrição e valor de cada linha da tabela devem estar em campos separados (nunca mesclados!)
        val_zero_blocks = [b for b in blocks if b.text == "0,00"]
        desc_five_blocks = [b for b in blocks if "Lucros e dividendos" in b.text]
        assert len(val_zero_blocks) == 1
        assert len(desc_five_blocks) == 1
        assert "0,00" not in desc_five_blocks[0].text
        assert val_zero_blocks[0].align == "right"
        assert val_zero_blocks[0].cell_rect is not None

        # 3) Edita "0,00" -> "5.000,00" e verifica: bordas intactas, descrição intacta e valor alinhado à direita
        orig_blk = val_zero_blocks[0]
        edit_engine.edit_text_block(
            sess,
            0,
            old_rect=orig_blk.rect,
            new_text="5.000,00",
            new_rect=orig_blk.rect,
            font_family=orig_blk.font_name,
            font_size=orig_blk.font_size,
            color_rgb=orig_blk.color_rgb,
            align=orig_blk.align,
            cell_rect=orig_blk.cell_rect,
        )

        # Nenhuma borda de tabela perdida e nenhum retângulo opaco branco pintado por cima
        assert len(page.get_drawings()) == drawings_before

        blocks_after = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        edited = [b for b in blocks_after if b.text == "5.000,00"]
        desc_after = [b for b in blocks_after if "Lucros e dividendos" in b.text]
        assert len(edited) == 1
        assert len(desc_after) == 1
        assert "5.000,00" not in desc_after[0].text
        assert edited[0].align == "right"
        # Borda direita (x1) e linha vertical (y0) preservadas com precisão sub-ponto dentro da coluna [480..560]
        assert edited[0].rect[0] >= 480.0
        assert abs(edited[0].rect[2] - orig_blk.rect[2]) <= 1.2
        assert abs(edited[0].rect[1] - orig_blk.rect[1]) <= 1.2
    finally:
        sess.close()


def test_borderless_table_multispace_columns_and_exact_font_matching():
    """Garante separação de colunas em tabelas SEM bordas, spans com múltiplos espaços e fidelidade exata de fontes (Arial Narrow, MS Sans Serif, Tahoma)."""
    import fitz

    # 1) Mapeamento exato de fontes comuns de DANFE, ERPs contábeis e Receita Federal
    assert edit_engine.resolve_windows_font_family("ABCDEF+ArialNarrow-Bold") == "Arial Narrow"
    assert edit_engine.resolve_windows_font_family("ABCDEF+MicrosoftSansSerif") == "Microsoft Sans Serif"
    assert edit_engine.resolve_windows_font_family("MS Sans Serif") == "Microsoft Sans Serif"
    assert edit_engine.resolve_windows_font_family("Tahoma,Bold") == "Tahoma"
    assert edit_engine._has_exact_windows_font_match("ABCDEF+Tahoma") is True
    assert edit_engine._has_exact_windows_font_match("ABCDEF+ArialNarrow-Bold") is True
    assert edit_engine._has_exact_windows_font_match("ABCDEF+CustomBrandFont") is False

    # 2) Tabela completamente SEM bordas (estilo holerite / balancete) + linha com múltiplos espaços no mesmo span
    sess = PDFDocumentSession.create_blank(pages=1)
    try:
        page = sess.doc[0]
        rows = [
            ("001", "SALARIO BASE", "220:00", "3.500,00"),
            ("002", "INSS FOLHA", "11,00%", "385,00"),
            ("003", "IRRF RETIDO", "7,50%", "89,10"),
        ]
        for idx, (cod, desc, ref, val) in enumerate(rows):
            y = 100 + idx * 14
            # Linha 0 testa span único com múltiplos espaços entre código e descrição!
            if idx == 0:
                page.insert_text((30, y), f"{cod}      {desc}", fontsize=8.5, fontname="helv")
            else:
                page.insert_text((30, y), cod, fontsize=8.5, fontname="helv")
                page.insert_text((65, y), desc, fontsize=8.5, fontname="helv")
            ref_w = fitz.get_text_length(ref, fontname="helv", fontsize=8.5)
            val_w = fitz.get_text_length(val, fontname="helv", fontsize=8.5)
            page.insert_text((360 - ref_w, y), ref, fontsize=8.5, fontname="helv")
            page.insert_text((520 - val_w, y), val, fontsize=8.5, fontname="helv")

        blocks = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        texts = [b.text for b in blocks]

        # Todos os campos devem estar separados (nenhuma coluna ou linha de tabela mesclada!)
        assert "001" in texts
        assert "SALARIO BASE" in texts
        assert "3.500,00" in texts
        assert "385,00" in texts
        assert "89,10" in texts
        assert "IRRF RETIDO" in texts

        # Todos os valores da coluna numérica sem bordas devem ser detectados como alinhados à direita
        val_blocks = {b.text: b for b in blocks if b.text in ("3.500,00", "385,00", "89,10")}
        assert len(val_blocks) == 3
        for vb in val_blocks.values():
            assert vb.align == "right"

        # Edita 89,10 -> 1.250,00 na tabela sem bordas e valida alinhamento à direita sem mexer nas outras colunas
        orig = val_blocks["89,10"]
        edit_engine.edit_text_block(
            sess,
            0,
            old_rect=orig.rect,
            new_text="1.250,00",
            new_rect=orig.rect,
            font_family=orig.font_name,
            font_size=orig.font_size,
            color_rgb=orig.color_rgb,
            align=orig.align,
            cell_rect=orig.cell_rect,
        )
        blocks_after = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        after_map = {b.text: b for b in blocks_after}
        assert "1.250,00" in after_map
        assert "385,00" in after_map
        assert "IRRF RETIDO" in after_map
        assert "7,50%" in after_map
        edited = after_map["1.250,00"]
        assert edited.align == "right"
        assert abs(edited.rect[2] - orig.rect[2]) <= 1.2
        assert abs(edited.rect[1] - orig.rect[1]) <= 1.2
    finally:
        sess.close()


def test_free_move_text_block_preserves_font_borders_and_undo():
    """Garante que mover livremente um bloco de texto (ex.: campo azul em DARF/tabela) preserva fonte, cor, bordas e suporta Ctrl+Z."""
    import fitz

    sess = PDFDocumentSession.create_blank(pages=1)
    try:
        page = sess.doc[0]
        # Desenha faixa verde estilo DARF com texto branco + célula com borda
        page.draw_rect(fitz.Rect(380, 120, 540, 148), color=(0.3, 0.6, 0.1), fill=(0.4, 0.68, 0.12))
        page.insert_text((445, 138), "30/12/2026", fontsize=12.0, fontname="hebo", color=(1, 1, 1))
        page.draw_rect(fitz.Rect(40, 120, 260, 148), color=(0, 0, 0), width=0.8)
        page.insert_text((50, 138), "D DA SILVA SOUZA ACAI", fontsize=10.0, fontname="hebo", color=(0, 0, 0))

        drawings_before = len(page.get_drawings())
        blocks = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        date_blks = [b for b in blocks if b.text == "30/12/2026"]
        assert len(date_blks) == 1
        blk = date_blks[0]
        orig_rect = blk.rect
        bw = orig_rect[2] - orig_rect[0]
        bh = orig_rect[3] - orig_rect[1]

        # Move livremente para uma nova posição distante (x=180, y=300)
        new_rect = (180.0, 300.0, 180.0 + bw, 300.0 + bh)
        edit_engine.move_text_block(sess, 0, blk, new_rect)

        # Faixa verde e bordas da tabela devem continuar 100% intactas!
        assert len(page.get_drawings()) == drawings_before
        blocks_after = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        moved_blks = [b for b in blocks_after if b.text == "30/12/2026"]
        assert len(moved_blks) == 1
        mb = moved_blks[0]
        assert abs(mb.rect[0] - 180.0) <= 3.0
        assert abs(mb.rect[1] - 300.0) <= 3.0
        assert mb.bold is True
        assert mb.color_rgb[0] > 0.9 and mb.color_rgb[1] > 0.9 and mb.color_rgb[2] > 0.9

        # Outro campo não foi tocado
        assert any(b.text == "D DA SILVA SOUZA ACAI" for b in blocks_after)

        # Desfazer (Ctrl+Z) devolve exatamente para a posição original
        assert sess.undo() is True
        blocks_undo = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        restored = [b for b in blocks_undo if b.text == "30/12/2026"]
        assert len(restored) == 1
        assert abs(restored[0].rect[0] - orig_rect[0]) <= 1.0
        assert abs(restored[0].rect[1] - orig_rect[1]) <= 1.0
    finally:
        sess.close()


def test_delete_duplicate_text_block_and_empty_click_defaults():
    """Valida exclusão segura (preservando bordas + Undo), duplicação com mesma fonte e clique em célula vazia."""
    import fitz

    sess = PDFDocumentSession.create_blank(pages=1)
    try:
        page = sess.doc[0]
        # Tabela de 2 células: esquerda preenchida (Times New Roman 9pt) e direita totalmente vazia
        page.draw_rect(fitz.Rect(40, 80, 300, 110), color=(0, 0, 0), width=0.8)
        page.draw_rect(fitz.Rect(300, 80, 520, 110), color=(0, 0, 0), width=0.8)
        edit_engine.add_text_box(
            sess,
            0,
            (46, 86, 290, 106),
            "Campo Principal",
            font_family="Times New Roman",
            font_size=9.5,
            bold=True,
            serif=True,
        )
        drawings_before = len(page.get_drawings())

        # 1) Clique na célula vazia à direita (x=360, y=95) deve herdar Times New Roman 9.5pt e detectar cell_rect [300..520]
        defaults = edit_engine.detect_empty_click_defaults(sess, 0, (360.0, 95.0))
        assert defaults["font_family"] == "Times New Roman"
        assert abs(defaults["font_size"] - 9.5) <= 0.6
        assert defaults["cell_rect"] is not None
        cx0, cy0, cx1, cy1 = defaults["cell_rect"]
        assert abs(cx0 - 300.0) <= 2.0 and abs(cx1 - 520.0) <= 2.0
        assert abs(cy0 - 80.0) <= 2.0 and abs(cy1 - 110.0) <= 2.0

        # Insere texto herdado na célula vazia
        edit_engine.add_text_box(
            sess,
            0,
            defaults["target_rect"],
            "Valor Preenchido",
            font_family=defaults["font_family"],
            font_size=defaults["font_size"],
            color_rgb=defaults["color_rgb"],
            serif=defaults["serif"],
        )
        assert "Valor Preenchido" in sess.extract_page_text(0)

        # 2) Duplica o bloco principal abaixo mantendo negrito e fonte serifada
        blocks = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        orig = next(b for b in blocks if b.text == "Campo Principal")
        dup_rect = edit_engine.duplicate_text_block(sess, 0, orig, dx=0.0, dy=40.0)
        assert dup_rect[1] > orig.rect[1] + 30.0
        blocks_after_dup = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        matches = [b for b in blocks_after_dup if b.text == "Campo Principal"]
        assert len(matches) == 2
        assert all(m.bold is True for m in matches)

        # 3) Exclui o bloco original preservando 100% das bordas e a cópia duplicada
        edit_engine.delete_text_block(sess, 0, orig)
        assert len(page.get_drawings()) == drawings_before
        blocks_after_del = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        rem = [b for b in blocks_after_del if b.text == "Campo Principal"]
        assert len(rem) == 1
        assert rem[0].rect[1] > orig.rect[1] + 30.0

        # Undo restaura o bloco original
        assert sess.undo() is True
        blocks_restored = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        assert len([b for b in blocks_restored if b.text == "Campo Principal"]) == 2
    finally:
        sess.close()


def test_move_or_resize_transparent_image_preserves_alpha_and_text(tmp_path: Path):
    """Valida movimentação e redimensionamento de imagem/assinatura transparente preservando canal alfa, texto e bordas."""
    import fitz

    # Cria assinatura PNG RGBA com fundo transparente (alpha=0) e traço azul (alpha=255)
    sig_img = Image.new("RGBA", (160, 80), (0, 0, 0, 0))
    draw = ImageDraw.Draw(sig_img)
    draw.line([(16, 40), (144, 40)], fill=(15, 40, 180, 255), width=8)
    sig_path = tmp_path / "assinatura_alpha.png"
    sig_img.save(str(sig_path), format="PNG")

    sess = PDFDocumentSession.create_blank(pages=1)
    try:
        page = sess.doc[0]
        page.draw_rect(fitz.Rect(30, 30, 560, 780), color=(0, 0, 0), width=0.8)
        page.insert_text((45, 50), "Contrato Assinado", fontsize=11.0, fontname="helv")
        drawings_before = len(page.get_drawings())

        orig_rect = (60.0, 90.0, 180.0, 150.0)
        xref = edit_engine.insert_image(sess, 0, str(sig_path), orig_rect, keep_proportion=False)
        imgs_before = edit_engine.list_page_images(sess, 0)
        assert len(imgs_before) == 1

        # Move e amplia a assinatura para nova posição (240, 280, 440, 380)
        new_rect = (240.0, 280.0, 440.0, 380.0)
        new_xref = edit_engine.move_or_resize_image(sess, 0, xref, orig_rect, new_rect)
        assert new_xref > 0

        # Bordas e texto permanecem intactos
        assert len(page.get_drawings()) == drawings_before
        assert "Contrato Assinado" in sess.extract_page_text(0)

        imgs_after = edit_engine.list_page_images(sess, 0)
        assert len(imgs_after) == 1
        r_after = imgs_after[0].rects[0]
        assert abs(r_after[0] - 240.0) <= 2.0
        assert abs(r_after[1] - 280.0) <= 2.0
        assert abs((r_after[2] - r_after[0]) - 200.0) <= 2.0
        assert abs((r_after[3] - r_after[1]) - 100.0) <= 2.0

        # Transparência real preservada no PNG extraído com SMask!
        png_bytes = edit_engine._extract_image_png_bytes_with_alpha(sess.doc, imgs_after[0].xref)
        reopened = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
        alphas = list(reopened.getchannel("A").getdata())
        assert min(alphas) == 0 and max(alphas) == 255

        # Undo devolve a assinatura para a posição e tamanho originais
        assert sess.undo() is True
        imgs_undo = edit_engine.list_page_images(sess, 0)
        assert len(imgs_undo) == 1
        r_undo = imgs_undo[0].rects[0]
        assert abs(r_undo[0] - orig_rect[0]) <= 2.0
        assert abs(r_undo[1] - orig_rect[1]) <= 2.0
    finally:
        sess.close()


def test_resize_text_block_reflow_and_proportional_scale_with_undo():
    """Valida redimensionamento de caixa de texto (reflow automático de linhas + escala proporcional com Shift + Undo)."""
    import fitz

    sess = PDFDocumentSession.create_blank(pages=1)
    try:
        page = sess.doc[0]
        page.draw_rect(fitz.Rect(30, 60, 560, 260), color=(0, 0, 0), width=0.8)
        drawings_before = len(page.get_drawings())

        edit_engine.add_text_box(
            sess,
            0,
            (40.0, 80.0, 480.0, 102.0),
            "Comprovante oficial de arrecadacao federal emitido para conferencia detalhada",
            font_family="Arial",
            font_size=10.0,
            bold=True,
        )
        blks = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        assert len(blks) == 1
        orig = blks[0]
        orig_w = orig.rect[2] - orig.rect[0]
        orig_h = orig.rect[3] - orig.rect[1]
        assert orig_w > 260.0

        # 1) Redimensiona caixa para mais estreita (160pt) sem escalar fonte -> deve quebrar em múltiplas linhas (reflow)
        narrow_rect = (orig.rect[0], orig.rect[1], orig.rect[0] + 160.0, orig.rect[1] + 55.0)
        fs_reflow = edit_engine.resize_text_block(sess, 0, orig, narrow_rect, scale_font=False)
        assert abs(fs_reflow - orig.font_size) <= 0.2
        assert len(page.get_drawings()) == drawings_before

        blks_narrow = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        assert len(blks_narrow) == 1
        nb = blks_narrow[0]
        assert (nb.rect[2] - nb.rect[0]) <= 165.0
        assert (nb.rect[3] - nb.rect[1]) > orig_h * 1.7  # quebrou em várias linhas
        assert "arrecadacao federal" in nb.text

        # 2) Redimensiona canto proporcionalmente com scale_font=True (1.5x) -> deve escalar fonte ~1.5x
        nw = (nb.rect[2] - nb.rect[0]) * 1.5
        nh = (nb.rect[3] - nb.rect[1]) * 1.5
        scaled_rect = (nb.rect[0], nb.rect[1], nb.rect[0] + nw, nb.rect[1] + nh)
        fs_scaled = edit_engine.resize_text_block(sess, 0, nb, scaled_rect, scale_font=True)
        assert fs_scaled > orig.font_size * 1.35

        # 3) Dois Ctrl+Z restauram exatamente o bloco largo original
        assert sess.undo() is True
        assert sess.undo() is True
        blks_undo = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        assert len(blks_undo) == 1
        assert (blks_undo[0].rect[2] - blks_undo[0].rect[0]) > 260.0
    finally:
        sess.close()


def test_batch_move_align_and_delete_text_blocks_with_undo():
    """Valida movimentação em lote, alinhamento múltiplo e exclusão em lote preservando bordas e Undo único."""
    import fitz

    sess = PDFDocumentSession.create_blank(pages=1)
    try:
        page = sess.doc[0]
        page.draw_rect(fitz.Rect(20, 20, 560, 400), color=(0, 0, 0), width=0.8)
        drawings_before = len(page.get_drawings())

        page.insert_text((60, 80), "Campo Alpha", fontsize=10.0, fontname="helv")
        page.insert_text((140, 120), "Campo Beta", fontsize=10.0, fontname="helv")
        page.insert_text((210, 160), "Campo Gama", fontsize=10.0, fontname="helv")

        blks = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        assert len(blks) == 3

        # 1) Alinhar todos à esquerda em 1 passo
        assert edit_engine.align_text_blocks(sess, 0, blks, mode="left") == 3
        assert len(page.get_drawings()) == drawings_before
        aligned = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        assert len(aligned) == 3
        xs = [b.rect[0] for b in aligned]
        assert max(xs) - min(xs) <= 2.0

        # 2) Mover todos os 3 juntos (+40pt X, +30pt Y)
        assert edit_engine.move_text_blocks_batch(sess, 0, aligned, dx=40.0, dy=30.0) == 3
        moved = edit_engine.get_text_blocks(sess, 0, mode="paragraph")
        assert len(moved) == 3
        assert min(b.rect[0] for b in moved) >= min(xs) + 35.0
        assert min(b.rect[1] for b in moved) >= 100.0

        # 3) Excluir 2 blocos em lote e desfazer
        assert edit_engine.delete_text_blocks_batch(sess, 0, moved[:2]) == 2
        assert len(page.get_drawings()) == drawings_before
        assert len(edit_engine.get_text_blocks(sess, 0, mode="paragraph")) == 1
        assert sess.undo() is True
        assert len(edit_engine.get_text_blocks(sess, 0, mode="paragraph")) == 3
    finally:
        sess.close()


def test_smart_split_by_name_and_cpf_and_keyword(tmp_path: Path):
    """Valida divisão inteligente renomeando cada PDF automaticamente pelo Nome e CPF/CNPJ da página."""
    import fitz

    src = tmp_path / "lote_informes.pdf"
    doc = fitz.open()
    entries = [
        ("Comprovante de Rendimentos\nNome Completo\nMICHELE MOLINERO - 000001\nCPF\n361.784.148-11"),
        ("Comprovante de Rendimentos\nFuncionário: JOAO DA SILVA\nCPF: 111.222.333-44"),
        ("Comprovante de Rendimentos\nRazão Social: ACME COMERCIO LTDA\nCNPJ: 12.345.678/0001-99"),
    ]
    for txt in entries:
        p = doc.new_page(width=595, height=842)
        p.insert_textbox(fitz.Rect(40, 50, 520, 300), txt, fontsize=10.0)
    doc.save(str(src))
    doc.close()

    out_dir = tmp_path / "renomeados"
    files = page_engine.split_pdf_smart_rename(
        str(src),
        str(out_dir),
        split_mode="per_n_pages",
        pages_per_file=1,
        naming_mode="auto_name_cpf",
        prefix="Informe",
    )
    assert len(files) == 3
    names = [Path(f).name for f in files]
    assert any("MICHELE MOLINERO" in n and "361784148-11" in n for n in names)
    assert any("JOAO DA SILVA" in n and "111222333-44" in n for n in names)
    assert any("ACME COMERCIO LTDA" in n and "12345678-0001-99" in n for n in names)

    # Divisão por palavra-chave (2 documentos de 2 páginas cada)
    kw_pdf = tmp_path / "holerites_2pg.pdf"
    doc2 = fitz.open()
    for ptxt in (
        "INICIO RECIBO\nFuncionário: CARLOS ALBERTO\nCPF: 555.666.777-88",
        "Continuacao pagina 2 do recibo",
        "INICIO RECIBO\nFuncionário: ANA PAULA\nCPF: 999.888.777-66",
        "Continuacao pagina 2 de Ana",
    ):
        pg = doc2.new_page(width=595, height=842)
        pg.insert_textbox(fitz.Rect(40, 50, 520, 300), ptxt, fontsize=10.0)
    doc2.save(str(kw_pdf))
    doc2.close()

    kw_out = page_engine.split_pdf_smart_rename(
        str(kw_pdf),
        str(tmp_path / "kw_split"),
        split_mode="keyword",
        keyword="INICIO RECIBO",
        naming_mode="auto_name_cpf",
    )
    assert len(kw_out) == 2
    for fp in kw_out:
        d = fitz.open(fp)
        assert len(d) == 2
        d.close()


def test_digital_signature_positions_and_autosave_config(sample_pdf: Path, tmp_path: Path, monkeypatch):
    """Valida posições do selo visual na assinatura A1 e persistência de última pasta, carimbos favoritos e auto-save."""
    monkeypatch.setenv("EDITOR_PDF_AA_SANTOS_DATA_DIR", str(tmp_path / "appdata"))
    from editor_pdf_diego.config import (
        AppSettings,
        list_autosave_drafts,
        remove_autosave_draft,
        write_autosave_draft,
    )

    # 1) Posições de caixa de selo visual nos 4 cantos + assinatura criptográfica íntegra
    br = security_engine.compute_signature_box(595.0, 842.0, "bottom_right")
    bl = security_engine.compute_signature_box(595.0, 842.0, "bottom_left")
    tr = security_engine.compute_signature_box(595.0, 842.0, "top_right")
    tl = security_engine.compute_signature_box(595.0, 842.0, "top_left")
    assert br[0] > bl[0] and tr[1] > br[1] and tl[0] < tr[0]

    pfx = security_engine.generate_self_signed_pkcs12("AA Santos Teste", "senha123", output_pfx_path=str(tmp_path / "a1.pfx"))
    signed_out = str(tmp_path / "assinado_bl.pdf")
    security_engine.sign_pdf_pkcs12(
        str(sample_pdf),
        signed_out,
        pfx_path=pfx,
        pfx_password="senha123",
        visible=True,
        page_index=0,
        stamp_position="bottom_left",
    )
    sigs = security_engine.validate_pdf_signatures(signed_out)
    assert len(sigs) == 1 and sigs[0].intact is True

    # 2) Auto-save atômico, listagem e limpeza + memória de última pasta + carimbos favoritos
    write_autosave_draft("draft_teste_1", sample_pdf.read_bytes(), str(sample_pdf), "Contrato.pdf")
    drafts = list_autosave_drafts()
    assert len(drafts) == 1 and drafts[0]["display_name"] == "Contrato.pdf"
    remove_autosave_draft("draft_teste_1")
    assert list_autosave_drafts() == []

    st = AppSettings.load()
    st.remember_dir(str(sample_pdf), "pdf")
    st.remember_dir(str(tmp_path / "extrato.ofx"), "ofx")
    st.add_favorite_stamp("CRC AA SANTOS", "CONTADOR CRC-SP 12345", (234, 88, 12), dynamic=True)
    reloaded = AppSettings.load()
    assert reloaded.get_last_dir("pdf") == str(sample_pdf.parent)
    assert reloaded.get_last_dir("ofx") == str(tmp_path)
    assert any(s["name"] == "CRC AA SANTOS" for s in reloaded.get_favorite_stamps())








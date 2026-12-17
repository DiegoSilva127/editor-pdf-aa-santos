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





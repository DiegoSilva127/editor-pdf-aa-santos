"""Fixtures de teste para o Editor de PDF do Diego."""

from __future__ import annotations

import os
from pathlib import Path

import fitz
import pytest
from PIL import Image, ImageDraw, ImageFont


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / "app_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("EDITOR_PDF_DIEGO_DATA_DIR", str(data_dir))
    return data_dir


@pytest.fixture
def sample_image(tmp_path: Path) -> Path:
    img_path = tmp_path / "sample.png"
    img = Image.new("RGB", (600, 400), (35, 95, 195))
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 40, 560, 360], fill=(240, 245, 255), outline=(20, 50, 120), width=6)
    draw.text((80, 170), "IMAGEM DE TESTE", fill=(15, 35, 85))
    img.save(str(img_path), format="PNG")
    return img_path


@pytest.fixture
def sample_pdf(tmp_path: Path, sample_image: Path) -> Path:
    """Cria um PDF multi-página com texto em Português, tabela desenhada, imagem, marcadores e página em branco."""
    pdf_path = tmp_path / "documento_teste.pdf"
    doc = fitz.open()

    # Página 1: título, parágrafo com dados sensíveis para teste de redação/busca e imagem
    p1 = doc.new_page(width=595.28, height=841.89)
    p1.insert_text((50, 60), "Relatorio Financeiro de Exemplo", fontsize=18, fontname="helv")
    p1.insert_text((50, 95), "Cliente: Diego Silva - CPF: 123.456.789-00", fontsize=11, fontname="helv")
    p1.insert_text((50, 115), "Contato: diego@exemplo.com.br | Telefone: (11) 98765-4321", fontsize=11, fontname="helv")
    p1.insert_text((50, 145), "Este texto sera substituido ou editado nos testes automatizados.", fontsize=11, fontname="helv")
    p1.insert_image(fitz.Rect(50, 180, 320, 340), filename=str(sample_image))

    # Página 2: tabela estruturada com bordas para pdfplumber / Excel
    p2 = doc.new_page(width=595.28, height=841.89)
    p2.insert_text((50, 55), "Tabela de Produtos", fontsize=14, fontname="helv")
    rows = [
        ["Codigo", "Produto", "Quantidade", "Valor"],
        ["001", "Caneta Azul", "10", "R$ 25,00"],
        ["002", "Caderno A4", "5", "R$ 90,00"],
        ["003", "Pasta PDF", "8", "R$ 40,00"],
    ]
    x_cols = [50, 140, 300, 410, 520]
    y0 = 80
    row_h = 26
    for r_idx, row in enumerate(rows):
        ry0 = y0 + r_idx * row_h
        ry1 = ry0 + row_h
        for c_idx, val in enumerate(row):
            rect = fitz.Rect(x_cols[c_idx], ry0, x_cols[c_idx + 1], ry1)
            p2.draw_rect(rect, color=(0.2, 0.2, 0.2), width=0.8)
            p2.insert_text((rect.x0 + 6, rect.y0 + 17), val, fontsize=10, fontname="helv")

    # Página 3: formulário estático com caixa e checkbox para teste de reconhecimento automático
    p3 = doc.new_page(width=595.28, height=841.89)
    p3.insert_text((50, 60), "Formulario Cadastral", fontsize=15, fontname="helv")
    p3.insert_text((50, 100), "Nome Completo:", fontsize=11, fontname="helv")
    p3.draw_rect(fitz.Rect(150, 84, 420, 106), color=(0.2, 0.2, 0.2), width=1.0)
    p3.insert_text((50, 140), "Aceito os termos:", fontsize=11, fontname="helv")
    p3.draw_rect(fitz.Rect(160, 128, 174, 142), color=(0.2, 0.2, 0.2), width=1.0)

    # Página 4: página totalmente em branco para teste de exclusão de páginas em branco
    doc.new_page(width=595.28, height=841.89)

    doc.set_toc([[1, "Capa e Resumo", 1], [1, "Tabela de Produtos", 2], [1, "Cadastro", 3]])
    doc.set_metadata({"title": "Documento Teste", "author": "Diego"})
    doc.save(str(pdf_path))
    doc.close()
    return pdf_path


@pytest.fixture
def scanned_portuguese_pdf(tmp_path: Path) -> Path:
    """Cria um PDF 100% digitalizado (apenas imagem, sem camada de texto) contendo texto em Português acentuado."""
    img = Image.new("RGB", (1200, 500), "white")
    draw = ImageDraw.Draw(img)
    try:
        font_title = ImageFont.truetype("arialbd.ttf", 46)
        font_body = ImageFont.truetype("arial.ttf", 36)
    except Exception:
        font_title = ImageFont.load_default()
        font_body = ImageFont.load_default()

    draw.text((60, 60), "ATENÇÃO: RELATÓRIO DE REVISÃO", fill="black", font=font_title)
    draw.text((60, 160), "Assinatura Digital em São Paulo — Solução Completa", fill="black", font=font_body)
    draw.text((60, 240), "Protocolo 2026-9988: Documento Digitalizado", fill="black", font=font_body)

    img_path = tmp_path / "scan_pt.png"
    img.save(str(img_path), format="PNG")

    pdf_path = tmp_path / "escaneado_pt.pdf"
    doc = fitz.open()
    page = doc.new_page(width=595.28, height=300)
    page.insert_image(page.rect, filename=str(img_path))
    doc.save(str(pdf_path))
    doc.close()
    return pdf_path

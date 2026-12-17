# Editor PDF AA Santos

Suíte desktop completa para Windows (**100% local, sem paywalls, sem marcas d'água e com atualização automática via GitHub Releases**).

## Download (Instalador Windows)

Baixe sempre a última versão pronta para uso na página oficial de Releases:

👉 **[Baixar Última Versão — Editor PDF AA Santos](https://github.com/DiegoSilva127/editor-pdf-aa-santos/releases/latest)**

> Após instalar, o programa detecta automaticamente sempre que uma nova versão for publicada aqui no GitHub e permite baixar e atualizar com 1 clique.

## Principais Recursos

- **Visualização e Navegação:** abas múltiplas, zoom contínuo/2 páginas, modo noturno, miniaturas arrastáveis, marcadores, pesquisa avançada em pasta e leitura em voz alta.
- **Edição Direta de PDF:** edição inline de texto preservando fonte e alinhamento, inserção de imagens, links, marca d'água, cabeçalho/rodapé e numeração de Bates.
- **Organização de Páginas:** inserir, excluir, extrair, dividir, mesclar, girar, recortar, redimensionar e reordenar via drag-and-drop.
- **Anotações e Assinatura:** destaque, sublinhado, tachado, notas, formas geométricas, carimbos personalizados, assinatura manuscrita e assinatura digital PKCS#12 (`.pfx`).
- **Conversão e PDF/A:** PDF para Word (`.docx`), Excel (`.xlsx`), PowerPoint (`.pptx`), Imagem, TXT e **PDF/A (ISO 19005 — compatível com Junta Comercial, PJe e SEI)**.
- **OCR em Português 100% Offline:** RapidOCR ONNX embarcado para tornar PDFs digitalizados pesquisáveis.
- **Módulo Contábil OFX (`Central OFX`):**
  - **PDF para OFX** com edição completa de cabeçalho e lançamentos na tela, conferência automática de saldo e parsers dedicados (Itaú Empresas Consolidado, Itaú Internet Banking 6 colunas, Banco Inter, Asaas, Nubank e genérico).
  - **PDF para Excel / CSV**, **Excel / CSV para OFX**, **OFX para Excel** e **Editor OFX**.
- **Formulários, Segurança e Lote:** preenchimento/criação de formulários, criptografia AES-256, tarja definitiva (redação), compressão, comparação visual e processamento em lote.
- **Atualização Automática:** verificação silenciosa no GitHub Releases ao iniciar, verificação manual em `Arquivo → Verificar Atualizações...`, validação SHA-256 e atualização automática sem perder suas configurações.

## Como Compilar e Publicar uma Nova Atualização

```powershell
# 1. Instalar dependências em ambiente virtual
python -m venv .venv
.\.venv\Scripts\pip install -e .

# 2. Executar testes automatizados
.\.venv\Scripts\pytest

# 3. Gerar nova versão (ex.: 1.0.1) — atualiza versão, testa, compila .exe e instalador + SHA-256
.\.venv\Scripts\python publicar_atualizacao.py --versao 1.0.1 --notas "Descrição das novidades"

# 4. (Opcional) Publicar automaticamente na aba Releases do GitHub usando Personal Access Token:
$env:GITHUB_TOKEN = "ghp_seu_token_aqui"
.\.venv\Scripts\python publicar_atualizacao.py --versao 1.0.1 --notas "Descrição das novidades" --publicar
```

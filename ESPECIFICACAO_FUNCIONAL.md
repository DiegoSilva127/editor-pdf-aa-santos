# Especificação Funcional e Arquitetura — Editor de PDF do Diego

> [!IMPORTANT]
> **Documento da Fase 1 (Engenharia de Requisitos Clean-Room)**
> Levantamento funcional completo inspirado na experiência de uso do **Wondershare PDFelement 12** instalado em `C:\Program Files\Wondershare\PDFelement12`, projetado para ser implementado **100% do zero** com código-fonte próprio e bibliotecas open-source livres, **sem paywalls, sem telas de login/trial, sem marcas d'água ao salvar e sem limites de uso**.

---

## 1. Identidade do Software e Conformidade Clean-Room

| Atributo | Definição |
|---|---|
| **Nome Oficial** | **Editor de PDF do Diego** |
| **Repositório / Projeto** | `editor-pdf-diego` |
| **Licenciamento** | Próprio, uso local 100% ilimitado e offline (sem assinatura, telemetria ou bloqueios) |
| **Marca / Exibição** | Barra de título, tela inicial (Splash Screen), janela "Sobre", metadados PE do `.exe` e ícone original |
| **Idioma Padrão** | Português do Brasil (`pt-BR`) |
| **Conformidade Clean-Room** | **Nenhum** executável, DLL, skin, ícone, XML, dicionário ou recurso proprietário da Wondershare será copiado, descompilado ou reutilizado. A inspeção da instalação de referência foi estritamente limitada à listagem de diretórios e leitura de strings de interface (`Portuguese.dat`) para catalogar requisitos funcionais. |

---

## 2. Inventário Técnico do Programa de Referência (`PDFelement 12`)

Diretório localizado: `C:\Program Files\Wondershare\PDFelement12`

### 2.1 Estrutura de Diretórios Catalogada

| Diretório | Arquivos | Papel Funcional Observado |
|---|---:|---|
| `Languages\` | 26 | Recursos de internacionalização em 12 idiomas (`Languages\PDFelement\*.dat`, sendo `Portuguese.dat` um XML UTF-8 com **4.437 chaves de UI**). |
| `Skin\` | 4 | Pacotes visuais de interface: tema padrão (Claro), Escuro (`dark`) e Clássico (`classic`). |
| `FREngine\` | 19.004 | Motor externo de OCR, análise de layout, segmentação de blocos/tabelas e exportação (ABBYY FineReader Engine). |
| `SolidFramework\` | 236 | Motor externo de conversão PDF ↔ Office/HTML/RTF/Texto e suporte auxiliar de OCR. |
| `SpellCheck\` | 24 | Dicionários ortográficos e hifenização Hunspell em 8 idiomas (`PTG`, `ENG`, `ESP`, `FRA`, `DEU`, `ITA`, `NLD`, `RUS`). |
| `WSPrtSetup\` | 19 | Driver e scripts de instalação da Impressora Virtual ("Imprimir para PDF"). |
| `Intro\` | 27 | Recursos de onboarding/boas-vindas por idioma. |
| `TemplateMall\` | 1 | Base para loja online de modelos (substituída por gerador local de páginas/modelos no nosso app). |
| `DemoCreatorSpark\` | 0 | Pasta de integração auxiliar (vazia). |

### 2.2 Módulos e Subprocessos Observados na Raiz

- **Aplicação Principal e UI:** `PDFelement.exe`, `WUL.Ctrls.dll`, `WUL.Svg.dll`, `WUL.Web.dll`.
- **Núcleo PDF e Assinatura:** `libPdfCore.dll`, `PDFCore.dll`, `libPdfSigner.dll`, `PDFToolbox.exe`.
- **OCR e Digitalização:** `OcrApp.exe`, `ScannerApp.exe`, `NAPS2.WIA.dll`, `TWAINDSM.dll`.
- **Conversão e Imagens:** `PdfCreator.exe`, `PDFMagick.exe`, `Magick.NET`, `libSolidEngine.dll`, `NPOI*.dll`, `Microsoft.Office.Interop.*.dll`.
- **Captura e Integrações de Sistema:** `PECaptureTool.exe`, `PEShellExtension_x64.dll`, `PEOfficeAddIn.exe`, `ChromeMessageHost.exe`, `FileAssociation.exe`.
- **Verificação Ortográfica:** `Hunspellx64.dll`.
- **Telemetria / Paywall / Updates (NÃO replicados):** `WsAP-PDFelement.dll`, `WsMsgPush.dll`, `WSSurveySDK.dll`, `wsUpgrade.dll`, `PENotify.exe`, `FeedbackReporter.exe`, `Customization.xml` (URLs de compra/trial).

---

## 3. Matriz Completa de Funcionalidades (Item a Item)

> **Legenda de Escopo no Editor de PDF do Diego:**
> - **Nativo Completo** — Implementado 100% localmente, desbloqueado e com testes automatizados.
> - **Local Adaptado** — Versão 100% offline/local equivalente (sem dependência de nuvem/SaaS/hardware específico).
> - **Excluído (SaaS/Paywall)** — Recursos exclusivos de conta Wondershare Cloud, assinatura paga ou telemetria, removidos intencionalmente.

### 3.1 Arquivo, Tela Inicial e Área de Trabalho

| ID | Funcionalidade | Referência PDFelement 12 | Escopo no App | Checklist |
|---|---|---|---|---|
| `REQ-ARQ-01` | Tela Inicial (Dashboard) com saudação, atalhos rápidos, arquivos recentes, favoritos (estrela) e arrastar-e-soltar | `HomePage_*`, `Home_*`, `FileMenu_StarFile` | Nativo Completo | [x] |
| `REQ-ARQ-02` | Abrir PDF local (diálogo, arrastar-e-soltar, linha de comando, múltiplos arquivos simultâneos) | `QuickFunction_FileMenu_Open` | Nativo Completo | [x] |
| `REQ-ARQ-03` | Criar PDF em Branco (tamanhos A4, Carta, Ofício/Legal, A3, A5, B4, B5, Personalizado; retrato/paisagem) | `QuickFunction_FileMenu_CreateBlankPdf`, `PageSize_*` | Nativo Completo | [x] |
| `REQ-ARQ-04` | Criar PDF a partir de Imagens, Texto, HTML, Markdown ou documentos Office (`.docx`, `.xlsx`, `.pptx`) | `QuickFunction_FileMenu_CreateFromFile` | Nativo Completo | [x] |
| `REQ-ARQ-05` | Criar PDF a partir da Área de Transferência (imagem ou texto copiado) | `QuickFunction_FileMenu_CreateFromClipboard` | Nativo Completo | [x] |
| `REQ-ARQ-06` | Criar Portfólio de PDF (empacotar múltiplos arquivos anexados em um PDF contêiner) | `QuickFunction_FileMenu_CreatePortfolio`, `Portfolio_*` | Nativo Completo | [x] |
| `REQ-ARQ-07` | Salvar (`Ctrl+S`), Salvar Como (`Ctrl+Shift+S`), Salvar Cópia sem marca d'água e confirmação ao fechar modificado | `QuickFunction_FileMenu_Save`, `SaveAs` | Nativo Completo | [x] |
| `REQ-ARQ-08` | Impressão Avançada: escolha de impressora, intervalo (todas/atual/personalizado/pares/ímpares), orientação, ajuste à página, múltiplas páginas por folha (2, 4, 6, 9, 16) e modo livreto/frente-e-verso | `Print_*`, `FilePrint_*` | Nativo Completo | [x] |
| `REQ-ARQ-09` | Propriedades do Documento (Título, Autor, Assunto, Palavras-chave, Criador, Produtor, versão PDF, nº páginas, tamanho, lista de fontes incorporadas e status de segurança) | `QuickFunction_FileMenu_Properties`, `Info_DocProperty_*` | Nativo Completo | [x] |
| `REQ-ARQ-10` | Preferências do Aplicativo (Tema Claro/Escuro, layout padrão de página, unidade de medida `mm/cm/in/pt`, pasta padrão de saída, motor OCR, identidade de autor para comentários/carimbos) | `QuickFunction_FileMenu_Preferences`, `GeneralConfig_*`, `Theme_*`, `UnitKind_*` | Nativo Completo | [x] |
| `REQ-ARQ-11` | Captura de Tela (recorte de região da página ou tela como imagem / novo PDF) | `QuickFunction_ToolRibbon_Snapshot`, `ScreenshotForm_*` | Nativo Completo | [x] |
| `REQ-ARQ-12` | Digitalização via Scanner (WIA Windows) | `AllToolTitle_Scan`, `Scan_*` | Local Adaptado (Importação de imagens/scans) | [ ] |

### 3.2 Visualização, Navegação e Pesquisa (`Início` / `Ver`)

| ID | Funcionalidade | Referência PDFelement 12 | Escopo no App | Checklist |
|---|---|---|---|---|
| `REQ-VIS-01` | Múltiplas Abas de Documentos (`Ctrl+Tab` / `Ctrl+Shift+Tab`, fechar aba, fechar outras abas, indicador de modificação `*`) | `HotKey_FileTabActiveNextFile`, `CloseMultiTabs` | Nativo Completo | [x] |
| `REQ-VIS-02` | Controles de Zoom: `+`, `-`, `Ctrl+Roda`, caixa de porcentagem (25% a 400%), Tamanho Real (100%), Ajustar à Largura, Ajustar à Altura e Ajustar Página à Janela | `QuickFunction_ViewRibbon_Zoom*`, `FitWidth`, `FitHeight`, `FitPage`, `ActualSize` | Nativo Completo | [x] |
| `REQ-VIS-03` | Modos de Layout: Página Única, Página Única Contínua (rolagem), Duas Páginas Lado a Lado, Duas Páginas Contínuas | `View_Single`, `View_SingleContinue`, `View_Facing`, `View_FacingContinue` | Nativo Completo | [x] |
| `REQ-VIS-04` | Modo Leitura em Tela Cheia (`F11` / `Esc`) e alternância de tema Claro/Escuro (com modo leitura noturna opcional invertendo canvas) | `FullScreenReading_*`, `Theme_LightTheme`, `Theme_DarkTheme` | Nativo Completo | [x] |
| `REQ-VIS-05` | Navegação de Páginas: Primeira, Anterior, Próxima, Última, Ir para Página `N`, histórico de Vista Anterior/Seguinte | `QuickFunction_ViewRibbon_FirstPage`..`LastPage`, `NamedAction_Name_GoBack` | Nativo Completo | [x] |
| `REQ-VIS-06` | Painel Lateral Esquerdo Retrátil com abas: **Miniaturas**, **Marcadores (Bookmarks)**, **Anotações/Comentários**, **Anexos**, **Camadas (OCG)** e **Assinaturas** | `QuickFunction_Navigate*`, `HotKey_Sidebar*` | Nativo Completo | [x] |
| `REQ-VIS-07` | Gerenciamento de Marcadores (Bookmarks): árvore hierárquica, adicionar, renomear, excluir, definir página destino atual e navegar ao clicar | `Bookmark_*`, `BookmarkList_*` | Nativo Completo | [x] |
| `REQ-VIS-08` | Painel Direito Contextual de Propriedades (adapta-se automaticamente ao objeto selecionado: texto, imagem, anotação, forma, campo de formulário ou documento) | `RightSideView_Properties`, `ObjectAlignmentPage_*` | Nativo Completo | [x] |
| `REQ-VIS-09` | Barra de Status inferior retrátil (contador de páginas, zoom slider, modos de exibição rápidos, modo cursor Mão/Seleção) | `StatusBar_*` | Nativo Completo | [x] |
| `REQ-VIS-10` | Pesquisa Rápida (`Ctrl+F`) com destaque de todas as ocorrências, próximo/anterior, diferenciar maiúsculas e palavra inteira | `QuickFunction_NavigateSearch`, `HotKey_FindNextSearch` | Nativo Completo | [x] |
| `REQ-VIS-11` | Buscar e Substituir Texto (`Ctrl+H`) diretamente no PDF | `QuickFunction_NavigateSearchReplace`, `SearchReplace_*` | Nativo Completo | [x] |
| `REQ-VIS-12` | Pesquisa Avançada (`Ctrl+Shift+F`) em todos os documentos abertos ou em uma pasta de PDFs | `AdvancedSearch_*` | Nativo Completo | [x] |
| `REQ-VIS-13` | Ferramenta Mão (pan/arrastar página), Ferramenta Selecionar Texto (copiar texto com precisão) e Visualização Lado a Lado (Mosaico) | `HotKey_SwitchModelSwitchToHand`, `SwitchToSelect`, `TileVertical` | Nativo Completo | [x] |
| `REQ-VIS-14` | Leitura em Voz Alta (TTS local do Windows SAPI5 em Português para página atual ou documento inteiro) | `ReadAloud_*` | Local Adaptado (Windows SAPI5) | [x] |

### 3.3 Edição de Conteúdo (`Editar`)

| ID | Funcionalidade | Referência PDFelement 12 | Escopo no App | Checklist |
|---|---|---|---|---|
| `REQ-EDT-01` | Edição direta de blocos de texto existentes no PDF (seleção interativa no canvas, edição em Modo Parágrafo ou Modo Linha, redimensionamento e movimentação da caixa) | `QuickFunction_EditRibbon_EditMode`, `EditModeLine`, `EditModeParagraph` | Nativo Completo | [x] |
| `REQ-EDT-02` | Adicionar Novo Bloco de Texto em qualquer coordenada da página | `QuickFunction_EditRibbon_AddText` | Nativo Completo | [x] |
| `REQ-EDT-03` | Formatação completa de texto: Família da fonte, Tamanho, Negrito, Itálico, Sublinhado, Tachado, Sobrescrito, Subscrito, Cor do texto, Alinhamento (Esquerda, Centro, Direita, Justificado) e Espaçamento | `FontStyle_*`, `TextAlignKind_*`, `HotKey_TextEdit*` | Nativo Completo | [x] |
| `REQ-EDT-04` | Inserir, Selecionar, Mover, Redimensionar, Girar, Inverter, Recortar, Substituir, Extrair/Salvar como e Excluir Imagens na página | `QuickFunction_EditRibbon_AddImage`, `EditMenu_SaveImage` | Nativo Completo | [x] |
| `REQ-EDT-05` | Adicionar, Editar e Excluir Links interativos (Ir para Página `N`, Abrir URL Web, Abrir Arquivo Local) com estilo de borda configurável | `QuickFunction_EditRibbon_Link`, `LinkGoto`, `LinkWeb`, `LinkFile` | Nativo Completo | [x] |
| `REQ-EDT-06` | Marca d'Água (Adicionar, Atualizar e Remover): texto personalizado ou imagem, fonte/cor, tamanho, rotação livre, opacidade, escala, posição/mosaico, camada (acima/abaixo) e intervalo de páginas | `Function_Watermark*`, `TagName_Watermark`, `Chat_Action_*Watermark` | Nativo Completo | [x] |
| `REQ-EDT-07` | Plano de Fundo da Página (Adicionar, Atualizar e Remover): cor sólida ou imagem de fundo com opacidade, escala e intervalo de páginas | `TagName_Background`, `Chat_Action_*Background` | Nativo Completo | [x] |
| `REQ-EDT-08` | Cabeçalho e Rodapé (Adicionar, Atualizar e Remover): 6 zonas (Sup./Inf. × Esq./Centro/Dir.), macros dinâmicas (`<<Página>>`, `<<Total>>`, `<<Data>>`, `<<Arquivo>>`), fonte, cor, margens e intervalo | `HeaderFooter_*`, `TagName_HeaderFooter` | Nativo Completo | [x] |
| `REQ-EDT-09` | Numeração de Bates (Adicionar, Atualizar e Remover): prefixo, sufixo, quantidade de dígitos (ex.: `000001`), número inicial, posição nas 6 zonas, fonte/cor e suporte a múltiplos documentos sequenciais | `TagName_BatesNumber`, `Chat_Action_*BatesNumber` | Nativo Completo | [x] |
| `REQ-EDT-10` | Alinhamento e Distribuição de objetos editáveis (Esquerda, Centro, Direita, Topo, Meio, Base) | `ContextMenu_Alignment`, `ContextMenu_Distribute` | Nativo Completo | [x] |
| `REQ-EDT-11` | Pilha de Desfazer (`Ctrl+Z`) e Refazer (`Ctrl+Y`) multi-nível com snapshot eficiente das operações | `EditMenu_Undo`, `EditMenu_Redo` | Nativo Completo | [x] |
| `REQ-EDT-12` | Verificação Ortográfica básica em Português nos textos editados | `Spell_*` | Extensão futura opcional | [ ] |

### 3.4 Anotações, Revisão e Medição (`Anotar`)

| ID | Funcionalidade | Referência PDFelement 12 | Escopo no App | Checklist |
|---|---|---|---|---|
| `REQ-ANO-01` | Marcações de texto nativas PDF: **Destaque (Marca-texto)**, **Destaque de Área**, **Sublinhado**, **Tachado (Rasurado)**, **Linha Ondulada (Squiggly)** e **Cursor de Inserção (Caret)** | `QuickFunction_CommentRibbon_Highlight`..`InsertCaret` | Nativo Completo | [x] |
| `REQ-ANO-02` | Notas Autoadesivas (Sticky Notes) com ícone/cor, autor, data e diálogo de edição/respostas | `QuickFunction_CommentRibbon_Note`, `Annot_AddReply` | Nativo Completo | [x] |
| `REQ-ANO-03` | Anotações de Texto: **Máquina de Escrever (TypeWriter)**, **Caixa de Texto (TextBox)** e **Texto Explicativo com Seta (Callout)** | `TypeWriter`, `TextBox`, `Callout` | Nativo Completo | [x] |
| `REQ-ANO-04` | Formas Geométricas e Desenho: **Retângulo**, **Oval/Círculo**, **Linha**, **Seta**, **Polilinha (Linhas Conectadas)**, **Polígono**, **Nuvem**, além de marcas rápidas (Check ✓, X ✗) com cor de borda, preenchimento, espessura, estilo (sólido/tracejado) e opacidade | `AnnotName_*`, `AnnotLibrary_*`, `BorderStyleKind_*` | Nativo Completo | [x] |
| `REQ-ANO-05` | Desenho à Mão Livre (**Lápis / Ink**) com cor/espessura ajustáveis e **Borracha** | `QuickFunction_CommentRibbon_Pencil`, `Eraser` | Nativo Completo | [x] |
| `REQ-ANO-06` | **Carimbos**: Biblioteca embutida (Padrão: *Aprovado, Confidencial, Rascunho, Revisado, Urgente, Pago, Cópia*; Dinâmicos com autor + data/hora; *Assine Aqui*) + **Criar Carimbo Personalizado** (texto estilizado ou imagem PNG/JPG) e Gerenciador de Carimbos | `QuickFunction_CommentRibbon_Stamp*`, `Info_Stamp_*` | Nativo Completo | [x] |
| `REQ-ANO-07` | **Assinatura Manuscrita / Visual**: Pad de desenho com mouse/caneta, assinatura digitada em fontes caligráficas ou importação de imagem (com remoção automática de fundo branco) + biblioteca salva localmente | `QuickFunction_CommentRibbon_Signature`, `Sign_TextFont_*` | Nativo Completo | [x] |
| `REQ-ANO-08` | Anexo de Arquivo embutido na página (pin de anexo clicável para salvar/abrir) | `QuickFunction_CommentRibbon_Attachment`, `AttachmentList_*` | Nativo Completo | [x] |
| `REQ-ANO-09` | Ferramentas de Medição: **Distância**, **Perímetro** e **Área** com escala/unidade configurável (`mm`, `cm`, `in`, `pt`) | `QuickFunction_CommentRibbon_Measure`, `Distance`, `Perimeter`, `Area` | Nativo Completo | [x] |
| `REQ-ANO-10` | Gestão de Revisão: Lista completa de anotações no painel lateral (filtro por tipo/autor/página), Mostrar/Ocultar comentários, Exportar/Importar comentários (JSON/XFDF) e Gerar PDF de Resumo de Comentários | `AnnotsSummary_*`, `QuickFunction_NavigateAnnotation*`, `HotKey_CommentHideAnnots` | Nativo Completo | [x] |

### 3.5 Organização de Páginas (`Páginas`)

| ID | Funcionalidade | Referência PDFelement 12 | Escopo no App | Checklist |
|---|---|---|---|---|
| `REQ-PAG-01` | Modo Grade de Miniaturas com slider de tamanho de miniatura, seleção múltipla (`Ctrl`/`Shift`), seleção rápida (Todas, Pares, Ímpares, Retrato, Paisagem) | `QuickFunction_PageRibbon_ZoomIn/Out`, `PageRangePanel_*` | Nativo Completo | [x] |
| `REQ-PAG-02` | Reordenar Páginas via **Drag-and-Drop** (tanto na grade de Páginas quanto na barra lateral de Miniaturas) | `AllToolSubtitle_OrganizePages` | Nativo Completo | [x] |
| `REQ-PAG-03` | Inserir Páginas: Página em Branco, de outro(s) PDF(s) (com intervalo), ou de Imagens, em posição específica (início, fim, antes/depois da página `N`) | `QuickFunction_PageRibbon_Insert*`, `InsertPage_*` | Nativo Completo | [x] |
| `REQ-PAG-04` | Excluir páginas selecionadas/intervalo e **Detectar & Excluir Páginas em Branco** automaticamente | `QuickFunction_PageRibbon_DeletePage`, `DeleteBlankPage_*` | Nativo Completo | [x] |
| `REQ-PAG-05` | Extrair Páginas (como um único PDF ou um PDF separado por página, com opção de excluir do original) | `QuickFunction_PageRibbon_Extract`, `ExtractPagesForm_*` | Nativo Completo | [x] |
| `REQ-PAG-06` | Dividir PDF (Split): por número fixo de páginas por arquivo, por tamanho máximo aproximado (MB), por marcadores de 1º nível ou por intervalos personalizados | `QuickFunction_PageRibbon_Split`, `SplitPage_*`, `SplitByBookmark_*` | Nativo Completo | [x] |
| `REQ-PAG-07` | Mesclar / Combinar múltiplos PDFs (e imagens) com escolha de intervalo por arquivo, reordenação e geração opcional de marcadores por documento | `AllToolTitle_Combine`, `Function_Combine*` | Nativo Completo | [x] |
| `REQ-PAG-08` | Substituir Páginas por páginas de outro PDF mantendo marcadores/estrutura | `QuickFunction_PageRibbon_Replace` | Nativo Completo | [x] |
| `REQ-PAG-09` | Girar Páginas (`90° horário`, `90° anti-horário`, `180°`) individualmente, por seleção ou por intervalo (todas/pares/ímpares) | `QuickFunction_PageRibbon_Rotate*` | Nativo Completo | [x] |
| `REQ-PAG-10` | Recortar Páginas (Crop): retângulo interativo visual ou margens numéricas (`Top/Bottom/Left/Right`), controle de Caixas de Página (`CropBox`, `TrimBox`, `BleedBox`, `ArtBox`), aplicar a páginas selecionadas/todas e restaurar corte | `AllToolTitle_Crop`, `PageBox_*`, `CropPageSize` | Nativo Completo | [x] |
| `REQ-PAG-11` | Redimensionar Páginas (A4, Carta, Ofício, A3, A5, B5, Personalizado) e Mesclar 2 páginas em 1 folha (lado a lado ou cima/baixo) | `AdjustedPageSize`, `MergePages_*` | Nativo Completo | [x] |
| `REQ-PAG-12` | Rótulos/Legendas de Página (ex.: numeração romana `i, ii, iii` para prefácio e arábica `1, 2, 3` para corpo) | `QuickFunction_PageRibbon_PageLabel`, `PageLabelSettingsForm_*` | Nativo Completo | [x] |
| `REQ-PAG-13` | Achatamento (Flatten PDF): fundir permanentemente anotações e campos de formulário ao conteúdo visual da página | `QuickFunction_ToolRibbon_FlattenFile`, `FileSuffix_Flatten` | Nativo Completo | [x] |

### 3.6 Conversão e Exportação (`Converter`)

| ID | Funcionalidade | Referência PDFelement 12 | Escopo no App | Checklist |
|---|---|---|---|---|
| `REQ-CNV-01` | PDF → **Word (`.docx`)** preservando parágrafos, títulos, formatação de fonte, tabelas e imagens embutidas | `QuickFunction_ConvertRibbon_ToWord` | Nativo Completo | [x] |
| `REQ-CNV-02` | PDF → **Excel (`.xlsx`)** com detecção automática de tabelas (uma planilha por página ou tabela consolidada) | `QuickFunction_ConvertRibbon_ToExcel`, `Table_*` | Nativo Completo | [x] |
| `REQ-CNV-03` | PDF → **PowerPoint (`.pptx`)** convertendo cada página em slide com caixas de texto/imagens ou renderização de alta fidelidade | `QuickFunction_ConvertRibbon_ToPpt` | Nativo Completo | [x] |
| `REQ-CNV-04` | PDF → **Imagem** (`.png`, `.jpg`, `.tiff`, `.bmp`, `.webp`) com DPI configurável (100 a 600 DPI), intervalo de páginas e opção "Cada página separada" ou "Imagem longa única" | `QuickFunction_ConvertRibbon_ToImage`, `Dpi_*` | Nativo Completo | [x] |
| `REQ-CNV-05` | PDF → **Texto Simples (`.txt`)**, **HTML (`.html`)**, **RTF (`.rtf`)** e **Markdown (`.md`)** | `ToText`, `ToHtml`, `ToRtf` | Nativo Completo | [x] |
| `REQ-CNV-06` | PDF → **PDF/A** (otimizado para arquivamento de longo prazo com metadados XMP e incorporação de fontes) | `QuickFunction_ConvertRibbon_ToPdfA` | Local Adaptado (PDF/A-1b/2b best-effort) | [x] |
| `REQ-CNV-07` | Criação de PDF a partir de múltiplos formatos (`.png`, `.jpg`, `.tiff`, `.bmp`, `.webp`, `.txt`, `.md`, `.html`, `.docx`, `.xlsx`, `.pptx`) — com suporte puro Python + automação opcional do MS Office local se presente | `AllToolTitle_Create`, `AllToolSubtitle_Create` | Nativo Completo | [x] |
| `REQ-CNV-08` | Reconhecimento e cópia/exportação de Tabelas individuais para área de transferência / CSV / Excel | `QuickFunction_ToolRibbon_RecognitionTable`, `Table_*` | Nativo Completo | [x] |

### 3.7 OCR — Reconhecimento Óptico de Caracteres (`Ferramentas` / `OCR`)

| ID | Funcionalidade | Referência PDFelement 12 | Escopo no App | Checklist |
|---|---|---|---|---|
| `REQ-OCR-01` | Detecção automática de PDF digitalizado (páginas compostas apenas por imagem sem camada de texto) exibindo banner sugestivo de OCR | `Convert_OcrDetected`, `Ocr_ScannedFile` | Nativo Completo | [x] |
| `REQ-OCR-02` | **OCR de PDF Pesquisável**: reconhece texto de páginas escaneadas e injeta camada de texto invisível (`render_mode=3`) alinhada às coordenadas exatas das palavras, preservando 100% da aparência original | `AllToolTitle_Ocr`, `Function_Ocr*` | Nativo Completo | [x] |
| `REQ-OCR-03` | **OCR para Texto Editável / Exportação**: extrai o texto reconhecido para edição direta, `.txt` ou `.docx` | `AllToolSubtitle_Ocr` | Nativo Completo | [x] |
| `REQ-OCR-04` | **Área de OCR**: selecionar retângulo específico no canvas e reconhecer texto apenas daquela região (copiando ou inserindo como texto) | `QuickFunction_ToolRibbon_OCRArea` | Nativo Completo | [x] |
| `REQ-OCR-05` | Suporte nativo offline a **Português (com acentuação completa)**, Inglês e Espanhol, com DPI de renderização ajustável (150–400 DPI) e seleção de intervalo de páginas | `OCR_Language_Portuguese`, `OcrSetting_*` | Nativo Completo | [x] |
| `REQ-OCR-06` | Pré-processamento de digitalizações: correção automática de inclinação (**Deskew**), contraste e melhoria de nitidez | `FileSuffix_Deskew`, `FileSuffix_Enhance` | Nativo Completo | [x] |

### 3.8 Formulários Interativos (`Formulário`)

| ID | Funcionalidade | Referência PDFelement 12 | Escopo no App | Checklist |
|---|---|---|---|---|
| `REQ-FRM-01` | Preenchimento interativo direto de formulários PDF (AcroForm) existentes, com realce visual de campos preenchíveis | `QuickFunction_FormRibbon_FormPreview` | Nativo Completo | [x] |
| `REQ-FRM-02` | Modo de Criação/Edição de Formulários com todos os 9 tipos de campos: **Texto**, **Caixa de Seleção (CheckBox)**, **Botão de Opção (Radio)**, **Lista Suspensa (ComboBox)**, **Caixa de Listagem (ListBox)**, **Botão de Ação**, **Assinatura Digital**, **Campo de Imagem** e **Campo de Data** | `QuickFunction_FormRibbon_TextField`..`DateField`, `Fields_*` | Nativo Completo | [x] |
| `REQ-FRM-03` | Painel de Propriedades do Campo: Nome, Tooltip, Somente Leitura, Obrigatório, Multilinha, Fonte/Tamanho/Cor, Borda/Preenchimento, Alinhamento, Opções de lista, Valor padrão e Formatação/Validação (Número, Porcentagem, Data, CEP, Telefone, CPF/CNPJ, Máscara) | `Fields_Properties_*`, `FieldFormatType_*`, `SpecialFormatType_*` | Nativo Completo | [x] |
| `REQ-FRM-04` | Reconhecimento Automático de Formulário (detecção heurística de caixas, linhas sublinhadas e quadrados de checkbox em formulários estáticos para convertê-los em campos interativos) | `QuickFunction_FormRibbon_FieldRecognition` | Nativo Completo | [x] |
| `REQ-FRM-05` | Alinhar e Centralizar múltiplos campos de formulário (esquerda, direita, topo, base, centro horizontal/vertical) | `QuickFunction_FormRibbon_Align*` | Nativo Completo | [x] |
| `REQ-FRM-06` | Limpar/Redefinir campos do formulário para valores padrão | `QuickFunction_FormRibbon_Clear` | Nativo Completo | [x] |
| `REQ-FRM-07` | Importar e Exportar dados de formulário em `.json`, `.csv` e `.xfdf` (além de extração para planilha `.xlsx`) | `QuickFunction_FormRibbon_DataExport/Import`, `DataExtract_*` | Nativo Completo | [x] |

### 3.9 Segurança, Redação, Assinatura Digital e Comparação (`Proteger`)

| ID | Funcionalidade | Referência PDFelement 12 | Escopo no App | Checklist |
|---|---|---|---|---|
| `REQ-SEG-01` | Criptografia AES-256 com **Senha de Abertura** e **Senha de Permissões** (controle granular: Impressão proibida/baixa/alta resolução, Cópia de texto/imagens, Edição, Anotações, Preenchimento de formulários, Montagem de páginas) + Remover Segurança | `QuickFunction_ProtectRibbon_Password`, `SecurityPanel_*` | Nativo Completo | [x] |
| `REQ-SEG-02` | **Redação / Tarja Preta Definitiva**: marcar áreas no canvas com texto de sobreposição/cor personalizável e aplicar redação removendo **irreversivelmente** o texto, vetores e pixels subjacentes do arquivo PDF | `QuickFunction_ProtectRibbon_MarkRedaction`, `ApplyRedaction` | Nativo Completo | [x] |
| `REQ-SEG-03` | **Pesquisar e Redigir (Smart Redact Local)**: busca por termo exato ou padrões pré-definidos (CPF, CNPJ, E-mail, Telefone, Cartão de Crédito, Regex customizada) para marcar e tarjar todas as ocorrências em lote no documento | `QuickFunction_ProtectRibbon_SearchRedaction`, `Redaction_SmartRedact` | Nativo Completo | [x] |
| `REQ-SEG-04` | **Remover Dados Ocultos (Sanitização)**: limpar metadados (Info/XMP), histórico/objetos órfãos, comentários, anexos e dados de formulário sob demanda | `AllToolTitle_RemoveHiddenData`, `RemoveHiddenInfo_*` | Nativo Completo | [x] |
| `REQ-SEG-05` | **Assinatura Digital Criptográfica (Certificado)**: assinar PDF com certificado PKCS#12 (`.pfx`/`.p12`, ex.: e-CPF/e-CNPJ A1 ou certificado autoassinado gerado no próprio app), informando Motivo, Localização e carimbo visual, além de **Validar Assinaturas** | `QuickFunction_ProtectRibbon_SignDocument`, `ValidateSignature`, `Certificate_*`, `DigitalSignature_*` | Nativo Completo | [x] |
| `REQ-SEG-06` | **Compressão / Otimização de PDF**: perfis (Baixa/Alta Qualidade, Média/Padrão, Alta/Pequeno, Máxima/Ultra) com reamostragem inteligente de imagens, deduplicação de objetos, limpeza de streams e relatório de redução (`Antes → Depois`, `% economizado`) | `AllToolTitle_Optimize`, `Optimize_*` | Nativo Completo | [x] |
| `REQ-SEG-07` | **Comparar Dois PDFs**: comparação textual e visual lado a lado destacando inserções, exclusões e alterações por página com relatório navegável | `AllToolTitle_Compare`, `Comparison_*` | Nativo Completo | [x] |

### 3.10 Processamento em Lote (`Lote`)

| ID | Funcionalidade | Referência PDFelement 12 | Escopo no App | Checklist |
|---|---|---|---|---|
| `REQ-LOT-01` | Central Unificada de Processamento em Lote com drag-and-drop de múltiplos arquivos/pastas, barra de progresso individual e global, cancelamento seguro e log de resultados | `AllToolGroup_Batch`, `HotKey_BatchProcess` | Nativo Completo | [x] |
| `REQ-LOT-02` | **Converter em Lote** (múltiplos PDFs → Word, Excel, PowerPoint, Imagens ou TXT) | `AllToolTitle_BatchConvert` | Nativo Completo | [x] |
| `REQ-LOT-03` | **Criar PDFs em Lote** (múltiplas imagens/documentos → PDFs individuais ou combinados) | `AllToolTitle_BatchCreate` | Nativo Completo | [x] |
| `REQ-LOT-04` | **Comprimir em Lote** (otimização massiva com relatório total de economia de espaço) | `AllToolTitle_BatchOptimize` | Nativo Completo | [x] |
| `REQ-LOT-05` | **OCR em Lote** (tornar pastas inteiras de PDFs digitalizados pesquisáveis) | `AllToolTitle_BatchOcr` | Nativo Completo | [x] |
| `REQ-LOT-06` | **Marca d'Água em Lote**, **Plano de Fundo em Lote**, **Cabeçalho/Rodapé em Lote** e **Numeração de Bates em Lote** (sequencial contínua entre arquivos) | `BatchWatermark`, `BatchBackground`, `BatchHeaderFooter`, `BatchBatesNumber` | Nativo Completo | [x] |
| `REQ-LOT-07` | **Segurança / Senha em Lote** e **Assinatura Digital em Lote** | `AllToolTitle_BatchSecurity`, `AllToolTitle_BatchSign` | Nativo Completo | [x] |
| `REQ-LOT-08` | **Dividir em Lote**, **Recortar em Lote**, **Excluir Páginas em Branco em Lote** e **Extrair Dados/Texto em Lote** | `BatchSplit`, `BatchCrop`, `BatchDeleteBlankPages`, `BatchExtractData` | Nativo Completo | [x] |

### 3.11 Itens Proprietários / Nuvem do PDFelement 12 Intencionalmente Removidos

- **Wondershare Cloud / Google Drive / Dropbox / BaiduPan OAuth**, **E-Sign SaaS por e-mail pago**, **Loja TemplateMall paga**, **Wondershare AI / ChatGPT pago em nuvem**, **Assistente de Recibos pago**, **Telas de Trial/Desconto/Assinatura/Anti-Pirataria/Telemetria**: deliberadamente omitidos para garantir software 100% privado, local, rápido e livre de qualquer paywall ou dependência externa.

---

## 4. Arquitetura Proposta — Editor de PDF do Diego (Fase 2)

### 4.1 Stack Tecnológica Selecionada

Foi avaliado o ambiente local desta máquina Windows: o **Python 3.13.9** já está instalado (`C:\Users\diega\AppData\Local\Programs\Python\Python313\python.exe`), enquanto Node.js, Rust e .NET SDK não estão instalados. Além disso, a combinação **Python 3.13 + PySide6 (Qt 6) + PyMuPDF (MuPDF em C)** entrega renderização sub-50ms por página, edição nativa de PDF sem limitações de browser, manipulação binária real de redação/criptografia/formulários e empacotamento direto para `.exe` Windows.

| Camada | Biblioteca (Open-Source) | Licença | Responsabilidade |
|---|---|---|---|
| **Interface Desktop (UI/UX)** | `PySide6` (Qt 6) | LGPLv3 | Janela principal Ribbon, `QGraphicsView` acelerado para canvas/edição/anotações, abas múltiplas, docks retráteis, temas Claro/Escuro em QSS e impressão nativa (`QPrinter`). |
| **Motor PDF Principal** | `PyMuPDF` (`fitz`) | AGPLv3 | Renderização ultra-rápida em DPI dinâmico, edição de texto/imagens/links, anotações nativas, marcadores, formulários AcroForm, redação definitiva real, marcas d'água, cabeçalho/rodapé, Bates, crop, merge, split, compressão, AES-256, camada invisível OCR. |
| **Utilitários PDF & Tabelas** | `pypdf` + `pdfplumber` | BSD-3 / MIT | Extração precisa de tabelas/células para Excel/CSV, inspeção de metadados e validação complementar de PDFs. |
| **Conversão Office** | `python-docx`, `openpyxl`, `python-pptx` | MIT | Exportação de PDF para `.docx`, `.xlsx` e `.pptx` e geração reversa de PDF (com suporte opcional a MS Office COM se presente). |
| **Processamento de Imagem** | `Pillow` + `numpy` | HPND / BSD | Manipulação de imagens, remoção de fundo de assinaturas, deskew/aprimoramento pré-OCR, exportação PNG/JPG/TIFF/WEBP. |
| **OCR Offline (Português)** | `rapidocr` + `onnxruntime` (+ `pytesseract` opcional) | Apache-2.0 | OCR 100% offline, rápido e autocontido (PP-OCRv6 embarcado, sem exigir instalação manual do Tesseract), com suporte completo a acentuação em português e geração de bounding boxes para PDF pesquisável. |
| **Assinatura Digital Criptográfica** | `cryptography` + `pyHanko` (ou `endesive`) | Apache-2.0 / MIT | Geração de certificado local autoassinado, assinatura PKCS#12 (`.pfx`/`.p12`) em conformidade PDF e validação de assinaturas. |
| **Testes Automatizados** | `pytest` + `pytest-qt` | MIT | Testes unitários e de integração para cada motor de PDF e smoke tests headless da interface. |
| **Empacotamento Windows** | `PyInstaller` | GPLv2+ (exceção bootloader) | Geração do executável `Editor de PDF do Diego.exe` com ícone customizado, splash screen e metadados de versão Windows. |

### 4.2 Diagrama de Arquitetura

```mermaid
flowchart TD
    UI["Interface Desktop PySide6<br/>(Ribbon 8 Abas · Canvas Interativo · Sidebars · Temas)"]
    Workers["Workers Assíncronos (QThreadPool)<br/>OCR · Conversão · Compressão · Lote · Comparação"]
    State["Gestor de Documentos e Histórico<br/>(Abas · Pilha Undo/Redo · Sessão · Preferências)"]

    subgraph Core["Núcleo Modular (100% Código Próprio)"]
        DocEng["DocumentEngine<br/>Render · Busca · Bookmarks · Metadata · Print"]
        EditEng["EditEngine<br/>Texto · Imagens · Links · Watermark · Header/Footer · Bates"]
        AnnotEng["AnnotEngine<br/>Destaques · Notas · Formas · Lápis · Carimbos · Medição"]
        PageEng["PageEngine<br/>Organizar · Inserir · Extrair · Split · Merge · Crop · Flatten"]
        ConvEng["ConvertEngine<br/>Word · Excel · PPT · Imagens · TXT/HTML/RTF · Criar PDF"]
        OcrEng["OcrEngine<br/>RapidOCR/Tesseract · PDF Pesquisável · Área OCR · Deskew"]
        FormEng["FormEngine<br/>AcroForm CRUD · Reconhecimento · Import/Export Dados"]
        SecEng["SecurityEngine<br/>AES-256 · Redação Real · Sanitizar · Assinatura PKCS#12 · Compressão · Comparar"]
        BatchEng["BatchEngine<br/>Fila Paralela · 14 Operações em Lote · Relatórios"]
    end

    UI --> State
    UI --> Workers
    State --> DocEng
    State --> EditEng
    State --> AnnotEng
    State --> PageEng
    State --> FormEng
    Workers --> ConvEng
    Workers --> OcrEng
    Workers --> SecEng
    Workers --> BatchEng
```

### 4.3 Layout de Interface (UI/UX Inspirado em Ribbon Moderno)

- **Barra de Título & Acesso Rápido (QAT):** `Editor de PDF do Diego`, botões rápidos (Abrir, Salvar, Desfazer, Refazer, Imprimir, Alternar Tema Claro/Escuro) e abas de documentos abertos.
- **Faixa de Opções (Ribbon) com 8 Abas + Menu Arquivo:**
  1. `Arquivo` (menu backstage: Tela Inicial, Novo, Abrir, Recentes, Salvar, Salvar Como, Exportar, Imprimir, Propriedades, Preferências, Sobre).
  2. `Início` (Mão, Selecionar, Zoom, Modos de Visualização, Busca, Busca Avançada, Ler em Voz Alta, Captura, Atalhos rápidos).
  3. `Editar` (Editar Texto, Adicionar Texto, Adicionar Imagem, Link, Marca d'Água, Plano de Fundo, Cabeçalho/Rodapé, Numeração de Bates, Buscar e Substituir).
  4. `Anotar` (Destaque, Sublinhar, Tachado, Ondulado, Nota, Máquina de Escrever, Caixa de Texto, Callout, Formas, Lápis, Borracha, Carimbo, Assinatura Visual, Medição, Anexo, Resumo).
  5. `Páginas` (Grade de Miniaturas Drag-and-Drop, Inserir, Excluir, Excluir em Branco, Extrair, Dividir, Mesclar, Substituir, Girar, Recortar, Redimensionar, Rótulos, Achatar).
  6. `Converter` (Para Word, Para Excel, Para PowerPoint, Para Imagem, Para Texto/HTML/RTF/MD, Para PDF/A, Extrair Tabelas, Criar PDF de Arquivos).
  7. `Formulário` (Preencher/Pré-visualizar, Editar, 9 Tipos de Campos, Reconhecer Campos, Alinhar, Limpar, Importar/Exportar Dados).
  8. `Proteger` (Criptografar/Senha, Marcar Redação, Pesquisar e Redigir, Aplicar Redação, Remover Dados Ocultos, Assinar Digitalmente, Validar Assinaturas, Comprimir PDF, Comparar PDFs).
  9. `Lote` (Central de Processamento em Lote cobrindo todas as operações simultâneas).
- **Painel Esquerdo Retrátil:** Miniaturas (drag-and-drop), Marcadores, Anotações, Anexos, Camadas, Assinaturas.
- **Área Central:** `QGraphicsView` com renderização nítida em HiDPI, overlays vetoriais interativos para edição/anotação/recorte/redação/formulários e navegação suave.
- **Painel Direito Contextual:** Propriedades dinâmicas (Fonte, Tamanho, Cor, Opacidade, Borda, Alinhamento, Coordenadas, Atributos de Campo).

### 4.4 Estrutura de Pastas do Projeto (`editor-pdf-diego`)

```text
C:\Users\diega\.gemini\antigravity\scratch\editor-pdf-diego\
├── ESPECIFICACAO_FUNCIONAL.md
├── README.md
├── pyproject.toml
├── requirements.txt
├── build_exe.py                  # Script PyInstaller + metadados Windows + ícone
├── app_main.py                   # Ponto de entrada com Splash Screen
├── assets/
│   ├── icons/                    # Ícones SVG próprios gerados programaticamente
│   └── app_icon.ico              # Ícone original do Editor de PDF do Diego
├── src/
│   └── editor_pdf_diego/
│       ├── __init__.py
│       ├── config.py             # Identidade, preferências, recentes, carimbos/assinaturas salvos
│       ├── core/
│       │   ├── document_engine.py
│       │   ├── edit_engine.py
│       │   ├── annot_engine.py
│       │   ├── page_engine.py
│       │   ├── convert_engine.py
│       │   ├── ocr_engine.py
│       │   ├── form_engine.py
│       │   ├── security_engine.py
│       │   ├── compare_engine.py
│       │   └── batch_engine.py
│       └── ui/
│           ├── themes.py         # QSS moderno Claro e Escuro + ícones vetoriais SVG
│           ├── splash.py         # Splash Screen "Editor de PDF do Diego"
│           ├── main_window.py    # Janela principal, QAT, abas de documentos, atalhos
│           ├── ribbon.py         # Barra Ribbon de 8 abas + Menu Arquivo
│           ├── home_view.py      # Tela inicial (recentes, favoritos, drag-and-drop, ferramentas)
│           ├── pdf_canvas.py     # Canvas QGraphicsView (render, zoom, edição, anotações, crop, redação, forms)
│           ├── left_sidebar.py   # Miniaturas, Marcadores, Anotações, Anexos, Camadas, Assinaturas
│           ├── right_panel.py    # Painel contextual de propriedades
│           ├── page_grid_view.py # Modo Organizar Páginas em grade com Drag-and-Drop
│           ├── batch_dialog.py   # Central completa de Processamento em Lote
│           ├── dialogs/          # Diálogos modulares (Watermark, Header/Footer, Bates, OCR, Split, Merge,
│           │                     # Security, Signature Pad, Digital Cert, Print, Compare, Compress, About...)
│           └── workers.py        # QThreadPool workers com barra de progresso e cancelamento
└── tests/
    ├── conftest.py               # Fixtures PDF multi-página, escaneado, com formulário e tabelas
    ├── test_document_engine.py
    ├── test_edit_engine.py
    ├── test_annot_engine.py
    ├── test_page_engine.py
    ├── test_convert_engine.py
    ├── test_ocr_engine.py
    ├── test_form_engine.py
    ├── test_security_and_compare.py
    ├── test_batch_engine.py
    └── test_ui_smoke.py
```

---

## 5. Plano de Execução Incremental (Próximas Etapas)

1. **Bootstrap do Projeto & Ambiente:** criar estrutura `editor-pdf-diego`, ambiente virtual Python 3.13 (`.venv`) e instalar todas as bibliotecas open-source validadas.
2. **Implementação dos Motores Core (Módulo a Módulo):** construir os 10 motores de PDF (`document`, `edit`, `annot`, `page`, `convert`, `ocr`, `form`, `security`, `compare`, `batch`) com validação imediata via `pytest`.
3. **Construção da Interface Desktop Ribbon (PySide6):** implementar Tela Inicial, Splash Screen, Ribbon de 8 abas, Canvas interativo, Painéis Esquerdo/Direito, Grade de Páginas, Central de Lote, Diálogos completos e Temas Claro/Escuro.
4. **Testes Automatizados Completos:** executar toda a suíte `pytest` (operações de PDF + smoke tests de UI offscreen) garantindo 100% de aprovação.
5. **Empacotamento Final Windows (`.exe`):** gerar o executável `Editor de PDF do Diego.exe` via PyInstaller com ícone, metadados e verificação funcional de inicialização.

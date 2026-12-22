# 📄 RCPDFTool — Utilitário Local de PDFs
> **Desenvolvido por Gabriel Messias**

O **RCPDFTool** é um aplicativo completo, leve e totalmente offline para manipulação, visualização e conversão de documentos PDF. Projetado sob medida para despachantes e profissionais que lidam com grandes volumes de documentos, ele elimina a necessidade de fazer upload de arquivos confidenciais para a internet (como no iLovePDF), garantindo 100% de privacidade e sem limitações de tamanho de arquivos.

---

## 🚀 Como Usar

Você pode rodar o aplicativo de duas formas:
1. **Através do Executável Único (`RCPDFTool.exe`)**:
   - Acesse a pasta `dist/` e execute o arquivo `RCPDFTool.exe`.
   - O aplicativo iniciará um servidor local em segundo plano, abrirá automaticamente o navegador na interface de controle e ficará acessível pelo **ícone na Bandeja do Sistema (System Tray)** — onde é possível reabrir a interface, ativar/desativar **Iniciar com o Windows** ou encerrar o aplicativo.
   - Possui proteção contra múltiplas instâncias: se o aplicativo já estiver rodando na porta `5000`, executá-lo novamente apenas abre a interface no navegador.
2. **Pelo código-fonte**:
   - Execute `python app.py` no terminal e acesse `http://127.0.0.1:5000` no seu navegador.

O sistema possui dois modos principais de operação:
* **📁 Modo Pasta Local**: Escolha uma pasta do computador pelo botão **Procurar...** (seletor nativo do Windows) ou digite o caminho diretamente. O programa lista todos os arquivos compatíveis, processa localmente e salva os resultados em uma subpasta chamada `RCPDFTool_Output` (com botão **Abrir Pasta de Saída** direto na tela). Excelente para grandes lotes de arquivos, sem lentidão de upload/download.
* **☁️ Modo Upload Web**: Arraste e solte (ou selecione) os arquivos diretamente na interface, clique em processar e o navegador inicia o download automático dos arquivos gerados. Todo o processamento continua acontecendo 100% localmente no servidor interno.

---

## 🛠️ Ferramentas Disponíveis

### 1. Mesclar PDFs
* **Mesclagem Padrão**: Junta vários PDFs em um único arquivo, respeitando a ordem definida por arrastar e soltar (drag-and-drop) ou pelos botões de ordenação **A-Z / Z-A**.
* **Mesclagem em Lote (Modos Local e Upload)**: Anexa um arquivo base fixo (ex: uma procuração ou contrato) a dezenas de outros PDFs automaticamente, permitindo escolher se o arquivo base vai **antes** ou **depois** de cada documento. Gera um PDF individual por documento mantendo o nome original (no Modo Upload, baixa tudo agrupado em `.zip`).

### 2. Compactar PDFs
* Reduz o tamanho dos arquivos PDF otimizando as imagens internas e a estrutura do documento.
* **Prévia de Tamanho Real**: Antes de compactar, cada um dos 3 níveis exibe automaticamente o **tamanho final exato** e o percentual de redução (com amostragem inteligente para lotes muito grandes).
* **Três níveis de otimização**:
  - *Alta Compressão*: Menor tamanho possível, com redução mais agressiva da qualidade de imagem.
  - *Recomendada (Média)*: Equilíbrio ideal entre redução de tamanho e qualidade visual.
  - *Baixa Compressão*: Alta qualidade visual, com redução mais sutil de tamanho.

### 3. Dividir PDFs
* **Seleção Visual por Miniaturas**: Ao selecionar um PDF, todas as páginas são exibidas como miniaturas clicáveis, com atalhos para **Selecionar Todas**, **Inverter Seleção** e **Limpar Seleção**.
* **Seleção por Intervalos**: Também permite digitar intervalos específicos de páginas (ex: `1-3, 5, 8-12`) para extrair em um novo arquivo PDF.

### 4. Suíte de Conversão
* **JPG/PNG para PDF**: Transforma fotos e capturas de tela em PDF, com opção de **Converter e Mesclar Único Arquivo** ou **Converter Separadamente** (tanto no Modo Local quanto no Modo Upload).
* **PDF para JPG**: Extrai as páginas do PDF em imagens JPG de alta nitidez. Se gerar apenas 1 imagem, baixa diretamente em `.jpg`; se gerar múltiplas páginas/arquivos no Modo Upload, baixa em `.zip`.
* **Word para PDF**: Converte arquivos Word (`.docx`, `.doc`) em PDF de forma 100% offline (utiliza o Microsoft Word em segundo plano com fallback nativo em Python caso o Office não esteja disponível).
* **PDF para Word**: Transforma um PDF em documento Word (`.docx`) editável utilizando análise de layout.
* **Excel para PDF**: Converte planilhas Excel (`.xlsx`, `.xls`) em PDFs prontos para leitura/impressão (com fallback nativo em Python que funciona mesmo sem impressora instalada no Windows).
* **PDF para Excel**: Identifica e extrai tabelas estruturadas de dentro do PDF diretamente para uma planilha Excel (`.xlsx`) dividida por abas de páginas.
* **Download Inteligente**: Sempre que uma operação no Modo Upload gerar **apenas 1 arquivo**, ele é baixado diretamente no seu formato final (`.pdf`, `.jpg`, `.docx`, `.xlsx`), sem criar `.zip` desnecessário. Quando gerar **2 ou mais arquivos**, eles são agrupados automaticamente em um arquivo `.zip`.

### 5. Visualização, Zoom e Organização
* **Grade de Cards ou Modo Lista**: Alterne a exibição dos arquivos pela barra inferior, ordene de **A-Z / Z-A**, reordene por **drag-and-drop** e remova itens individualmente.
* **Modal de Zoom e Rotação Permanente**: Clique na **Lupa (🔍)** em qualquer card para visualizar em tela ampliada, navegar entre páginas, aplicar zoom e girar páginas — com botão **Salvar Giro** para gravar a rotação diretamente no arquivo.
* **Ajuda Integrada (`?`)**: Modal de guia rápido embutido na interface com o passo a passo de cada ferramenta.

---

## 💻 Tecnologias Utilizadas na Criação

O projeto foi construído utilizando as seguintes linguagens, frameworks e bibliotecas:

### Backend (Python 3.13)
* **Flask**: Micro-framework para criação do servidor local de roteamento e endpoints de processamento de arquivos.
* **PyMuPDF (`fitz`)**: Motor principal ultra-rápido para manipulação de PDFs (mesclagem, divisão, compressão, rotação, miniaturas, renderização em JPG, detecção de tabelas e fallback HTML→PDF).
* **Pillow (`PIL`)**: Processamento, rotação e conversão de arquivos de imagem e geração do ícone da bandeja.
* **openpyxl**: Leitura de planilhas Excel (fallback) e geração de arquivos `.xlsx` formatados a partir de tabelas extraídas de PDFs.
* **pdf2docx**: Análise de layout físico e reconstrução geométrica de PDFs em formato Word editável.
* **python-docx**: Leitura de documentos `.docx` no fallback nativo de Word para PDF e montagem de documentos Word.
* **pywin32 (`win32com`)**: Automação COM do Windows para operar instâncias do Microsoft Word e Excel locais em segundo plano de forma invisível.
* **pystray**: Criação e gerenciamento do ícone na Bandeja do Sistema (System Tray) do Windows.
* **tkinter & winreg**: Seletor nativo de pastas do Windows Explorer e registro opcional de inicialização automática com o sistema.
* **PyInstaller**: Compilação do script Python, templates, arquivos estáticos e dependências em um único executável portátil (`.exe`).

### Frontend (Interface de Usuário)
* **HTML5**: Estrutura semântica com suporte a modais interativos (Zoom e Ajuda).
* **CSS3 (Vanilla Premium)**: Design estilo *Glassmorphism* em tema escuro, grade de cards, modo lista e animações suaves.
* **JavaScript (Moderno)**: Controle reativo da interface, requisições assíncronas via Fetch API, drag-and-drop para reordenação, seleção visual de miniaturas e gerenciamento de estado nos modos Local e Upload.

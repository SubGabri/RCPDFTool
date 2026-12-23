# 📄 RCPDFTool — Utilitário Local de PDFs (100% Offline)

![Python](https://img.shields.io/badge/Python-3.13-3776AB?style=flat-square&logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.1-000000?style=flat-square&logo=flask&logoColor=white)
![Waitress](https://img.shields.io/badge/Waitress-WSGI-4B5563?style=flat-square)
![PyMuPDF](https://img.shields.io/badge/PyMuPDF-fitz-10B981?style=flat-square)
![Tests](https://img.shields.io/badge/pytest-36%20passed-22C55E?style=flat-square&logo=pytest&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows-0078D6?style=flat-square&logo=windows&logoColor=white)
[![Release](https://img.shields.io/github/v/release/SubGabri/RCPDFTool?style=flat-square&color=6366F1&label=Download)](https://github.com/SubGabri/RCPDFTool/releases/latest)
![License](https://img.shields.io/badge/License-MIT-F59E0B?style=flat-square)

> **Desenvolvido por [Gabriel Messias](https://www.linkedin.com/in/gabriel-messias-928882290/)** · [LinkedIn](https://www.linkedin.com/in/gabriel-messias-928882290/) · [WhatsApp](https://wa.me/5511954361547?text=Ol%C3%A1%20Gabriel!%20Conheci%20o%20seu%20projeto%20RCPDFTool%20e%20gostaria%20de%20conversar.)

O **RCPDFTool** é uma aplicação desktop com interface web moderna para manipulação, visualização e conversão de documentos PDF **100% offline e local**. Projetado para equipes e profissionais que processam grandes volumes de documentos sensíveis diariamente, ele elimina uploads para servidores externos (garantindo privacidade e conformidade com a **LGPD**), oferece processamento instantâneo em disco e pode ser distribuído como executável portátil único (`.exe`).

![Tela inicial do RCPDFTool — Pasta Local (Lote)](docs/screenshots/01_mesclar.png)

---

## 🖼️ Telas da Aplicação

| Renomear / Agrupar Inteligente (Chassi, Placa & OCR) | Compactação com Prévia de Tamanho Real |
| :---: | :---: |
| ![Renomear e Agrupar Inteligente](docs/screenshots/05_renomear_agrupar.png) | ![Compactação com Prévia Real](docs/screenshots/02_compactar.png) |

| Divisão Visual por Miniaturas | Suíte de Conversão Offline (6 Ferramentas) |
| :---: | :---: |
| ![Divisão por Miniaturas](docs/screenshots/03_dividir.png) | ![Suíte de Conversão](docs/screenshots/04_converter.png) |

---

## ✨ Principais Diferenciais

- **🔒 Privacidade e Segurança Local-First**: nenhum arquivo sai do computador. O servidor roda exclusivamente em `127.0.0.1`, protegido por token de sessão anti-CSRF, validação de origem (`Origin`) e sanitização contra *path traversal* em todas as rotas.
- **⚡ Alta Performance em Lotes**: listagem paralela com `os.scandir` + `ThreadPoolExecutor`, cache LRU de miniaturas com `ETag` (`304 Not Modified`), fila de upload com concorrência controlada e reutilização de instância COM (`DispatchEx`) em conversões de Word/Excel em lote.
- **📊 Prévia Real de Compactação**: calcula o tamanho final exato e o percentual de redução nos 3 níveis (**Alta**, **Recomendada** e **Baixa**) antes de executar a compactação, com amostragem inteligente para lotes grandes e cancelamento cooperativo.
- **🖥️ Experiência Desktop Completa**: executável único empacotado com PyInstaller, ícone na **Bandeja do Sistema (System Tray)**, opção **Iniciar com o Windows**, seletor nativo de pastas e proteção contra múltiplas instâncias.
- **📱 Modo Celular & Scanner estilo CamScanner (Wi-Fi + QR Code)**: ativável sob demanda pelo botão `📱 Celular` no PC, gera um QR Code offline com token efêmero de sessão para usar o celular na mesma rede Wi-Fi como **Scanner Móvel** (`📷 Tirar Foto ➔ PDF`), com **recorte e endireitamento automático de perspectiva (4 pontas + trava anti-corte)**, filtros **✨ Magic Color** e **🖨️ Preto e Branco**, isolamento total de segurança e opção de salvar os PDFs **no celular, direto em uma pasta do PC ou nos dois**.

---

## 🛠️ Ferramentas Disponíveis

| Categoria | Recursos |
| :--- | :--- |
| **Mesclar PDFs** | Mesclagem padrão com reordenação por *drag-and-drop* / A-Z / Z-A e **Mesclagem em Lote** (anexa um PDF base antes ou depois de dezenas de documentos automaticamente). |
| **Compactar PDFs** | 3 níveis de compressão com **prévia real de tamanho e % de redução** antes de processar. |
| **Dividir PDFs** | Seleção visual por miniaturas clicáveis (*Selecionar Todas*, *Inverter Seleção*, *Limpar*) ou intervalos manuais (ex.: `1-3, 5, 8-12`). |
| **Suíte de Conversão** | `JPG/PNG ➔ PDF` (único arquivo ou separado + **Modo Scanner estilo CamScanner**: *Original*, *✨ Magic Color*, *🖨️ P&B* e *✂️ Recorte/endireitamento 4 pontas*), `PDF ➔ JPG`, `Word ➔ PDF` (COM + fallback Python), `PDF ➔ Word` (`pdf2docx` + fallback), `Excel ➔ PDF` (COM + fallback Python sem exigir impressora) e `PDF ➔ Excel` (extração de tabelas por aba). |
| **Renomear / Agrupar Inteligente** | Motor extensível para alto volume **Por Chassi (VIN 17 dígitos)** e **Por Placa (Antiga / Mercosul)** com leitura espacial de Chassi e Placa, **OCR nativo do Windows (WinRT)** com **2ª passada OpenCV** (remoção de sombra, CLAHE e *deskew*), rotações `0°/90°/270°/180°`, suporte a **PDFs híbridos**, vínculo cruzado (Placa/Chassi/RENAVAM), anexos fixos opcionais e relatório detalhado na tela. |
| **Visualização & UX** | Grade de cards ou Modo Lista, **Modal de Zoom** com navegação por teclado/scroll, **Rotação Permanente** salva direto no arquivo e **Download Inteligente** (1 arquivo baixa no formato final; 2+ arquivos agrupam automaticamente em `.zip`). |
| **Modo Celular & Scanner** | Acesso sob demanda via Wi-Fi local com **QR Code offline** e token efêmero, captura direta pela câmera do celular (`📷 Tirar Foto ➔ PDF`) com **acabamento estilo CamScanner**, layout responsivo otimizado (60 FPS + PWA) e entrega configurável (**Baixar no celular**, **Salvar direto no PC** em pasta autorizada ou **Os dois**). |

---

## 🏗️ Arquitetura e Estrutura de Pastas

```mermaid
flowchart LR
    UI["Interface Web (HTML5 / CSS3 / JS Modular)"] -->|Fetch + X-RCPDF-Token| WSGI["Waitress WSGI (127.0.0.1:5000)"]
    Phone["Celular na mesma Wi-Fi (QR Code / PWA)"] -->|Token Efêmero Restrito| MobileWSGI["Waitress LAN sob demanda (0.0.0.0:5001+)"]
    WSGI --> Routes["Blueprints Flask (routes/)"]
    MobileWSGI --> Routes
    Routes --> Security["Segurança & Isolamento de Escopo (core/security.py)"]
    Routes --> Mobile["Ponte Mobile & QR Code (core/mobile_bridge.py)"]
    Routes --> PDF["Motor PDF & Cache LRU (core/pdf_service.py)"]
    Routes --> Conv["Conversões COM + Fallbacks (core/convert_service.py)"]
    Routes --> Org["Organizador Inteligente + OCR WinRT (core/organizer_service.py)"]
    Routes --> Win["Integração Windows & Tray (core/windows_system.py)"]
```

```text
RCPDFTool/
├── app.py                      # Entrypoint: factory Flask, Waitress WSGI e System Tray
├── core/
│   ├── config.py               # Configurações, diretórios temporários, ZIP e logging rotativo
│   ├── security.py             # Token CSRF de sessão, isolamento mobile, Origin e safe_join/sanitize
│   ├── mobile_bridge.py        # Servidor Waitress LAN sob demanda, QR Code SVG (segno) e recebimento no PC
│   ├── pdf_service.py          # Merge, batch merge, compress, split, rotate, estimativa e cache LRU
│   ├── convert_service.py      # Conversões de imagem/Word/Excel/PDF + batch COM e fallbacks
│   ├── scanner_service.py      # Scanner estilo CamScanner (4 pontas, Magic Color, P&B) e pré-processamento OCR
│   ├── organizer_service.py    # Renomeação/agrupamento extensível (Chassi, Placa, OCR WinRT + 2ª passada OpenCV)
│   └── windows_system.py       # Diálogo nativo de pasta/arquivos, Explorer, WinReg e ícone de bandeja
├── routes/
│   ├── local_routes.py         # Blueprint de Pasta Local (Lote)
│   ├── upload_routes.py        # Blueprint de Arrastar Arquivos (Rápido) e entrega mobile/PC
│   ├── preview_routes.py       # Blueprint de miniaturas, páginas, rotação e prévia de compactação
│   └── mobile_routes.py        # Blueprint do Modo Celular (/mobile, /manifest.json, toggle e config)
├── static/
│   ├── js/                     # Frontend modular (api, state, organize, local, upload, preview, mobile)
│   └── style.css               # Design Glassmorphism responsivo em tema escuro + modo mobile
├── templates/
│   └── index.html              # Interface principal + modais de Ajuda, Novidades, Zoom e Celular (QR Code)
├── tests/                      # Suíte automatizada com pytest (segurança, serviços, mobile e API HTTP)
├── requirements.txt            # Dependências de runtime
├── requirements-dev.txt        # Dependências de desenvolvimento/testes
└── RCPDFTool.spec              # Configuração otimizada de build PyInstaller
```

---

## 🚀 Como Executar

### 1. Pelo executável portátil (`RCPDFTool.exe`)
1. Baixe a versão mais recente em **[GitHub Releases](https://github.com/SubGabri/RCPDFTool/releases/latest)** (ou execute `dist/RCPDFTool.exe` após compilar localmente).
2. Execute o `RCPDFTool.exe` com um duplo clique — o servidor local inicia em segundo plano, abre o navegador automaticamente em `http://127.0.0.1:5000` e fica acessível pelo ícone na **Bandeja do Sistema**.

### 2. Pelo código-fonte (desenvolvimento)
```powershell
# 1. Clone o repositório e acesse a pasta
git clone https://github.com/SubGabri/RCPDFTool.git
cd RCPDFTool

# 2. Crie e ative um ambiente virtual (opcional, recomendado)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Instale as dependências
pip install -r requirements.txt

# 4. Inicie a aplicação
python app.py
```

---

## 🧪 Testes Automatizados

A suíte de testes cobre segurança (CSRF, origem, *path traversal*, extensões bloqueadas), serviços de PDF (mesclagem, lote, divisão, compressão, rotação, PDFs com senha, cache LRU/`304`), conversões/fallbacks offline e rotas HTTP de ponta a ponta:

```powershell
pip install -r requirements-dev.txt
pytest -v
```

---

## 📦 Gerar Executável (`.exe`)

O arquivo [RCPDFTool.spec](RCPDFTool.spec) filtra binários não utilizados (como codecs de vídeo FFmpeg do OpenCV e AVIF) para manter o executável mais leve na distribuição em rede:

```powershell
pyinstaller --noconfirm --clean RCPDFTool.spec
```

O executável final é gerado em `dist/RCPDFTool.exe`.

---

## 💻 Stack Tecnológica

- **Backend**: Python 3.13, Flask, Waitress (WSGI), PyMuPDF (`fitz`), OpenCV (`cv2`), Pillow, segno (QR Code offline), openpyxl, pdf2docx, python-docx, pywin32 (`win32com`), pystray, tkinter/winreg.
- **Frontend**: HTML5, CSS3 (Glassmorphism responsivo + PWA Manifest), JavaScript modular (Vanilla ES6+ sem bundler).
- **Qualidade & Empacotamento**: Pytest, Logging rotativo (`%LOCALAPPDATA%\RCPDFTool\app.log`), PyInstaller.

---

## 👤 Autor e Contato

**Gabriel Messias**

[![LinkedIn](https://img.shields.io/badge/LinkedIn-Conectar-0A66C2?style=flat-square&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/gabriel-messias-928882290/)
[![WhatsApp](https://img.shields.io/badge/WhatsApp-Entrar%20em%20contato-25D366?style=flat-square&logo=whatsapp&logoColor=white)](https://wa.me/5511954361547?text=Ol%C3%A1%20Gabriel!%20Conheci%20o%20seu%20projeto%20RCPDFTool%20e%20gostaria%20de%20conversar.)

---

## 📝 Licença

Distribuído sob a licença **MIT**. Consulte o arquivo [LICENSE](LICENSE) para mais detalhes.

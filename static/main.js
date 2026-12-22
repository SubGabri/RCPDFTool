const API_TOKEN = document.querySelector('meta[name="rcpdf-token"]')?.getAttribute('content') || '';

function apiFetch(url, options = {}) {
    const headers = new Headers(options.headers || {});
    if (API_TOKEN) {
        headers.set('X-RCPDF-Token', API_TOKEN);
    }
    return fetch(url, { ...options, headers });
}

async function parseApiJson(response, fallbackError = 'Erro ao processar solicitação.') {
    const contentType = response.headers.get('Content-Type') || '';
    if (contentType.includes('application/json')) {
        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.error || fallbackError);
        }
        return data;
    }
    const text = await response.text();
    throw new Error(text && text.length < 200 ? text : `${fallbackError} (HTTP ${response.status})`);
}

function buildApiMediaUrl(path, paramsObj) {
    const params = new URLSearchParams(paramsObj);
    if (API_TOKEN) {
        params.set('token', API_TOKEN);
    }
    return `${path}?${params.toString()}`;
}

function getUploadedImageUrl(fileObj) {
    if (!fileObj || !fileObj.raw_file) return '';
    if (!fileObj.objectUrl) {
        fileObj.objectUrl = URL.createObjectURL(fileObj.raw_file);
    }
    return fileObj.objectUrl;
}

function revokeUploadedImageUrl(fileObj) {
    if (fileObj && fileObj.objectUrl) {
        URL.revokeObjectURL(fileObj.objectUrl);
        fileObj.objectUrl = '';
    }
}

let currentMode = 'local'; // 'local' ou 'upload'
let currentTool = 'merge'; // 'merge', 'compress' ou 'split'
let activeConvertTool = null; // Sub-ferramenta de conversão (ex: 'docx_to_pdf')

// Estado do Modo Local
let localFiles = []; // Array de objetos de arquivo: {name, size, size_bytes, pages, checked}

// Estado do Modo Upload
let uploadedFiles = []; // Array de objetos File do navegador

document.addEventListener('DOMContentLoaded', () => {
    // Tenta preencher automaticamente o caminho da pasta salvo no localStorage
    const storedPath = localStorage.getItem('localPDFFolder');
    if (storedPath) {
        document.getElementById('folder-path').value = storedPath;
    }
});

function switchMode(mode) {
    currentMode = mode;
    
    // Alterna botões ativos
    document.getElementById('btn-mode-local').classList.toggle('active', mode === 'local');
    document.getElementById('btn-mode-upload').classList.toggle('active', mode === 'upload');
    
    // Alterna painéis ativos
    document.getElementById('mode-local-container').classList.toggle('active', mode === 'local');
    document.getElementById('mode-upload-container').classList.toggle('active', mode === 'upload');
    
    resetLocalWorkspace();
    resetUploadWorkspace();
    
    // Sincroniza o seletor de conversão com o workspace
    syncConvertUI();
}

function switchTool(tool) {
    currentTool = tool;
    if (tool === 'convert') {
        activeConvertTool = null;
    }
    
    // Alterna abas ativas
    document.querySelectorAll('.tab-btn').forEach(btn => {
        btn.classList.remove('active');
    });
    document.getElementById(`tab-${tool}`).classList.add('active');
    
    resetLocalWorkspace();
    resetUploadWorkspace();
    
    // Sincroniza o seletor de conversão com o workspace
    syncConvertUI();
    
    if (tool !== 'convert' && currentMode === 'local') {
        const folderPath = document.getElementById('folder-path').value.trim();
        if (folderPath && localFiles.length > 0) {
            loadLocalFolder(true);
            return;
        }
    }
    
    // Re-renderiza arquivos locais para mostrar/ocultar botões de ordenação
    renderLocalFiles();
}

function updateParamsPanel() {
    // Oculta todos os painéis de parâmetros
    document.querySelectorAll('.param-panel').forEach(p => p.classList.remove('active'));
    
    // Exibe o painel de parâmetros correspondente ao modo e ferramenta ativos
    let panelId;
    if (currentTool === 'convert') {
        if (activeConvertTool) {
            panelId = `params-${currentMode}-${activeConvertTool}`;
        } else {
            return; // Sem painel de parâmetros quando o grid de conversão está visível
        }
    } else {
        panelId = `params-${currentMode}-${currentTool}`;
    }
    
    const activePanel = document.getElementById(panelId);
    if (activePanel) {
        activePanel.classList.add('active');
    }
    if (currentTool === 'compress') {
        scheduleCompressEstimate(currentMode);
    }
}

function isFileAllowed(name) {
    if (currentTool !== 'convert') {
        return name.toLowerCase().endsWith('.pdf');
    }
    if (!activeConvertTool) return false;
    const ext = name.split('.').pop().toLowerCase();
    if (activeConvertTool === 'jpg_to_pdf') {
        return ['jpg', 'jpeg', 'png'].includes(ext);
    }
    if (activeConvertTool === 'docx_to_pdf') {
        return ['docx', 'doc'].includes(ext);
    }
    if (activeConvertTool === 'xlsx_to_pdf') {
        return ['xlsx', 'xls'].includes(ext);
    }
    return ext === 'pdf'; // Para pdf_to_jpg, pdf_to_docx, pdf_to_excel
}

function selectConvertTool(subTool) {
    activeConvertTool = subTool;
    
    // Nomes amigáveis das sub-ferramentas
    const names = {
        'jpg_to_pdf': 'Converter: Imagem para PDF',
        'pdf_to_jpg': 'Converter: PDF para Imagem (JPG)',
        'docx_to_pdf': 'Converter: Word para PDF',
        'pdf_to_docx': 'Converter: PDF para Word',
        'xlsx_to_pdf': 'Converter: Excel para PDF',
        'pdf_to_excel': 'Converter: PDF para Excel'
    };
    
    // Atualiza o título do cabeçalho
    const title = names[subTool] || 'Converter';
    document.getElementById('local-convert-title').textContent = title;
    document.getElementById('upload-convert-title').textContent = title;
    
    // Alterna visibilidade entre seletor e workspace
    syncConvertUI();
    
    // Limpa listas e re-renderiza
    localFiles = [];
    uploadedFiles = [];
    document.getElementById('local-files-list').innerHTML = '';
    document.getElementById('local-files-area').style.display = 'none';
    clearUploadFiles();
    
    // Re-renderiza arquivos da pasta local se já houver um caminho carregado
    const folderPath = document.getElementById('folder-path').value.trim();
    if (folderPath && currentMode === 'local') {
        loadLocalFolder();
    }
}

function backToConvertSelector() {
    activeConvertTool = null;
    syncConvertUI();
}

function backToUploadConvertSelector() {
    activeConvertTool = null;
    syncConvertUI();
}

function syncConvertUI() {
    const isConvert = currentTool === 'convert';
    const hasSubTool = activeConvertTool !== null;
    
    // Elementos do painel local
    const localHeader = document.getElementById('local-convert-header');
    const localSelector = document.getElementById('local-convert-selector');
    const localWorkspace = document.getElementById('local-folder-workspace');
    
    // Elementos do painel de upload
    const uploadHeader = document.getElementById('upload-convert-header');
    const uploadSelector = document.getElementById('upload-convert-selector');
    const uploadWorkspace = document.getElementById('upload-files-workspace');
    
    if (isConvert) {
        if (hasSubTool) {
            if (localHeader) localHeader.style.display = 'flex';
            if (localSelector) localSelector.style.display = 'none';
            if (localWorkspace) localWorkspace.style.display = 'block';
            
            if (uploadHeader) uploadHeader.style.display = 'flex';
            if (uploadSelector) uploadSelector.style.display = 'none';
            if (uploadWorkspace) uploadWorkspace.style.display = 'block';
        } else {
            if (localHeader) localHeader.style.display = 'none';
            if (localSelector) localSelector.style.display = 'grid';
            if (localWorkspace) localWorkspace.style.display = 'none';
            
            if (uploadHeader) uploadHeader.style.display = 'none';
            if (uploadSelector) uploadSelector.style.display = 'grid';
            if (uploadWorkspace) uploadWorkspace.style.display = 'none';
        }
    } else {
        if (localHeader) localHeader.style.display = 'none';
        if (localSelector) localSelector.style.display = 'none';
        if (localWorkspace) localWorkspace.style.display = 'block';
        
        if (uploadHeader) uploadHeader.style.display = 'none';
        if (uploadSelector) uploadSelector.style.display = 'none';
        if (uploadWorkspace) uploadWorkspace.style.display = 'block';
    }
    
    // Sincroniza os tipos de arquivo aceitos no input de seleção e texto da área de upload
    const fileInput = document.getElementById('file-input');
    const dropTitle = document.querySelector('#drop-zone h3');
    if (fileInput) {
        if (isConvert && hasSubTool) {
            if (activeConvertTool === 'jpg_to_pdf') {
                fileInput.accept = '.jpg,.jpeg,.png';
                if (dropTitle) dropTitle.textContent = 'Arraste e solte suas imagens (JPG/PNG) aqui';
            } else if (activeConvertTool === 'docx_to_pdf') {
                fileInput.accept = '.docx,.doc';
                if (dropTitle) dropTitle.textContent = 'Arraste e solte seus arquivos Word (.docx/.doc) aqui';
            } else if (activeConvertTool === 'xlsx_to_pdf') {
                fileInput.accept = '.xlsx,.xls';
                if (dropTitle) dropTitle.textContent = 'Arraste e solte suas planilhas Excel (.xlsx/.xls) aqui';
            } else {
                fileInput.accept = '.pdf';
                if (dropTitle) dropTitle.textContent = 'Arraste e solte seus PDFs aqui';
            }
        } else {
            fileInput.accept = '.pdf';
            if (dropTitle) dropTitle.textContent = 'Arraste e solte seus PDFs aqui';
        }
    }
    
    updateParamsPanel();
}

/* ================= MODO LOCAL ================= */

let thumbnailCacheBuster = Date.now();

async function browseLocalFolder() {
    const currentPath = document.getElementById('folder-path').value.trim();
    try {
        const res = await apiFetch('/api/browse-folder', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ initial_dir: currentPath })
        });
        const data = await parseApiJson(res, 'Erro ao selecionar pasta.');
        if (data.folder_path) {
            document.getElementById('folder-path').value = data.folder_path;
            await loadLocalFolder();
        }
    } catch (err) {
        showNotification(err.message, 'error');
    }
}

async function openOutputFolder(targetPath = '') {
    let pathToOpen = targetPath;
    if (!pathToOpen) {
        const folderPath = document.getElementById('folder-path').value.trim();
        if (!folderPath) {
            showNotification('Informe uma pasta primeiro.', 'warning');
            return;
        }
        pathToOpen = folderPath + '\\RCPDFTool_Output';
    }
    try {
        const res = await apiFetch('/api/open-folder', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ path: pathToOpen })
        });
        if (!res.ok) {
            // Se a subpasta RCPDFTool_Output ainda não existir, abre a pasta principal
            const folderPath = document.getElementById('folder-path').value.trim();
            if (folderPath && pathToOpen !== folderPath) {
                const fallbackRes = await apiFetch('/api/open-folder', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ path: folderPath })
                });
                await parseApiJson(fallbackRes, 'Erro ao abrir pasta.');
                return;
            }
            await parseApiJson(res, 'Erro ao abrir pasta.');
        }
    } catch (err) {
        showNotification(err.message, 'error');
    }
}

async function loadLocalFolder(silent = false) {
    const folderPath = document.getElementById('folder-path').value.trim();
    if (!folderPath) {
        if (!silent) showNotification('Por favor, informe o caminho da pasta.', 'error');
        return;
    }
    
    // Salva o caminho no localStorage para recuperação futura
    localStorage.setItem('localPDFFolder', folderPath);
    
    if (!silent) {
        showLoader('Buscando Arquivos...', 'Listando arquivos compatíveis no seu computador...');
    }
    resetLocalWorkspace();
    
    try {
        const response = await apiFetch('/api/list-folder', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ folder_path: folderPath })
        });
        
        const data = await parseApiJson(response, 'Erro ao listar pasta');
        
        const isSingleSelect = ['split'].includes(currentTool === 'convert' ? activeConvertTool : currentTool);
        localFiles = data.files.filter(f => isFileAllowed(f.name)).map(f => ({ ...f, checked: !isSingleSelect }));
        document.getElementById('local-files-count').textContent = localFiles.length;
        document.getElementById('local-files-area').style.display = localFiles.length > 0 ? 'block' : 'none';
        
        // Preenche o dropdown de arquivo base para mesclagem em lote
        const select = document.getElementById('local-merge-base-file');
        if (select) {
            select.innerHTML = '';
            localFiles.forEach(f => {
                const opt = document.createElement('option');
                opt.value = f.name;
                opt.textContent = f.name;
                // Seleciona automaticamente se o nome contiver "procura" ou "contrato"
                const normName = f.name.toLowerCase();
                if (normName.includes('procura') || normName.includes('contrato')) {
                    opt.selected = true;
                }
                select.appendChild(opt);
            });
        }
        
        renderLocalFiles();
        if (!silent) {
            showNotification(`${localFiles.length} arquivo(s) encontrado(s)!`, 'success');
        }
        
    } catch (err) {
        if (!silent) showNotification(err.message, 'error');
    } finally {
        if (!silent) hideLoader();
    }
}

function renderLocalFiles() {
    const grid = document.getElementById('local-files-list');
    grid.innerHTML = '';
    
    if (localFiles.length === 0) {
        grid.innerHTML = `<div style="grid-column: 1 / -1; text-align: center; color: var(--text-muted); padding: 2rem;">Nenhum arquivo encontrado.</div>`;
        if (currentTool === 'compress') resetCompressPreview('local');
        return;
    }
    
    localFiles.forEach((file, index) => {
        const card = document.createElement('div');
        card.className = 'file-card';
        
        if (currentTool === 'merge') {
            makeDraggable(card, index, localFiles, renderLocalFiles);
        }
        
        // Actions container (zoom / delete)
        const actionsDiv = document.createElement('div');
        actionsDiv.className = 'file-card-actions';
        
        // Zoom btn
        const zoomBtn = document.createElement('button');
        zoomBtn.className = 'btn-card-action btn-zoom';
        zoomBtn.innerHTML = '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M15.5 14h-.79l-.28-.27A6.471 6.471 0 0 0 16 9.5 6.5 6.5 0 1 0 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z"/><path d="M12 10h-2v2H9v-2H7V9h2V7h1v2h2v1z"/></svg>';
        
        // Determinar imagem preview
        const ext = file.ext.toLowerCase();
        const folderPath = document.getElementById('folder-path').value.trim();
        let imgSrc = '';
        if (ext === '.pdf') {
            imgSrc = buildApiMediaUrl('/api/pdf-thumbnail', { folder_path: folderPath, filename: file.name, page: 0, t: thumbnailCacheBuster });
        } else if (['.jpg', '.jpeg', '.png'].includes(ext)) {
            imgSrc = buildApiMediaUrl('/api/local-image', { folder_path: folderPath, filename: file.name, t: thumbnailCacheBuster });
        }
        
        zoomBtn.onclick = (e) => {
            e.stopPropagation();
            if(imgSrc) openZoomModal(index, 'local');
        };
        if(imgSrc) actionsDiv.appendChild(zoomBtn);
        
        // Delete btn
        const deleteBtn = document.createElement('button');
        deleteBtn.className = 'btn-card-action btn-delete';
        deleteBtn.innerHTML = '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M6 19c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z"/></svg>';
        deleteBtn.onclick = (e) => {
            e.stopPropagation();
            removeLocalFile(index);
        };
        actionsDiv.appendChild(deleteBtn);
        card.appendChild(actionsDiv);
        
        // Preview div
        const previewDiv = document.createElement('div');
        previewDiv.className = 'file-card-preview';
        if (imgSrc) {
            const img = document.createElement('img');
            img.src = imgSrc;
            img.loading = 'lazy';
            img.decoding = 'async';
            previewDiv.appendChild(img);
        } else {
            const badge = document.createElement('div');
            badge.className = 'placeholder-badge';
            badge.textContent = ext.substring(1).toUpperCase();
            previewDiv.appendChild(badge);
        }
        card.appendChild(previewDiv);
        
        // Checkbox overlay on preview
        const isSingleSelect = ['split'].includes(currentTool === 'convert' ? activeConvertTool : currentTool);
        const inputType = isSingleSelect ? 'radio' : 'checkbox';
        const radioName = isSingleSelect ? 'local-single-select' : '';
        const chk = document.createElement('input');
        chk.type = inputType;
        if (radioName) chk.name = radioName;
        chk.className = 'custom-checkbox file-card-checkbox';
        chk.checked = file.checked;
        chk.onclick = (e) => e.stopPropagation();
        chk.addEventListener('change', () => {
            if (isSingleSelect) {
                localFiles.forEach(f => f.checked = false);
                file.checked = true;
                renderLocalFiles();
                if (currentTool === 'split') loadVisualThumbnails('local', file.name);
            } else {
                file.checked = chk.checked;
                if (currentTool === 'compress') {
                    scheduleCompressEstimate('local');
                }
            }
        });
        card.appendChild(chk);
        
        // Info div
        const infoDiv = document.createElement('div');
        infoDiv.className = 'file-card-info';
        
        const nameDiv = document.createElement('div');
        nameDiv.className = 'file-card-name';
        nameDiv.textContent = file.name;
        nameDiv.title = file.name;
        
        const metaDiv = document.createElement('div');
        metaDiv.className = 'file-card-meta';
        metaDiv.textContent = `${file.pages !== '-' ? file.pages + ' pág' : ''} • ${file.size}`;
        
        infoDiv.appendChild(nameDiv);
        infoDiv.appendChild(metaDiv);
        card.appendChild(infoDiv);
        
        // Select entire card on click
        previewDiv.onclick = () => {
            chk.checked = !chk.checked;
            chk.dispatchEvent(new Event('change'));
        };
        
        grid.appendChild(card);
    });

    if (currentTool === 'compress') {
        scheduleCompressEstimate('local');
    }
}

/* ===== ARRASTAR E SOLTAR PARA REORDENAR LINHAS ===== */
let dragSrcIndex = null;
let dragSrcArray = null;

function makeDraggable(card, index, arrayRef, renderFn) {
    card.draggable = true;
    card.dataset.dragIndex = index;

    card.addEventListener('dragstart', (e) => {
        if(e.target.tagName.toLowerCase() === 'input' || e.target.tagName.toLowerCase() === 'button') return;
        dragSrcIndex = index;
        dragSrcArray = arrayRef;
        card.classList.add('dragging');
        e.dataTransfer.effectAllowed = 'move';
        e.dataTransfer.setData('text/plain', index);
    });

    card.addEventListener('dragend', () => {
        card.classList.remove('dragging');
        document.querySelectorAll('.drag-over-left, .drag-over-right').forEach(el => {
            el.classList.remove('drag-over-left', 'drag-over-right');
        });
        dragSrcIndex = null;
        dragSrcArray = null;
    });

    card.addEventListener('dragover', (e) => {
        e.preventDefault();
        e.dataTransfer.dropEffect = 'move';
        document.querySelectorAll('.drag-over-left, .drag-over-right').forEach(el => {
            el.classList.remove('drag-over-left', 'drag-over-right');
        });
        const rect = card.getBoundingClientRect();
        const midX = rect.left + rect.width / 2;
        if (e.clientX < midX) {
            card.classList.add('drag-over-left');
        } else {
            card.classList.add('drag-over-right');
        }
    });

    card.addEventListener('dragleave', () => {
        card.classList.remove('drag-over-left', 'drag-over-right');
    });

    card.addEventListener('drop', (e) => {
        e.preventDefault();
        card.classList.remove('drag-over-left', 'drag-over-right');

        if (dragSrcIndex === null || dragSrcIndex === index) return;

        const rect = card.getBoundingClientRect();
        const midX = rect.left + rect.width / 2;
        let targetIndex = index;
        if (e.clientX >= midX) {
            targetIndex = index + 1;
        }

        const arr = arrayRef;
        const [moved] = arr.splice(dragSrcIndex, 1);
        const insertAt = dragSrcIndex < targetIndex ? targetIndex - 1 : targetIndex;
        arr.splice(insertAt, 0, moved);

        renderFn();
    });
}
function selectAllLocalFiles(status) {
    if (currentTool === 'split') return; // Não aplicável para dividir
    localFiles.forEach(f => f.checked = status);
    renderLocalFiles();
}

function toggleBatchMerge() {
    const isBatch = document.getElementById('local-merge-batch').checked;
    document.getElementById('group-merge-normal').style.display = isBatch ? 'none' : 'flex';
    document.getElementById('group-merge-batch-file').style.display = isBatch ? 'flex' : 'none';
    document.getElementById('group-merge-batch-pos').style.display = isBatch ? 'flex' : 'none';
    document.getElementById('btn-merge-text').textContent = isBatch ? 'Mesclar em Lote' : 'Mesclar Selecionados';
}

function toggleUploadBatchMerge() {
    const isBatch = document.getElementById('upload-merge-batch').checked;
    document.getElementById('group-upload-merge-normal').style.display = isBatch ? 'none' : 'flex';
    document.getElementById('group-upload-merge-batch-file').style.display = isBatch ? 'flex' : 'none';
    document.getElementById('group-upload-merge-batch-pos').style.display = isBatch ? 'flex' : 'none';
    document.getElementById('btn-upload-merge-text').textContent = isBatch ? 'Mesclar em Lote (ZIP)' : 'Mesclar e Baixar PDF';
}

async function runLocalAction(action, merge = true) {
    const folderPath = document.getElementById('folder-path').value.trim();
    const selectedFiles = localFiles.filter(f => f.checked).map(f => f.name);
    
    if (selectedFiles.length === 0) {
        showNotification('Nenhum arquivo foi selecionado.', 'error');
        return;
    }
    
    const payload = {
        action: action,
        folder_path: folderPath,
        files: selectedFiles
    };
    
    if (action === 'merge') {
        const isBatch = document.getElementById('local-merge-batch').checked;
        payload.batch_merge = isBatch;
        
        if (isBatch) {
            const baseFile = document.getElementById('local-merge-base-file').value;
            const basePos = document.getElementById('local-merge-base-pos').value;
            if (!baseFile) {
                showNotification('Selecione um arquivo base para a mesclagem em lote.', 'error');
                return;
            }
            payload.base_file = baseFile;
            payload.base_pos = basePos;
            showLoader('Mesclando em Lote...', 'Mesclando o arquivo base com cada PDF selecionado individualmente...');
        } else {
            const outputName = document.getElementById('local-merge-name').value.trim();
            if (!outputName) {
                showNotification('Nome do arquivo de saída é obrigatório.', 'error');
                return;
            }
            payload.output_name = outputName;
            showLoader('Mesclando PDFs...', 'Juntando documentos em um único arquivo...');
        }
        
    } else if (action === 'compress') {
        const levelElement = document.querySelector('input[name="local-compress-level"]:checked');
        payload.level = levelElement ? levelElement.value : 'recommended';
        showLoader('Compactando PDFs...', 'Isso pode demorar um pouco, otimizando imagens internas do PDF...');
        
    } else if (action === 'split') {
        if (selectedFiles.length > 1) {
            showNotification('Selecione apenas um único arquivo para dividir.', 'error');
            return;
        }
        const ranges = document.getElementById('local-split-ranges').value.trim();
        const outputName = document.getElementById('local-split-name').value.trim();
        if (!ranges) {
            showNotification('Intervalo de páginas é obrigatório.', 'error');
            return;
        }
        if (!outputName) {
            showNotification('Nome do arquivo de saída é obrigatório.', 'error');
            return;
        }
        payload.ranges = ranges;
        payload.output_name = outputName;
        showLoader('Dividindo PDF...', 'Extraindo páginas especificadas...');
        
    } else if (action === 'jpg_to_pdf') {
        const outputName = document.getElementById('local-jpg_to_pdf-name').value.trim();
        if (merge && !outputName) {
            showNotification('Nome do arquivo de saída é obrigatório.', 'error');
            return;
        }
        payload.output_name = outputName;
        payload.merge_output = merge;
        showLoader('Convertendo Imagem...', 'Convertendo imagem para documento PDF...');
        
    } else if (action === 'pdf_to_jpg') {
        showLoader('Convertendo PDF...', 'Renderizando páginas em imagens JPG...');
        
    } else if (action === 'docx_to_pdf') {
        const outputName = document.getElementById('local-docx_to_pdf-name').value.trim();
        payload.output_name = outputName;
        showLoader('Convertendo Word...', 'Convertendo documento Word para PDF...');
        
    } else if (action === 'pdf_to_docx') {
        const outputName = document.getElementById('local-pdf_to_docx-name').value.trim();
        payload.output_name = outputName;
        showLoader('Convertendo PDF para Word...', 'Analisando layout e gerando arquivo DOCX editável...');
        
    } else if (action === 'xlsx_to_pdf') {
        const outputName = document.getElementById('local-xlsx_to_pdf-name').value.trim();
        payload.output_name = outputName;
        showLoader('Convertendo Excel...', 'Convertendo planilha Excel para PDF...');
        
    } else if (action === 'pdf_to_excel') {
        const outputName = document.getElementById('local-pdf_to_excel-name').value.trim();
        payload.output_name = outputName;
        showLoader('Extraindo Tabelas...', 'Buscando estruturas de dados e gerando planilha...');
    }
    
    try {
        const response = await apiFetch('/api/local-action', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        
        const data = await parseApiJson(response, 'Erro no processamento');
        
        if (action === 'compress') {
            const previewLines = data.results.slice(0, 5).map(r => `• ${r.name}: ${r.orig_size} ➔ ${r.new_size} (-${r.reduction})`);
            if (data.results.length > 5) {
                previewLines.push(`... e mais ${data.results.length - 5} arquivo(s).`);
            }
            showNotification(`Compactação concluída! Salvo em: ${data.output_dir}\n${previewLines.join('\n')}`, 'success', 10000);
        } else {
            showNotification(`${data.message}\nSalvo em: ${data.output_file}`, 'success');
        }
        
        // Recarrega silenciosamente a lista de arquivos sem apagar a notificação de sucesso
        await loadLocalFolder(true);
        
    } catch (err) {
        showNotification(err.message, 'error');
    } finally {
        hideLoader();
    }
}

/* ================= MODO UPLOAD WEB ================= */

function triggerFileInput() {
    document.getElementById('file-input').click();
}

function handleDragOver(e) {
    e.preventDefault();
    document.getElementById('drop-zone').classList.add('dragover');
}

function handleDragLeave(e) {
    e.preventDefault();
    document.getElementById('drop-zone').classList.remove('dragover');
}

function handleDrop(e) {
    e.preventDefault();
    document.getElementById('drop-zone').classList.remove('dragover');
    
    const files = Array.from(e.dataTransfer.files);
    addUploadedFiles(files);
}

function handleFileSelect(e) {
    const files = Array.from(e.target.files);
    addUploadedFiles(files);
}

const MAX_CONCURRENT_UPLOADS = 3;
let uploadQueue = [];
let activeUploadsCount = 0;

function addUploadedFiles(files) {
    const allowed = files.filter(f => isFileAllowed(f.name));
    const skipped = files.length - allowed.length;
    
    if (skipped > 0) {
        showNotification(`${skipped} arquivo(s) ignorado(s) por tipo incompatível.`, 'warning');
    }
    
    if (allowed.length === 0) return;
    
    const isSingleSelect = ['split'].includes(currentTool === 'convert' ? activeConvertTool : currentTool);
    
    const newItems = allowed.map(file => ({
        id: Date.now() + '-' + Math.random().toString(36).slice(2, 8),
        name: file.name,
        size: file.size,
        raw_file: file,
        status: 'uploading',
        temp_filename: '',
        pages: '-'
    }));
    
    if (isSingleSelect) {
        uploadedFiles.forEach(revokeUploadedImageUrl);
        uploadQueue = [];
        uploadedFiles = [newItems[0]];
        uploadQueue.push(newItems[0]);
    } else {
        uploadedFiles = uploadedFiles.concat(newItems);
        uploadQueue.push(...newItems);
    }
    
    renderUploadedFiles();
    processUploadQueue();
}

function processUploadQueue() {
    while (activeUploadsCount < MAX_CONCURRENT_UPLOADS && uploadQueue.length > 0) {
        const nextItem = uploadQueue.shift();
        if (!uploadedFiles.includes(nextItem)) {
            continue;
        }
        activeUploadsCount++;
        uploadTempFileInBackground(nextItem).finally(() => {
            activeUploadsCount--;
            processUploadQueue();
            if (activeUploadsCount === 0 && uploadQueue.length === 0 && currentTool === 'compress') {
                scheduleCompressEstimate('upload');
            }
        });
    }
}

async function uploadTempFileInBackground(fileObj) {
    try {
        const formData = new FormData();
        formData.append('file', fileObj.raw_file);
        
        const res = await apiFetch('/api/upload-temp', {
            method: 'POST',
            body: formData
        });
        const data = await parseApiJson(res, 'Erro no processamento.');
        
        // Se o arquivo foi removido enquanto enviava, limpa no servidor
        if (!uploadedFiles.includes(fileObj)) {
            if (data.temp_filename) {
                apiFetch('/api/cleanup-temp', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ temp_filenames: [data.temp_filename] })
                }).catch(() => {});
            }
            return;
        }

        fileObj.temp_filename = data.temp_filename;
        fileObj.pages = data.pages;
        fileObj.status = 'completed';
        
        // Carrega automaticamente as miniaturas de divisão se a ferramenta ativa for "dividir"
        if (currentTool === 'split' && uploadedFiles[0] === fileObj) {
            loadVisualThumbnails('upload', fileObj.name, fileObj.temp_filename);
        }
    } catch (err) {
        fileObj.status = 'error';
        fileObj.error = err.message;
        showNotification(`Erro ao enviar ${fileObj.name}: ${err.message}`, 'error');
    } finally {
        if (!updateUploadedFileCard(fileObj)) {
            renderUploadedFiles();
        }
    }
}

function _buildUploadCardElement(file, index) {
    const card = document.createElement('div');
    card.className = 'file-card';
    card.dataset.fileId = String(file.id);
    
    if (currentTool === 'merge') {
        makeDraggable(card, index, uploadedFiles, renderUploadedFiles);
    }
    
    // Actions container
    const actionsDiv = document.createElement('div');
    actionsDiv.className = 'file-card-actions';
    
    // Zoom btn
    const zoomBtn = document.createElement('button');
    zoomBtn.className = 'btn-card-action btn-zoom';
    zoomBtn.innerHTML = '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M15.5 14h-.79l-.28-.27A6.471 6.471 0 0 0 16 9.5 6.5 6.5 0 1 0 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z"/><path d="M12 10h-2v2H9v-2H7V9h2V7h1v2h2v1z"/></svg>';
    
    const ext = file.name.split('.').pop().toLowerCase();
    let imgSrc = '';
    if (file.status === 'completed') {
        if (ext === 'pdf') {
            imgSrc = buildApiMediaUrl('/api/pdf-thumbnail', { temp_filename: file.temp_filename, page: 0, t: thumbnailCacheBuster });
        } else if (['jpg', 'jpeg', 'png'].includes(ext)) {
            imgSrc = getUploadedImageUrl(file);
        }
    }
    
    zoomBtn.onclick = (e) => {
        e.stopPropagation();
        const curIdx = uploadedFiles.indexOf(file);
        if (imgSrc && curIdx >= 0) openZoomModal(curIdx, 'upload');
    };
    if (imgSrc) actionsDiv.appendChild(zoomBtn);
    
    // Delete btn
    const deleteBtn = document.createElement('button');
    deleteBtn.className = 'btn-card-action btn-delete';
    deleteBtn.innerHTML = '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M6 19c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z"/></svg>';
    deleteBtn.onclick = (e) => {
        e.stopPropagation();
        const curIdx = uploadedFiles.indexOf(file);
        if (curIdx >= 0) removeUploadedFile(curIdx);
    };
    actionsDiv.appendChild(deleteBtn);
    card.appendChild(actionsDiv);
    
    // Preview div
    const previewDiv = document.createElement('div');
    previewDiv.className = 'file-card-preview';
    
    if (file.status === 'uploading') {
        previewDiv.innerHTML = '<div class="small-spinner"></div>';
    } else if (file.status === 'error') {
        previewDiv.innerHTML = '<div class="placeholder-badge" style="color:var(--danger);">ERRO</div>';
    } else {
        if (imgSrc) {
            const img = document.createElement('img');
            img.src = imgSrc;
            img.loading = 'lazy';
            img.decoding = 'async';
            previewDiv.appendChild(img);
        } else {
            const badge = document.createElement('div');
            badge.className = 'placeholder-badge';
            badge.textContent = ext.toUpperCase();
            previewDiv.appendChild(badge);
        }
    }
    card.appendChild(previewDiv);
    
    // Info div
    const infoDiv = document.createElement('div');
    infoDiv.className = 'file-card-info';
    
    const nameDiv = document.createElement('div');
    nameDiv.className = 'file-card-name';
    nameDiv.textContent = file.name;
    nameDiv.title = file.name;
    
    const metaDiv = document.createElement('div');
    metaDiv.className = 'file-card-meta';
    const size_bytes = file.size;
    const sizeStr = size_bytes >= 1024*1024 ? `${(size_bytes / (1024*1024)).toFixed(2)} MB` : `${(size_bytes / 1024).toFixed(1)} KB`;
    metaDiv.textContent = `${file.pages !== '-' ? file.pages + ' pág' : ''} • ${sizeStr}`;
    
    infoDiv.appendChild(nameDiv);
    infoDiv.appendChild(metaDiv);
    card.appendChild(infoDiv);
    
    return card;
}

function updateUploadedFileCard(fileObj) {
    const grid = document.getElementById('upload-files-list');
    if (!grid) return false;
    const idx = uploadedFiles.indexOf(fileObj);
    if (idx < 0) return false;
    const existing = grid.querySelector(`.file-card[data-file-id="${CSS.escape(String(fileObj.id))}"]`);
    if (!existing) return false;
    const updatedCard = _buildUploadCardElement(fileObj, idx);
    existing.replaceWith(updatedCard);
    return true;
}

function renderUploadedFiles() {
    const grid = document.getElementById('upload-files-list');
    grid.innerHTML = '';
    
    document.getElementById('upload-files-count').textContent = uploadedFiles.length;
    document.getElementById('upload-files-area').style.display = uploadedFiles.length > 0 ? 'block' : 'none';
    
    uploadedFiles.forEach((file, index) => {
        grid.appendChild(_buildUploadCardElement(file, index));
    });

    const select = document.getElementById('upload-merge-base-file');
    if (select) {
        select.innerHTML = '';
        uploadedFiles.forEach(file => {
            const opt = document.createElement('option');
            opt.value = file.name;
            opt.textContent = file.name;
            const normName = file.name.toLowerCase();
            if (normName.includes('procura') || normName.includes('contrato')) {
                opt.selected = true;
            }
            select.appendChild(opt);
        });
    }

    if (currentTool === 'compress') {
        scheduleCompressEstimate('upload');
    }
}
function clearUploadFiles(cleanupServer = true) {
    if (cleanupServer && uploadedFiles.length > 0) {
        const tempNames = uploadedFiles.map(f => f.temp_filename).filter(Boolean);
        if (tempNames.length > 0) {
            apiFetch('/api/cleanup-temp', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ temp_filenames: tempNames })
            }).catch(() => {});
        }
    }
    uploadedFiles.forEach(revokeUploadedImageUrl);
    uploadQueue = [];
    uploadedFiles = [];
    document.getElementById('drop-zone').style.display = 'flex';
    const gridContainer = document.getElementById('upload-files-list');
    const filesHeader = document.querySelector('#upload-files-area .files-header');
    if (gridContainer) gridContainer.style.display = '';
    if (filesHeader) filesHeader.style.display = 'flex';
    const container = document.getElementById('upload-split-thumbnails-container');
    if (container) container.style.display = 'none';
    renderUploadedFiles();
}

async function runUploadAction(action, merge = true) {
    if (uploadedFiles.length === 0) {
        showNotification('Envie pelo menos um arquivo.', 'error');
        return;
    }
    
    // Verifica se algum arquivo ainda está sendo enviado em segundo plano
    const uploading = uploadedFiles.filter(f => f.status === 'uploading');
    if (uploading.length > 0) {
        showNotification('Aguarde o carregamento dos arquivos.', 'warning');
        return;
    }
    
    const errored = uploadedFiles.filter(f => f.status === 'error' || !f.temp_filename);
    if (errored.length > 0) {
        showNotification('Remova os arquivos com erro antes de continuar.', 'error');
        return;
    }
    
    const formData = new FormData();
    formData.append('action', action);
    formData.append('merge_output', merge ? 'true' : 'false');
    
    uploadedFiles.forEach(f => {
        formData.append('temp_filenames', f.temp_filename);
        formData.append('original_filenames', f.name);
    });
    
    if (action === 'merge') {
        const isBatch = document.getElementById('upload-merge-batch').checked;
        formData.append('batch_merge', isBatch ? 'true' : 'false');
        
        if (isBatch) {
            const baseFile = document.getElementById('upload-merge-base-file').value;
            const basePos = document.getElementById('upload-merge-base-pos').value;
            if (!baseFile) {
                showNotification('Selecione um arquivo base para a mesclagem em lote.', 'error');
                return;
            }
            const baseItem = uploadedFiles.find(f => f.name === baseFile);
            if (baseItem) {
                formData.append('base_file_temp', baseItem.temp_filename);
            }
            formData.append('base_pos', basePos);
            showLoader('Mesclando em Lote...', 'Mesclando o arquivo base com cada PDF enviado...');
        } else {
            const outputName = document.getElementById('upload-merge-name').value.trim();
            if (!outputName) {
                showNotification('Nome do arquivo de saída é obrigatório.', 'error');
                return;
            }
            formData.append('output_name', outputName);
            showLoader('Mesclando PDFs...', 'Juntando documentos em um único arquivo...');
        }
        
    } else {
        if (action === 'compress') {
            const levelElement = document.querySelector('input[name="upload-compress-level"]:checked');
            formData.append('level', levelElement ? levelElement.value : 'recommended');
            showLoader('Compactando PDF...', 'Compactando imagens internas e aplicando otimização...');
            
        } else if (action === 'split') {
            const ranges = document.getElementById('upload-split-ranges').value.trim();
            if (!ranges) {
                showNotification('Intervalo de páginas é obrigatório.', 'error');
                return;
            }
            formData.append('ranges', ranges);
            showLoader('Dividindo PDF...', 'Extraindo intervalo de páginas selecionado...');
            
        } else if (action === 'jpg_to_pdf') {
            const outputName = document.getElementById('upload-jpg_to_pdf-name').value.trim();
            if (merge && !outputName) {
                showNotification('Nome do arquivo de saída é obrigatório.', 'error');
                return;
            }
            formData.append('output_name', outputName);
            showLoader('Convertendo Imagem...', 'Convertendo imagem(ns) para PDF...');
            
        } else if (action === 'pdf_to_jpg') {
            showLoader('Convertendo PDF...', 'Renderizando páginas em imagem JPG...');
            
        } else if (action === 'docx_to_pdf') {
            const outputName = document.getElementById('upload-docx_to_pdf-name').value.trim();
            formData.append('output_name', outputName);
            showLoader('Convertendo Word...', 'Convertendo documento Word para PDF...');
            
        } else if (action === 'pdf_to_docx') {
            const outputName = document.getElementById('upload-pdf_to_docx-name').value.trim();
            formData.append('output_name', outputName);
            showLoader('Convertendo PDF para Word...', 'Analisando layout e gerando arquivo DOCX editável...');
            
        } else if (action === 'xlsx_to_pdf') {
            const outputName = document.getElementById('upload-xlsx_to_pdf-name').value.trim();
            formData.append('output_name', outputName);
            showLoader('Convertendo Excel...', 'Convertendo planilha Excel para PDF...');
            
        } else if (action === 'pdf_to_excel') {
            const outputName = document.getElementById('upload-pdf_to_excel-name').value.trim();
            formData.append('output_name', outputName);
            showLoader('Extraindo Tabelas...', 'Buscando estruturas de dados e gerando planilha XLSX...');
        }
    }
    
    try {
        const response = await apiFetch('/api/upload-action', {
            method: 'POST',
            body: formData
        });
        
        if (!response.ok) {
            await parseApiJson(response, 'Erro ao processar arquivos.');
        }
        
        // Obtém o nome exato enviado pelo servidor (evita salvar ZIP como PDF ou JPG como ZIP)
        let dlName = '';
        const xFilename = response.headers.get('X-Download-Filename');
        if (xFilename) {
            try {
                dlName = decodeURIComponent(xFilename);
            } catch (e) {
                dlName = xFilename;
            }
        }
        if (!dlName) {
            const disposition = response.headers.get('Content-Disposition') || '';
            const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
            const asciiMatch = disposition.match(/filename="?([^";]+)"?/i);
            if (utf8Match && utf8Match[1]) {
                try { dlName = decodeURIComponent(utf8Match[1]); } catch (e) { dlName = utf8Match[1]; }
            } else if (asciiMatch && asciiMatch[1]) {
                dlName = asciiMatch[1];
            }
        }
        
        const blob = await response.blob();
        if (!dlName) {
            const isZip = (blob.type && blob.type.includes('zip'));
            dlName = isZip ? 'arquivos_convertidos.zip' : 'resultado.pdf';
        }
        
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = dlName;
        document.body.appendChild(a);
        a.click();
        a.remove();
        window.URL.revokeObjectURL(url);
        
        showNotification('Operação concluída com sucesso! Download iniciado.', 'success');
        clearUploadFiles();
        
    } catch (err) {
        showNotification(err.message, 'error');
    } finally {
        hideLoader();
    }
}

/* ================= COMPONENTES GLOBAIS ================= */

let notificationTimer = null;

function showNotification(message, type = 'success', durationMs = 6000) {
    const box = document.getElementById('notification-box');
    const msgEl = document.getElementById('notification-message');
    
    box.className = 'notification-box ' + type;
    msgEl.textContent = String(message ?? '');
    box.style.display = 'flex';
    
    // Cancela timer anterior e oculta automaticamente após durationMs
    if (notificationTimer) {
        clearTimeout(notificationTimer);
    }
    notificationTimer = setTimeout(() => {
        hideNotification();
    }, durationMs);
}

function hideNotification() {
    if (notificationTimer) {
        clearTimeout(notificationTimer);
        notificationTimer = null;
    }
    document.getElementById('notification-box').style.display = 'none';
}

function showLoader(title, desc) {
    document.getElementById('loader-title').textContent = title;
    document.getElementById('loader-desc').textContent = desc;
    document.getElementById('loader-overlay').style.display = 'flex';
}

function hideLoader() {
    document.getElementById('loader-overlay').style.display = 'none';
}

/* ================= PRÉ-VISUALIZAÇÃO E SELEÇÃO VISUAL DE PÁGINAS ================= */

let selectedPages = new Set(); // Armazena os números de página selecionados (índice 0)
let totalDocPages = 0;
let activeTempFilename = ''; // Nome do arquivo temporário no modo upload

async function loadVisualThumbnails(mode, filename, tempFilename = '') {
    selectedPages.clear();
    const grid = document.getElementById(`${mode}-thumbnails-grid`);
    const container = document.getElementById(`${mode}-split-thumbnails-container`);
    const titleEl = document.getElementById(`${mode}-thumbnail-doc-title`);
    
    if (!grid || !container) return;
    
    grid.innerHTML = '<div style="grid-column: 1/-1; text-align: center; color: var(--text-secondary); padding: 2rem;">Carregando miniaturas...</div>';
    container.style.display = 'block';
    
    if (mode === 'local') {
        const tableContainer = document.querySelector('#local-files-area .table-container');
        const filesHeader = document.querySelector('#local-files-area .files-header');
        if (tableContainer) tableContainer.style.display = 'none';
        if (filesHeader) filesHeader.style.display = 'none';
        titleEl.textContent = `Visualização: ${filename}`;
        
        const outInput = document.getElementById('local-split-name');
        if (outInput) {
            const base = filename.substring(0, filename.lastIndexOf('.')) || filename;
            outInput.value = `dividido_${base}.pdf`;
        }
    } else {
        document.getElementById('drop-zone').style.display = 'none';
        const tableContainer = document.querySelector('#upload-files-area .table-container');
        const filesHeader = document.querySelector('#upload-files-area .files-header');
        if (tableContainer) tableContainer.style.display = 'none';
        if (filesHeader) filesHeader.style.display = 'none';
        titleEl.textContent = `Visualização: ${filename}`;
        activeTempFilename = tempFilename;
    }
    
    try {
        const folderPath = mode === 'local' ? document.getElementById('folder-path').value.trim() : '';
        const res = await apiFetch('/api/pdf-pages', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                folder_path: folderPath,
                filename: filename,
                temp_filename: tempFilename
            })
        });
        
        const data = await parseApiJson(res, 'Erro ao obter páginas.');
        
        totalDocPages = data.pages;
        grid.innerHTML = '';
        
        for (let i = 0; i < totalDocPages; i++) {
            const card = document.createElement('div');
            card.className = 'thumbnail-card';
            card.dataset.index = i;
            
            const img = document.createElement('img');
            img.src = buildApiMediaUrl('/api/pdf-thumbnail', {
                folder_path: folderPath,
                filename: filename,
                temp_filename: tempFilename,
                page: i
            });
            img.loading = 'lazy';
            
            const pageBadge = document.createElement('div');
            pageBadge.className = 'page-badge';
            pageBadge.textContent = i + 1;
            
            const checkBadge = document.createElement('div');
            checkBadge.className = 'check-badge';
            checkBadge.textContent = '✓';
            
            card.appendChild(img);
            card.appendChild(pageBadge);
            card.appendChild(checkBadge);
            
            card.onclick = () => togglePageThumbnail(mode, i);
            
            grid.appendChild(card);
        }
        
        // Limpa o campo de intervalos de páginas
        document.getElementById(`${mode}-split-ranges`).value = '';
        
    } catch (err) {
        grid.innerHTML = `<div style="grid-column: 1/-1; text-align: center; color: var(--danger); padding: 2rem;">Erro: ${err.message}</div>`;
    }
}

function togglePageThumbnail(mode, pageIndex) {
    const card = document.querySelector(`#${mode}-thumbnails-grid .thumbnail-card[data-index="${pageIndex}"]`);
    if (!card) return;
    
    if (selectedPages.has(pageIndex)) {
        selectedPages.delete(pageIndex);
        card.classList.remove('selected');
    } else {
        selectedPages.add(pageIndex);
        card.classList.add('selected');
    }
    
    updateRangesInput(mode);
}

function selectAllThumbnails(mode, status) {
    const cards = document.querySelectorAll(`#${mode}-thumbnails-grid .thumbnail-card`);
    cards.forEach(card => {
        const idx = parseInt(card.dataset.index);
        if (status) {
            selectedPages.add(idx);
            card.classList.add('selected');
        } else {
            selectedPages.delete(idx);
            card.classList.remove('selected');
        }
    });
    updateRangesInput(mode);
}

function invertThumbnailsSelection(mode) {
    const cards = document.querySelectorAll(`#${mode}-thumbnails-grid .thumbnail-card`);
    cards.forEach(card => {
        const idx = parseInt(card.dataset.index);
        if (selectedPages.has(idx)) {
            selectedPages.delete(idx);
            card.classList.remove('selected');
        } else {
            selectedPages.add(idx);
            card.classList.add('selected');
        }
    });
    updateRangesInput(mode);
}

function updateRangesInput(mode) {
    const sorted = Array.from(selectedPages).sort((a, b) => a - b);
    if (sorted.length === 0) {
        document.getElementById(`${mode}-split-ranges`).value = '';
        return;
    }
    
    const pages = sorted.map(p => p + 1);
    let ranges = [];
    let rangeStart = pages[0];
    let rangeEnd = pages[0];
    
    for (let i = 1; i < pages.length; i++) {
        if (pages[i] === rangeEnd + 1) {
            rangeEnd = pages[i];
        } else {
            if (rangeStart === rangeEnd) {
                ranges.push(rangeStart.toString());
            } else {
                ranges.push(`${rangeStart}-${rangeEnd}`);
            }
            rangeStart = pages[i];
            rangeEnd = pages[i];
        }
    }
    
    if (rangeStart === rangeEnd) {
        ranges.push(rangeStart.toString());
    } else {
        ranges.push(`${rangeStart}-${rangeEnd}`);
    }
    
    document.getElementById(`${mode}-split-ranges`).value = ranges.join(', ');
}

function resetLocalWorkspace() {
    const gridContainer = document.getElementById('local-files-list');
    const filesHeader = document.querySelector('#local-files-area .files-header');
    const container = document.getElementById('local-split-thumbnails-container');
    
    if (gridContainer) gridContainer.style.display = '';
    if (filesHeader) filesHeader.style.display = 'flex';
    if (container) container.style.display = 'none';
}

function resetUploadWorkspace() {
    document.getElementById('drop-zone').style.display = 'flex';
    const gridContainer = document.getElementById('upload-files-list');
    const filesHeader = document.querySelector('#upload-files-area .files-header');
    if (gridContainer) gridContainer.style.display = '';
    if (filesHeader) filesHeader.style.display = 'flex';
    const container = document.getElementById('upload-split-thumbnails-container');
    if (container) container.style.display = 'none';
}




// Zoom Modal and Remove Functions

let currentZoomFileIndex = -1;
let currentZoomArrayType = 'local';
let currentZoomPage = 0;
let currentZoomScale = 1;
let currentZoomRotation = 0;

function updateZoomModalView() {
    const arr = currentZoomArrayType === 'local' ? localFiles : uploadedFiles;
    if (currentZoomFileIndex < 0 || currentZoomFileIndex >= arr.length) return;
    
    const file = arr[currentZoomFileIndex];
    const ext = file.name.split('.').pop().toLowerCase();
    
    let imgSrc = '';
    const folderPath = document.getElementById('folder-path').value.trim();
    
    if (currentZoomArrayType === 'local') {
        if (ext === 'pdf') {
            imgSrc = buildApiMediaUrl('/api/pdf-thumbnail', { folder_path: folderPath, filename: file.name, page: currentZoomPage, t: thumbnailCacheBuster });
        } else if (['jpg', 'jpeg', 'png'].includes(ext)) {
            imgSrc = buildApiMediaUrl('/api/local-image', { folder_path: folderPath, filename: file.name, t: thumbnailCacheBuster });
        }
    } else {
        if (file.status === 'completed') {
            if (ext === 'pdf') {
                imgSrc = buildApiMediaUrl('/api/pdf-thumbnail', { temp_filename: file.temp_filename, page: currentZoomPage, t: thumbnailCacheBuster });
            } else if (['jpg', 'jpeg', 'png'].includes(ext)) {
                imgSrc = getUploadedImageUrl(file);
            }
        }
    }
    
    const imgElement = document.getElementById('zoom-modal-img');
    if (imgSrc) {
        imgElement.src = imgSrc;
    }
    
    // Apply transforms
    imgElement.style.transform = `scale(${currentZoomScale}) rotate(${currentZoomRotation}deg)`;
    
    // Mostra botão de salvar giro quando houver rotação pendente
    const saveRotBtn = document.getElementById('btn-save-rotation');
    if (saveRotBtn) {
        saveRotBtn.style.display = (currentZoomRotation % 360 !== 0) ? 'inline-flex' : 'none';
    }
    
    // Update text
    let totalPages = file.pages !== '-' ? parseInt(file.pages) : 1;
    if (isNaN(totalPages) || totalPages < 1) totalPages = 1;
    
    document.getElementById('zoom-page-indicator').textContent = `${currentZoomPage + 1} / ${totalPages}`;
}

async function saveCurrentRotation() {
    const arr = currentZoomArrayType === 'local' ? localFiles : uploadedFiles;
    if (currentZoomFileIndex < 0 || currentZoomFileIndex >= arr.length) return;
    const rotDelta = ((currentZoomRotation % 360) + 360) % 360;
    if (rotDelta === 0) return;

    const file = arr[currentZoomFileIndex];
    const folderPath = document.getElementById('folder-path').value.trim();

    try {
        const res = await apiFetch('/api/rotate-page', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                folder_path: currentZoomArrayType === 'local' ? folderPath : '',
                filename: currentZoomArrayType === 'local' ? file.name : '',
                temp_filename: currentZoomArrayType === 'upload' ? (file.temp_filename || '') : '',
                page: currentZoomPage,
                rotation: rotDelta
            })
        });
        const data = await parseApiJson(res, 'Erro ao salvar rotação.');

        currentZoomRotation = 0;
        thumbnailCacheBuster = Date.now();
        updateZoomModalView();
        if (currentZoomArrayType === 'local') {
            renderLocalFiles();
        } else {
            renderUploadedFiles();
        }
        showNotification(data.message || 'Rotação salva com sucesso!', 'success');
    } catch (err) {
        showNotification(err.message, 'error');
    }
}

function openZoomModal(index, arrayType) {
    currentZoomFileIndex = index;
    currentZoomArrayType = arrayType;
    currentZoomPage = 0;
    currentZoomScale = 1;
    currentZoomRotation = 0;
    
    updateZoomModalView();
    
    const modal = document.getElementById('zoom-modal');
    modal.classList.add('active');
}

function closeZoomModal() {
    const modal = document.getElementById('zoom-modal');
    modal.classList.remove('active');
}

function prevZoomPage() {
    if (currentZoomPage > 0) {
        currentZoomPage--;
        currentZoomRotation = 0;
        updateZoomModalView();
    }
}

function nextZoomPage() {
    const arr = currentZoomArrayType === 'local' ? localFiles : uploadedFiles;
    if (currentZoomFileIndex < 0 || currentZoomFileIndex >= arr.length) return;
    const file = arr[currentZoomFileIndex];
    let totalPages = file.pages !== '-' ? parseInt(file.pages) : 1;
    if (isNaN(totalPages) || totalPages < 1) totalPages = 1;
    
    if (currentZoomPage < totalPages - 1) {
        currentZoomPage++;
        currentZoomRotation = 0;
        updateZoomModalView();
    }
}

function zoomModalIn() {
    currentZoomScale += 0.25;
    if (currentZoomScale > 3) currentZoomScale = 3;
    updateZoomModalView();
}

function zoomModalOut() {
    currentZoomScale -= 0.25;
    if (currentZoomScale < 0.5) currentZoomScale = 0.5;
    updateZoomModalView();
}

function rotateModalLeft() {
    currentZoomRotation -= 90;
    updateZoomModalView();
}

function rotateModalRight() {
    currentZoomRotation += 90;
    updateZoomModalView();
}

// Mouse wheel event for zoom modal via delegation
document.addEventListener('wheel', (e) => {
    const zoomModal = document.getElementById('zoom-modal');
    if (zoomModal && zoomModal.classList.contains('active')) {
        e.preventDefault();
        if (e.deltaY > 0) {
            nextZoomPage();
        } else {
            prevZoomPage();
        }
    }
}, { passive: false });

document.addEventListener('keydown', (e) => {
    const zoomModal = document.getElementById('zoom-modal');
    if (zoomModal && zoomModal.classList.contains('active')) {
        if (e.key === 'Escape') {
            closeZoomModal();
        } else if (e.key === 'ArrowRight') {
            nextZoomPage();
        } else if (e.key === 'ArrowLeft') {
            prevZoomPage();
        } else if (e.key === 'ArrowUp') {
            zoomModalIn();
        } else if (e.key === 'ArrowDown') {
            zoomModalOut();
        }
    }
});

function removeLocalFile(index) {
    localFiles.splice(index, 1);
    renderLocalFiles();
    document.getElementById('local-files-count').textContent = localFiles.length;
    if (localFiles.length === 0) {
        document.getElementById('local-files-area').style.display = 'none';
    }
}

function removeUploadedFile(index) {
    const removed = uploadedFiles[index];
    if (removed) {
        uploadQueue = uploadQueue.filter(item => item !== removed);
        revokeUploadedImageUrl(removed);
        if (removed.temp_filename) {
            apiFetch('/api/cleanup-temp', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ temp_filenames: [removed.temp_filename] })
            }).catch(() => {});
        }
    }
    uploadedFiles.splice(index, 1);
    renderUploadedFiles();
}


// ================= TOOLBAR VIEW MODES & SORT ================= //

let localViewMode = 'grid'; // 'grid' or 'list'
let uploadViewMode = 'grid';

function toggleViewMode(type) {
    const isLocal = type === 'local';
    const grid = document.getElementById(isLocal ? 'local-files-list' : 'upload-files-list');
    const btn = document.getElementById(isLocal ? 'local-view-btn' : 'upload-view-btn');
    
    if (isLocal) {
        localViewMode = localViewMode === 'grid' ? 'list' : 'grid';
        if (localViewMode === 'list') {
            grid.classList.add('list-view');
            btn.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor"><path d="M4 6h2v2H4zm0 5h2v2H4zm0 5h2v2H4zm4-10h12v2H8zm0 5h12v2H8zm0 5h12v2H8z"/></svg>';
        } else {
            grid.classList.remove('list-view');
            btn.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor"><path d="M4 11h5V5H4v6zm0 7h5v-6H4v6zm6 0h5v-6h-5v6zm6 0h5v-6h-5v6zm-6-7h5V5h-5v6zm6-6v6h5V5h-5z"/></svg>';
        }
        renderLocalFiles();
    } else {
        uploadViewMode = uploadViewMode === 'grid' ? 'list' : 'grid';
        if (uploadViewMode === 'list') {
            grid.classList.add('list-view');
            btn.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor"><path d="M4 6h2v2H4zm0 5h2v2H4zm0 5h2v2H4zm4-10h12v2H8zm0 5h12v2H8zm0 5h12v2H8z"/></svg>';
        } else {
            grid.classList.remove('list-view');
            btn.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor"><path d="M4 11h5V5H4v6zm0 7h5v-6H4v6zm6 0h5v-6h-5v6zm6 0h5v-6h-5v6zm-6-7h5V5h-5v6zm6-6v6h5V5h-5z"/></svg>';
        }
        renderUploadedFiles();
    }
}

function sortFiles(type, order) {
    const arr = type === 'local' ? localFiles : uploadedFiles;
    
    arr.sort((a, b) => {
        const nameA = a.name.toLowerCase();
        const nameB = b.name.toLowerCase();
        if (nameA < nameB) return order === 'asc' ? -1 : 1;
        if (nameA > nameB) return order === 'asc' ? 1 : -1;
        return 0;
    });
    
    if (type === 'local') {
        renderLocalFiles();
    } else {
        renderUploadedFiles();
    }
}


// ================= COMPRESS SIZE PREVIEW ================= //

const compressEstimateTimers = { local: null, upload: null };
const compressEstimateControllers = { local: null, upload: null };
const compressEstimateCache = new Map();

function resetCompressPreview(mode, message = null) {
    const defaultMsg = message || (mode === 'local' ? 'Selecione um PDF' : 'Envie um PDF');
    const origBadge = document.getElementById(`${mode}-compress-orig-size`);
    if (origBadge) origBadge.style.display = 'none';
    ['extreme', 'recommended', 'low'].forEach(level => {
        const el = document.getElementById(`${mode}-compress-size-${level}`);
        if (el) el.innerHTML = `<span class="size-muted">${defaultMsg}</span>`;
    });
}

function setCompressPreviewLoading(mode, text = 'Calculando tamanho...') {
    ['extreme', 'recommended', 'low'].forEach(level => {
        const el = document.getElementById(`${mode}-compress-size-${level}`);
        if (el) {
            el.innerHTML = `<span class="size-muted"><span class="mini-spinner"></span> ${text}</span>`;
        }
    });
}

function renderCompressPreviewData(mode, data) {
    const origBadge = document.getElementById(`${mode}-compress-orig-size`);
    if (origBadge) {
        const labelCount = data.file_count > 1 ? ` (${data.file_count} PDFs)` : '';
        origBadge.innerHTML = `Original${labelCount}: <strong>${data.orig_size}</strong>`;
        origBadge.style.display = 'inline-block';
    }

    const prefix = data.is_sample ? '~' : '';
    const sampleTitle = data.is_sample ? 'Estimado por amostra (lote grande)' : 'Tamanho exato após compactação';

    ['extreme', 'recommended', 'low'].forEach(level => {
        const el = document.getElementById(`${mode}-compress-size-${level}`);
        const info = data.levels && data.levels[level];
        if (!el || !info) return;

        const red = Number(info.reduction || 0);
        let pillHtml;
        if (red >= 1) {
            pillHtml = `<span class="size-reduction">-${Math.round(red)}%</span>`;
        } else if (red > 0) {
            pillHtml = `<span class="size-reduction">-${red.toFixed(1)}%</span>`;
        } else {
            pillHtml = `<span class="size-reduction neutral">~0%</span>`;
        }

        el.title = sampleTitle;
        el.innerHTML = `<span class="size-value">${prefix}${info.size}</span>${pillHtml}`;
    });
}

function scheduleCompressEstimate(mode) {
    if (currentTool !== 'compress') return;

    if (compressEstimateTimers[mode]) {
        clearTimeout(compressEstimateTimers[mode]);
        compressEstimateTimers[mode] = null;
    }
    if (compressEstimateControllers[mode]) {
        compressEstimateControllers[mode].abort();
        compressEstimateControllers[mode] = null;
    }

    let payload = null;
    let cacheKey = '';

    if (mode === 'local') {
        const folderPath = document.getElementById('folder-path').value.trim();
        const selected = localFiles.filter(f => f.checked && f.ext.toLowerCase() === '.pdf');
        if (!folderPath || selected.length === 0) {
            resetCompressPreview('local');
            return;
        }
        const names = selected.map(f => f.name);
        payload = { mode: 'local', folder_path: folderPath, files: names };
        cacheKey = `local|${folderPath}|${names.slice().sort().join(',')}|${thumbnailCacheBuster}`;
    } else {
        if (uploadedFiles.length === 0) {
            resetCompressPreview('upload');
            return;
        }
        const uploading = uploadedFiles.some(f => f.status === 'uploading');
        if (uploading) {
            setCompressPreviewLoading('upload', 'Aguardando envio...');
            return;
        }
        const ready = uploadedFiles.filter(f => f.status === 'completed' && f.temp_filename && f.name.toLowerCase().endsWith('.pdf'));
        if (ready.length === 0) {
            resetCompressPreview('upload');
            return;
        }
        const tempNames = ready.map(f => f.temp_filename);
        payload = { mode: 'upload', temp_filenames: tempNames };
        cacheKey = `upload|${tempNames.slice().sort().join(',')}|${thumbnailCacheBuster}`;
    }

    if (compressEstimateCache.has(cacheKey)) {
        renderCompressPreviewData(mode, compressEstimateCache.get(cacheKey));
        return;
    }

    setCompressPreviewLoading(mode);

    compressEstimateTimers[mode] = setTimeout(async () => {
        const controller = new AbortController();
        compressEstimateControllers[mode] = controller;
        try {
            const res = await apiFetch('/api/estimate-compress', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
                signal: controller.signal
            });
            if (res.status === 499) return;
            const data = await parseApiJson(res, 'Erro ao calcular.');
            compressEstimateCache.set(cacheKey, data);
            renderCompressPreviewData(mode, data);
        } catch (err) {
            if (err.name === 'AbortError') return;
            resetCompressPreview(mode, 'Indisponível');
        }
    }, 250);
}

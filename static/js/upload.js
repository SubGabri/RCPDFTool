/* ================= ARRASTAR ARQUIVOS (RÁPIDO) ================= */

const MAX_CONCURRENT_UPLOADS = 3;
let uploadQueue = [];
let activeUploadsCount = 0;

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
    addUploadedFiles(Array.from(e.dataTransfer.files));
}

function handleFileSelect(e) {
    addUploadedFiles(Array.from(e.target.files));
    e.target.value = '';
}

function toggleUploadBatchMerge() {
    const isBatch = document.getElementById('upload-merge-batch').checked;
    document.getElementById('group-upload-merge-normal').style.display = isBatch ? 'none' : 'flex';
    document.getElementById('group-upload-merge-batch-file').style.display = isBatch ? 'flex' : 'none';
    document.getElementById('group-upload-merge-batch-pos').style.display = isBatch ? 'flex' : 'none';
    document.getElementById('btn-upload-merge-text').textContent = isBatch ? 'Mesclar em Lote (ZIP)' : 'Mesclar e Baixar PDF';
}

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
        pages: '-',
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
            body: formData,
        });
        const data = await parseApiJson(res, 'Erro no processamento.');

        if (!uploadedFiles.includes(fileObj)) {
            if (data.temp_filename) {
                apiFetch('/api/cleanup-temp', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ temp_filenames: [data.temp_filename] }),
                }).catch(() => {});
            }
            return;
        }

        fileObj.temp_filename = data.temp_filename;
        fileObj.pages = data.pages;
        fileObj.status = 'completed';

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

    const actionsDiv = document.createElement('div');
    actionsDiv.className = 'file-card-actions';

    const ext = file.name.split('.').pop().toLowerCase();
    const isImageFile = ['jpg', 'jpeg', 'png'].includes(ext);
    let imgSrc = '';
    if (file.status === 'completed') {
        if (ext === 'pdf') {
            imgSrc = buildApiMediaUrl('/api/pdf-thumbnail', { temp_filename: file.temp_filename, page: 0, t: thumbnailCacheBuster });
        } else if (isImageFile) {
            imgSrc = getUploadedThumbUrl(file);
        }
    }

    if (file.status === 'completed' && (ext === 'pdf' || isImageFile)) {
        const zoomBtn = document.createElement('button');
        zoomBtn.className = 'btn-card-action btn-zoom';
        zoomBtn.innerHTML = '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M15.5 14h-.79l-.28-.27A6.471 6.471 0 0 0 16 9.5 6.5 6.5 0 1 0 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z"/><path d="M12 10h-2v2H9v-2H7V9h2V7h1v2h2v1z"/></svg>';
        zoomBtn.onclick = (e) => {
            e.stopPropagation();
            const curIdx = uploadedFiles.indexOf(file);
            if (curIdx >= 0) openZoomModal(curIdx, 'upload');
        };
        actionsDiv.appendChild(zoomBtn);
    }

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

    const previewDiv = document.createElement('div');
    previewDiv.className = 'file-card-preview';

    if (file.status === 'uploading') {
        previewDiv.innerHTML = '<div class="small-spinner"></div>';
    } else if (file.status === 'error') {
        previewDiv.innerHTML = '<div class="placeholder-badge" style="color:var(--danger);">ERRO</div>';
    } else if (imgSrc) {
        const img = document.createElement('img');
        img.src = imgSrc;
        if (uploadedFiles.length > 24) img.loading = 'lazy';
        img.decoding = 'async';
        previewDiv.appendChild(img);
    } else if (isImageFile) {
        previewDiv.innerHTML = '<div class="small-spinner"></div>';
        getUploadedThumbUrl(file, (thumbUrl) => {
            previewDiv.innerHTML = '';
            const img = document.createElement('img');
            img.src = thumbUrl;
            img.decoding = 'async';
            previewDiv.appendChild(img);
        });
    } else {
        const badge = document.createElement('div');
        badge.className = 'placeholder-badge';
        badge.textContent = ext.toUpperCase();
        previewDiv.appendChild(badge);
    }
    card.appendChild(previewDiv);

    const infoDiv = document.createElement('div');
    infoDiv.className = 'file-card-info';

    const nameDiv = document.createElement('div');
    nameDiv.className = 'file-card-name';
    nameDiv.textContent = file.name;
    nameDiv.title = file.name;

    const metaDiv = document.createElement('div');
    metaDiv.className = 'file-card-meta';
    const sizeBytes = file.size;
    const sizeStr = sizeBytes >= 1024 * 1024 ? `${(sizeBytes / (1024 * 1024)).toFixed(2)} MB` : `${(sizeBytes / 1024).toFixed(1)} KB`;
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
    existing.replaceWith(_buildUploadCardElement(fileObj, idx));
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
    if (typeof renderUploadFixedAttachments === 'function') {
        renderUploadFixedAttachments();
    }
}

function clearUploadFiles(cleanupServer = true) {
    if (cleanupServer && uploadedFiles.length > 0) {
        const tempNames = uploadedFiles.map(f => f.temp_filename).filter(Boolean);
        if (tempNames.length > 0) {
            apiFetch('/api/cleanup-temp', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ temp_filenames: tempNames }),
            }).catch(() => {});
        }
    }
    uploadedFiles.forEach(revokeUploadedImageUrl);
    uploadQueue = [];
    uploadedFiles = [];
    resetUploadWorkspace();
    renderUploadedFiles();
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
                body: JSON.stringify({ temp_filenames: [removed.temp_filename] }),
            }).catch(() => {});
        }
    }
    uploadedFiles.splice(index, 1);
    renderUploadedFiles();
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

async function runUploadAction(action, merge = true) {
    if (uploadedFiles.length === 0) {
        showNotification('Envie pelo menos um arquivo.', 'error');
        return;
    }

    if (uploadedFiles.some(f => f.status === 'uploading')) {
        showNotification('Aguarde o carregamento dos arquivos.', 'warning');
        return;
    }

    if (uploadedFiles.some(f => f.status === 'error' || !f.temp_filename)) {
        showNotification('Remova os arquivos com erro antes de continuar.', 'error');
        return;
    }

    const formData = new FormData();
    formData.append('action', action);
    formData.append('merge_output', merge ? 'true' : 'false');
    formData.append('delivery_mode', typeof getMobileDeliveryMode === 'function' ? getMobileDeliveryMode() : 'download');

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
            if (baseItem) formData.append('base_file_temp', baseItem.temp_filename);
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
    } else if (action === 'compress') {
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
    } else if (action === 'organize') {
        const modelEl = document.querySelector('input[name="upload-organize-model"]:checked');
        const model = modelEl ? modelEl.value : 'chassi';
        formData.append('model', model);
        formData.append('operation_mode', document.getElementById('upload-organize-mode')?.value || 'group');
        formData.append('attachment_pos', document.getElementById('upload-organize-att-pos')?.value || 'after');
        getSelectedUploadFixedAttachmentTemps().forEach(tf => formData.append('fixed_attachment_temps', tf));
        clearOrganizeReport('upload');
        const modelLabel = model === 'placa' ? 'Placa' : 'Chassi';
        showLoader(`Analisando PDFs por ${modelLabel}...`, 'Lendo texto, aplicando OCR automático e gerando os arquivos renomeados...');
    } else if (action === 'jpg_to_pdf') {
        const outputName = document.getElementById('upload-jpg_to_pdf-name').value.trim();
        if (merge && !outputName) {
            showNotification('Nome do arquivo de saída é obrigatório.', 'error');
            return;
        }
        const scanModeEl = document.querySelector('input[name="upload-scan-mode"]:checked');
        const scanMode = scanModeEl ? scanModeEl.value : 'original';
        const autoCrop = Boolean(document.getElementById('upload-scan-autocrop')?.checked);
        formData.append('output_name', outputName);
        formData.append('scan_mode', scanMode);
        formData.append('auto_crop', autoCrop ? 'true' : 'false');
        showLoader(
            scanMode !== 'original' || autoCrop ? 'Escaneando Documento...' : 'Convertendo Imagem...',
            scanMode !== 'original' || autoCrop
                ? 'Endireitando folha, removendo sombras e gerando PDF estilo scanner...'
                : 'Convertendo imagem(ns) para PDF...'
        );
    } else if (action === 'pdf_to_jpg') {
        showLoader('Convertendo PDF...', 'Renderizando páginas em imagem JPG...');
    } else if (action === 'docx_to_pdf') {
        formData.append('output_name', document.getElementById('upload-docx_to_pdf-name').value.trim());
        showLoader('Convertendo Word...', 'Convertendo documento Word para PDF...');
    } else if (action === 'pdf_to_docx') {
        formData.append('output_name', document.getElementById('upload-pdf_to_docx-name').value.trim());
        showLoader('Convertendo PDF para Word...', 'Analisando layout e gerando arquivo DOCX editável...');
    } else if (action === 'xlsx_to_pdf') {
        formData.append('output_name', document.getElementById('upload-xlsx_to_pdf-name').value.trim());
        showLoader('Convertendo Excel...', 'Convertendo planilha Excel para PDF...');
    } else if (action === 'pdf_to_excel') {
        formData.append('output_name', document.getElementById('upload-pdf_to_excel-name').value.trim());
        showLoader('Extraindo Tabelas...', 'Buscando estruturas de dados e gerando planilha XLSX...');
    }

    try {
        const response = await apiFetch('/api/upload-action', {
            method: 'POST',
            body: formData,
        });

        if (!response.ok) {
            const ct = response.headers.get('Content-Type') || '';
            if (ct.includes('application/json')) {
                const errData = await response.json();
                if (action === 'organize' && errData.report) {
                    renderOrganizeReport('upload', errData.report);
                }
                throw new Error(errData.error || 'Erro ao processar arquivos.');
            }
            await parseApiJson(response, 'Erro ao processar arquivos.');
        }

        const ctOk = response.headers.get('Content-Type') || '';
        if (ctOk.includes('application/json')) {
            const jsonData = await response.json();
            if (action === 'organize' && jsonData.report) {
                renderOrganizeReport('upload', jsonData.report);
            }
            if (jsonData.saved_to_pc) {
                const fileList = (jsonData.saved_files || []).join(', ');
                showNotification(`💻 ${jsonData.message}${fileList ? '\n' + fileList : ''}`, 'success', 8000);
                clearUploadFiles(false);
                return;
            }
            showNotification(jsonData.message || 'Operação concluída!', 'success');
            clearUploadFiles(false);
            return;
        }

        const reportHeader = response.headers.get('X-Organize-Report');
        if (action === 'organize' && reportHeader) {
            try {
                renderOrganizeReport('upload', JSON.parse(decodeURIComponent(reportHeader)));
            } catch { /* ignore */ }
        }

        let savedToPcNote = '';
        const savedHeader = response.headers.get('X-Saved-To-PC');
        if (savedHeader) {
            try {
                const savedInfo = JSON.parse(decodeURIComponent(savedHeader));
                savedToPcNote = `\n💻 Também salvo no PC (${savedInfo.folder_name}): ${(savedInfo.saved_files || []).join(', ')}`;
            } catch { /* ignore */ }
        }

        let dlName = '';
        const xFilename = response.headers.get('X-Download-Filename');
        if (xFilename) {
            try { dlName = decodeURIComponent(xFilename); } catch { dlName = xFilename; }
        }
        if (!dlName) {
            const disposition = response.headers.get('Content-Disposition') || '';
            const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
            const asciiMatch = disposition.match(/filename="?([^";]+)"?/i);
            if (utf8Match && utf8Match[1]) {
                try { dlName = decodeURIComponent(utf8Match[1]); } catch { dlName = utf8Match[1]; }
            } else if (asciiMatch && asciiMatch[1]) {
                dlName = asciiMatch[1];
            }
        }

        const blob = await response.blob();
        if (!dlName) {
            const isZip = blob.type && blob.type.includes('zip');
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

        showNotification(`Operação concluída com sucesso! Download iniciado.${savedToPcNote}`, 'success', savedToPcNote ? 8000 : 6000);
        clearUploadFiles(false);
    } catch (err) {
        showNotification(err.message, 'error');
    } finally {
        hideLoader();
    }
}

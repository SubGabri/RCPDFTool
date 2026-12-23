/* ================= PASTA LOCAL (LOTE) ================= */

async function browseLocalFolder() {
    const currentPath = document.getElementById('folder-path').value.trim();
    try {
        const res = await apiFetch('/api/browse-folder', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ initial_dir: currentPath }),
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
            body: JSON.stringify({ path: pathToOpen }),
        });
        if (!res.ok) {
            const folderPath = document.getElementById('folder-path').value.trim();
            if (folderPath && pathToOpen !== folderPath) {
                const fallbackRes = await apiFetch('/api/open-folder', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ path: folderPath }),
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

    localStorage.setItem('localPDFFolder', folderPath);

    if (!silent) {
        showLoader('Buscando Arquivos...', 'Listando arquivos compatíveis no seu computador...');
    }
    resetLocalWorkspace();

    try {
        const response = await apiFetch('/api/list-folder', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ folder_path: folderPath }),
        });
        const data = await parseApiJson(response, 'Erro ao listar pasta');

        const isSingleSelect = ['split'].includes(currentTool === 'convert' ? activeConvertTool : currentTool);
        localFiles = data.files.filter(f => isFileAllowed(f.name)).map(f => ({ ...f, checked: !isSingleSelect }));
        document.getElementById('local-files-count').textContent = localFiles.length;
        document.getElementById('local-files-area').style.display = localFiles.length > 0 ? 'block' : 'none';

        const select = document.getElementById('local-merge-base-file');
        if (select) {
            select.innerHTML = '';
            localFiles.forEach(f => {
                const opt = document.createElement('option');
                opt.value = f.name;
                opt.textContent = f.name;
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
        grid.innerHTML = '<div style="grid-column: 1 / -1; text-align: center; color: var(--text-muted); padding: 2rem;">Nenhum arquivo encontrado.</div>';
        if (currentTool === 'compress') resetCompressPreview('local');
        return;
    }

    const folderPath = document.getElementById('folder-path').value.trim();
    const isSingleSelect = ['split'].includes(currentTool === 'convert' ? activeConvertTool : currentTool);

    localFiles.forEach((file, index) => {
        const card = document.createElement('div');
        card.className = 'file-card';

        if (currentTool === 'merge') {
            makeDraggable(card, index, localFiles, renderLocalFiles);
        }

        const actionsDiv = document.createElement('div');
        actionsDiv.className = 'file-card-actions';

        const ext = file.ext.toLowerCase();
        let imgSrc = '';
        if (ext === '.pdf') {
            imgSrc = buildApiMediaUrl('/api/pdf-thumbnail', { folder_path: folderPath, filename: file.name, page: 0, t: thumbnailCacheBuster });
        } else if (['.jpg', '.jpeg', '.png'].includes(ext)) {
            imgSrc = buildApiMediaUrl('/api/local-image', { folder_path: folderPath, filename: file.name, t: thumbnailCacheBuster });
        }

        if (imgSrc) {
            const zoomBtn = document.createElement('button');
            zoomBtn.className = 'btn-card-action btn-zoom';
            zoomBtn.innerHTML = '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M15.5 14h-.79l-.28-.27A6.471 6.471 0 0 0 16 9.5 6.5 6.5 0 1 0 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z"/><path d="M12 10h-2v2H9v-2H7V9h2V7h1v2h2v1z"/></svg>';
            zoomBtn.onclick = (e) => {
                e.stopPropagation();
                openZoomModal(index, 'local');
            };
            actionsDiv.appendChild(zoomBtn);
        }

        const deleteBtn = document.createElement('button');
        deleteBtn.className = 'btn-card-action btn-delete';
        deleteBtn.innerHTML = '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M6 19c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z"/></svg>';
        deleteBtn.onclick = (e) => {
            e.stopPropagation();
            removeLocalFile(index);
        };
        actionsDiv.appendChild(deleteBtn);
        card.appendChild(actionsDiv);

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

        const chk = document.createElement('input');
        chk.type = isSingleSelect ? 'radio' : 'checkbox';
        if (isSingleSelect) chk.name = 'local-single-select';
        chk.className = 'custom-checkbox file-card-checkbox';
        chk.checked = file.checked;
        chk.onclick = (e) => e.stopPropagation();
        chk.addEventListener('change', () => {
            if (isSingleSelect) {
                localFiles.forEach(f => { f.checked = false; });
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

function selectAllLocalFiles(status) {
    if (currentTool === 'split') return;
    localFiles.forEach(f => { f.checked = status; });
    renderLocalFiles();
}

function toggleBatchMerge() {
    const isBatch = document.getElementById('local-merge-batch').checked;
    document.getElementById('group-merge-normal').style.display = isBatch ? 'none' : 'flex';
    document.getElementById('group-merge-batch-file').style.display = isBatch ? 'flex' : 'none';
    document.getElementById('group-merge-batch-pos').style.display = isBatch ? 'flex' : 'none';
    document.getElementById('btn-merge-text').textContent = isBatch ? 'Mesclar em Lote' : 'Mesclar Selecionados';
}

function removeLocalFile(index) {
    localFiles.splice(index, 1);
    renderLocalFiles();
    document.getElementById('local-files-count').textContent = localFiles.length;
    if (localFiles.length === 0) {
        document.getElementById('local-files-area').style.display = 'none';
    }
}

function resetLocalWorkspace() {
    const gridContainer = document.getElementById('local-files-list');
    const filesHeader = document.querySelector('#local-files-area .files-header');
    const container = document.getElementById('local-split-thumbnails-container');

    if (gridContainer) gridContainer.style.display = '';
    if (filesHeader) filesHeader.style.display = 'flex';
    if (container) container.style.display = 'none';
}

async function runLocalAction(action, merge = true) {
    const folderPath = document.getElementById('folder-path').value.trim();
    const selectedFiles = localFiles.filter(f => f.checked).map(f => f.name);

    if (selectedFiles.length === 0) {
        showNotification('Nenhum arquivo foi selecionado.', 'error');
        return;
    }

    const payload = {
        action,
        folder_path: folderPath,
        files: selectedFiles,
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
        showLoader('Compactando PDFs...', 'Otimizando imagens internas e estrutura do PDF...');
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
    } else if (action === 'organize') {
        const modelEl = document.querySelector('input[name="local-organize-model"]:checked');
        payload.model = modelEl ? modelEl.value : 'chassi';
        payload.operation_mode = document.getElementById('local-organize-mode')?.value || 'group';
        payload.attachment_pos = document.getElementById('local-organize-att-pos')?.value || 'after';
        payload.fixed_attachments = localFixedAttachments.map(a => a.path);
        clearOrganizeReport('local');
        const modelLabel = payload.model === 'placa' ? 'Placa' : 'Chassi';
        showLoader(`Analisando PDFs por ${modelLabel}...`, 'Lendo texto, aplicando OCR automático em escaneados e organizando o lote...');
    } else if (action === 'jpg_to_pdf') {
        const outputName = document.getElementById('local-jpg_to_pdf-name').value.trim();
        if (merge && !outputName) {
            showNotification('Nome do arquivo de saída é obrigatório.', 'error');
            return;
        }
        const scanModeEl = document.querySelector('input[name="local-scan-mode"]:checked');
        const scanMode = scanModeEl ? scanModeEl.value : 'original';
        const autoCrop = Boolean(document.getElementById('local-scan-autocrop')?.checked);
        payload.output_name = outputName;
        payload.merge_output = merge;
        payload.scan_mode = scanMode;
        payload.auto_crop = autoCrop;
        showLoader(
            scanMode !== 'original' || autoCrop ? 'Escaneando Documento...' : 'Convertendo Imagem...',
            scanMode !== 'original' || autoCrop
                ? 'Endireitando folha, removendo sombras e gerando PDF estilo scanner...'
                : 'Convertendo imagem para documento PDF...'
        );
    } else if (action === 'pdf_to_jpg') {
        showLoader('Convertendo PDF...', 'Renderizando páginas em imagens JPG...');
    } else if (action === 'docx_to_pdf') {
        payload.output_name = document.getElementById('local-docx_to_pdf-name').value.trim();
        showLoader('Convertendo Word...', 'Convertendo documento Word para PDF...');
    } else if (action === 'pdf_to_docx') {
        payload.output_name = document.getElementById('local-pdf_to_docx-name').value.trim();
        showLoader('Convertendo PDF para Word...', 'Analisando layout e gerando arquivo DOCX editável...');
    } else if (action === 'xlsx_to_pdf') {
        payload.output_name = document.getElementById('local-xlsx_to_pdf-name').value.trim();
        showLoader('Convertendo Excel...', 'Convertendo planilha Excel para PDF...');
    } else if (action === 'pdf_to_excel') {
        payload.output_name = document.getElementById('local-pdf_to_excel-name').value.trim();
        showLoader('Extraindo Tabelas...', 'Buscando estruturas de dados e gerando planilha...');
    }

    try {
        const response = await apiFetch('/api/local-action', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        let data;
        if (!response.ok && action === 'organize' && (response.headers.get('Content-Type') || '').includes('application/json')) {
            const errData = await response.json();
            if (errData.report) renderOrganizeReport('local', errData.report);
            throw new Error(errData.error || 'Erro no processamento');
        }
        data = await parseApiJson(response, 'Erro no processamento');

        if (action === 'compress') {
            const previewLines = data.results.slice(0, 5).map(r => `• ${r.name}: ${r.orig_size} ➔ ${r.new_size} (-${r.reduction})`);
            if (data.results.length > 5) {
                previewLines.push(`... e mais ${data.results.length - 5} arquivo(s).`);
            }
            showNotification(`Compactação concluída! Salvo em: ${data.output_dir}\n${previewLines.join('\n')}`, 'success', 10000);
        } else if (action === 'organize') {
            if (data.report) renderOrganizeReport('local', data.report);
            showNotification(`${data.message}\nSalvo em: ${data.output_file}`, 'success', 9000);
        } else {
            showNotification(`${data.message}\nSalvo em: ${data.output_file}`, 'success');
        }

        await loadLocalFolder(true);
    } catch (err) {
        showNotification(err.message, 'error');
    } finally {
        hideLoader();
    }
}

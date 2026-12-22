/* ================= MINIATURAS DE DIVISÃO, ZOOM MODAL E PRÉVIA DE COMPACTAÇÃO ================= */

let selectedPages = new Set();
let totalDocPages = 0;

async function loadVisualThumbnails(mode, filename, tempFilename = '') {
    selectedPages.clear();
    const grid = document.getElementById(`${mode}-thumbnails-grid`);
    const container = document.getElementById(`${mode}-split-thumbnails-container`);
    const titleEl = document.getElementById(`${mode}-thumbnail-doc-title`);

    if (!grid || !container) return;

    grid.innerHTML = '<div style="grid-column: 1/-1; text-align: center; color: var(--text-secondary); padding: 2rem;">Carregando miniaturas...</div>';
    container.style.display = 'block';

    if (mode === 'local') {
        const filesHeader = document.querySelector('#local-files-area .files-header');
        if (filesHeader) filesHeader.style.display = 'none';
        titleEl.textContent = `Visualização: ${filename}`;

        const outInput = document.getElementById('local-split-name');
        if (outInput) {
            const base = filename.substring(0, filename.lastIndexOf('.')) || filename;
            outInput.value = `dividido_${base}.pdf`;
        }
    } else {
        document.getElementById('drop-zone').style.display = 'none';
        const filesHeader = document.querySelector('#upload-files-area .files-header');
        if (filesHeader) filesHeader.style.display = 'none';
        titleEl.textContent = `Visualização: ${filename}`;
    }

    try {
        const folderPath = mode === 'local' ? document.getElementById('folder-path').value.trim() : '';
        const res = await apiFetch('/api/pdf-pages', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                folder_path: folderPath,
                filename,
                temp_filename: tempFilename,
            }),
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
                filename,
                temp_filename: tempFilename,
                page: i,
            });
            img.loading = 'lazy';
            img.decoding = 'async';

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

        document.getElementById(`${mode}-split-ranges`).value = '';
    } catch (err) {
        grid.innerHTML = '';
        const errDiv = document.createElement('div');
        errDiv.style.cssText = 'grid-column: 1/-1; text-align: center; color: var(--danger); padding: 2rem;';
        errDiv.textContent = `Erro: ${err.message}`;
        grid.appendChild(errDiv);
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
        const idx = parseInt(card.dataset.index, 10);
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
        const idx = parseInt(card.dataset.index, 10);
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
    const input = document.getElementById(`${mode}-split-ranges`);
    if (sorted.length === 0) {
        input.value = '';
        return;
    }

    const pages = sorted.map(p => p + 1);
    const ranges = [];
    let rangeStart = pages[0];
    let rangeEnd = pages[0];

    for (let i = 1; i < pages.length; i++) {
        if (pages[i] === rangeEnd + 1) {
            rangeEnd = pages[i];
        } else {
            ranges.push(rangeStart === rangeEnd ? String(rangeStart) : `${rangeStart}-${rangeEnd}`);
            rangeStart = pages[i];
            rangeEnd = pages[i];
        }
    }
    ranges.push(rangeStart === rangeEnd ? String(rangeStart) : `${rangeStart}-${rangeEnd}`);
    input.value = ranges.join(', ');
}

/* ================= ZOOM MODAL E ROTAÇÃO PERMANENTE ================= */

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
    const folderPath = document.getElementById('folder-path').value.trim();

    let imgSrc = '';
    if (currentZoomArrayType === 'local') {
        if (ext === 'pdf') {
            imgSrc = buildApiMediaUrl('/api/pdf-thumbnail', { folder_path: folderPath, filename: file.name, page: currentZoomPage, t: thumbnailCacheBuster });
        } else if (['jpg', 'jpeg', 'png'].includes(ext)) {
            imgSrc = buildApiMediaUrl('/api/local-image', { folder_path: folderPath, filename: file.name, t: thumbnailCacheBuster });
        }
    } else if (file.status === 'completed') {
        if (ext === 'pdf') {
            imgSrc = buildApiMediaUrl('/api/pdf-thumbnail', { temp_filename: file.temp_filename, page: currentZoomPage, t: thumbnailCacheBuster });
        } else if (['jpg', 'jpeg', 'png'].includes(ext)) {
            imgSrc = getUploadedImageUrl(file);
        }
    }

    const imgElement = document.getElementById('zoom-modal-img');
    if (imgSrc) imgElement.src = imgSrc;
    imgElement.style.transform = `scale(${currentZoomScale}) rotate(${currentZoomRotation}deg)`;

    const saveRotBtn = document.getElementById('btn-save-rotation');
    if (saveRotBtn) {
        saveRotBtn.style.display = (currentZoomRotation % 360 !== 0) ? 'inline-flex' : 'none';
    }

    let totalPages = file.pages !== '-' ? parseInt(file.pages, 10) : 1;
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
                rotation: rotDelta,
            }),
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
    document.getElementById('zoom-modal').classList.add('active');
}

function closeZoomModal() {
    document.getElementById('zoom-modal').classList.remove('active');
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
    let totalPages = file.pages !== '-' ? parseInt(file.pages, 10) : 1;
    if (isNaN(totalPages) || totalPages < 1) totalPages = 1;

    if (currentZoomPage < totalPages - 1) {
        currentZoomPage++;
        currentZoomRotation = 0;
        updateZoomModalView();
    }
}

function zoomModalIn() {
    currentZoomScale = Math.min(3, currentZoomScale + 0.25);
    updateZoomModalView();
}

function zoomModalOut() {
    currentZoomScale = Math.max(0.5, currentZoomScale - 0.25);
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

document.addEventListener('wheel', (e) => {
    const zoomModal = document.getElementById('zoom-modal');
    if (zoomModal && zoomModal.classList.contains('active')) {
        e.preventDefault();
        if (e.deltaY > 0) nextZoomPage();
        else prevZoomPage();
    }
}, { passive: false });

document.addEventListener('keydown', (e) => {
    const zoomModal = document.getElementById('zoom-modal');
    if (zoomModal && zoomModal.classList.contains('active')) {
        if (e.key === 'Escape') closeZoomModal();
        else if (e.key === 'ArrowRight') nextZoomPage();
        else if (e.key === 'ArrowLeft') prevZoomPage();
        else if (e.key === 'ArrowUp') zoomModalIn();
        else if (e.key === 'ArrowDown') zoomModalOut();
    }
});

/* ================= PRÉVIA DE TAMANHO NA COMPACTAÇÃO ================= */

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
            pillHtml = '<span class="size-reduction neutral">~0%</span>';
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
        if (uploadedFiles.some(f => f.status === 'uploading')) {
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
                signal: controller.signal,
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

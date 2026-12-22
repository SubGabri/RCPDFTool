/* ================= ESTADO GLOBAL, NAVEGAÇÃO, DRAG-AND-DROP E ORDENAÇÃO ================= */

let currentMode = 'local'; // 'local' ou 'upload'
let currentTool = 'merge'; // 'merge', 'compress', 'split' ou 'convert'
let activeConvertTool = null;

let localFiles = [];
let uploadedFiles = [];
let thumbnailCacheBuster = Date.now();

let localViewMode = 'grid';
let uploadViewMode = 'grid';

document.addEventListener('DOMContentLoaded', () => {
    const storedPath = localStorage.getItem('localPDFFolder');
    if (storedPath) {
        const input = document.getElementById('folder-path');
        if (input) input.value = storedPath;
    }
});

function switchMode(mode) {
    currentMode = mode;

    document.getElementById('btn-mode-local').classList.toggle('active', mode === 'local');
    document.getElementById('btn-mode-upload').classList.toggle('active', mode === 'upload');
    document.getElementById('mode-local-container').classList.toggle('active', mode === 'local');
    document.getElementById('mode-upload-container').classList.toggle('active', mode === 'upload');

    resetLocalWorkspace();
    resetUploadWorkspace();
    syncConvertUI();
}

function switchTool(tool) {
    currentTool = tool;
    if (tool === 'convert') {
        activeConvertTool = null;
    }

    document.querySelectorAll('.tab-btn').forEach(btn => btn.classList.remove('active'));
    document.getElementById(`tab-${tool}`).classList.add('active');

    resetLocalWorkspace();
    resetUploadWorkspace();
    syncConvertUI();

    if (tool !== 'convert' && currentMode === 'local') {
        const folderPath = document.getElementById('folder-path').value.trim();
        if (folderPath && localFiles.length > 0) {
            loadLocalFolder(true);
            return;
        }
    }

    renderLocalFiles();
}

function updateParamsPanel() {
    document.querySelectorAll('.param-panel').forEach(p => p.classList.remove('active'));

    let panelId;
    if (currentTool === 'convert') {
        if (!activeConvertTool) return;
        panelId = `params-${currentMode}-${activeConvertTool}`;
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
    if (activeConvertTool === 'jpg_to_pdf') return ['jpg', 'jpeg', 'png'].includes(ext);
    if (activeConvertTool === 'docx_to_pdf') return ['docx', 'doc'].includes(ext);
    if (activeConvertTool === 'xlsx_to_pdf') return ['xlsx', 'xls'].includes(ext);
    return ext === 'pdf';
}

function selectConvertTool(subTool) {
    activeConvertTool = subTool;

    const names = {
        jpg_to_pdf: 'Converter: Imagem para PDF',
        pdf_to_jpg: 'Converter: PDF para Imagem (JPG)',
        docx_to_pdf: 'Converter: Word para PDF',
        pdf_to_docx: 'Converter: PDF para Word',
        xlsx_to_pdf: 'Converter: Excel para PDF',
        pdf_to_excel: 'Converter: PDF para Excel',
    };

    const title = names[subTool] || 'Converter';
    document.getElementById('local-convert-title').textContent = title;
    document.getElementById('upload-convert-title').textContent = title;

    syncConvertUI();

    localFiles = [];
    document.getElementById('local-files-list').innerHTML = '';
    document.getElementById('local-files-area').style.display = 'none';
    clearUploadFiles();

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

    const localHeader = document.getElementById('local-convert-header');
    const localSelector = document.getElementById('local-convert-selector');
    const localWorkspace = document.getElementById('local-folder-workspace');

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

/* ================= ARRASTAR E SOLTAR PARA REORDENAR ================= */

let dragSrcIndex = null;
let dragSrcArray = null;

function makeDraggable(card, index, arrayRef, renderFn) {
    card.draggable = true;
    card.dataset.dragIndex = index;

    card.addEventListener('dragstart', (e) => {
        if (e.target.tagName.toLowerCase() === 'input' || e.target.tagName.toLowerCase() === 'button') return;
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
        card.classList.add(e.clientX < midX ? 'drag-over-left' : 'drag-over-right');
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
        const targetIndex = e.clientX >= midX ? index + 1 : index;

        const [moved] = arrayRef.splice(dragSrcIndex, 1);
        const insertAt = dragSrcIndex < targetIndex ? targetIndex - 1 : targetIndex;
        arrayRef.splice(insertAt, 0, moved);

        renderFn();
    });
}

/* ================= MODOS DE EXIBIÇÃO E ORDENAÇÃO ================= */

function toggleViewMode(type) {
    const isLocal = type === 'local';
    const grid = document.getElementById(isLocal ? 'local-files-list' : 'upload-files-list');
    const btn = document.getElementById(isLocal ? 'local-view-btn' : 'upload-view-btn');

    const listIcon = '<svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor"><path d="M4 6h2v2H4zm0 5h2v2H4zm0 5h2v2H4zm4-10h12v2H8zm0 5h12v2H8zm0 5h12v2H8z"/></svg>';
    const gridIcon = '<svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor"><path d="M4 11h5V5H4v6zm0 7h5v-6H4v6zm6 0h5v-6h-5v6zm6 0h5v-6h-5v6zm-6-7h5V5h-5v6zm6-6v6h5V5h-5z"/></svg>';

    if (isLocal) {
        localViewMode = localViewMode === 'grid' ? 'list' : 'grid';
        grid.classList.toggle('list-view', localViewMode === 'list');
        btn.innerHTML = localViewMode === 'list' ? listIcon : gridIcon;
        renderLocalFiles();
    } else {
        uploadViewMode = uploadViewMode === 'grid' ? 'list' : 'grid';
        grid.classList.toggle('list-view', uploadViewMode === 'list');
        btn.innerHTML = uploadViewMode === 'list' ? listIcon : gridIcon;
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

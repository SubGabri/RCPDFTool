/* ================= MODO CELULAR & SCANNER SEM FIO (QR CODE + SALVAR NO PC) ================= */

const IS_MOBILE_MODE = document.body?.dataset?.mobileMode === 'true';
const MOBILE_SAVE_ENABLED = document.body?.dataset?.mobileSaveEnabled === 'true';

let mobileStatusPoller = null;
let mobileServerEnabled = false;

function getMobileDeliveryMode() {
    if (!IS_MOBILE_MODE || !MOBILE_SAVE_ENABLED) return 'download';
    const checked = document.querySelector('input[name="mobile-delivery-mode"]:checked');
    return checked ? checked.value : 'download';
}

function triggerCameraScanner() {
    if (currentTool !== 'convert' || activeConvertTool !== 'jpg_to_pdf') {
        switchTool('convert');
        selectConvertTool('jpg_to_pdf');
    }
    const camInput = document.getElementById('camera-input');
    if (camInput) camInput.click();
}

function handleCameraCapture(e) {
    const rawFiles = Array.from(e.target.files || []);
    if (rawFiles.length > 0) {
        const now = new Date();
        const pad = n => String(n).padStart(2, '0');
        const stamp = `${pad(now.getDate())}-${pad(now.getMonth() + 1)}_${pad(now.getHours())}h${pad(now.getMinutes())}`;
        const normalized = rawFiles.map((file, idx) => {
            const dotIdx = file.name.lastIndexOf('.');
            const base = dotIdx > 0 ? file.name.slice(0, dotIdx) : file.name;
            const ext = dotIdx > 0 ? file.name.slice(dotIdx) : '.jpg';
            if (/^(\d{10,}|image|photo|img|camera)$/i.test(base)) {
                const suffix = rawFiles.length > 1 ? `_${idx + 1}` : '';
                try {
                    return new File([file], `scanner_${stamp}${suffix}${ext}`, { type: file.type || 'image/jpeg' });
                } catch {
                    return file;
                }
            }
            return file;
        });
        addUploadedFiles(normalized);
    }
    e.target.value = '';
}

/* ================= CONTROLE NO DESKTOP (MODAL QR CODE) ================= */

function toggleMobileModal() {
    const modal = document.getElementById('mobile-modal');
    if (!modal) return;
    const isOpening = !modal.classList.contains('active');
    modal.classList.toggle('active');

    if (isOpening) {
        refreshMobileStatus();
        if (!mobileStatusPoller) {
            mobileStatusPoller = setInterval(() => {
                if (modal.classList.contains('active') && mobileServerEnabled) {
                    refreshMobileStatus(true);
                }
            }, 4000);
        }
    } else if (mobileStatusPoller) {
        clearInterval(mobileStatusPoller);
        mobileStatusPoller = null;
    }
}

function closeMobileModalOnBackdrop(e) {
    if (e.target === document.getElementById('mobile-modal')) toggleMobileModal();
}

function renderMobileStatus(status) {
    mobileServerEnabled = Boolean(status.enabled);

    const liveDot = document.getElementById('mobile-live-dot');
    if (liveDot) liveDot.classList.toggle('active', mobileServerEnabled);

    const toggleCheckbox = document.getElementById('mobile-enable-toggle');
    if (toggleCheckbox) toggleCheckbox.checked = mobileServerEnabled;

    const statusBadge = document.getElementById('mobile-status-badge');
    if (statusBadge) {
        statusBadge.textContent = mobileServerEnabled ? 'ATIVO NA REDE WI-FI' : 'DESLIGADO';
        statusBadge.className = `mobile-status-badge ${mobileServerEnabled ? 'online' : 'offline'}`;
    }

    const qrSection = document.getElementById('mobile-qr-section');
    const qrImg = document.getElementById('mobile-qr-img');
    const urlInput = document.getElementById('mobile-lan-url');

    if (qrSection) qrSection.style.display = mobileServerEnabled ? 'flex' : 'none';
    if (qrImg && status.qr_svg) qrImg.src = status.qr_svg;
    if (urlInput) urlInput.value = status.url || '';

    const allowSaveChk = document.getElementById('mobile-allow-save-pc');
    if (allowSaveChk) allowSaveChk.checked = Boolean(status.allow_save_to_pc);

    const folderInput = document.getElementById('mobile-receive-folder');
    if (folderInput && document.activeElement !== folderInput) {
        folderInput.value = status.receive_folder || '';
    }

    const recentBox = document.getElementById('mobile-recent-list');
    if (recentBox) {
        const items = status.recent_received || [];
        recentBox.innerHTML = '';
        if (items.length === 0) {
            const hint = document.createElement('span');
            hint.className = 'organize-empty-hint';
            hint.textContent = 'Nenhum arquivo recebido do celular nesta sessão.';
            recentBox.appendChild(hint);
        } else {
            items.forEach(item => {
                const row = document.createElement('div');
                row.className = 'mobile-recent-item';

                const left = document.createElement('span');
                left.className = 'mobile-recent-name';
                left.textContent = `📄 ${item.name}`;

                const right = document.createElement('span');
                right.className = 'mobile-recent-meta';
                right.textContent = `${item.action ? item.action + ' • ' : ''}${item.time}`;

                row.appendChild(left);
                row.appendChild(right);
                recentBox.appendChild(row);
            });
        }
    }
}

async function refreshMobileStatus(silent = false) {
    if (IS_MOBILE_MODE) return;
    try {
        const res = await apiFetch('/api/mobile/status');
        const data = await parseApiJson(res, 'Erro ao consultar Modo Celular.');
        renderMobileStatus(data);
    } catch (err) {
        if (!silent) showNotification(err.message, 'error');
    }
}

async function clearMobileRecent() {
    if (IS_MOBILE_MODE) return;
    try {
        const res = await apiFetch('/api/mobile/clear-recent', { method: 'POST' });
        const data = await parseApiJson(res, 'Erro ao limpar histórico.');
        renderMobileStatus(data);
        showNotification('Histórico da sessão limpo (os arquivos continuam salvos na pasta).', 'success');
    } catch (err) {
        showNotification(err.message, 'error');
    }
}

async function toggleMobileServer(checkbox) {
    const wantEnabled = Boolean(checkbox.checked);
    try {
        const res = await apiFetch('/api/mobile/toggle', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ enabled: wantEnabled }),
        });
        const data = await parseApiJson(res, 'Erro ao alternar Modo Celular.');
        renderMobileStatus(data);
        showNotification(
            wantEnabled
                ? `Modo Celular ativado em http://${data.lan_ip}:${data.port} — escaneie o QR Code!`
                : 'Modo Celular desativado. Acesso pela rede encerrado.',
            'success'
        );
    } catch (err) {
        checkbox.checked = !wantEnabled;
        showNotification(err.message, 'error');
    }
}

async function saveMobileConfig() {
    const allowSave = document.getElementById('mobile-allow-save-pc')?.checked ?? true;
    const receiveFolder = document.getElementById('mobile-receive-folder')?.value.trim() || '';
    try {
        const res = await apiFetch('/api/mobile/config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                allow_save_to_pc: allowSave,
                receive_folder: receiveFolder,
            }),
        });
        const data = await parseApiJson(res, 'Erro ao salvar configuração mobile.');
        renderMobileStatus(data);
        showNotification('Configuração da pasta do Scanner Móvel atualizada!', 'success');
    } catch (err) {
        showNotification(err.message, 'error');
    }
}

async function browseMobileReceiveFolder() {
    const currentPath = document.getElementById('mobile-receive-folder')?.value.trim() || '';
    try {
        const res = await apiFetch('/api/browse-folder', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ initial_dir: currentPath }),
        });
        const data = await parseApiJson(res, 'Erro ao selecionar pasta.');
        if (data.folder_path) {
            const input = document.getElementById('mobile-receive-folder');
            if (input) input.value = data.folder_path;
            await saveMobileConfig();
        }
    } catch (err) {
        showNotification(err.message, 'error');
    }
}

async function openMobileReceiveFolder() {
    const folderPath = document.getElementById('mobile-receive-folder')?.value.trim() || '';
    if (!folderPath) {
        showNotification('Defina uma pasta primeiro.', 'warning');
        return;
    }
    await openOutputFolder(folderPath);
}

async function copyMobileUrl() {
    const urlInput = document.getElementById('mobile-lan-url');
    if (!urlInput || !urlInput.value) return;
    try {
        await navigator.clipboard.writeText(urlInput.value);
        showNotification('Link mobile copiado!', 'success');
    } catch {
        urlInput.select();
        document.execCommand('copy');
        showNotification('Link mobile copiado!', 'success');
    }
}

document.addEventListener('DOMContentLoaded', () => {
    if (IS_MOBILE_MODE) {
        switchMode('upload');
    } else {
        refreshMobileStatus(true);
    }
});

document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
        const mobileModal = document.getElementById('mobile-modal');
        if (mobileModal && mobileModal.classList.contains('active')) toggleMobileModal();
    }
});

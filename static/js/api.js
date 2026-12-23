/* ================= API, SEGURANÇA E COMPONENTES GLOBAIS ================= */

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

function getUploadedThumbUrl(fileObj, onReady) {
    if (!fileObj || !fileObj.raw_file) return '';
    if (fileObj.thumbUrl) return fileObj.thumbUrl;

    // Para imagens leves (< 350 KB), usa direto sem reamostrar
    if (fileObj.raw_file.size < 350 * 1024) {
        return getUploadedImageUrl(fileObj);
    }

    if (!fileObj._thumbPending) {
        fileObj._thumbPending = true;
        fileObj._thumbCallbacks = [];
        const rawUrl = URL.createObjectURL(fileObj.raw_file);
        const probe = new Image();
        probe.onload = () => {
            try {
                const maxSide = 280;
                const scale = Math.min(1, maxSide / Math.max(probe.naturalWidth || 1, probe.naturalHeight || 1));
                const w = Math.max(1, Math.round(probe.naturalWidth * scale));
                const h = Math.max(1, Math.round(probe.naturalHeight * scale));
                const canvas = document.createElement('canvas');
                canvas.width = w;
                canvas.height = h;
                const ctx = canvas.getContext('2d');
                ctx.drawImage(probe, 0, 0, w, h);
                canvas.toBlob((blob) => {
                    URL.revokeObjectURL(rawUrl);
                    fileObj._thumbPending = false;
                    const finalUrl = blob ? URL.createObjectURL(blob) : getUploadedImageUrl(fileObj);
                    if (blob) fileObj.thumbUrl = finalUrl;
                    (fileObj._thumbCallbacks || []).forEach(cb => cb(finalUrl));
                    fileObj._thumbCallbacks = [];
                }, 'image/jpeg', 0.72);
            } catch {
                URL.revokeObjectURL(rawUrl);
                fileObj._thumbPending = false;
                const fallback = getUploadedImageUrl(fileObj);
                (fileObj._thumbCallbacks || []).forEach(cb => cb(fallback));
                fileObj._thumbCallbacks = [];
            }
        };
        probe.onerror = () => {
            URL.revokeObjectURL(rawUrl);
            fileObj._thumbPending = false;
            const fallback = getUploadedImageUrl(fileObj);
            (fileObj._thumbCallbacks || []).forEach(cb => cb(fallback));
            fileObj._thumbCallbacks = [];
        };
        probe.src = rawUrl;
    }

    if (typeof onReady === 'function') {
        fileObj._thumbCallbacks.push(onReady);
    }
    return '';
}

function revokeUploadedImageUrl(fileObj) {
    if (fileObj && fileObj.objectUrl) {
        URL.revokeObjectURL(fileObj.objectUrl);
        fileObj.objectUrl = '';
    }
    if (fileObj && fileObj.thumbUrl) {
        URL.revokeObjectURL(fileObj.thumbUrl);
        fileObj.thumbUrl = '';
    }
}

/* ================= NOTIFICAÇÕES E LOADER ================= */

let notificationTimer = null;

function showNotification(message, type = 'success', durationMs = 6000) {
    const box = document.getElementById('notification-box');
    const msgEl = document.getElementById('notification-message');

    box.className = 'notification-box ' + type;
    msgEl.textContent = String(message ?? '');
    box.style.display = 'flex';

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

/* ================= MODAIS DE AJUDA E NOVIDADES ================= */

const CHANGELOG_VERSION = '2026-12-23-v5';

document.addEventListener('DOMContentLoaded', () => {
    const dot = document.getElementById('changelog-dot');
    if (dot && localStorage.getItem('rcpdftool_changelog_seen') === CHANGELOG_VERSION) {
        dot.classList.add('seen');
    }
});

function toggleHelp() {
    const modal = document.getElementById('help-modal');
    if (modal) modal.classList.toggle('active');
}

function closeHelpOnBackdrop(e) {
    if (e.target === document.getElementById('help-modal')) toggleHelp();
}

function toggleChangelog() {
    const modal = document.getElementById('changelog-modal');
    if (!modal) return;
    const isOpening = !modal.classList.contains('active');
    modal.classList.toggle('active');
    if (isOpening) {
        localStorage.setItem('rcpdftool_changelog_seen', CHANGELOG_VERSION);
        const dot = document.getElementById('changelog-dot');
        if (dot) dot.classList.add('seen');
    }
}

function closeChangelogOnBackdrop(e) {
    if (e.target === document.getElementById('changelog-modal')) toggleChangelog();
}

document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
        const helpModal = document.getElementById('help-modal');
        if (helpModal && helpModal.classList.contains('active')) toggleHelp();
        const changelogModal = document.getElementById('changelog-modal');
        if (changelogModal && changelogModal.classList.contains('active')) toggleChangelog();
    }
});

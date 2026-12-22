/* ================= RENOMEAR / AGRUPAR INTELIGENTE (CHASSI E PLACA) ================= */

let localFixedAttachments = []; // [{ path, name }]
let uploadFixedAttachmentIds = new Set();

async function browseFixedAttachments() {
    const currentPath = document.getElementById('folder-path')?.value.trim() || '';
    try {
        const res = await apiFetch('/api/browse-files', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ initial_dir: currentPath }),
        });
        const data = await parseApiJson(res, 'Erro ao selecionar anexos.');
        const picked = data.files || [];
        if (picked.length === 0) return;

        picked.forEach(item => {
            const exists = localFixedAttachments.some(a => a.path.toLowerCase() === item.path.toLowerCase());
            if (!exists) {
                localFixedAttachments.push(item);
            }
        });
        renderLocalFixedAttachments();
    } catch (err) {
        showNotification(err.message, 'error');
    }
}

function removeLocalFixedAttachment(index) {
    localFixedAttachments.splice(index, 1);
    renderLocalFixedAttachments();
}

function clearLocalFixedAttachments() {
    localFixedAttachments = [];
    renderLocalFixedAttachments();
}

function renderLocalFixedAttachments() {
    const container = document.getElementById('local-organize-attachments-list');
    if (!container) return;
    container.innerHTML = '';

    if (localFixedAttachments.length === 0) {
        const empty = document.createElement('span');
        empty.className = 'organize-empty-hint';
        empty.textContent = 'Nenhum anexo fixo selecionado (opcional).';
        container.appendChild(empty);
        return;
    }

    localFixedAttachments.forEach((att, idx) => {
        const chip = document.createElement('span');
        chip.className = 'attachment-chip';
        chip.title = att.path;

        const label = document.createElement('span');
        label.textContent = `📎 ${att.name}`;

        const removeBtn = document.createElement('button');
        removeBtn.type = 'button';
        removeBtn.className = 'attachment-chip-remove';
        removeBtn.textContent = '×';
        removeBtn.title = 'Remover anexo';
        removeBtn.onclick = () => removeLocalFixedAttachment(idx);

        chip.appendChild(label);
        chip.appendChild(removeBtn);
        container.appendChild(chip);
    });
}

function toggleUploadFixedAttachment(fileId) {
    if (uploadFixedAttachmentIds.has(fileId)) {
        uploadFixedAttachmentIds.delete(fileId);
    } else {
        uploadFixedAttachmentIds.add(fileId);
    }
    renderUploadFixedAttachments();
}

function renderUploadFixedAttachments() {
    const container = document.getElementById('upload-organize-attachments-list');
    if (!container) return;

    // Remove IDs que não existem mais na lista atual
    const validIds = new Set(uploadedFiles.map(f => f.id));
    for (const id of Array.from(uploadFixedAttachmentIds)) {
        if (!validIds.has(id)) uploadFixedAttachmentIds.delete(id);
    }

    container.innerHTML = '';
    if (uploadedFiles.length === 0) {
        const empty = document.createElement('span');
        empty.className = 'organize-empty-hint';
        empty.textContent = 'Envie seus PDFs acima; se quiser, clique nos que devem entrar como anexo fixo.';
        container.appendChild(empty);
        return;
    }

    uploadedFiles.forEach(file => {
        const isSelected = uploadFixedAttachmentIds.has(file.id);
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = `attachment-toggle-chip${isSelected ? ' active' : ''}`;
        btn.textContent = `${isSelected ? '✓ ' : '+ '}${file.name}`;
        btn.title = isSelected ? 'Clique para desmarcar como anexo fixo' : 'Marcar como anexo fixo (será anexado em todos os arquivos gerados)';
        btn.onclick = () => toggleUploadFixedAttachment(file.id);
        container.appendChild(btn);
    });
}

function getSelectedUploadFixedAttachmentTemps() {
    return uploadedFiles
        .filter(f => uploadFixedAttachmentIds.has(f.id) && f.temp_filename)
        .map(f => f.temp_filename);
}

function clearOrganizeReport(mode) {
    const box = document.getElementById(`${mode}-organize-report`);
    if (box) {
        box.style.display = 'none';
        box.innerHTML = '';
    }
}

function renderOrganizeReport(mode, report) {
    const box = document.getElementById(`${mode}-organize-report`);
    if (!box || !report) return;

    box.innerHTML = '';
    box.style.display = 'block';

    const header = document.createElement('div');
    header.className = 'organize-report-header';

    const title = document.createElement('h5');
    title.textContent = `📊 Relatório — ${report.model_label || 'Organização'}`;
    header.appendChild(title);

    if (mode === 'local' && report.output_dir) {
        const openBtn = document.createElement('button');
        openBtn.type = 'button';
        openBtn.className = 'text-btn';
        openBtn.textContent = '📂 Abrir Pasta Gerada';
        openBtn.onclick = () => openOutputFolder(report.output_dir);
        header.appendChild(openBtn);
    }
    box.appendChild(header);

    // Resumo em pills
    const stats = document.createElement('div');
    stats.className = 'organize-report-stats';

    const addStat = (label, value, cls = '') => {
        const pill = document.createElement('span');
        pill.className = `report-stat-pill ${cls}`.trim();
        pill.textContent = `${label}: ${value}`;
        stats.appendChild(pill);
    };

    addStat('Gerados', report.generated_count ?? (report.groups ? report.groups.length : 0), 'stat-ok');
    if (report.cross_linked_count > 0) {
        addStat('Vínculos cruzados', report.cross_linked_count, 'stat-info');
    }
    if (report.unmatched && report.unmatched.length > 0) {
        addStat('Sem identificador', report.unmatched.length, 'stat-warn');
    }
    if (report.attachments_used && report.attachments_used.length > 0) {
        addStat('Anexos fixos', report.attachments_used.join(', '), 'stat-neutral');
    }
    box.appendChild(stats);

    // Lista de grupos gerados
    if (report.groups && report.groups.length > 0) {
        const list = document.createElement('div');
        list.className = 'organize-report-list';

        report.groups.forEach(g => {
            const row = document.createElement('div');
            row.className = 'organize-report-row';

            const idEl = document.createElement('div');
            idEl.className = 'organize-report-id';
            idEl.textContent = (g.outputs || [g.id + '.pdf']).join(', ');

            const filesEl = document.createElement('div');
            filesEl.className = 'organize-report-files';
            (g.files || []).forEach(f => {
                const tag = document.createElement('span');
                tag.className = 'report-file-tag';
                let suffix = '';
                if (f.source === 'OCR') suffix += ' [OCR]';
                if (f.linked_by) suffix += ` [Vínculo: ${f.linked_by}]`;
                tag.textContent = `${f.name}${suffix}`;
                filesEl.appendChild(tag);
            });

            row.appendChild(idEl);
            row.appendChild(filesEl);
            list.appendChild(row);
        });
        box.appendChild(list);
    }

    // Lista de arquivos sem identificador
    if (report.unmatched && report.unmatched.length > 0) {
        const warnBox = document.createElement('div');
        warnBox.className = 'organize-report-unmatched';
        const warnTitle = document.createElement('strong');
        warnTitle.textContent = `⚠️ Não identificados (${report.unmatched.length}): `;
        const warnText = document.createElement('span');
        warnText.textContent = report.unmatched.join(', ');
        warnBox.appendChild(warnTitle);
        warnBox.appendChild(warnText);
        box.appendChild(warnBox);
    }

    // Erros específicos (ex.: PDF protegido por senha)
    if (report.errors && report.errors.length > 0) {
        const errBox = document.createElement('div');
        errBox.className = 'organize-report-unmatched';
        const errTitle = document.createElement('strong');
        errTitle.textContent = `❌ Ignorados por erro (${report.errors.length}): `;
        const errText = document.createElement('span');
        errText.textContent = report.errors.map(e => `${e.file} (${e.reason})`).join('; ');
        errBox.appendChild(errTitle);
        errBox.appendChild(errText);
        box.appendChild(errBox);
    }
}

document.addEventListener('DOMContentLoaded', () => {
    renderLocalFixedAttachments();
    renderUploadFixedAttachments();
});

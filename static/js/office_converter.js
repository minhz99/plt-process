/**
 * POLYTEE Tools - Office ⇄ ZIP Converter Module
 * Hỗ trợ chuyển đổi hai chiều giữa Word/Excel/PowerPoint (.docx, .xlsx, .pptx, .doc, .xls, .ppt) và file ZIP.
 * Tích hợp xử lý trực tiếp trên trình duyệt (client-side JSZip) và chuyển đổi nâng cao qua máy chủ (backend COM).
 */

let zipToDocFiles = [];

const LEGACY_EXTS = ['.doc', '.dot', '.xls', '.xlt', '.ppt', '.pot', '.pps'];
const MODERN_EXTS = ['.docx', '.docm', '.dotx', '.dotm', '.xlsx', '.xlsm', '.xltx', '.xltm', '.xlsb', '.pptx', '.pptm', '.potx', '.ppsx'];
const ALL_EXTS = [...MODERN_EXTS, ...LEGACY_EXTS];

// ── KHỞI TẠO VÀ CHUYỂN TAB ──────────────────────────────────────────────────

function switchOfficeMode(mode) {
    const btnToZip = document.getElementById('btn-office-mode-to-zip');
    const btnToDoc = document.getElementById('btn-office-mode-to-office');
    const paneToZip = document.getElementById('office-pane-to-zip');
    const paneToDoc = document.getElementById('office-pane-to-office');

    if (!btnToZip || !btnToDoc || !paneToZip || !paneToDoc) return;

    if (mode === 'to-zip') {
        btnToZip.style.background = 'var(--accent)';
        btnToZip.style.color = 'white';
        btnToDoc.style.background = 'transparent';
        btnToDoc.style.color = 'var(--text-muted)';

        paneToZip.style.display = 'block';
        paneToDoc.style.display = 'none';
    } else {
        btnToDoc.style.background = 'var(--accent4)';
        btnToDoc.style.color = 'white';
        btnToZip.style.background = 'transparent';
        btnToZip.style.color = 'var(--text-muted)';

        paneToDoc.style.display = 'block';
        paneToZip.style.display = 'none';
    }
}

function formatFileSize(bytes) {
    if (bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i];
}

function getOfficeTypeInfo(filename) {
    const ext = '.' + filename.split('.').pop().toLowerCase();
    switch (ext) {
        case '.docx':
        case '.docm':
        case '.dotx':
        case '.dotm':
            return { type: 'word', label: 'Word', color: '#3b82f6', icon: 'bi-file-earmark-word', isLegacy: false };
        case '.doc':
        case '.dot':
            return { type: 'word', label: 'Word (cũ)', color: '#2563eb', icon: 'bi-file-earmark-word', isLegacy: true };
        case '.xlsx':
        case '.xlsm':
        case '.xltx':
        case '.xltm':
        case '.xlsb':
            return { type: 'excel', label: 'Excel', color: '#10b981', icon: 'bi-file-earmark-excel', isLegacy: false };
        case '.xls':
        case '.xlt':
            return { type: 'excel', label: 'Excel (cũ)', color: '#059669', icon: 'bi-file-earmark-excel', isLegacy: true };
        case '.pptx':
        case '.pptm':
        case '.potx':
        case '.ppsx':
            return { type: 'powerpoint', label: 'PowerPoint', color: '#f97316', icon: 'bi-file-earmark-ppt', isLegacy: false };
        case '.ppt':
        case '.pot':
        case '.pps':
            return { type: 'powerpoint', label: 'PowerPoint (cũ)', color: '#ea580c', icon: 'bi-file-earmark-ppt', isLegacy: true };
        case '.zip':
            return { type: 'zip', label: 'ZIP', color: '#eab308', icon: 'bi-file-earmark-zip', isLegacy: false };
        default:
            return { type: 'unknown', label: ext.toUpperCase(), color: '#64748b', icon: 'bi-file-earmark', isLegacy: false };
    }
}

function triggerDownloadBlob(blob, filename) {
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    window.URL.revokeObjectURL(url);
    a.remove();
}


// ── HÀNG ĐỢI NHIỀU TỆP (Office ➔ ZIP / Word ➔ PDF / PDF ➔ Scan) ─────────────

const OFFICE_BATCH_UI = {
    'to-zip': {
        list: 'office-to-zip-file-list', dropzone: 'office-to-zip-dropzone', input: 'office-to-zip-input',
        progress: 'office-to-zip-progress', downloadAll: 'btn-office-download-all-to-zip',
        clear: 'btn-office-clear-to-zip', status: 'office-status-to-zip', error: 'office-error-to-zip',
        bundleName: 'office_to_zip_batch.zip', run: 'btn-office-convert-to-zip',
        spinner: 'office-spinner-to-zip', btnText: 'office-btn-text-to-zip',
        btnLabel: '🚀 Bắt đầu chuyển sang ZIP', busyLabel: 'Đang xử lý...',
        borderColor: 'rgba(109, 40, 217, 0.45)', hoverColor: 'var(--accent)',
        label: 'tệp Office'
    },
    pdf: {
        list: 'office-pdf-file-list', dropzone: 'office-pdf-dropzone', input: 'office-pdf-input',
        progress: 'office-pdf-progress', downloadAll: 'btn-office-download-all-pdf',
        clear: 'btn-office-clear-pdf', status: 'office-status-pdf', error: 'office-error-pdf',
        bundleName: 'word_to_pdf_batch.zip', run: 'btn-office-docx-to-pdf',
        spinner: 'office-spinner-pdf', btnText: 'office-btn-text-pdf',
        busyLabel: 'Đang chuyển đổi...',
        borderColor: 'rgba(109, 40, 217, 0.45)', hoverColor: 'var(--accent)',
        label: 'tệp Word'
    },
    scan: {
        list: 'office-scan-file-list', dropzone: 'office-scan-dropzone', input: 'office-scan-input',
        progress: 'office-scan-progress', downloadAll: 'btn-office-download-all-scan',
        clear: 'btn-office-clear-scan', status: 'office-status-scan', error: 'office-error-scan',
        bundleName: 'pdf_scan_batch.zip', run: 'btn-office-pdf-to-scan',
        spinner: 'office-spinner-scan', btnText: 'office-btn-text-scan',
        busyLabel: 'Đang chuyển đổi...',
        borderColor: 'rgba(109, 40, 217, 0.45)', hoverColor: 'var(--accent)',
        label: 'tệp PDF'
    }
};

let officeBatchItems = { 'to-zip': [], pdf: [], scan: [] };
let officeBatchRunning = { 'to-zip': false, pdf: false, scan: false };
let officeBatchTotals = {};
let officeBatchSeq = 0;
let officeToDocHideTimer = null;

function officeById(id) {
    return document.getElementById(id);
}

function officeFriendlyError(err) {
    let msg = (err && err.message) ? err.message : String(err);
    if (msg.includes('Failed to fetch') || msg.includes('NetworkError')) {
        msg = 'Không thể kết nối đến máy chủ PLT Process (server chưa khởi động hoặc bị ngắt kết nối). Vui lòng đảm bảo bạn đã mở và chạy file START.cmd trên máy tính!';
    }
    return msg;
}

function officeStem(name) {
    return name.replace(/\.[^/.]+$/, '');
}

function officeExtOf(name) {
    const m = /\.[^./\\]+$/.exec(name);
    return m ? m[0].toLowerCase() : '';
}

function officeBatchAllowed(kind, name) {
    const ext = officeExtOf(name);
    if (kind === 'to-zip') return ALL_EXTS.includes(ext);
    if (kind === 'pdf') return ext === '.docx' || ext === '.doc';
    return ext === '.pdf';
}

function officeBatchInvalidMessage(kind) {
    if (kind === 'to-zip') return 'Vui lòng chọn tệp Word (.docx, .doc), Excel (.xlsx, .xls) hoặc PowerPoint (.pptx, .ppt) hợp lệ.';
    if (kind === 'pdf') return 'Vui lòng chọn tệp Word (.docx hoặc .doc).';
    return 'Vui lòng chọn tệp PDF (.pdf).';
}

function officeBatchSnapshotOpts(kind) {
    if (kind !== 'scan') return {};
    const dpiEl = officeById('office-scan-dpi');
    const qualityEl = officeById('office-scan-quality');
    const grayEl = officeById('office-scan-gray');
    const pngEl = officeById('office-scan-png');
    return {
        dpi: dpiEl ? dpiEl.value : '150',
        quality: qualityEl ? qualityEl.value : '80',
        gray: !!(grayEl && grayEl.checked),
        png: !!(pngEl && pngEl.checked)
    };
}

function officeBatchAdd(kind, fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    const items = officeBatchItems[kind];
    const added = [];
    let invalid = 0;

    files.forEach(f => {
        if (!officeBatchAllowed(kind, f.name)) { invalid++; return; }
        const dup = items.some(it => (it.status === 'pending' || it.status === 'running')
            && it.file.name === f.name && it.file.size === f.size)
            || added.some(it => it.file.name === f.name && it.file.size === f.size);
        if (dup) return;
        officeBatchSeq++;
        added.push({
            id: officeBatchSeq, file: f, status: 'pending', percent: 0, text: 'Chờ xử lý',
            resultBlob: null, resultName: '', error: '', opts: officeBatchSnapshotOpts(kind),
            batchSize: 1, ctrl: null
        });
    });

    if (added.length === 0 && invalid > 0) {
        showOfficeError(kind, officeBatchInvalidMessage(kind));
        return;
    }
    if (invalid > 0) {
        showOfficeError(kind, officeBatchInvalidMessage(kind));
    } else {
        hideOfficeError(kind);
    }
    if (added.length === 0) return;

    if (kind !== 'to-zip') {
        added.forEach(it => { it.batchSize = added.length; });
    }
    officeBatchItems[kind] = items.concat(added);
    officeBatchRender(kind);
    if (kind !== 'to-zip') {
        officeBatchRun(kind);
    }
}

function officeBatchRowState(item) {
    if (!item.ctrl) return;
    if (item.status === 'done') {
        item.ctrl.done('Xong' + (item.resultBlob ? ' (' + formatFileSize(item.resultBlob.size) + ')' : ''));
    } else if (item.status === 'error') {
        item.ctrl.set(item.percent, '');
        item.ctrl.fail('Lỗi');
    } else {
        item.ctrl.set(item.percent, item.text);
    }
}

function officeBatchRender(kind) {
    const ui = OFFICE_BATCH_UI[kind];
    const items = officeBatchItems[kind];
    const container = officeById(ui.list);
    const btnAll = officeById(ui.downloadAll);
    const btnClear = officeById(ui.clear);
    const statusLabel = officeById(ui.status);
    const btnRun = officeById(ui.run);
    const running = officeBatchRunning[kind];
    const doneCount = items.filter(i => i.status === 'done').length;
    const pendingCount = items.filter(i => i.status === 'pending').length;

    if (btnAll) btnAll.style.display = doneCount >= 2 ? 'inline-block' : 'none';
    if (btnClear) btnClear.style.display = (items.length > 0 && !running) ? 'inline-block' : 'none';
    if (kind === 'to-zip') {
        if (btnRun) btnRun.disabled = running || pendingCount === 0;
        const statsDiv = officeById('office-stats-to-zip');
        if (statsDiv && !running && pendingCount > 0) statsDiv.style.display = 'none';
    }
    if (statusLabel && !running) {
        statusLabel.innerText = items.length === 0 ? 'Chưa chọn tệp' : `Đã chọn ${items.length} tệp`;
    }

    if (!container) return;
    container.innerHTML = '';
    items.forEach(item => {
        const info = getOfficeTypeInfo(item.file.name);
        const row = document.createElement('div');
        row.className = 'office-file-row';
        row.style.cssText = 'padding: 10px 14px; background: var(--surface2); font-size: 0.85rem;';
        const dl = item.status === 'done'
            ? `<button type="button" class="btn btn-sm" onclick="officeBatchDownloadOne('${kind}', ${item.id})" style="background: transparent; border: 1px solid var(--border); color: var(--accent2); border-radius: 6px; padding: 2px 10px;" title="Tải về"><i class="bi bi-download"></i> Tải</button>`
            : '';
        const rm = item.status !== 'running'
            ? `<button type="button" onclick="officeBatchRemove('${kind}', ${item.id})" style="background: transparent; border: none; color: var(--danger); cursor: pointer; padding: 4px 8px; font-size: 0.9rem;" title="Xóa tệp"><i class="bi bi-x-circle"></i></button>`
            : '';
        const err = item.status === 'error'
            ? `<div style="flex-basis: 100%; color: var(--state-error-text); font-size: 0.78rem;">⚠️ ${escapeHtml(item.error)}</div>`
            : '';
        row.innerHTML = `
            <span style="font-size: 1.1rem; color: ${info.color};"><i class="bi ${info.icon}"></i></span>
            <span style="font-weight: 500; color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 280px;">${escapeHtml(item.file.name)}</span>
            <span style="color: var(--text-muted); font-size: 0.78rem;">(${formatFileSize(item.file.size)})</span>
            <div class="office-row-bar" style="flex: 1 1 160px; min-width: 160px;"></div>
            ${dl}${rm}${err}`;
        container.appendChild(row);
        item.ctrl = PltProgress.create(row.querySelector('.office-row-bar'), { size: 'sm' });
        officeBatchRowState(item);
    });
}

function officeBatchTotalCtrl(kind) {
    const host = officeById(OFFICE_BATCH_UI[kind].progress);
    if (!host) return null;
    if (!officeBatchTotals[kind] || officeBatchTotals[kind].host !== host) {
        officeBatchTotals[kind] = { host, ctrl: PltProgress.create(host) };
    }
    return officeBatchTotals[kind].ctrl;
}

function officeBatchUpdateTotal(kind) {
    const items = officeBatchItems[kind];
    const ctrl = officeBatchTotalCtrl(kind);
    if (!ctrl || items.length === 0) return;
    let sum = 0, finished = 0, failed = 0;
    items.forEach(it => {
        if (it.status === 'done') { sum += 100; finished++; }
        else if (it.status === 'error') { sum += 100; finished++; failed++; }
        else sum += it.percent || 0;
    });
    ctrl.show();
    ctrl.set(sum / items.length, `Đã xong ${finished}/${items.length} tệp (lỗi ${failed})`);
}

function officeBatchProgressCb(kind, item, labels) {
    return (info) => {
        item.percent = info.percent;
        const l = labels || {};
        if (info.phase === 'upload') item.text = l.upload || `Đang tải lên… ${Math.round((info.fraction || 0) * 100)}%`;
        else if (info.phase === 'process') item.text = l.process || 'Đang xử lý trên máy chủ…';
        else if (info.phase === 'download') item.text = l.download || 'Đang tải kết quả về…';
        else item.text = 'Hoàn tất';
        // Lúc 'done' của request, item vẫn chưa xong hẳn: chặn ở 99.
        if (info.phase === 'done') item.percent = 99;
        if (item.ctrl && item.status === 'running') item.ctrl.set(item.percent, item.text);
        officeBatchUpdateTotal(kind);
    };
}

async function officeBatchErrorFromResponse(res, fallback) {
    let msg = fallback;
    try {
        const j = await res.json();
        if (j.error) msg = j.error;
        if (j.stats && j.stats.errors && j.stats.errors.length) {
            msg += ' — ' + j.stats.errors.join('; ');
        }
    } catch (_) {}
    return msg;
}

async function officeWorkerPdf(kind, item) {
    const formData = new FormData();
    formData.append('file', item.file);
    const res = await PltProgress.request('/api/office/docx-to-pdf', {
        body: formData,
        expectedMs: PltProgress.estimateMs(item.file.size, { baseMs: 6000, msPerMB: 3000 }),
        onProgress: officeBatchProgressCb(kind, item)
    });
    if (!res.ok) {
        throw new Error(await officeBatchErrorFromResponse(res, 'Có lỗi xảy ra khi chuyển Word sang PDF'));
    }
    item.resultBlob = await res.blob();
    item.resultName = officeStem(item.file.name) + '.pdf';
}

async function officeWorkerScan(kind, item) {
    const formData = new FormData();
    formData.append('files', item.file);
    formData.append('dpi', item.opts.dpi || '150');
    formData.append('quality', item.opts.quality || '80');
    formData.append('gray', item.opts.gray ? 'true' : 'false');
    formData.append('png', item.opts.png ? 'true' : 'false');
    const res = await PltProgress.request('/api/office/pdf-to-scan', {
        body: formData,
        expectedMs: PltProgress.estimateMs(item.file.size, { baseMs: 6000, msPerMB: 4000 }),
        onProgress: officeBatchProgressCb(kind, item)
    });
    if (!res.ok) {
        throw new Error(await officeBatchErrorFromResponse(res, 'Có lỗi xảy ra khi chuyển PDF sang bản scan'));
    }
    item.resultBlob = await res.blob();
    item.resultName = officeStem(item.file.name) + '_scan.pdf';
}

async function officeToZipClientSide(item, extractMedia) {
    const stem = officeStem(item.file.name);
    if (extractMedia) {
        const zip = new JSZip();
        const docData = await zip.loadAsync(item.file);
        const outZip = new JSZip();
        let mediaCount = 0;
        for (const entryName of Object.keys(docData.files)) {
            const entry = docData.files[entryName];
            if (entry.dir) continue;
            const parts = entryName.replace(/\\/g, '/').split('/');
            if (parts.includes('media')) {
                mediaCount++;
                outZip.file(parts[parts.length - 1], await entry.async('blob'));
            }
        }
        if (mediaCount === 0) {
            const e = new Error('Không tìm thấy hình ảnh/media nào trong tài liệu này.');
            e.officeFinal = true;
            throw e;
        }
        item.resultBlob = await outZip.generateAsync({ type: 'blob' });
        item.resultName = `${stem}_media.zip`;
    } else {
        item.resultBlob = new Blob([item.file], { type: 'application/zip' });
        item.resultName = `${stem}.zip`;
    }
}

async function officeWorkerToZip(kind, item) {
    const extractMedia = !!(officeById('office-opt-extract-media') || {}).checked;
    const isLegacy = LEGACY_EXTS.includes(officeExtOf(item.file.name));
    if (!isLegacy && typeof JSZip !== 'undefined') {
        try {
            await officeToZipClientSide(item, extractMedia);
            item.percent = 100;
            item.text = 'Hoàn tất';
            return;
        } catch (clientErr) {
            if (clientErr && clientErr.officeFinal) throw clientErr;
            console.warn('Client-side conversion fallback to server API:', clientErr);
        }
    }
    const formData = new FormData();
    formData.append('files', item.file);
    formData.append('extract_media_only', extractMedia ? 'true' : 'false');
    const res = await PltProgress.request('/api/office/to-zip', {
        body: formData,
        expectedMs: PltProgress.estimateMs(item.file.size, { baseMs: 5000, msPerMB: 3000 }),
        onProgress: officeBatchProgressCb(kind, item)
    });
    if (!res.ok) {
        throw new Error(await officeBatchErrorFromResponse(res, 'Có lỗi xảy ra khi chuyển đổi'));
    }
    item.resultBlob = await res.blob();
    item.resultName = PltProgress.parseFilename(res.headers.get('Content-Disposition'), officeStem(item.file.name) + '.zip');
}

async function officeBatchRun(kind) {
    if (officeBatchRunning[kind]) return;
    const ui = OFFICE_BATCH_UI[kind];
    const items = officeBatchItems[kind];
    const btn = officeById(ui.run);
    const spinner = officeById(ui.spinner);
    const btnText = officeById(ui.btnText);
    const status = officeById(ui.status);
    const statsDiv = officeById('office-stats-to-zip');
    const statsText = officeById('office-stats-to-zip-text');
    const pendingNow = items.filter(i => i.status === 'pending');
    if (pendingNow.length === 0) return;

    if (kind === 'to-zip') {
        pendingNow.forEach(it => { it.batchSize = pendingNow.length; });
        if (statsDiv) statsDiv.style.display = 'none';
        hideOfficeError(kind);
    }
    if (ui.btnLabel === undefined && btnText) ui.btnLabel = btnText.innerText;

    officeBatchRunning[kind] = true;
    if (btn && kind === 'to-zip') btn.disabled = true;
    if (spinner) spinner.style.display = 'inline-block';
    if (btnText) btnText.innerText = ui.busyLabel;
    officeBatchRender(kind);

    let okCount = 0, errCount = 0;
    const worker = { 'to-zip': officeWorkerToZip, pdf: officeWorkerPdf, scan: officeWorkerScan }[kind];
    try {
        for (;;) {
            const item = officeBatchItems[kind].find(i => i.status === 'pending');
            if (!item) break;
            item.status = 'running';
            item.percent = 0;
            item.text = 'Đang xử lý…';
            if (status) status.innerText = `Đang chuyển ${item.file.name}...`;
            officeBatchRender(kind);
            officeBatchUpdateTotal(kind);
            try {
                await worker(kind, item);
                item.status = 'done';
                item.percent = 100;
                okCount++;
            } catch (err) {
                item.status = 'error';
                item.error = officeFriendlyError(err);
                errCount++;
            }
            officeBatchRender(kind);
            officeBatchUpdateTotal(kind);
            if (item.status === 'done' && item.batchSize === 1) {
                triggerDownloadBlob(item.resultBlob, item.resultName);
            }
        }
    } finally {
        officeBatchRunning[kind] = false;
        if (spinner) spinner.style.display = 'none';
        if (btnText) btnText.innerText = ui.btnLabel !== undefined ? ui.btnLabel : btnText.innerText;
        if (btn) btn.disabled = false;
        officeBatchRender(kind);
        const total = officeBatchItems[kind].length;
        if (status) {
            status.innerText = errCount > 0
                ? `Xong ${okCount}/${okCount + errCount} tệp, ${errCount} tệp lỗi`
                : `Đã xử lý ${okCount} tệp`;
        }
        if (kind === 'to-zip' && statsDiv && statsText && okCount > 0) {
            statsDiv.style.display = 'block';
            statsText.innerHTML = `Đã chuyển đổi thành công <strong>${okCount}</strong> tệp tin` +
                (errCount ? `, <strong>${errCount}</strong> tệp lỗi` : '') + '.';
        }
        if (errCount > 0 && total > 1) {
            showOfficeError(kind, `${errCount} tệp xử lý lỗi. Xem chi tiết ở từng dòng.`);
        }
    }
}

function officeBatchFind(kind, id) {
    return officeBatchItems[kind].find(i => i.id === id);
}

function officeBatchDownloadOne(kind, id) {
    const item = officeBatchFind(kind, id);
    if (item && item.resultBlob) triggerDownloadBlob(item.resultBlob, item.resultName);
}

async function officeBatchDownloadAll(kind) {
    const ui = OFFICE_BATCH_UI[kind];
    const doneItems = officeBatchItems[kind].filter(i => i.status === 'done' && i.resultBlob);
    if (doneItems.length === 0) return;
    const btnAll = officeById(ui.downloadAll);
    const ctrl = officeBatchTotalCtrl(kind);
    const fd = new FormData();
    let totalSize = 0;
    doneItems.forEach(it => {
        fd.append('files', it.resultBlob, it.resultName);
        totalSize += it.resultBlob.size;
    });
    fd.append('name', ui.bundleName);
    if (btnAll) btnAll.disabled = true;
    hideOfficeError(kind);
    try {
        const res = await PltProgress.request('/api/office/bundle', {
            body: fd,
            expectedMs: PltProgress.estimateMs(totalSize, { baseMs: 2000, msPerMB: 500 }),
            onProgress: (info) => { if (ctrl) ctrl.update(info, { upload: 'Đang đóng gói… ' + Math.round((info.fraction || 0) * 100) + '%', process: 'Đang đóng gói…' }); }
        });
        if (!res.ok) {
            throw new Error(await officeBatchErrorFromResponse(res, 'Không thể đóng gói các tệp kết quả'));
        }
        const blob = await res.blob();
        const name = PltProgress.parseFilename(res.headers.get('Content-Disposition'), ui.bundleName);
        triggerDownloadBlob(blob, name);
        if (ctrl) ctrl.done(`Đã tải ${name} (${formatFileSize(blob.size)})`);
    } catch (err) {
        if (ctrl) ctrl.fail('Đóng gói thất bại');
        showOfficeError(kind, officeFriendlyError(err));
    } finally {
        if (btnAll) btnAll.disabled = false;
    }
}

function officeBatchClear(kind) {
    if (officeBatchRunning[kind]) return;
    officeBatchItems[kind] = [];
    officeBatchRender(kind);
    hideOfficeError(kind);
    const totals = officeBatchTotals[kind];
    if (totals && totals.host) totals.host.innerHTML = '';
    delete officeBatchTotals[kind];
}

function officeBatchRemove(kind, id) {
    const item = officeBatchFind(kind, id);
    if (!item || item.status === 'running') return;
    officeBatchItems[kind] = officeBatchItems[kind].filter(i => i.id !== id);
    officeBatchRender(kind);
    officeBatchUpdateTotal(kind);
}

function officeBatchBindUI(kind) {
    const ui = OFFICE_BATCH_UI[kind];
    const input = officeById(ui.input);
    const dropzone = officeById(ui.dropzone);
    const btnAll = officeById(ui.downloadAll);
    const btnClear = officeById(ui.clear);
    if (!input) return false;

    input.addEventListener('change', (e) => {
        officeBatchAdd(kind, e.target.files);
        input.value = '';
    });
    if (dropzone) {
        dropzone.addEventListener('dragover', (e) => {
            e.preventDefault();
            dropzone.style.borderColor = ui.hoverColor;
        });
        dropzone.addEventListener('dragleave', (e) => {
            e.preventDefault();
            dropzone.style.borderColor = ui.borderColor;
        });
        dropzone.addEventListener('drop', (e) => {
            e.preventDefault();
            dropzone.style.borderColor = ui.borderColor;
            if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
                officeBatchAdd(kind, e.dataTransfer.files);
            }
        });
    }
    if (btnAll) btnAll.addEventListener('click', () => officeBatchDownloadAll(kind));
    if (btnClear && kind !== 'to-zip') btnClear.addEventListener('click', () => officeBatchClear(kind));
    return true;
}


// ── TAB 1: OFFICE ➔ ZIP ─────────────────────────────────────────────────────

function initOfficeToZipListeners() {
    const btnConvert = officeById('btn-office-convert-to-zip');
    if (!btnConvert) return;
    if (!officeBatchBindUI('to-zip')) return;
    btnConvert.addEventListener('click', runOfficeToZipConversion);
}

function handleOfficeToZipFiles(newFiles) {
    officeBatchAdd('to-zip', newFiles);
}

function removeOfficeToZipFile(id) {
    officeBatchRemove('to-zip', id);
}

function clearOfficeToZipList() {
    officeBatchClear('to-zip');
}

function runOfficeToZipConversion() {
    return officeBatchRun('to-zip');
}


// ── TAB 2: ZIP ➔ OFFICE ─────────────────────────────────────────────────────

function initZipToOfficeListeners() {
    const input = document.getElementById('office-to-doc-input');
    const dropzone = document.getElementById('office-to-doc-dropzone');
    const btnConvert = document.getElementById('btn-office-convert-to-doc');

    if (!input || !dropzone || !btnConvert) return;

    input.addEventListener('change', (e) => {
        handleZipToDocFiles(e.target.files);
        input.value = '';
    });

    dropzone.addEventListener('dragover', (e) => {
        e.preventDefault();
        dropzone.style.borderColor = 'var(--accent4)';
    });

    dropzone.addEventListener('dragleave', (e) => {
        e.preventDefault();
        dropzone.style.borderColor = 'rgba(245, 158, 11, 0.45)';
    });

    dropzone.addEventListener('drop', (e) => {
        e.preventDefault();
        dropzone.style.borderColor = 'rgba(245, 158, 11, 0.45)';
        if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
            handleZipToDocFiles(e.dataTransfer.files);
        }
    });

    btnConvert.addEventListener('click', runZipToOfficeConversion);
}

async function handleZipToDocFiles(newFiles) {
    const validList = [];

    for (let i = 0; i < newFiles.length; i++) {
        const f = newFiles[i];
        if (f.name.toLowerCase().endsWith('.zip')) {
            if (!zipToDocFiles.some(existing => existing.file.name === f.name && existing.file.size === f.size)) {
                validList.push({
                    file: f,
                    detectedType: 'Đang kiểm tra...',
                    suggestedExt: '.docx',
                    isNested: false
                });
            }
        }
    }

    if (validList.length === 0 && newFiles.length > 0) {
        showOfficeError('to-doc', 'Vui lòng chọn tệp tin định dạng .zip');
        return;
    }

    hideOfficeError('to-doc');
    zipToDocFiles = zipToDocFiles.concat(validList);
    renderZipToDocFileList();

    for (let i = 0; i < validList.length; i++) {
        const item = validList[i];
        await inspectZipOnClient(item);
        renderZipToDocFileList();
    }
}

async function inspectZipOnClient(item) {
    if (typeof JSZip === 'undefined') {
        item.detectedType = 'Tự động';
        return;
    }

    try {
        const zip = new JSZip();
        const zipData = await zip.loadAsync(item.file);
        const entries = Object.keys(zipData.files).map(name => name.replace(/\\/g, '/'));

        const partsList = entries.filter(e => !zipData.files[e].dir).map(e => e.split('/'));
        const firstParts = new Set(partsList.filter(p => p.length > 1).map(p => p[0]));
        let prefix = '';
        if (firstParts.size === 1 && partsList.every(p => p.length > 1)) {
            prefix = Array.from(firstParts)[0] + '/';
            item.isNested = true;
        }

        const unwrapped = entries.map(e => prefix ? (e.startsWith(prefix) ? e.slice(prefix.length) : e) : e);

        const hasWord = unwrapped.some(e => e.startsWith('word/') || e === 'word');
        const hasExcel = unwrapped.some(e => e.startsWith('xl/') || e === 'xl');
        const hasPPT = unwrapped.some(e => e.startsWith('ppt/') || e === 'ppt');
        const hasMacros = unwrapped.some(e => e.includes('vbaProject.bin'));

        if (hasWord) {
            item.detectedType = 'Word';
            item.suggestedExt = hasMacros ? '.docm' : '.docx';
        } else if (hasExcel) {
            item.detectedType = 'Excel';
            item.suggestedExt = hasMacros ? '.xlsm' : '.xlsx';
        } else if (hasPPT) {
            item.detectedType = 'PowerPoint';
            item.suggestedExt = hasMacros ? '.pptm' : '.pptx';
        } else {
            item.detectedType = 'Word';
            item.suggestedExt = '.docx';
        }
    } catch (e) {
        item.detectedType = 'Không xác định';
        item.suggestedExt = '.docx';
    }
}

function renderZipToDocFileList() {
    const container = document.getElementById('office-to-doc-file-list');
    const btnConvert = document.getElementById('btn-office-convert-to-doc');
    const btnClear = document.getElementById('btn-office-clear-to-doc');
    const statusLabel = document.getElementById('office-status-to-doc');
    const statsDiv = document.getElementById('office-stats-to-doc');

    if (statsDiv) statsDiv.style.display = 'none';

    if (!container) return;
    container.innerHTML = '';

    if (zipToDocFiles.length === 0) {
        btnConvert.disabled = true;
        btnClear.style.display = 'none';
        statusLabel.innerText = 'Chưa chọn tệp';
        return;
    }

    btnConvert.disabled = false;
    btnClear.style.display = 'inline-block';
    statusLabel.innerText = `Đã chọn ${zipToDocFiles.length} tệp ZIP`;

    zipToDocFiles.forEach((item, index) => {
        const file = item.file;
        const div = document.createElement('div');
        div.style.cssText = 'display: flex; align-items: center; justify-content: space-between; padding: 10px 14px; background: var(--surface2); border: 1px solid var(--border); border-radius: 8px; font-size: 0.85rem; flex-wrap: wrap; gap: 8px;';

        let badgeColor = '#3b82f6';
        let badgeIcon = 'bi-file-earmark-word';
        if (item.detectedType === 'Excel') {
            badgeColor = '#10b981';
            badgeIcon = 'bi-file-earmark-excel';
        } else if (item.detectedType === 'PowerPoint') {
            badgeColor = '#f97316';
            badgeIcon = 'bi-file-earmark-ppt';
        }

        const nestedBadge = item.isNested ? `<span style="background: rgba(245,158,11,0.18); color: var(--accent4); border: 1px solid rgba(245,158,11,0.3); border-radius: 4px; padding: 1px 6px; font-size: 0.72rem; font-weight: 500;" title="Phát hiện tệp bị bọc trong thư mục lồng (thường do nén bằng Windows)"><i class="bi bi-layers"></i> Tự sửa lồng thư mục</span>` : '';

        div.innerHTML = `
            <div style="display: flex; align-items: center; gap: 10px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; min-width: 240px;">
                <span style="font-size: 1.1rem; color: var(--accent4);"><i class="bi bi-file-earmark-zip"></i></span>
                <span style="font-weight: 500; color: var(--text); overflow: hidden; text-overflow: ellipsis;">${escapeHtml(file.name)}</span>
                <span style="background: ${badgeColor}22; color: ${badgeColor}; border: 1px solid ${badgeColor}44; border-radius: 4px; padding: 1px 6px; font-size: 0.72rem; font-weight: 600;">
                    <i class="bi ${badgeIcon}"></i> ${item.detectedType} (${item.suggestedExt})
                </span>
                ${nestedBadge}
                <span style="color: var(--text-muted); font-size: 0.78rem;">(${formatFileSize(file.size)})</span>
            </div>
            <button type="button" onclick="removeZipToDocFile(${index})" style="background: transparent; border: none; color: var(--danger); cursor: pointer; padding: 4px 8px; font-size: 0.9rem;" title="Xóa tệp">
                <i class="bi bi-x-circle"></i>
            </button>
        `;
        container.appendChild(div);
    });
}

function removeZipToDocFile(index) {
    zipToDocFiles.splice(index, 1);
    renderZipToDocFileList();
}

function clearOfficeToDocList() {
    zipToDocFiles = [];
    renderZipToDocFileList();
    hideOfficeError('to-doc');
}

async function runZipToOfficeConversion() {
    if (zipToDocFiles.length === 0) return;

    const btn = document.getElementById('btn-office-convert-to-doc');
    const spinner = document.getElementById('office-spinner-to-doc');
    const btnText = document.getElementById('office-btn-text-to-doc');
    const targetFormat = document.getElementById('office-target-format').value;
    const autoFlatten = document.getElementById('office-opt-auto-flatten').checked;
    const statsDiv = document.getElementById('office-stats-to-doc');
    const statsText = document.getElementById('office-stats-to-doc-text');

    hideOfficeError('to-doc');
    if (statsDiv) statsDiv.style.display = 'none';

    btn.disabled = true;
    spinner.style.display = 'inline-block';
    btnText.innerText = 'Đang chuyển đổi...';

    // Nếu chọn định dạng cũ (.doc, .xls, .ppt): bắt buộc dùng server COM
    const isLegacyTarget = ['doc', 'xls', 'ppt'].includes(targetFormat);

    // Nếu chuyển sang định dạng mới (.docx, .xlsx, .pptx) và có JSZip trên client, xử lý trực tiếp
    if (!isLegacyTarget && typeof JSZip !== 'undefined') {
        try {
            await convertZipToOfficeClientSide(zipToDocFiles, targetFormat, autoFlatten, statsDiv, statsText);
            btn.disabled = false;
            spinner.style.display = 'none';
            btnText.innerText = '🚀 Chuyển sang tài liệu Office';
            return;
        } catch (clientErr) {
            console.warn('Client-side zip to office fallback to server API:', clientErr);
        }
    }

    const formData = new FormData();
    zipToDocFiles.forEach(item => {
        formData.append('files', item.file);
    });
    formData.append('target_format', targetFormat);
    formData.append('auto_flatten', autoFlatten ? 'true' : 'false');

    if (officeToDocHideTimer) { clearTimeout(officeToDocHideTimer); officeToDocHideTimer = null; }
    const prog = PltProgress.create('office-to-doc-progress');
    try {
        const totalSize = zipToDocFiles.reduce((n, it) => n + it.file.size, 0);
        const response = await PltProgress.request('/api/office/to-office', {
            body: formData,
            expectedMs: PltProgress.estimateMs(totalSize, { baseMs: 4000, msPerMB: 2000 }),
            onProgress: (info) => prog.update(info)
        });

        if (!response.ok) {
            let errorMsg = 'Có lỗi xảy ra khi chuyển đổi sang Office';
            try {
                const errJson = await response.json();
                if (errJson.error) errorMsg = errJson.error;
                if (errJson.stats && errJson.stats.errors && errJson.stats.errors.length > 0) {
                    errorMsg += ': ' + errJson.stats.errors.join('; ');
                }
            } catch (_) {}
            prog.fail('Thất bại');
            showOfficeError('to-doc', errorMsg);
            return;
        }

        const statsHeader = response.headers.get('X-Office-Stats');
        let stats = null;
        if (statsHeader) {
            try { stats = JSON.parse(statsHeader); } catch (_) {}
        }

        const blob = await response.blob();
        const downloadFilename = PltProgress.parseFilename(response.headers.get('Content-Disposition'), 'converted_document.docx');

        triggerDownloadBlob(blob, downloadFilename);

        if (statsDiv && statsText) {
            statsDiv.style.display = 'block';
            let summary = `Đã chuyển đổi thành công <strong>${stats ? stats.success : zipToDocFiles.length}</strong> tệp tin.`;
            if (stats && stats.items && stats.items.length > 0) {
                const names = stats.items.map(it => `<code>${it.converted}</code>`).join(', ');
                summary += ` Kết quả: ${names}`;
            }
            statsText.innerHTML = summary;
        }

    } catch (err) {
        let msg = err.message;
        if (msg.includes('Failed to fetch') || msg.includes('NetworkError')) {
            msg = 'Không thể kết nối đến máy chủ PLT Process (server chưa khởi động hoặc bị ngắt kết nối). Vui lòng kiểm tra và chạy file START.cmd trên máy tính!';
        }
        prog.fail('Thất bại');
        showOfficeError('to-doc', msg);
    } finally {
        officeToDocHideTimer = setTimeout(() => { officeToDocHideTimer = null; prog.hide(); }, 1500);
        btn.disabled = false;
        spinner.style.display = 'none';
        btnText.innerText = '🚀 Chuyển sang tài liệu Office';
    }
}

/**
 * Xử lý chuyển đổi ZIP sang Office ngay trên Client bằng JSZip
 */
async function convertZipToOfficeClientSide(items, targetFormat, autoFlatten, statsDiv, statsText) {
    const results = [];

    for (let i = 0; i < items.length; i++) {
        const item = items[i];
        const file = item.file;
        const baseName = file.name.replace(/\.zip$/i, "");
        const zip = new JSZip();
        const zipData = await zip.loadAsync(file);

        let finalExt = targetFormat !== 'auto' ? `.${targetFormat}` : item.suggestedExt;

        let outBlob = null;
        if (autoFlatten && item.isNested) {
            // Làm phẳng thư mục lồng
            const cleanZip = new JSZip();
            const entries = Object.keys(zipData.files);
            const prefix = entries[0].split('/')[0] + '/';

            for (const name of entries) {
                const entry = zipData.files[name];
                if (entry.dir) continue;
                if (name.startsWith(prefix)) {
                    const cleanName = name.slice(prefix.length);
                    if (cleanName) {
                        const content = await entry.async('blob');
                        cleanZip.file(cleanName, content);
                    }
                }
            }
            outBlob = await cleanZip.generateAsync({ type: 'blob' });
        } else {
            outBlob = file;
        }

        results.push({
            name: `${baseName}${finalExt}`,
            blob: outBlob
        });
    }

    if (results.length === 1) {
        triggerDownloadBlob(results[0].blob, results[0].name);
        if (statsDiv && statsText) {
            statsDiv.style.display = 'block';
            statsText.innerHTML = `Đã chuyển đổi thành công tệp: <code>${results[0].name}</code> (${formatFileSize(results[0].blob.size)})`;
        }
    } else {
        const masterZip = new JSZip();
        for (const res of results) {
            masterZip.file(res.name, res.blob);
        }
        const masterBlob = await masterZip.generateAsync({ type: 'blob' });
        const batchName = 'converted_office_documents.zip';
        triggerDownloadBlob(masterBlob, batchName);

        if (statsDiv && statsText) {
            statsDiv.style.display = 'block';
            statsText.innerHTML = `Đã chuyển đổi thành công <strong>${results.length}</strong> tệp tin. Tải về: <code>${batchName}</code>`;
        }
    }
}


// ── TIỆN ÍCH HIỂN THỊ LỖI ───────────────────────────────────────────────────

function officeErrorBox(pane) {
    const id = OFFICE_BATCH_UI[pane] ? OFFICE_BATCH_UI[pane].error : 'office-error-to-doc';
    return document.getElementById(id);
}

function showOfficeError(pane, message) {
    const errBox = officeErrorBox(pane);
    if (errBox) {
        errBox.innerHTML = `<strong>⚠️ Lỗi:</strong> ${escapeHtml(message)}`;
        errBox.style.display = 'block';
    }
}

function hideOfficeError(pane) {
    const errBox = officeErrorBox(pane);
    if (errBox) {
        errBox.style.display = 'none';
    }
}

function escapeHtml(str) {
    return String(str).replace(/&/g, '&amp;')
                      .replace(/</g, '&lt;')
                      .replace(/>/g, '&gt;')
                      .replace(/"/g, '&quot;')
                      .replace(/'/g, '&#039;');
}


// ── WORD ➔ PDF ──────────────────────────────────────────────────────────────

function initDocxToPdfListeners() {
    const input = document.getElementById('office-pdf-input');
    const btn = document.getElementById('btn-office-docx-to-pdf');

    if (!input || !btn) return;

    btn.addEventListener('click', () => input.click());
    officeBatchBindUI('pdf');
}

function showDocxToPdfError(message) {
    showOfficeError('pdf', message);
}

function runDocxToPdf(files) {
    officeBatchAdd('pdf', Array.isArray(files) ? files : [files]);
}


// ── PDF ➔ SCAN ──────────────────────────────────────────────────────────────

function initPdfToScanListeners() {
    const input = document.getElementById('office-scan-input');
    const btn = document.getElementById('btn-office-pdf-to-scan');

    if (!input || !btn) return;

    btn.addEventListener('click', () => input.click());
    officeBatchBindUI('scan');
}

function showPdfToScanError(message) {
    showOfficeError('scan', message);
}

function runPdfToScan(files) {
    officeBatchAdd('scan', files);
}


// ── TỰ ĐỘNG KHỞI CHẠY KHI DOM SẴN SÀNG ─────────────────────────────────────

document.addEventListener('DOMContentLoaded', () => {
    initOfficeToZipListeners();
    initZipToOfficeListeners();
    initDocxToPdfListeners();
    initPdfToScanListeners();
});

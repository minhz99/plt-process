/**
 * POLYTEE Tools - Word Document Translator Module
 * Dịch thuật tài liệu Word (.docx, .docm, .doc): dịch theo lô, có tiến trình, huỷ và chạy tiếp.
 */

let selectedWordFile = null;
let extractedSegments = [];
let wtJob = null;           // AbortController của việc đang chạy
const WT_BATCH = 60;

// ── KHỞI TẠO & CHUYỂN TAB ──────────────────────────────────────────────────

function switchTranslateTab(tab) {
    const btnAuto = document.getElementById('btn-trans-mode-auto');
    const btnManual = document.getElementById('btn-trans-mode-manual');
    const paneAuto = document.getElementById('trans-pane-auto');
    const paneManual = document.getElementById('trans-pane-manual');

    if (!btnAuto || !btnManual || !paneAuto || !paneManual) return;

    const auto = tab === 'auto';
    [[btnAuto, auto], [btnManual, !auto]].forEach(([btn, active]) => {
        btn.setAttribute('aria-selected', String(active));
        btn.tabIndex = active ? 0 : -1;
    });
    paneAuto.style.display = auto ? '' : 'none';
    paneManual.style.display = auto ? 'none' : '';
}

function wtTabKeydown(event) {
    const tabs = ['auto', 'manual'];
    const current = tabs.indexOf(String(event.target.id).replace('btn-trans-mode-', ''));
    if (current === -1) return;
    const next = { ArrowLeft: 1 - current, ArrowRight: 1 - current, Home: 0, End: 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    switchTranslateTab(tabs[next]);
    document.getElementById('btn-trans-mode-' + tabs[next]).focus();
}

function swapTranslateLanguages() {
    if (wtJob) return;
    const srcSel = document.getElementById('trans-src-lang');
    const tgtSel = document.getElementById('trans-tgt-lang');
    if (!srcSel || !tgtSel) return;

    const srcVal = srcSel.value;
    const tgtVal = tgtSel.value;

    if (srcVal !== 'auto') {
        srcSel.value = tgtVal;
        tgtSel.value = srcVal;
        wtLanguageChanged();
    }
}

// Đổi ngôn ngữ: bỏ bản dịch máy cũ, giữ chữ người dùng đã gõ.
function wtLanguageChanged() {
    if (!extractedSegments.length) return;
    syncInputsToMemory();
    extractedSegments.forEach(seg => {
        if (seg.machine) {
            seg.translated = '';
            seg.machine = false;
        }
    });
    wtHideWarning();
    const success = document.getElementById('trans-success-auto');
    if (success) success.style.display = 'none';
    renderBilingualTable(extractedSegments);
}

function formatBytes(bytes) {
    if (bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i];
}

function triggerDownload(blob, filename) {
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => window.URL.revokeObjectURL(url), 1000);
}


// ── CHỌN TỆP WORD ──────────────────────────────────────────────────────────

function initWordTranslateListeners() {
    const input = document.getElementById('trans-file-input');
    const dropzone = document.getElementById('trans-dropzone');

    if (!input || !dropzone) return;

    ['trans-src-lang', 'trans-tgt-lang'].forEach(id => {
        const sel = document.getElementById(id);
        if (sel) sel.addEventListener('change', wtLanguageChanged);
    });

    input.addEventListener('change', (e) => {
        if (e.target.files && e.target.files.length > 0) {
            handleSelectedWordFile(e.target.files[0]);
        }
        input.value = '';
    });

    dropzone.addEventListener('dragover', (e) => {
        e.preventDefault();
    });

    dropzone.addEventListener('drop', (e) => {
        e.preventDefault();
        if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
            handleSelectedWordFile(e.dataTransfer.files[0]);
        }
    });
}

function handleSelectedWordFile(file) {
    const ext = '.' + file.name.split('.').pop().toLowerCase();
    if (!['.docx', '.doc', '.docm'].includes(ext)) {
        showTranslateError('Vui lòng chọn tệp Word hợp lệ (.docx, .doc, .docm)');
        return;
    }

    hideTranslateError();
    wtReset();
    selectedWordFile = file;

    // Cập nhật giao diện thông tin file
    document.getElementById('trans-dropzone').style.display = 'none';
    const fileCard = document.getElementById('trans-selected-file');
    fileCard.style.display = 'flex';
    document.getElementById('trans-filename').innerText = file.name;
    document.getElementById('trans-filesize').innerText = formatBytes(file.size);

    document.getElementById('btn-trans-run-auto').disabled = false;
    document.getElementById('btn-trans-extract').disabled = false;
    document.getElementById('trans-status-auto').innerText = 'Sẵn sàng dịch';
}

function clearSelectedWordFile() {
    selectedWordFile = null;
    wtReset();

    document.getElementById('trans-dropzone').style.display = 'block';
    document.getElementById('trans-selected-file').style.display = 'none';

    document.getElementById('btn-trans-run-auto').disabled = true;
    document.getElementById('btn-trans-extract').disabled = true;
    document.getElementById('trans-status-auto').innerText = 'Chưa chọn tệp';
    hideTranslateError();
}

// Huỷ việc đang chạy và xoá mọi dữ liệu của tệp cũ.
function wtReset() {
    if (wtJob) {
        wtJob.abort();
        wtJob = null;
        wtSetBusy(false);
    }
    extractedSegments = [];
    wtShowTable(false);
    ['trans-numeric-banner', 'trans-success-auto',
        'trans-progress-container', 'trans-tag-note'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.style.display = 'none';
    });
    wtHideWarning();
}


// ── HÀM THUẦN ───────────────────────────────────────────────────────────────

function wtParseCsv(text) {
    let s = String(text || '').replace(/^\uFEFF/, '');
    let delimiter = '';
    const sep = /^sep=(.)(\r\n|\r|\n|$)/i.exec(s);
    if (sep) {
        delimiter = sep[1];
        s = s.slice(sep[0].length);
    } else {
        const counts = { ',': 0, ';': 0, '\t': 0 };
        let quoted = false;
        for (const c of s) {
            if (c === '"') quoted = !quoted;
            else if (!quoted && (c === '\n' || c === '\r')) break;
            else if (!quoted && c in counts) counts[c] += 1;
        }
        delimiter = Object.keys(counts).reduce((best, c) => (counts[c] > counts[best] ? c : best), ',');
    }

    const rows = [];
    let row = [];
    let cell = '';
    let quoted = false;
    const endRow = () => {
        row.push(cell);
        if (row.some(value => value !== '')) rows.push(row);
        row = [];
        cell = '';
    };
    for (let i = 0; i < s.length; i++) {
        const c = s[i];
        if (quoted) {
            if (c !== '"') cell += c;
            else if (s[i + 1] === '"') { cell += '"'; i++; }
            else quoted = false;
        } else if (c === '"' && cell === '') {
            quoted = true;
        } else if (c === delimiter) {
            row.push(cell);
            cell = '';
        } else if (c === '\n' || c === '\r') {
            if (c === '\r' && s[i + 1] === '\n') i++;
            endRow();
        } else {
            cell += c;
        }
    }
    endRow();
    return rows;
}

function wtCsvRow(cells) {
    return cells.map(v => `"${String(v === null || v === undefined ? '' : v).replace(/"/g, '""')}"`).join(',');
}

function wtPendingTexts(segments) {
    const texts = new Set();
    segments.forEach(seg => {
        if (seg.translatable !== false && !(seg.translated || '').trim()) texts.add(seg.text);
    });
    return Array.from(texts);
}

// Phần lớn bản dịch máy giống hệt câu gốc (thường do chọn sai ngôn ngữ đích).
function wtMostlyUnchanged(segments) {
    const same = new Map();
    segments.forEach(seg => {
        const translated = (seg.translated || '').trim();
        if (seg.translatable !== false && seg.machine && translated) {
            same.set(seg.text, translated === seg.text.trim());
        }
    });
    const unchanged = Array.from(same.values()).filter(Boolean).length;
    return same.size >= 5 && unchanged >= 0.8 * same.size;
}

function wtChunk(list, size) {
    const chunks = [];
    for (let i = 0; i < list.length; i += size) chunks.push(list.slice(i, i + size));
    return chunks;
}


// ── CHẠY VIỆC & GỌI API ─────────────────────────────────────────────────────

// Mỗi lúc chỉ một nút chính: hiện bảng thì nút trích xuất lui về nút phụ.
function wtShowTable(visible) {
    const set = (id, prop, value) => {
        const el = document.getElementById(id);
        if (el) el.style[prop] = value;
    };
    set('trans-table-container', 'display', visible ? 'flex' : 'none');
    set('trans-pre-options', 'display', visible ? 'none' : '');
    const extract = document.getElementById('btn-trans-extract');
    if (extract) extract.className = visible ? 'btn-ghost' : 'btn-primary';
}

// PltProgress.bind không vẽ trạng thái không xác định, nên tự gắn class ở đây.
function wtProgress() {
    const progress = PltProgress.bind({container: 'trans-progress-container', bar: 'trans-progress-bar',
        percent: 'trans-progress-percent', text: 'trans-progress-text'});
    const box = document.getElementById('trans-progress-box');
    const bar = document.getElementById('trans-progress-bar');
    const { set, indeterminate } = progress;
    progress.set = (percent, text) => {
        box.classList.remove('is-indeterminate');
        set(percent, text);
    };
    progress.indeterminate = text => {
        box.classList.add('is-indeterminate');
        bar.style.animation = '';
        bar.style.width = '';
        indeterminate(text);
    };
    return progress;
}

function wtSetBusy(busy) {
    const set = (id, disabled) => {
        const el = document.getElementById(id);
        if (el) el.disabled = disabled;
    };
    set('btn-trans-run-auto', busy || !selectedWordFile);
    set('btn-trans-extract', busy || !selectedWordFile);
    ['btn-trans-suggest', 'btn-trans-apply', 'trans-src-lang', 'trans-tgt-lang'].forEach(id => set(id, busy));
    const cancel = document.getElementById('btn-trans-cancel');
    if (cancel) cancel.style.display = busy ? '' : 'none';

    const spinner = document.getElementById('trans-spinner-auto');
    if (spinner && !busy) spinner.style.display = 'none';
    if (!busy) {
        const label = (id, prop, value) => {
            const el = document.getElementById(id);
            if (el) el[prop] = value;
        };
        label('trans-btn-text-auto', 'innerText', 'Dịch toàn bộ & Tải file Word');
        label('btn-trans-extract', 'innerHTML', '<i class="bi bi-list-columns-reverse"></i> Trích xuất văn bản sang bảng');
        label('btn-trans-apply', 'innerHTML', '<i class="bi bi-file-earmark-check"></i> Tạo & Tải file Word đã dịch');
    }
}

async function wtRunJob(fn) {
    if (wtJob) return;
    const job = new AbortController();
    wtJob = job;
    hideTranslateError();
    wtHideWarning();
    const progress = wtProgress();
    progress.show();
    wtSetBusy(true);
    try {
        await fn(job.signal, progress);
    } catch (err) {
        if (wtJob !== job) return;
        if (err.name === 'AbortError') {
            const msg = 'Đã huỷ. Các câu đã dịch được giữ lại, bấm dịch để chạy tiếp.';
            const status = document.getElementById('trans-status-auto');
            if (status) status.innerText = msg;
            wtShowWarning(msg);
        } else {
            showTranslateError(err.message);
        }
    } finally {
        if (wtJob === job) {
            wtJob = null;
            progress.hide();
            wtSetBusy(false);
        }
    }
}

function cancelWordTranslation() {
    if (wtJob) wtJob.abort();
}

function wtCheckAborted(signal) {
    if (signal.aborted) {
        const err = new Error('aborted');
        err.name = 'AbortError';
        throw err;
    }
}

async function wtFetch(url, options) {
    let response;
    try {
        response = await fetch(url, options);
    } catch (err) {
        if (err.name === 'AbortError') throw err;
        throw new Error('Không thể kết nối đến máy chủ PLT Process. Vui lòng đảm bảo file START.cmd đang chạy!');
    }
    if (!response.ok) {
        let data = {};
        try {
            data = (await response.json()) || {};
        } catch (err) {
            if (err.name === 'AbortError') throw err;
        }
        const error = new Error(data.error || `Máy chủ báo lỗi (${response.status})`);
        error.status = response.status;
        error.data = data;
        throw error;
    }
    return response;
}

async function wtExtract(signal) {
    const formData = new FormData();
    formData.append('file', selectedWordFile);
    const response = await wtFetch('/api/translate/extract', { method: 'POST', body: formData, signal });
    const data = await response.json();
    wtCheckAborted(signal);
    extractedSegments = (data.segments || []).map(seg => ({ ...seg, machine: false }));
    renderBilingualTable(extractedSegments);
}

// Dịch các câu còn trống theo lô. progress(đã dịch được, đã xử lý, tổng).
async function wtTranslatePending(signal, progress) {
    syncInputsToMemory();
    const pending = wtPendingTexts(extractedSegments);
    const result = { total: pending.length, done: 0, failed: 0, error: '' };
    const srcLang = document.getElementById('trans-src-lang').value;
    const tgtLang = document.getElementById('trans-tgt-lang').value;
    progress(0, 0, result.total);

    for (const batch of wtChunk(pending, WT_BATCH)) {
        wtCheckAborted(signal);
        let data = null;
        try {
            const response = await wtFetch('/api/translate/suggest', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ texts: batch, src_lang: srcLang, tgt_lang: tgtLang }),
                signal
            });
            data = await response.json();
        } catch (err) {
            if (err.status !== 502) throw err;
            wtCheckAborted(signal);
            result.error = err.message;
            if (err.data && err.data.network) {
                result.failed += result.total - result.done;
                result.done = result.total;
                break;
            }
            result.failed += batch.length;
        }
        wtCheckAborted(signal);
        if (data) {
            wtFillTranslations(batch, data.translations || []);
            result.failed += (data.failed || []).length;
        }
        result.done += batch.length;
        progress(result.done - result.failed, result.done, result.total);
    }
    return result;
}

// Chỉ điền vào câu và ô đang trống.
function wtFillTranslations(texts, translations) {
    const found = new Map();
    texts.forEach((orig, i) => {
        if (translations[i]) found.set(orig, translations[i]);
    });
    extractedSegments.forEach(seg => {
        if (found.has(seg.text) && !(seg.translated || '').trim()) {
            seg.translated = found.get(seg.text);
            seg.machine = true;
        }
    });
    document.querySelectorAll('.trans-input-row').forEach(textarea => {
        const raw = textarea.getAttribute('data-text');
        if (found.has(raw) && !textarea.value.trim()) textarea.value = found.get(raw);
    });
}

async function wtApply(signal) {
    syncInputsToMemory();
    const translations = extractedSegments.map(seg => {
        let text = seg.translated || '';
        if (seg.translatable === false && !text.trim()) text = seg.text;
        return { id: seg.id, orig: seg.text, text };
    });

    const file = selectedWordFile;
    const formData = new FormData();
    formData.append('file', file);
    formData.append('translations', JSON.stringify(translations));
    const response = await wtFetch('/api/translate/apply', { method: 'POST', body: formData, signal });
    const blob = await response.blob();
    wtCheckAborted(signal);

    const name = PltProgress.parseFilename(response.headers.get('Content-Disposition'),
        `${file.name.replace(/\.[^/.]+$/, '')}_translated.docx`);
    triggerDownload(blob, name);
    return { name, size: blob.size };
}

function wtSameLanguage() {
    const src = document.getElementById('trans-src-lang').value;
    if (src !== document.getElementById('trans-tgt-lang').value) return false;
    showTranslateError('Ngôn ngữ nguồn đang trùng ngôn ngữ đích, hãy chọn lại.');
    return true;
}


// Hiện chung cảnh báo câu hỏng (nếu có) và cảnh báo bản dịch giống bản gốc.
function wtShowResultWarnings(failedMessage) {
    const messages = failedMessage ? [failedMessage] : [];
    if (wtMostlyUnchanged(extractedSegments)) {
        messages.push('Phần lớn câu dịch ra giống hệt bản gốc. Có thể tài liệu đã ở ngôn ngữ đích, hãy kiểm tra lại ngôn ngữ đích.');
    }
    if (messages.length) wtShowWarning(messages.join(' '));
}


// ── CHẾ ĐỘ 1: DỊCH TỰ ĐỘNG BẰNG GOOGLE DỊCH ────────────────────────────────

async function runAutoWordTranslation() {
    if (!selectedWordFile || wtJob || wtSameLanguage()) return;

    const successDiv = document.getElementById('trans-success-auto');
    if (successDiv) successDiv.style.display = 'none';

    await wtRunJob(async (signal, progress) => {
        document.getElementById('trans-spinner-auto').style.display = 'inline-block';
        document.getElementById('trans-btn-text-auto').innerText = 'Đang dịch...';
        document.getElementById('trans-status-auto').innerText = 'Đang dịch...';

        try {
            progress.set(0, 'Đang trích xuất văn bản...');
            if (!extractedSegments.length) await wtExtract(signal);
            if (!extractedSegments.length) throw new Error('Tài liệu không chứa văn bản nào để dịch');

            const result = await wtTranslatePending(signal, (ok, processed, total) => {
                progress.set(5 + (total ? 90 * processed / total : 90), `Đã dịch ${ok}/${total} câu`);
            });
            const needed = extractedSegments.filter(seg => seg.translatable !== false);
            if (needed.length && !needed.some(seg => (seg.translated || '').trim())) {
                throw new Error(result.error || 'Không dịch được câu nào, hãy thử lại sau.');
            }

            progress.set(95, 'Đang tạo file Word...');
            const file = await wtApply(signal);
            progress.set(100, 'Hoàn tất');
            document.getElementById('trans-status-auto').innerText = 'Đã xong';

            const detail = document.getElementById('trans-success-auto-detail');
            if (successDiv && detail) {
                successDiv.style.display = 'block';
                detail.textContent = `File Word đã được dịch và tải về: ${file.name} (${formatBytes(file.size)}).`;
            }
            const missing = wtPendingTexts(extractedSegments).length;
            wtShowResultWarnings(missing
                ? `Còn ${missing} câu chưa dịch được, đang giữ nguyên câu gốc trong file. Mở tab Tự biên tập song ngữ để sửa hoặc bấm dịch lại để thử tiếp.`
                : '');
        } catch (err) {
            if (err.name !== 'AbortError' && !signal.aborted) {
                document.getElementById('trans-status-auto').innerText = 'Chưa dịch được';
            }
            throw err;
        }
    });
}


// ── CHẾ ĐỘ 2: TỰ DỊCH & BIÊN TẬP SONG NGỮ ───────────────────────────────────

async function extractSegmentsFromWord() {
    if (!selectedWordFile) return;

    await wtRunJob(async (signal, progress) => {
        document.getElementById('btn-trans-extract').innerHTML =
            '<span class="spin"></span> Đang trích xuất...';
        progress.indeterminate('Đang trích xuất văn bản...');
        await wtExtract(signal);
    });
}

function renderBilingualTable(segments) {
    const container = document.getElementById('trans-table-container');
    const tbody = document.getElementById('trans-tbody');
    const textCountSpan = document.getElementById('trans-text-count');
    const rawCountSpan = document.getElementById('trans-total-raw-count');
    const numBadge = document.getElementById('trans-numeric-badge');
    const banner = document.getElementById('trans-numeric-banner');
    const bannerNumSpan = document.getElementById('trans-banner-num-count');

    if (!container || !tbody) return;

    tbody.innerHTML = '';

    const tagNote = document.getElementById('trans-tag-note');
    if (tagNote) tagNote.style.display = (segments || []).some(seg => seg.tagged) ? 'block' : 'none';

    if (!segments || segments.length === 0) {
        if (textCountSpan) textCountSpan.innerText = '0';
        if (rawCountSpan) rawCountSpan.innerText = '0';
        if (numBadge) numBadge.innerText = '0';
        tbody.innerHTML = `<tr><td colspan="3" class="hint">Tài liệu không chứa văn bản nào để trích xuất.</td></tr>`;
        wtShowTable(true);
        return;
    }

    if (rawCountSpan) rawCountSpan.innerText = segments.length;

    // Kiểm tra các tuỳ chọn toggle
    const isDedup = (document.getElementById('trans-dedup-toggle') || document.getElementById('trans-dedup-pre'))?.checked ?? true;
    const allowChk = document.getElementById('trans-allow-numeric') || document.getElementById('trans-allow-numeric-pre');
    const isAllowedNumeric = allowChk ? allowChk.checked : false;

    // Chuẩn bị danh sách hiển thị
    let displayList = [];
    if (isDedup) {
        const textMap = new Map();
        segments.forEach((seg) => {
            const key = seg.text.trim();
            if (!textMap.has(key)) {
                const item = {
                    displayId: displayList.length + 1,
                    primaryId: seg.id,
                    ids: [seg.id],
                    text: seg.text,
                    count: seg.count || 1,
                    translatable: seg.translatable,
                    translated: seg.translated || ''
                };
                textMap.set(key, item);
                displayList.push(item);
            } else {
                const existing = textMap.get(key);
                existing.ids.push(seg.id);
                if (existing.ids.length > existing.count) {
                    existing.count = existing.ids.length;
                }
                if (seg.translated && !existing.translated) {
                    existing.translated = seg.translated;
                }
            }
        });
    } else {
        displayList = segments.map((seg, idx) => ({
            displayId: idx + 1,
            primaryId: seg.id,
            ids: [seg.id],
            text: seg.text,
            count: 1,
            translatable: seg.translatable,
            translated: seg.translated || ''
        }));
    }

    let textCount = 0;
    let numericCount = 0;

    displayList.forEach((item) => {
        const tr = document.createElement('tr');
        const isNumeric = item.translatable === false;
        if (isNumeric) {
            tr.classList.add('is-numeric-row');
            numericCount += (isDedup ? item.count : 1);
            if (!item.translated) {
                item.translated = item.text;
            }
            if (!isAllowedNumeric) {
                tr.style.display = 'none';
            }
        } else {
            textCount += 1;
        }

        const tagBadge = isNumeric
            ? `<div class="hint"><i class="bi bi-hash"></i> Số / Ký hiệu</div>`
            : '';

        const repeatBadge = (isDedup && item.count > 1)
            ? `<div class="hint" title="Xuất hiện ${item.count} lần trong tài liệu"><i class="bi bi-layers"></i> x${item.count} chỗ</div>`
            : '';

        tr.innerHTML = `
            <td>
                <strong class="muted">${item.displayId}</strong>
                ${repeatBadge}
                ${tagBadge}
            </td>
            <td>${escapeHtml(item.text)}</td>
            <td>
                <textarea class="input trans-input-row" id="trans-input-${item.primaryId}" data-id="${item.primaryId}"
                    data-text="${escapeHtml(item.text)}" data-ids="${item.ids.join(',')}"
                    oninput="handleTranslationInput(this)"
                    rows="2" aria-label="Bản dịch câu ${item.displayId}"
                    placeholder="${isNumeric ? 'Giữ nguyên gốc' : 'Nhập bản dịch tại đây...'}">${escapeHtml(item.translated || '')}</textarea>
            </td>
        `;
        tbody.appendChild(tr);
    });

    if (textCountSpan) textCountSpan.innerText = isDedup ? displayList.filter(x => x.translatable).length : textCount;
    if (numBadge) numBadge.innerText = numericCount;
    if (bannerNumSpan) bannerNumSpan.innerText = numericCount;

    if (banner) {
        banner.style.display = (!isAllowedNumeric && numericCount > 0) ? 'flex' : 'none';
    }

    wtShowTable(true);
}

function syncInputsToMemory() {
    if (!extractedSegments || extractedSegments.length === 0) return;
    const byId = new Map(extractedSegments.map(seg => [seg.id, seg]));
    document.querySelectorAll('.trans-input-row').forEach(textarea => {
        wtSetFromTextarea(textarea, byId);
    });
}

// Chép chữ của một ô vào mọi câu nó đại diện (kèm cờ máy dịch).
function wtSetFromTextarea(textarea, byId) {
    const val = textarea.value;
    const segs = String(textarea.getAttribute('data-ids') || '').split(',')
        .map(x => byId.get(parseInt(x, 10))).filter(Boolean);
    const source = segs.find(seg => (seg.translated || '') === val);
    const machine = Boolean(source && source.machine);
    segs.forEach(seg => {
        seg.translated = val;
        seg.machine = machine;
    });
}

function handleTranslationInput(textarea) {
    const ids = String(textarea.getAttribute('data-ids') || '').split(',').map(x => parseInt(x, 10));
    extractedSegments.forEach(seg => {
        if (ids.includes(seg.id)) {
            seg.translated = textarea.value;
            seg.machine = false;
        }
    });
}

function syncDedupToggle(sourceEl) {
    const isDedup = sourceEl ? sourceEl.checked : true;
    const preChk = document.getElementById('trans-dedup-pre');
    const tbChk = document.getElementById('trans-dedup-toggle');
    if (preChk) preChk.checked = isDedup;
    if (tbChk) tbChk.checked = isDedup;
    if (!extractedSegments.length) return;

    syncInputsToMemory();
    renderBilingualTable(extractedSegments);
}

function syncNumericToggle(sourceEl) {
    const isAllowed = sourceEl ? sourceEl.checked : false;
    const preChk = document.getElementById('trans-allow-numeric-pre');
    const tbChk = document.getElementById('trans-allow-numeric');
    if (preChk) preChk.checked = isAllowed;
    if (tbChk) tbChk.checked = isAllowed;
    if (!extractedSegments.length) return;

    syncInputsToMemory();
    renderBilingualTable(extractedSegments);
}

function enableNumericRows() {
    const tbChk = document.getElementById('trans-allow-numeric');
    if (tbChk) {
        tbChk.checked = true;
        syncNumericToggle(tbChk);
    }
}

async function autoFillSuggestions() {
    if (!extractedSegments || extractedSegments.length === 0 || wtJob || wtSameLanguage()) return;

    syncInputsToMemory();
    if (!wtPendingTexts(extractedSegments).length) {
        hideTranslateError();
        wtShowWarning('Không còn câu trống cần dịch.');
        return;
    }

    await wtRunJob(async (signal, progress) => {
        const result = await wtTranslatePending(signal, (ok, processed, total) => {
            progress.set(total ? 100 * processed / total : 100, `Đã dịch ${ok}/${total} câu`);
        });
        let failedMessage = '';
        if (result.failed && result.failed >= result.total) {
            showTranslateError(result.error || 'Không dịch được câu nào, hãy thử lại sau.');
        } else if (result.failed) {
            failedMessage = `Còn ${result.failed} câu chưa dịch được, ô dịch đang để trống. Sửa tay hoặc bấm gợi ý lại để thử tiếp.`;
        }
        wtShowResultWarnings(failedMessage);
    });
}

function exportBilingualCSV() {
    if (!extractedSegments || extractedSegments.length === 0) return;

    syncInputsToMemory();

    const isDedup = (document.getElementById('trans-dedup-toggle') || document.getElementById('trans-dedup-pre'))?.checked ?? true;

    // Tạo CSV có UTF-8 BOM để Excel hiển thị đúng tiếng Việt
    const rows = [['STT', 'Van_Ban_Goc', 'Ban_Dich', 'So_Lan']];

    if (isDedup) {
        const textMap = new Map();
        extractedSegments.forEach(seg => {
            const k = seg.text.trim();
            if (!textMap.has(k)) {
                textMap.set(k, { text: seg.text, trans: seg.translated || '', count: 1 });
            } else {
                textMap.get(k).count++;
            }
        });

        let idx = 1;
        textMap.forEach((val) => rows.push([idx++, val.text, val.trans, val.count]));
    } else {
        extractedSegments.forEach((seg, idx) => rows.push([idx + 1, seg.text, seg.translated || '', 1]));
    }

    const csvContent = '\uFEFF' + rows.map(wtCsvRow).join('\r\n') + '\r\n';
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const filename = `${selectedWordFile ? selectedWordFile.name.replace(/\.[^/.]+$/, "") : 'document'}_song_ngu.csv`;
    triggerDownload(blob, filename);
}

function importBilingualCSV(event) {
    const file = event.target.files[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = function(e) {
        const text = String(e.target.result || '');
        let rows = wtParseCsv(text);
        let origCol = 1;
        let transCol = 2;
        if (rows.length && rows[0].includes('Van_Ban_Goc')) {
            origCol = rows[0].indexOf('Van_Ban_Goc');
            if (rows[0].includes('Ban_Dich')) transCol = rows[0].indexOf('Ban_Dich');
            rows = rows.slice(1);
        }

        const squash = s => String(s || '').replace(/\s+/g, ' ').trim();
        const bare = s => squash(String(s || '').replace(/[<＜〈]\s*[\/／]?\s*\d+\s*[>＞〉]/g, ''));
        const exact = new Map();
        const loose = new Map();
        rows.forEach(row => {
            const orig = row[origCol];
            const trans = row[transCol];
            if (!orig || !trans || !trans.trim()) return;
            exact.set(squash(orig), trans);
            loose.set(bare(orig), trans);
        });

        syncInputsToMemory();
        const filled = new Set();
        extractedSegments.forEach(seg => {
            const trans = exact.has(squash(seg.text)) ? exact.get(squash(seg.text)) : loose.get(bare(seg.text));
            if (trans === undefined) return;
            seg.translated = trans;
            seg.machine = false;
            filled.add(seg.text);
        });
        event.target.value = '';
        renderBilingualTable(extractedSegments);

        let message = filled.size
            ? `Đã nhập bản dịch cho ${filled.size} câu từ CSV.`
            : 'Không câu nào trong CSV khớp với văn bản gốc.';
        if (text.includes('\uFFFD')) {
            message += ' Tệp có ký tự bị lỗi, hãy lưu lại dạng "CSV UTF-8" rồi nhập lại.';
        }
        hideTranslateError();
        wtShowWarning(message);
    };
    reader.readAsText(file, 'UTF-8');
}

async function applyManualTranslations() {
    if (!selectedWordFile || !extractedSegments || extractedSegments.length === 0) return;

    await wtRunJob(async (signal, progress) => {
        document.getElementById('btn-trans-apply').innerHTML =
            '<span class="spin"></span> Đang tạo file Word...';
        progress.indeterminate('Đang tạo file Word từ bản dịch...');
        await wtApply(signal);
    });
}


// ── TIỆN ÍCH HIỂN THỊ LỖI ───────────────────────────────────────────────────

function showTranslateError(message) {
    const errBox = document.getElementById('trans-error');
    if (errBox) {
        errBox.innerHTML = escapeHtml(message);
        errBox.style.display = 'block';
    }
}

function hideTranslateError() {
    const errBox = document.getElementById('trans-error');
    if (errBox) {
        errBox.style.display = 'none';
    }
}

function wtShowWarning(message) {
    const box = document.getElementById('trans-warning');
    if (box) {
        box.textContent = message;
        box.style.display = 'block';
    }
}

function wtHideWarning() {
    const box = document.getElementById('trans-warning');
    if (box) box.style.display = 'none';
}

function escapeHtml(str) {
    if (!str) return '';
    return String(str).replace(/&/g, '&amp;')
                      .replace(/</g, '&lt;')
                      .replace(/>/g, '&gt;')
                      .replace(/"/g, '&quot;')
                      .replace(/'/g, '&#039;');
}

document.addEventListener('DOMContentLoaded', () => {
    initWordTranslateListeners();
});

/**
 * POLYTEE Tools - PDF ➔ Scan
 * Chuyển một hoặc nhiều tệp PDF thành bản scan (chỉ ảnh) qua /api/office/pdf-to-scan.
 */
(function () {
  const BUNDLE_NAME = 'pdf_scan_batch.zip';
  const RUN_LABEL = 'Chọn tệp PDF & tải bản scan';
  const BUSY_LABEL = 'Đang chuyển đổi...';
  const INVALID_MESSAGE = 'Vui lòng chọn tệp PDF (.pdf).';
  const BORDER_COLOR = 'rgba(109, 40, 217, 0.45)';
  const HOVER_COLOR = 'var(--accent)';

  let items = [];
  let running = false;
  let totalProgress = null;
  let seq = 0;

  function byId(id) {
    return document.getElementById(id);
  }

  function escapeHtml(str) {
    return String(str).replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }

  function formatFileSize(bytes) {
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
    window.URL.revokeObjectURL(url);
    a.remove();
  }

  function showError(message) {
    const box = byId('office-error-scan');
    if (!box) return;
    box.innerHTML = `<strong>⚠️ Lỗi:</strong> ${escapeHtml(message)}`;
    box.style.display = 'block';
  }

  function hideError() {
    const box = byId('office-error-scan');
    if (box) box.style.display = 'none';
  }

  function friendlyError(err) {
    let msg = (err && err.message) ? err.message : String(err);
    if (msg.includes('Failed to fetch') || msg.includes('NetworkError')) {
      msg = 'Không thể kết nối đến máy chủ PLT Process (server chưa khởi động hoặc bị ngắt kết nối). Vui lòng đảm bảo bạn đã mở và chạy file START.cmd trên máy tính!';
    }
    return msg;
  }

  function stemOf(name) {
    return name.replace(/\.[^/.]+$/, '');
  }

  function snapshotOptions() {
    const dpiEl = byId('office-scan-dpi');
    const qualityEl = byId('office-scan-quality');
    const grayEl = byId('office-scan-gray');
    const pngEl = byId('office-scan-png');
    return {
      dpi: dpiEl ? dpiEl.value : '150',
      quality: qualityEl ? qualityEl.value : '80',
      gray: !!(grayEl && grayEl.checked),
      png: !!(pngEl && pngEl.checked)
    };
  }

  function addFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    const added = [];
    let invalid = 0;

    files.forEach(f => {
      if (!/\.pdf$/i.test(f.name)) { invalid++; return; }
      const dup = items.some(it => (it.status === 'pending' || it.status === 'running')
          && it.file.name === f.name && it.file.size === f.size)
        || added.some(it => it.file.name === f.name && it.file.size === f.size);
      if (dup) return;
      seq++;
      added.push({
        id: seq, file: f, status: 'pending', percent: 0, text: 'Chờ xử lý',
        resultBlob: null, resultName: '', error: '', opts: snapshotOptions(),
        batchSize: 1, ctrl: null
      });
    });

    if (invalid > 0) showError(INVALID_MESSAGE);
    else hideError();
    if (added.length === 0) return;

    added.forEach(it => { it.batchSize = added.length; });
    items = items.concat(added);
    render();
    run();
  }

  function applyRowState(item) {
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

  function render() {
    const container = byId('office-scan-file-list');
    const btnAll = byId('btn-office-download-all-scan');
    const btnClear = byId('btn-office-clear-scan');
    const status = byId('office-status-scan');
    const doneCount = items.filter(i => i.status === 'done').length;

    if (btnAll) btnAll.style.display = doneCount >= 2 ? 'inline-block' : 'none';
    if (btnClear) btnClear.style.display = (items.length > 0 && !running) ? 'inline-block' : 'none';
    if (status && !running) {
      status.innerText = items.length === 0 ? 'Chưa chọn tệp' : `Đã chọn ${items.length} tệp`;
    }

    if (!container) return;
    container.innerHTML = '';
    items.forEach(item => {
      const row = document.createElement('div');
      row.className = 'office-file-row';
      row.style.cssText = 'padding: 10px 14px; background: var(--surface2); font-size: 0.85rem;';
      const dl = item.status === 'done'
        ? '<button type="button" class="btn btn-sm" data-action="download" style="background: transparent; border: 1px solid var(--border); color: var(--accent2); border-radius: 6px; padding: 2px 10px;" title="Tải về"><i class="bi bi-download"></i> Tải</button>'
        : '';
      const rm = item.status !== 'running'
        ? '<button type="button" data-action="remove" style="background: transparent; border: none; color: var(--danger); cursor: pointer; padding: 4px 8px; font-size: 0.9rem;" title="Xóa tệp"><i class="bi bi-x-circle"></i></button>'
        : '';
      const err = item.status === 'error'
        ? `<div style="flex-basis: 100%; color: var(--state-error-text); font-size: 0.78rem;">⚠️ ${escapeHtml(item.error)}</div>`
        : '';
      row.innerHTML = `
        <span style="font-size: 1.1rem; color: #64748b;"><i class="bi bi-file-earmark"></i></span>
        <span style="font-weight: 500; color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 280px;">${escapeHtml(item.file.name)}</span>
        <span style="color: var(--text-muted); font-size: 0.78rem;">(${formatFileSize(item.file.size)})</span>
        <div class="office-row-bar" style="flex: 1 1 160px; min-width: 160px;"></div>
        ${dl}${rm}${err}`;
      row.querySelector('[data-action="download"]')?.addEventListener('click', () => {
        if (item.resultBlob) triggerDownload(item.resultBlob, item.resultName);
      });
      row.querySelector('[data-action="remove"]')?.addEventListener('click', () => removeItem(item));
      container.appendChild(row);
      item.ctrl = PltProgress.create(row.querySelector('.office-row-bar'), { size: 'sm' });
      applyRowState(item);
    });
  }

  function totalCtrl() {
    const host = byId('office-scan-progress');
    if (!host) return null;
    if (!totalProgress || totalProgress.host !== host) {
      totalProgress = { host, ctrl: PltProgress.create(host) };
    }
    return totalProgress.ctrl;
  }

  function updateTotal() {
    const ctrl = totalCtrl();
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

  function progressCallback(item) {
    return (info) => {
      item.percent = info.percent;
      if (info.phase === 'upload') item.text = `Đang tải lên… ${Math.round((info.fraction || 0) * 100)}%`;
      else if (info.phase === 'process') item.text = 'Đang xử lý trên máy chủ…';
      else if (info.phase === 'download') item.text = 'Đang tải kết quả về…';
      else item.text = 'Hoàn tất';
      // Lúc 'done' của request, item vẫn chưa xong hẳn: chặn ở 99.
      if (info.phase === 'done') item.percent = 99;
      if (item.ctrl && item.status === 'running') item.ctrl.set(item.percent, item.text);
      updateTotal();
    };
  }

  async function errorFromResponse(res, fallback) {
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

  async function convert(item) {
    const formData = new FormData();
    formData.append('files', item.file);
    formData.append('dpi', item.opts.dpi || '150');
    formData.append('quality', item.opts.quality || '80');
    formData.append('gray', item.opts.gray ? 'true' : 'false');
    formData.append('png', item.opts.png ? 'true' : 'false');
    const res = await PltProgress.request('/api/office/pdf-to-scan', {
      body: formData,
      expectedMs: PltProgress.estimateMs(item.file.size, { baseMs: 6000, msPerMB: 4000 }),
      onProgress: progressCallback(item)
    });
    if (!res.ok) {
      throw new Error(await errorFromResponse(res, 'Có lỗi xảy ra khi chuyển PDF sang bản scan'));
    }
    item.resultBlob = await res.blob();
    item.resultName = stemOf(item.file.name) + '_scan.pdf';
  }

  async function run() {
    if (running) return;
    if (!items.some(i => i.status === 'pending')) return;
    const spinner = byId('office-spinner-scan');
    const btnText = byId('office-btn-text-scan');
    const status = byId('office-status-scan');

    running = true;
    if (spinner) spinner.style.display = 'inline-block';
    if (btnText) btnText.innerText = BUSY_LABEL;
    render();

    let okCount = 0, errCount = 0;
    try {
      for (;;) {
        const item = items.find(i => i.status === 'pending');
        if (!item) break;
        item.status = 'running';
        item.percent = 0;
        item.text = 'Đang xử lý…';
        if (status) status.innerText = `Đang chuyển ${item.file.name}...`;
        render();
        updateTotal();
        try {
          await convert(item);
          item.status = 'done';
          item.percent = 100;
          okCount++;
        } catch (err) {
          item.status = 'error';
          item.error = friendlyError(err);
          errCount++;
        }
        render();
        updateTotal();
        if (item.status === 'done' && item.batchSize === 1) {
          triggerDownload(item.resultBlob, item.resultName);
        }
      }
    } finally {
      running = false;
      if (spinner) spinner.style.display = 'none';
      if (btnText) btnText.innerText = RUN_LABEL;
      render();
      if (status) {
        status.innerText = errCount > 0
          ? `Xong ${okCount}/${okCount + errCount} tệp, ${errCount} tệp lỗi`
          : `Đã xử lý ${okCount} tệp`;
      }
      if (errCount > 0 && items.length > 1) {
        showError(`${errCount} tệp xử lý lỗi. Xem chi tiết ở từng dòng.`);
      }
    }
  }

  async function downloadAll() {
    const doneItems = items.filter(i => i.status === 'done' && i.resultBlob);
    if (doneItems.length === 0) return;
    const btnAll = byId('btn-office-download-all-scan');
    const ctrl = totalCtrl();
    const fd = new FormData();
    let totalSize = 0;
    doneItems.forEach(it => {
      fd.append('files', it.resultBlob, it.resultName);
      totalSize += it.resultBlob.size;
    });
    fd.append('name', BUNDLE_NAME);
    if (btnAll) btnAll.disabled = true;
    hideError();
    try {
      const res = await PltProgress.request('/api/office/bundle', {
        body: fd,
        expectedMs: PltProgress.estimateMs(totalSize, { baseMs: 2000, msPerMB: 500 }),
        onProgress: (info) => { if (ctrl) ctrl.update(info, { upload: 'Đang đóng gói… ' + Math.round((info.fraction || 0) * 100) + '%', process: 'Đang đóng gói…' }); }
      });
      if (!res.ok) {
        throw new Error(await errorFromResponse(res, 'Không thể đóng gói các tệp kết quả'));
      }
      const blob = await res.blob();
      const name = PltProgress.parseFilename(res.headers.get('Content-Disposition'), BUNDLE_NAME);
      triggerDownload(blob, name);
      if (ctrl) ctrl.done(`Đã tải ${name} (${formatFileSize(blob.size)})`);
    } catch (err) {
      if (ctrl) ctrl.fail('Đóng gói thất bại');
      showError(friendlyError(err));
    } finally {
      if (btnAll) btnAll.disabled = false;
    }
  }

  function clearList() {
    if (running) return;
    items = [];
    render();
    hideError();
    if (totalProgress && totalProgress.host) totalProgress.host.innerHTML = '';
    totalProgress = null;
  }

  function removeItem(item) {
    if (item.status === 'running') return;
    items = items.filter(i => i !== item);
    render();
    updateTotal();
  }

  function initPdfToScanListeners() {
    const input = byId('office-scan-input');
    const btn = byId('btn-office-pdf-to-scan');
    if (!input || !btn) return;

    btn.addEventListener('click', () => input.click());
    input.addEventListener('change', (e) => {
      addFiles(e.target.files);
      input.value = '';
    });
    const dropzone = byId('office-scan-dropzone');
    if (dropzone) {
      dropzone.addEventListener('dragover', (e) => {
        e.preventDefault();
        dropzone.style.borderColor = HOVER_COLOR;
      });
      dropzone.addEventListener('dragleave', (e) => {
        e.preventDefault();
        dropzone.style.borderColor = BORDER_COLOR;
      });
      dropzone.addEventListener('drop', (e) => {
        e.preventDefault();
        dropzone.style.borderColor = BORDER_COLOR;
        if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
          addFiles(e.dataTransfer.files);
        }
      });
    }
    byId('btn-office-download-all-scan')?.addEventListener('click', downloadAll);
    byId('btn-office-clear-scan')?.addEventListener('click', clearList);
  }

  document.addEventListener('DOMContentLoaded', initPdfToScanListeners);
})();

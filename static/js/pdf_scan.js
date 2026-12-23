/**
 * POLYTEE Tools - PDF → Scan
 * Chuyển một hoặc nhiều tệp PDF thành bản scan (chỉ ảnh) qua /api/office/pdf-to-scan.
 */
(function () {
  const BUNDLE_NAME = 'pdf_scan_batch.zip';
  const RUN_LABEL = 'Bắt đầu scan';
  const BUSY_LABEL = 'Đang scan...';
  const QUALITY_MESSAGE = 'Chất lượng JPEG phải là số nguyên từ 1 đến 95.';
  const SETTING_IDS = ['office-scan-dpi', 'office-scan-quality', 'office-scan-gray', 'office-scan-png'];
  const INVALID_MESSAGE = 'Vui lòng chọn tệp PDF (.pdf).';

  let items = [];
  let queue = []; // các tệp của lượt đang chạy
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
    box.innerHTML = `<strong>Lỗi:</strong> ${escapeHtml(message)}`;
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

  // Trả null nếu chất lượng JPEG không hợp lệ.
  function readOptions() {
    const dpiEl = byId('office-scan-dpi');
    const qualityEl = byId('office-scan-quality');
    const grayEl = byId('office-scan-gray');
    const pngEl = byId('office-scan-png');
    const raw = qualityEl ? String(qualityEl.value).trim() : '80';
    const quality = Number(raw);
    if (!/^\d+$/.test(raw) || quality < 1 || quality > 95) return null;
    return {
      dpi: (dpiEl && dpiEl.value) || '150',
      quality: String(quality),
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
      const dup = items.some(it => it.file.name === f.name && it.file.size === f.size)
        || added.some(it => it.file.name === f.name && it.file.size === f.size);
      if (dup) return;
      seq++;
      added.push({
        id: seq, file: f, status: 'pending', percent: 0, text: 'Chờ scan',
        resultBlob: null, resultName: '', error: '', ctrl: null
      });
    });

    if (invalid > 0) showError(INVALID_MESSAGE);
    else hideError();
    if (added.length === 0) return;

    items = items.concat(added);
    if (!running) clearTotal();
    render();
  }

  function resetItem(item) {
    item.status = 'pending';
    item.percent = 0;
    item.text = 'Chờ scan';
    item.resultBlob = null;
    item.resultName = '';
    item.error = '';
  }

  // Đổi thông số thì kết quả cũ không còn đúng: đưa các dòng về chờ scan.
  function onSettingsChanged() {
    if (running) return;
    hideError();
    const stale = items.filter(i => i.status === 'done' || i.status === 'error');
    stale.forEach(resetItem);
    if (stale.length) clearTotal();
    render();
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

    const btnRun = byId('btn-office-pdf-to-scan');
    if (btnRun) btnRun.disabled = running || !items.some(i => i.status === 'pending' || i.status === 'error');
    SETTING_IDS.forEach(id => {
      const el = byId(id);
      if (el) el.disabled = running;
    });

    if (!container) return;
    container.innerHTML = '';
    items.forEach(item => {
      const row = document.createElement('div');
      row.className = 'file-row';
      const dl = item.status === 'done'
        ? '<button type="button" class="btn-ghost btn-sm" data-action="download" title="Tải về"><i class="bi bi-download"></i> Tải</button>'
        : '';
      const rm = item.status !== 'running'
        ? '<button type="button" class="icon-btn" data-action="remove" title="Xóa tệp" aria-label="Xóa tệp"><i class="bi bi-x-lg"></i></button>'
        : '';
      const err = item.status === 'error'
        ? `<div class="file-error text-err">${escapeHtml(item.error)}</div>`
        : '';
      row.innerHTML = `
        <i class="bi bi-file-earmark muted"></i>
        <span class="file-name">${escapeHtml(item.file.name)}</span>
        <span class="file-meta">(${formatFileSize(item.file.size)})</span>
        <div class="office-row-bar"></div>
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
    if (!ctrl || queue.length === 0) return;
    let sum = 0, finished = 0, failed = 0;
    queue.forEach(it => {
      if (it.status === 'done') { sum += 100; finished++; }
      else if (it.status === 'error') { sum += 100; finished++; failed++; }
      else sum += it.percent || 0;
    });
    ctrl.show();
    ctrl.set(sum / queue.length, `Đã xong ${finished}/${queue.length} tệp (lỗi ${failed})`);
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

  async function convert(item, opts) {
    const formData = new FormData();
    formData.append('files', item.file);
    formData.append('dpi', opts.dpi);
    formData.append('quality', opts.quality);
    formData.append('gray', opts.gray ? 'true' : 'false');
    formData.append('png', opts.png ? 'true' : 'false');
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
    const todo = items.filter(i => i.status === 'pending' || i.status === 'error');
    if (todo.length === 0) return;
    const opts = readOptions();
    if (!opts) {
      showError(QUALITY_MESSAGE);
      return;
    }
    hideError();
    const spinner = byId('office-spinner-scan');
    const btnText = byId('office-btn-text-scan');
    const status = byId('office-status-scan');

    queue = todo;
    queue.forEach(resetItem);
    const single = queue.length === 1;
    running = true;
    if (spinner) spinner.style.display = 'inline-block';
    if (btnText) btnText.innerText = BUSY_LABEL;
    render();

    let okCount = 0, errCount = 0;
    try {
      for (;;) {
        const item = queue.find(i => i.status === 'pending');
        if (!item) break;
        item.status = 'running';
        item.percent = 0;
        item.text = 'Đang xử lý…';
        if (status) status.innerText = `Đang chuyển ${item.file.name}...`;
        render();
        updateTotal();
        try {
          await convert(item, opts);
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
        if (item.status === 'done' && single) {
          triggerDownload(item.resultBlob, item.resultName);
        }
      }
    } finally {
      running = false;
      queue = [];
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
        headers: typeof PltArchive !== 'undefined' ? PltArchive.headers() : {},
        expectedMs: PltProgress.estimateMs(totalSize, { baseMs: 2000, msPerMB: 500 }),
        onProgress: (info) => { if (ctrl) ctrl.update(info, { upload: 'Đang đóng gói… ' + Math.round((info.fraction || 0) * 100) + '%', process: 'Đang đóng gói…' }); }
      });
      if (!res.ok) {
        throw new Error(await errorFromResponse(res, 'Không thể đóng gói các tệp kết quả'));
      }
      const blob = await res.blob();
      let name = PltProgress.parseFilename(res.headers.get('Content-Disposition'), BUNDLE_NAME);
      if (typeof PltArchive !== 'undefined') name = PltArchive.received(res, name);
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
    clearTotal();
  }

  function clearTotal() {
    if (totalProgress && totalProgress.host) totalProgress.host.innerHTML = '';
    totalProgress = null;
  }

  function removeItem(item) {
    if (item.status === 'running') return;
    items = items.filter(i => i !== item);
    queue = queue.filter(i => i !== item);
    render();
    if (running) updateTotal();
    else clearTotal();
  }

  function initPdfToScanListeners() {
    const input = byId('office-scan-input');
    const btn = byId('btn-office-pdf-to-scan');
    if (!input || !btn) return;

    btn.addEventListener('click', run);
    SETTING_IDS.forEach(id => byId(id)?.addEventListener('change', onSettingsChanged));
    byId('office-scan-quality')?.addEventListener('input', onSettingsChanged);
    input.addEventListener('change', (e) => {
      addFiles(e.target.files);
      input.value = '';
    });
    const dropzone = byId('office-scan-dropzone');
    if (dropzone) {
      dropzone.addEventListener('dragover', (e) => e.preventDefault());
      dropzone.addEventListener('drop', (e) => {
        e.preventDefault();
        if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
          addFiles(e.dataTransfer.files);
        }
      });
    }
    byId('btn-office-download-all-scan')?.addEventListener('click', downloadAll);
    byId('btn-office-clear-scan')?.addEventListener('click', clearList);
    render();
  }

  document.addEventListener('DOMContentLoaded', initPdfToScanListeners);
})();

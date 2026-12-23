(function () {
  var _files = [];      // {file, status: 'pending'|'running'|'done'|'error', error, resultBlob}
  var _running = false;
  var _bundleBlob = null;
  var _bundleName = '';
  var _bundleData = null;    // dữ liệu đã đóng gói, để đóng gói lại khi đổi loại file nén
  var _bundleFormat = null;  // loại file đã yêu cầu cho _bundleBlob

  function setBtnState() {
    const btn = document.getElementById('btn-pdf-process');
    if (btn) btn.disabled = _files.length === 0 || _running;
  }

  function setFileLabel() {
    const el = document.getElementById('pdf-file-label');
    if (!el) return;
    if (_files.length === 0) el.textContent = 'Chưa chọn file PDF';
    else if (_files.length === 1) el.textContent = `Đã chọn: ${_files[0].file.name}`;
    else el.textContent = `Đã chọn ${_files.length} file PDF`;
  }

  function fmtSize(n) {
    return (window.PltProgress && PltProgress.formatBytes) ? PltProgress.formatBytes(n) : `${n} B`;
  }

  function renderBatch() {
    const list = document.getElementById('pdf-batch-list');
    const clr = document.getElementById('btn-pdf-clear');
    const dl = document.getElementById('btn-pdf-download-all');
    const multi = _files.length >= 1;  // luôn hiện danh sách ngay khi có file
    if (clr) clr.style.display = (multi && !_running) ? '' : 'none';
    if (dl) dl.style.display = _bundleBlob ? '' : 'none';
    if (!list) return;
    list.style.display = multi ? 'flex' : 'none';
    list.textContent = '';
    if (!multi) return;
    _files.forEach((it, i) => {
      const row = document.createElement('div');
      row.className = 'file-row';
      const nm = document.createElement('span');
      nm.className = 'file-name';
      nm.textContent = it.file.name;
      const sz = document.createElement('span');
      sz.className = 'file-meta';
      sz.textContent = fmtSize(it.file.size);
      const st = document.createElement('span');
      if (it.status === 'running') { st.textContent = 'Đang xử lý…'; st.className = 'value'; }
      else if (it.status === 'done') { st.textContent = 'Xong'; st.className = 'text-ok'; }
      else if (it.status === 'error') { st.textContent = `Lỗi: ${it.error}`; st.className = 'text-err'; }
      else { st.textContent = 'Chờ xử lý'; st.className = 'file-meta'; }
      row.appendChild(nm); row.appendChild(sz); row.appendChild(st);
      if (!_running) {
        const x = document.createElement('button');
        x.type = 'button';
        const icon = document.createElement('i');
        icon.className = 'bi bi-x-lg';
        x.appendChild(icon);
        x.title = 'Xóa khỏi danh sách';
        x.setAttribute('aria-label', `Xóa ${it.file.name} khỏi danh sách`);
        x.className = 'icon-btn';
        x.addEventListener('click', () => { _files.splice(i, 1); onListChanged(); });
        row.appendChild(x);
      }
      list.appendChild(row);
    });
  }

  function onListChanged() {
    _bundleBlob = null;
    _bundleName = '';
    _bundleData = null;
    _bundleFormat = null;
    setFileLabel();
    setBtnState();
    renderBatch();
  }

  // Thay thế danh sách bằng các file PDF hợp lệ; trả về false nếu không có file hợp lệ
  function setFiles(fileList, emptyMsg, keepOnEmpty) {
    if (_running) return;
    const all = Array.prototype.slice.call(fileList || []);
    const seen = {};
    const valid = [];
    all.forEach((f) => {
      if (!f.name.toLowerCase().endsWith('.pdf')) return;
      const key = `${f.name}|${f.size}`;
      if (seen[key]) return;
      seen[key] = true;
      valid.push(f);
    });
    if (!valid.length) {
      showError(emptyMsg);
      if (!keepOnEmpty) {
        _files = [];
        onListChanged();
      }
      return;
    }
    const skipped = all.filter(f => !f.name.toLowerCase().endsWith('.pdf')).length;
    showError(skipped ? `Đã bỏ qua ${skipped} tệp không phải PDF.` : '');
    _files = valid.map(f => ({file: f, status: 'pending', error: '', resultBlob: null}));
    onListChanged();
  }

  function friendlyError(err) {
    let msg = (err && err.message) ? err.message : String(err);
    if (msg.includes('Failed to fetch') || msg.includes('NetworkError')) {
      msg = 'Không thể kết nối đến máy chủ PLT Process (server chưa khởi động hoặc bị ngắt kết nối). Vui lòng kiểm tra và chạy file START.cmd trên máy tính!';
    }
    return msg;
  }

  function triggerDownload(blob, name) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    }, 400);
  }

  function showStatus(text, type = 'muted') {
    const el = document.getElementById('pdf-status');
    if (el) {
      el.textContent = text;
      if (type === 'success') {
        el.style.color = 'var(--state-success-text)';
      } else if (type === 'danger') {
        el.style.color = 'var(--state-error-text)';
      } else {
        el.style.color = 'var(--text-muted)';
      }
    }
  }

  function showError(msg) {
    const errorEl = document.getElementById('pdf-error');
    if (errorEl) {
      if (msg) {
        errorEl.textContent = msg;
        errorEl.style.display = 'block';
      } else {
        errorEl.style.display = 'none';
      }
    }
  }

  function archiveFormat() {
    return typeof PltArchive !== 'undefined' ? PltArchive.get() : null;
  }

  // Đóng gói các kết quả tách thành một file gộp rồi tải về
  async function packBundle(data) {
    const format = archiveFormat();
    const fd = new FormData();
    data.files.forEach((f) => fd.append('files', f.blob, f.name));
    fd.append('name', data.name);
    fd.append('errors', data.errors);
    const res = await PltProgress.request('/api/pdf/split-bundle', {
      body: fd,
      headers: typeof PltArchive !== 'undefined' ? PltArchive.headers() : {}
    });
    if (!res.ok) {
      let errMsg = `Lỗi HTTP ${res.status}`;
      try {
        const errData = await res.json();
        if (errData && errData.error) errMsg = errData.error;
      } catch (_) {}
      throw new Error(errMsg);
    }
    const blob = await res.blob();
    const custom = data.name.replace(/\.rar$/i, '');
    const fallback = custom
      ? (custom.toLowerCase().endsWith('.zip') ? custom : custom + '.zip')
      : 'tach-file-in-hang-loat.zip';
    let name = PltProgress.parseFilename(res.headers.get('Content-Disposition'), fallback);
    if (typeof PltArchive !== 'undefined') name = PltArchive.received(res, name);
    _bundleBlob = blob;
    _bundleName = name;
    _bundleData = data;
    _bundleFormat = format;
    triggerDownload(_bundleBlob, _bundleName);
  }

  async function downloadBundle() {
    if (!_bundleBlob) return;
    if (archiveFormat() === _bundleFormat) {
      triggerDownload(_bundleBlob, _bundleName || 'tach-file-in-hang-loat.zip');
      return;
    }
    if (_running) return;
    _running = true;
    setBtnState();
    renderBatch();
    showError('');
    showStatus('Đang đóng gói lại...');
    try {
      await packBundle(_bundleData);
      showStatus('Đã đóng gói lại', 'success');
    } catch (err) {
      showError(friendlyError(err));
      showStatus('Đóng gói thất bại', 'danger');
    } finally {
      _running = false;
      setBtnState();
      renderBatch();
    }
  }

  // Khởi tạo các sự kiện drag & drop và click chọn file
  document.addEventListener('DOMContentLoaded', () => {
    const inp = document.getElementById('pdf-file-input');
    const drop = document.getElementById('pdf-drop-area');
    const btnProcess = document.getElementById('btn-pdf-process');

    if (inp) {
      inp.addEventListener('change', () => {
        if (inp.files && inp.files.length) {
          setFiles(inp.files, 'Vui lòng chọn tệp định dạng PDF (.pdf)', false);
        }
        inp.value = '';
      });
    }

    if (drop) {
      ['dragenter', 'dragover', 'dragleave', 'drop'].forEach(ev => {
        drop.addEventListener(ev, (e) => {
          e.preventDefault();
          e.stopPropagation();
        }, false);
      });

      drop.addEventListener('drop', (e) => {
        const files = e.dataTransfer && e.dataTransfer.files;
        if (!files || !files.length) return;
        setFiles(files, 'Vui lòng kéo thả file có định dạng .pdf', true);
      });
    }

    if (btnProcess) {
      btnProcess.addEventListener('click', () => {
        if (_running) return;
        if (_files.length >= 2) submitPdfBatch();
        else submitPdfSplit();
      });
    }

    const btnAll = document.getElementById('btn-pdf-download-all');
    if (btnAll) {
      btnAll.addEventListener('click', downloadBundle);
    }

    const btnClear = document.getElementById('btn-pdf-clear');
    if (btnClear) {
      btnClear.addEventListener('click', () => {
        if (_running) return;
        _files = [];
        showError('');
        onListChanged();
      });
    }
  });

  async function submitPdfSplit() {
    if (_running || _files.length !== 1) return;
    const _selectedPdfFile = _files[0].file;

    const btn = document.getElementById('btn-pdf-process');
    const spin = document.getElementById('pdf-spinner');
    const btnText = document.getElementById('pdf-btn-text');
    
    const progressContainer = document.getElementById('pdf-progress-container');

    const grayEx = document.getElementById('pdf-gray-exceptions') ? document.getElementById('pdf-gray-exceptions').value : '';
    const colorEx = document.getElementById('pdf-color-exceptions') ? document.getElementById('pdf-color-exceptions').value : '';
    const twoSidedRadio = document.querySelector('input[name="pdf-two-sided"]:checked');
    const twoSided = twoSidedRadio ? twoSidedRadio.value : 'false';
    const separateCoverRadio = document.querySelector('input[name="pdf-separate-cover"]:checked');
    const separateCover = separateCoverRadio ? separateCoverRadio.value : 'true';
    const customNameEl = document.getElementById('pdf-custom-name');
    const customName = customNameEl ? customNameEl.value.trim() : '';

    // Reset UI & Khóa tương tác
    if (btn) btn.disabled = true;
    if (spin) spin.style.display = 'inline-block';
    if (btnText) btnText.textContent = 'Đang xử lý...';
    showError('');
    showStatus('Đang gửi dữ liệu...');
    // Trạng thái dòng trong danh sách (chế độ một file)
    const item = _files[0];
    _running = true;  // trước lần vẽ lại để nút xoá biến mất ngay
    item.status = 'running';
    item.error = '';
    renderBatch();

    // Hiển thị thanh tiến trình (tiến trình thật qua PltProgress)
    const prog = PltProgress.bind({container: 'pdf-progress-container', bar: 'pdf-progress-bar',
      percent: 'pdf-progress-percent', text: 'pdf-progress-step'});
    prog.show();
    prog.set(0, 'Đang tải file PDF lên máy chủ...');

    const fd = new FormData();
    fd.append('file', _selectedPdfFile, _selectedPdfFile.name);
    fd.append('gray_exceptions', grayEx);
    fd.append('color_exceptions', colorEx);
    fd.append('two_sided', twoSided);
    fd.append('separate_cover', separateCover);
    fd.append('custom_filename', customName);

    try {
      const response = await PltProgress.request('/api/pdf/split', {
        body: fd,
        headers: typeof PltArchive !== 'undefined' ? PltArchive.headers() : {},
        expectedMs: PltProgress.estimateMs(_selectedPdfFile.size, {baseMs: 4000, msPerMB: 2500}),
        onProgress: (info) => prog.update(info, {
          upload: `Đang tải file PDF lên máy chủ... ${Math.round((info.fraction || 0) * 100)}%`,
          process: 'Đang tách trang màu / không màu...'
        })
      });

      if (!response.ok) {
        let errMsg = `Lỗi HTTP ${response.status}`;
        try {
          const errData = await response.json();
          if (errData && errData.error) errMsg = errData.error;
        } catch (_) {}
        throw new Error(errMsg);
      }

      // Xử lý khi thành công
      prog.done('Hoàn tất! Đang đóng gói file nén...');
      showStatus('Thành công!', 'success');

      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      
      // Tạo tên file download
      let origName = _selectedPdfFile.name;
      if (origName.toLowerCase().endsWith('.pdf')) {
        origName = origName.slice(0, -4);
      }
      // Đuôi .rar người dùng gõ thì bỏ: đuôi thật do loại file nén quyết định
      const custom = customName.replace(/\.rar$/i, '');
      let downloadName = custom ? `${custom}.zip` : `${origName}.zip`;
      if (custom && custom.toLowerCase().endsWith('.zip')) {
        downloadName = custom;
      } else if (!custom) {
        // Fallback name if custom name not provided
        downloadName = `in-${origName}.zip`;
      }
      if (typeof PltArchive !== 'undefined') downloadName = PltArchive.received(response, downloadName);

      // Kích hoạt download
      const a = document.createElement('a');
      a.href = url;
      a.download = downloadName;
      document.body.appendChild(a);
      a.click();
      
      setTimeout(() => {
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
      }, 400);

      item.status = 'done';

      // Reset UI sau 3 giây thành công
      setTimeout(() => {
        if (_running) return;  // không che tiến trình của lượt mới
        if (progressContainer) progressContainer.style.display = 'none';
        showStatus('');
      }, 3000);

    } catch (err) {
      if (progressContainer) progressContainer.style.display = 'none';
      item.status = 'error';
      item.error = friendlyError(err) || 'Không xử lý được';  // chỉ hiện ở dòng của file
      showStatus('Thất bại', 'danger');
    } finally {
      _running = false;
      if (spin) spin.style.display = 'none';
      if (btnText) btnText.textContent = 'Bắt đầu tách file';
      setBtnState();
      renderBatch();
    }
  }

  async function submitPdfBatch() {
    if (_running || _files.length < 2) return;

    const btn = document.getElementById('btn-pdf-process');
    const spin = document.getElementById('pdf-spinner');
    const btnText = document.getElementById('pdf-btn-text');

    // Chụp tùy chọn một lần, dùng chung cho cả lô
    const grayEx = document.getElementById('pdf-gray-exceptions') ? document.getElementById('pdf-gray-exceptions').value : '';
    const colorEx = document.getElementById('pdf-color-exceptions') ? document.getElementById('pdf-color-exceptions').value : '';
    const twoSidedRadio = document.querySelector('input[name="pdf-two-sided"]:checked');
    const twoSided = twoSidedRadio ? twoSidedRadio.value : 'false';
    const separateCoverRadio = document.querySelector('input[name="pdf-separate-cover"]:checked');
    const separateCover = separateCoverRadio ? separateCoverRadio.value : 'true';
    const customNameEl = document.getElementById('pdf-custom-name');
    const customName = customNameEl ? customNameEl.value.trim() : '';

    const items = _files;
    const N = items.length;
    _running = true;
    _bundleBlob = null;
    _bundleName = '';
    _bundleData = null;
    _bundleFormat = null;
    if (btn) btn.disabled = true;
    if (spin) spin.style.display = 'inline-block';
    if (btnText) btnText.textContent = 'Đang xử lý...';
    showError('');
    items.forEach((it) => { it.status = 'pending'; it.error = ''; it.resultBlob = null; });
    renderBatch();

    const prog = PltProgress.bind({container: 'pdf-progress-container', bar: 'pdf-progress-bar',
      percent: 'pdf-progress-percent', text: 'pdf-progress-step'});
    prog.show();
    prog.set(0, `File 1/${N}: ${items[0].file.name}`);

    const worker = async (item, idx) => {
      const file = item.file;
      item.status = 'running';
      renderBatch();
      const fd = new FormData();
      fd.append('file', file, file.name);
      fd.append('gray_exceptions', grayEx);
      fd.append('color_exceptions', colorEx);
      fd.append('two_sided', twoSided);
      fd.append('separate_cover', separateCover);
      fd.append('custom_filename', '');
      try {
        const res = await PltProgress.request('/api/pdf/split', {
          body: fd,
          expectedMs: PltProgress.estimateMs(file.size, {baseMs: 4000, msPerMB: 2500}),
          onProgress: (info) => {
            const pct = ((idx + (info.percent || 0) / 100) / N) * 100;
            let phase = '';
            if (info.phase === 'upload') phase = `đang tải lên ${Math.round((info.fraction || 0) * 100)}%`;
            else if (info.phase === 'process') phase = 'đang tách trang màu / không màu...';
            else if (info.phase === 'download') phase = 'đang nhận kết quả...';
            prog.set(pct, `File ${idx + 1}/${N}: ${file.name} — ${phase}`);
            showStatus(`Đang xử lý ${idx + 1}/${N}`);
          }
        });
        if (!res.ok) {
          let errMsg = `Lỗi HTTP ${res.status}`;
          try {
            const errData = await res.json();
            if (errData && errData.error) errMsg = errData.error;
          } catch (_) {}
          throw new Error(errMsg);
        }
        item.resultBlob = await res.blob();
        item.status = 'done';
      } catch (err) {
        throw new Error(friendlyError(err));
      }
    };

    try {
      await PltProgress.runQueue(items, worker, {
        concurrency: 1,
        onUpdate: (done, total, r) => {
          if (!r.ok) {
            r.item.status = 'error';
            r.item.error = (r.error && r.error.message) ? r.error.message : String(r.error);
          }
          renderBatch();
        }
      });

      const okItems = items.filter(it => it.status === 'done');
      const ok = okItems.length;
      const fail = N - ok;

      if (ok === 0) {
        prog.set(100, `Tất cả ${N} file đều lỗi`);
        showError('Không tách được file nào. Xem lỗi ở từng dòng.');
        showStatus('Thất bại', 'danger');
        return;
      }

      prog.set(100, `Đang đóng gói file gộp (${ok} file)...`);
      const data = {
        files: okItems.map((it) => ({
          blob: it.resultBlob, name: it.file.name.replace(/\.pdf$/i, '') + '.zip'
        })),
        name: customName,
        errors: JSON.stringify(items.filter(it => it.status === 'error')
          .map(it => ({name: it.file.name, error: it.error})))
      };

      try {
        await packBundle(data);
        showStatus(fail ? `Xong ${ok}/${N} file, ${fail} file lỗi` : `Đã tách ${ok} file`, fail ? 'danger' : 'success');
        if (fail > 0) showError(`${fail} file lỗi (xem từng dòng, chi tiết trong _LOI.txt).`);
      } catch (err) {
        showError(friendlyError(err));
        showStatus('Đóng gói thất bại', 'danger');
      }
    } finally {
      _running = false;
      if (spin) spin.style.display = 'none';
      if (btnText) btnText.textContent = 'Bắt đầu tách file';
      setBtnState();
      renderBatch();
    }
  }
})();

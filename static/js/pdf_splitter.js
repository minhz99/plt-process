(function () {
  let _selectedPdfFile = null;

  function setBtnState() {
    const btn = document.getElementById('btn-pdf-process');
    if (btn) btn.disabled = !_selectedPdfFile;
  }

  function setFileLabel(name) {
    const el = document.getElementById('pdf-file-label');
    if (el) {
      el.textContent = name ? `Đã chọn: ${name}` : 'Chưa chọn file PDF';
    }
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

  // Khởi tạo các sự kiện drag & drop và click chọn file
  document.addEventListener('DOMContentLoaded', () => {
    const inp = document.getElementById('pdf-file-input');
    const drop = document.getElementById('pdf-drop-area');
    const btnProcess = document.getElementById('btn-pdf-process');

    if (inp) {
      inp.addEventListener('change', () => {
        const f = inp.files && inp.files[0];
        if (f) {
          if (!f.name.toLowerCase().endsWith('.pdf')) {
            showError('Vui lòng chọn tệp định dạng PDF (.pdf)');
            _selectedPdfFile = null;
            setFileLabel('');
            setBtnState();
            return;
          }
          showError('');
          _selectedPdfFile = f;
          setFileLabel(f.name);
          setBtnState();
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

      ['dragenter', 'dragover'].forEach(ev => {
        drop.addEventListener(ev, () => {
          drop.style.borderColor = 'var(--accent)';
          drop.style.background = 'rgba(109, 40, 217, 0.08)';
        });
      });

      ['dragleave', 'drop'].forEach(ev => {
        drop.addEventListener(ev, () => {
          drop.style.borderColor = 'rgba(109, 40, 217, 0.45)';
          drop.style.background = 'var(--upload-bg)';
        });
      });

      drop.addEventListener('drop', (e) => {
        const files = e.dataTransfer && e.dataTransfer.files;
        if (!files || !files.length) return;
        const f = files[0];
        if (!f.name.toLowerCase().endsWith('.pdf')) {
          showError('Vui lòng kéo thả file có định dạng .pdf');
          return;
        }
        showError('');
        _selectedPdfFile = f;
        setFileLabel(f.name);
        setBtnState();
      });
    }

    if (btnProcess) {
      btnProcess.addEventListener('click', submitPdfSplit);
    }
  });

  async function submitPdfSplit() {
    if (!_selectedPdfFile) return;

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
      prog.done('Hoàn tất! Đang đóng gói tệp ZIP...');
      showStatus('Thành công!', 'success');

      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      
      // Tạo tên file download
      let origName = _selectedPdfFile.name;
      if (origName.toLowerCase().endsWith('.pdf')) {
        origName = origName.slice(0, -4);
      }
      let downloadName = customName ? `${customName}.zip` : `${origName}.zip`;
      if (customName && customName.toLowerCase().endsWith('.zip')) {
        downloadName = customName;
      } else if (!customName) {
        // Fallback name if custom name not provided
        downloadName = `in-${origName}.zip`;
      }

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

      // Reset UI sau 3 giây thành công
      setTimeout(() => {
        if (progressContainer) progressContainer.style.display = 'none';
        showStatus('');
      }, 3000);

    } catch (err) {
      if (progressContainer) progressContainer.style.display = 'none';
      showError(err.message || 'Có lỗi xảy ra trong quá trình xử lý PDF.');
      showStatus('Thất bại', 'danger');
    } finally {
      if (btn) btn.disabled = false;
      if (spin) spin.style.display = 'none';
      if (btnText) btnText.textContent = '🚀 Bắt đầu tách file';
    }
  }
})();

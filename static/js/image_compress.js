(function () {
  const API = '/api/compress';
  const CONCURRENCY = 3;
  const IMAGE_EXT_RE = /\.(jpe?g|png|webp|avif|heic|heif|tiff?|bmp)$/i;

  function formatFileSize(bytes) {
    if (!bytes) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB'];
    const i = Math.min(sizes.length - 1, Math.floor(Math.log(Math.abs(bytes)) / Math.log(k)));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
  }

  function baseName(path) {
    const parts = String(path).replace(/\\/g, '/').split('/');
    return parts[parts.length - 1] || 'image';
  }

  function dirName(path) {
    const parts = String(path).replace(/\\/g, '/').split('/');
    parts.pop();
    return parts.join('/');
  }

  function isImageFile(file) {
    return IMAGE_EXT_RE.test(file.name) || (file.type && file.type.indexOf('image/') === 0);
  }

  function isZipFile(file) {
    return /\.zip$/i.test(file.name) || (file.type && file.type.indexOf('zip') !== -1);
  }

  function triggerDownload(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    }, 400);
  }

  function createImageTool(root) {
    const P = root.dataset.imgtool;
    const MODE = root.dataset.mode;
    const $ = s => document.getElementById(P + '-' + s);
    const $btn = s => document.getElementById('btn-' + P + '-' + s);

    let items = [];
    let processing = false;
    let busyAdding = false;
    let nextId = 1;
    const btnTextEl = $('btn-text');
    const btnTextOrig = btnTextEl ? btnTextEl.textContent : '';

    function showStatus(text, type) {
      const el = $('status');
      if (!el) return;
      el.textContent = text || '';
      if (type === 'success') el.style.color = 'var(--state-success-text)';
      else if (type === 'danger') el.style.color = 'var(--state-error-text)';
      else el.style.color = 'var(--text-muted)';
    }

    function showError(msg) {
      const el = $('error');
      if (!el) return;
      if (msg) {
        el.textContent = msg;
        el.style.display = 'block';
      } else {
        el.textContent = '';
        el.style.display = 'none';
      }
    }

    function hideSummary() {
      const c = $('stats-container');
      if (c) c.style.display = 'none';
    }

    function revokeItem(it) {
      if (it.thumbUrl) { URL.revokeObjectURL(it.thumbUrl); it.thumbUrl = null; }
      if (it.resultUrl) { URL.revokeObjectURL(it.resultUrl); it.resultUrl = null; }
    }

    function resetResult(it) {
      if (it.resultUrl) { URL.revokeObjectURL(it.resultUrl); it.resultUrl = null; }
      it.resultBlob = null;
      it.resultName = null;
      it.resultSize = 0;
      it.info = null;
      it.error = null;
      it.status = 'pending';
    }

    // ---------- Hiển thị ----------
    function updateLabelAndButtons() {
      const label = $('file-label');
      if (label) {
        if (items.length === 0) {
          label.textContent = 'Chưa chọn ảnh';
        } else {
          const total = items.reduce((s, i) => s + i.size, 0);
          label.textContent = 'Đã chọn: ' + items.length + ' ảnh (' + formatFileSize(total) + ')';
        }
      }
      const hasRunnable = items.some(i => i.status === 'pending' || i.status === 'error');
      const hasDone = items.some(i => i.status === 'done');
      const btn = $btn('process');
      const all = $btn('download-all');
      const clr = $btn('clear');
      if (btn) btn.disabled = processing || busyAdding || !hasRunnable;
      if (all) all.disabled = processing || busyAdding || !hasDone;
      if (clr) clr.disabled = processing || busyAdding || items.length === 0;
    }

    const STATUS_TEXT = { pending: 'Chờ', processing: 'Đang xử lý', done: 'Xong', error: 'Lỗi' };

    function buildRow(it) {
      const row = document.createElement('div');
      row.className = 'cmp-row';

      const thumb = document.createElement('div');
      thumb.className = 'cmp-thumb';
      const img = document.createElement('img');
      img.alt = '';
      img.loading = 'lazy';
      img.decoding = 'async';
      const icon = document.createElement('i');
      icon.className = 'bi bi-image';
      icon.style.display = 'none';
      img.onerror = function () {
        img.style.display = 'none';
        icon.style.display = 'inline-block';
      };
      thumb.appendChild(img);
      thumb.appendChild(icon);

      const info = document.createElement('div');
      info.className = 'cmp-info';
      const name = document.createElement('div');
      name.className = 'cmp-name';
      const meta = document.createElement('div');
      meta.className = 'cmp-meta';
      info.appendChild(name);
      info.appendChild(meta);

      const state = document.createElement('div');
      state.className = 'cmp-state';
      const badge = document.createElement('span');
      badge.className = 'cmp-badge is-pending';
      const actions = document.createElement('div');
      actions.className = 'cmp-actions';
      const dl = document.createElement('button');
      dl.type = 'button';
      dl.title = 'Tải ảnh này';
      const dlIcon = document.createElement('i');
      dlIcon.className = 'bi bi-download';
      dl.appendChild(dlIcon);
      dl.addEventListener('click', () => downloadItem(it));
      const rm = document.createElement('button');
      rm.type = 'button';
      rm.title = 'Xóa khỏi danh sách';
      const rmIcon = document.createElement('i');
      rmIcon.className = 'bi bi-x-lg';
      rm.appendChild(rmIcon);
      rm.addEventListener('click', () => removeItem(it));
      actions.appendChild(dl);
      actions.appendChild(rm);
      state.appendChild(badge);
      state.appendChild(actions);

      row.appendChild(thumb);
      row.appendChild(info);
      row.appendChild(state);

      it.row = { root: row, img, icon, name, meta, badge, dl, rm };
      return row;
    }

    function updateRow(it) {
      const r = it.row;
      if (!r) return;
      const src = it.resultUrl || it.thumbUrl;
      if (src && r.img.getAttribute('src') !== src) {
        r.img.style.display = '';
        r.icon.style.display = 'none';
        r.img.src = src;
      }
      r.name.textContent = it.name;
      r.name.title = it.name;

      while (r.meta.firstChild) r.meta.removeChild(r.meta.firstChild);
      const sizeText = formatFileSize(it.size) + ' → ' + (it.status === 'done' ? formatFileSize(it.resultSize) : '—');
      r.meta.appendChild(document.createTextNode(sizeText));
      if (it.status === 'done' && it.info) {
        const extra = document.createElement('span');
        if (it.info.kept_original) {
          extra.className = 'is-kept';
          extra.textContent = ' · giữ gốc';
        } else {
          const pct = Number(it.info.saved_percent) || 0;
          if (pct >= 0) {
            extra.className = 'is-saved';
            extra.textContent = ' · -' + pct + '%';
          } else {
            extra.className = 'is-bigger';
            extra.textContent = ' · +' + Math.abs(pct) + '%';
          }
        }
        r.meta.appendChild(extra);
      }

      r.badge.className = 'cmp-badge is-' + it.status;
      r.badge.textContent = STATUS_TEXT[it.status] || '';
      r.badge.title = it.status === 'error' && it.error ? it.error : '';
      r.dl.disabled = it.status !== 'done';
      r.rm.disabled = processing || busyAdding;
    }

    function updateAllRows() {
      items.forEach(updateRow);
      updateLabelAndButtons();
    }

    function addItem(blob, name) {
      const it = {
        id: nextId++, blob, name, size: blob.size, status: 'pending',
        thumbUrl: URL.createObjectURL(blob), resultBlob: null, resultName: null,
        resultSize: 0, resultUrl: null, info: null, error: null, row: null
      };
      items.push(it);
      const list = $('file-list');
      if (list) list.appendChild(buildRow(it));
      updateRow(it);
      return it;
    }

    function removeItem(it) {
      if (processing || busyAdding) return;
      revokeItem(it);
      items = items.filter(x => x !== it);
      if (it.row && it.row.root.parentNode) it.row.root.parentNode.removeChild(it.row.root);
      hideSummary();
      updateLabelAndButtons();
    }

    function clearAll() {
      if (processing || busyAdding) return;
      items.forEach(revokeItem);
      items = [];
      const list = $('file-list');
      if (list) list.innerHTML = '';
      hideSummary();
      showError('');
      showStatus('', 'muted');
      const pc = $('progress-container');
      if (pc) pc.style.display = 'none';
      updateLabelAndButtons();
    }

    function downloadItem(it) {
      if (it.status !== 'done' || !it.resultUrl) return;
      const a = document.createElement('a');
      a.href = it.resultUrl;
      a.download = baseName(it.resultName || it.name);
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
    }

    // ---------- Thêm tệp ----------
    async function addFiles(fileList) {
      if (processing || busyAdding) {
        showError('Đang xử lý, vui lòng chờ…');
        return;
      }
      const files = Array.from(fileList || []);
      if (!files.length) return;
      busyAdding = true;
      updateAllRows();
      try {
        showError('');
        hideSummary();
        const notes = [];
        for (const file of files) {
          if (isZipFile(file)) {
            showStatus('Đang giải nén ' + file.name + '…', 'muted');
            try {
              const fd = new FormData();
              fd.append('file', file, file.name);
              const res = await fetch(API + '/extract-zip', { method: 'POST', body: fd });
              if (!res.ok) {
                const data = await res.json().catch(() => ({}));
                notes.push(file.name + ': ' + (data.error || 'Lỗi server (' + res.status + ')'));
                continue;
              }
              const blob = await res.blob();
              let pos = 0;
              let k = 0;
              while (pos + 4 <= blob.size) {
                const n = new DataView(await blob.slice(pos, pos + 4).arrayBuffer()).getUint32(0);
                pos += 4;
                const meta = JSON.parse(await blob.slice(pos, pos + n).text());
                pos += n;
                if (meta.end) {
                  (meta.errors || []).forEach(e => notes.push(file.name + ': ' + e));
                  break;
                }
                addItem(blob.slice(pos, pos + meta.size, meta.mime || 'application/octet-stream'), meta.name);
                pos += meta.size;
                k++;
                showStatus('Đang nạp ảnh từ ' + file.name + ': ' + k + ' ảnh…', 'muted');
              }
            } catch (err) {
              notes.push(file.name + ': Lỗi kết nối khi giải nén ZIP');
            }
          } else if (isImageFile(file)) {
            addItem(file, file.name);
          } else {
            notes.push(file.name + ': Định dạng không được hỗ trợ, đã bỏ qua');
          }
        }
        showStatus('', 'muted');
        if (notes.length) showError(notes.join('\n'));
        const err = $('error');
        if (err) err.style.whiteSpace = 'pre-line';
      } finally {
        busyAdding = false;
        updateAllRows();
      }
    }

    // ---------- Cài đặt ----------
    function getSettings() {
      const g = id => $(id);
      return {
        format: MODE === 'compress' ? 'original' : (g('format') ? g('format').value : 'jpg'),
        quality: g('quality') ? g('quality').value : '80',
        maxWidth: g('max-width') ? g('max-width').value : '0',
        maxHeight: g('max-height') ? g('max-height').value : '0',
        stripMeta: g('strip-meta') ? g('strip-meta').checked : true,
        autoOrient: g('auto-orient') ? g('auto-orient').checked : true
      };
    }

    const SETTING_IDS = ['format', 'quality', 'max-width',
      'max-height', 'strip-meta', 'auto-orient'];

    function setSettingsDisabled(disabled) {
      SETTING_IDS.forEach(id => { const el = $(id); if (el) el.disabled = disabled; });
    }

    function updateQualityHint() {
      const hint = $('quality-hint');
      const fmt = $('format');
      if (!hint || !fmt) return;
      hint.textContent = fmt.value === 'png' ? 'PNG nén không mất dữ liệu — bỏ qua chất lượng' : '';
    }

    function onSettingsChanged() {
      if (processing) return;
      let changed = false;
      items.forEach(it => {
        if (it.status === 'done' || it.status === 'error') {
          resetResult(it);
          changed = true;
        }
      });
      if (changed) hideSummary();
      updateAllRows();
    }

    // ---------- Chuyển đổi ----------
    async function convertOne(it, s) {
      it.status = 'processing';
      updateRow(it);
      try {
        const fd = new FormData();
        fd.append('file', it.blob, baseName(it.name));
        fd.append('format', s.format);
        fd.append('quality', s.quality);
        fd.append('max_width', s.maxWidth);
        fd.append('max_height', s.maxHeight);
        fd.append('strip_metadata', s.stripMeta);
        fd.append('auto_orient', s.autoOrient);
        const res = await fetch(API + '/convert', { method: 'POST', body: fd });
        if (res.ok) {
          const blob = await res.blob();
          let info = null;
          try { info = JSON.parse(res.headers.get('X-Convert-Result')); } catch (e) { info = null; }
          it.resultBlob = blob;
          it.info = info;
          it.resultName = (info && info.name) || baseName(it.name);
          it.resultSize = (info && info.output_size) || blob.size;
          if (it.resultUrl) URL.revokeObjectURL(it.resultUrl);
          it.resultUrl = URL.createObjectURL(blob);
          it.status = 'done';
        } else {
          let msg = 'Lỗi server (' + res.status + ')';
          try {
            const d = await res.json();
            if (d && d.error) msg = d.error;
          } catch (e) { /* giữ thông điệp mặc định */ }
          it.error = msg;
          it.status = 'error';
        }
      } catch (e) {
        it.error = 'Lỗi kết nối';
        it.status = 'error';
      }
      updateRow(it);
    }

    async function runConvert() {
      if (processing || busyAdding) return;
      const queue = items.filter(i => i.status === 'pending' || i.status === 'error');
      if (!queue.length) return;
      processing = true;
      setSettingsDisabled(true);
      showError('');
      hideSummary();
      showStatus('Đang xử lý...', 'muted');
      const spin = $('spinner');
      const btnText = $('btn-text');
      const pc = $('progress-container');
      const bar = $('progress-bar');
      const pct = $('progress-percent');
      const step = $('progress-step');
      if (spin) spin.style.display = 'inline-block';
      if (btnText) btnText.textContent = 'Đang xử lý...';
      if (pc) pc.style.display = 'block';
      if (bar) bar.style.width = '0%';
      if (pct) pct.textContent = '0%';
      if (step) step.textContent = 'Đã xử lý 0/' + queue.length + ' ảnh';
      updateAllRows();

      const s = getSettings();
      let finished = 0;
      let cursor = 0;
      const total = queue.length;

      async function worker() {
        while (cursor < queue.length) {
          const it = queue[cursor++];
          await convertOne(it, s);
          finished++;
          const p = Math.round((finished / total) * 100);
          if (bar) bar.style.width = p + '%';
          if (pct) pct.textContent = p + '%';
          if (step) step.textContent = 'Đã xử lý ' + finished + '/' + total + ' ảnh';
        }
      }
      const workers = [];
      for (let i = 0; i < Math.min(CONCURRENCY, total); i++) workers.push(worker());
      await Promise.all(workers);

      processing = false;
      setSettingsDisabled(false);
      if (spin) spin.style.display = 'none';
      if (btnText) btnText.textContent = btnTextOrig;
      updateAllRows();
      renderSummary();
      const errCount = items.filter(i => i.status === 'error').length;
      if (errCount > 0) showStatus('Hoàn tất, có ' + errCount + ' lỗi', 'danger');
      else showStatus('Hoàn tất', 'success');
    }

    function renderSummary() {
      const container = $('stats-container');
      const content = $('stats-content');
      const errBox = $('stats-errors');
      if (!container || !content) return;
      const done = items.filter(i => i.status === 'done');
      const errs = items.filter(i => i.status === 'error');
      const kept = done.filter(i => i.info && i.info.kept_original).length;
      const orig = done.reduce((a, i) => a + i.size, 0);
      const after = done.reduce((a, i) => a + i.resultSize, 0);
      const saved = orig - after;
      const ratio = orig > 0 ? (Math.abs(saved) / orig * 100).toFixed(1) : '0.0';

      container.style.display = 'block';
      content.innerHTML = '';
      function line(label, value, color, full) {
        const d = document.createElement('div');
        if (full) d.style.gridColumn = '1 / -1';
        if (color) d.style.color = color;
        const b = document.createElement('strong');
        b.textContent = label + ': ';
        d.appendChild(b);
        d.appendChild(document.createTextNode(value));
        content.appendChild(d);
      }
      line('Tổng số ảnh', String(items.length));
      line('Xong', String(done.length), 'var(--state-success-text)');
      line('Giữ gốc', String(kept), 'var(--accent2)');
      line('Lỗi', String(errs.length), 'var(--state-error-text)');
      line('Dung lượng gốc', formatFileSize(orig));
      line('Sau xử lý', formatFileSize(after));
      if (saved >= 0) line('Tiết kiệm', formatFileSize(saved) + ' (' + ratio + '%)', 'var(--accent2)', true);
      else line('Tăng', formatFileSize(-saved) + ' (' + ratio + '%)', 'var(--state-error-text)', true);

      if (errBox) {
        errBox.innerHTML = '';
        if (errs.length) {
          errBox.style.display = 'block';
          const h = document.createElement('strong');
          h.textContent = 'Lỗi chi tiết:';
          errBox.appendChild(h);
          errs.forEach(i => {
            const d = document.createElement('div');
            d.textContent = '• ' + i.name + ': ' + (i.error || 'Lỗi');
            errBox.appendChild(d);
          });
        } else {
          errBox.style.display = 'none';
        }
      }
    }

    async function downloadAll() {
      if (processing || busyAdding) return;
      const done = items.filter(i => i.status === 'done' && i.resultBlob);
      if (!done.length) return;
      showError('');
      const btn = $btn('download-all');
      if (btn) btn.disabled = true;
      try {
        const fd = new FormData();
        done.forEach(it => {
          const dir = dirName(it.name);
          const arc = (dir ? dir + '/' : '') + it.resultName;
          fd.append('files', it.resultBlob, arc);
        });
        const res = await fetch(API + '/bundle', { method: 'POST', body: fd });
        if (!res.ok) {
          let msg = 'Lỗi server (' + res.status + ')';
          try {
            const d = await res.json();
            if (d && d.error) msg = d.error;
          } catch (e) { /* giữ mặc định */ }
          showError(msg);
          return;
        }
        triggerDownload(await res.blob(), MODE === 'compress' ? 'images-compressed.zip' : 'images-converted.zip');
      } catch (e) {
        showError('Lỗi kết nối mạng hoặc server không phản hồi.');
      } finally {
        updateLabelAndButtons();
      }
    }

    async function loadFormats() {
      if (MODE !== 'convert') return;
      try {
        const res = await fetch(API + '/formats');
        if (!res.ok) return;
        const data = await res.json();
        const sel = $('format');
        if (!sel || !Array.isArray(data.formats)) return;
        const current = sel.value;
        while (sel.firstChild) sel.removeChild(sel.firstChild);
        data.formats.forEach(f => {
          const o = document.createElement('option');
          o.value = f.id;
          o.textContent = f.label;
          sel.appendChild(o);
        });
        const ids = data.formats.map(f => f.id);
        sel.value = ids.indexOf(current) !== -1 ? current : (data.default || 'jpg');
        updateQualityHint();
      } catch (e) { /* giữ option tĩnh */ }
    }

    {
      const inp = $('file-input');
      const drop = $('drop-area');
      const qualitySlider = $('quality');
      const qualityValue = $('quality-value');

      if (qualitySlider && qualityValue) {
        qualitySlider.addEventListener('input', () => {
          qualityValue.textContent = qualitySlider.value + '%';
        });
      }

      SETTING_IDS.forEach(id => {
        const el = $(id);
        if (!el) return;
        el.addEventListener('change', onSettingsChanged);
      });
      const fmtEl = $('format');
      if (fmtEl) fmtEl.addEventListener('change', updateQualityHint);
      updateQualityHint();

      if (inp) {
        inp.addEventListener('change', () => {
          const files = inp.files ? Array.from(inp.files) : [];
          inp.value = '';
          addFiles(files);
        });
      }

      if (drop) {
        drop.addEventListener('keydown', (e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            if (inp) inp.click();
          }
        });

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
          if (files && files.length) addFiles(files);
        });
      }

      const btnProcess = $btn('process');
      if (btnProcess) btnProcess.addEventListener('click', runConvert);
      const btnAll = $btn('download-all');
      if (btnAll) btnAll.addEventListener('click', downloadAll);
      const btnClear = $btn('clear');
      if (btnClear) btnClear.addEventListener('click', clearAll);

      updateLabelAndButtons();
      loadFormats();
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('.workspace[data-imgtool]').forEach(createImageTool);
  });
})();

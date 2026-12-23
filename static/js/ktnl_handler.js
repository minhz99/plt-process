/* ══════════════════ KTNL: báo cáo kiểm toán năng lượng ══════════════════ */

const ktnlFiles = { dlnl: null, gp: null };
const ktnlInspections = { dlnl: 0, gp: 0 };
let ktnlCatCategory = '';
let ktnlCatTimer = null;
let ktnlSel = [];          // giải pháp đọc từ file Excel đã nạp, theo thứ tự trong báo cáo
let ktnlPicks = [];        // giải pháp chọn từ thư viện ở bước 1: {id, name}
const ktnlCatMap = {};     // mục thư viện đã tải, tra theo mã
// bản nháp nội dung theo phần: {key, sections, items, stale, warnings}
const ktnlDraft = { dlnl: null, gp: null };
const ktnlDraftSession = { dlnl: 0, gp: 0 };   // bỏ kết quả tải cũ khi đổi file
const ktnlDraftRev = { dlnl: 0, gp: 0 };       // tăng khi lựa chọn đổi
const KTNL_STALE_LABEL = 'Bản gốc đã thay đổi - bản bạn sửa trước đó';
const KTNL_LIB_LABEL = 'Bản bạn sửa ở báo cáo trước';
const KTNL_MAX_TEXT = 20000;                   // khớp review.MAX_TEXT phía máy chủ
let ktnlAiHost = '';                          // máy chủ AI nhận nội dung, rỗng là tắt
const KTNL_AI_URLS = {
  gemini: 'https://generativelanguage.googleapis.com/v1beta/openai',
  openai: 'https://api.openai.com/v1'
};
let ktnlAiSaved = null;                       // phản hồi cài đặt AI gần nhất (không có khoá)
let ktnlAiSession = 0;                        // tăng khi mở và đóng hộp cài đặt

/** Thoát ký tự HTML cho chữ lấy từ file người dùng. */
function ktnlEsc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

/** Chuỗi làm tham số JS trong thuộc tính onclick="...": JSON hoá rồi thoát HTML. */
function ktnlJsArg(s) {
  return ktnlEsc(JSON.stringify(String(s == null ? '' : s)));
}

/** Rút gọn chuỗi dài để hiển thị trong ô chọn. */
function ktnlCut(s, n) {
  s = String(s || '');
  return s.length > n ? s.slice(0, n - 1) + '…' : s;
}

/** Định dạng số theo kiểu Việt Nam để hiển thị trong phần kiểm tra dữ liệu. */
function ktnlNum(v, dec) {
  if (v === null || v === undefined || isNaN(v)) return '-';
  return Number(v).toLocaleString('vi-VN', {
    minimumFractionDigits: dec || 0, maximumFractionDigits: dec || 0
  });
}

/** Ghi nhận file người dùng chọn và cập nhật nhãn trên vùng thả file. */
function ktnlPickFile(input, kind) {
  const f = input.files && input.files[0];
  ktnlFiles[kind] = f || null;
  ktnlInspections[kind]++;
  const label = document.getElementById('ktnl_' + kind + '_name');
  if (label) label.textContent = f ? f.name : 'Kéo thả hoặc bấm để chọn';
  const zone = document.getElementById('ktnl_' + kind + '_zone');
  if (zone) zone.classList?.toggle('has-file', !!f);
  const prefix = kind === 'gp' ? 'ktnl_gp_' : 'ktnl_';
  document.getElementById(prefix + 'inspect_card').style.display = 'none';
  ktnlSay('', false, kind, 'inspect_progress');
  ktnlDraftDrop(kind);
  if (kind === 'gp') {
    const clear = document.getElementById('ktnl_gp_clear');
    if (clear) clear.style.display = f ? '' : 'none';
    ktnlSel = [];
    ktnlRenderSel();
    if (f) ktnlInspect('gp');
  }
}

/** Bỏ file đã chọn của một phần. */
function ktnlReset(kind) {
  const input = document.getElementById('ktnl_' + kind + '_input');
  input.value = '';
  ktnlPickFile(input, kind);
  ktnlSay('', false, kind);
  if (kind === 'gp') {
    try { localStorage.removeItem(ktnlDraftKey('gp')); } catch (e) { /* trình duyệt chặn: bỏ qua */ }
  }
}

/** Hiển thị một dòng trạng thái cho người dùng. */
function ktnlSay(msg, isError, kind = 'dlnl', target = 'progress') {
  const prefix = kind === 'gp' ? 'ktnl_gp_' : 'ktnl_';
  const el = document.getElementById(prefix + target);
  if (!el) return;
  el.textContent = msg || '';
  el.style.color = isError ? 'var(--state-error-text)' : 'var(--text-muted)';
}

/** Dựng khối cảnh báo. */
function ktnlWarnBlock(warnings) {
  if (!warnings || !warnings.length) {
    return '<div class="text-ok note">Không có cảnh báo nào.</div>';
  }
  return '<div class="alert-warn"><b>Cảnh báo (' + warnings.length + ')</b><ul>'
    + warnings.map(w => '<li>' + ktnlEsc(w) + '</li>').join('') + '</ul></div>';
}

/** Dựng bảng HTML đơn giản. */
function ktnlTable(headers, rows) {
  return '<div class="table-scroll"><table class="table-plain"><thead><tr>'
    + headers.map(h => '<th>' + h + '</th>').join('')
    + '</tr></thead><tbody>'
    + rows.map(r => '<tr>' + r.map(c => '<td>' + c + '</td>').join('') + '</tr>').join('')
    + '</tbody></table></div>';
}

/** Gọi API kiểm tra dữ liệu và hiển thị tóm tắt. */
async function ktnlInspect(kind) {
  const f = ktnlFiles[kind];
  const say = (message, isError) => ktnlSay(message, isError, kind, 'inspect_progress');
  if (!f) { say('Chưa chọn file ' + kind.toUpperCase() + '.', true); return; }
  const inspection = ++ktnlInspections[kind];
  say('Đang đọc file ' + f.name + '…');
  const fd = new FormData();
  fd.append('file', f);
  fd.append('kind', kind);
  try {
    const res = await fetch('/api/ktnl/inspect', { method: 'POST', body: fd });
    const data = await res.json();
    if (inspection !== ktnlInspections[kind]) return;
    if (!res.ok) { say(data.error || 'Không đọc được file.', true); return; }
    const prefix = kind === 'gp' ? 'ktnl_gp_' : 'ktnl_';
    const card = document.getElementById(prefix + 'inspect_card');
    const body = document.getElementById(prefix + 'inspect_body');
    card.style.display = 'block';
    body.innerHTML = kind === 'gp' ? ktnlRenderGp(data) : ktnlRenderDlnl(data);
    if (kind === 'gp') ktnlLoadSelection(data);
    say('Đã đọc xong ' + f.name + '.');
  } catch (err) {
    if (inspection === ktnlInspections[kind]) say('Lỗi kết nối: ' + err.message, true);
  }
}

/** Hiển thị tóm tắt file dữ liệu năng lượng. */
function ktnlRenderDlnl(d) {
  let html = '<div><b>Công ty:</b> ' + ktnlEsc(d.company || '-')
    + ' &nbsp;·&nbsp; <b>Năm cơ sở:</b> ' + ktnlEsc(d.base_period || '-')
    + ' &nbsp;·&nbsp; <b>Số điểm đường cơ sở:</b> ' + ktnlEsc(d.baseline_points) + '</div>';
  const periods = d.periods.map(p => p.label);
  const rows = d.fuels.map(s => [ktnlEsc(s.name) + (s.unit ? ' (' + ktnlEsc(s.unit) + ')' : '')]
    .concat(periods.map(p => ktnlNum(s.totals[p], 0))));
  rows.push(['<b>Quy đổi TOE</b>'].concat(periods.map(p => '<b>' + ktnlNum(d.toe[p], 1) + '</b>')));
  html += ktnlTable(['Dạng năng lượng'].concat(periods.map(p => ktnlEsc(p))), rows);
  html += '<div class="note"><b>Sản phẩm:</b> ' + ktnlEsc(d.products.join(', ') || '-')
    + '<br><b>Nguyên liệu:</b> ' + ktnlEsc(d.materials.join(', ') || '-')
    + '<br><b>Mức sử dụng:</b> ' + ktnlEsc(d.sec.join(', ') || '-') + '</div>';
  return html + ktnlWarnBlock(d.warnings);
}

/** Dòng tóm tắt file giải pháp và cảnh báo; bảng giải pháp do ktnlRenderSel vẽ. */
function ktnlRenderGp(d) {
  return '<div><b>Công ty:</b> ' + ktnlEsc(d.company || '-')
    + ' &nbsp;·&nbsp; <b>Giá điện:</b> ' + ktnlNum(d.elec_price, 0) + ' VNĐ/kWh'
    + ' &nbsp;·&nbsp; <b>Số giải pháp:</b> ' + d.solutions.length + '</div>'
    + ktnlWarnBlock(d.warnings);
}

/** Gom các trường form của yêu cầu sinh báo cáo hoặc bản nháp ('dlnl' | 'gp'): {fd, error}. */
function ktnlFormData(kind) {
  const hasPicks = ktnlPicks.length > 0;
  if (kind === 'dlnl' && !ktnlFiles.dlnl) return { error: 'Chưa chọn file dữ liệu năng lượng.' };
  if (kind === 'gp' && !ktnlFiles.gp && !hasPicks) {
    return { error: 'Chưa nạp file giải pháp, cũng chưa chọn giải pháp nào từ thư viện.' };
  }
  const fd = new FormData();
  if (ktnlFiles[kind]) fd.append('file', ktnlFiles[kind]);
  if (kind === 'gp') {
    const selection = ktnlSelectionPayload();
    if (selection === '[]') return { error: 'Chưa tick giải pháp nào để đưa vào báo cáo.' };
    if (selection) fd.append('selection', selection);
    fd.append('update_fields', '1');
    return { fd: fd };
  }
  const withExcel = document.getElementById('ktnl_with_excel');
  fd.append('with_excel', !withExcel || withExcel.checked ? '1' : '0');
  return { fd: fd };
}

/** Tải file trong phản hồi về máy, trả về tên file. */
async function ktnlSaveResponse(res, fallbackName) {
  const blob = await res.blob();
  const disp = res.headers.get('Content-Disposition') || '';
  const m = disp.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i);
  let name = m ? decodeURIComponent(m[1]) : fallbackName;
  if (typeof PltArchive !== 'undefined') name = PltArchive.received(res, name);
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1500);
  return name;
}

/** Tải file Excel nhập số liệu cho các giải pháp đã chọn. */
async function ktnlGpWorkbook() {
  const say = (message, isError) => ktnlSay(message, isError, 'gp', 'book_msg');
  const company = (document.getElementById('ktnl_gp_company') || {}).value || '';
  say('Đang tạo file Excel…');
  try {
    const res = await fetch('/api/ktnl/gp-workbook', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ids: ktnlPicks.map(x => x.id), company: company })
    });
    if (!res.ok) {
      let msg = 'Lỗi ' + res.status;
      try { msg = (await res.json()).error || msg; } catch (e) { /* phản hồi không phải JSON */ }
      say(msg, true);
      return;
    }
    say('Đã tải: ' + await ktnlSaveResponse(res, 'GP TKNL.xlsx'));
  } catch (err) {
    say('Lỗi kết nối: ' + err.message, true);
  }
}

/** Gọi API sinh báo cáo và tải file về. */
async function ktnlGenerate(kind) {
  const say = (message, isError) => ktnlSay(message, isError, kind);
  const form = ktnlFormData(kind);
  if (form.error) { say(form.error, true); return; }
  const fd = form.fd;
  const edits = {};
  const unused = !ktnlDraft[kind] && ktnlFiles[kind]
    && ktnlDraftHasEdits(ktnlDraftRead(ktnlDraftKey(kind)));
  const unusedNote = unused
    ? '. Bản sửa đã lưu chưa được dùng: bấm "Xem và sửa nội dung" rồi xuất lại nếu cần' : '';
  const hasSource = kind === 'dlnl' ? !!ktnlFiles.dlnl : !!ktnlFiles.gp || ktnlPicks.length > 0;
  if (ktnlDraft[kind] && hasSource) {
    if (ktnlDraft[kind].stale) {
      say('Đang tải lại nội dung đã sửa…');
      if (!(await ktnlDraftLoad(kind))) {
        say('Không tải lại được bản nháp, hãy xem lại phần "Xem và sửa nội dung".', true);
        return;
      }
    }
    const st = ktnlDraft[kind];
    const pending = st.sections.some(sec => {
      const c = st.items[sec.id] && st.items[sec.id].candidate;
      return !!c && c.label === KTNL_STALE_LABEL;
    });
    if (pending) {
      say('Có mục mà bản gốc đã thay đổi, hãy xem lại (dùng hoặc bỏ bản sửa cũ) trước khi xuất.', true);
      return;
    }
    Object.assign(edits, ktnlDraftEdits(kind));
  }
  if (Object.keys(edits).length) fd.append('edits', JSON.stringify(edits));

  const url = kind === 'dlnl' ? '/api/ktnl/generate-dlnl' : '/api/ktnl/generate-gp';
  say('Đang sinh báo cáo, vui lòng đợi…');
  const progHost = document.getElementById(kind === 'gp' ? 'ktnl_gp_progress_bar' : 'ktnl_progress_bar');
  const prog = (typeof PltProgress !== 'undefined' && progHost) ? PltProgress.create(progHost) : null;
  try {
    const headers = typeof PltArchive !== 'undefined' ? PltArchive.headers() : {};
    const req = (typeof PltProgress !== 'undefined')
      ? PltProgress.request(url, { body: fd, headers: headers, expectedMs: 20000, onProgress: (info) => { if (prog) prog.update(info); } })
      : fetch(url, { method: 'POST', body: fd, headers: headers });
    const res = await req;
    if (!res.ok) {
      if (prog) prog.fail('Thất bại');
      let msg = 'Lỗi ' + res.status;
      try { msg = (await res.json()).error || msg; } catch (e) { /* phản hồi không phải JSON */ }
      say(msg, true);
      return;
    }
    const name = await ktnlSaveResponse(res, 'bao-cao-ktnl.docx');
    if (prog) prog.done('Hoàn tất');
    let notes = [];
    const raw = res.headers.get('X-Ktnl-Edit-Warnings');
    if (raw) {
      try { notes = JSON.parse(decodeURIComponent(raw)); } catch (e) { /* header hỏng thì bỏ qua */ }
    }
    say('Đã tạo xong: ' + name + unusedNote + (notes.length ? '. Lưu ý: ' + notes.join(' ') : ''));
  } catch (err) {
    if (prog) prog.fail('Thất bại');
    say('Lỗi kết nối: ' + err.message, true);
  }
}

/* ── kéo thả file vào vùng chọn ── */
document.addEventListener('DOMContentLoaded', () => {
  ['dlnl', 'gp'].forEach(kind => {
    const zone = document.getElementById('ktnl_' + kind + '_zone');
    if (!zone) return;
    ['dragenter', 'dragover', 'dragleave', 'drop'].forEach(ev => zone.addEventListener(ev, e => {
      e.preventDefault(); e.stopPropagation();
    }));
    zone.addEventListener('drop', e => {
      const f = e.dataTransfer.files && e.dataTransfer.files[0];
      if (!f) return;
      const input = document.getElementById('ktnl_' + kind + '_input');
      const dt = new DataTransfer();
      dt.items.add(f);
      input.files = dt.files;
      ktnlPickFile(input, kind);
    });
  });

  const status = document.querySelectorAll('[data-ktnl-status]');
  if (!status.length) return;
  fetch('/api/ktnl/health').then(r => r.json()).then(d => {
    ktnlAiHost = d.ai_host || '';
    ['dlnl', 'gp'].forEach(k => { if (ktnlDraft[k]) ktnlDraftRender(k); });
    const parts = ['Module ktnl v' + ktnlEsc(d.version)];
    parts.push(d.base_docx ? 'mẫu Word: có' : 'mẫu Word: THIẾU base.docx');
    parts.push(d.word_com ? 'Word COM: sẵn sàng' : 'Word COM: không có');
    status.forEach(el => { el.innerHTML = parts.join(' · '); });
  }).catch(() => {
    status.forEach(el => { el.textContent = 'Không kết nối được API KTNL.'; });
  });
});


/* ══════════════════ Thư viện giải pháp ══════════════════ */

/** Gọi tìm kiếm sau khi người dùng ngừng gõ. */
function ktnlCatalogDebounced() {
  clearTimeout(ktnlCatTimer);
  ktnlCatTimer = setTimeout(ktnlCatalogSearch, 300);
}

/** Chọn nhóm giải pháp và tải lại danh sách. */
function ktnlCatalogPick(cat) {
  ktnlCatCategory = (ktnlCatCategory === cat) ? '' : cat;
  ktnlCatalogSearch();
}

/** Tải danh mục giải pháp theo từ khoá và nhóm đang chọn. */
async function ktnlCatalogSearch() {
  const q = (document.getElementById('ktnl_cat_q') || {}).value || '';
  const url = '/api/ktnl/catalog?q=' + encodeURIComponent(q)
    + '&category=' + encodeURIComponent(ktnlCatCategory);
  try {
    const d = await (await fetch(url)).json();
    const chips = document.getElementById('ktnl_cat_chips');
    if (chips) {
      chips.innerHTML = (d.categories || []).map(c =>
        '<button type="button" class="chip' + (ktnlCatCategory === c.id ? ' active' : '')
        + '" onclick="ktnlCatalogPick(' + ktnlJsArg(c.id) + ')">' + ktnlEsc(c.name) + ' (' + ktnlEsc(c.count) + ')</button>'
      ).join('');
    }
    const count = document.getElementById('ktnl_cat_count');
    if (count) count.textContent = d.count + ' giải pháp';
    const list = document.getElementById('ktnl_cat_list');
    if (!list) return;
    if (!d.solutions.length) {
      list.innerHTML = '<span class="muted">Không có giải pháp nào khớp.</span>';
      return;
    }
    d.solutions.forEach(e => { ktnlCatMap[e.id] = e; });
    list.innerHTML = d.solutions.map(e => {
      const added = ktnlPicks.some(x => x.id === e.id);
      const meta = [e.category_name];
      if (e.narrative_only) meta.push('chỉ có mô tả');
      else meta.push(e.n_inputs + ' thông số cần nhập');
      if (e.has_narrative && !e.narrative_only) meta.push('có mô tả mẫu');
      if (e.lifetime) meta.push('tuổi thọ ' + e.lifetime + ' năm');
      return '<div class="cat-row">'
        + '<input type="checkbox" aria-label="Chọn" ' + (added ? 'checked' : '')
        + ' onchange="ktnlPickToggle(' + ktnlJsArg(e.id) + ')">'
        + '<div class="cat-row-body" tabindex="0" role="button" onclick="ktnlCatalogDetail(' + ktnlJsArg(e.id) + ')">'
        + '<div class="cat-row-title">' + ktnlEsc(e.name) + '</div>'
        + '<div class="cat-row-meta">' + ktnlEsc(meta.join(' · '))
        + '</div></div></div>';
    }).join('');
  } catch (err) {
    ktnlSay('Không tải được thư viện giải pháp: ' + err.message, true, 'gp');
  }
}

/** Hiện chi tiết một giải pháp mẫu. */
async function ktnlCatalogDetail(id) {
  const box = document.getElementById('ktnl_cat_detail');
  if (!box) return;
  box.innerHTML = 'Đang tải…';
  try {
    const e = await (await fetch('/api/ktnl/catalog/' + encodeURIComponent(id))).json();
    if (e.error) { box.textContent = e.error; return; }
    let html = '<div class="cat-row-title">' + ktnlEsc(e.name) + '</div>'
      + '<div class="cat-row-meta">'
      + ktnlEsc(e.category_name) + ' · vị trí gợi ý: ' + ktnlEsc(e.location)
      + (e.lifetime ? ' · tuổi thọ ' + ktnlEsc(e.lifetime) + ' năm' : '') + '</div>';
    if (e.narrative_info) {
      const n = e.narrative_info, pv = e.narrative_preview || {};
      html += '<div class="draft-group">Mô tả mẫu ('
        + ktnlEsc(n.words_hien_trang + n.words_de_xuat) + ' từ)</div>';
      if (pv.hien_trang) {
        html += '<div class="note"><i>Hiện trạng:</i> ' + ktnlEsc(ktnlCut(pv.hien_trang, 320)) + '</div>';
      }
      if (pv.de_xuat) {
        html += '<div class="note"><i>Đề xuất:</i> ' + ktnlEsc(ktnlCut(pv.de_xuat, 320)) + '</div>';
      }
      if (n.flags && n.flags.length) {
        html += '<div class="note text-warn">Lưu ý: '
          + ktnlEsc(n.flags.join('; ')) + '</div>';
      }
    } else {
      html += '<div class="note muted">Chưa có file mô tả cho giải pháp này.</div>';
    }
    if (e.checklist && e.checklist.length) {
      html += '<div class="draft-group">Thông số cần khảo sát ('
        + e.checklist.length + ')</div><ul class="ms-3">'
        + e.checklist.map(x => '<li>' + ktnlEsc(x) + '</li>').join('') + '</ul>';
    }
    if (e.capex && e.capex.length) {
      html += '<div class="draft-group">Hạng mục đầu tư thường có</div>'
        + '<ul class="ms-3">'
        + e.capex.map(c => '<li>' + ktnlEsc(c.item) + (c.unit ? ' (' + ktnlEsc(c.unit) + ')' : '') + '</li>').join('')
        + '</ul>';
    }
    if (e.file) {
      html += '<div class="note muted">'
        + 'File mẫu: ' + ktnlEsc(e.file) + '</div>';
    }
    box.innerHTML = html;
  } catch (err) {
    box.textContent = 'Lỗi: ' + err.message;
  }
}


/* ══════════════════ Chọn giải pháp đưa vào báo cáo ══════════════════ */

/** Chọn hoặc bỏ một giải pháp thư viện ở bước 1. */
function ktnlPickToggle(id) {
  const i = ktnlPicks.findIndex(x => x.id === id);
  if (i >= 0) ktnlPicks.splice(i, 1);
  else if (ktnlCatMap[id]) ktnlPicks.push({ id: id, name: ktnlCatMap[id].name });
  ktnlRenderPicks();
  ktnlCatalogSearch();
}

/** Đổi thứ tự giải pháp đã chọn: dir = -1 đưa lên, +1 đưa xuống. */
function ktnlPickMove(i, dir) {
  const j = i + dir;
  if (j < 0 || j >= ktnlPicks.length) return;
  const t = ktnlPicks[i]; ktnlPicks[i] = ktnlPicks[j]; ktnlPicks[j] = t;
  ktnlRenderPicks();
}

/** Bỏ một giải pháp khỏi danh sách đã chọn. */
function ktnlPickRemove(i) {
  ktnlPicks.splice(i, 1);
  ktnlRenderPicks();
  ktnlCatalogSearch();
}

/** Vẽ danh sách giải pháp đã chọn; GP1 nội vi luôn đứng đầu và khoá. */
function ktnlRenderPicks() {
  if (!ktnlFiles.gp) ktnlDraftStale('gp');
  const host = document.getElementById('ktnl_pick_list');
  if (!host) return;
  const first = ktnlEl('div', '', 'pick-row');
  first.append(ktnlEl('i', '', 'bi bi-lock'), ktnlEl('span', '1. Quản lý nội vi và bảo dưỡng (luôn có)', 'pick-name'));
  const rows = ktnlPicks.map((x, i) => {
    const line = ktnlEl('div', '', 'pick-row');
    const up = ktnlIconButton('bi-arrow-up', 'Đưa lên', () => ktnlPickMove(i, -1));
    const down = ktnlIconButton('bi-arrow-down', 'Đưa xuống', () => ktnlPickMove(i, 1));
    up.disabled = i === 0;
    down.disabled = i === ktnlPicks.length - 1;
    line.append(ktnlEl('span', (i + 2) + '. ' + x.name, 'pick-name'), up, down,
      ktnlIconButton('bi-x-lg', 'Bỏ', () => ktnlPickRemove(i)));
    return line;
  });
  host.replaceChildren(first, ...rows);
}

/** Nạp danh sách giải pháp đọc được từ file Excel. */
function ktnlLoadSelection(d) {
  ktnlSel = d.solutions.map(s => ({
    src: 'excel', index: s.index, key: s.key, name: s.name, group: s.group,
    invest: s.invest, save_cost: s.save_cost, payback: s.payback_months,
    checked: true, locked: !!s.locked, narr: 'auto', options: s.narr_options || [],
    narr_ok: !!s.narr_ok, score: s.catalog_score || 0
  }));
  ktnlRenderSel();
}

/** Tick hoặc bỏ tick một giải pháp của file (GP1 luôn giữ). */
function ktnlSelToggle(i, on) {
  if (ktnlSel[i].locked) return;
  ktnlSel[i].checked = on;
  ktnlRenderSel();
}

/** Đổi thứ tự: dir = -1 đưa lên, +1 đưa xuống; không mục nào vượt GP1. */
function ktnlSelMove(i, dir) {
  const j = i + dir;
  if (j < 0 || j >= ktnlSel.length || ktnlSel[i].locked || ktnlSel[j].locked) return;
  const t = ktnlSel[i]; ktnlSel[i] = ktnlSel[j]; ktnlSel[j] = t;
  ktnlRenderSel();
}

/** Chọn mẫu mô tả cho một giải pháp: auto, none hoặc khoá của mẫu. */
function ktnlSelNarr(i, v) { ktnlSel[i].narr = v; ktnlRenderSel(); }

/** Chuỗi JSON gửi lên máy chủ: có file thì theo file, không thì theo thư viện đã chọn. */
function ktnlSelectionPayload() {
  if (!ktnlFiles.gp) {
    if (!ktnlPicks.length) return null;
    return JSON.stringify(ktnlPicks.map(x => ({ src: 'library', id: x.id, narr: null })));
  }
  if (!ktnlSel.length) return null;
  return JSON.stringify(ktnlSel.filter(x => x.checked).map(x => ({
    src: 'excel', index: x.index, key: x.key,
    narr: x.narr === 'auto' ? null : (x.narr === 'none' ? '' : x.narr) })));
}

/** Ô chọn mẫu mô tả của một giải pháp trong file Excel. */
function ktnlNarrSelect(i, it) {
  const opts = it.options || [];
  const best = opts[0];
  const pct = Math.min(100, Math.round((it.score || 0) * 100));
  const auto = (it.narr_ok && best)
    ? 'Tự động: ' + ktnlCut(best.title, 56) + ' (khớp ' + pct + '%)'
    : 'Tự động: không dùng, chưa có mẫu đủ khớp';
  let h = '<select class="input input--sm" onchange="ktnlSelNarr(' + i + ', this.value)">'
    + '<option value="auto"' + (it.narr === 'auto' ? ' selected' : '') + '>' + ktnlEsc(auto) + '</option>'
    + '<option value="none"' + (it.narr === 'none' ? ' selected' : '') + '>Không dùng mô tả mẫu</option>';
  opts.forEach(o => {
    h += '<option value="' + ktnlEsc(o.key) + '"' + (it.narr === o.key ? ' selected' : '') + '>'
      + ktnlEsc(ktnlCut(o.title, 60)) + ' (' + ktnlEsc(o.words) + ' từ)</option>';
  });
  return h + '</select>';
}

/** Vẽ lại danh sách giải pháp đọc từ file và dòng tổng hợp. */
function ktnlRenderSel() {
  ktnlDraftStale('gp');
  const body = document.getElementById('ktnl_sel_body');
  const sum = document.getElementById('ktnl_sel_summary');
  if (!body) return;
  if (!ktnlSel.length) {
    body.innerHTML = '';
    if (sum) sum.textContent = '';
    return;
  }

  const nhom = { 1: 'I', 2: 'II', 3: 'III' };
  let n = 0, invest = 0, save = 0;
  const rows = ktnlSel.map((x, i) => {
    let pos = '';
    if (x.checked) {
      n += 1; pos = n;
      if (typeof x.invest === 'number') invest += x.invest;
      if (typeof x.save_cost === 'number') save += x.save_cost;
    }
    const dim = x.checked ? '' : 'off';
    const up = i === 0 || ktnlSel[i - 1].locked;
    const moves = x.locked ? '' : '<button type="button" class="icon-btn" title="Đưa lên" aria-label="Đưa lên" onclick="ktnlSelMove(' + i + ',-1)"'
      + (up ? ' disabled' : '') + '><i class="bi bi-arrow-up"></i></button>'
      + '<button type="button" class="icon-btn" title="Đưa xuống" aria-label="Đưa xuống" onclick="ktnlSelMove(' + i + ',1)"'
      + (i === ktnlSel.length - 1 ? ' disabled' : '') + '><i class="bi bi-arrow-down"></i></button>';
    return '<tr class="' + dim + '">'
      + '<td><input type="checkbox" ' + (x.checked ? 'checked' : '')
      + (x.locked ? ' disabled' : '') + ' onchange="ktnlSelToggle(' + i + ', this.checked)"></td>'
      + '<td>' + (pos || '–') + '</td>'
      + '<td class="sol-name">' + ktnlEsc(x.name) + '</td>'
      + '<td class="nowrap">' + (x.group ? 'Nhóm ' + ktnlEsc(nhom[x.group] || x.group) : '–') + '</td>'
      + '<td class="num">' + ktnlNum(x.invest, 1) + '</td>'
      + '<td class="num">' + ktnlNum(x.save_cost, 1) + '</td>'
      + '<td class="num">' + ktnlNum(x.payback, 1) + '</td>'
      + '<td>' + (x.locked ? 'Nội dung cố định' : ktnlNarrSelect(i, x)) + '</td>'
      + '<td class="nowrap">' + moves + '</td></tr>';
  }).join('');

  body.innerHTML = '<div class="table-scroll"><table class="table-plain">'
    + '<thead><tr><th></th><th>TT</th><th>Giải pháp</th><th>Nhóm</th>'
    + '<th class="num">Đầu tư<br>(tr.VNĐ)</th>'
    + '<th class="num">Tiết kiệm<br>(tr.VNĐ/năm)</th>'
    + '<th class="num">Hoàn vốn<br>(tháng)</th>'
    + '<th>Mẫu mô tả</th><th></th></tr></thead>'
    + '<tbody>' + rows + '</tbody></table></div>';
  if (sum) {
    sum.innerHTML = 'Đã chọn <b>' + n + '</b>/' + ktnlSel.length + ' giải pháp'
      + ' · đầu tư ' + ktnlNum(invest, 1) + ' tr.VNĐ · tiết kiệm ' + ktnlNum(save, 1) + ' tr.VNĐ/năm';
  }
}

document.addEventListener('DOMContentLoaded', () => { ktnlCatalogSearch(); ktnlRenderPicks(); });

/* ══════════════════ Xem và sửa nội dung ══════════════════ */

/** Phần tử trong thẻ nháp của một phần: card, msg, count, body. */
function ktnlDraftPart(kind, part) {
  return document.getElementById((kind === 'gp' ? 'ktnl_gp_' : 'ktnl_') + 'draft_' + part);
}

/** Dòng trạng thái của thẻ nháp. */
function ktnlDraftSay(kind, msg, isError) {
  ktnlSay(msg, isError, kind, 'draft_msg');
}

/** Khoá lưu bản sửa dở theo phần và file nguồn. */
function ktnlDraftKey(kind) {
  const f = ktnlFiles[kind];
  return 'ktnl_draft:' + kind + ':' + (f ? f.name + ':' + f.size + ':' + f.lastModified : 'library');
}

/** Đọc bản sửa đã lưu trong trình duyệt; null nếu không có hoặc không đọc được. */
function ktnlDraftRead(key) {
  try {
    const v = JSON.parse(localStorage.getItem(key));
    return v && typeof v === 'object' ? v : null;
  } catch (e) {
    return null;
  }
}

/** Tự lưu các sửa dở (không lưu số liệu và bản gốc). */
function ktnlDraftSave(kind) {
  const st = ktnlDraft[kind];
  if (!st) return;
  try {
    localStorage.setItem(st.key, JSON.stringify(st.items));
  } catch (e) { /* trình duyệt chặn hoặc đầy bộ nhớ: bỏ qua */ }
}

/** Bản lưu có mục nào đã sửa hoặc đã duyệt hay không. */
function ktnlDraftHasEdits(saved) {
  return Object.values(saved || {}).some(v => !!v && (typeof v.text === 'string' || !!v.approved
    || (!!v.candidate && (v.candidate.label === KTNL_STALE_LABEL || v.candidate.label === KTNL_LIB_LABEL))));
}

/** Bản lưu chỉ có giải pháp thư viện thuộc báo cáo trước: không tự áp, chỉ đề xuất. */
function ktnlDraftHold(saved) {
  if (!saved) return saved;
  const held = {};
  Object.keys(saved).forEach(id => {
    const old = saved[id];
    if (!old) return;
    const cand = old.candidate || null;
    let text = typeof old.text === 'string' ? old.text : null;
    if (text === null && cand && (cand.label === KTNL_STALE_LABEL || cand.label === KTNL_LIB_LABEL)) text = cand.text;
    held[id] = {
      text: null, approved: false, sig: old.sig,
      candidate: text === null ? cand : { label: KTNL_LIB_LABEL, text: text }
    };
  });
  return held;
}

/** Ghép các sửa đã lưu với bản nháp mới tải; sửa trên bản gốc cũ không tự áp dụng. */
function ktnlDraftMerge(sections, saved) {
  const items = Object.assign({}, saved || {});
  sections.forEach(sec => {
    const old = saved && saved[sec.id];
    if (old && old.sig === sec.sig) {
      items[sec.id] = {
        text: typeof old.text === 'string' ? old.text : null,
        approved: !!old.approved, sig: sec.sig, candidate: old.candidate || null
      };
      return;
    }
    let previous = null;
    if (old && typeof old.text === 'string') previous = old.text;
    else if (old && old.candidate && old.candidate.label === KTNL_STALE_LABEL) previous = old.candidate.text;
    const kept = old && old.candidate && old.candidate.label === KTNL_LIB_LABEL ? old.candidate : null;
    items[sec.id] = {
      text: null, approved: false, sig: sec.sig,
      candidate: previous === null ? kept : { label: KTNL_STALE_LABEL, text: previous }
    };
  });
  return items;
}

/** Các mục đã sửa hoặc đã duyệt của bản nháp, để gửi kèm khi xuất Word. */
function ktnlDraftEdits(kind) {
  const st = ktnlDraft[kind];
  const out = {};
  if (!st) return out;
  st.sections.forEach(sec => {
    const item = st.items[sec.id];
    if (!item || (item.text === null && !item.approved)) return;
    const edit = { approved: !!item.approved, sig: item.sig };
    if (item.text !== null) edit.text = item.text;
    out[sec.id] = edit;
  });
  return out;
}

/** Xoá bản nháp đang mở khi đổi file nguồn (bản lưu trong trình duyệt vẫn giữ). */
function ktnlDraftDrop(kind) {
  ktnlDraft[kind] = null;
  ktnlDraftSession[kind]++;
  const body = ktnlDraftPart(kind, 'body');
  if (body && body.replaceChildren) body.replaceChildren();
  const count = ktnlDraftPart(kind, 'count');
  if (count) count.textContent = '';
  ktnlDraftSay(kind, ktnlFiles[kind] && ktnlDraftRead(ktnlDraftKey(kind))
    ? 'File này có nội dung đã sửa trước đó, bấm "Xem và sửa nội dung" để dùng lại.' : '');
}

/** Đánh dấu bản nháp đã cũ vì lựa chọn thay đổi. */
function ktnlDraftStale(kind) {
  ktnlDraftRev[kind]++;
  if (!ktnlDraft[kind]) return;
  ktnlDraft[kind].stale = true;
  ktnlDraftSay(kind, 'Lựa chọn đã đổi, hãy tải lại nội dung', true);
}

/** Tải bản nháp từ máy chủ; trả true nếu thành công. */
async function ktnlDraftLoad(kind) {
  const form = ktnlFormData(kind);
  if (form.error) { ktnlDraftSay(kind, form.error, true); return false; }
  form.fd.append('kind', kind);
  const session = ++ktnlDraftSession[kind];
  const rev = ktnlDraftRev[kind];
  const key = ktnlDraftKey(kind);
  ktnlDraftSay(kind, 'Đang đọc nội dung…');
  try {
    const res = await fetch('/api/ktnl/draft', { method: 'POST', body: form.fd });
    const data = await res.json();
    if (session !== ktnlDraftSession[kind]) return false;
    if (!res.ok) { ktnlDraftSay(kind, data.error || 'Không tạo được bản nháp.', true); return false; }
    const prev = ktnlDraft[kind];
    let saved = prev && prev.key === key ? prev.items : null;
    if (!saved) {
      saved = ktnlDraftRead(key);
      if (kind === 'gp' && !ktnlFiles.gp) saved = ktnlDraftHold(saved);
    }
    ktnlDraft[kind] = {
      key: key, sections: data.sections, items: ktnlDraftMerge(data.sections, saved),
      warnings: data.warnings, stale: rev !== ktnlDraftRev[kind]
    };
    ktnlDraftSave(kind);
    ktnlDraftRender(kind);
    ktnlDraftSay(kind, ktnlDraft[kind].stale ? 'Lựa chọn đã đổi, hãy tải lại nội dung'
      : 'Đã tải ' + data.sections.length + ' mục.', ktnlDraft[kind].stale);
    return true;
  } catch (err) {
    if (session === ktnlDraftSession[kind]) ktnlDraftSay(kind, 'Lỗi kết nối: ' + err.message, true);
    return false;
  }
}

/** Tạo phần tử kèm chữ (luôn dùng textContent) và class. */
function ktnlEl(tag, text, cls) {
  const el = document.createElement(tag);
  if (text) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}

/** Nút nhỏ gắn hàm xử lý. */
function ktnlButton(text, onClick) {
  const btn = ktnlEl('button', text);
  btn.type = 'button';
  btn.className = 'btn-ghost btn-sm';
  btn.addEventListener('click', onClick);
  return btn;
}

/** Nút chỉ có icon; nhãn dùng cho title và trình đọc màn hình. */
function ktnlIconButton(icon, label, onClick) {
  const btn = ktnlEl('button', '', 'icon-btn');
  btn.type = 'button';
  btn.title = label;
  btn.ariaLabel = label;
  btn.append(ktnlEl('i', '', 'bi ' + icon));
  btn.addEventListener('click', onClick);
  return btn;
}

/** Ô văn bản nhiều dòng. */
function ktnlTextBox(value, readOnly) {
  const box = ktnlEl('textarea', '', 'input');
  box.value = value;
  box.readOnly = !!readOnly;
  box.rows = Math.min(14, Math.max(3, value.split('\n').length + Math.floor(value.length / 110)));
  return box;
}

/** Cập nhật đếm số mục đã duyệt. */
function ktnlDraftCount(kind) {
  const st = ktnlDraft[kind];
  const el = ktnlDraftPart(kind, 'count');
  if (!st || !el) return;
  const done = st.sections.filter(s => st.items[s.id] && st.items[s.id].approved).length;
  el.textContent = done + '/' + st.sections.length + ' mục đã duyệt';
}

/** Dữ liệu một mục gửi tới các API kiểm tra số và AI. */
function ktnlSectionPayload(sec, text, instruction) {
  return {
    title: sec.group + ' - ' + sec.title, text: text, original: sec.text,
    facts: sec.facts, instruction: instruction || ''
  };
}

/** Gọi API nhận JSON; ném lỗi kèm thông báo của máy chủ. */
async function ktnlPostJson(url, payload, method = 'POST') {
  const res = await fetch(url, {
    method: method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload)
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Lỗi ' + res.status);
  return data;
}

/** Hiện cảnh báo số lạ của văn bản trong ô; bỏ phản hồi đã cũ. */
async function ktnlDraftCheck(sec, box, line) {
  const text = box.value;
  if (text === sec.text) { line.textContent = ''; return; }
  try {
    const d = await ktnlPostJson('/api/ktnl/check-numbers', ktnlSectionPayload(sec, text));
    if (box.value !== text) return;
    line.textContent = d.numbers.length ? 'Số không có trong dữ liệu: ' + d.numbers.join('; ') : '';
  } catch (err) {
    if (box.value === text) line.textContent = 'Không kiểm tra được số: ' + err.message;
  }
}

/** Dựng khung một mục của bản nháp. */
function ktnlDraftBlock(kind, sec) {
  const st = ktnlDraft[kind];
  const item = st.items[sec.id];
  const muted = 'hint';
  const warnStyle = 'hint text-err';
  const sources = { auto: 'Tự động từ số liệu', slot: 'File nội dung', library: 'Thư viện',
                    placeholder: 'Khung nhắc' };
  const block = ktnlEl('div', '', 'draft-item');

  const head = ktnlEl('div', '', 'draft-head');
  const edited = ktnlEl('span', 'Đã sửa', 'hint text-warn');
  head.append(ktnlEl('b', sec.title), ktnlEl('span', sources[sec.source] || sec.source, muted), edited);

  const tooLong = sec.text.length > KTNL_MAX_TEXT;     // máy chủ không nhận bản sửa dài hơn
  if (tooLong) item.text = null;
  const box = ktnlTextBox(item.text === null ? sec.text : item.text, tooLong);
  if (!tooLong) box.maxLength = KTNL_MAX_TEXT;
  const numbers = ktnlEl('div', '', warnStyle);

  const facts = ktnlEl('details', '', muted);
  const list = ktnlEl('ul');
  sec.facts.forEach(f => list.append(ktnlEl('li', f)));
  facts.append(ktnlEl('summary', 'Số liệu nguồn'), list);

  const actions = ktnlEl('div', '', 'draft-actions');
  const approve = ktnlEl('label', '', 'check');
  const check = ktnlEl('input');
  check.type = 'checkbox';
  check.checked = !!item.approved;
  approve.append(check, ktnlEl('span', 'Đã duyệt'));
  const ask = ktnlEl('input', '', 'input input--sm draft-ask');
  ask.type = 'text';
  ask.maxLength = 2000;
  ask.placeholder = 'Yêu cầu thêm cho AI';
  st.asks = st.asks || {};                              // chỉ giữ trong bộ nhớ
  ask.value = st.asks[sec.id] || '';
  ask.addEventListener('input', () => { st.asks[sec.id] = ask.value; });
  const status = ktnlEl('div', '', muted);
  const candidateHost = ktnlEl('div');

  const refresh = () => {
    edited.style.display = item.text === null ? 'none' : '';
    check.checked = !!item.approved;
    ktnlDraftSave(kind);
    ktnlDraftCount(kind);
  };
  let timer = null;
  box.addEventListener('input', () => {
    item.text = box.value === sec.text ? null : box.value;
    item.approved = false;
    refresh();
    clearTimeout(timer);
    timer = setTimeout(() => ktnlDraftCheck(sec, box, numbers), 600);
  });
  check.addEventListener('change', () => { item.approved = check.checked; refresh(); });

  const showCandidate = () => {
    candidateHost.replaceChildren();
    const cand = item.candidate;
    if (!cand || tooLong) return;
    const view = ktnlTextBox(cand.text, true);
    const lost = ktnlEl('div', (cand.warnings || []).join(' '), warnStyle);
    const found = ktnlEl('div', '', warnStyle);
    const row = ktnlEl('div', '', 'draft-actions');
    row.append(
      ktnlButton('Dùng bản này', () => {
        if (cand.text.length > KTNL_MAX_TEXT) {
          status.textContent = 'Bản này dài quá ' + KTNL_MAX_TEXT + ' ký tự nên không dùng được.';
          return;
        }
        item.text = cand.text === sec.text ? null : cand.text;
        item.approved = false;
        item.candidate = null;
        box.value = cand.text;
        refresh();
        showCandidate();
        ktnlDraftCheck(sec, box, numbers);
      }),
      ktnlButton('Bỏ', () => { item.candidate = null; refresh(); showCandidate(); }));
    candidateHost.append(ktnlEl('div', cand.label, 'draft-group'),
      view, lost, found, row);
    ktnlDraftCheck(sec, view, found);
  };

  if (tooLong) {
    actions.append(approve, ktnlEl('div', 'Mục quá dài (hơn ' + KTNL_MAX_TEXT
      + ' ký tự), không sửa được trên web; hãy sửa trong file Word.', warnStyle));
  } else {
    actions.append(approve,
      ktnlButton('Khôi phục bản gốc', () => {
        item.text = null;
        item.approved = false;
        box.value = sec.text;
        numbers.textContent = '';
        refresh();
      }));
    if (ktnlAiHost) {
      const rewrite = ktnlButton('Nhờ AI viết lại', async () => {
        rewrite.disabled = true;
        status.textContent = 'Đang gửi tới dịch vụ AI…';
        try {
          const d = await ktnlPostJson('/api/ktnl/ai/rewrite', ktnlSectionPayload(sec, box.value, ask.value));
          const cur = ktnlDraft[kind];
          const target = cur && cur.key === st.key ? cur.items[sec.id] : null;
          if (!target || target.sig !== sec.sig) return;    // nháp đã đổi: bỏ kết quả
          target.candidate = { label: 'Bản AI đề xuất', text: d.text, warnings: d.warnings };
          ktnlDraftSave(kind);
          status.textContent = '';
          // khối này có thể đã bị vẽ lại (đổi cài đặt AI) trong lúc chờ
          if (cur === st && block.isConnected !== false) showCandidate(); else ktnlDraftRender(kind);
        } catch (err) {
          status.textContent = 'Lỗi: ' + err.message;
        } finally {
          rewrite.disabled = false;
        }
      });
      actions.append(ask, rewrite, ktnlEl('div',
        'Bấm nút này sẽ gửi nội dung và số liệu của mục tới ' + ktnlAiHost + '.', muted));
    }

  }

  block.append(head, box, numbers, facts, actions, status, candidateHost);
  edited.style.display = item.text === null ? 'none' : '';
  showCandidate();
  if (item.text !== null) ktnlDraftCheck(sec, box, numbers);
  return block;
}

/** Vẽ toàn bộ bản nháp của một phần. */
function ktnlDraftRender(kind) {
  const st = ktnlDraft[kind];
  const body = ktnlDraftPart(kind, 'body');
  if (!st || !body) return;
  body.replaceChildren();
  body.insertAdjacentHTML('beforeend', ktnlWarnBlock(st.warnings));
  let group = null;
  st.sections.forEach(sec => {
    if (sec.group !== group) {
      group = sec.group;
      body.append(ktnlEl('div', group, 'draft-group'));
    }
    body.append(ktnlDraftBlock(kind, sec));
  });
  ktnlDraftCount(kind);
}

/* ══════════════════ Cài đặt AI ══════════════════ */

/** Phần tử của hộp cài đặt AI. */
function ktnlAiEl(name) {
  return document.getElementById('ktnl_ai_' + name);
}

/** Dòng trạng thái của hộp cài đặt AI. */
function ktnlAiSay(msg, isError) {
  ktnlSay(msg, isError, 'dlnl', 'ai_msg');
}

/** Gợi ý của ô khoá: chỉ giữ được khoá cũ khi địa chỉ là địa chỉ đã lưu trong app. */
function ktnlAiHint() {
  const d = ktnlAiSaved;
  const keep = !!d && d.source === 'app'
    && ktnlAiEl('url').value.trim().replace(/\/+$/, '') === d.url;
  ktnlAiEl('key').placeholder = keep ? 'Để trống là giữ khoá cũ' : 'Nhập khoá API';
}

/** Người dùng sửa địa chỉ: danh sách mô hình cũ không còn đúng. */
function ktnlAiUrlInput() {
  ktnlAiEl('models').replaceChildren();
  ktnlAiHint();
}

/** Điền hộp cài đặt theo phản hồi của máy chủ. */
function ktnlAiFill(d) {
  ktnlAiSaved = d;
  const known = Object.keys(KTNL_AI_URLS).find(k => KTNL_AI_URLS[k] === d.url);
  const service = known || (d.source ? 'other' : 'gemini');
  ktnlAiEl('service').value = service;
  ktnlAiEl('url').value = d.source ? d.url : KTNL_AI_URLS.gemini;
  ktnlAiEl('url').readOnly = service !== 'other';
  ktnlAiEl('model').value = d.model;
  ktnlAiEl('key').value = '';
  ktnlAiEl('models').replaceChildren();
  ktnlAiEl('delete').disabled = d.source !== 'app';
  ktnlAiHint();
}

/** Mở hộp cài đặt và đọc cài đặt đang dùng; máy khác bị từ chối thì các ô vẫn khoá. */
async function ktnlAiOpen() {
  const session = ++ktnlAiSession;
  ktnlAiEl('fields').disabled = true;
  ktnlAiEl('key').value = '';
  ktnlAiSay('Đang đọc cài đặt…');
  ktnlAiEl('dialog').showModal();
  try {
    const res = await fetch('/api/ktnl/ai/settings');
    const d = await res.json();
    if (session !== ktnlAiSession) return;
    if (!res.ok) { ktnlAiSay(d.error || 'Lỗi ' + res.status, true); return; }
    ktnlAiFill(d);
    ktnlAiEl('fields').disabled = false;
    ktnlAiSay(d.source === 'env'
      ? 'Đang dùng cài đặt từ biến môi trường. Muốn lưu trong app thì nhập khoá API.' : '');
  } catch (err) {
    if (session === ktnlAiSession) ktnlAiSay('Lỗi kết nối: ' + err.message, true);
  }
}

/** Đổi dịch vụ: không mang mô hình và khoá của dịch vụ này sang dịch vụ kia. */
function ktnlAiService() {
  const address = KTNL_AI_URLS[ktnlAiEl('service').value];
  ktnlAiEl('url').value = address || '';
  ktnlAiEl('url').readOnly = !!address;
  ktnlAiEl('model').value = '';
  ktnlAiEl('models').replaceChildren();
  ktnlAiEl('key').value = '';
  ktnlAiHint();
}

/** Khoá các ô trong lúc chờ máy chủ; work nhận hàm cho biết hộp còn đúng phiên. */
async function ktnlAiRun(message, work) {
  const session = ktnlAiSession;
  const current = () => session === ktnlAiSession;
  ktnlAiEl('fields').disabled = true;
  ktnlAiSay(message);
  try {
    await work(current);
  } catch (err) {
    if (current()) ktnlAiSay('Lỗi: ' + err.message, true);
  } finally {
    if (current()) ktnlAiEl('fields').disabled = false;
  }
}

/** Lấy danh sách mô hình của dịch vụ đang nhập. */
function ktnlAiModels() {
  const payload = { url: ktnlAiEl('url').value, key: ktnlAiEl('key').value };
  return ktnlAiRun('Đang lấy danh sách mô hình…', async current => {
    const d = await ktnlPostJson('/api/ktnl/ai/models', payload);
    if (!current()) return;
    ktnlAiEl('models').replaceChildren(...d.models.map(name => {
      const option = ktnlEl('option');
      option.value = name;
      return option;
    }));
    ktnlAiSay('Có ' + d.models.length + ' mô hình, hãy chọn ở ô Mô hình.');
  });
}

/** Lưu cài đặt đang nhập. */
function ktnlAiSave() {
  const payload = {
    url: ktnlAiEl('url').value, key: ktnlAiEl('key').value, model: ktnlAiEl('model').value
  };
  return ktnlAiRun('Đang lưu…', async current => {
    const d = await ktnlPostJson('/api/ktnl/ai/settings', payload);
    ktnlAiApply(d.host);
    if (!current()) return;
    ktnlAiFill(d);
    ktnlAiSay('Đã lưu. Khi nhờ AI, nội dung được gửi tới ' + d.host + '.');
  });
}

/** Xoá khoá đã lưu trong app. */
function ktnlAiDelete() {
  return ktnlAiRun('Đang xoá…', async current => {
    const d = await ktnlPostJson('/api/ktnl/ai/settings', {}, 'DELETE');
    ktnlAiApply(d.host);
    if (!current()) return;
    ktnlAiFill(d);
    ktnlAiSay(d.source === 'env'
      ? 'Đã xoá khoá đã lưu. Đang dùng lại cài đặt từ biến môi trường.'
      : 'Đã xoá khoá đã lưu. Chức năng nhờ AI đang tắt.');
  });
}

/** Hộp đã đóng (nút Đóng hoặc phím Esc): bỏ khoá đang nhập. */
function ktnlAiClosed() {
  ktnlAiSession++;
  ktnlAiEl('key').value = '';
}

/** Máy chủ AI đổi thì vẽ lại các nháp đang mở để nút AI đúng với cài đặt. */
function ktnlAiApply(host) {
  if ((host || '') === ktnlAiHost) return;
  ktnlAiHost = host || '';
  ['dlnl', 'gp'].forEach(k => { if (ktnlDraft[k]) ktnlDraftRender(k); });
}

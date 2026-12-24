"""Nghiệm thu đợt 3, giao diện "Báo cáo KTNL": kiểm tĩnh và JS chạy bằng node với DOM giả."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app import app
from modules.baocao_ktnl import ho_so, kho, viec

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "templates" / "components"
WORKSPACE = TEMPLATES / "workspaces" / "baocao_ktnl.html"
JS = [ROOT / "static" / "js" / f"{n}.js"
      for n in ("baocao_ktnl", "baocao_ktnl_ho_so", "baocao_ktnl_noi_dung", "baocao_ktnl_dinh_muc")]
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="không có node")
EVIL = "<img src=x onerror=alert(1)>"
API = "/api/bao-cao-ktnl"


def _doc(path) -> str:
    return Path(path).read_text(encoding="utf-8")


# ══════════════════════ kiểm tĩnh ══════════════════════

def test_tcb01_trang_va_bang_cong_cu_khop_nhau():
    client = app.test_client()
    res = client.get("/ktnl/bao-cao")
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert html.count('id="workspace-bao-cao-ktnl"') == 1
    assert html.count('id="btn-tool-bao-cao-ktnl"') == 1
    assert "'ktnl/bao-cao':'bao-cao-ktnl'" in html
    switcher = _doc(TEMPLATES / "scripts" / "tool_switcher.html")
    assert "'bao-cao-ktnl': '/ktnl/bao-cao'" in switcher
    tools = re.search(r"var tools = \[(.*?)\]", html).group(1)
    allowed = re.search(r"allowedTools = \[(.*?)\]", switcher).group(1)
    assert re.findall(r"'([\w-]+)'", tools) == re.findall(r"'([\w-]+)'", allowed)
    assert html.index("js/tool_progress.js") < html.index("js/archive_format.js") \
        < html.index("js/baocao_ktnl.js") < html.index("js/baocao_ktnl_ho_so.js") \
        < html.index("js/baocao_ktnl_noi_dung.js")
    assert html.index("js/baocao_ktnl_ho_so.js") < html.index("js/baocao_ktnl_dinh_muc.js")
    assert html.index("js/ktnl_handler.js") < html.index("js/baocao_ktnl.js")


def test_tcb02_id_cu_con_du():
    saved = json.loads(_doc(ROOT / "tests" / "data" / "ui_ids_truoc_toi_uu.json"))
    for name, ids in saved.items():
        text = _doc(ROOT / "templates" / name)
        for id_ in ids:
            assert f'id="{id_}"' in text, (name, id_)


def test_tcb03_tab_nhan_va_vung_trang_thai():
    client = app.test_client()
    html = client.get("/ktnl/bao-cao").get_data(as_text=True)
    khung = html[html.index('id="workspace-bao-cao-ktnl"'):]
    khung = khung[:khung.index('id="bc-noi-dung"')]
    tabs = re.findall(r'<button[^>]*role="tab"[^>]*id="bc-tab-(\d)"[^>]*>', khung)
    assert tabs == ["1", "2", "3", "4"]
    assert 'onkeydown="handleToolSubtabKeydown(event)"' in khung
    assert re.search(r'id="bc-vung" tabindex="0" role="button"', khung)
    for id_ in ("bc-bao", "bc-viec-chu", "bc-tai-tong"):
        assert re.search(rf'id="{id_}"[^>]*role="status"', khung), id_
    src = _doc(WORKSPACE)
    for tag in re.findall(r"<(?:input|select)\b[^>]*>", src):
        if 'type="file"' in tag:
            continue
        id_ = re.search(r'id="([^"]+)"', tag)
        boc = re.search(r"<label\b(?:(?!</label>).)*?" + re.escape(tag), src, re.S)
        assert boc or (id_ and f'for="{id_.group(1)}"' in src), tag


def test_tcb04_tcb14_quy_uoc_js_va_template():
    css = _doc(ROOT / "static" / "css" / "style.css")
    emoji = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]")
    for path in JS:
        src = _doc(path)
        assert len(src.splitlines()) < 900, path.name
        for cam in ("innerHTML", "insertAdjacentHTML", "outerHTML", "document.write", "eval("):
            assert cam not in src, (path.name, cam)
        assert not emoji.search(src), path.name
        assert set(re.findall(r"\.style\.(\w+)", src)) <= {"display"}, path.name
        assert not re.search(r"\.cssText|setAttribute\('style'", src)
    src = _doc(WORKSPACE)
    assert not emoji.search(src)
    assert set(re.findall(r'style="([^"]*)"', src)) <= {"display:none;"}
    assert all(i.startswith("bc-") for i in re.findall(r'\sid="([^"{]+)', src)
               if i != "workspace-bao-cao-ktnl")
    for classes in re.findall(r'class="([^"]*)"', src):
        for name in classes.split():
            if not name.startswith("bi") and name not in ("workspace", "ktnl-workspace"):
                assert re.search(rf"\.{re.escape(name)}(?![\w-])", css), name


def test_tcb07_js_khong_chep_danh_sach_ten_truong():
    # tên trường trùng với khoá của hợp đồng JSON (he_thong, vai_tro, kew_ket_qua...) không tính
    khoa_api = {"chu_thich", "thu_tu", "he_thong", "vai_tro", "kew_ket_qua"}
    rieng = {t for fields in [*ho_so._DOI_TUONG.values(), *ho_so._DANH_SACH.values()]
             for t in fields if "_" in t} - khoa_api
    src = "".join(_doc(p) for p in JS[:2])
    found = {t for t in rieng if re.search(rf"['\".]{t}\b", src)}
    assert not found, found


def test_tcb15_tai_lieu():
    def muc(name):
        text = _doc(ROOT / name)
        return text[text.index("## Quy ước dự án"):].split("\n## ")[0].strip()

    assert muc("CLAUDE.md") == muc("AGENTS.md")
    assert "PLT_BAOCAO_KTNL_DIR" in muc("CLAUDE.md")
    text = _doc(ROOT / "docs" / "huong-dan-bao-cao-ktnl.md")
    assert "Chưa có giao diện web" not in text
    assert text.index("\n## ") == text.index("\n## Làm trên trang web")


# ══════════════════════ JS chạy bằng node ══════════════════════

HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const htmlWrites = [];
let document;
class El {
  constructor(tag) {
    this.tagName = tag.toUpperCase(); this.childNodes = []; this.parentElement = null;
    this.style = {}; this.dataset = {}; this.attrs = {}; this.listeners = {};
    this.value = ''; this.checked = false; this.disabled = false; this.hidden = false;
    this.className = ''; this.id = ''; this._text = ''; this.scrollTop = 0; this.files = [];
  }
  get children() { return this.childNodes.filter(c => c.tagName !== '#TEXT'); }
  get childElementCount() { return this.children.length; }
  get textContent() { return this._text + this.childNodes.map(c => c.textContent).join(''); }
  set textContent(v) { this.childNodes.forEach(c => c.parentElement = null); this.childNodes = []; this._text = String(v); }
  set innerHTML(v) { htmlWrites.push(String(v)); }
  set outerHTML(v) { htmlWrites.push(String(v)); }
  insertAdjacentHTML(_p, s) { htmlWrites.push(String(s)); }
  set selectedIndex(i) { const o = this.children[i]; if (o) this.value = o.value; }
  _node(c) {
    if (!(c instanceof El)) { const t = new El('#text'); t._text = String(c); c = t; }
    if (c.parentElement) c.remove();
    c.parentElement = this; return c;
  }
  append(...c) { c.forEach(x => this.childNodes.push(this._node(x))); }
  appendChild(c) { this.append(c); }
  prepend(...c) { this.childNodes.unshift(...c.map(x => this._node(x))); }
  replaceChildren(...c) {
    const list = c.slice();
    this.childNodes.forEach(x => x.parentElement = null); this.childNodes = []; this._text = '';
    this.append(...list);
  }
  remove() {
    const p = this.parentElement;
    if (p) p.childNodes.splice(p.childNodes.indexOf(this), 1);
    this.parentElement = null;
  }
  after(c) {
    const p = this.parentElement; if (!p) return;
    c = p._node(c); p.childNodes.splice(p.childNodes.indexOf(this) + 1, 0, c);
  }
  contains(x) { for (; x; x = x.parentElement) if (x === this) return true; return false; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  addEventListener(n, f) { (this.listeners[n] = this.listeners[n] || []).push(f); }
  fire(n, extra) {
    const e = Object.assign({ type: n, target: this, preventDefault() {} }, extra || {});
    return (this.listeners[n] || []).map(f => f.call(this, e));
  }
  dispatchEvent(e) { this.fire(e.type); }
  click() { this.fire('click'); }
  focus() { document.activeElement = this; }
  blur() { if (document.activeElement === this) { document.activeElement = document.body; this.fire('blur'); } }
  scrollIntoView() {}
  querySelector(sel) {            // chỉ bộ chọn [data-x] hoặc [data-x="y"]
    const m = /^\[data-([\w-]+)(?:="([^"]*)")?\]$/.exec(sel);
    let found = null;
    if (m) walk(this, n => { if (!found && n !== this && m[1] in n.dataset
      && (m[2] === undefined || n.dataset[m[1]] === m[2])) found = n; });
    return found;
  }
}
const body = new El('body');
const byId = {};
const walk = (n, fn) => { fn(n); n.childNodes.forEach(c => walk(c, fn)); };
const main = new El('main');
document = {
  body, activeElement: body, hidden: false,
  documentElement: Object.assign(new El('html'), { dataset: { tool: 'bao-cao-ktnl' } }),
  createElement: t => new El(t),
  getElementById(id) {
    if (byId[id]) return byId[id];
    let found = null; walk(body, n => { if (n.id === id) found = n; }); return found;
  },
  querySelector: sel => sel.startsWith('[data-') ? body.querySelector(sel) : main, querySelectorAll: () => [], addEventListener() {},
};
input.static.forEach(([id, tag]) => {
  const e = new El(tag); e.id = id; byId[id] = e; body.append(e);
});
let now = 0, seq = 0;
const timers = new Map();
const later = (fn, ms, every) => { timers.set(++seq, { fn, at: now + (ms || 0), every }); return seq; };
const flush = async () => { for (let i = 0; i < 40; i++) await new Promise(r => setImmediate(r)); };
const tick = async ms => {
  const end = now + ms;
  await flush();
  for (;;) {
    let best = null;
    for (const [k, t] of timers) if (t.at <= end && (!best || t.at < best[1].at)) best = [k, t];
    if (!best) break;
    const [k, t] = best; now = Math.max(now, t.at);
    if (t.every) t.at = now + t.every; else timers.delete(k);
    t.fn(); await flush();
  }
  now = end; await flush();
};
const calls = [], uploads = [], confirms = [], observers = [], windowEvents = {};
const data = input.data;
const state = { confirm: true, routes: {}, upload: null };
const store = Object.assign({}, input.storage || {});
const headersOf = h => ({ get: k => (h || {})[k] || null });
async function fetch(url, opt) {
  opt = opt || {};
  const path = url.replace('/api/bao-cao-ktnl', '');
  const method = opt.method || 'GET';
  const body_ = opt.body ? JSON.parse(opt.body) : undefined;
  calls.push({ method, path, body: body_, headers: opt.headers || {} });
  const key = method + ' ' + path.split('?')[0];
  let out = key in state.routes ? state.routes[key] : data[key];
  if (typeof out === 'function') out = await out(body_, path);
  if (out === 'offline') throw new TypeError('offline');
  if (out === undefined) out = { __status: 404, error: 'khong co ' + key, code: 'khong_co' };
  const status = out.__status || 200;
  const copy = JSON.parse(JSON.stringify(out));
  return { ok: status < 400, status, json: async () => copy, blob: async () => ({}),
    headers: headersOf(out.__headers) };
}
const ctx = {
  document, fetch, console, encodeURIComponent, decodeURIComponent,
  localStorage: { getItem: k => k in store ? store[k] : null, setItem: (k, v) => store[k] = String(v),
    removeItem: k => delete store[k] },
  setTimeout: (f, ms) => later(f, ms), clearTimeout: id => timers.delete(id),
  setInterval: (f, ms) => later(f, ms, ms), clearInterval: id => timers.delete(id),
  confirm: m => { confirms.push(m); return state.confirm; },
  Event: class { constructor(type) { this.type = type; } },
  MutationObserver: class { constructor(f) { this.f = f; } observe(el) { observers.push([el, this.f]); } },
  URL: { createObjectURL: () => 'blob:x', revokeObjectURL() {} },
  scrollY: 0, scrollTo() {}, addEventListener: (n, f) => windowEvents[n] = f,
  ktnlAiOpen() { ctx.aiOpened = true; },
};
ctx.window = ctx;
ctx.switchToolSubtab = tab => {
  [1, 2, 3, 4].forEach(n => byId['bc-tab-' + n].setAttribute('aria-selected', String(byId['bc-tab-' + n] === tab)));
  observers.filter(o => o[0] === tab).forEach(o => o[1]());
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(input.progress, 'utf8'), ctx);
ctx.PltProgress.create = () => ({ set() {} });
ctx.PltProgress.request = async (url, opts) => {
  uploads.push({ url, size: opts.body && opts.body.size, headers: opts.headers });
  const r = state.upload ? await state.upload(url) : { ok: true, status: 201 };
  return { ok: r.ok, status: r.status, json: async () => r };
};
ctx.PltArchive = { headers: () => ({ 'X-PLT-Archive': 'rar' }), received: (_r, n) => n };
const all = pred => { const out = []; walk(body, n => { if (n.tagName !== '#TEXT' && pred(n)) out.push(n); }); return out; };
const buttons = label => all(n => n.tagName === 'BUTTON' && n.textContent.trim() === label);
const posts = path => calls.filter(c => c.method === 'POST' && c.path.split('?')[0] === path);
Object.assign(ctx, { flush, tick, calls, uploads, confirms, state, data, htmlWrites, all, buttons, posts,
  byId, input, $: id => document.getElementById('bc-' + id), P: '/du-an/' + input.ma });
(async () => {
  for (const f of input.js) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx);
  await flush();
  const out = await vm.runInContext('(async () => {' + input.script + '})()', ctx);
  process.stdout.write(JSON.stringify(out === undefined ? null : out));
  process.exit(0);
})().catch(e => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""


@pytest.fixture()
def du_an():
    """Dự án tổng hợp và các phản hồi thật của API cho dự án đó."""
    client = app.test_client()
    ma = client.post(f"{API}/du-an", json={"ten": "Cơ sở mẫu", "nganh": "nha_may"}).get_json()["ma"]
    folder = kho.thu_muc(ma)
    h = ho_so.doc(folder)
    h["thiet_bi"] = [{"ten": "Bơm 1"}]
    viec.ghi_vet(h, "thiet_bi[0].ten", "ai", "T01", EVIL)
    ho_so.ghi(folder, h)
    return ma


def run(ma, script, **extra):
    client = app.test_client()
    goc = f"/du-an/{ma}"
    data = {"GET /danh-muc": client.get(f"{API}/danh-muc").get_json(),
            "GET /du-an": client.get(f"{API}/du-an").get_json(),
            "GET /ai": {"co_khoa": True, "may_chu": "may.invalid"},
            f"GET {goc}/viec": {"viec": None}}
    for duoi in ("", "/tep", "/ho-so", "/can-xem", "/noi-dung", "/ket-qua", "/giai-phap",
                 "/dinh-muc"):
        data[f"GET {goc}{duoi}"] = client.get(f"{API}{goc}{duoi}").get_json()
    data[f"GET {goc}/tep"]["can_quet"] = False
    src = _doc(WORKSPACE)
    static = [[i, t] for t, i in re.findall(r'<(\w+)\b[^>]*?\sid="(bc-[\w-]+)"', src)]
    static += [[f"bc-tab-{n}", "button"] for n in range(1, 5)]
    static += [[f"bc-buoc-{n}", "div"] for n in range(1, 5)]
    static.append(["workspace-bao-cao-ktnl", "div"])
    payload = {"js": [str(p) for p in JS], "progress": str(ROOT / "static" / "js" / "tool_progress.js"),
               "static": static, "data": data, "ma": ma, "storage": {"plt_baocao_du_an": ma},
               "script": script, **extra}
    r = subprocess.run([NODE, "-e", HARNESS], input=json.dumps(payload), capture_output=True,
                       text=True, encoding="utf-8", timeout=90)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# điều khiển bảng thiết bị ở bước 2
BUOC2 = r"""
const oTheo = nhan => all(n => n.getAttribute('aria-label') === nhan)[0];
const go = async (el, v) => { el.focus(); el.value = v; el.fire('input'); el.fire('change'); await tick(100); };
switchToolSubtab($('tab-2')); await tick(100);
const SUA = P + '/ho-so/sua';
const HS = data['GET ' + P + '/ho-so'];
const cot = data['GET /danh-muc'].nhom.flatMap(g => g.phan).find(p => p.khoa === 'thiet_bi').truong;
const nhan = ten => cot.find(t => t.ten === ten);
const bang = data['GET /danh-muc'].nhom.flatMap(g => g.phan).find(p => p.khoa === 'thiet_bi');
const oDong = ten => oTheo(bang.nhan + ' dòng 1: ' + nhan(ten).nhan);
const okHang = body => ({ phien_ban: 'v2', ket_qua: body.sua.map(op => op.op !== 'dat_hang' ? { ok: true, gia_tri: op.gia_tri }
  : { ok: true, i: 0, hang: op.hang, o: Object.fromEntries(Object.entries(op.o).map(([k, v]) => [k, { ok: true, gia_tri: v.gia_tri }])) }) });
"""


@needs_node
def test_tcb04_du_lieu_doc_chi_hien_thanh_chu(du_an):
    out = run(du_an, r"""
const tep = data['GET ' + P + '/tep'];
tep.tep = [{ duong_dan: 'nguon/' + input.evil, ten: input.evil, co: 1, loai: 'txt', loai_ten: input.evil,
  da_quet: true, trong_nen: null, vai_tro: [], vai_tro_duoc: [], canh_bao: [input.evil] }];
tep.canh_bao = [input.evil]; tep.bo_qua = [{ duong_dan: input.evil, ly_do: input.evil }];
data['GET ' + P + '/can-xem'] = { muc: [{ id: '1', khoa: 'x', nhan: input.evil, gia_tri: input.evil, cu: input.evil,
  trich_dan: input.evil, tep: input.evil, ly_do: input.evil, nhan_duoc: true, toi: null }] };
switchToolSubtab($('tab-2')); await tick(100); switchToolSubtab($('tab-1')); await tick(100);
buttons('').filter(b => (b.attrs['aria-label'] || '').startsWith('Ô do')).forEach(b => b.click());
return { html: htmlWrites.length, img: all(n => n.tagName === 'IMG' && !n.src).length,
  chu: document.body.textContent.split(input.evil).length - 1 };
""", evil=EVIL)
    assert out["html"] == 0 and out["img"] == 0
    assert out["chu"] >= 8


@needs_node
def test_tcb05_tha_thu_muc_hon_100_muc_va_mot_file_loi(du_an):
    out = run(du_an, r"""
let dot = 0;
const file = i => ({ isFile: true, fullPath: '/Site/f' + i + '.txt', file: ok => ok({ size: i + 1, name: 'f' + i }) });
const ds = Array.from({ length: 250 }, (_, i) => file(i));
const thuMuc = { isFile: false, isDirectory: true, createReader: () => ({ readEntries: ok => { ok(ds.slice(dot, dot + 100)); dot += 100; } }) };
state.upload = async url => url.includes('f7.txt') ? { ok: false, status: 400, error: 'hong' } : { ok: true, status: 201 };
$('vung').fire('drop', { dataTransfer: { items: [{ webkitGetAsEntry: () => thuMuc, getAsFile: () => null }], files: [] } });
for (let i = 0; i < 60; i++) await tick(10);
return { so: uploads.length, khac: new Set(uploads.map(u => u.url)).size, thuMuc: uploads.every(u => u.url.endsWith('thu_muc=1')),
  thuLai: buttons('Thử lại').length, tong: $('tai-tong').textContent, viec: posts(P + '/viec').length };
""")
    assert out["so"] == 250 and out["khac"] == 250 and out["thuMuc"]
    assert out["thuLai"] == 1 and "249/250" in out["tong"] and "1 file lỗi" in out["tong"]


@needs_node
def test_con_file_tai_loi_thi_chua_tu_quet(du_an):
    """Đánh giá #2: quét khi còn file lỗi sẽ nén gói KEW thiếu file."""
    out = run(du_an, r"""
state.upload = async url => url.includes('b.KEW') ? { ok: false, status: 409, error: 'ban' } : { ok: true, status: 201 };
state.routes['POST ' + P + '/viec'] = { loai: 'quet', trang_thai: 'dang_chay', phan_tram: 0, buoc: '' };
$('chon-thu-muc').files = [{ name: 'a.KEW', webkitRelativePath: 'S/a.KEW', size: 1 }, { name: 'b.KEW', webkitRelativePath: 'S/b.KEW', size: 1 }];
$('chon-thu-muc').fire('change'); await tick(100);
return posts(P + '/viec').map(c => c.body.loai);
""")
    assert out == []


@needs_node
def test_tcb06_noi_nhan_du_lieu_va_may_chu_doi(du_an):
    out = run(du_an, r"""
const truoc = $('ai').textContent;
state.routes['POST ' + P + '/viec'] = { __status: 409, code: 'may_chu_doi', error: 'đổi' };
buttons('Đọc dữ liệu bằng AI')[0].click(); await tick(5000);
const lan = posts(P + '/viec').length, gui = posts(P + '/viec')[0].body;
state.routes['GET /ai'] = { co_khoa: true, may_chu: 'may-khac.invalid' };
buttons('Đọc dữ liệu bằng AI')[0].click(); await tick(5000);
const lan2 = posts(P + '/viec').length, sau = $('ai').textContent;
state.routes['GET /ai'] = { co_khoa: false, may_chu: '' };
byId['bc-tab-2'] && switchToolSubtab($('tab-2')); switchToolSubtab($('tab-1')); await tick(100);
buttons('Cài đặt AI')[0].click();
return { truoc, lan, gui, lan2, sau, khong: buttons('Đọc không dùng AI').length, ai: buttons('Đọc dữ liệu bằng AI').length,
  mo: !!window.aiOpened };
""")
    assert "may.invalid" in out["truoc"]
    assert out["lan"] == 1 and out["gui"] == {"loai": "doc", "ai": True, "may_chu": "may.invalid"}
    assert out["lan2"] == 1 and "may-khac.invalid" in out["sau"]
    assert out["khong"] == 1 and out["ai"] == 0 and out["mo"]


@needs_node
def test_tcb08_hang_doi_luu(du_an):
    out = run(du_an, BUOC2 + r"""
let tha;
state.routes['POST ' + SUA] = body => new Promise(r => { tha = () => r(okHang(body)); });
const a = oDong('so_luong'), b = oDong('gio_ngay'), c = oDong('ten');
a.value = '2'; a.fire('change'); b.value = '8'; b.fire('change'); await tick(100);
const dau = posts(SUA).map(x => x.body.sua);
await go(c, 'Bơm mới');
const trongLuc = posts(SUA).length;
a.value = '3'; a.fire('input');                 // đang gõ dở khi phản hồi về
tha(); await tick(10);
const giu = a.value;
a.fire('change'); await tick(100); tha(); await tick(100); tha(); await tick(100);
const sau = posts(SUA).map(x => x.body.sua);
state.routes['POST ' + SUA] = 'offline';
await go(b, '9');
const roi = document.body.textContent.includes('đang thử lại');
const chua = window.PltBaoCao.chuaLuu();
state.routes['POST ' + SUA] = okHang;
await tick(20000);
return { dau, trongLuc, giu, sau, roi, chua, conLai: window.PltBaoCao.chuaLuu(), cuoi: posts(SUA).slice(-1)[0].body.sua };
""")
    assert len(out["dau"]) == 1 and len(out["dau"][0]) == 1
    assert out["dau"][0][0]["op"] == "dat_hang" and set(out["dau"][0][0]["o"]) == {"so_luong", "gio_ngay"}
    assert out["trongLuc"] == 1 and out["giu"] == "3"
    gui = [op for lo in out["sau"][1:] for op in lo]
    o = {k: v for op in gui for k, v in op["o"].items()}
    assert o["so_luong"] == {"cu": "2", "gia_tri": "3"} and o["ten"]["gia_tri"] == "Bơm mới"
    assert out["roi"] and out["chua"] and not out["conLai"]
    assert out["cuoi"][0]["o"]["gio_ngay"]["gia_tri"] == "9"


LECH = r"""
state.routes['POST ' + SUA] = body => ({ phien_ban: 'v3', ket_qua: body.sua.map(op => op.op === 'dat_hang'
  ? { ok: true, i: 0, hang: op.hang, o: Object.fromEntries(Object.keys(op.o).map(k => [k, { ok: false, code: 'lech', error: 'x', hien_tai: 'Của cửa sổ kia' }])) }
  : { ok: false, code: 'lech', error: 'x', hien_tai: 'Của cửa sổ kia' }) });
"""


@needs_node
def test_tcb09_lech_va_cua_so_khac_khong_de_o_dang_go(du_an):
    out = run(du_an, BUOC2 + LECH + r"""
await go(oDong('ten'), 'Chữ của tôi');
const hai = [buttons('Lấy bản mới').length, buttons('Giữ của tôi').length, oDong('ten').value];
const moi = JSON.parse(JSON.stringify(HS));
moi.phien_ban = 'v9'; moi.ho_so.thiet_bi[0].ten = 'Khác'; moi.ho_so.thiet_bi[0].gio_ngay = 5; moi.ho_so.thiet_bi[0].so_luong = 6;
state.routes['GET ' + P + '/ho-so'] = moi;
const dang = oDong('so_luong'); dang.focus(); dang.value = '77';
await tick(10500);
const sauHoi = [oDong('ten').value, dang.value, oDong('gio_ngay').value];
state.routes['POST ' + SUA] = okHang;
buttons('Giữ của tôi')[0].click(); await tick(200);
return { hai, sauHoi, cuoi: posts(SUA).slice(-1)[0].body.sua[0].o.ten };
""")
    assert out["hai"] == [1, 1, "Chữ của tôi"]
    assert out["sauHoi"] == ["Chữ của tôi", "77", "5"]
    assert out["cuoi"] == {"cu": "Của cửa sổ kia", "gia_tri": "Chữ của tôi"}


@needs_node
def test_viec_nen_xong_khong_lam_mat_chu_dang_lech_buoc_2(du_an):
    """Đánh giá #1: việc nền xong (vẽ lại) không được xoá chữ người nhập chưa lưu."""
    out = run(du_an, BUOC2 + LECH + r"""
await go(oDong('ten'), 'Chữ của tôi');
document.activeElement = document.body;
window.PltBaoCao.phat('xong-viec', { loai: 'nhap' }); await tick(500);
return { gia: oDong('ten').value, nut: buttons('Giữ của tôi').length };
""")
    assert out == {"gia": "Chữ của tôi", "nut": 1}


@needs_node
def test_viec_nen_xong_khong_lam_mat_chu_dang_lech_buoc_4(du_an):
    """Đánh giá #1, bước 4: mục lệch rồi vẽ lại thì chữ của người vẫn còn."""
    out = run(du_an, r"""
data['GET ' + P + '/noi-dung'] = { co: true, cu: false, phien_ban: 'a', da_doc: true, anh: [], anh_chua_dat: [], thieu: [],
  thieu_gop: '', canh_bao: [], muc: [{ id: 'm1', tieu_de: 'Mục một', nhom: 'N', mac_dinh: 'Đoạn mặc định', chu: null,
  cach: null, cu: false, giu_cho: false, ai_duoc: true }] };
switchToolSubtab($('tab-4')); await tick(200);
const o = () => all(n => n.tagName === 'TEXTAREA' && n.getAttribute('aria-label') === 'Mục một')[0];
state.routes['POST ' + P + '/ho-so/sua'] = { phien_ban: 'b', ket_qua: [{ ok: false, code: 'lech', error: 'x', hien_tai: 'AI viết' }] };
data['GET ' + P + '/noi-dung'].muc[0].chu = 'AI viết';
o().value = 'Chữ của tôi'; o().fire('change'); await tick(200);
const truoc = o().value;
window.PltBaoCao.phat('xong-viec', { loai: 'viet' }); await tick(500);
return { truoc, sau: o().value };
""")
    assert out == {"truoc": "Chữ của tôi", "sau": "Chữ của tôi"}


@needs_node
def test_tcb10_con_thieu(du_an):
    out = run(du_an, r"""
data['GET ' + P + '/noi-dung'] = { co: true, cu: false, da_doc: true, muc: [], anh: [], anh_chua_dat: [], thieu_gop: '', canh_bao: [],
  thieu: [{ khoa: 'thong_tin_chung.dia_chi', nhan: 'Thiếu địa chỉ', toi: { buoc: 2, nhom: 'co_so', khoa: 'thong_tin_chung.dia_chi' } },
          { khoa: 'la', nhan: 'Không có đích', toi: null }] };
switchToolSubtab($('tab-2')); await tick(200);
const n = [buttons('Thiếu địa chỉ').length, buttons('Không có đích').length];
switchToolSubtab($('tab-1')); await tick(100);
window.PltBaoCao.toi({ buoc: 2, nhom: 'co_so', khoa: 'thong_tin_chung.dia_chi' }); await tick(200);
const nhan = data['GET /danh-muc'].nhom.flatMap(g => g.phan).find(p => p.khoa === 'thong_tin_chung').truong.find(t => t.ten === 'dia_chi').nhan;
return { n, buoc: $('tab-2').getAttribute('aria-selected'), focus: document.activeElement.getAttribute('aria-label') === nhan };
""")
    assert out == {"n": [1, 0], "buoc": "true", "focus": True}


@needs_node
def test_tcb11_giai_phap_khong_chon_san_va_hoi_truoc_khi_thay(du_an):
    out = run(du_an, r"""
const gp = data['GET ' + P + '/giai-phap'];
gp.goi_y = gp.goi_y.filter(g => g.id === gp.noi_vi).concat([{ id: 'x', ten: 'Giải pháp X', nhom_danh_muc: '', muc: 'manh',
  thiet_bi: [], ly_do: ['vì'], can_xac_nhan: [], thay_the: [], than_trong: null, thieu: [] }]);
gp.tep_gp = { dang_dung: 'nguon/gp.xlsx', la_file_tinh: false, file_tinh: { co: false, cu: false } };
switchToolSubtab($('tab-3')); await tick(200);
const o = all(n => n.tagName === 'INPUT' && n.type === 'checkbox').map(n => [n.checked, n.disabled]);
state.routes['POST ' + P + '/giai-phap/ghi'] = { file: 'ra/giai-phap.xlsx', dang_dung: false, phien_ban: 'a' };
state.confirm = false;
buttons('Đưa vào báo cáo')[0].click(); await tick(200);
return { o, hoi: confirms.length, gui: posts(P + '/giai-phap/ghi').map(c => c.body) };
""")
    assert out["o"] == [[True, True], [False, False]]
    assert out["hoi"] == 1 and out["gui"] == [{"dung": False}]


@needs_node
def test_tcb12_nhap_loi_khong_lap_va_noi_lai_viec(du_an):
    out = run(du_an, r"""
data['GET ' + P + '/noi-dung'].co = false;
const cv = tt => ({ id: '1', loai: 'nhap', trang_thai: tt, phan_tram: 1, buoc: 'b', dang_dung: false, loi: 'hỏng', ket_qua: {} });
state.routes['POST ' + P + '/viec'] = cv('dang_chay');
state.routes['GET ' + P + '/viec'] = { viec: cv('loi') };
switchToolSubtab($('tab-4')); await tick(5000);
switchToolSubtab($('tab-1')); await tick(100); switchToolSubtab($('tab-4')); await tick(5000);
const lan = posts(P + '/viec').length;
// mở lại dự án đang có việc: trang hỏi tiếp
data['GET ' + P].viec = cv('dang_chay');
const truoc = calls.filter(c => c.method === 'GET' && c.path === P + '/viec').length;
$('du-an').value = input.ma; $('du-an').fire('change'); await tick(2000);
return { lan, noi: calls.filter(c => c.method === 'GET' && c.path === P + '/viec').length - truoc };
""")
    assert out["lan"] == 1 and out["noi"] >= 1


@needs_node
def test_tcb12_doi_du_an_bo_phan_hoi_cu(du_an):
    out = run(du_an, r"""
let tha;
state.routes['GET ' + P + '/tep'] = () => new Promise(r => { tha = () => r(Object.assign({}, data['GET ' + P + '/tep'], { canh_bao: ['CUA-DU-AN-CU'] })); });
switchToolSubtab($('tab-2')); await tick(10); switchToolSubtab($('tab-1')); await tick(10);
$('du-an').value = ''; $('du-an').fire('change'); await tick(100);
tha(); await tick(100);
return document.body.textContent.includes('CUA-DU-AN-CU');
""")
    assert out is False


@needs_node
def test_viec_bi_ngat_khong_bao_la_xong(du_an):
    """Server khởi động lại giữa chừng (gian_doan): trang không được báo đã xong."""
    out = run(du_an, r"""
state.routes['POST ' + P + '/viec'] = { loai: 'xuat', trang_thai: 'dang_chay', phan_tram: 1, buoc: 'b' };
state.routes['GET ' + P + '/viec'] = { viec: { loai: 'xuat', trang_thai: 'gian_doan', phan_tram: 40, buoc: 'b', loi: null, ket_qua: {} } };
window.PltBaoCao.chayViec('xuat'); await tick(3000);
return $('bao').textContent;
""")
    assert "Đã tạo báo cáo" not in out, out
    assert out, "phải báo cho người dùng là việc bị ngắt"


@needs_node
def test_tcb13_tai_goi_va_tai_word(du_an):
    out = run(du_an, r"""
state.routes['GET ' + P + '/tai/goi'] = { __headers: { 'Content-Disposition': "attachment; filename*=UTF-8''g%C3%B3i.rar" } };
state.routes['GET ' + P + '/tai/word'] = { __headers: { 'Content-Disposition': "attachment; filename*=UTF-8''B%C3%A1o%20c%C3%A1o.docx" } };
data['GET ' + P + '/ket-qua'] = { ket_qua: { luc: '2026-01-01T00:00:00', cu: false, canh_bao: [], thieu: [], thieu_gop: '', doi_chieu: [] } };
$('tai-goi').click(); await tick(200);
const goi = $('bao').textContent;
switchToolSubtab($('tab-4')); await tick(200);
buttons('Tải Word')[0].click(); await tick(200);
return { goi, word: $('bao').textContent, h: calls.find(c => c.path === P + '/tai/goi').headers };
""")
    assert out["h"] == {"X-PLT-Archive": "rar"}
    assert "gói.rar" in out["goi"] and "Báo cáo.docx" in out["word"]


@needs_node
def test_con_o_lech_thi_nhac_truoc_khi_roi_trang(du_an):
    """Đánh giá #1: ô lệch là chữ chưa lưu, rời trang phải được nhắc."""
    out = run(du_an, BUOC2 + LECH + r"""
const truoc = window.PltBaoCao.chuaLuu();
await go(oDong('ten'), 'Chữ của tôi');
const lech = window.PltBaoCao.chuaLuu();
buttons('Lấy bản mới')[0].click(); await tick(100);
return [truoc, lech, window.PltBaoCao.chuaLuu(), oDong('ten').value];
""")
    assert out == [False, True, False, "Của cửa sổ kia"]


@needs_node
def test_dot4_hien_dinh_muc_duoi_bang_va_o_chon(du_an):
    folder = kho.thu_muc(du_an)
    h = ho_so.doc(folder)
    h["thong_tin_chung"]["nam_co_so"] = 2025
    h["dinh_muc"] = [{"ma": "ma-la", "ten": EVIL, "sec_thuc_te": 5}]
    ho_so.ghi(folder, h)
    out = run(du_an, r"""
switchToolSubtab($('tab-2')); await tick(500);
const hop = all(n => n.dataset.bang === 'dinh_muc')[0];
const tra = all(n => n.dataset.tra === '1');
const chon = all(n => n.tagName === 'SELECT' && n.children.some(o => o.value === 'ma-la'));
return { co: !!hop, so: tra.length, chu: tra.length ? tra[0].textContent : '',
  chon: chon.length, html: htmlWrites.length };
""")
    assert out["co"] and out["so"] == 1 and out["html"] == 0
    assert "Dòng 1" in out["chu"] and "Chưa đánh giá" in out["chu"]
    assert out["chon"] == 1                 # mã lạ đang có vẫn hiện thành lựa chọn

"""Nghiệm thu bảng thiết bị KEW phía trình duyệt: kew_devices.js + kew_tool.js (TC23, TC24, B2-B4).

Chạy bằng node với DOM giả tối thiểu; không cần trình duyệt.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from modules.kew import device_table

ROOT = Path(__file__).resolve().parent.parent
DEVJS = ROOT / "static" / "js" / "kew_devices.js"
TOOLJS = ROOT / "static" / "js" / "kew_tool.js"
HTML = ROOT / "templates" / "components" / "workspaces" / "kew.html"
CSS = ROOT / "static" / "css" / "style.css"
BUNDLES = ROOT / "templates" / "components" / "scripts" / "tool_bundles.html"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="không có node")


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


IDS = re.findall(r'\bid="([^"]+)"', _read(HTML))


def _device(id_, name, **extra):
    base = dict.fromkeys(device_table.FIELDS)
    base.update(id=id_, name=name, **extra)
    return base


DEVICES = [
    _device("d1", "Bơm", type="vfd", pdm=75, p=45.2, current_char="ổn định"),
    _device("d2", "MBA T1", type="MBA", pdm=1600, p=450, i_max="abc"),
    _device("d3", "Quạt", type="loại lạ"),
]
PAYLOAD = {"revision": 0, "devices": DEVICES, "type_groups": device_table.TYPE_GROUPS,
           "current_chars": list(device_table.CURRENT_CHARS)}


def _done(revision=0, **extra):
    body = {"status": "completed", "progress": 100, "step": "Hoàn tất", "errors": [], "warnings": [],
            "revision": revision, "update_errors": [],
            "input": {"kind": "arranged", "label": "File đo", "devices": 3, "notice": ""},
            "files": [{"key": "project", "label": "File đo đã xử lý", "filename": "a_processed.zip",
                       "status": "ok", "size": 10, "reason": ""},
                      {"key": "table6", "label": "Bảng 6.3", "filename": "b.docx",
                       "status": "ok", "size": 10, "reason": ""}]}
    body.update(extra)
    return {"status": 200, "body": body}


HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const byId = {}, downloads = [], requests = [], timers = [], winListeners = {};
let active = null;

class El {
  constructor(tag, id) {
    this.tagName = tag; this.id = id || ''; this.children = []; this.parent = null;
    this.listeners = {}; this.attrs = {}; this.dataset = {}; this.hidden = false;
    this.disabled = false; this.value = ''; this._text = ''; this.className = '';
    const set = new Set();
    this.classList = { add: c => set.add(c), remove: c => set.delete(c), contains: c => set.has(c) };
  }
  set innerHTML(v) { throw new Error('innerHTML'); }
  get textContent() { return this._text + this.children.map(c => c.textContent).join(''); }
  set textContent(v) { this.children.forEach(c => { c.parent = null; }); this.children = []; this._text = String(v); }
  appendChild(c) { c.remove(); c.parent = this; this.children.push(c); return c; }
  removeChild(c) { c.remove(); return c; }
  remove() {
    if (this.parent) this.parent.children = this.parent.children.filter(x => x !== this);
    this.parent = null;
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  removeEventListener(t, f) { this.listeners[t] = (this.listeners[t] || []).filter(x => x !== f); }
  fire(t, e) {
    const ev = Object.assign({ defaultPrevented: false, preventDefault() { this.defaultPrevented = true; },
                               stopPropagation() {} }, e || {});
    (this.listeners[t] || []).slice().forEach(f => f(ev));
    return ev;
  }
  click() {
    if (this.tagName === 'a') { downloads.push(this.attrs.download); return; }
    if (!this.disabled) this.fire('click');
  }
  focus() { active = this; }
  all() { return this.children.flatMap(c => [c, ...c.all()]); }
  querySelector(sel) { return this.all().find(c => c.tagName === sel) || null; }
  querySelectorAll(sel) { const tag = sel.split('[')[0]; return this.all().filter(c => c.tagName === tag); }
  getBoundingClientRect() { return { top: this.parent.children.indexOf(this) * 10, height: 10 }; }
}
for (const id of input.ids) byId[id] = new El('div', id);
byId['kew1-files'].appendChild(new El('tbody'));
for (const k of ['chapter4', 'chapter5', 'excel_mba', 'table6']) {
  const c = new El('input'); c.value = k; c.checked = true; byId['kew1-reports'].appendChild(c);
}
for (const id of ['btn-kew1-run', 'btn-kew1-update', 'btn-kew1-undo', 'btn-kew1-download']) byId[id].disabled = true;
for (const id of ['btn-kew1-resume', 'kew1-error', 'kew1-result', 'kew1-devices', 'kew1-stale']) byId[id].hidden = true;

const doc = new El('#doc');
const document = {
  readyState: 'complete', body: new El('body'),
  getElementById: id => byId[id] || null,
  createElement: t => new El(t),
  addEventListener: (t, f) => doc.addEventListener(t, f),
  removeEventListener: (t, f) => doc.removeEventListener(t, f),
};
const storage = Object.assign({}, input.storage);
const replies = input.replies;
const idx = {};
function respond(r) {
  if (r.net) return Promise.reject(new TypeError('Failed to fetch'));
  return Promise.resolve({ ok: r.status >= 200 && r.status < 300, status: r.status,
                           json: () => Promise.resolve(r.body || {}) });
}
let release = null;
function next(kind) {
  const list = replies[kind];
  idx[kind] = idx[kind] || 0;
  return list[Math.min(idx[kind]++, list.length - 1)];
}
function fetchFake(url, opts) {
  const method = (opts && opts.method) || 'GET';
  const body = opts && typeof opts.body === 'string' ? JSON.parse(opts.body) : null;
  requests.push({ url, method, body });
  if (url.startsWith('/api/kew/task-file/')) {
    return Promise.resolve({ ok: true, status: 200, blob: () => Promise.resolve({}) });
  }
  const kind = url.startsWith('/api/kew/process') ? 'process'
    : url.startsWith('/api/kew/devices') ? 'devices'
    : url.startsWith('/api/kew/rebuild') ? 'rebuild' : 'status';
  const reply = next(kind);
  if (reply.hold) return new Promise(done => { release = () => done(respond({ status: 200, body: reply.body })); });
  return respond(reply);
}
class FormData { constructor() { this.data = {}; } append(k, v, n) { this.data[k] = n || v; } }
const ctx = {
  document, console, Promise, JSON, Math, Number, String, Array, Object, Error, TypeError,
  RegExp, isFinite, encodeURIComponent, FormData, fetch: fetchFake,
  setTimeout: (f) => timers.push(f),
  URL: { createObjectURL: () => 'blob:x', revokeObjectURL: () => {} },
  sessionStorage: {
    getItem: k => (k in storage ? storage[k] : null),
    setItem: (k, v) => { storage[k] = String(v); },
    removeItem: k => { delete storage[k]; },
  },
  addEventListener: (t, f) => { (winListeners[t] = winListeners[t] || []).push(f); },
};
if (input.blocked) Object.defineProperty(ctx, 'sessionStorage', { get() { throw new Error('blocked'); } });
ctx.window = ctx;
vm.createContext(ctx);
for (const file of input.js) vm.runInContext(fs.readFileSync(file, 'utf8'), ctx);

const flush = () => new Promise(r => setImmediate(r));
async function drain() {
  for (let i = 0; i < 100; i++) {
    for (let j = 0; j < 5; j++) await flush();
    const f = timers.shift();
    if (!f) return;
    f();
  }
  throw new Error('poll không dừng');
}
const FIELDS = ['name', 'type', 'pdm', 'nominal_voltage', 'p', 'cos_phi', 'i_max', 'u_min', 'u_max',
                'delta_u', 'delta_i', 'thd', 'tdd', 'current_char'];
const $ = id => byId[id];
const rows = () => $('kew1-grid').querySelector('tbody').children;
const ctl = (r, f) => rows()[r].children[1 + FIELDS.indexOf(f)].children[0];
const cellError = (r, f) => rows()[r].children[1 + FIELDS.indexOf(f)].children.slice(1).map(c => c.textContent).join('');
const up = r => rows()[r].querySelectorAll('button')[1];
const down = r => rows()[r].querySelectorAll('button')[2];
const names = () => rows().map((_, i) => ctl(i, 'name').value);
const edit = (r, f, v) => { const c = ctl(r, f); c.value = v; c.fire('input'); };
const paste = (r, f, text) => ctl(r, f).fire('paste', { clipboardData: { getData: () => text } });
const select = name => { const z = $('kew1-zip-input'); z.files = [{ name, size: 5 }]; z.fire('change'); };
const state = () => ({
  update: !$('btn-kew1-update').disabled, undo: !$('btn-kew1-undo').disabled,
  stale: !$('kew1-stale').hidden, note: $('kew1-devices-note').textContent,
  error: $('kew1-error').hidden ? '' : $('kew1-error').textContent,
});
const unload = () => (winListeners.beforeunload || []).map(f => {
  const e = { prevented: false, preventDefault() { this.prevented = true; } }; f(e); return e.prevented;
}).some(Boolean);
const trs = () => $('kew1-files').querySelector('tbody').children;
const boxes = () => trs().map(r => r.querySelector('input')).filter(Boolean);
const rowButtons = () => trs().map(r => r.querySelector('button')).filter(Boolean);
const toggle = i => { const b = boxes()[i]; if (!b.disabled) { b.checked = !b.checked; b.fire('change'); } };
const picks = () => ({ ticked: boxes().map(b => b.checked), main: $('btn-kew1-download').textContent });
const locks = () => [$('btn-kew1-download'), $('kew1-pick-all'), ...boxes(), ...rowButtons()].map(e => e.disabled);
const flushAll = async () => { for (let j = 0; j < 10; j++) await flush(); };
const unhold = () => release();
const api = { boxes, rowButtons, toggle, picks, locks, flushAll, unhold, $, rows, ctl, cellError, up, down, names, edit, paste, select, state, unload, drain,
              downloads, requests, storage, doc, ctx, active: () => active };
const run = new (Object.getPrototypeOf(async function () {}).constructor)(...Object.keys(api), input.scenario);
run(...Object.values(api)).then(out => process.stdout.write(JSON.stringify(out === undefined ? null : out)))
  .catch(e => { console.error(String(e && e.stack || e)); process.exit(1); });
"""

# Nạp trang có sẵn task đã xong trong sessionStorage rồi chờ bảng hiện ra
LOADED = "await drain();\n"


def _js(scenario, *, storage={"kew1.task": "t1"}, blocked=False, **replies):
    base = {"process": [{"status": 200, "body": {"task_id": "t2", "project_name": "a"}}],
            "status": [_done()], "devices": [{"status": 200, "body": PAYLOAD}],
            "rebuild": [{"status": 200, "body": {"task_id": "t1", "revision": 1}}]}
    base.update(replies)
    payload = {"js": [str(DEVJS), str(TOOLJS)], "ids": IDS, "replies": base, "storage": storage,
               "scenario": scenario, "blocked": blocked}
    r = subprocess.run([NODE, "-e", HARNESS], input=json.dumps(payload), capture_output=True,
                       text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# ───────────────────────── parseNumber / parseClipboard ─────────────────────────
SAMPLES = ["", "  ", "0", "12", "12,5", "12.5", " 7 ", "+3", "-3", "-0,5", "0,95", "95", "1",
           "1,0001", "1.600", "1,600", "-1.600", "0,600", "12.3456", "1600,5", "abc", "1e3",
           "1,2,3", "1 600", ".5", "5.", "--1", "999999999", "1000000000", "1234567890,5",
           "Infinity", "NaN", "12,5kW", "00", "-0"]


@needs_node
def test_tc23_parse_number_matches_server():
    cases = [(s, f) for f in device_table.NUMBER_FIELDS for s in SAMPLES]
    scenario = (f"return {json.dumps(cases)}.map(c => ctx.KewDevices.parseNumber(c[0], c[1]));")
    got = _js(scenario, storage={})
    for (text, field), js in zip(cases, got):
        value, message = device_table._check_number(field, text)
        if message:
            assert js.get("error") == message, (field, text, js, message)
        else:
            assert "error" not in js and js["value"] == value, (field, text, js, value)


@needs_node
@pytest.mark.parametrize("text,expected", [
    ("a\tb\r\nc\td\r\n", [["a", "b"], ["c", "d"]]),
    ('"x\ty"\t"nói ""a"""\n2', [["x\ty", 'nói "a"'], ["2"]]),
    ('"dòng 1\ndòng 2"', [["dòng 1\ndòng 2"]]),
    ("a\t\t\n\n\n", [["a", "", ""]]),
    ('5" ống\tb', [['5" ống', "b"]]),
    ("", []),
])
def test_tc23_parse_clipboard(text, expected):
    assert _js(f"return ctx.KewDevices.parseClipboard({json.dumps(text)});", storage={}) == expected


# ───────────────────────── bảng ─────────────────────────
@needs_node
def test_tc23_clean_load_then_edit_and_revert():
    out = _js(LOADED + """
      const out = [state(), unload(), names()];
      edit(0, 'p', '50'); out.push(state(), unload());
      edit(0, 'p', '45,2'); out.push(state(), unload());
      return out;""")
    clean, warn0, listed, dirty, warn1, reverted, warn2 = out
    assert listed == ["Bơm", "MBA T1", "Quạt"]
    assert not (clean["update"] or clean["undo"] or clean["stale"] or warn0)
    assert dirty["update"] and dirty["undo"] and dirty["stale"] and warn1
    assert not (reverted["update"] or reverted["undo"] or reverted["stale"] or warn2)


@needs_node
def test_tc23_up_down_and_undo():
    out = _js(LOADED + """
      const ends = [up(0).disabled, down(2).disabled, up(1).disabled];
      down(0).click(); const moved = [names(), state(), active() === down(1)];
      down(1).click(); const bottom = [names(), active() === up(2), down(2).disabled];
      up(2).click(); up(1).click(); const back = [names(), state()];
      down(0).click(); $('btn-kew1-undo').click();
      return [ends, moved, bottom, back, names(), state()];""")
    ends, moved, bottom, back, undone, after = out
    assert ends == [True, True, False]
    assert moved[0] == ["MBA T1", "Bơm", "Quạt"] and moved[1]["update"] and moved[2]
    assert "«Bơm» đang ở vị trí 2/3." == moved[1]["note"]
    assert bottom == [["MBA T1", "Quạt", "Bơm"], True, True]
    assert back[0] == ["Bơm", "MBA T1", "Quạt"] and not back[1]["update"]
    assert undone == ["Bơm", "MBA T1", "Quạt"] and not after["update"]


@needs_node
def test_tc23_drag_and_escape():
    out = _js(LOADED + """
      const handle = r => rows()[r].querySelectorAll('button')[0];
      handle(0).fire('pointerdown', { button: 0 });
      doc.fire('pointermove', { clientY: 29 }); const during = names();
      doc.fire('keydown', { key: 'Escape' }); const cancelled = [names(), state().update];
      handle(0).fire('pointerdown', { button: 0 });
      doc.fire('pointermove', { clientY: 29 }); doc.fire('pointerup');
      return [during, cancelled, names(), state().update];""")
    during, cancelled, dropped, dirty = out
    assert during == ["MBA T1", "Quạt", "Bơm"]
    assert cancelled == [["Bơm", "MBA T1", "Quạt"], False]
    assert dropped == during and dirty


@needs_node
def test_tc23_paste_block():
    out = _js(LOADED + """
      paste(1, 'name', 'Lò\\tCh.4 · Thiết bị thường\\t90\\r\\nQuạt 2\\tkhông có\\t5\\r\\nthừa\\tx\\t1\\r\\n');
      const block = [names(), ctl(1, 'type').value, ctl(1, 'pdm').value, ctl(2, 'type').value,
                     ctl(2, 'pdm').value, state()];
      $('btn-kew1-undo').click();
      paste(0, 'type', 'máy biến áp\\t12,5');
      const byLabel = [ctl(0, 'type').value, ctl(0, 'pdm').value];
      const single = ctl(0, 'p').fire('paste', { clipboardData: { getData: () => '7' } }).defaultPrevented;
      return [block, byLabel, single];""")
    block, by_label, single = out
    listed, type1, pdm1, type2, pdm2, st = block
    assert listed == ["Bơm", "Lò", "Quạt 2"]
    assert (type1, pdm1, type2, pdm2) == ("4", "90", "loại lạ", "5")
    assert "Bỏ 3 ô" in st["note"] and "«không có» (Loại)" in st["note"] and st["update"]
    assert by_label == ["MBA", "12,5"]
    assert single is False


@needs_node
def test_tc23_invalid_cell_blocks_submit():
    out = _js(LOADED + """
      edit(1, 'cos_phi', '95'); edit(0, 'name', '');
      $('btn-kew1-update').click(); await drain();
      return [requests.filter(q => q.method === 'POST').length, cellError(1, 'cos_phi'),
              ctl(1, 'cos_phi').attrs['aria-invalid'], ctl(1, 'cos_phi').attrs['aria-describedby'],
              cellError(0, 'name'), active() === ctl(0, 'name'), state()];""")
    posts, cos, invalid, described, name_error, focused, st = out
    assert posts == 0
    assert cos == "cosφ phải từ 0 đến 1." and invalid == "true" and described
    assert name_error == "Chưa nhập tên thiết bị." and focused
    assert "2 ô cần sửa" in st["note"]


@needs_node
def test_tc23_submit_keeps_untouched_values_and_reloads():
    second = dict(PAYLOAD, revision=1, devices=[DEVICES[1], DEVICES[0], DEVICES[2]])
    out = _js(LOADED + """
      edit(0, 'p', '50,5'); down(0).click();
      $('btn-kew1-update').click();
      const locked = [ctl(0, 'name').disabled, $('btn-kew1-update').disabled, $('btn-kew1-download').disabled];
      await drain();
      return [locked, requests.find(q => q.method === 'POST'), names(), state(), downloads,
              ctl(0, 'name').disabled, $('btn-kew1-download').disabled];""",
        status=[_done(0), _done(1)], devices=[{"status": 200, "body": PAYLOAD},
                                              {"status": 200, "body": second}])
    locked, post, listed, st, downloads, disabled, bundle = out
    assert locked == [True, True, True]
    assert post["url"] == "/api/kew/rebuild/t1" and post["body"]["revision"] == 0
    sent = post["body"]["devices"]
    assert [d["id"] for d in sent] == ["d2", "d1", "d3"]
    assert sent[1]["p"] == 50.5
    assert sent[0]["i_max"] == "abc" and sent[2]["type"] == "loại lạ"  # giá trị lạ giữ nguyên
    assert listed == ["MBA T1", "Bơm", "Quạt"] and not st["update"] and not st["stale"]
    assert downloads == [] and disabled is False and bundle is False


@needs_node
@pytest.mark.parametrize("replies,message", [
    ({"status": [_done(), _done(update_errors=["Đĩa đầy."])]}, "Đĩa đầy."),
    ({"rebuild": [{"net": True}]}, "nội dung đang sửa vẫn còn"),
    ({"rebuild": [{"status": 404}]}, "Kết quả đã hết hạn (4 giờ không dùng)"),
    ({"rebuild": [{"status": 409, "body": {"error": "Bảng đã được cập nhật ở cửa sổ khác.",
                                           "code": "stale"}}]}, "cửa sổ khác"),
    ({"rebuild": [{"status": 400, "body": {"error": "Có 2 ô cần sửa.", "errors": [
        {"id": "d1", "field": "p", "message": "Sai từ máy chủ."},
        {"id": None, "field": "", "message": "Lỗi chung."}]}}]}, "Lỗi chung."),
], ids=["update_errors", "mat_mang", "404", "409", "400"])
def test_tc23_update_failure_keeps_edits(replies, message):
    out = _js(LOADED + """
      edit(0, 'p', '50'); down(0).click(); $('btn-kew1-update').click(); await drain();
      return [names(), ctl(1, 'p').value, state(), cellError(1, 'p'), ctl(1, 'p').disabled,
              $('kew1-result').hidden, requests.filter(q => q.url.includes('devices')).length];""",
        **replies)
    listed, p, st, cell, disabled, hidden, loads = out
    assert listed == ["MBA T1", "Bơm", "Quạt"] and p == "50"
    assert message in st["error"] and st["update"] and not disabled and not hidden
    assert loads == 1
    if "Lỗi chung." == message:
        assert cell == "Sai từ máy chủ."


@needs_node
def test_tc23_new_run_needs_second_click_and_picking_file_keeps_result():
    out = _js(LOADED + """
      edit(0, 'p', '50'); select('moi.rar');
      const kept = [$('kew1-result').hidden, names().length];
      $('btn-kew1-run').click(); const first = [state().error, requests.filter(q => q.method === 'POST').length];
      $('btn-kew1-run').click(); await drain();
      return [kept, first, requests.filter(q => q.method === 'POST').map(q => q.url), storage, state()];""")
    kept, first, posts, storage, st = out
    assert kept == [False, 3]
    assert "Bấm lần nữa" in first[0] and first[1] == 0
    assert posts == ["/api/kew/process"] and storage == {"kew1.task": "t2"} and not st["update"]


@needs_node
def test_tc23_restore_running_task():
    out = _js(LOADED + "return [names(), $('kew1-result').hidden, downloads, requests.map(q => q.url)];",
              status=[{"status": 200, "body": {"status": "processing", "progress": 40,
                                               "step": "x"}}, _done()])
    listed, hidden, downloads, urls = out
    assert listed == ["Bơm", "MBA T1", "Quạt"] and hidden is False and downloads == []
    assert urls == ["/api/kew/task-status/t1"] * 2 + ["/api/kew/devices/t1"]


@needs_node
def test_tc23_restore_gone_task_is_silent():
    out = _js(LOADED + "return [storage, state().error, $('kew1-result').hidden, requests.length];",
              status=[{"status": 404}])
    assert out == [{}, "", True, 1]


@needs_node
def test_tc23_blocked_session_storage():
    out = _js("""
      select('a.zip'); $('btn-kew1-run').click(); await drain();
      return [names(), state().error, requests.map(q => q.method)];""", blocked=True)
    assert out[0] == ["Bơm", "MBA T1", "Quạt"] and out[1] == ""


@pytest.mark.parametrize("path", [DEVJS, TOOLJS], ids=["devices", "tool"])
def test_tc23_no_unsafe_dom(path):
    src = _read(path)
    for bad in ("innerHTML", "insertAdjacentHTML", "outerHTML", "document.write"):
        assert bad not in src, bad
    assert not re.search(r"\b(alert|confirm)\s*\(", src)


def test_tc23_script_order():
    src = _read(BUNDLES)
    assert src.count("js/kew_devices.js") == 1
    assert src.index("js/kew_devices.js") < src.index("js/kew_tool.js")
    between = src[src.index("js/kew_devices.js"):src.index("js/kew_tool.js")]
    assert between.count("<script") == 1  # nạp ngay trước


# ───────────────────────── TC24, B2-B4 ─────────────────────────
def test_tc24_help_text():
    html = _read(HTML)
    assert re.search(r"<summary>Hướng dẫn cấu trúc file đo và các cột Excel</summary>", html)
    assert "thư mục mẹ" not in html and "└── Nhà máy A/" not in html
    docs = _read(ROOT / "docs" / "huong-dan-xu-ly-kew.md")
    assert "thư mục mẹ" in docs.lower()
    for text in (html, docs, _read(ROOT / "docs" / "excel-readme.md")):
        low = text.lower()
        assert "zip đã xử lý" not in low
        assert not re.search(r"giải nén[^.\n]*sửa[^.\n]*nén lại", low)


def test_b3_savebar_sticky():
    css = _read(CSS)
    body = re.search(r"\.kew1-savebar\s*\{([^}]*)\}", css).group(1)
    for part in ("position: sticky", "bottom: 0", "background: var(--"):
        assert part in body, part
    assert re.search(r"\.kew1-devtable[^{]*\{[^}]*scroll-margin-bottom", css)
    assert re.search(r'class="actions kew1-savebar"', _read(HTML))


def test_b2_wide_name_column():
    assert re.search(r"@media \(min-width: 1000px\)[^\n]*kew1-col-name[^}]*width: 320px", _read(CSS))


@needs_node
def test_b2_name_cell_has_full_title():
    out = _js(LOADED + """
      const long = 'Máy nén khí trục vít số 2 phân xưởng ép nhựa';
      edit(0, 'name', long);
      return [ctl(1, 'name').title, ctl(0, 'name').title, long,
              $('kew1-files').querySelector('tbody').textContent];""")
    title, edited, long, table = out
    assert title == "MBA T1" and edited == long
    assert "ZIP trọn bộ" not in table and "Bảng 6.3" in table and "a_processed.zip" in table


# ───────────────────────── ô tích qua cập nhật (TC10-TC12) ─────────────────────────
def _files(chapter5="ok"):
    return [{"key": k, "label": k, "filename": f"{k}.docx", "status": s, "size": 10,
             "reason": "" if s == "ok" else "hỏng"}
            for k, s in (("project", "ok"), ("chapter5", chapter5), ("table6", "ok"))]


@needs_node
def test_tc10_selection_kept_across_updates_and_failed_file_comes_back():
    out = _js(LOADED + """
      toggle(1); const before = picks();
      edit(0, 'p', '50'); $('btn-kew1-update').click(); await drain(); const gone = picks();
      edit(0, 'p', '51'); $('btn-kew1-update').click(); await drain();
      return [before, gone, picks(), storage];""",
        status=[_done(0, files=_files()), _done(1, files=_files("failed")),
                _done(2, files=_files())])
    before, gone, back, storage = out
    assert before == {"ticked": [True, False, True], "main": "Tải 2 file đã chọn"}
    assert gone == {"ticked": [True, True], "main": "Tải tất cả (2)"}
    assert back == before
    assert storage == {"kew1.task": "t1"}  # không lưu lựa chọn; tải lại trang là tích hết


@needs_node
def test_tc10_file_present_first_time_after_update_is_ticked():
    out = _js(LOADED + """
      toggle(0); edit(0, 'p', '50'); $('btn-kew1-update').click(); await drain();
      return picks();""",
        status=[_done(0, files=_files("skipped")), _done(1, files=_files())])
    assert out == {"ticked": [False, True, True], "main": "Tải 2 file đã chọn"}


@needs_node
@pytest.mark.parametrize("replies", [
    {"status": [_done(0, files=_files()), _done(0, files=_files(), update_errors=["Đĩa đầy."])]},
    {"rebuild": [{"net": True}], "status": [_done(0, files=_files())]},
    {"rebuild": [{"status": 404}], "status": [_done(0, files=_files())]},
], ids=["update_errors", "mat_mang", "404"])
def test_tc10_selection_kept_when_update_fails(replies):
    out = _js(LOADED + """
      toggle(1); edit(0, 'p', '50'); $('btn-kew1-update').click(); await drain();
      return [picks(), locks()];""", **replies)
    picked, locked = out
    assert picked == {"ticked": [True, False, True], "main": "Tải 2 file đã chọn"}
    assert not any(locked)


@needs_node
def test_tc11_download_controls_locked_while_updating():
    out = _js(LOADED + """
      edit(0, 'p', '50'); $('btn-kew1-update').click();
      const locked = locks();
      $('btn-kew1-download').click(); rowButtons()[0].click(); toggle(0);
      await drain();
      return [locked, locks(), requests.filter(q => q.url.includes('task-file')).length,
              picks().ticked];""",
        status=[_done(0, files=_files()), _done(1, files=_files())])
    during, after, fetched, ticked = out
    assert during and all(during) and not any(after)
    assert fetched == 0 and ticked == [True] * 3


@needs_node
def test_tc11_downloading_blocks_update_and_run_even_if_table_loads_late():
    """Bảng thiết bị nạp xong giữa lúc đang tải thì vẫn phải khóa."""
    out = _js(LOADED + """
      $('btn-kew1-download').click(); unhold(); await flushAll();
      const during = [ctl(0, 'name').disabled, $('btn-kew1-update').disabled,
                      $('btn-kew1-run').disabled, $('btn-kew1-download').disabled];
      select('b.zip'); $('btn-kew1-run').click(); $('btn-kew1-update').click();
      await drain();
      return [during, requests.filter(q => q.method === 'POST').length, ctl(0, 'name').disabled,
              downloads];""",
        devices=[{"hold": True, "body": PAYLOAD}], status=[_done(0, files=_files())])
    during, posts, disabled, downloads = out
    assert during == [True, True, True, True]
    assert posts == 0 and disabled is False
    assert downloads == ["project.docx", "chapter5.docx", "table6.docx"]


@needs_node
def test_tc12_stale_note_with_edit_undo_and_update_does_not_block_download():
    out = _js(LOADED + """
      const s0 = $('kew1-stale').hidden;
      edit(0, 'p', '50'); const s1 = [$('kew1-stale').hidden, $('btn-kew1-download').disabled];
      $('btn-kew1-undo').click(); const s2 = $('kew1-stale').hidden;
      edit(0, 'p', '50'); $('btn-kew1-update').click(); await drain();
      return [s0, s1, s2, $('kew1-stale').hidden];""",
        status=[_done(0), _done(1)])
    assert out == [True, [False, False], True, True]

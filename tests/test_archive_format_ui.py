"""Nghiệm thu giao diện chọn loại file nén (TC10-TC13). Các phần chạy JS cần node."""
from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

from app import app

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "static" / "js"
HELPER = JS / "archive_format.js"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="không có node")

MISSING = "Máy chủ chưa có WinRAR nên đã tải file ZIP thay cho RAR."
FAILED = "Không nén được RAR nên đã tải file ZIP thay thế."


def _js(name: str) -> str:
    return (JS / f"{name}.js").read_text(encoding="utf-8")


def _node(program: str, payload: dict):
    r = subprocess.run([NODE, "-e", program], input=json.dumps(payload), capture_output=True,
                       text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# Môi trường trình duyệt tối thiểu cho archive_format.js
ENV = r"""
const vm = require('vm'), fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
function el() {
  return { value: 'rar', textContent: '', listeners: {},
    addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); },
    fire(t) { (this.listeners[t] || []).forEach(f => f({})); } };
}
function makeStorage(store, mode) {
  return {
    getItem(k) { if (mode === 'blocked') throw new Error('blocked'); return k in store ? store[k] : null; },
    setItem(k, v) { if (mode === 'blocked' || mode === 'readonly') throw new Error('blocked'); store[k] = String(v); },
  };
}
function res(type, reason) {
  return { headers: { get: k => k === 'Content-Type' ? type : (k === 'X-PLT-Archive-Fallback' ? reason : null) } };
}
function boot(store, mode) {
  const selects = [el(), el()], notes = [el(), el()], docEvents = {}, winEvents = {};
  const ctx = {
    console,
    document: {
      addEventListener: (t, f) => { docEvents[t] = f; },
      querySelectorAll: s => s === '[data-archive-format]' ? selects : (s === '[data-archive-note]' ? notes : []),
    },
    localStorage: makeStorage(store, mode),
    addEventListener: (t, f) => { winEvents[t] = f; },
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(input.helper, 'utf8'), ctx);
  docEvents.DOMContentLoaded();
  return { A: ctx.PltArchive, selects, notes, winEvents };
}
const state = b => ({ get: b.A.get(), headers: b.A.headers(), selects: b.selects.map(s => s.value),
                      notes: b.notes.map(n => n.textContent) });
"""


def _helper(body: str):
    program = ENV + body + "\nprocess.stdout.write(JSON.stringify(out));"
    return _node(program, {"helper": str(HELPER)})


# ───────────────────────── TC10 ─────────────────────────
@needs_node
def test_tc10_default_rar_remembered_and_synced():
    out = _helper(r"""
const store = {}, out = {};
let b = boot(store);
out.first = state(b);
const seen = [];
b.A.onChange(v => seen.push(v));
b.selects[1].value = 'zip'; b.selects[1].fire('change');
out.changed = state(b);
out.seen = seen.slice();
out.stored = store.plt_archive_format;
out.reload = state(boot(store));
out.junk = state(boot({ plt_archive_format: '7z' }));
b.A.set('nonsense');
out.reset = state(b);
store.plt_archive_format = 'zip';
b.winEvents.storage({ key: 'plt_archive_format' });
out.otherTab = state(b);
""")
    assert out["first"]["get"] == "rar" and out["first"]["headers"] == {"X-PLT-Archive": "rar"}
    assert out["changed"]["get"] == "zip" and out["changed"]["headers"] == {}
    assert out["changed"]["selects"] == ["zip", "zip"]
    assert out["seen"] == ["zip"] and out["stored"] == "zip"
    assert out["reload"]["get"] == "zip" and out["reload"]["selects"] == ["zip", "zip"]
    assert out["junk"]["get"] == "rar" and out["reset"]["get"] == "rar"
    assert out["otherTab"]["selects"] == ["zip", "zip"]


@needs_node
@pytest.mark.parametrize("mode", ["blocked", "readonly"])
def test_tc10_storage_blocked(mode):
    out = _helper(r"""
const b = boot({}, %s), out = [];
out.push(state(b));
b.A.set('zip'); out.push(state(b));
b.A.set('rar'); out.push(state(b));
""" % json.dumps(mode))
    assert [s["get"] for s in out] == ["rar", "zip", "rar"]
    assert out[1]["selects"] == ["zip", "zip"]


@needs_node
def test_tc10_received_and_note():
    out = _helper(r"""
const b = boot({}), out = [];
const step = (type, reason, name) => out.push([b.A.received(res(type, reason), name), b.notes.map(n => n.textContent)]);
step('application/vnd.rar', null, 'a.zip');
step('application/zip', 'missing', 'a.rar');
step('application/vnd.openxmlformats-officedocument.wordprocessingml.document', null, 'c.docx');
step('application/x-zip-compressed; charset=binary', 'error', 'B.ZIP');
step('application/vnd.ms-excel.sheet.macroEnabled.12', null, 'c.xlsm');
step('application/vnd.rar', null, 'x.RAR');
step('application/zip', null, 'x.zip');
step('application/zip', 'la', 'khong-duoi');
out.push([b.A.nameFor('Đo.zip'), b.A.nameFor('a.docx')]);
b.A.set('zip');
out.push([b.A.nameFor('Đo.rar'), b.A.nameFor('a.zip.bak')]);
""")
    assert out[0] == ["a.rar", ["", ""]]
    assert out[1] == ["a.zip", [MISSING, MISSING]]
    assert out[2] == ["c.docx", [MISSING, MISSING]]  # docx không đụng dòng báo
    assert out[3] == ["B.ZIP", [FAILED, FAILED]]
    assert out[4] == ["c.xlsm", [FAILED, FAILED]]
    assert out[5] == ["x.RAR", ["", ""]]
    assert out[6] == ["x.zip", ["", ""]]
    assert out[7] == ["khong-duoi.zip", ["", ""]]
    assert out[8] == ["Đo.rar", "a.docx"]
    assert out[9] == ["Đo.zip", "a.zip.bak"]


# ───────────────────────── TC11: trang ─────────────────────────
class _Tree(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source",
            "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.root = {"tag": "", "attrs": {}, "kids": [], "up": None}
        self.node = self.root
        self.all = []

    def handle_starttag(self, tag, attrs):
        node = {"tag": tag, "attrs": dict(attrs), "kids": [], "up": self.node}
        self.node["kids"].append(node)
        self.all.append(node)
        if tag not in self.VOID:
            self.node = node

    def handle_startendtag(self, tag, attrs):
        node = {"tag": tag, "attrs": dict(attrs), "kids": [], "up": self.node}
        self.node["kids"].append(node)
        self.all.append(node)

    def handle_endtag(self, tag):
        node = self.node
        while node["up"] and node["tag"] != tag:
            node = node["up"]
        if node["up"]:
            self.node = node["up"]


def _walk(node):
    yield node
    for kid in node["kids"]:
        yield from _walk(kid)


@pytest.fixture(scope="module")
def page():
    html = app.test_client().get("/").get_data(as_text=True)
    tree = _Tree()
    tree.feed(html)
    return html, tree


def _actions_of(node):
    while node["up"] and "actions" not in node["attrs"].get("class", "").split():
        node = node["up"]
    assert node["up"], "không nằm trong .actions"
    return node


@pytest.mark.parametrize("key,value", [
    ("id", "btn-kew1-download"), ("id", "btn-compress-download-all"),
    ("id", "btn-convert-download-all"), ("id", "btn-pdf-download-all"),
    ("id", "btn-office-download-all-scan"), ("id", "btn-edit-img-zip"),
    ("onclick", "ktnlGenerate('dlnl')"), ("onclick", "ktnlGenerate('gp')"),
])
def test_tc11_selector_next_to_download_button(page, key, value):
    button, = [n for n in page[1].all if n["attrs"].get(key) == value]
    inside = list(_walk(_actions_of(button)))
    assert len([n for n in inside if "data-archive-format" in n["attrs"]]) == 1
    assert len([n for n in inside if "data-archive-note" in n["attrs"]]) == 1


def test_tc11_qr_wrapper_and_script_order(page):
    html, tree = page
    wrapper, = [n for n in tree.all if n["attrs"].get("id") == "qr-batch-archive"]
    assert wrapper["attrs"]["class"] == "actions" and "display:none" in wrapper["attrs"]["style"]
    assert any("data-archive-format" in n["attrs"] for n in _walk(wrapper))
    siblings = wrapper["up"]["kids"]
    assert siblings[siblings.index(wrapper) - 1]["attrs"]["id"] == "btn-qr-batch-download"
    assert html.index("js/tool_progress.js") < html.index("js/archive_format.js") < html.index("js/kew_devices.js")
    selects = [n for n in tree.all if "data-archive-format" in n["attrs"]]
    assert len(selects) == 10
    for select in selects:
        assert [o["attrs"]["value"] for o in select["kids"]] == ["rar", "zip"]
        assert "id" not in select["attrs"]


@pytest.mark.parametrize("name,pattern", [
    ("image_compress", r"options\.headers = PltArchive\.headers\(\).*?fetch\(API \+ '/bundle', options\)"),
    ("qr_generator", r"options\.headers = PltArchive\.headers\(\).*?fetch\('/api/qr/batch', options\)"),
    ("pdf_scan", r"'/api/office/bundle', \{[^}]*?PltArchive\.headers\(\)"),
    ("ktnl_handler", r"PltProgress\.request\(url, \{[^}]*?headers: headers.*?fetch\(url, \{[^}]*?headers: headers"),
])
def test_tc11_tools_send_header_and_use_real_type(name, pattern):
    src = _js(name)
    assert re.search(pattern, src, re.S)
    assert "PltArchive.received(res" in src


# ───────────────────────── TC11: KEW ─────────────────────────
@needs_node
@pytest.mark.parametrize("chosen,header,shown,saved", [
    ("rar", {"X-PLT-Archive": "rar"}, "Đông_processed.rar", "Đông_processed.zip"),
    ("zip", {}, "Đông_processed.zip", "Đông_processed.zip"),
])
def test_tc11_kew_download(tmp_path, chosen, header, shown, saved):
    """``saved``: máy chủ trả ZIP (không có WinRAR) thì tên lưu phải là .zip."""
    from tests import test_kew_tool_ui as kew

    harness = kew.HARNESS
    for old, new in (
        ("requests[requests.length - 1].cache = opts && opts.cache;",
         "requests[requests.length - 1].cache = opts && opts.cache;\n"
         "  requests[requests.length - 1].headers = opts && opts.headers;"),
        ("blob: () => (r.blobfail",
         "headers: { get: k => k === 'Content-Type' ? 'application/zip' : null },\n"
         "    blob: () => (r.blobfail"),
    ):
        assert harness.count(old) == 1
        harness = harness.replace(old, new)
    combined = tmp_path / "kew_with_archive.js"
    combined.write_text(
        "this.localStorage = { getItem: () => %s, setItem() {} };\n" % json.dumps(chosen)
        + _js("archive_format") + "\n" + _js("kew_tool"), encoding="utf-8")
    done = {"status": 200, "body": {
        "status": "completed", "progress": 100, "step": "Hoàn tất", "errors": [], "warnings": [],
        "input": {"kind": "raw", "label": "File đo thô", "devices": 1, "notice": ""},
        "files": [kew._file("project", "ok", filename="Đông_processed.zip")]}}
    steps = kew.RUN + [{"do": "download", "row": 0}, {"do": "drain"}]
    payload = {"js": str(combined), "ids": kew.IDS, "reports": list(kew.pipeline.REPORT_KEYS),
               "plt": False, "steps": steps, "replies": {"process": kew.ACCEPTED, "status": [done]}}
    first, second = _node(harness, payload)
    assert shown in first["rows"][0]["text"]
    request, = [q for q in second["requests"] if "task-file" in q["url"]]
    assert request["headers"] == header and request["cache"] == "no-store"
    assert [d["name"] for d in second["downloads"]] == [saved]


# ───────────────────────── TC11: PDF ─────────────────────────
PDF_HARNESS = r"""
const byId = {}, docEvents = {}, requests = [], saved = [];
let fail = false;
function node(id) {
  return { id, style: {}, value: '', textContent: '', innerHTML: '', disabled: false, listeners: {},
    addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); },
    appendChild() {}, removeChild() {}, setAttribute() {},
    click() { if (this.download) saved.push(this.download); else (this.listeners.click || []).forEach(f => f()); },
    fire(t) { (this.listeners[t] || []).forEach(f => f({})); } };
}
const select = node('select');
const ctx = {
  console, JSON, Math, Array, Object, String, Number, Promise, Error, TypeError, RegExp,
  setTimeout: () => 0,
  URL: { createObjectURL: () => 'blob:1', revokeObjectURL() {} },
  FormData: class { constructor() { this.keys = []; } append(k) { this.keys.push(k); } },
  document: {
    getElementById: id => byId[id] || (byId[id] = node(id)),
    createElement: () => node(''),
    querySelector: () => null,
    querySelectorAll: s => s === '[data-archive-format]' ? [select] : [],
    addEventListener: (t, f) => { (docEvents[t] = docEvents[t] || []).push(f); },
    body: node('body'),
  },
  localStorage: { store: {}, getItem(k) { return this.store[k] || null; }, setItem(k, v) { this.store[k] = v; } },
  addEventListener() {},
};
ctx.window = ctx;
ctx.PltProgress = {
  bind: () => ({ show() {}, set() {}, update() {}, done() {} }),
  estimateMs: () => 1,
  formatBytes: n => n + ' B',
  parseFilename: (h, fallback) => fallback,
  async runQueue(items, worker, o) {
    let done = 0;
    for (let i = 0; i < items.length; i++) {
      await worker(items[i], i);
      o.onUpdate(++done, items.length, { ok: true, item: items[i] });
    }
  },
  async request(url, o) {
    const headers = o.headers || {};
    requests.push({ url, headers });
    const bad = fail && url.endsWith('split-bundle');
    const type = headers['X-PLT-Archive'] ? 'application/vnd.rar' : 'application/zip';
    return { ok: !bad, status: bad ? 500 : 200, json: async () => ({ error: 'hỏng' }), blob: async () => ({ type }),
             headers: { get: k => k === 'Content-Type' ? type : null } };
  },
};
vm.createContext(ctx);
for (const f of input.files) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx);
(docEvents.DOMContentLoaded || []).forEach(f => f());
const flush = async () => { for (let i = 0; i < 30; i++) await new Promise(r => setImmediate(r)); };
const el = id => ctx.document.getElementById(id);
const choose = v => { select.value = v; select.fire('change'); };
const load = names => { el('pdf-file-input').files = names.map(n => ({ name: n, size: 10 })); el('pdf-file-input').fire('change'); };
"""


def _pdf(body: str):
    program = ("const vm = require('vm'), fs = require('fs');\n"
               "const input = JSON.parse(fs.readFileSync(0, 'utf8'));\n" + PDF_HARNESS
               + "(async () => {\n" + body + "\nprocess.stdout.write(JSON.stringify(out));\n})()"
               ".catch(e => { console.error(e.stack || e); process.exit(1); });")
    return _node(program, {"files": [str(HELPER), str(JS / "pdf_splitter.js")]})


@needs_node
def test_tc11_pdf_batch_header_and_repack():
    out = _pdf(r"""
const out = {};
load(['a.pdf', 'b.pdf']);
el('btn-pdf-process').click(); await flush();
out.first = requests.splice(0); out.firstSaved = saved.splice(0);
el('btn-pdf-download-all').click(); await flush();
out.again = requests.splice(0); out.againSaved = saved.splice(0);
choose('zip'); el('btn-pdf-download-all').click(); await flush();
out.zip = requests.splice(0); out.zipSaved = saved.splice(0);
choose('rar'); fail = true; el('btn-pdf-download-all').click(); await flush();
out.failed = requests.splice(0); out.failedSaved = saved.splice(0);
out.error = el('pdf-error').textContent;
choose('zip'); el('btn-pdf-download-all').click(); await flush();
out.kept = requests.splice(0); out.keptSaved = saved.splice(0);
el('btn-pdf-clear').click(); el('btn-pdf-download-all').click(); await flush();
out.cleared = requests.concat(saved);
""")
    bundle = "/api/pdf/split-bundle"
    assert [(r["url"], r["headers"]) for r in out["first"]] == [
        ("/api/pdf/split", {}), ("/api/pdf/split", {}), (bundle, {"X-PLT-Archive": "rar"})]
    assert out["firstSaved"] == ["tach-file-in-hang-loat.rar"]
    assert out["again"] == [] and out["againSaved"] == ["tach-file-in-hang-loat.rar"]
    assert out["zip"] == [{"url": bundle, "headers": {}}]
    assert out["zipSaved"] == ["tach-file-in-hang-loat.zip"]
    assert [r["url"] for r in out["failed"]] == [bundle] and out["failedSaved"] == []
    assert out["error"] == "hỏng"
    assert out["kept"] == [] and out["keptSaved"] == ["tach-file-in-hang-loat.zip"]  # giữ file cũ
    assert out["cleared"] == []


@needs_node
@pytest.mark.parametrize("chosen,custom,header,expect", [
    ("rar", "", {"X-PLT-Archive": "rar"}, "in-a.rar"),
    ("zip", "", {}, "in-a.zip"),
    ("rar", "Lo.RAR", {"X-PLT-Archive": "rar"}, "Lo.rar"),
    ("zip", "Lo.rar", {}, "Lo.zip"),
])
def test_tc11_pdf_single(chosen, custom, header, expect):
    out = _pdf(r"""
choose(%s); load(['a.pdf']); el('pdf-custom-name').value = %s;
el('btn-pdf-process').click(); await flush();
const out = { requests, saved };
""" % (json.dumps(chosen), json.dumps(custom)))
    assert out["requests"] == [{"url": "/api/pdf/split", "headers": header}]
    assert out["saved"] == [expect]


# ───────────────────────── TC12: sửa ảnh KEW ─────────────────────────
def _function(src: str, name: str) -> str:
    start = src.index(f"async function {name}(")
    depth, at = 0, src.index("{", start)
    for at in range(at, len(src)):
        depth += {"{": 1, "}": -1}.get(src[at], 0)
        if depth == 0:
            break
    return src[start:at + 1]


def _edit_zip(chosen: str, server: str):
    program = r"""
const vm = require('vm'), fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const requests = [], saved = [], zipped = [], els = {};
const node = () => ({ style: {}, textContent: '', innerHTML: 'nút', disabled: false,
  click() { saved.push(this.download); }, remove() {} });
const ctx = {
  console,
  EDITED_FILES: [{ name: 'PS-SD000.BMP', blob: 'b1' }, { name: 'PS-SD001.BMP', blob: 'b2' }],
  document: { getElementById: id => els[id] || (els[id] = node()), createElement: node,
              body: { appendChild() {} }, addEventListener() {} },
  URL: { createObjectURL: () => 'blob:1', revokeObjectURL() {} },
  localStorage: { getItem: () => input.chosen, setItem() {} },
  FormData: class { constructor() { this.names = []; } append(k, v, n) { this.names.push(k + ':' + n); } },
  JSZip: class { file(n) { zipped.push(n); } async generateAsync() { return 'zip'; } },
  fetch: async (url, o) => {
    requests.push({ url, method: o.method, headers: o.headers, names: o.body.names });
    if (input.server === 'net') throw new TypeError('Failed to fetch');
    const type = input.server === 'fallback' ? 'application/zip' : 'application/vnd.rar';
    return { ok: input.server !== '500', status: input.server === '500' ? 500 : 200, blob: async () => 'x',
             headers: { get: k => k === 'Content-Type' ? type :
               (k === 'X-PLT-Archive-Fallback' && input.server === 'fallback' ? 'missing' : null) } };
  },
};
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(input.helper, 'utf8'), ctx);
vm.runInContext(input.code, ctx);
ctx.downloadEditedZip().then(() => {
  const error = els['ei-error'];
  process.stdout.write(JSON.stringify({ requests, saved, zipped,
    error: error.style.display === 'block' ? error.textContent : '',
    button: [els['btn-edit-img-zip'].disabled, els['btn-edit-img-zip'].innerHTML] }));
});
"""
    out = _node(program, {"helper": str(HELPER), "chosen": chosen, "server": server,
                          "code": _function(_js("image_editor"), "downloadEditedZip")})
    assert out["button"] == [False, "nút"]
    return out


@needs_node
def test_tc12_zip_stays_in_browser():
    out = _edit_zip("zip", "ok")
    assert out["requests"] == [] and out["saved"] == ["Meter_Images.zip"]
    assert out["zipped"] == ["PS-SD000.BMP", "PS-SD001.BMP"] and out["error"] == ""


@needs_node
def test_tc12_rar_uses_server():
    out = _edit_zip("rar", "ok")
    assert out["requests"] == [{
        "url": "/api/compress/bundle", "method": "POST", "headers": {"X-PLT-Archive": "rar"},
        "names": ["files:PS-SD000.BMP", "files:PS-SD001.BMP"]}]
    assert out["saved"] == ["Meter_Images.rar"] and out["zipped"] == [] and out["error"] == ""


@needs_node
def test_tc12_server_without_winrar():
    out = _edit_zip("rar", "fallback")
    assert out["saved"] == ["Meter_Images.zip"] and out["zipped"] == []


@needs_node
@pytest.mark.parametrize("server", ["500", "net"])
def test_tc12_server_error_still_gives_zip(server):
    out = _edit_zip("rar", server)
    assert len(out["requests"]) == 1 and out["saved"] == ["Meter_Images.zip"]
    assert out["zipped"] == ["PS-SD000.BMP", "PS-SD001.BMP"] and out["error"] == FAILED.replace(
        "Không nén được RAR", "Không tạo được RAR")


# ───────────────────────── TC13: chữ KEW ─────────────────────────
def test_tc13_kew_says_file_do():
    """Bỏ qua comment và docstring: chỉ xét chữ người dùng thấy."""
    texts = {}
    for name in ("pipeline", "kew_api", "device_table", "organize_field_zip"):
        tree = ast.parse((ROOT / "modules" / "kew" / f"{name}.py").read_text(encoding="utf-8"))
        docstrings = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
        texts[name] = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
                       and isinstance(n.value, str) and id(n) not in docstrings]
    for name in ("kew_tool", "kew_devices"):
        src = re.sub(r"/\*.*?\*/", "", _js(name), flags=re.S)
        texts[name] = [re.sub(r"(^|\s)//.*$", "", line) for line in src.splitlines()]
    html = (ROOT / "templates" / "components" / "workspaces" / "kew.html").read_text(encoding="utf-8")
    texts["kew.html"] = re.sub(r"\{#.*?#\}|<!--.*?-->", "", html, flags=re.S).splitlines()
    left = [(name, t) for name, items in texts.items() for t in items
            if "hồ sơ" in t.lower() or "zip thô" in t.lower()]
    assert not left, left
    assert "File đo đã xử lý" in texts["pipeline"]

"""Nghiệm thu giao diện KEW một cửa sổ và static/js/kew_tool.js (TC19, TC20, B2)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from modules.kew import pipeline

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "static" / "js" / "kew_tool.js"
HTML = ROOT / "templates" / "components" / "workspaces" / "kew.html"
CSS = ROOT / "static" / "css" / "style.css"
BUNDLES = ROOT / "templates" / "components" / "scripts" / "tool_bundles.html"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="không có node")

IDS = [
    "kew1-zip-input", "kew1-drop", "kew1-file-label", "kew1-project-name", "kew1-reports",
    "btn-kew1-run", "kew1-progress", "kew1-status", "btn-kew1-resume", "kew1-error",
    "kew1-result", "kew1-kind", "kew1-notice", "kew1-files", "kew1-warnings",
    "kew1-warnings-count", "kew1-warnings-list", "kew1-help",
    "btn-kew1-bundle", "kew1-bundle-info", "kew1-stale", "kew1-devices", "kew1-grid",
    "kew1-devices-note", "btn-kew1-update", "btn-kew1-undo",
]


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _tag(html: str, id_: str) -> str:
    m = re.search(r"<\w+\b[^>]*\bid=\"" + re.escape(id_) + r"\"[^>]*>", html)
    assert m, id_
    return m.group(0)


@pytest.fixture(scope="module")
def page():
    from app import app
    return app.test_client().get("/kew").get_data(as_text=True)


# ───────────────────────── TC19 ─────────────────────────
@pytest.mark.parametrize("id_", IDS)
def test_tc19_id_exactly_once(page, id_):
    assert page.count(f'id="{id_}"') == 1


def test_tc19_old_ui_removed(page):
    for old in ("kew-subtab", "kew-panel", "kew-word", "kew-field"):
        assert old not in page, old
    src = _read(HTML)
    assert "<script" not in src and "onclick" not in src and "alert(" not in src
    assert 'id="workspace-kew"' in src and 'id="app-container"' in src


def test_tc19_attributes():
    html = _read(HTML)
    assert not re.search(r"\sopen\b", _tag(html, "kew1-help"))
    assert not re.search(r"\sopen\b", _tag(html, "kew1-warnings"))
    drop = _tag(html, "kew1-drop")
    assert 'role="button"' in drop and 'tabindex="0"' in drop
    assert "disabled" in _tag(html, "btn-kew1-run")
    assert 'maxlength="80"' in _tag(html, "kew1-project-name")
    assert 'for="kew1-project-name"' in html
    status = _tag(html, "kew1-status")
    assert 'role="status"' in status and 'aria-live="polite"' in status
    assert 'role="alert"' in _tag(html, "kew1-error")
    boxes = re.findall(r'<input type="checkbox" value="(\w+)" checked>', html)
    assert tuple(boxes) == pipeline.REPORT_KEYS


def test_tc19_script_order(page):
    bundles = _read(BUNDLES)
    assert bundles.count("js/kew_tool.js") == 1
    assert page.count("js/kew_tool.js") == 1
    assert page.index("js/tool_progress.js") < page.index("js/kew_tool.js")


def test_css_no_hardcoded_colors():
    """Trang KEW không còn CSS riêng trong template; phần riêng nằm ở style.css, chỉ dùng token."""
    html = _read(HTML)
    assert "<style" not in html and not re.search(r"\sstyle=", html)
    css = re.sub(r"/\*.*?\*/", "", _read(CSS), flags=re.S)
    rules = [(sel, body) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css) if ".kew1-" in sel]
    assert rules
    for sel, body in rules:
        assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", body), sel
        assert not re.search(r"\b(rgb|rgba|hsl)\(", body), sel
    assert re.search(r"@media \(max-width: 640px\)\s*\{\s*\.kew1-table thead", css)
    assert re.search(r":is\([^)]*\.btn-primary[^)]*\.dropzone[^)]*\):focus-visible", css)


# ───────────────────────── B2 ─────────────────────────
def _theme_vars(selector: str) -> dict[str, str]:
    m = re.search(re.escape(selector) + r"\s*\{(.*?)\}", _read(CSS), re.S)
    return dict(re.findall(r"(--[\w-]+)\s*:\s*(#[0-9a-fA-F]{6})", m.group(1)))


def _contrast(a: str, b: str) -> float:
    def lum(c):
        out = 0.0
        for i, w in zip((1, 3, 5), (0.2126, 0.7152, 0.0722)):
            v = int(c[i:i + 2], 16) / 255
            out += w * (v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
        return out

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("selector", [':root, [data-bs-theme="dark"]', '[data-bs-theme="light"]'])
def test_b2_primary_button_contrast(selector):
    v = _theme_vars(selector)
    button = _tag(_read(HTML), "btn-kew1-run")
    assert re.search(r'class="[^"]*\bbtn-primary\b', button)
    primary = re.search(r"^\.btn-primary\s*\{(.*?)\}", _read(CSS), re.S | re.M).group(1)
    assert "background: var(--accent)" in primary and "color: #fff" in primary
    assert _contrast(v["--accent"], "#ffffff") >= 4.5
    disabled = re.search(r":is\([^)]*\.btn-primary[^)]*\):disabled\s*\{(.*?)\}", _read(CSS), re.S).group(1)
    assert "opacity: .5" in disabled and "cursor: not-allowed" in disabled


# ───────────────────────── TC20 ─────────────────────────
def test_tc20_no_unsafe_dom():
    src = _read(JS)
    for bad in ("innerHTML", "insertAdjacentHTML", "outerHTML", "document.write"):
        assert bad not in src, bad
    assert not re.search(r"\balert\s*\(", src)


HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const byId = {}, downloads = [], requests = [], timers = [];

class El {
  constructor(tag, id) {
    this.tagName = tag; this.id = id || ''; this.children = []; this.listeners = {};
    this.attrs = {}; this.hidden = false; this.disabled = false; this.value = '';
    this._text = ''; this.className = ''; this.files = null; this.checked = false;
    const self = this, set = new Set();
    this.classList = { add: c => set.add(c), remove: c => set.delete(c), contains: c => set.has(c) };
  }
  set innerHTML(v) { throw new Error('innerHTML'); }
  get textContent() { return this._text + this.children.map(c => c.textContent).join(''); }
  set textContent(v) { this.children = []; this._text = String(v); }
  appendChild(c) { this.children.push(c); return c; }
  removeChild(c) { this.children = this.children.filter(x => x !== c); return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  fire(t, e) {
    const ev = Object.assign({ preventDefault() {}, stopPropagation() {} }, e || {});
    (this.listeners[t] || []).forEach(f => f(ev));
  }
  click() {
    if (this.tagName === 'a') { downloads.push(this.href); return; }
    if (!this.disabled) this.fire('click');
  }
  querySelector(sel) { return this.children.find(c => c.tagName === sel) || null; }
  querySelectorAll() { return this.children.filter(c => c.tagName === 'input'); }
}
for (const id of input.ids) byId[id] = new El('div', id);
byId['kew1-files'].appendChild(new El('tbody'));
for (const k of input.reports) {
  const c = new El('input'); c.value = k; c.checked = true; byId['kew1-reports'].appendChild(c);
}
byId['btn-kew1-run'].disabled = true;
for (const id of ['btn-kew1-resume', 'kew1-error', 'kew1-result', 'kew1-warnings']) byId[id].hidden = true;

const document = {
  readyState: 'complete', body: new El('body'),
  getElementById: id => byId[id] || null,
  createElement: t => new El(t),
  addEventListener() {},
};
const replies = input.replies;           // { process: {...}, status: [..], last lặp lại }
let statusIndex = 0;
function respond(r) {
  if (r.net) return Promise.reject(new TypeError('Failed to fetch'));
  return Promise.resolve({
    ok: r.status >= 200 && r.status < 300, status: r.status,
    json: () => Promise.resolve(r.body || {}),
  });
}
function fetchFake(url, opts) {
  requests.push({ url, method: (opts && opts.method) || 'GET',
                  form: opts && opts.body ? opts.body.data : null });
  if (url === '/api/kew/process') return respond(replies.process);
  const r = replies.status[Math.min(statusIndex, replies.status.length - 1)];
  statusIndex++;
  return respond(r);
}
class FormData {
  constructor() { this.data = {}; }
  append(k, v, n) { this.data[k] = n !== undefined ? n : v; }
}
const percents = [];
const ctx = {
  document, console, Promise, JSON, Math, Number, String, Array, Object, Error, TypeError,
  RegExp, isFinite, encodeURIComponent, FormData, fetch: fetchFake,
  setTimeout: (f, ms) => timers.push({ f, ms }),
};
ctx.window = ctx;
if (input.plt) {
  ctx.PltProgress = {
    formatBytes: n => n + ' B',
    create: () => ({ set: p => percents.push(p), done() { percents.push(100); }, fail() {} }),
    request: (url, o) => {
      for (const fr of [0.2, 1, 0.1]) o.onProgress({ phase: 'upload', fraction: fr, percent: 40 * fr });
      o.onProgress({ phase: 'process', fraction: 0.9, percent: 85 });
      o.onProgress({ phase: 'done', fraction: 1, percent: 100 });
      return fetchFake(url, o);
    },
  };
}
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(input.js, 'utf8'), ctx);

const flush = () => new Promise(r => setImmediate(r));
const delays = [];
async function drain() {
  for (let i = 0; i < 200; i++) {
    await flush(); await flush();
    const t = timers.shift();
    if (!t) return;
    delays.push(t.ms);
    t.f();
  }
  throw new Error('poll không dừng');
}
function snapshot() {
  const tbody = byId['kew1-files'].children[0];
  const walk = e => [e, ...e.children.flatMap(walk)];
  return {
    delays: delays.slice(), percents: percents.slice(), downloads: downloads.slice(),
    requests: requests.slice(),
    error: byId['kew1-error'].hidden ? '' : byId['kew1-error'].textContent,
    status: byId['kew1-status'].textContent,
    resumeHidden: byId['btn-kew1-resume'].hidden,
    runDisabled: byId['btn-kew1-run'].disabled,
    dropDisabled: byId['kew1-drop'].attrs['aria-disabled'] || 'false',
    resultHidden: byId['kew1-result'].hidden,
    fileLabel: byId['kew1-file-label'].textContent,
    bundleInfo: byId['kew1-bundle-info'].textContent,
    name: byId['kew1-project-name'].value,
    warningsHidden: byId['kew1-warnings'].hidden,
    rows: tbody.children.map(tr => ({
      text: tr.textContent,
      classes: walk(tr).map(e => e.className).join(' '),
      tags: walk(tr).map(e => e.tagName),
    })),
  };
}
async function main() {
  const out = [];
  for (const step of input.steps) {
    if (step.do === 'select') {
      const z = byId['kew1-zip-input'];
      z.files = [{ name: step.name, size: 1234 }];
      z.fire('change');
    } else if (step.do === 'click') {
      byId[step.id].click();
    } else if (step.do === 'download') {
      const walk = e => [e, ...e.children.flatMap(walk)];
      walk(byId['kew1-files'].children[0].children[step.row]).find(e => e.tagName === 'button').click();
    } else if (step.do === 'replies') {
      replies.status = step.status; statusIndex = 0;
    } else if (step.do === 'drain') {
      await drain();
      out.push(snapshot());
    }
  }
  process.stdout.write(JSON.stringify(out));
}
main().catch(e => { console.error(String(e && e.stack || e)); process.exit(1); });
"""

EVIL = "<img src=x onerror=alert(1)>"
RUN = [{"do": "select", "name": "du-an_tron_bo (2).zip"}, {"do": "click", "id": "btn-kew1-run"},
       {"do": "drain"}]
ACCEPTED = {"status": 200, "body": {"task_id": "t1", "project_name": "du-an"}}


def _processing(p):
    return {"status": 200, "body": {"status": "processing", "progress": p, "step": "Đang làm"}}


def _file(key, status, reason="", filename="f.docx"):
    return {"key": key, "label": key.upper(), "filename": filename, "status": status,
            "size": 10, "reason": reason}


DONE = {"status": 200, "body": {
    "status": "completed", "progress": 100, "step": "Hoàn tất", "errors": [],
    "warnings": [EVIL],
    "input": {"kind": "raw", "label": "ZIP thô", "devices": 3, "notice": ""},
    "files": [_file("bundle", "ok", filename=EVIL + ".zip"),
              _file("chapter5", "ok", filename=EVIL + ".docx"),
              _file("chapter4", "skipped", "Không có thiết bị type 4."),
              _file("table6", "failed", EVIL)],
}}
NET = {"net": True}


def _js(steps, status, process=ACCEPTED, plt=False):
    payload = {"js": str(JS), "ids": IDS, "reports": list(pipeline.REPORT_KEYS), "plt": plt,
               "steps": steps, "replies": {"process": process, "status": status}}
    r = subprocess.run([NODE, "-e", HARNESS], input=json.dumps(payload), capture_output=True,
                       text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@needs_node
def test_tc20_network_errors_stop_after_ten_then_resume():
    steps = RUN + [{"do": "replies", "status": [DONE]},
                   {"do": "click", "id": "btn-kew1-resume"}, {"do": "drain"}]
    stopped, resumed = _js(steps, [NET])
    polls = [q for q in stopped["requests"] if "task-status" in q["url"]]
    assert len(polls) == 10
    assert stopped["delays"] == [800] + [2000] * 9
    assert stopped["resumeHidden"] is False and stopped["runDisabled"] is False
    assert "Mất kết nối" in stopped["error"]
    assert resumed["requests"][-1]["url"] == "/api/kew/task-status/t1"
    assert sum(q["method"] == "POST" for q in resumed["requests"]) == 1
    assert resumed["resumeHidden"] is True and resumed["resultHidden"] is False
    assert resumed["error"] == ""


@needs_node
def test_tc20_failure_counter_resets_and_5xx_retries():
    status = [NET] * 9 + [_processing(10)] + [{"status": 503}] * 9 + [DONE]
    (snap,) = _js(RUN, status)
    assert snap["resultHidden"] is False and snap["resumeHidden"] is True


@needs_node
def test_tc20_404_stops_immediately():
    (snap,) = _js(RUN, [{"status": 404}])
    assert len([q for q in snap["requests"] if "task-status" in q["url"]]) == 1
    assert "Tiến trình không còn trên máy chủ, hãy nạp lại ZIP." in snap["error"]
    assert snap["resumeHidden"] is True and snap["runDisabled"] is False


@needs_node
def test_tc20_result_rendering_and_percent():
    (snap,) = _js(RUN, [_processing(50), _processing(20), _processing(90), DONE], plt=True)
    assert snap["percents"] == sorted(snap["percents"])
    assert snap["percents"][-1] == 100
    assert 58 in snap["percents"]  # 15 + 0.85 * 50; tiến độ tải lên không vượt 15
    assert snap["percents"][1:4] == sorted(snap["percents"][1:4])
    assert max(p for p in snap["percents"][:4]) <= 15
    ok, skipped, failed = snap["rows"]
    # ZIP trọn bộ chỉ hiện cạnh nút lớn, không lặp trong bảng
    assert EVIL + ".zip" in snap["bundleInfo"]
    assert not any("BUNDLE" in row["text"] for row in snap["rows"])
    assert EVIL + ".docx" in ok["text"]
    assert all("img" not in row["tags"] for row in snap["rows"])
    assert "Không có: Không có thiết bị type 4." in skipped["text"]
    assert "kew1-failed" not in skipped["classes"]
    assert "kew1-failed" in failed["classes"] and "Lỗi: " + EVIL in failed["text"]
    assert "button" in ok["tags"]
    assert "button" not in skipped["tags"] and "button" not in failed["tags"]
    assert snap["downloads"] == []  # không tự tải
    assert snap["warningsHidden"] is False


@needs_node
def test_tc20_request_form_and_name():
    (snap,) = _js(RUN, [DONE])
    post = snap["requests"][0]
    assert post["url"] == "/api/kew/process" and post["method"] == "POST"
    assert post["form"] == {"zip": "du-an_tron_bo (2).zip", "project_name": "du-an",
                            "reports": ",".join(pipeline.REPORT_KEYS)}
    assert snap["name"] == "du-an"


@needs_node
def test_tc20_controls_locked_while_running():
    steps = [{"do": "select", "name": "a.zip"}, {"do": "click", "id": "btn-kew1-run"},
             {"do": "click", "id": "btn-kew1-run"}, {"do": "select", "name": "b.zip"},
             {"do": "drain"}]
    (snap,) = _js(steps, [NET])
    assert sum(q["method"] == "POST" for q in snap["requests"]) == 1
    assert snap["fileLabel"].startswith("a.zip")


@needs_node
def test_tc20_rejections():
    (snap,) = _js([{"do": "select", "name": "a.7z"}, {"do": "drain"}], [DONE])
    assert ".zip" in snap["error"] and ".rar" in snap["error"] and snap["runDisabled"] is True
    (snap,) = _js(RUN, [DONE], process={"status": 400, "body": {"error": "File ZIP rỗng."}})
    assert "File ZIP rỗng." in snap["error"] and snap["runDisabled"] is False
    (snap,) = _js(RUN, [DONE], process=NET)
    assert "Không kết nối được máy chủ." in snap["error"]
    failed = {"status": 200, "body": {"status": "failed", "errors": [EVIL], "warnings": []}}
    (snap,) = _js(RUN, [failed])
    assert EVIL in snap["error"] and snap["resultHidden"] is True and snap["downloads"] == []


@needs_node
def test_tc20_download_after_expiry():
    steps = RUN + [{"do": "replies", "status": [{"status": 404}]},
                   {"do": "download", "row": 0}, {"do": "drain"}]
    first, second = _js(steps, [DONE])
    assert second["downloads"] == first["downloads"]
    assert "Kết quả đã hết hạn (4 giờ không dùng), hãy xử lý lại." in second["error"]


NAMES = [
    "du-an.zip", "DU-AN.ZIP", "du-an_tron_bo.zip", "du-an_tron_bo (1).zip",
    "du-an_processed(12).zip", "a_processed_tron_bo.zip", "a_TRON_BO.zip",
    "C:\\tmp\\x\\Nhà máy.zip", "/tmp/y/b.zip", "  c .zip", "_tron_bo.zip", "d (1).zip",
    "e_tron_bo_cu.zip", "f", "", "g.zip.zip", "h.rar", "H_TRON_BO.RAR", "k_processed (2).rar",
    "l.rar.zip",
]


@needs_node
def test_tc20_default_name_matches_python():
    code = ("const vm=require('vm'),fs=require('fs');const i=JSON.parse(fs.readFileSync(0,'utf8'));"
            "const c={document:{readyState:'complete',getElementById:()=>null}};c.window=c;"
            "vm.createContext(c);vm.runInContext(fs.readFileSync(i.js,'utf8'),c);"
            "process.stdout.write(JSON.stringify([i.names.map(c.KewTool.defaultProjectName),"
            "i.names.map(c.KewTool.isZipName)]));")
    r = subprocess.run([NODE, "-e", code], input=json.dumps({"js": str(JS), "names": NAMES}),
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    names, is_zip = json.loads(r.stdout)
    assert names == [pipeline.default_project_name(n) for n in NAMES]
    assert is_zip == [n.lower().endswith((".zip", ".rar")) for n in NAMES]

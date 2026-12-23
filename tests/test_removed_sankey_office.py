"""Khẳng định đã gỡ Sankey và Office ⇄ ZIP; PDF → Scan và chuyển .doc vẫn còn."""
from __future__ import annotations

import importlib
import json
import platform
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PDF_SCAN = ROOT / "static" / "js" / "pdf_scan.js"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="không có node")
TEXT_EXT = {".py", ".js", ".css", ".html", ".md", ".json", ".tex", ".txt"}


@pytest.fixture(scope="module")
def client():
    from app import app
    return app.test_client()


# ---------- TC1 ----------
@pytest.mark.parametrize("rel", [
    "modules/ktnl/sankey.py", "templates/components/workspaces/ktnl_sankey.html", "excel-macros",
    "docs/huong-dan-sankey.md", "templates/components/workspaces/office.html",
    "static/js/office_converter.js"])
def test_tc1_removed_paths(rel):
    assert not (ROOT / rel).exists()


def test_tc1_sankey_not_importable():
    with pytest.raises(ImportError):
        importlib.import_module("modules.ktnl.sankey")


@pytest.mark.parametrize("name", [
    "inspect_zip_entries", "repack_to_clean_office_zip", "extract_media_from_zip",
    "LEGACY_EXCEL_EXTENSIONS", "LEGACY_PPT_EXTENSIONS", "ALL_OFFICE_EXTENSIONS"])
def test_tc1_office_zip_symbols_removed(name):
    from modules.office import office_api
    assert not hasattr(office_api, name)


# ---------- TC2 ----------
def test_tc2_no_sankey_text():
    files = [ROOT / n for n in ("README.md", "CLAUDE.md", "AGENTS.md", "app.py", "requirements-dev.txt")]
    for d in ("modules", "static", "templates", "docs"):
        files += [p for p in (ROOT / d).rglob("*")
                  if p.is_file() and p.suffix.lower() in TEXT_EXT and "__pycache__" not in p.parts]
    assert len(files) > 30
    hits = [str(p.relative_to(ROOT)) for p in files
            if "sankey" in p.read_text(encoding="utf-8", errors="replace").lower()]
    assert not hits, hits


# ---------- TC3 ----------
@pytest.mark.parametrize("path", ["/ktnl/sankey", "/office-zip", "/api/ktnl/sankey-template"])
def test_tc3_get_404(client, path):
    assert client.get(path).status_code == 404


@pytest.mark.parametrize("path", ["/api/ktnl/sankey", "/api/office/inspect", "/api/office/to-zip",
                                  "/api/office/to-office"])
def test_tc3_post_404(client, path):
    assert client.post(path).status_code == 404


def test_tc3_url_map_has_no_removed_routes():
    from app import app
    rules = {r.rule for r in app.url_map.iter_rules()}
    assert not [r for r in rules if "sankey" in r or r.endswith(("/inspect-zip", "/to-zip", "/to-office",
                                                                 "/office-zip", "/office/inspect"))]
    assert {"/api/office/pdf-to-scan", "/api/office/bundle", "/pdf-scan", "/office"} <= rules


# ---------- TC4 ----------
@pytest.mark.parametrize("path", ["/pdf", "/pdf-scan", "/office"])
def test_tc4_pages_200(client, path):
    assert client.get(path).status_code == 200


# ---------- TC8 ----------
@needs_node
def test_tc8_node_check():
    r = subprocess.run([NODE, "--check", str(PDF_SCAN)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr


def test_tc8_loaded_once_no_removed_strings():
    s = PDF_SCAN.read_text(encoding="utf-8")
    for k in ("JSZip", "to-zip", "to-office"):
        assert k not in s, k
    b = (ROOT / "templates/components/scripts/tool_bundles.html").read_text(encoding="utf-8")
    assert b.count("js/pdf_scan.js") == 1


# Chạy pdf_scan.js với DOM và PltProgress giả, lái qua đúng các sự kiện người dùng.
# Kịch bản là danh sách bước; "snap" chụp lại trạng thái giao diện, cuối cùng luôn chụp thêm một lần.
HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
const steps = JSON.parse(process.argv[2]);
const els = {}, log = { requests: [], downloads: [], active: 0, maxActive: 0, pickerOpened: 0 };
function mkEl(id) {
  const el = { id, style: {}, listeners: {}, children: [], sel: {},
    get innerHTML() { return el._html || ''; }, set innerHTML(v) { el._html = v; el.children.length = 0; el.sel = {}; el.text = ''; },
    innerText: '', value: '', checked: false, disabled: false, text: '',
    addEventListener(t, f) { (el.listeners[t] = el.listeners[t] || []).push(f); },
    emit(t, ev) { if (t === 'click' && el.disabled) return;
      (el.listeners[t] || []).forEach(f => f(ev || { preventDefault() {} })); },
    appendChild(c) { el.children.push(c); return c; },
    querySelector(s) { const m = /data-action="(\w+)"/.exec(s);
      if (m && !el.innerHTML.includes(`data-action="${m[1]}"`)) return null;
      return el.sel[s] || (el.sel[s] = mkEl()); },
    click() { if (el.download) log.downloads.push(el.download);
      if (el.id === 'office-scan-input') log.pickerOpened++; }, remove() {} };
  return el;
}
const SETTINGS = ['office-scan-dpi', 'office-scan-quality', 'office-scan-gray', 'office-scan-png'];
['office-scan-input','btn-office-pdf-to-scan','office-scan-dropzone','office-scan-file-list','office-error-scan',
 'btn-office-download-all-scan','btn-office-clear-scan','office-status-scan','office-scan-progress',
 'office-spinner-scan','office-btn-text-scan', ...SETTINGS].forEach(i => els[i] = mkEl(i));
els['office-scan-dpi'].value = '100';
els['office-scan-quality'].value = '55';
els['office-scan-gray'].checked = true;
const ready = [];
const document = { getElementById: id => els[id] || null, createElement: () => mkEl(), body: mkEl(),
  addEventListener: (t, f) => { if (t === 'DOMContentLoaded') ready.push(f); } };
const PltProgress = { estimateMs: () => 1, parseFilename: (h, f) => f,
  create: host => ({ done(t) { host.text = t; }, set(p, t) { host.text = t; }, fail(t) { host.text = t; },
                     show() {}, update() {} }),
  request: async (url, opt) => {
    const files = opt.body.data.filter(d => d[0] === 'files');
    log.requests.push({ url, fields: opt.body.data.map(d => [d[0], d[0] === 'files' ? (d[2] || d[1].name) : d[1]]) });
    log.active++; log.maxActive = Math.max(log.maxActive, log.active);
    if (held) await new Promise(r => gates.push(r));
    else await new Promise(r => setTimeout(r, 5));
    log.active--;
    const bad = files.some(d => d[1] && d[1].name && d[1].name.startsWith('hong'));
    return { ok: !bad, json: async () => ({ error: 'PDF <hỏng>' }), blob: async () => ({ size: 3 }),
             headers: { get: () => null } };
  } };
let held = false; const gates = [];
class FormData { constructor() { this.data = []; } append(k, v, n) { this.data.push([k, v, n]); } }
const ctx = { document, PltProgress, FormData, setTimeout, console,
  window: { URL: { createObjectURL: () => 'blob:x', revokeObjectURL() {} } } };
vm.createContext(ctx);
const before = Object.keys(ctx);
vm.runInContext(src, ctx);
const added = Object.keys(ctx).filter(k => !before.includes(k));
const lexical = ['initPdfToScanListeners', 'escapeHtml', 'items', 'queue', 'running', 'BUNDLE_NAME', 'addFiles']
  .filter(n => vm.runInContext('typeof ' + n, ctx) !== 'undefined');
const wait = () => new Promise(r => setTimeout(r, 80));
const rows = () => els['office-scan-file-list'].children;
const snaps = [];
function snap() {
  snaps.push({
    runDisabled: els['btn-office-pdf-to-scan'].disabled,
    settingsDisabled: SETTINGS.map(i => els[i].disabled),
    rows: rows().map(r => ({ name: /class="file-name">([^<]*)</.exec(r.innerHTML)[1],
      text: (r.sel['.office-row-bar'] || {}).text, download: r.innerHTML.includes('data-action="download"'),
      error: r.innerHTML.includes('file-error') })),
    requests: log.requests.length, downloads: [...log.downloads],
    error: els['office-error-scan'].innerHTML, errorShown: els['office-error-scan'].style.display === 'block',
    status: els['office-status-scan'].innerText, all: els['btn-office-download-all-scan'].style.display,
    total: els['office-scan-progress'].text });
}
(async () => {
  ready.forEach(f => f());
  for (const [op, a, b] of steps) {
    if (op === 'add' || op === 'drop') {
      const files = a.map(([name, size]) => ({ name, size }));
      if (op === 'drop') els['office-scan-dropzone'].emit('drop', { preventDefault() {}, dataTransfer: { files } });
      else els['office-scan-input'].emit('change', { target: { files } });
    } else if (op === 'run') els['btn-office-pdf-to-scan'].emit('click');
    else if (op === 'set') {
      const el = els['office-scan-' + a];
      if (typeof b === 'boolean') el.checked = b; else el.value = b;
      el.emit(a === 'quality' ? 'input' : 'change');
    } else if (op === 'hold') held = true;
    else if (op === 'release') { held = false; gates.splice(0).forEach(r => r()); await wait(); }
    else if (op === 'wait') await wait();
    else if (op === 'all') { els['btn-office-download-all-scan'].emit('click'); await wait(); }
    else if (op === 'clear') els['btn-office-clear-scan'].emit('click');
    else if (op === 'remove') rows()[a].sel['[data-action="remove"]'].emit('click');
    else if (op === 'snap') snap();
    else throw new Error('bước lạ: ' + op);
  }
  await wait();
  snap();
  process.stdout.write(JSON.stringify({ added, lexical, log, snaps, end: snaps[snaps.length - 1] }));
})();
"""

RUN, WAIT, SNAP = ["run"], ["wait"], ["snap"]
SCAN_URL = "/api/office/pdf-to-scan"
QUALITY_ERROR = "Chất lượng JPEG phải là số nguyên từ 1 đến 95."


def run_scan(*steps):
    r = subprocess.run([NODE, "-e", HARNESS, str(PDF_SCAN), json.dumps(steps)], capture_output=True,
                       text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def add(*names):
    """Mỗi tên một tệp, cỡ suy ra từ tên để cùng tên là cùng cỡ."""
    return ["add", [[n, len(n)] for n in names]]


def fields(name, dpi="100", quality="55", gray="true", png="false"):
    return [["files", name], ["dpi", dpi], ["quality", quality], ["gray", gray], ["png", png]]


def sent(out):
    return [r["fields"][0][1] for r in out["log"]["requests"] if r["url"] == SCAN_URL]


@needs_node
def test_tc8_no_globals():
    out = run_scan()
    assert out["added"] == [] and out["lexical"] == []


@needs_node
@pytest.mark.parametrize("how", ["add", "drop"])
def test_scan_tc1_choosing_files_sends_nothing(how):
    out = run_scan(SNAP, [how, [["a.pdf", 10], ["b.pdf", 20]]], WAIT)
    fresh, end = out["snaps"]
    assert fresh["runDisabled"] is True and fresh["rows"] == []
    assert out["log"]["requests"] == [] and out["log"]["downloads"] == []
    assert [(r["name"], r["text"]) for r in end["rows"]] == [("a.pdf", "Chờ scan"), ("b.pdf", "Chờ scan")]
    assert end["runDisabled"] is False


@needs_node
@pytest.mark.parametrize("steps", [[["clear"]], [["remove", 0]]])
def test_scan_tc1_button_disabled_when_list_emptied(steps):
    end = run_scan(add("a.pdf"), *steps)["end"]
    assert end["rows"] == [] and end["runDisabled"] is True and end["requests"] == 0


def test_scan_tc1_template_initial_button():
    html = (ROOT / "templates/components/workspaces/pdf_scan.html").read_text(encoding="utf-8")
    tag = re.search(r'<button[^>]*id="btn-office-pdf-to-scan"[^>]*>', html).group(0)
    assert re.search(r"\sdisabled\b", tag)
    assert re.search(r'id="office-btn-text-scan">Bắt đầu scan<', html)
    assert "Đổi thông số rồi bấm scan lại, không cần chọn lại file." not in html


@needs_node
def test_scan_tc2_single_file_auto_download_with_options():
    out = run_scan(add("a.pdf"), RUN, WAIT)
    assert [r["url"] for r in out["log"]["requests"]] == [SCAN_URL]
    assert out["log"]["requests"][0]["fields"] == fields("a.pdf")
    assert out["log"]["downloads"] == ["a_scan.pdf"]
    assert out["log"]["pickerOpened"] == 0
    assert out["end"]["all"] == "none"


@needs_node
def test_scan_tc3_settings_changed_before_run_apply_to_whole_batch():
    out = run_scan(add("a.pdf", "b.pdf"), ["set", "dpi", "300"], ["set", "quality", "70"],
                   ["set", "gray", False], ["set", "png", True], RUN, WAIT)
    assert [r["fields"] for r in out["log"]["requests"]] == [
        fields(n, "300", "70", "false", "true") for n in ("a.pdf", "b.pdf")]


@needs_node
@pytest.mark.parametrize("setting,value,expected", [
    ("dpi", "200", {"dpi": "200"}), ("quality", "90", {"quality": "90"}),
    ("gray", False, {"gray": "false"}), ("png", True, {"png": "true"})])
def test_scan_tc4_changing_setting_resets_results_and_rescans(setting, value, expected):
    out = run_scan(add("a.pdf", "b.pdf"), RUN, WAIT, SNAP, ["set", setting, value], SNAP, RUN, WAIT)
    done, reset, end = out["snaps"]
    assert done["all"] == "inline-block" and done["runDisabled"] is True
    assert [(r["text"], r["download"]) for r in reset["rows"]] == [("Chờ scan", False)] * 2
    assert reset["all"] == "none" and reset["runDisabled"] is False
    assert reset["total"] == "" and reset["requests"] == 2
    assert [r["fields"] for r in out["log"]["requests"][2:]] == [
        fields(n, **expected) for n in ("a.pdf", "b.pdf")]
    assert [r["download"] for r in end["rows"]] == [True, True]


@needs_node
def test_scan_tc4_changing_setting_clears_error_rows():
    out = run_scan(add("hong.pdf"), RUN, WAIT, SNAP, ["set", "dpi", "72"])
    failed, end = out["snaps"]
    assert failed["rows"][0]["error"] is True
    assert end["rows"][0] == {"name": "hong.pdf", "text": "Chờ scan", "download": False, "error": False}
    assert end["errorShown"] is False


@needs_node
def test_scan_tc5_nothing_left_to_run():
    out = run_scan(add("a.pdf"), RUN, WAIT, SNAP, RUN, WAIT)
    assert out["snaps"][0]["runDisabled"] is True
    assert len(out["log"]["requests"]) == 1 and out["log"]["downloads"] == ["a_scan.pdf"]


@needs_node
def test_scan_tc5_rerun_only_error_and_pending_rows():
    out = run_scan(add("a.pdf", "hong.pdf"), RUN, WAIT, SNAP, add("c.pdf"), RUN, WAIT)
    assert out["snaps"][0]["runDisabled"] is False
    assert sent(out) == ["a.pdf", "hong.pdf", "hong.pdf", "c.pdf"]
    assert out["end"]["rows"][0]["download"] is True


@needs_node
def test_scan_tc6_file_added_while_running_waits_for_next_click():
    out = run_scan(["hold"], add("a.pdf", "b.pdf"), RUN, add("c.pdf"), SNAP, ["release"], SNAP, RUN, WAIT)
    during, after, _ = out["snaps"]
    assert during["requests"] == 1 and during["rows"][2]["text"] == "Chờ scan"
    assert after["requests"] == 2 and after["rows"][2]["text"] == "Chờ scan"
    assert after["runDisabled"] is False and after["status"] == "Đã xử lý 2 tệp"
    assert sent(out) == ["a.pdf", "b.pdf", "c.pdf"]
    # Lượt sau chỉ có 1 tệp nên tự tải.
    assert out["log"]["downloads"] == ["c_scan.pdf"]


@needs_node
def test_scan_tc6_pending_row_removed_while_running_is_not_sent():
    out = run_scan(["hold"], add("a.pdf", "b.pdf"), RUN, ["remove", 1], ["release"])
    assert sent(out) == ["a.pdf"]
    assert [r["name"] for r in out["end"]["rows"]] == ["a.pdf"]
    assert out["end"]["total"] == "Đã xong 1/1 tệp (lỗi 0)"


@needs_node
@pytest.mark.parametrize("name", ["a.pdf", "hong.pdf"])
def test_scan_tc7_locked_while_running_then_unlocked(name):
    out = run_scan(["hold"], add(name), RUN, RUN, ["set", "dpi", "300"], SNAP, ["release"])
    during, end = out["snaps"]
    assert during["runDisabled"] is True and during["settingsDisabled"] == [True] * 4
    assert during["requests"] == 1
    assert end["settingsDisabled"] == [False] * 4 and end["requests"] == 1
    # Dòng lỗi thì nút bật lại để chạy lại; dòng xong thì không còn gì để chạy.
    assert end["runDisabled"] is (name == "a.pdf")


@needs_node
def test_scan_tc8_duplicates_ignored_in_every_state():
    out = run_scan(add("a.pdf", "a.pdf"), add("a.pdf"), SNAP,
                   ["hold"], RUN, add("a.pdf"), SNAP, ["release"],
                   add("a.pdf"), SNAP,
                   add("hong.pdf"), RUN, WAIT, add("hong.pdf"), SNAP,
                   ["add", [["a.pdf", 999]]])
    pending, running, done, error, end = out["snaps"]
    assert len(pending["rows"]) == len(running["rows"]) == len(done["rows"]) == 1
    assert done["rows"][0]["download"] is True  # thêm trùng không làm mất kết quả
    assert [r["name"] for r in error["rows"]] == ["a.pdf", "hong.pdf"]
    assert error["rows"][1]["error"] is True
    assert [r["name"] for r in end["rows"]] == ["a.pdf", "hong.pdf", "a.pdf"]  # khác cỡ thì nhận


@needs_node
@pytest.mark.parametrize("bad", ["", "   ", "0", "96", "80.5", "abc", "-1", "1e1"])
def test_scan_tc9_invalid_quality_rejected(bad):
    out = run_scan(add("a.pdf"), ["set", "quality", bad], RUN, WAIT)
    end = out["end"]
    assert out["log"]["requests"] == []
    assert end["errorShown"] is True and QUALITY_ERROR in end["error"]
    assert end["rows"][0]["text"] == "Chờ scan" and end["runDisabled"] is False
    assert end["settingsDisabled"] == [False] * 4


@needs_node
def test_scan_tc9_invalid_quality_checked_even_with_png_and_keeps_error_row():
    out = run_scan(add("hong.pdf"), RUN, WAIT, ["set", "png", True], ["set", "quality", "96"], RUN, WAIT)
    assert len(out["log"]["requests"]) == 1 and QUALITY_ERROR in out["end"]["error"]


@needs_node
@pytest.mark.parametrize("raw,posted", [("1", "1"), ("95", "95"), (" 080 ", "80")])
def test_scan_tc9_quality_bounds_accepted(raw, posted):
    out = run_scan(add("a.pdf"), ["set", "quality", raw], RUN, WAIT)
    assert [r["fields"] for r in out["log"]["requests"]] == [fields("a.pdf", quality=posted)]


@needs_node
def test_scan_tc10_non_pdf_rejected():
    out = run_scan(["drop", [["a.docx", 10], ["b.zip", 10]]], RUN, WAIT)
    end = out["end"]
    assert out["log"]["requests"] == [] and end["rows"] == [] and end["runDisabled"] is True
    assert end["errorShown"] is True and "Vui lòng chọn tệp PDF (.pdf)." in end["error"]


@needs_node
def test_scan_tc11_batch_sequential_error_isolated_and_bundle():
    out = run_scan(add("a.pdf", "hong.pdf", "c.PDF"), RUN, WAIT, ["all"])
    log, end = out["log"], out["end"]
    assert log["maxActive"] == 1
    assert [r["url"] for r in log["requests"]] == [SCAN_URL] * 3 + ["/api/office/bundle"]
    assert sent(out) == ["a.pdf", "hong.pdf", "c.PDF"]
    assert log["requests"][3]["fields"] == [["files", "a_scan.pdf"], ["files", "c_scan.pdf"],
                                            ["name", "pdf_scan_batch.zip"]]
    assert log["downloads"] == ["pdf_scan_batch.zip"]
    assert len(end["rows"]) == 3 and end["all"] == "inline-block"
    assert end["status"] == "Xong 2/3 tệp, 1 tệp lỗi"


# ---------- TC11 ----------
def test_tc11_translate_imports():
    from modules.office import office_api
    from modules.translate import translate_api
    for n in ("convert_legacy_to_modern_bytes", "convert_modern_to_legacy_bytes",
              "LEGACY_WORD_EXTENSIONS", "OLE_MAGIC"):
        assert getattr(translate_api, n) is getattr(office_api, n), n
    assert office_api.LEGACY_WORD_EXTENSIONS == {".doc", ".dot"}


@pytest.mark.parametrize("system", ["Linux", "Darwin"])
def test_tc11_convert_requires_windows(monkeypatch, system):
    from modules.office import office_api
    monkeypatch.setattr(platform, "system", lambda: system)
    with pytest.raises(RuntimeError, match="Windows"):
        office_api.convert_legacy_to_modern_bytes(b"x", ".doc")
    with pytest.raises(RuntimeError, match="Windows"):
        office_api.convert_modern_to_legacy_bytes(b"x", ".doc")


# ---------- TC12 ----------
def test_tc12_docs_and_requirements():
    def conv(n):
        t = (ROOT / n).read_text(encoding="utf-8")
        return t[t.index("## Quy ước dự án"):]
    assert conv("CLAUDE.md") == conv("AGENTS.md")
    names = {re.split(r"[\[<>=!~; ]", ln.strip(), maxsplit=1)[0].lower()
             for ln in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()}
    assert {"matplotlib", "pywin32"} <= names


def _has_word() -> bool:
    """Chỉ True khi có Windows + pywin32 + Microsoft Word thật."""
    if platform.system() != "Windows":
        return False
    try:
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        try:
            win32com.client.Dispatch("Word.Application").Quit()
        finally:
            pythoncom.CoUninitialize()
        return True
    except Exception:
        return False


def test_tc11_word_roundtrip_on_windows():
    if not _has_word():
        pytest.skip("Cần Windows + Microsoft Word")
    import io

    import docx
    from modules.office import office_api

    d = docx.Document()
    d.add_paragraph("Legacy roundtrip")
    buf = io.BytesIO()
    d.save(buf)
    old = office_api.convert_modern_to_legacy_bytes(buf.getvalue(), ".doc")
    assert old.startswith(office_api.OLE_MAGIC)
    new, ext = office_api.convert_legacy_to_modern_bytes(old, ".doc")
    assert ext == ".docx"
    assert "Legacy roundtrip" in [p.text for p in docx.Document(io.BytesIO(new)).paragraphs]

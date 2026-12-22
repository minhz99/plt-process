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
HARNESS = r"""
const vm = require('vm'), fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
const scenario = JSON.parse(process.argv[2]);
const els = {}, log = { requests: [], downloads: [], active: 0, maxActive: 0 };
function mkEl(id) {
  const el = { id, style: {}, listeners: {}, children: [],
    get innerHTML() { return el._html || ''; }, set innerHTML(v) { el._html = v; el.children.length = 0; }, innerText: '', value: '', checked: false,
    addEventListener(t, f) { (el.listeners[t] = el.listeners[t] || []).push(f); },
    emit(t, ev) { (el.listeners[t] || []).forEach(f => f(ev || { preventDefault() {} })); },
    appendChild(c) { el.children.push(c); return c; },
    querySelector() { return mkEl(); }, click() { if (el.download) log.downloads.push(el.download); }, remove() {} };
  return el;
}
['office-scan-input','btn-office-pdf-to-scan','office-scan-dropzone','office-scan-file-list','office-error-scan',
 'btn-office-download-all-scan','btn-office-clear-scan','office-status-scan','office-scan-progress',
 'office-scan-dpi','office-scan-quality','office-scan-gray','office-scan-png','office-spinner-scan',
 'office-btn-text-scan'].forEach(i => els[i] = mkEl(i));
els['office-scan-dpi'].value = '100';
els['office-scan-quality'].value = '55';
els['office-scan-gray'].checked = true;
const ready = [];
const document = { getElementById: id => els[id] || null, createElement: () => mkEl(), body: mkEl(),
  addEventListener: (t, f) => { if (t === 'DOMContentLoaded') ready.push(f); } };
const ctrl = { done() {}, set() {}, fail() {}, show() {}, update() {} };
const PltProgress = { create: () => ctrl, estimateMs: () => 1, parseFilename: (h, f) => f,
  request: async (url, opt) => {
    const files = opt.body.data.filter(d => d[0] === 'files');
    log.requests.push({ url, fields: opt.body.data.map(d => [d[0], d[0] === 'files' ? (d[2] || d[1].name) : d[1]]) });
    log.active++; log.maxActive = Math.max(log.maxActive, log.active);
    await new Promise(r => setTimeout(r, 5));
    log.active--;
    const bad = files.some(d => d[1] && d[1].name && d[1].name.startsWith('hong'));
    return { ok: !bad, json: async () => ({ error: 'PDF <hỏng>' }), blob: async () => ({ size: 3 }),
             headers: { get: () => null } };
  } };
class FormData { constructor() { this.data = []; } append(k, v, n) { this.data.push([k, v, n]); } }
const ctx = { document, PltProgress, FormData, setTimeout, console,
  window: { URL: { createObjectURL: () => 'blob:x', revokeObjectURL() {} } } };
vm.createContext(ctx);
const before = Object.keys(ctx);
vm.runInContext(src, ctx);
const added = Object.keys(ctx).filter(k => !before.includes(k));
const lexical = ['initPdfToScanListeners', 'escapeHtml', 'items', 'running', 'BUNDLE_NAME', 'addFiles']
  .filter(n => vm.runInContext('typeof ' + n, ctx) !== 'undefined');
const wait = () => new Promise(r => setTimeout(r, 120));
(async () => {
  ready.forEach(f => f());
  for (const batch of scenario.batches) {
    const files = batch.map(([name, size]) => ({ name, size }));
    if (scenario.drop) els['office-scan-dropzone'].emit('drop', { preventDefault() {}, dataTransfer: { files } });
    else els['office-scan-input'].emit('change', { target: { files } });
  }
  await wait();
  if (scenario.all) { els['btn-office-download-all-scan'].emit('click'); await wait(); }
  process.stdout.write(JSON.stringify({ added, lexical, log,
    error: els['office-error-scan'].innerHTML, errorShown: els['office-error-scan'].style.display,
    status: els['office-status-scan'].innerText, all: els['btn-office-download-all-scan'].style.display,
    rows: els['office-scan-file-list'].children.length }));
})();
"""


def run_scan(batches, drop=False, download_all=False):
    sc = json.dumps({"batches": batches, "drop": drop, "all": download_all})
    r = subprocess.run([NODE, "-e", HARNESS, str(PDF_SCAN), sc], capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@needs_node
def test_tc8_no_globals():
    out = run_scan([])
    assert out["added"] == [] and out["lexical"] == []


@needs_node
def test_scan_single_file_auto_download_with_options():
    out = run_scan([[["a.pdf", 10]]])
    req = out["log"]["requests"]
    assert [r["url"] for r in req] == ["/api/office/pdf-to-scan"]
    assert req[0]["fields"] == [["files", "a.pdf"], ["dpi", "100"], ["quality", "55"],
                                ["gray", "true"], ["png", "false"]]
    assert out["log"]["downloads"] == ["a_scan.pdf"]
    assert out["all"] == "none"


@needs_node
def test_scan_non_pdf_rejected():
    out = run_scan([[["a.docx", 10], ["b.zip", 10]]], drop=True)
    assert out["log"]["requests"] == [] and out["rows"] == 0
    assert out["errorShown"] == "block" and "Vui lòng chọn tệp PDF (.pdf)." in out["error"]


@needs_node
def test_scan_batch_sequential_dedup_error_isolated_and_bundle():
    out = run_scan([[["a.pdf", 1], ["hong.pdf", 2], ["a.pdf", 1]], [["c.PDF", 3], ["a.pdf", 1]]],
                   download_all=True)
    log = out["log"]
    assert log["maxActive"] == 1
    urls = [r["url"] for r in log["requests"]]
    assert urls == ["/api/office/pdf-to-scan"] * 3 + ["/api/office/bundle"]
    assert [r["fields"][0][1] for r in log["requests"][:3]] == ["a.pdf", "hong.pdf", "c.PDF"]
    assert log["requests"][3]["fields"] == [["files", "a_scan.pdf"], ["files", "c_scan.pdf"],
                                            ["name", "pdf_scan_batch.zip"]]
    # c.PDF được thêm giữa chừng ở lô riêng 1 tệp nên tự tải; a.pdf (lô nhiều tệp) thì không.
    assert log["downloads"] == ["c_scan.pdf", "pdf_scan_batch.zip"]
    assert out["rows"] == 3 and out["all"] == "inline-block"
    assert out["status"] == "Xong 2/3 tệp, 1 tệp lỗi"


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

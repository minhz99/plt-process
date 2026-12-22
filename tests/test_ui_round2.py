"""Nghiệm thu vòng 2: sửa lỗi thẩm định (A1-A10) và trang KEW chuyển sang class chung (B)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "templates"
JSDIR = ROOT / "static" / "js"
CSS = re.sub(r"/\*(?!\s*TẠM|\s*hết).*?\*/", "", (ROOT / "static" / "css" / "style.css").read_text(encoding="utf-8"),
             flags=re.S)
SWITCHER = (TEMPLATES / "components" / "scripts" / "tool_switcher.html").read_text(encoding="utf-8")
KEW = (TEMPLATES / "components" / "workspaces" / "kew.html").read_text(encoding="utf-8")
QR = (TEMPLATES / "components" / "workspaces" / "qr.html").read_text(encoding="utf-8")
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="không có node")
EVIL = '<img src=x onerror="a(\'1\')">&.bmp'


def _js(name):
    return (JSDIR / f"{name}.js").read_text(encoding="utf-8")


def _node(program):
    r = subprocess.run([NODE, "-e", program], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _func(source, name):
    m = re.search(r"^([ \t]*)(?:async )?function %s\(.*?^\1\}" % name, source, re.S | re.M)
    assert m, name
    return m.group(0)


def _bodies(selector):
    """Thân các rule có đúng selector này (một mình hoặc trong danh sách cách nhau bởi dấu phẩy)."""
    found = []
    for head, body in re.findall(r"([^{}]+)\{([^{}]*)\}", CSS):
        parts = [x.strip() for x in re.split(r",(?![^()]*\))", re.sub(r"/\*.*?\*/", "", head, flags=re.S))]
        if selector in parts:
            found.append(body)
    return found


# ───────────── A1: ô văn bản bản nháp ─────────────
@needs_node
@pytest.mark.parametrize("value,rows", [("", 3), ("ngắn", 3), ("x\n" * 40, 14)])
def test_a1_textarea_has_no_note_class(value, rows):
    program = ("function ktnlEl(tag, text, cls) { return { tag, className: cls || '' }; }\n"
               + _func(_js("ktnl_handler"), "ktnlTextBox")
               + "\nconst a = ktnlTextBox(%s, false), b = ktnlTextBox(%s, true);"
               "console.log(JSON.stringify([a, b]));" % (json.dumps(value), json.dumps(value)))
    edit, ai = _node(program)
    assert edit["tag"] == "textarea" and edit["className"].split() == ["input"]
    assert edit["readOnly"] is False and ai["readOnly"] is True and ai["className"] == "input"
    assert edit["rows"] == rows
    assert any("margin-top" in b for b in _bodies(".draft-item textarea"))


# ───────────── A2, A3 ─────────────
def test_a2_dropzone_border_fallback_before_color_mix():
    body = _bodies(".dropzone")[0]
    borders = re.findall(r"(?:^|;)\s*border\s*:\s*([^;]+)", body)
    assert len(borders) == 2
    assert borders[0] == "1.5px dashed var(--text-muted)" and "color-mix(" in borders[1]


def test_a3_empty_live_regions_stay_displayed():
    for selector in (".note:empty", ".panel > div:empty:not(.divider)",
                     ".progress-slot:not(:has(> :not(:empty)))"):
        bodies = _bodies(selector)
        assert bodies, selector
        assert not any(re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", b) for b in bodies), selector
    live = []
    for path in (TEMPLATES / "components" / "workspaces").glob("*.html"):
        live += re.findall(r'<div\b[^>]*role="status"[^>]*>', path.read_text(encoding="utf-8"))
    assert len(live) >= 8
    hidden = [s.strip() for s, b in re.findall(r"([^{}]+)\{([^{}]*)\}", CSS)
              if re.search(r"display\s*:\s*none", b)]
    for tag in live:
        ident = re.search(r'\bid="([^"]+)"', tag).group(1)
        classes = (re.search(r'\bclass="([^"]*)"', tag) or [None, ""])[1].split()
        assert "display:none" not in tag.replace(" ", ""), tag
        for sel in hidden:
            assert f"#{ident}" not in sel, sel
            assert not [c for c in classes if re.search(r"\.%s:empty" % c, sel)], sel


# ───────────── A4, A5, A6 ─────────────
def test_a4_qr_spinner_grid():
    body = _func(_js("qr_generator"), "_qrDoPreview")
    assert "spinner.style.display = 'grid'" in body and "spinner.style.display = 'block'" not in body


def test_a5_image_results_flex():
    body = _func(_js("image_editor"), "submitEditImages")
    assert "resultsContainer.style.display = 'flex'" in body
    assert "resultsContainer.style.display = 'block'" not in body


def test_a6_thumb_checker():
    assert "thumb.className = 'cmp-thumb checker'" in _js("image_compress")
    assert _bodies(".checker")


# ───────────── A7: alias không dính thuộc tính kế thừa ─────────────
@needs_node
def test_a7_prototype_names_fall_back():
    home = (TEMPLATES / "dashboard.html").read_text(encoding="utf-8")
    head = re.search(r"<head>.*?<script>(.*?)</script>", home, re.S).group(1)
    assert "hasOwnProperty" in head
    program = """
const head = %s;
const out = ['constructor', 'toString', '__proto__', 'hasOwnProperty', 'valueOf'].map(name => {
  const attrs = {};
  const document = { documentElement: { setAttribute: (k, v) => { attrs[k] = v; } } };
  const run = (path, saved) => new Function('document', 'localStorage', 'location', head)(
    document, { getItem: k => k === 'plt_active_tool' ? saved : null }, { pathname: '/' + path });
  run(name, null); const byPath = attrs['data-tool'];
  run('', name); return [name, byPath, attrs['data-tool']];
});
console.log(JSON.stringify(out));
""" % json.dumps(head)
    for name, by_path, by_saved in _node(program):
        assert (by_path, by_saved) == ("ktnl", "ktnl"), name


# ───────────── A8: giảm chuyển động ─────────────
def test_a8_reduced_motion():
    block = CSS[CSS.index("@media (prefers-reduced-motion: reduce)"):]
    for s in ("transition: none !important", ".spin { animation-duration", ".skeleton { animation: none"):
        assert s in block, s


# ───────────── A9: trạng thái dòng khi tách một file ─────────────
@needs_node
@pytest.mark.parametrize("mode,want", [("ok", ["running", "done"]), ("http", ["running", "error"]),
                                       ("net", ["running", "error"])])
def test_a9_single_file_row_status(mode, want):
    source = _js("pdf_splitter")
    program = r"""
const seen = [];
const _files = [{ file: { name: 'a.pdf', size: 5 }, status: 'pending', error: '' }];
const mode = %s;
function el() { return { style: {}, classList: { add() {}, remove() {} }, value: '', textContent: '',
  appendChild() {}, click() {}, remove() {}, setAttribute() {}, checked: false }; }
const document = { getElementById: el, querySelector: el, createElement: el, body: el() };
const URL = { createObjectURL: () => 'blob:', revokeObjectURL() {} };
const setTimeout = () => 0;
class FormData { append() {} }
const PltProgress = { bind: () => ({ show() {}, set() {}, update() {}, done() {}, fail() {} }),
  formatBytes: n => n + ' B', estimateMs: () => 1, parseFilename: (h, f) => f, request: () => fetch() };
const window = { PltProgress }, _selectedPdfFile = { name: 'a.pdf', size: 5 }, console_ = console;
const res = { ok: mode === 'ok', status: mode === 'ok' ? 200 : 400, headers: { get: () => '' },
  json: async () => ({ error: 'PDF hỏng' }), blob: async () => ({ size: 3 }) };
function fetch() { return mode === 'net' ? Promise.reject(new Error('mất mạng')) : Promise.resolve(res); }
function renderBatch() { seen.push([_files[0].status, _files[0].error]); }
let _busy = false;
const showError = () => {}, showStatus = () => {}, onListChanged = () => {}, updateButton = () => {},
  setBusy = () => {}, parsePages = () => '';
%s
submitPdfSplit().then(() => console.log(JSON.stringify(seen)),
                      e => { console.error(e.stack); process.exit(1); });
""" % (json.dumps(mode), _func(source, "submitPdfSplit"))
    seen = _node(program)
    assert [s for s, _ in seen] == want
    assert bool(seen[-1][1]) == (mode != "ok")


@needs_node
def test_a9_remove_button_has_label():
    assert "x.setAttribute('aria-label', `Xóa ${it.file.name} khỏi danh sách`)" in _js("pdf_splitter")


# ───────────── A10: bàn phím và thoát HTML ─────────────
@needs_node
def test_a10_keyboard_activation():
    handler = re.search(r"^document\.addEventListener\('keydown', e => \{.*?^\}\);", SWITCHER, re.S | re.M).group(0)
    program = """
let fn; const document = { addEventListener: (t, f) => { fn = f; } };
%s
function press(cls, key, disabled) {
  let clicks = 0, prevented = false;
  const target = { matches: sel => sel.split(',').map(s => s.trim()).includes('.' + cls),
                   getAttribute: () => disabled ? 'true' : null, click: () => { clicks++; } };
  fn({ key, target, preventDefault: () => { prevented = true; } });
  return [clicks, prevented];
}
console.log(JSON.stringify([
  ['dropzone', 'cat-row-body', 'qr-logo-box'].map(c => [press(c, 'Enter'), press(c, ' ')]),
  press('dropzone', 'Enter', true), press('dropzone', 'a'), press('input', 'Enter'), press('input', ' ')]));
""" % handler
    ok, disabled, other_key, other_enter, other_space = _node(program)
    assert ok == [[[1, True], [1, True]]] * 3
    assert disabled[0] == 0
    assert other_key == other_enter == other_space == [0, False]


def test_a10_elements_focusable():
    tag = re.search(r"<div\b[^>]*id=\"qr-logo-preview\"[^>]*>", QR).group(0)
    assert 'tabindex="0"' in tag and 'role="button"' in tag
    assert 'class="cat-row-body" tabindex="0" role="button"' in _js("ktnl_handler")
    focus = re.search(r":is\(([^)]*)\):focus-visible", CSS).group(1)
    assert ".cat-row-body" in focus and ".qr-logo-box" in focus


@needs_node
def test_a10_file_name_escaped():
    source = _js("image_editor")
    program = (_func(source, "eiEsc") + "\nconsole.log(JSON.stringify([eiEsc(%s), eiEsc(null), eiEsc(0)]));"
               % json.dumps(EVIL))
    escaped, empty, zero = _node(program)
    assert not set("<>\"'") & set(escaped) and "&lt;img" in escaped and "&amp;.bmp" in escaped
    assert (empty, zero) == ("", "0")
    for template in re.findall(r"\.innerHTML = `(.*?)`", source, re.S):
        assert not re.findall(r"\$\{(?:file|fileObj\.file)\.name\}|\$\{err\.message\}", template), template


# ───────────── B: trang KEW ─────────────
def test_b_kew_flat_shared_classes():
    assert "<style" not in KEW and "gradient" not in KEW and "style=" not in KEW
    assert not re.findall("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]", KEW + _js("kew_tool"))
    for cls in ("page-head", "page-title", "page-desc", "panel", "dropzone", "bi-file-earmark-zip", "field",
                "input", "checks", "check", "actions", "btn-primary", "btn-ghost", "alert-error",
                "alert-warn", "table-plain", "more"):
        assert re.search(r'class="(?:[^"]*\s)?%s(?:\s[^"]*)?"' % cls, KEW), cls
    assert not re.search(r'class="[^"]*\b(?:btn|active|kew1-(?:box|muted|drop))(?:\s|")', KEW)
    assert any("display: none !important" in b for b in _bodies(".kew1-wrap [hidden]"))


def test_b_no_duplicate_keyboard_or_old_classes():
    src = _js("kew_tool")
    for old in ("'keydown'", "kew1-over", "kew1-muted", "'btn'"):
        assert old not in src, old
    temp = re.search(r"/\* TẠM:.*?/\* hết khối TẠM \*/", CSS, re.S).group(0)
    assert "#workspace-kew" not in temp

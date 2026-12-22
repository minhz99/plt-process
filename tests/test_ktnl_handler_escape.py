"""Nghiệm thu: thoát HTML trong static/js/ktnl_handler.js và requirements-dev.txt."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "static" / "js" / "ktnl_handler.js"
REQ = ROOT / "requirements-dev.txt"
X = '<img src=x onerror=alert(1)>"\'&'

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="không có node")

RUNNER = r"""
const vm = require('vm'), fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const els = {};
function mk() { return { innerHTML: '', _t: '', style: {}, set textContent(v) { this._t = v; }, get textContent() { return this._t; },
  _ih: [], }; }
const doc = { getElementById(id) { if (!els[id]) { const o = mk(); const store = { v: '' };
    Object.defineProperty(o, 'innerHTML', { get() { return store.v; }, set(v) { o._ih.push(String(v)); store.v = String(v); } });
    els[id] = o; } return els[id]; }, addEventListener() {} };
const ctx = { document: doc, fetch() {}, console };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(input.js, 'utf8'), ctx);
ctx.__args = input.args;
const out = vm.runInContext(input.expr, ctx);
const p = els['ktnl_progress'];
process.stdout.write(JSON.stringify({ out, tc: p ? p._t : null, ih: p ? p._ih : null }));
"""


def run_js(expr, args=None):
    r = subprocess.run(
        [NODE, "-e", RUNNER],
        input=json.dumps({"js": str(JS), "expr": expr, "args": args}),
        capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def dlnl(**kw):
    d = {
        "company": X, "base_period": X, "baseline_points": 3,
        "periods": [{"label": "2024<b>"}, {"label": X}],
        "fuels": [{"name": X, "unit": X, "totals": {"2024<b>": 1234, X: 5}}],
        "toe": {"2024<b>": 10, X: 20},
        "products": [X], "materials": [X], "sec": [X], "warnings": [X],
    }
    d.update(kw)
    return d


def gp(**kw):
    d = {
        "company": X, "elec_price": 2000, "totals": {"invest": 1, "save_cost": 2},
        "solutions": [{"index": X, "name": X, "group": X, "invest": 1, "save_cost": 2,
                       "payback_months": 3, "location": X, "catalog": {"name": X},
                       "catalog_ok": True}],
        "warnings": [X],
    }
    d.update(kw)
    return d


# ---------- TC1 ----------
@needs_node
def test_tc1_warnblock_escapes():
    o = run_js("ktnlWarnBlock(__args)", [X])["out"]
    assert "<img" not in o and "&lt;img" in o


@needs_node
def test_tc1_warnblock_plain_unchanged():
    o = run_js("ktnlWarnBlock(__args)", ["Thiếu dữ liệu tháng 3"])["out"]
    assert "<li>Thiếu dữ liệu tháng 3</li>" in o


@needs_node
def test_tc1_warnblock_empty():
    assert "Không có cảnh báo nào." in run_js("ktnlWarnBlock(__args)", [])["out"]


# ---------- TC2 / TC8 ----------
@needs_node
def test_tc2_dlnl_escapes_and_lookup_by_raw_label():
    o = run_js("ktnlRenderDlnl(__args)", dlnl())["out"]
    assert "<img" not in o
    assert "1.234" in o
    assert "&lt;b&gt;" in o  # nhãn kỳ 2024<b> được thoát ở header


@needs_node
def test_tc8_dlnl_empty_products_and_unit():
    d = dlnl(products=[], materials=[], sec=[], warnings=[], company="A", base_period="2024",
             periods=[{"label": "2024"}],
             fuels=[{"name": "Điện", "unit": "", "totals": {"2024": 5}}], toe={"2024": 1})
    o = run_js("ktnlRenderDlnl(__args)", d)["out"]
    assert "<b>Sản phẩm:</b> -" in o
    assert "()" not in o and "Điện" in o


# ---------- TC3 / TC7 ----------
def sel(name, **kw):
    """Nạp danh sách giải pháp rồi trả HTML do ktnlRenderSel vẽ."""
    d = gp(solutions=[{"index": 1, "key": "1", "name": name, "group": 2, "invest": 1,
                       "save_cost": 2, "payback_months": 3, **kw}])
    return run_js("ktnlLoadSelection(__args); document.getElementById('ktnl_sel_body').innerHTML",
                  d)["out"]


@needs_node
def test_tc3_gp_escapes_keeps_static_markup():
    o = run_js("ktnlRenderGp(__args)", gp())["out"]
    assert "<img" not in o
    assert "<b>Công ty:</b>" in o
    o = sel(X, narr_options=[{"key": X, "title": X, "words": 1}])
    assert "<img" not in o and "&lt;img" in o
    assert "Đầu tư<br>(tr.VNĐ)" in o


@needs_node
def test_tc7_gp_normal_data_unchanged():
    assert "Công ty ABC" in run_js("ktnlRenderGp(__args)",
                                   gp(company="Công ty ABC", warnings=[]))["out"]
    o = sel("Lắp biến tần")
    for s in ("Lắp biến tần", "Nhóm II"):
        assert s in o


@needs_node
def test_tc7_esc_null_undefined():
    r = run_js("[ktnlEsc(null), ktnlEsc(undefined)]")["out"]
    assert r == ["", ""]


@needs_node
@pytest.mark.parametrize("val", ["", None])
def test_tc7_company_empty_shows_dash(val):
    o = run_js("ktnlRenderGp(__args)", gp(company=val, warnings=[], solutions=[]))["out"]
    assert "<b>Công ty:</b> -" in o


# ---------- TC4 ----------
@needs_node
def test_tc4_say_uses_textcontent():
    r = run_js("ktnlSay(__args, true)", X)
    assert r["tc"] == X
    assert not any("<img" in s for s in r["ih"])


@needs_node
def test_tc4_say_empty():
    r = run_js("ktnlSay('x'); ktnlSay('')")
    assert r["tc"] == ""


# ---------- TC5 ----------
def _unesc(s):
    for a, b in (("&quot;", '"'), ("&#39;", "'"), ("&lt;", "<"), ("&gt;", ">"), ("&amp;", "&")):
        s = s.replace(a, b)
    return s


@needs_node
def test_tc5_jsarg_roundtrip():
    orig = "a'b\"<c>"
    o = run_js("ktnlJsArg(__args)", orig)["out"]
    assert not any(c in o for c in "'\"<>")
    assert json.loads(_unesc(o)) == orig


@needs_node
def test_tc5_jsarg_plain_and_null():
    assert run_js("ktnlJsArg('khi-nen')")["out"] == "&quot;khi-nen&quot;"
    assert run_js("ktnlJsArg(null)")["out"] == "&quot;&quot;"


# ---------- TC6 (tĩnh) ----------
def test_tc6_static_patterns_gone():
    src = JS.read_text(encoding="utf-8")
    for bad in ("'<li>' + w + '</li>'", "el.innerHTML = msg", "\\'' + c.id + '\\'",
                "\\'' + ktnlEsc(e.id) + '\\'", "s.catalog.name +"):
        assert bad not in src, bad
    for m in re.finditer(r"\(d\.company \|\| '-'\)", src):
        assert src[max(0, m.start() - 8):m.start()].endswith("ktnlEsc"), m.start()
    assert src.count(".innerHTML =") <= 10
    assert "ktnlJsArg" in src


# ---------- TC9 (tĩnh) ----------
def _req_names():
    names = set()
    for line in REQ.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        names.add(re.split(r"[\[<>=!~; ]", line, maxsplit=1)[0].lower())
    return names


def test_tc9_requirements_have_needed():
    names = _req_names()
    need = {"flask", "werkzeug", "matplotlib", "lxml", "pypdf", "pdfplumber", "pillow",
            "numpy", "qrcode"}
    assert need <= names, need - names


def test_tc9_requirements_forbid_heavy():
    names = _req_names()
    bad = {"torch", "torchvision", "vietocr", "rapidocr-onnxruntime", "onnxruntime",
           "opencv-python-headless", "pytesseract"}
    assert not (bad & names)

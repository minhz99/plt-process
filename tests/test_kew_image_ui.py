"""Nghiệm thu tĩnh giao diện + JS workspace sửa ảnh KEW (TC15, TC16)."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
JS_PATH = ROOT / "static" / "js" / "image_editor.js"

FIELDS = [
    'V1', 'V2', 'V3', 'A1', 'A2', 'A3', 'P1', 'P2', 'P3', 'Q1', 'Q2', 'Q3',
    'S1', 'S2', 'S3', 'PF1', 'PF2', 'PF3', 'Vdeg1', 'Vdeg2', 'Vdeg3',
    'Adeg1', 'Adeg2', 'Adeg3', 'THDV1', 'THDV2', 'THDV3',
    'THDA1', 'THDA2', 'THDA3', 'P', 'Q', 'S', 'PF', 'freq', 'An', 'V_unb', 'A_unb',
]


@pytest.fixture(scope="module")
def html():
    from app import app
    app.config["TESTING"] = True
    resp = app.test_client().get("/")
    assert resp.status_code == 200
    return resp.get_data(as_text=True)


@pytest.fixture(scope="module")
def param_box(html):
    start = html.index('id="ei-param-box"')
    end = html.index('class="ei-ts-row"', start)
    return html[start:end]


@pytest.fixture(scope="module")
def js():
    return JS_PATH.read_text(encoding="utf-8")


# ── TC15 ──────────────────────────────────────────────────────────────────────
def test_tc15_38_fields_present_once_in_box(html, param_box):
    assert len(FIELDS) == 38 and len(set(FIELDS)) == 38
    for f in FIELDS:
        pat = f'id="ei-{f}"'
        assert html.count(pat) == 1, f
        assert param_box.count(pat) == 1, f


def test_tc15_input_count_in_box(param_box):
    inputs = re.findall(r"<input\b[^>]*>", param_box)
    inputs = [i for i in inputs if not re.search(r'id="ei-ts(-step-(min|max))?"', i)]
    assert len(inputs) == 38


@pytest.mark.parametrize("needle", [
    'id="gen-', 'ei-ts-picker', 'id="ei-ts-dd"', 'id="ei-ts-mo"', 'id="ei-ts-yyyy"',
    'id="ei-ts-hh"', 'id="ei-ts-mi"', 'id="ei-ts-ss"',
])
def test_tc15_removed_elements(html, needle):
    assert needle not in html


@pytest.mark.parametrize("needle", [
    'id="ei-ts"', 'id="ei-ts-step-min"', 'id="ei-ts-step-max"',
    'id="ei-gen-error"', 'id="ei-param-table"',
    'Để trống = giữ nguyên; gõ _ để xoá ký tự (ô trống)',
])
def test_tc15_required_elements(html, needle):
    assert needle in html


def test_tc15_buttons(html):
    assert re.search(r'<button[^>]*onclick="generateAndFillParameters\(\)"[^>]*>\s*Tự tính ô trống\s*</button>', html)
    assert re.search(r'<button[^>]*onclick="fillTimestampNow\(\)"', html)


# ── TC16 ──────────────────────────────────────────────────────────────────────
def test_tc16_js_ids_exist_in_html(html, js):
    ids = set(re.findall(r"""getElementById\(\s*['"](ei-[A-Za-z0-9_\-]+)['"]\s*\)""", js))
    assert ids
    missing = [i for i in ids if f'id="{i}"' not in html]
    assert not missing, missing


@pytest.mark.parametrize("needle", ["fillTimestampFromPicker", "ei-ts-picker", "'__'", "'____'"])
def test_tc16_js_forbidden(js, needle):
    assert needle not in js


def test_tc16_js_no_gen_ids(js):
    # id/tiền tố "gen-" (khung gen-*, gen-error); "ei-gen-error" là id hợp lệ của kế hoạch
    assert not re.search(r"""['"`]gen-""", js)
    assert "ei-gen-error" in js


@pytest.mark.parametrize("needle", ["function parseTimestampInput(", "ei-auto"])
def test_tc16_js_required(js, needle):
    assert needle in js


def _extract_function(src, name):
    i = src.index(f"function {name}(")
    j = src.index("{", i)
    depth, k = 0, j
    while k < len(src):
        if src[k] == "{":
            depth += 1
        elif src[k] == "}":
            depth -= 1
            if depth == 0:
                return src[i:k + 1]
        k += 1
    raise AssertionError("không tìm thấy hết hàm " + name)


def _run_node(js_src, expr):
    code = (
        _extract_function(js_src, "parseTimestampInput") + "\n"
        + _extract_function(js_src, "formatTimestampString") + "\n"
        + f"console.log(JSON.stringify({expr}));"
    )
    r = subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8")
    return r


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="không có node trên PATH")


@needs_node
@pytest.mark.parametrize("raw,expected", [
    ("", dict(dd="", mo="", yyyy="", hh="", mi="", ss="")),
    ("19/05/2026 16:20:53", dict(dd="19", mo="05", yyyy="2026", hh="16", mi="20", ss="53")),
    ("__/05/2026 16:20:53", dict(dd="__", mo="05", yyyy="2026", hh="16", mi="20", ss="53")),
    ("19/05/2026", dict(dd="19", mo="05", yyyy="2026", hh="", mi="", ss="")),
    ("16:20:53", dict(dd="", mo="", yyyy="", hh="16", mi="20", ss="53")),
    ("//2_ 1_:_:5_", dict(dd="", mo="", yyyy="2_", hh="1_", mi="_", ss="5_")),
])
def test_tc16_node_parse_ok(raw, expected, js):
    r = _run_node(js, f"parseTimestampInput({json.dumps(raw)})")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == expected


@needs_node
@pytest.mark.parametrize("raw", ["abc", "19/05/20267 16:20:53", "123/05/2026", "1a/05/2026"])
def test_tc16_node_parse_rejects(raw, js):
    r = _run_node(js, f"parseTimestampInput({json.dumps(raw)})")
    assert r.returncode != 0
    assert "Thời gian phải dạng" in r.stderr


@needs_node
def test_tc16_node_format_no_underscore_padding(js):
    r = _run_node(js, "[formatTimestampString('5','','','','','5'),"
                      "formatTimestampString('_','05','2026','16','20','53'),"
                      "formatTimestampString('','','','','','')]")
    assert r.returncode == 0, r.stderr
    a, b, c = json.loads(r.stdout)
    assert a == "05// ::05"
    assert b == "_/05/2026 16:20:53"
    assert c == "// ::"


# ── Checkbox "Xoá thời gian" ──────────────────────────────────────────────────
def test_clear_tc1_checkbox_html(html):
    ts_start = html.index('class="ei-ts-row"')
    inputs = re.findall(r'<input[^>]*id="ei-ts-clear"[^>]*>', html)
    assert len(inputs) == 1
    tag = inputs[0]
    assert html.index(tag) > ts_start
    assert 'type="checkbox"' in tag
    assert "checked" not in tag
    assert 'onchange="toggleTimestampClear()"' in tag
    assert "Xoá thời gian" in html[ts_start:]
    assert "Xoá thời gian (chèn Wi-Fi/Bluetooth)" in html
    assert re.search(r'<button[^>]*id="ei-ts-now"[^>]*onclick="fillTimestampNow\(\)"'
                     r'|<button[^>]*onclick="fillTimestampNow\(\)"[^>]*id="ei-ts-now"', html)


def test_clear_tc1_checkbox_outside_param_box(param_box):
    assert "ei-ts-clear" not in param_box


def test_clear_tc4_toggle_static(js):
    body = _extract_function(js, "toggleTimestampClear")
    for needle in ["ei-ts-clear", "'ei-ts'", "ei-ts-step-min", "ei-ts-step-max", "ei-ts-now", ".disabled"]:
        assert needle in body, needle


def test_clear_tc5_submit_branch(js):
    body = _extract_function(js, "submitEditImages")
    assert "getElementById('ei-ts-clear')" in body
    assert "applyTimestampServerSide(blob, '', true)" in body
    assert "buildClearedTimestampPlan" not in body
    assert "buildClearedTimestampPlan" not in js
    assert "__/__/____" not in js


def test_clear_label_new_text(html):
    assert "Xoá thời gian (chèn Wi-Fi/Bluetooth)" in html


_APPLY_TS_HARNESS = """
const calls = [];
class FormData { constructor(){ this.entries = []; } append(k, v){ this.entries.push([k, typeof v === 'string' ? v : 'BLOB']); } }
class File {}
async function fetch(url, opts){ calls.push({url, entries: opts.body.entries}); return {ok: true, blob: async () => 'B'}; }
async %s
(async () => {
  const r1 = await applyTimestampServerSide({}, %s, %s);
  const r2 = await applyTimestampServerSide({}, '19/05/2026 16:20:53');
  console.log(JSON.stringify({calls, r1, r2}));
})();
"""


@needs_node
def test_clear_node_apply_timestamp_form(js):
    code = _APPLY_TS_HARNESS % (_extract_function(js, "applyTimestampServerSide"), "''", "true")
    r = subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    c1, c2 = out["calls"]
    assert c1["url"] == "/api/image/apply-timestamp"
    assert c1["entries"] == [["file", "BLOB"], ["clear", "1"]]
    assert not any(k == "timestamp" for k, _ in c1["entries"])
    assert c2["url"] == "/api/image/apply-timestamp"
    assert ["timestamp", "19/05/2026 16:20:53"] in c2["entries"]
    assert not any(k == "clear" for k, _ in c2["entries"])
    assert out["r1"] == "B" and out["r2"] == "B"

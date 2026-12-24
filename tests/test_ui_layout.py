"""Nghiệm thu giao diện: style tab KTNL, sidebar mobile, điều hướng tab ảnh."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CSS_PATH = ROOT / "static" / "css" / "style.css"
SWITCHER = ROOT / "templates" / "components" / "scripts" / "tool_switcher.html"
HANDLER = ROOT / "static" / "js" / "ktnl_handler.js"
ENERGY_TOOLS = {
    "kew": "Xử lý KEW",
    "ktnl": "Dữ liệu năng lượng",
    "ktnl-gp": "Giải pháp TKNL",
    "bao-cao-ktnl": "Báo cáo KTNL",
}
# allowedTools trong bộ chuyển công cụ (không quyết định thứ tự hiển thị)
TOOLS = [*ENERGY_TOOLS, "img", "pdf", "image-tools", "qr", "translate"]
# Thứ tự trên menu: "Sửa ảnh KEW" nằm ngay sau "Xử lý KEW"
MENU_TOOLS = ["kew", "img", "ktnl", "ktnl-gp", "bao-cao-ktnl", "pdf", "image-tools", "qr", "translate"]


def _norm(s):
    return re.sub(r"\s+", " ", s).strip()


def parse_css(text):
    """Trả về list (media, [selectors], body). media = None nếu ở ngoài @media."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    rules, i, n = [], 0, len(text)
    media_depth, media = None, None
    depth, buf = 0, ""
    start = 0
    stack = []
    while i < n:
        c = text[i]
        if c == "{":
            head = _norm(text[start:i])
            if head.startswith("@media"):
                stack.append(("media", head))
                media = head
                start = i + 1
            else:
                j = i + 1
                d = 1
                while j < n and d:
                    if text[j] == "{":
                        d += 1
                    elif text[j] == "}":
                        d -= 1
                    j += 1
                body = text[i + 1:j - 1]
                if head.startswith("@"):
                    rules.append((media, [head], body))
                else:
                    sels = [_norm(s) for s in head.split(",") if s.strip()]
                    rules.append((media, sels, body))
                i = j - 1
                start = j
        elif c == "}":
            if stack:
                stack.pop()
                media = None
            start = i + 1
        i += 1
    return rules


@pytest.fixture(scope="module")
def css_text():
    return CSS_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def rules(css_text):
    return parse_css(css_text)


def decl(body, prop, value=None):
    m = re.search(r"(?:^|[;\s])" + re.escape(prop) + r"\s*:\s*([^;]+)", body)
    if not m:
        return False
    return True if value is None else _norm(m.group(1)).replace("!important", "").strip() == value


def find(rules, sel, media=False):
    """media=False: ngoài @media; True: trong @media 900px."""
    out = []
    for m, sels, body in rules:
        if media is False and m is not None:
            continue
        if media is None and m is None:
            continue
        if media is True and not (m and "max-width: 900px" in m):
            continue
        out.append((sels, body)) if sel in sels else None
    return out


# ---------- TC1: class dùng chung thay cho khối .ktnl-workspace cũ ----------
SHARED = [".page", ".page-head", ".page-title", ".panel", ".panel-title", ".btn-primary", ".btn-ghost",
          ".btn-danger", ".dropzone", ".field", ".field-label", ".input", ".actions", ".grid-2"]


@pytest.mark.parametrize("x", SHARED)
def test_tc1_shared_selectors(rules, x):
    assert find(rules, x), f"Không có rule dùng chung {x}"


# ---------- TC2 ----------
def test_tc2_root_vars(rules):
    for sel in (":root", '[data-bs-theme="light"]'):
        bodies = " ".join(b for _, b in find(rules, sel))
        for var in ("--bg", "--surface", "--surface2", "--text", "--text-muted", "--accent", "--accent-text"):
            assert decl(bodies, var), (sel, var)


# ---------- TC3 ----------
def test_tc3_mobile_layout(rules):
    assert any(decl(b, "grid-template-columns", "minmax(0, 1fr)") for s, b in find(rules, ".grid-2", media=None))
    assert any(decl(b, "display", "block") for _, b in find(rules, ".app-shell", media=True))
    assert any(decl(b, "padding", "14px") for _, b in find(rules, ".panel", media=True))


# ---------- TC4 ----------
def test_tc4_no_workspace_excel(css_text):
    assert "#workspace-excel" not in css_text
    assert "workspace-excel" not in css_text
    assert "excelFadeIn" not in css_text
    assert "--excel-file-area-bg" not in css_text
    assert "--excel-history-head-bg" not in css_text


def test_tc4_panel_values(rules):
    r = find(rules, ".panel")
    assert any(decl(b, "padding", "18px 20px") and decl(b, "border-radius", "10px") for _, b in r)


def test_tc4_button_padding(rules):
    r = find(rules, ".btn-primary")
    assert any(decl(b, "padding", "0 16px") and decl(b, "min-height", "38px") for _, b in r)


# ---------- TC5 ----------
def test_tc5_no_uppercase_label(rules):
    r = find(rules, ".field-label")
    assert r
    for _, b in r:
        assert not decl(b, "text-transform", "uppercase")


# ---------- TC6 ----------
def test_tc6_button_states(rules):
    assert any(decl(b, "text-decoration", "none") for _, b in find(rules, ".btn-primary"))
    disabled = [b for _, sels, b in rules
                if re.search(r"\.btn-ghost\b[^{]*:disabled$", ", ".join(sels))]
    assert disabled and any(decl(b, "cursor", "not-allowed") for b in disabled)


# ---------- TC7 ----------
def test_tc7_sidebar_mobile(rules):
    tabs = [b for _, b in find(rules, ".tool-tabs", media=True)]
    assert any(decl(b, "flex-direction", "row") and decl(b, "overflow-x", "auto") for b in tabs)
    assert any(decl(b, "display", "none") for _, b in find(rules, ".nav-label", media=True))
    assert any(decl(b, "white-space", "nowrap") for _, b in find(rules, ".tool-tab", media=True))
    assert any(decl(b, "position", "sticky") for _, b in find(rules, ".app-sidebar", media=True))


# ---------- TC8 ----------
def test_tc8_desktop_tool_tab(rules):
    r = find(rules, ".tool-tab")
    assert r and any(decl(b, "width", "100%") and decl(b, "text-align", "left") for _, b in r)


# ---------- TC9 ----------
def test_tc9_focus_visible(rules):
    r = find(rules, ".tool-tab:focus-visible")
    assert r and any(decl(b, "outline") for _, b in r)


# ---------- TC10 ----------
def test_tc10_braces(css_text):
    t = re.sub(r"/\*.*?\*/", "", css_text, flags=re.S)
    assert t.count("{") == t.count("}")


# ---------- Flask ----------
@pytest.fixture(scope="module")
def client():
    from app import app
    return app.test_client()


@pytest.fixture(scope="module")
def ktnl_html(client):
    return client.get("/ktnl").get_data(as_text=True)


@pytest.mark.parametrize("path", ["/", "/kew", "/img", "/pdf", "/image-tools", "/compress", "/convert", "/qr", "/ktnl",
                                  "/ktnl/gp", "/pdf-scan", "/office", "/translate", "/word-translate"])
def test_tc11_status_200(client, path):
    assert client.get(path).status_code == 200


@pytest.mark.parametrize("path", ["/excel", "/video", "/chart", "/ocr"])
def test_removed_pages_404(client, path):
    assert client.get(path).status_code == 404


@pytest.mark.parametrize("path", ["/api/excel/apply-updates", "/api/excel/parse-text",
                                  "/api/excel/parse-invoices", "/api/excel/export-electricity-report",
                                  "/api/excel/extract-charts", "/api/video/upload",
                                  "/api/ocr/process", "/api/ocr/download-zip"])
def test_removed_api_404(client, path):
    assert client.post(path).status_code == 404


def test_removed_assets_not_in_home(client):
    html = client.get("/").get_data(as_text=True)
    for x in ("excel_handler.js", "video_ocr.js", "ocr_handler.js", "xlsx.full.min.js",
              "cdn.jsdelivr.net/npm/chart.js"):
        assert x not in html, x
    for x in ("excel", "video", "chart", "ocr"):
        assert f"btn-tool-{x}" not in html, x
        assert f"workspace-{x}" not in html, x
    assert "jszip" in html.lower()


def test_removed_paths_gone():
    for d in ("modules/excel", "modules/video", "modules/ocr"):
        # thư mục có thể còn __pycache__ do chạy import; chỉ cần không còn file nguồn
        assert not list((ROOT / d).glob("*.py")), d
    for p in ("templates/components/workspaces/excel.html", "templates/components/workspaces/chart.html",
              "templates/components/workspaces/video.html", "templates/components/workspaces/ocr.html",
              "static/js/excel_handler.js", "static/js/video_ocr.js", "static/js/ocr_handler.js"):
        assert not (ROOT / p).exists(), p
    for p in ("modules/image/ocr_kew.py", "modules/image/kew6315_layout.py", "docs/excel-readme.md",
              "tests/test_excel_codes.py"):
        assert (ROOT / p).exists(), p


def test_blueprints_registered(client):
    from app import app
    names = set(app.blueprints)
    assert not ({"excel_bp", "video_bp", "ocr_bp", "excel", "video", "ocr"} & names)
    assert len(names) >= 8, names


def test_switcher_validates_saved_tool():
    t = SWITCHER.read_text(encoding="utf-8")
    assert "allowedTools.includes" in t
    assert "'excel'" not in t


def test_tc11_html_structure(client):
    html = client.get("/").get_data(as_text=True)
    toolbar = re.search(r'<div\b[^>]*id="tool-tabs"[^>]*>(.*?)</div>', html, re.S).group(1)
    for x in TOOLS:
        assert toolbar.count(f'id="btn-tool-{x}"') == 1, x
        assert html.count(f'id="workspace-{x}"') == 1, x
    assert "sidebar-tagline" not in html
    assert 'id="theme-toggle"' in html
    assert toolbar.count('role="tab"') == len(TOOLS)
    assert toolbar.count('aria-selected="true"') == 1
    assert '> Xử lý ảnh' in toolbar and '> Sửa ảnh KEW' in toolbar
    assert "btn-tool-energy" not in toolbar
    assert 'aria-selected="true"' in tag_of(toolbar, "btn-tool-ktnl")
    assert html.count('id="kew1-zip-input"') == 1 and "kew-subtab" not in html
    assert "static/css/style.css" in html


# ---------- TC12 ----------
def test_tc12_js_ids_present(ktnl_html):
    js = HANDLER.read_text(encoding="utf-8")
    ids = set(re.findall(r"getElementById\(\s*['\"](ktnl_[A-Za-z0-9_]+)['\"]\s*\)", js))
    for k in ("dlnl", "gp"):
        for s in ("name", "zone", "input"):
            ids.add(f"ktnl_{k}_{s}")
    assert len(ids) > 5
    missing = [i for i in sorted(ids) if f'id="{i}"' not in ktnl_html]
    assert not missing, missing


@pytest.mark.parametrize("fn", ["ktnlPickFile", "ktnlInspect", "ktnlReset", "ktnlGpWorkbook",
                                "ktnlCatalogDebounced",
                                "ktnlGenerate"])
def test_tc12_functions(ktnl_html, fn):
    assert f"function {fn}(" in HANDLER.read_text(encoding="utf-8")
    assert re.search(r'on(?:click|change|input)="[^"]*\b' + fn + r'\(', ktnl_html)


# ---------- TC13 ----------
def tag_of(html, id_):
    m = re.search(r"<(?:input|select|a|div|label|button)\b[^>]*\bid=\"" + re.escape(id_) + r"\"[^>]*>", html)
    assert m, id_
    return m.group(0)


@pytest.mark.parametrize("id_", ["ktnl_with_excel"])
def test_tc13_checked(ktnl_html, id_):
    assert re.search(r"\bchecked\b", tag_of(ktnl_html, id_))


@pytest.mark.parametrize("id_", ["ktnl_update_fields", "ktnl_include_tariff", "ktnl_sec_term",
                                 "ktnl_chapter_material", "ktnl_chapter_energy",
                                 "ktnl_chapter_gp", "ktnl_gp_with_excel"])
def test_tc13_removed_dlnl_options(ktnl_html, id_):
    assert f'id="{id_}"' not in ktnl_html


def test_tc13_select_and_links(ktnl_html):
    for h in ("/api/ktnl/template/dlnl",):
        assert f'href="{h}"' in ktnl_html


# ---------- TC14 ----------
@pytest.mark.parametrize("id_", ["ktnl_dlnl_zone", "ktnl_gp_zone"])
def test_tc14_drop_zone_keyboard(ktnl_html, id_):
    t = tag_of(ktnl_html, id_)
    assert 'tabindex="0"' in t and 'role="button"' in t


# ---------- TC15 ----------
def test_tc15_switcher():
    t = SWITCHER.read_text(encoding="utf-8")
    for s in ("function revealActiveToolTab(", "aria-selected", "plt_active_tool", "history.pushState"):
        assert s in t
    arrays = re.findall(r"const allowedTools = \[(.*?)\]", t)
    assert len(arrays) == 1
    assert re.findall(r"'([\w-]+)'", arrays[0]) == TOOLS


def test_image_subtabs_structure(client):
    html = client.get("/image-tools").get_data(as_text=True)
    tabs = re.search(r'<div class="tool-subtabs"[^>]*data-subtab-tool="image-tools"[^>]*>(.*?)</div>',
                     html, re.S).group(1)
    assert tabs.count('role="tab"') == 2
    assert tabs.count('aria-selected="true"') == 1
    for mode, label, selected, tab_index in (
        ("compress", "Nén ảnh", "true", "0"),
        ("convert", "Chuyển đổi ảnh", "false", "-1"),
    ):
        tab = tag_of(tabs, f"image-tab-{mode}")
        assert f'aria-controls="image-panel-{mode}"' in tab
        assert f'aria-selected="{selected}"' in tab
        assert f'tabindex="{tab_index}"' in tab
        assert f">{label}</button>" in tabs


def test_tool_subtabs_responsive_focus(rules):
    assert any(decl(body, "flex-wrap", "wrap") for _, body in find(rules, ".tool-subtabs"))
    assert any(decl(body, "outline") for _, body in find(rules, ".tool-subtabs .btn:focus-visible"))


def test_energy_sidebar_tabs_control_distinct_workspaces(ktnl_html):
    toolbar = re.search(r'<div\b[^>]*id="tool-tabs"[^>]*>(.*?)</div>', ktnl_html, re.S).group(1)
    assert re.findall(r'</i>\s*([^<]+?)\s*</button>', toolbar)[:5] == [
        "Xử lý KEW", "Sửa ảnh KEW", "Dữ liệu năng lượng", "Giải pháp TKNL", "Báo cáo KTNL"]
    assert 'id="workspace-energy"' not in ktnl_html
    assert 'data-subtab-tool="energy"' not in ktnl_html
    for tool in ENERGY_TOOLS:
        tab_id = f"btn-tool-{tool}"
        panel_id = f"workspace-{tool}"
        tab = tag_of(toolbar, tab_id)
        panel = tag_of(ktnl_html, panel_id)
        selected = "true" if tool == "ktnl" else "false"
        assert 'role="tab"' in tab and f'aria-selected="{selected}"' in tab
        assert f'aria-controls="{panel_id}"' in tab
        assert f"switchTool('{tool}')" in tab
        assert 'role="tabpanel"' in panel and f'aria-labelledby="{tab_id}"' in panel
        assert bool(re.search(r'class="[^"]*\bactive\b', panel)) == (tool == "ktnl")
        if tool != "kew":
            assert "ktnl-workspace" in panel
    ids = re.findall(r'\sid="((?:ktnl|kew)[_-][^"]+)"', ktnl_html)
    assert len(ids) == len(set(ids))


def test_energy_workspace_controls_belong_to_their_tools(ktnl_html):
    controls = {
        "kew": ["kew1-zip-input", "btn-kew1-run"],
        "ktnl": ["ktnl_dlnl_input", "ktnl_inspect_progress", "ktnl_progress", "ktnl_with_excel"],
        "ktnl-gp": ["ktnl_gp_input", "ktnl_gp_inspect_progress", "ktnl_gp_progress"],
    }
    workspaces = re.split(r'<div\s+id="workspace-([^"]+)"', ktnl_html)
    bodies = dict(zip(workspaces[1::2], workspaces[2::2]))
    for tool, ids in controls.items():
        for id_ in ids:
            tag_of(bodies[tool], id_)
    assert "ktnlGenerate('gp')" in bodies["ktnl-gp"]
    assert "ktnlGpWorkbook()" in bodies["ktnl-gp"]


def test_tc19_bundles_single_script():
    b = (ROOT / "templates" / "components" / "scripts" / "tool_bundles.html").read_text(encoding="utf-8")
    assert b.count("js/image_compress.js") == 1


# ---------- TC16 ----------
def test_tc16_404(client):
    assert client.get("/khong-ton-tai").status_code == 404


# ---------- Gỡ 4 chức năng: requirements / README ----------
_GONE_PKGS = ["opencv-python-headless", "pytesseract", "shapely", "pyclipper", "torch", "torchvision",
              "vietocr", "rapidocr-onnxruntime", "onnxruntime", "einops", "lmdb", "pyyaml", "scipy"]


def _names(path):
    out = set()
    for line in (ROOT / path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.add(re.split(r"[\[<>=!~; ]", line, maxsplit=1)[0].lower())
    return out


def test_requirements_removed_pkgs():
    names = _names("requirements.txt")
    assert not (set(_GONE_PKGS) & names)
    assert {"pdfplumber", "numpy", "pillow", "openpyxl", "qrcode", "pillow-heif", "deep-translator",
            "pywin32"} <= names
    assert not ({"opencv-python-headless", "pytesseract"} & _names("requirements-dev.txt"))


def test_readme_no_removed_features():
    t = (ROOT / "README.md").read_text(encoding="utf-8")
    for x in ("/excel", "/chart", "/ocr", "/video", "Tesseract", "vietocr", "torch"):
        assert x not in t, x


# ---------- Công cụ "Xử lý PDF": tab con Tách file in và PDF → Scan ----------
BUNDLES = ROOT / "templates" / "components" / "scripts" / "tool_bundles.html"
SCAN_IDS = ["office-scan-card", "office-scan-input", "office-scan-dropzone", "office-scan-file-list",
            "office-scan-dpi", "office-scan-quality", "office-scan-gray", "office-scan-png",
            "btn-office-pdf-to-scan", "btn-office-download-all-scan", "btn-office-clear-scan",
            "office-status-scan", "office-scan-progress", "office-error-scan"]
SPLIT_IDS = ["pdf-file-input", "pdf-drop-area", "pdf-batch-list"]


def _toolbar(html):
    return re.search(r'<div\b[^>]*id="tool-tabs"[^>]*>(.*?)</div>', html, re.S).group(1)


def test_pdf_sidebar_nine_tools(client):
    html = client.get("/").get_data(as_text=True)
    tb = _toolbar(html)
    assert tb.count('role="tab"') == len(TOOLS) == 9
    assert re.findall(r'id="btn-tool-([\w-]+)"', tb) == MENU_TOOLS
    for gone in ("btn-tool-office", "btn-tool-ktnl-sankey", "workspace-office", "workspace-ktnl-sankey"):
        assert gone not in html, gone
    m = re.search(r'<button\b[^>]*id="btn-tool-pdf"[^>]*>(.*?)</button>', tb, re.S)
    assert _norm(re.sub(r"<[^>]+>", "", m.group(1))) == "Xử lý PDF"
    assert 'aria-controls="workspace-pdf"' in tag_of(tb, "btn-tool-pdf")


@pytest.mark.parametrize("path", ["/pdf", "/pdf-scan", "/office"])
def test_pdf_subtabs_structure(client, path):
    r = client.get(path)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    tablists = re.findall(r'<div class="tool-subtabs"[^>]*data-subtab-tool="pdf"[^>]*>(.*?)</div>', html, re.S)
    assert len(tablists) == 1
    tabs = tablists[0]
    assert tabs.count('role="tab"') == 2
    for sub, label, url, selected, tab_index in (
        ("split", "Tách file in", "/pdf", "true", "0"),
        ("scan", "PDF → Scan", "/pdf-scan", "false", "-1"),
    ):
        tab = tag_of(tabs, f"pdf-tab-{sub}")
        assert f'aria-controls="pdf-panel-{sub}"' in tab
        assert f'data-subtab-url="{url}"' in tab
        assert f'aria-selected="{selected}"' in tab
        assert f'tabindex="{tab_index}"' in tab
        assert f">{label}</button>" in tabs
    split_tag = tag_of(html, "pdf-panel-split")
    scan_tag = tag_of(html, "pdf-panel-scan")
    assert not re.search(r"\shidden\b", split_tag)
    assert re.search(r"\shidden\b", scan_tag) and "style=" not in scan_tag
    for sub, t in (("split", split_tag), ("scan", scan_tag)):
        assert 'role="tabpanel"' in t and f'aria-labelledby="pdf-tab-{sub}"' in t


def _div_block(html, id_):
    """Nội dung thẻ div có id đã cho, tính đúng các div lồng nhau."""
    start = re.search(r'<div\b[^>]*\bid="' + re.escape(id_) + '"', html).start()
    depth = 0
    for m in re.finditer(r"<div\b|</div>", html[start:]):
        depth += -1 if m.group(0) == "</div>" else 1
        if depth == 0:
            return html[start:start + m.end()]
    raise AssertionError(f"div {id_} không đóng")


def test_pdf_controls_in_right_panel(client):
    html = client.get("/").get_data(as_text=True)
    ws = _div_block(html, "workspace-pdf")
    split = _div_block(ws, "pdf-panel-split")
    scan = _div_block(ws, "pdf-panel-scan")
    assert "pdf-panel-scan" not in split
    for i in SCAN_IDS:
        assert html.count(f'id="{i}"') == 1, i
        assert f'id="{i}"' in scan and f'id="{i}"' not in split, i
    for i in SPLIT_IDS:
        assert html.count(f'id="{i}"') == 1, i
        assert f'id="{i}"' in split and f'id="{i}"' not in scan, i


def test_switcher_allowed_tools_unique_and_ordered():
    t = SWITCHER.read_text(encoding="utf-8")
    arrays = re.findall(r"const allowedTools = \[(.*?)\]", t)
    assert len(arrays) == 1
    items = re.findall(r"'([\w-]+)'", arrays[0])
    assert items == TOOLS and len(items) == len(set(items))
    assert "allowedTools.includes" in t


@pytest.mark.skipif(shutil.which("node") is None, reason="không có node")
def test_resolve_route_behaviour():
    t = SWITCHER.read_text(encoding="utf-8")
    consts = re.findall(r"^const (?:allowedTools|toolPaths) = .*$", t, re.M)
    fn = re.search(r"^function resolveToolRoute\(.*?^\}", t, re.S | re.M).group(0)
    paths = ["pdf", "pdf-scan", "office", "office-zip", "ktnl-sankey", "ktnl/sankey", "ktnl",
             "ktnl/gp", "compress", "word-translate", "", "khong-ton-tai"]
    js = "\n".join(consts + [fn, f"console.log(JSON.stringify({json.dumps(paths)}.map(p => resolveToolRoute(p))))"])
    r = subprocess.run([shutil.which("node"), "-e", js], capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    out = dict(zip(paths, json.loads(r.stdout)))
    split = {"tool": "pdf", "subtabId": "pdf-tab-split"}
    scan = {"tool": "pdf", "subtabId": "pdf-tab-scan"}
    assert out["pdf"] == split and out["pdf-scan"] == scan and out["office"] == scan
    for p in ("office-zip", "ktnl-sankey", "ktnl/sankey", "", "khong-ton-tai"):
        assert out[p] is None, p
    assert out["ktnl"] == {"tool": "ktnl"} and out["ktnl/gp"] == {"tool": "ktnl-gp"}
    assert out["compress"] == {"tool": "image-tools", "subtabId": "image-tab-compress"}
    assert out["word-translate"] == {"tool": "translate"}


def test_bundles_order_and_once():
    b = BUNDLES.read_text(encoding="utf-8")
    assert "office_converter" not in b
    for js in ("pdf_scan", "image_editor", "pdf_splitter", "image_compress", "qr_generator",
               "word_translate", "ktnl_handler"):
        assert b.count(f"js/{js}.js") == 1, js
    assert b.index("js/tool_progress.js") < b.index("js/pdf_scan.js")


# ---------- Đổi tên "Sửa ảnh KEW" và vị trí trên menu ----------
def test_sua_anh_kew_ngay_sau_xu_ly_kew(client):
    html = client.get("/").get_data(as_text=True)
    buttons = re.findall(r'<button\b[^>]*id="btn-tool-([\w-]+)"[^>]*>(.*?)</button>', _toolbar(html), re.S)
    labels = [_norm(re.sub(r"<[^>]+>", "", body)) for _, body in buttons]
    at = labels.index("Xử lý KEW")
    assert labels[at + 1] == "Sửa ảnh KEW" and buttons[at + 1][0] == "img"
    assert labels.count("Sửa ảnh KEW") == 1
    assert "Sửa ảnh đo" not in html


def test_khong_con_ten_sua_anh_do():
    files = [ROOT / "README.md", ROOT / "app.py"]
    for folder, patterns in (("templates", ("*.html",)), ("static/js", ("*.js",)),
                             ("modules", ("*.py",)), ("docs", ("*.md",))):
        for pattern in patterns:
            files += (ROOT / folder).rglob(pattern)
    left = [str(p) for p in files if "Sửa ảnh đo" in p.read_text(encoding="utf-8")]
    assert not left, left

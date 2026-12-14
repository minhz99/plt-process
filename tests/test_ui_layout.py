"""Nghiệm thu giao diện: style tab KTNL, sidebar mobile, điều hướng tab ảnh."""
import re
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
    "ktnl-sankey": "Sơ đồ Sankey",
}
TOOLS = [*ENERGY_TOOLS, "img", "pdf", "image-tools", "qr", "translate", "office"]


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
        if media is True and not (m and "max-width: 900px" in m):
            continue
        out.append((sels, body)) if sel in sels else None
    return out


# ---------- TC1 ----------
SHARED = [".main-wrapper", ".card", ".excel-hero", ".excel-hero-sub", ".excel-heading",
          ".excel-step-title", ".form-row", ".form-col", "button", "button:hover",
          ".btn-outline", ".btn-small", 'input[type="number"]', 'input[type="file"]']


@pytest.mark.parametrize("x", SHARED)
def test_tc1_shared_selectors(rules, x):
    ok = any(m is None and f".ktnl-workspace {x}" in s for m, s, _ in rules)
    assert ok, f"Không có rule .ktnl-workspace cho {x}"


# ---------- TC2 ----------
def test_tc2_root_vars(rules):
    ok = any(m is None and ".ktnl-workspace" in s and "--excel-primary" in b
             for m, s, b in rules)
    assert ok


# ---------- TC3 ----------
def test_tc3_mobile_ktnl(rules):
    fr = find(rules, ".ktnl-workspace .form-row", media=True)
    assert fr and any(decl(b, "flex-direction", "column") for _, b in fr)
    assert find(rules, ".ktnl-workspace .card", media=True)


# ---------- TC4 ----------
def test_tc4_no_workspace_excel(css_text):
    assert "#workspace-excel" not in css_text
    assert "workspace-excel" not in css_text
    assert "excelFadeIn" not in css_text
    assert "--excel-file-area-bg" not in css_text
    assert "--excel-history-head-bg" not in css_text


def test_tc4_ktnl_card_values(rules):
    r = find(rules, ".ktnl-workspace .card")
    assert r
    assert any(decl(b, "padding", "1.5rem") and decl(b, "border-radius", "16px") for _, b in r)


def test_tc4_ktnl_button_padding(rules):
    r = find(rules, ".ktnl-workspace button")
    assert r and any(decl(b, "padding", "10px 22px") for _, b in r)


def test_tc4_card_secondary_var_kept(css_text):
    assert css_text.count("--excel-card-secondary") >= 2


# ---------- TC5 ----------
def test_tc5_no_uppercase_ktnl_label(rules):
    for m, s, b in rules:
        if ".ktnl-workspace label" in s:
            assert not decl(b, "text-transform", "uppercase")


# ---------- TC6 ----------
def test_tc6_ktnl_block(rules):
    a = find(rules, ".ktnl-workspace a.btn-small")
    assert any(decl(b, "text-decoration", "none") for _, b in a)
    assert find(rules, ".ktnl-workspace button:disabled")
    assert any(any(".ktnl-inline-row" in x for x in s) for _, s, _ in rules)
    assert find(rules, ".ktnl-workspace .form-col > label")


# ---------- TC7 ----------
def test_tc7_sidebar_mobile(rules):
    tabs = [b for m, s, b in rules if m and "max-width: 900px" in m and any("tool-tabs" in x for x in s)]
    assert any(decl(b, "flex-direction", "row") and decl(b, "overflow-x", "auto") for b in tabs)
    tag = [b for m, s, b in rules if m and "max-width: 900px" in m and any("sidebar-tagline" in x for x in s)]
    assert any(decl(b, "display", "none") for b in tag)
    tt = [b for m, s, b in rules if m and "max-width: 900px" in m and any(x.endswith(".tool-tab") for x in s)]
    assert any(decl(b, "white-space", "nowrap") for b in tt)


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
                                  "/ktnl/gp", "/ktnl/sankey", "/office", "/office-zip", "/translate", "/word-translate"])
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
    assert "sidebar-tagline" in html
    assert "sidebar-theme" in html
    assert toolbar.count('role="tab"') == len(TOOLS)
    assert toolbar.count('aria-selected="true"') == 1
    assert '> Xử lý ảnh' in toolbar and '> Sửa ảnh đo' in toolbar
    assert "btn-tool-energy" not in toolbar
    assert 'aria-selected="true"' in tag_of(toolbar, "btn-tool-ktnl")
    assert 'id="kew-subtab-field-btn"' in html and 'id="kew-subtab-word-btn"' in html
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


@pytest.mark.parametrize("fn", ["ktnlPickFile", "ktnlInspect", "ktnlReset", "ktnlSelAll", "ktnlSelGroup",
                                "ktnlSelRestoreOrder", "ktnlCatalogDebounced", "ktnlCatalogSearch",
                                "ktnlGenerate", "ktnlSankey"])
def test_tc12_functions(ktnl_html, fn):
    assert f"function {fn}(" in HANDLER.read_text(encoding="utf-8")
    assert re.search(r'on(?:click|change|input)="[^"]*\b' + fn + r'\(', ktnl_html)


# ---------- TC13 ----------
def tag_of(html, id_):
    m = re.search(r"<(?:input|select|a|div|label|button)\b[^>]*\bid=\"" + re.escape(id_) + r"\"[^>]*>", html)
    assert m, id_
    return m.group(0)


@pytest.mark.parametrize("id_,val,mn,mx", [
    ("ktnl_chapter_material", "3", "1", "20"), ("ktnl_chapter_energy", "5", "1", "20"),
    ("ktnl_chapter_gp", "7", "1", "20"), ("ktnl_photo_slots", "0", "0", "20")])
def test_tc13_numeric_defaults(ktnl_html, id_, val, mn, mx):
    t = tag_of(ktnl_html, id_)
    assert f'value="{val}"' in t and f'min="{mn}"' in t and f'max="{mx}"' in t


@pytest.mark.parametrize("id_", ["ktnl_include_summary", "ktnl_include_tariff", "ktnl_with_excel",
                                 "ktnl_use_library_text", "ktnl_highlight_library", "ktnl_sankey_legend",
                                 "ktnl_gp_with_excel"])
def test_tc13_checked(ktnl_html, id_):
    assert re.search(r"\bchecked\b", tag_of(ktnl_html, id_))


@pytest.mark.parametrize("id_", ["ktnl_update_fields", "ktnl_gp_update_fields"])
def test_tc13_update_fields_unchecked(ktnl_html, id_):
    assert not re.search(r"\bchecked\b", tag_of(ktnl_html, id_))


def test_tc13_select_and_links(ktnl_html):
    m = re.search(r'<select\b[^>]*id="ktnl_sec_term"[^>]*>(.*?)</select>', ktnl_html, re.S)
    assert m
    opts = re.findall(r"<option\b[^>]*>", m.group(1))
    assert len(opts) == 2
    sel = [o for o in opts if "selected" in o]
    assert len(sel) == 1 and 'value="muc_su_dung"' in sel[0]
    for h in ("/api/ktnl/template/dlnl", "/api/ktnl/template/gp", "/api/ktnl/sankey-template"):
        assert f'href="{h}"' in ktnl_html


# ---------- TC14 ----------
@pytest.mark.parametrize("id_", ["ktnl_dlnl_zone", "ktnl_gp_zone"])
def test_tc14_drop_zone_keyboard(ktnl_html, id_):
    t = tag_of(ktnl_html, id_)
    assert 'tabindex="0"' in t and 'role="button"' in t


@pytest.mark.parametrize("id_", ["ktnl_chapter_material", "ktnl_chapter_energy", "ktnl_chapter_gp",
                                 "ktnl_photo_slots", "ktnl_slots_input"])
def test_tc14_no_inline_style(ktnl_html, id_):
    assert "style=" not in tag_of(ktnl_html, id_)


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
    assert re.findall(r'</i>\s*([^<]+?)\s*</button>', toolbar)[:4] == list(ENERGY_TOOLS.values())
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
        "kew": ["kew-field-zip-input", "kew-word-zip-input"],
        "ktnl": ["ktnl_dlnl_input", "ktnl_inspect_progress", "ktnl_progress", "ktnl_chapter_energy"],
        "ktnl-gp": ["ktnl_gp_input", "ktnl_gp_inspect_progress", "ktnl_gp_progress",
                    "ktnl_chapter_gp", "ktnl_gp_with_excel"],
        "ktnl-sankey": ["ktnl_sankey_legend"],
    }
    workspaces = re.split(r'<div\s+id="workspace-([^"]+)"', ktnl_html)
    bodies = dict(zip(workspaces[1::2], workspaces[2::2]))
    for tool, ids in controls.items():
        for id_ in ids:
            tag_of(bodies[tool], id_)
    assert "ktnlGenerate('all')" in bodies["ktnl-gp"]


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


# ---------- Nghiệm thu tab Office (TC1-TC9) ----------
BUNDLES = ROOT / "templates" / "components" / "scripts" / "tool_bundles.html"


def _toolbar(html):
    return re.search(r'<div\b[^>]*id="tool-tabs"[^>]*>(.*?)</div>', html, re.S).group(1)


def test_office_tc1_home_has_single_tab_and_workspace(client):
    html = client.get("/").get_data(as_text=True)
    assert html.count('id="workspace-office"') == 1
    assert html.count('id="btn-tool-office"') == 1
    tb = _toolbar(html)
    assert 'id="btn-tool-office"' in tb
    assert tb.count('role="tab"') == len(TOOLS) == 10
    assert tb.count('aria-selected="true"') == 1
    assert 'aria-selected="true"' in tag_of(tb, "btn-tool-ktnl")


def test_office_tc2_button_attributes(client):
    tb = _toolbar(client.get("/").get_data(as_text=True))
    tab = tag_of(tb, "btn-tool-office")
    for s in ('class="tool-tab"', 'type="button"', 'role="tab"', 'aria-selected="false"',
              'aria-controls="workspace-office"', "onclick=\"switchTool('office')\""):
        assert s in tab, s
    m = re.search(r'<button\b[^>]*id="btn-tool-office"[^>]*>(.*?)</button>', tb, re.S)
    assert m and '<i class="bi bi-files"></i>' in m.group(1)
    assert _norm(re.sub(r"<[^>]+>", "", m.group(1))) == "Office"
    assert tb.index('id="btn-tool-translate"') < tb.index('id="btn-tool-office"')


def test_office_tc3_switcher_allowed_tools_unique_and_ordered():
    t = SWITCHER.read_text(encoding="utf-8")
    arrays = re.findall(r"const allowedTools = \[(.*?)\]", t)
    assert len(arrays) == 1
    items = re.findall(r"'([\w-]+)'", arrays[0])
    assert items == TOOLS and items[-1] == "office"


def test_office_tc4_resolve_route():
    t = SWITCHER.read_text(encoding="utf-8")
    m = re.search(r"function resolveToolRoute\(.*?\n\}", t, re.S)
    body = m.group(0) if m else t
    assert re.search(r"path === 'office-zip'\s*\)\s*\{\s*return \{ tool: 'office' \};", body)
    assert re.search(r"path === 'word-translate'\s*\)\s*\{\s*return \{ tool: 'translate' \};", body)
    for blk in re.findall(r"if \(([^)]*)\)\s*\{\s*return \{ tool: 'translate' \}", body):
        assert "'office'" not in blk and "'office-zip'" not in blk, blk
    assert "path === 'office' ||" not in body and "|| path === 'office'" not in body


def test_office_tc5_bundles_order_and_once():
    b = BUNDLES.read_text(encoding="utf-8")
    assert b.count("js/office_converter.js") == 1
    assert b.index("js/office_converter.js") < b.index("js/word_translate.js")
    for js in ("image_editor", "pdf_splitter", "image_compress", "qr_generator", "word_translate", "ktnl_handler"):
        assert b.count(f"js/{js}.js") == 1, js


@pytest.mark.parametrize("path", ["/office", "/office-zip"])
def test_office_tc6_route_html(client, path):
    r = client.get(path)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    for s in ("office_converter.js", 'id="office-pdf-input"', 'id="btn-office-docx-to-pdf"',
              'id="office-scan-card"', 'id="btn-office-pdf-to-scan"', "Word ➔ PDF", "PDF ➔ Scan"):
        assert s in html, s


def test_office_tc7_unique_ids_and_other_tabs(client):
    html = client.get("/").get_data(as_text=True)
    ids = re.findall(r'\sid="((?:btn-)?office-[^"]*)"', html)
    assert ids and len(ids) == len(set(ids))
    for i in ("workspace-translate", "workspace-image-tools", "image-panel-compress", "image-panel-convert"):
        assert html.count(f'id="{i}"') == 1, i


def test_office_tc8_no_toplevel_redeclare():
    js_dir = ROOT / "static" / "js"
    pat = re.compile(r"^(?:const|let)\s+(\w+)", re.M)
    mine = set(pat.findall((js_dir / "office_converter.js").read_text(encoding="utf-8")))
    assert mine
    b = BUNDLES.read_text(encoding="utf-8")
    others = set(re.findall(r"filename='js/([\w.\-]+\.js)'", b)) - {"office_converter.js"}
    assert others
    for f in others:
        p = js_dir / f
        if p.exists():
            clash = mine & set(pat.findall(p.read_text(encoding="utf-8")))
            assert not clash, (f, clash)


def test_office_tc9_rejects_unknown_and_no_dupes(client):
    assert client.get("/khong-ton-tai").status_code == 404
    t = SWITCHER.read_text(encoding="utf-8")
    assert "allowedTools.includes" in t and "'excel'" not in t
    items = re.findall(r"'([\w-]+)'", re.findall(r"const allowedTools = \[(.*?)\]", t)[0])
    assert len(items) == len(set(items))

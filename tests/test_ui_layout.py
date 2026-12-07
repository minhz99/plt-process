"""Nghiệm thu giao diện: style tab KTNL, sidebar mobile, focus bàn phím."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CSS_PATH = ROOT / "static" / "css" / "style.css"
KTNL_HTML = ROOT / "templates" / "components" / "workspaces" / "ktnl.html"
SWITCHER = ROOT / "templates" / "components" / "scripts" / "tool_switcher.html"
HANDLER = ROOT / "static" / "js" / "ktnl_handler.js"
TOOLS = ["kew", "img", "excel", "pdf", "video", "chart", "ocr", "compress", "convert", "qr", "translate", "ktnl"]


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
    ok = any(m is None and f"#workspace-excel {x}" in s and f"#workspace-ktnl {x}" in s
             for m, s, _ in rules)
    assert ok, f"Không có rule chung excel+ktnl cho {x}"


# ---------- TC2 ----------
def test_tc2_root_vars(rules):
    ok = any(m is None and "#workspace-excel" in s and "#workspace-ktnl" in s and "--excel-primary" in b
             for m, s, b in rules)
    assert ok


# ---------- TC3 ----------
def test_tc3_mobile_ktnl(rules):
    fr = find(rules, "#workspace-ktnl .form-row", media=True)
    assert fr and any(decl(b, "flex-direction", "column") for _, b in fr)
    assert find(rules, "#workspace-ktnl .card", media=True)


# ---------- TC4 ----------
@pytest.mark.parametrize("sel", ["#workspace-excel label", "#workspace-excel .tab-btn.active",
                                 "#workspace-excel #message", "#workspace-excel .history-table th",
                                 "#workspace-excel .file-area"])
def test_tc4_excel_selectors_exist(rules, sel):
    assert any(sel in s for _, s, _ in rules)


def test_tc4_excel_card_values(rules):
    r = find(rules, "#workspace-excel .card")
    assert r
    assert any(decl(b, "padding", "1.5rem") and decl(b, "border-radius", "16px") for _, b in r)


def test_tc4_excel_button_padding(rules):
    r = find(rules, "#workspace-excel button")
    assert r and any(decl(b, "padding", "10px 22px") for _, b in r)


# ---------- TC5 (từ chối) ----------
def test_tc5_label_not_shared(rules):
    r = [s for m, s, _ in rules if "#workspace-excel label" in s]
    assert r
    assert all("#workspace-ktnl label" not in s for s in r)


def test_tc5_no_uppercase_ktnl_label(rules):
    for m, s, b in rules:
        if "#workspace-ktnl label" in s:
            assert not decl(b, "text-transform", "uppercase")


# ---------- TC6 ----------
def test_tc6_ktnl_block(rules):
    a = find(rules, "#workspace-ktnl a.btn-small")
    assert any(decl(b, "text-decoration", "none") for _, b in a)
    assert find(rules, "#workspace-ktnl button:disabled")
    assert any(any(".ktnl-inline-row" in x for x in s) for _, s, _ in rules)
    assert find(rules, "#workspace-ktnl .form-col > label")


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


@pytest.mark.parametrize("path", ["/", "/ktnl", "/excel"])
def test_tc11_status_200(client, path):
    assert client.get(path).status_code == 200


def test_tc11_html_structure(client):
    html = client.get("/").get_data(as_text=True)
    for x in TOOLS:
        assert f'id="btn-tool-{x}"' in html, x
        assert f'id="workspace-{x}"' in html, x
    assert "sidebar-tagline" in html
    assert "sidebar-theme" in html
    assert html.count('role="tab"') == 12
    assert html.count('aria-selected="true"') == 1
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
def test_tc12_functions(fn):
    assert f"function {fn}(" in HANDLER.read_text(encoding="utf-8")
    assert fn in KTNL_HTML.read_text(encoding="utf-8")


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
                                 "ktnl_use_library_text", "ktnl_highlight_library", "ktnl_sankey_legend"])
def test_tc13_checked(ktnl_html, id_):
    assert re.search(r"\bchecked\b", tag_of(ktnl_html, id_))


def test_tc13_update_fields_unchecked(ktnl_html):
    assert not re.search(r"\bchecked\b", tag_of(ktnl_html, "ktnl_update_fields"))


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
    assert len(arrays) >= 3
    for a in arrays:
        assert re.findall(r"'(\w+)'", a) == TOOLS


def test_tc19_bundles_single_script():
    b = (ROOT / "templates" / "components" / "scripts" / "tool_bundles.html").read_text(encoding="utf-8")
    assert b.count("js/image_compress.js") == 1


# ---------- TC16 ----------
def test_tc16_404(client):
    assert client.get("/khong-ton-tai").status_code == 404

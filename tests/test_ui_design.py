"""Nghiệm thu giao diện dùng chung: tài nguyên nội bộ, token, class, khởi động theme/tab."""
from __future__ import annotations

import colorsys
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "templates"
STATIC = ROOT / "static"
CSS = (STATIC / "css" / "style.css").read_text(encoding="utf-8")
SWITCHER = (TEMPLATES / "components" / "scripts" / "tool_switcher.html").read_text(encoding="utf-8")
TOOLS = ["kew", "img", "ktnl", "ktnl-gp", "bao-cao-ktnl", "pdf", "image-tools", "qr", "translate"]
SCOPE_HTML = ["dashboard.html", "components/layout/sidebar.html", "components/scripts/tool_switcher.html"] + [
    f"components/workspaces/{n}.html"
    for n in ("ktnl", "baocao_ktnl", "image", "image_tools", "_image_tool", "pdf", "pdf_scan", "qr", "translate")
] + ["components/archive_format.html"]
SCOPE_JS = ["ktnl_handler", "baocao_ktnl", "baocao_ktnl_ho_so", "baocao_ktnl_noi_dung", "image_editor", "image_compress", "pdf_splitter", "pdf_scan", "qr_generator",
            "tool_progress", "word_translate", "archive_format"]
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u23E9-\u23FF\uFE0F]")


def read(rel):
    return (TEMPLATES / rel).read_text(encoding="utf-8")


def js(name):
    return (STATIC / "js" / f"{name}.js").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def client():
    from app import app
    return app.test_client()


@pytest.fixture(scope="module")
def home(client):
    return client.get("/").get_data(as_text=True)


# ---------- TC1: không phụ thuộc mạng ----------
def test_tc1_no_external_link_or_script(home):
    tags = re.findall(r"<(?:link|script)\b[^>]*>", home)
    assert tags
    assert not [t for t in tags if re.search(r"""(?:src|href)\s*=\s*["'](?:https?:)?//""", t)]
    assert "bootstrap.bundle" not in home
    for name in SCOPE_JS:
        assert "bootstrap." not in js(name), name


def test_tc1_referenced_assets_200(client, home):
    urls = [u for t in re.findall(r"<(?:link|script)\b[^>]*>", home)
            for u in re.findall(r"""(?:src|href)="([^"]+)\"""", t)]
    assert any("vendor/inter.css" in u for u in urls)
    for url in urls:
        r = client.get(url)
        assert r.status_code == 200, url
        if url.split("?")[0].endswith(".css"):
            base = url.split("?")[0].rsplit("/", 1)[0]
            for ref in re.findall(r"""url\(\s*["']?([^"')]+)""", r.get_data(as_text=True)):
                if ref.startswith("data:"):
                    continue
                assert not re.match(r"(https?:)?//", ref), ref
                assert client.get(f"{base}/{ref.split('?')[0].split('#')[0]}").status_code == 200, ref
    assert len(list((STATIC / "vendor" / "fonts").glob("inter-*.woff2"))) == 12


def test_tc1_vendor_readme():
    t = (STATIC / "vendor" / "README.md").read_text(encoding="utf-8")
    for row in (r"Bootstrap \| 5\.3\.2 \| MIT", r"Bootstrap Icons \| 1\.11\.1 \| MIT", r"JSZip \| 3\.10\.1 \| MIT",
                r"Inter \|[^|]+\| SIL OFL"):
        assert re.search(row, t), row


# ---------- TC2, TC3: không gradient, emoji, style nội tuyến ----------
@pytest.mark.parametrize("rel", SCOPE_HTML)
def test_tc2_template_flat_no_emoji(rel):
    t = read(rel)
    assert "linear-gradient" not in t
    assert not EMOJI.findall(t)


@pytest.mark.parametrize("name", SCOPE_JS)
def test_tc2_js_no_emoji(name):
    assert not EMOJI.findall(js(name))


def test_tc2_css_no_temp_block_no_gradient():
    assert "TẠM" not in CSS
    assert "linear-gradient" not in CSS


@pytest.mark.parametrize("rel", SCOPE_HTML)
def test_tc3_inline_style_only_display_or_swatch(rel):
    for value in re.findall(r'\sstyle="([^"]*)"', read(rel)):
        assert re.fullmatch(r"\s*display\s*:\s*none\s*;?\s*", value) \
            or re.fullmatch(r"\s*--c1:#[0-9a-fA-F]{6};\s*--c2:#[0-9a-fA-F]{6};?\s*", value), value


# ---------- TC4: tương phản ----------
def tokens(theme):
    body = re.search(r'^(?::root, )?\[data-bs-theme="%s"\] \{(.*?)\}' % theme, CSS, re.S | re.M).group(1)
    return dict(re.findall(r"(--[\w-]+)\s*:\s*(#[0-9a-fA-F]{6})\s*;", body))


def luminance(color):
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_tc4_contrast(theme):
    v = tokens(theme)
    pairs = [(v[f], v[b]) for f in ("--text", "--text-muted", "--accent-text")
             for b in ("--bg", "--surface", "--surface2")]
    pairs += [("#ffffff", v["--accent"]), ("#ffffff", v["--accent-hover"])]
    bad = [(f, b, round(contrast(f, b), 2)) for f, b in pairs if contrast(f, b) < 4.5]
    assert not bad


# ---------- Theme xanh dương: giá trị token và sắc màu ----------
BLUE_NAMES = ("--bg", "--surface", "--surface2", "--border", "--grid", "--text", "--text-muted",
              "--accent", "--accent-hover", "--accent-text", "--accent-soft")
STATE_NAMES = ("--accent3", "--danger", "--state-success-text", "--state-error-text",
               "--state-warning-text", "--ok-soft", "--err-soft", "--warn-soft")
THEME_VALUES = {
    "dark": (
        ("#0e1218", "#151b23", "#1d2530", "#2a3441", "#2a3441", "#e8edf4", "#98a5b5",
         "#2563eb", "#1f55cc", "#7db4ff", "rgba(96, 156, 255, .14)"),
        ("#34b37a", "#ef6461", "#7ddba8", "#f7a09e", "#f0c674",
         "rgba(52, 179, 122, .12)", "rgba(239, 100, 97, .12)", "rgba(224, 160, 58, .12)")),
    "light": (
        ("#f4f6f9", "#ffffff", "#edf1f6", "#d6dee8", "#d6dee8", "#131c28", "#536274",
         "#1d5fd1", "#184fb0", "#1d5fd1", "rgba(29, 95, 209, .10)"),
        ("#15803d", "#c62828", "#166534", "#a11f1f", "#7a4308",
         "rgba(21, 128, 61, .08)", "rgba(198, 40, 40, .07)", "rgba(168, 90, 10, .08)")),
}


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_theme_token_values(theme):
    body = re.search(r'^(?::root, )?\[data-bs-theme="%s"\] \{(.*?)\}' % theme, CSS, re.S | re.M).group(1)
    declared = dict(re.findall(r"(--[\w-]+)\s*:\s*([^;]+?)\s*;", body))
    blue, state = THEME_VALUES[theme]
    assert declared == {**dict(zip(BLUE_NAMES, blue)), **dict(zip(STATE_NAMES, state))}


def is_blue(color):
    r, g, b = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return 205 <= colorsys.rgb_to_hls(r, g, b)[0] * 360 <= 230


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("name", ["--accent", "--accent-text"])
def test_accent_hue_is_blue(theme, name):
    assert is_blue(tokens(theme)[name])


@pytest.mark.parametrize("color", ["#11827a", "#5fd3c6", "#0f766e"])
def test_accent_hue_rejects_old_teal(color):
    assert not is_blue(color)


# ---------- TC5: thanh công cụ ----------
def test_tc5_sidebar(home):
    bar = re.search(r'<div\b[^>]*id="tool-tabs"[^>]*>(.*?)</div>', home, re.S).group(1)
    assert "<div" not in bar
    assert re.findall(r'id="btn-tool-([\w-]+)"', bar) == TOOLS
    assert bar.count('role="tab"') == 9 and bar.count('aria-selected="true"') == 1
    labels = re.findall(r'<span class="nav-label"([^>]*)>([^<]+)</span>', bar)
    assert [text for _, text in labels] == ["Báo cáo", "Tiện ích"]
    assert all('role="presentation"' in attrs and 'role="tab"' not in attrs for attrs, _ in labels)
    assert bar.index("Báo cáo") < bar.index("btn-tool-kew") < bar.index("Tiện ích") < bar.index("btn-tool-pdf")
    for tool in TOOLS:
        assert f'aria-controls="workspace-{tool}"' in bar


# ---------- TC6: script <head> khớp resolveToolRoute ----------
ROUTES = ["", "kew", "ktnl", "ktnl/gp", "ktnl-gp", "img", "pdf", "pdf-scan", "office", "image-tools",
          "compress", "convert", "qr", "translate", "word-translate", "khong-ton-tai"]
SAVED = [None, "office", "qr", "ktnl-gp", "gia-tri-la", "ktnl-sankey", ""]


@pytest.mark.skipif(shutil.which("node") is None, reason="không có node")
def test_tc6_head_script_matches_router(home):
    head = re.search(r"<head>.*?<script>(.*?)</script>", home, re.S).group(1)
    assert home.index("data-tool") < home.index("vendor/inter.css")
    consts = "\n".join(re.findall(r"^const (?:allowedTools|toolPaths) = .*$", SWITCHER, re.M))
    router = re.search(r"^function resolveToolRoute\(.*?^\}", SWITCHER, re.S | re.M).group(0)
    program = consts + "\n" + router + """
const head = %s;
function boot(path, store, broken) {
  const attrs = {};
  const document = { documentElement: { setAttribute: (k, v) => { attrs[k] = v; } } };
  const localStorage = { getItem: k => { if (broken) throw new Error('blocked'); return store[k] ?? null; } };
  new Function('document', 'localStorage', 'location', head)(document, localStorage, { pathname: '/' + path });
  return attrs;
}
const out = [];
for (const path of %s) for (const saved of %s) {
  const store = saved === null ? {} : { plt_active_tool: saved };
  const want = (resolveToolRoute(path) || resolveToolRoute(saved) || { tool: 'ktnl' }).tool;
  out.push([path, saved, boot(path, store)['data-tool'], want]);
}
console.log(JSON.stringify({ out,
  broken: boot('', {}, true), brokenQr: boot('qr', {}, true),
  dark: boot('', {})['data-bs-theme'], light: boot('', { plt_theme: 'light' })['data-bs-theme'],
  odd: boot('', { plt_theme: 'xanh' })['data-bs-theme'] }));
""" % (json.dumps(head), json.dumps(ROUTES), json.dumps(SAVED))
    r = subprocess.run([shutil.which("node"), "-e", program], capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert not [row for row in got["out"] if row[2] != row[3]]
    assert got["broken"] == {"data-bs-theme": "dark", "data-tool": "ktnl"}
    assert got["brokenQr"]["data-tool"] == "qr"
    assert (got["dark"], got["light"], got["odd"]) == ("dark", "light", "dark")


# ---------- TC7: đúng trang ngay khung đầu, title ----------
def test_tc7_css_shows_one_workspace_per_tool():
    assert re.search(r"html\[data-tool\] \.workspace \{ display: none !important; \}", CSS)
    for tool in TOOLS:
        assert f'html[data-tool="{tool}"] #workspace-{tool}' in CSS


def test_tc7_switcher_sets_tool_and_title():
    body = re.search(r"^function switchTool\(.*?^\}", SWITCHER, re.S | re.M).group(0)
    assert "document.documentElement.dataset.tool = activeTool" in body
    assert "document.title = btn.textContent.trim() + ' · POLYTEE Tools'" in body


# ---------- TC8: dropzone ----------
def test_tc8_every_dropzone_is_keyboard_button(home):
    zones = [t for t in re.findall(r"<div\b[^>]*>", home)
             if re.search(r'\sclass="(?:[^"]*\s)?dropzone(?:\s[^"]*)?"', t)]
    assert len(zones) >= 7, zones
    for t in zones:
        assert 'role="button"' in t and 'tabindex="0"' in t, t
        assert "onkeydown" not in t and "ondragleave" not in t, t


def test_tc8_shared_handler_only():
    for s in ("is-dragover", "e.key === 'Enter' || e.key === ' '", "'dragleave'", "'drop'"):
        assert s in SWITCHER, s
    for name in SCOPE_JS:
        assert "borderColor" not in js(name), name
    assert "'keydown'" not in js("image_compress")
    assert "onkeydown" not in read("components/workspaces/ktnl.html")


# ---------- TC9: 360/390px (đo thật bằng trình duyệt; ở đây giữ các rule nền) ----------
def test_tc9_narrow_screen_rules():
    mobile = CSS[CSS.index("@media (max-width: 900px)"):]
    for s in (".app-shell { display: block; height: auto;", "position: sticky;", "overflow-x: auto;",
              ".cat-cols, .qr-layout { grid-template-columns: minmax(0, 1fr); }"):
        assert s in mobile, s
    assert "@media (max-width: 600px)" in mobile


# ---------- TC10: giữ id và hàm gọi từ template ----------
OLD_IDS = json.loads((ROOT / "tests" / "data" / "ui_ids_truoc_toi_uu.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("rel", sorted(OLD_IDS))
def test_tc10_ids_kept_not_multiplied(rel):
    ids = re.findall(r'(?<![\w-])id="([^"]+)"', read(rel))
    missing = [i for i in OLD_IDS[rel] if i not in ids]
    assert not missing
    assert not [i for i, n in OLD_IDS[rel].items() if ids.count(i) > n]


def test_tc10_inline_handlers_exist(home):
    sources = SWITCHER + "".join(p.read_text(encoding="utf-8") for p in (STATIC / "js").glob("*.js"))
    called = set()
    for value in re.findall(r'\son[a-z]+="([^"]*)"', home):
        called.update(re.findall(r"(?<![.\w])([A-Za-z_]\w*)\s*\(", value))
    called -= {"if", "rgba", "var"}  # hai tên sau là hàm CSS trong chuỗi gán style
    missing = [f for f in sorted(called)
               if not re.search(r"function\s+%s\s*\(|(?:window\.)?\b%s\s*=" % (f, f), sources)]
    assert called and not missing, missing


# ---------- TC11: class chết ----------
DEAD = """logo header-meta meta-chip kew-nav-card kew-tabs-wrap content content-header kpi charts-grid tall
section-header controls-row btn-group events-table thd-bar assess spectrum-selector status-dot status-ok
status-warn status-fail kew-upload-card kew-upload-header kew-upload-note upload-icon upload-text upload-sub
spinner gen-panel btn-gen no-data sidebar-tagline sidebar-theme office-file-row main-wrapper excel-heading
excel-step-title form-row form-col btn-outline btn-small""".split()


def css_rules_only():
    text = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    return re.sub(r"""url\([^)]*\)|"[^"]*"|'[^']*'""", "", text)


def css_classes():
    selectors = re.findall(r"([^{}]+)\{", css_rules_only())
    return {c for s in selectors for c in re.findall(r"\.([A-Za-z_][\w-]*)", s)}


@pytest.mark.parametrize("name", DEAD)
def test_tc11_dead_class_removed(name):
    assert name not in css_classes()


def test_tc11_dead_ids_and_keyframes_removed():
    text = css_rules_only()
    for s in ("#upload-area", "#loading-screen", "#gen-panel", "slideUp", ".btn.active", ".chart-card canvas",
              ".ktnl-workspace"):
        assert s not in text, s
    assert not re.search(r"(?:^|[},])\s*(?:header|nav)\b[^{}]*\{", text)


def test_tc11_every_class_is_used():
    sources = "\n".join(p.read_text(encoding="utf-8")
                        for p in [*TEMPLATES.rglob("*.html"), *(STATIC / "js").glob("*.js")])
    words = set(re.findall(r"[A-Za-z_][\w-]*", sources))
    allowed = {"tab", "is-success", "is-processing", "is-done", "is-error", "is-indeterminate"}
    assert not sorted(css_classes() - words - allowed)


# ---------- TC12: hai trang đã chuyển sang class chung, không còn class/biến cũ ----------
OLD_CLASSES = ["chart-card", "excel-hero", "kew-upload-feedback", "card"]
OLD_VARS = ["--upload-bg", "--upload-card", "--elev-shadow", "--accent2", "--accent4", "--surface3"]


def test_tc12_old_classes_gone():
    used = set()
    for name in ("kew", "translate"):
        for value in re.findall(r'class="([^"{]*)"', read(f"components/workspaces/{name}.html")):
            used.update(value.split())
    assert not used & set(OLD_CLASSES)
    assert not css_classes() & set(OLD_CLASSES)
    assert [s.strip() for s in re.findall(r"#workspace-(?:translate|kew)\b[^{},]*", css_rules_only())] == [
        "#workspace-kew", "#workspace-translate"]


def test_tc12_old_vars_gone_and_every_var_declared():
    sources = [CSS] + [p.read_text(encoding="utf-8")
                       for p in [*TEMPLATES.rglob("*.html"), *(STATIC / "js").glob("*.js")]]
    everything = "\n".join(sources)
    for name in OLD_VARS:
        assert not re.search(re.escape(name) + r"(?![\w-])", everything), name
    declared = set(re.findall(r"(--[\w-]+)\s*:", everything))
    declared |= set(re.findall(r"setProperty\(\s*['\"](--[\w-]+)", everything))
    # chỉ bắt var() không có giá trị dự phòng
    missing = {v for v in re.findall(r"var\(\s*(--[\w-]+)\s*\)", everything) if not v.startswith("--bs-")}
    assert not sorted(missing - declared)

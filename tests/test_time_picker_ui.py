"""Nghiệm thu: icon USB, lịch chọn ngày giờ, bỏ hướng dẫn thừa (không cần trình duyệt)."""
import hashlib
import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
JS_PATH = ROOT / "static" / "js" / "image_editor.js"
ICONS = ROOT / "static" / "time-icons"
USB_SHA256 = "804fc490f9b4e89e76083b09b5dc396cbd6cafdd885b618e657157a4ad5b7842"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="không có node trên PATH")


@pytest.fixture(scope="module")
def html():
    from app import app
    app.config["TESTING"] = True
    resp = app.test_client().get("/")
    assert resp.status_code == 200
    return resp.get_data(as_text=True)


def _flat(text):
    """Bỏ thẻ và gộp khoảng trắng để so nguyên văn câu chữ."""
    return " ".join(re.sub(r"<[^>]*>", " ", text).split())


@pytest.fixture(scope="module")
def text(html):
    return _flat(html)


# ── TC1: icon ────────────────────────────────────────────────────────────────
def test_tc1_usb_icon_is_the_supplied_file():
    data = (ICONS / "usb.png").read_bytes()
    assert hashlib.sha256(data).hexdigest() == USB_SHA256
    with Image.open(ICONS / "usb.png") as ic:
        assert ic.mode == "RGBA" and ic.size == (18, 15)


def test_tc1_old_icon_removed():
    assert not (ICONS / ("wi" "fi.png")).exists()


@pytest.mark.skipif(shutil.which("git") is None or not (ROOT / ".git").exists(),
                    reason="cần git checkout")
def test_tc1_no_leftover_references():
    r = subprocess.run(
        ["git", "grep", "-n", "-I", "-F", "-e", "wi" "fi.png", "-e", "Wi-Fi/" "Bluetooth",
         "--", ".", ":(exclude).bangiao"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 1, r.stdout + r.stderr   # 1 = không tìm thấy


# ── TC3: HTML của hai nút lịch ───────────────────────────────────────────────
class _Tags(HTMLParser):
    VOID = {"input", "br", "img", "meta", "link", "hr", "source"}

    def __init__(self):
        super().__init__()
        self.stack, self.by_id, self.order = [], {}, []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            self.by_id[a["id"]] = (tag, a, list(self.stack))
            self.order.append(a["id"])
        if tag not in self.VOID:
            self.stack.append((tag, a.get("id"), a.get("class") or ""))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return


@pytest.fixture(scope="module")
def tags(html):
    p = _Tags()
    p.feed(html)
    return p


@pytest.mark.parametrize("prefix,kind", [("ei-ts", "ts"), ("ei-docx-set", "docx")])
def test_tc3_calendar_markup(html, tags, prefix, kind):
    for suffix in ("-cal", "-dt"):
        assert html.count(f'id="{prefix}{suffix}"') == 1
    btag, btn, bparents = tags.by_id[prefix + "-cal"]
    assert btag == "button" and btn["type"] == "button"
    assert btn["aria-label"] == "Chọn ngày giờ"
    assert btn["onclick"] == f"openDateTimePicker('{kind}')"
    itag, inp, iparents = tags.by_id[prefix + "-dt"]
    assert itag == "input" and inp["type"] == "datetime-local" and inp["step"] == "1"
    assert inp["oninput"] == inp["onchange"] == f"applyDateTimePicker('{kind}')"
    for attrs, parents in ((btn, bparents), (inp, iparents)):
        assert "style" not in attrs
        assert all(t != "label" for t, _, _ in parents), "lịch phải nằm ngoài <label>"
        assert parents[-1][0] == "span" and "dt-pick" in parents[-1][2].split()


def test_tc3_order_and_containers(tags):
    o = tags.order
    assert o.index("ei-ts") < o.index("ei-ts-cal") < o.index("ei-ts-now")
    assert o.index("ei-docx-set-ss") < o.index("ei-docx-set-cal")
    assert any(i == "ei-docx-set-box" for _, i, _ in tags.by_id["ei-docx-set-cal"][2])


def test_tc3_text_inputs_stay_text(tags):
    for i in ["ei-ts"] + [f"ei-docx-set-{k}" for k in ("dd", "mo", "yyyy", "hh", "mi", "ss")]:
        assert tags.by_id[i][1]["type"] == "text", i


def test_tc3_docx_picker_year_limits(tags):
    a = tags.by_id["ei-docx-set-dt"][1]
    assert (a["min"], a["max"]) == ("2000-01-01T00:00:00", "2099-12-31T23:59:59")
    b = tags.by_id["ei-ts-dt"][1]
    assert "min" not in b and "max" not in b


# ── TC4..TC8: chạy hàm thật bằng node với DOM giả ────────────────────────────
_FUNCS = ["parseTimestampInput", "parseStrictTimestampDate", "dateToLocalValue",
          "parseLocalValue", "readDateTimeTarget", "openDateTimePicker",
          "applyDateTimePicker", "toggleTimestampClear"]

_DOM = """
const els = {}, log = [];
const KEYS = ['dd','mo','yyyy','hh','mi','ss'];
for (const id of ['ei-ts','ei-ts-dt','ei-ts-cal','ei-ts-now','ei-ts-step-min','ei-ts-step-max',
                  'ei-ts-clear','ei-docx-set-dt','ei-docx-set-cal',
                  ...KEYS.map(k => 'ei-docx-set-' + k)]) {
  els[id] = {id, value: '', disabled: false, checked: false,
             focus() { log.push('focus:' + id); }, click() { log.push('click:' + id); },
             showPicker() { log.push('show:' + id); }};
}
const document = {getElementById: id => els[id] || null};
const setDocx = p => KEYS.forEach((k, i) => { els['ei-docx-set-' + k].value = p[i]; });
const getDocx = () => KEYS.map(k => els['ei-docx-set-' + k].value);
"""


def _extract(src, name):
    i = src.index(f"function {name}(")
    k = src.index("{", i)
    depth = 0
    while k < len(src):
        depth += {"{": 1, "}": -1}.get(src[k], 0)
        if depth == 0:
            return src[i:k + 1]
        k += 1
    raise AssertionError("không tìm thấy hết hàm " + name)


def _node(body):
    src = JS_PATH.read_text(encoding="utf-8")
    code = "\n".join([_DOM] + [_extract(src, n) for n in _FUNCS]
                     + ["console.log(JSON.stringify((() => {", body, "})()));"])
    r = subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _parts(dd, mo, yyyy, hh, mi, ss):
    return dict(dd=dd, mo=mo, yyyy=yyyy, hh=hh, mi=mi, ss=ss)


@needs_node
@pytest.mark.parametrize("value,expected", [
    ("2026-05-19T16:20", _parts("19", "05", "2026", "16", "20", "00")),
    ("2026-05-19T16:20:53", _parts("19", "05", "2026", "16", "20", "53")),
    ("2026-05-19T16:20:53.123", _parts("19", "05", "2026", "16", "20", "53")),
    ("2000-01-01T00:00:00", _parts("01", "01", "2000", "00", "00", "00")),
    ("2099-12-31T23:59:59", _parts("31", "12", "2099", "23", "59", "59")),
])
def test_tc4_parse_local_value(value, expected):
    assert _node(f"return parseLocalValue({json.dumps(value)});") == expected


@needs_node
def test_tc4_parse_local_value_rejects():
    bad = ["", None, "abc", "2026-05-19", "16:20", "2026-05-19 16:20", "26-05-19T16:20",
           "19/05/2026 16:20:00", "10000-01-01T00:00", "2026-05-19T16:20Z",
           "2026-5-19T16:20", " 2026-05-19T16:20"]
    out = _node(f"return {json.dumps(bad)}.map(v => parseLocalValue(v));")
    assert out == [None] * len(bad), list(zip(bad, out))
    assert _node("return parseLocalValue(undefined);") is None


@needs_node
def test_tc4_date_to_local_value_uses_local_time_and_pads():
    out = _node("const d = new Date(2026, 0, 2, 3, 4, 5); const old = new Date(2000, 0, 1);"
                "old.setFullYear(999);"
                "return [dateToLocalValue(d), dateToLocalValue(old),"
                " dateToLocalValue(new Date(2026, 11, 31, 23, 59, 59))];")
    assert out == ["2026-01-02T03:04:05", "0999-01-01T00:00:00", "2026-12-31T23:59:59"]


@needs_node
def test_tc5_pick_fills_timestamp_without_moving_focus():
    out = _node("els['ei-ts-dt'].value = '2026-05-19T16:20'; applyDateTimePicker('ts');"
                "return {v: els['ei-ts'].value, docx: getDocx(), log};")
    assert out == {"v": "19/05/2026 16:20:00", "docx": [""] * 6, "log": []}


@needs_node
def test_tc5_pick_fills_six_word_fields_then_each_can_be_cleared():
    out = _node("els['ei-docx-set-dt'].value = '2026-05-19T16:20:07'; applyDateTimePicker('docx');"
                "const filled = getDocx(), ts = els['ei-ts'].value;"
                "els['ei-docx-set-dd'].value = ''; els['ei-docx-set-ss'].value = '';"
                "const cleared = getDocx();"
                "openDateTimePicker('docx');"
                "return {filled, ts, cleared, after: getDocx()};")
    assert out["filled"] == ["19", "05", "2026", "16", "20", "07"]
    assert out["ts"] == ""
    assert out["cleared"] == ["", "05", "2026", "16", "20", ""]
    assert out["after"] == out["cleared"]


@needs_node
@pytest.mark.parametrize("raw,expected", [
    ("19/05/2026 16:20:53", "2026-05-19T16:20:53"),
    ("29/02/2024 00:00:00", "2024-02-29T00:00:00"),
    ("31/12/2026 23:59:59", "2026-12-31T23:59:59"),
    ("9/5/2026 6:2:3", "2026-05-09T06:02:03"),
])
def test_tc6_open_uses_valid_value_without_writing(raw, expected):
    out = _node(f"els['ei-ts'].value = {json.dumps(raw)}; openDateTimePicker('ts');"
                "return {n: els['ei-ts-dt'].value, v: els['ei-ts'].value, log};")
    assert out == {"n": expected, "v": raw, "log": ["show:ei-ts-dt"]}


@needs_node
@pytest.mark.parametrize("raw", [
    "", "19/05/2026", "16:20:53", "19/05/2026 16:20:", "__/05/2026 16:20:53",
    "31/02/2026 10:00:00", "29/02/2026 10:00:00", "00/05/2026 10:00:00",
    "19/13/2026 10:00:00", "19/05/2026 24:00:00", "19/05/2026 10:60:00",
    "19/05/2026 10:00:60", "abc",
])
def test_tc6_open_falls_back_to_now(raw):
    out = _node(f"els['ei-ts'].value = {json.dumps(raw)};"
                "const a = dateToLocalValue(new Date()); openDateTimePicker('ts');"
                "const b = dateToLocalValue(new Date());"
                "return {a, b, n: els['ei-ts-dt'].value, v: els['ei-ts'].value};")
    assert out["a"] <= out["n"] <= out["b"], out
    assert out["v"] == raw


@needs_node
def test_tc6_open_word_picker():
    out = _node("setDocx(['19','05','2026','16','20','53']); openDateTimePicker('docx');"
                "const full = els['ei-docx-set-dt'].value;"
                "const res = [];"
                "for (const p of [['19','05','2026','16','20',''], ['31','02','2026','1','1','1'],"
                "                 ['_','05','2026','16','20','53'], ['','','','','','']]) {"
                "  setDocx(p); const a = dateToLocalValue(new Date()); openDateTimePicker('docx');"
                "  const n = els['ei-docx-set-dt'].value, b = dateToLocalValue(new Date());"
                "  res.push({ok: a <= n && n <= b, same: JSON.stringify(getDocx()) === JSON.stringify(p)});"
                "}"
                "return {full, res, ts: els['ei-ts-dt'].value};")
    assert out["full"] == "2026-05-19T16:20:53"
    assert out["res"] == [{"ok": True, "same": True}] * 4
    assert out["ts"] == ""


@needs_node
@pytest.mark.parametrize("kind,dt", [("ts", "ei-ts-dt"), ("docx", "ei-docx-set-dt")])
@pytest.mark.parametrize("setup", [
    "delete els[ID].showPicker;",
    "els[ID].showPicker = () => { throw new Error('NotAllowedError'); };",
], ids=["missing", "throws"])
def test_tc7_fallback_focus_click(kind, dt, setup):
    out = _node(setup.replace("ID", f"'{dt}'") + f"openDateTimePicker('{kind}'); return log;")
    assert out == [f"focus:{dt}", f"click:{dt}"]


@needs_node
def test_tc8_clear_checkbox_disables_and_restores_calendar():
    out = _node("els['ei-ts'].value = '19/05/2026 16:20:53';"
                "const state = () => ['ei-ts','ei-ts-cal','ei-ts-dt','ei-ts-now'].map(i => els[i].disabled);"
                "els['ei-ts-clear'].checked = true; toggleTimestampClear(); const on = state();"
                "const word = els['ei-docx-set-cal'].disabled;"
                "els['ei-ts-clear'].checked = false; toggleTimestampClear();"
                "return {on, off: state(), word, v: els['ei-ts'].value};")
    assert out == {"on": [True] * 4, "off": [False] * 4, "word": False,
                   "v": "19/05/2026 16:20:53"}


@needs_node
@pytest.mark.parametrize("value", ["", "abc", "2026-05-19"])
def test_tc8_empty_or_bad_picker_value_changes_nothing(value):
    out = _node("els['ei-ts'].value = 'giữ'; setDocx(['1','2','3','4','5','6']);"
                f"els['ei-ts-dt'].value = els['ei-docx-set-dt'].value = {json.dumps(value)};"
                "applyDateTimePicker('ts'); applyDateTimePicker('docx');"
                "return {v: els['ei-ts'].value, d: getDocx()};")
    assert out == {"v": "giữ", "d": ["1", "2", "3", "4", "5", "6"]}


# ── TC9: câu hướng dẫn ───────────────────────────────────────────────────────
@pytest.mark.parametrize("sentence", [
    "hệ thống tự nhận loại file đo, xử lý và tạo báo cáo",
    "Sửa thiết bị ngay trên trang rồi cập nhật báo cáo",
    "Đổi vị trí bằng nút lên, xuống hoặc kéo tay nắm",
    "Trong báo cáo, MBA luôn đứng trước",
    "Nén cả thư mục mẹ",
    "└── Nhà máy A/",
    "File đo đã xử lý tải từ trang này nạp lại được",
    "Kéo thả các ảnh vào đúng vị trí bên dưới",
    "thời gian sẽ tự động được áp dụng sau khi xử lý thông số",
    "Để trống = giữ nguyên giá trị trên ảnh",
    "Đổi thông số rồi bấm scan lại",
    "đã bỏ metadata, liên kết, form và chú thích",
    "Nhiều tệp: tải từng tệp hoặc bấm Tải tất cả",
    "Đưa các trang này vào tệp không màu",
    "bỏ qua nhận diện tự động",
    "Khi tách nhiều file: đây là tên file gộp",
    "Logo hiển thị ở giữa mã QR",
    "Giảm để tạo dấu chìm",
    "Dùng chung màu sắc, kích thước, mức sửa lỗi phía trên",
    "Ảnh lớn hơn được thu nhỏ giữ tỷ lệ",
    "Sửa và duyệt từng đoạn",
    "Tick giải pháp cần làm rồi tải file Excel",
    "Bấm vào tên giải pháp để xem chi tiết",
    "Nhập xong, bấm Lưu bằng Excel",
    "Trích văn bản, dịch theo từng lô",
    "dịch một lần, áp dụng mọi chỗ trùng",
    "mặc định tắt để bảng gọn",
])
def test_tc9_removed_sentences(text, sentence):
    assert sentence not in text


@pytest.mark.parametrize("fragment", [
    '<p class="page-desc">Nạp file đo, tự xử lý và tạo báo cáo.</p>',
    '<div class="hint">Dán được nhiều ô từ Excel.</div>',
    '<p id="ei-slots-info" class="hint divider">Kéo ảnh vào đúng ô bên dưới:</p>',
    '<p class="hint">Bản scan chỉ còn ảnh, không sao chép được chữ.</p>',
    # pdf.html: điều phối đổi câu so với kế hoạch (ghi trong thay-doi.md)
    '<p class="hint">Để trống thì tự đặt tên.</p>',
    '<p class="hint">Mỗi dòng là một mã QR.</p>',
    '<p class="hint">Đặt 0 để không giới hạn.</p>',
    '<p class="hint">Lưu file bằng Excel trước khi nạp.</p>',
    '<p class="hint">Cần Internet; nội dung được gửi tới Google (hoặc MyMemory) để dịch.</p>',
    '<div id="ktnl_cat_detail"></div>',
    '<span>Gộp câu giống nhau</span>',
    '<span>Cho phép sửa số &amp; ký hiệu</span>',
])
def test_tc9_shortened_verbatim(html, fragment):
    assert fragment in html


def test_tc9_unapproved_hint_in_both_ktnl_panels(html):
    assert html.count('<p class="hint">Mục chưa duyệt được tô vàng trong Word.</p>') == 2


@pytest.mark.parametrize("sentence", [
    "1. File đo thô",
    "2. File đo đã sắp xếp",
    "Các cột Excel",
    "Trình duyệt có thể hỏi quyền tải nhiều file",
    "gõ _ để xoá ký tự (ô trống)",
    "Số âm = lùi lại",
    "In 2 mặt: hai mặt của cùng một tờ được gộp vào tệp in màu",
    "Chưa nạp file Excel thì Word chỉ có phần mô tả",
    "Nội dung câu chữ được gửi tới Google (hoặc MyMemory) để dịch",
    "nội dung và số liệu khách hàng của mục đó được gửi tới dịch vụ đã chọn",
    "Khoá lưu trên máy này",
])
def test_tc9_kept_sentences(text, sentence):
    assert sentence in text


def test_tc9_no_empty_hint_tags(html):
    empty = re.findall(r'<(p|div|span) class="hint[^"]*">\s*</\1>', html)
    assert not empty


# ── TC10: WiFi của tool QR giữ nguyên ────────────────────────────────────────
@pytest.mark.parametrize("needle", [
    'data-type="wifi"><i class="bi bi-wifi"></i> WiFi</button>',
    'id="qr-fields-wifi"', 'id="qr-data-wifi-ssid"', 'id="qr-data-wifi-password"',
    'id="qr-data-wifi-encryption"', 'id="qr-data-wifi-hidden"',
    'onclick="qrToggleWifiPassword()"',
])
def test_tc10_qr_wifi_unchanged(html, needle):
    assert needle in html

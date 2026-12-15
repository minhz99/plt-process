"""Nghiệm thu 'Cắt dải ngày tháng ảnh trend KEW' (TC1..TC13)."""
import io
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

import docx
from docx.shared import Inches

from modules.image import docx_kew_fix
from modules.image.docx_kew_fix import fix_docx_kew_images
from modules.image.kew_trend import crop_kew_trend, find_trend_band_bottom, is_kew_trend

ROOT = Path(__file__).resolve().parent.parent
KEW = ROOT / "tests" / "data" / "kew"
STATIC = ROOT / "static"
DAKLAK = ROOT / "temp" / "Print - Cty HDV DAKLAK - BC KTNL.docx"
STRIP_BG = (243, 243, 243)
LINE = (138, 138, 138)


def make_trend(w=1915, h=777, line_y=45, with_line=True):
    """Ảnh trend tổng hợp theo đặc trưng (a)-(d) của kew_trend.py."""
    img = Image.new("RGB", (w, h), (255, 255, 255))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, w - 1, line_y - 1), fill=STRIP_BG)            # dải ngày giờ sáng
    for x0 in (400, 520, 640, 760):                                  # chữ ngày giờ (khối tối)
        d.rectangle((x0, 15, x0 + 70, 28), fill=(20, 20, 20))
    d.rectangle((330, 12, 345, 32), fill=(30, 30, 30))               # nút "<"
    d.rectangle((w - 40, 12, w - 25, 32), fill=(30, 30, 30))         # nút ">"
    d.rectangle((0, line_y + 1, 345, h - 1), fill=(240, 240, 240))   # panel trái xám nhạt
    for x in range(600, 1500, 150):                                  # lưới dọc
        d.line((x, line_y + 1, x, h - 1), fill=(170, 170, 170))
    d.rectangle((510, line_y + 1, 511, h - 1), fill=(255, 0, 0))          # con trỏ đỏ
    if with_line:
        d.line((0, line_y, w - 1, line_y), fill=LINE)                # đường viền ngang
    return img


def png_bytes(img):
    b = io.BytesIO()
    img.save(b, format="PNG")
    return b.getvalue()


def sd140_png():
    b = io.BytesIO()
    Image.open(KEW / "SD140.bmp").convert("RGB").save(b, format="PNG")
    return b.getvalue()


def jpeg_bytes():
    b = io.BytesIO()
    Image.new("RGB", (200, 150), (200, 30, 30)).save(b, format="JPEG")
    return b.getvalue()


def build_docx(trend_png, extra=(), twice=False, header=False):
    d = docx.Document()
    d.add_paragraph("Báo cáo thử")
    d.add_picture(io.BytesIO(trend_png), width=Inches(6))
    if twice:
        d.add_picture(io.BytesIO(trend_png), width=Inches(5))
    if header:
        d.sections[0].header.paragraphs[0].add_run().add_picture(io.BytesIO(trend_png), width=Inches(3))
    for data in extra:
        d.add_picture(io.BytesIO(data), width=Inches(2))
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def entries(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {i.filename: z.read(i) for i in z.infolist()}


def names(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return [i.filename for i in z.infolist()]


def media_with_size(ents, size):
    res = []
    for n, b in ents.items():
        if n.startswith("word/media/"):
            im = Image.open(io.BytesIO(b))
            if im.size == size:
                res.append(n)
    return res


def trend_media(ents):
    r = [n for n, b in ents.items() if n.startswith("word/media/")
         and Image.open(io.BytesIO(b)).size[0] in (1915, 1906)]
    return r


def norm_cy(b):
    return re.sub(rb'cy="\d+"', b'cy="N"', b)


def cys(xml):
    return [int(x) for x in re.findall(rb'cy="(\d+)"', xml)]


def rewrite(data, fn):
    """fn(name, bytes) -> bytes; giữ thứ tự."""
    zin = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for i in zin.infolist():
            z.writestr(i.filename, fn(i.filename, zin.read(i)))
    return out.getvalue()


@pytest.fixture(scope="module")
def trend_docx():
    return build_docx(png_bytes(make_trend()), extra=(sd140_png(), jpeg_bytes()))


# ---------------- TC1 nhận diện ----------------
@pytest.mark.parametrize("w,h,y", [(1915, 777, 45), (1906, 822, 52)])
def test_tc1_detect(w, h, y):
    img = make_trend(w, h, y)
    assert is_kew_trend(img) is True
    assert find_trend_band_bottom(img) == y


# ---------------- TC2 cắt ----------------
@pytest.mark.parametrize("w,h,y", [(1915, 777, 45), (1906, 822, 52)])
def test_tc2_crop(w, h, y):
    img = make_trend(w, h, y)
    out, yl = crop_kew_trend(img)
    assert yl == y
    assert out.size == (w, h - y)
    assert out.tobytes() == img.crop((0, y, w, h)).tobytes()
    assert (np.asarray(out)[0] == LINE).all()   # hàng 0 là đường viền


def test_tc2_crop_keeps_mode():
    img = make_trend().convert("P")
    res = crop_kew_trend(img)
    # ảnh P làm nhận diện trên RGB; nếu nhận ra thì giữ mode P
    if res is not None:
        assert res[0].mode == "P"


# ---------------- TC3 từ chối ----------------
def _negatives():
    rng = np.random.default_rng(7)
    noise = Image.fromarray(rng.integers(0, 256, (777, 1915, 3), dtype=np.uint8), "RGB")
    one_line = Image.new("RGB", (1915, 777), (255, 255, 255))
    ImageDraw.Draw(one_line).line((0, 45, 1914, 45), fill=LINE)
    base = make_trend()
    return {
        "solid": Image.new("RGB", (1915, 777), (200, 200, 200)),
        "noise": noise,
        "no_line": make_trend(with_line=False),
        "resize_1453": base.resize((1453, 777)),
        "resize_2557": base.resize((2557, 1368)),
        "sd140": Image.open(KEW / "SD140.bmp").convert("RGB"),
        "one_line": one_line,
    }


@pytest.mark.parametrize("key", ["solid", "noise", "no_line", "resize_1453", "resize_2557",
                                 "sd140", "one_line"])
def test_tc3_reject(key):
    img = _negatives()[key]
    assert is_kew_trend(img) is False
    assert crop_kew_trend(img) is None


def test_tc3_missing_feature_each():
    """Bỏ lần lượt từng đặc trưng (b)(c)(d) thì bị từ chối."""
    # (b) dải không có chữ
    a = make_trend()
    ImageDraw.Draw(a).rectangle((0, 0, 1914, 43), fill=STRIP_BG)
    assert not is_kew_trend(a)
    # (c) panel trái trắng
    b = make_trend()
    ImageDraw.Draw(b).rectangle((0, 46, 345, 776), fill=(255, 255, 255))
    assert not is_kew_trend(b)
    # (d) không có đường đỏ
    c = make_trend()
    ImageDraw.Draw(c).rectangle((505, 46, 515, 776), fill=(255, 255, 255))
    assert not is_kew_trend(c)


# ---------------- TC4 docx cắt và vá XML ----------------
def test_tc4_crop_and_patch(trend_docx):
    out, st = fix_docx_kew_images(trend_docx, fix_ct=False, crop_trend=True)
    e_in, e_out = entries(trend_docx), entries(out)
    assert names(trend_docx) == names(out)
    tin, tout = trend_media(e_in), trend_media(e_out)
    assert tin == tout and len(tin) == 1
    im = Image.open(io.BytesIO(e_out[tout[0]]))
    assert im.size == (1915, 777 - 45)
    # media/entry khác giữ nguyên byte
    changed = {n for n in e_in if e_in[n] != e_out[n]}
    assert changed == {tin[0], "word/document.xml"}
    # document.xml: cx giữ, cy đổi theo tỉ lệ
    old, new = e_in["word/document.xml"], e_out["word/document.xml"]
    assert re.findall(rb'cx="(\d+)"', old) == re.findall(rb'cx="(\d+)"', new)
    ext_old = re.findall(rb'<wp:extent cx="(\d+)" cy="(\d+)"', old)
    ext_new = re.findall(rb'<wp:extent cx="(\d+)" cy="(\d+)"', new)
    assert len(ext_old) == 3
    # drawing đầu tiên là ảnh trend
    assert ext_old[0][0] == ext_new[0][0]
    assert int(ext_new[0][1]) == round(int(ext_old[0][1]) * (777 - 45) / 777)
    for i in (1, 2):   # SD140, JPEG
        assert ext_old[i] == ext_new[i]
    a_old = re.findall(rb'<a:ext cx="(\d+)" cy="(\d+)"', old)
    a_new = re.findall(rb'<a:ext cx="(\d+)" cy="(\d+)"', new)
    assert a_old[0][0] == a_new[0][0]
    assert int(a_new[0][1]) == round(int(a_old[0][1]) * (777 - 45) / 777)
    assert a_old[1:] == a_new[1:]
    # chỉ khác ở các giá trị cy
    assert norm_cy(old) == norm_cy(new)
    assert (st.trend_found, st.trend_cropped, st.trend_skipped) == (1, 1, 0)
    docx.Document(io.BytesIO(out))


def test_tc4_aspect_not_distorted(trend_docx):
    out, _ = fix_docx_kew_images(trend_docx, fix_ct=False, crop_trend=True)
    d = docx.Document(io.BytesIO(out))
    s = d.inline_shapes[0]
    assert abs(s.width / s.height - 1915 / (777 - 45)) < 0.01


# ---------------- TC5 nhiều tham chiếu ----------------
def test_tc5_multiple_refs():
    src = build_docx(png_bytes(make_trend()), twice=True)
    out, st = fix_docx_kew_images(src, fix_ct=False, crop_trend=True)
    old, new = entries(src)["word/document.xml"], entries(out)["word/document.xml"]
    co, cn = cys(old), cys(new)
    assert len(co) == 4 and len(cn) == 4   # 2 drawing x (extent + a:ext)
    for a, b in zip(co, cn):
        assert b == round(a * (777 - 45) / 777)
    assert (st.trend_found, st.trend_cropped, st.trend_skipped) == (1, 1, 0)


def test_tc5_header_reference():
    src = build_docx(png_bytes(make_trend()), twice=True, header=True)
    e_in = entries(src)
    hdrs = [n for n in e_in if re.match(r"word/header\d*\.xml$", n)]
    if not hdrs:
        pytest.skip("python-docx không tạo được header")
    out, st = fix_docx_kew_images(src, fix_ct=False, crop_trend=True)
    e_out = entries(out)
    for n in hdrs + ["word/document.xml"]:
        ci, co = cys(e_in[n]), cys(e_out[n])
        assert ci and len(ci) == len(co)
        for a, b in zip(ci, co):
            assert b == round(a * (777 - 45) / 777), n
        assert norm_cy(e_in[n]) == norm_cy(e_out[n])
    assert st.trend_cropped == 1 and st.trend_skipped == 0


# ---------------- TC6 srcRect ----------------
def _with_srcrect(src, tag):
    def fn(n, b):
        if n == "word/document.xml":
            assert b"<a:stretch>" in b
            return b.replace(b"<a:stretch>", tag + b"<a:stretch>", 1)
        return b
    return rewrite(src, fn)


def test_tc6_srcrect_nonzero_skipped(trend_docx):
    src = _with_srcrect(trend_docx, b'<a:srcRect l="1000"/>')
    out, st = fix_docx_kew_images(src, fix_ct=False, crop_trend=True)
    assert (st.trend_found, st.trend_cropped, st.trend_skipped) == (1, 0, 1)
    assert entries(out) == entries(src)


def test_tc6_srcrect_empty_or_zero_cropped(trend_docx):
    for tag in (b"<a:srcRect/>", b'<a:srcRect l="0" t="0" r="0" b="0"/>'):
        src = _with_srcrect(trend_docx, tag)
        out, st = fix_docx_kew_images(src, fix_ct=False, crop_trend=True)
        assert (st.trend_cropped, st.trend_skipped) == (1, 0), tag
        t = trend_media(entries(out))[0]
        assert Image.open(io.BytesIO(entries(out)[t])).size == (1915, 732)


def test_tc6_vml_reference_skipped(trend_docx):
    """Media còn được tham chiếu ngoài drawing (kiểu VML) thì không vá."""
    def fn(n, b):
        if n == "word/document.xml":
            m = re.search(rb'r:embed="(rId\d+)"', b)
            vml = (b'<w:pict><v:shape xmlns:v="urn:schemas-microsoft-com:vml">'
                   b'<v:imagedata r:id="' + m.group(1) + b'"/></v:shape></w:pict>')
            return b.replace(b"</w:body>", b"<w:p><w:r>" + vml + b"</w:r></w:p></w:body>", 1)
        return b
    src = rewrite(trend_docx, fn)
    out, st = fix_docx_kew_images(src, fix_ct=False, crop_trend=True)
    assert (st.trend_cropped, st.trend_skipped) == (0, 1)
    assert entries(out) == entries(src)


# ---------------- TC7 tắt tuỳ chọn ----------------
def test_tc7_default_preserves_trend(trend_docx):
    out, st = fix_docx_kew_images(trend_docx)
    assert entries(out) == entries(trend_docx)
    assert (st.trend_found, st.trend_cropped, st.trend_skipped) == (0, 0, 0)


# ---------------- TC8 không có trend ----------------
def test_tc8_no_trend_identical():
    ents = [Image.open(KEW / f"{s}.bmp").convert("RGB") for s in ("SD140", "SD141")]
    d = docx.Document()
    for im in ents:
        d.add_picture(io.BytesIO(png_bytes(im)))
    d.add_picture(io.BytesIO(jpeg_bytes()))
    buf = io.BytesIO()
    d.save(buf)
    src = buf.getvalue()
    a, sa = fix_docx_kew_images(src, crop_trend=True)
    b, sb = fix_docx_kew_images(src, crop_trend=False)
    assert entries(a) == entries(b)
    assert entries(a)["word/document.xml"] == entries(src)["word/document.xml"]
    assert sa.to_dict() == sb.to_dict()
    assert sa.trend_found == 0


# ---------------- TC9 cô lập lỗi ----------------
def test_tc9_error_isolated(monkeypatch, trend_docx):
    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(docx_kew_fix, "crop_kew_trend", boom)
    out, st = fix_docx_kew_images(trend_docx, fix_ct=False, crop_trend=True)
    assert st.images_error == 1
    assert st.trend_cropped == 0
    assert entries(out) == entries(trend_docx)


# ---------------- TC10 route ----------------
@pytest.fixture(scope="module")
def client():
    from app import app
    app.config["TESTING"] = True
    return app.test_client()


def _post(client, data, **form):
    payload = dict(form)
    payload["file"] = (io.BytesIO(data), "rep.docx")
    return client.post("/api/image/fix-docx", data=payload, content_type="multipart/form-data")


def test_tc10_route_default(client, trend_docx):
    r = _post(client, trend_docx)
    assert r.status_code == 200
    assert r.headers["X-KEW-Trend-Cropped"] == "0"
    assert entries(r.data) == entries(trend_docx)


def test_tc10_route_opt_in(client, trend_docx):
    r = _post(client, trend_docx, crop_trend="1")
    assert r.status_code == 200
    assert r.headers["X-KEW-Trend-Cropped"] == "1"
    assert "X-KEW-Trend-Cropped" in r.headers["Access-Control-Expose-Headers"]
    s = json.loads(r.headers["X-KEW-Stats"])
    assert (s["trend_found"], s["trend_cropped"], s["trend_skipped"]) == (1, 1, 0)
    docx.Document(io.BytesIO(r.data))


@pytest.mark.parametrize("v", ["0", "false", "off", "no"])
def test_tc10_route_off(client, trend_docx, v):
    r = _post(client, trend_docx, fix_ct="0", crop_trend=v)
    assert r.status_code == 200
    assert r.headers["X-KEW-Trend-Cropped"] == "0"
    assert entries(r.data) == entries(trend_docx)


# ---------------- TC11 CLI ----------------
def _cli(*args):
    return subprocess.run([sys.executable, "-m", "modules.image.docx_kew_fix", *args],
                          cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")


def test_tc11_cli(tmp_path, trend_docx):
    src = tmp_path / "a.docx"
    src.write_bytes(trend_docx)
    r = _cli(str(src), "-o", str(tmp_path / "on.docx"), "--crop-trend")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["trend_cropped"] == 1
    r = _cli(str(src), "-o", str(tmp_path / "off.docx"))
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["trend_cropped"] == 0


# ---------------- TC12 UI tĩnh ----------------
def test_tc12_static_ui(client):
    html = client.get("/").get_data(as_text=True)
    assert html.count('id="ei-docx-croptrend"') == 1
    checkbox = re.search(r'<input[^>]*id="ei-docx-croptrend"[^>]*>', html)
    assert checkbox and not re.search(r"\bchecked\b", checkbox.group())
    assert "Cắt ngày tháng ảnh trend" in html
    js = (STATIC / "js" / "image_editor.js").read_text(encoding="utf-8")
    assert "crop_trend" in js and "X-KEW-Trend-Cropped" in js


# ---------------- TC13 file thật (tuỳ chọn) ----------------
def test_tc13_daklak_real():
    if not DAKLAK.is_file():
        pytest.skip("không có file DAKLAK")
    src = DAKLAK.read_bytes()
    out, st = fix_docx_kew_images(src, crop_trend=True)
    assert st.trend_cropped >= 15
    e_in, e_out = entries(src), entries(out)
    for n in ("word/media/image21.png", "word/media/image86.png"):
        if n in e_in:
            assert e_in[n] == e_out[n], n

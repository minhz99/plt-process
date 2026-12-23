"""Nghiệm thu gói 1: nhận file RAR (TC1-TC8).

Mẫu ở ``tests/data/rar`` tạo bằng ``rar a -r -ma5`` (RAR 7.00) từ dữ liệu giả:
thường, ``-s``, ``-pbimat``, ``-hpbimat``, ``-v3k``, ``-oi1:1``, ``-ol``.
``anh.zip`` có đúng nội dung của ``anh.rar``. RAR4 được dựng ngay trong test.
"""
from __future__ import annotations

import io
import json
import re
import struct
import subprocess
import sys
import threading
import types
import zipfile
import zlib
from pathlib import Path

import pytest

from modules import archive
from modules.report.gen_word import safe_extract_zip

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(__file__).parent / "data" / "rar"

try:
    from unrar.cffi import unrarlib as _unrarlib  # noqa: F401
    HAS_UNRAR = True
except (ImportError, OSError):
    HAS_UNRAR = False
needs_unrar = pytest.mark.skipif(not HAS_UNRAR, reason="chưa cài unrar2-cffi")

PASSWORD = "File RAR có mật khẩu, hãy nén lại không đặt mật khẩu."
VOLUME = "File RAR chia nhiều phần chưa được hỗ trợ, hãy nén lại thành một file."
BROKEN = "File RAR không hợp lệ hoặc bị hỏng."
TOO_BIG = "File RAR giải nén ra quá lớn, hãy chia nhỏ rồi nạp lại."

PLAIN = {
    "ghi_chu.txt": b"du lieu gia\n" * 40,
    "thu_muc/so_lieu.csv": "".join(f"{i};{i * i}\n" for i in range(200)).encode(),
    "thu_muc/anh.bin": bytes(range(256)) * 4,
}
VIET = {
    "Thư mục đo/Trạm biến áp số 1.txt": "nội dung tiếng Việt\n".encode() * 5,
    "ảnh hiện trường.dat": b"x" * 100,
}
SAME = "".join(f"{i * 7}," for i in range(300)).encode()


def _read(zip_source) -> dict[str, bytes]:
    with zipfile.ZipFile(zip_source) as z:
        assert z.testzip() is None
        return {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}


def _convert(rar: Path, tmp_path: Path, **kw) -> dict[str, bytes]:
    out = tmp_path / "out.zip"
    archive.rar_to_zip(rar, out, **kw)
    return _read(out)


def _fails(rar: Path, tmp_path: Path, message: str, **kw):
    out = tmp_path / "out.zip"
    with pytest.raises(archive.ArchiveError) as exc:
        archive.rar_to_zip(rar, out, **kw)
    assert str(exc.value) == message
    assert not out.exists(), "còn ZIP dở dang"


# Chạy trong tiến trình con để một vòng lặp vô hạn của UnRAR không treo cả bộ test.
_CHILD = """
import json, sys
from pathlib import Path
from modules import archive
import zipfile
results = []
for src in sys.argv[2:]:
    out = Path(sys.argv[1]) / "child.zip"
    try:
        archive.rar_to_zip(src, out)
    except archive.ArchiveError as e:
        results.append({"error": str(e), "left": out.exists()})
    else:
        with zipfile.ZipFile(out) as z:
            results.append({"ok": {i.filename: z.read(i).hex() for i in z.infolist()}})
        out.unlink()
print(json.dumps(results))
"""


def _run_child(tmp_path: Path, sources: list[Path], timeout: int = 90) -> list[dict]:
    done = subprocess.run(
        [sys.executable, "-c", _CHILD, str(tmp_path), *map(str, sources)],
        cwd=ROOT, capture_output=True, text=True, timeout=timeout,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1])


# ---------- RAR4 dựng tay (mục lưu thẳng, không nén) ----------
def _block(kind: int, flags: int, body: bytes) -> bytes:
    head = struct.pack("<BHH", kind, flags, 7 + len(body)) + body
    return struct.pack("<H", zlib.crc32(head) & 0xFFFF) + head


def _rar4(entries, end: bool = True) -> bytes:
    """entries: (tên, dữ liệu, attr, cờ thêm, crc hoặc None)."""
    out = b"Rar!\x1a\x07\x00" + _block(0x73, 0, b"\0" * 6)
    for name, data, attr, extra, crc in entries:
        raw = name.encode("ascii")
        body = struct.pack(
            "<IIBIIBBHI", len(data), len(data), 3, zlib.crc32(data) if crc is None else crc,
            0x58210000, 20, 0x30, len(raw), attr,
        ) + raw
        out += _block(0x74, 0x8000 | extra, body) + data
    return out + (_block(0x7B, 0x4000, b"") if end else b"")


def _entry(name, data=b"abc", attr=0o100644, extra=0, crc=None):
    return (name, data, attr, extra, crc)


# ---------- nhận biết ----------
def test_ten_va_chu_ky():
    assert archive.has_archive_ext("A.ZIP") and archive.has_archive_ext("b.Rar")
    assert not archive.has_archive_ext("a.7z") and not archive.has_archive_ext(None)
    assert archive.strip_archive_ext("x.zip.RAR") == "x.zip"
    assert archive.strip_archive_ext("x.txt") == "x.txt"
    data = (DATA / "thuong.rar").read_bytes()
    stream = io.BytesIO(data)
    stream.seek(5)
    assert archive.is_rar(stream) and stream.tell() == 5
    assert archive.is_rar(data) and archive.is_rar(DATA / "thuong.rar")
    assert archive.is_rar(_rar4([]))
    assert not archive.is_rar(b"PK\x03\x04") and not archive.is_rar(b"Rar!")


def test_ensure_khong_phai_rar_tra_nguyen(tmp_path):
    p = tmp_path / "x.rar"
    p.write_bytes(b"khong phai rar")
    assert archive.ensure_zip(p) == p and p.exists()
    data = b"khong phai rar"
    assert archive.ensure_zip_bytes(data) is data
    stream = io.BytesIO(data)
    assert archive.ensure_zip_file(stream) is stream


# ---------- TC1 ----------
@needs_unrar
@pytest.mark.parametrize("name,expected", [
    ("thuong.rar", PLAIN), ("solid.rar", PLAIN), ("tieng_viet.rar", VIET),
])
def test_tc1_dung_ten_noi_dung(tmp_path, name, expected):
    assert _convert(DATA / name, tmp_path) == expected
    dest = tmp_path / "giai_nen"
    safe_extract_zip(str(tmp_path / "out.zip"), str(dest))
    got = {p.relative_to(dest).as_posix(): p.read_bytes() for p in dest.rglob("*") if p.is_file()}
    assert got == expected


@needs_unrar
@pytest.mark.parametrize("wanted", list(PLAIN))
def test_tc1_solid_bo_qua_muc_truoc(tmp_path, wanted):
    assert _convert(DATA / "solid.rar", tmp_path, accept=lambda n: n == wanted) == {wanted: PLAIN[wanted]}


@needs_unrar
def test_tc1_ban_sao_tham_chieu(tmp_path):
    assert _convert(DATA / "tham_chieu.rar", tmp_path) == {"a_goc.txt": SAME, "b_ban_sao.txt": SAME}


@needs_unrar
@pytest.mark.parametrize("wanted", ["a_goc.txt", "b_ban_sao.txt"])
def test_tc1_ban_sao_khi_accept_chi_giu_mot(tmp_path, wanted):
    """Hai file giống nhau, chỉ một tên được nhận: vẫn phải lấy được nội dung."""
    assert _convert(DATA / "tham_chieu.rar", tmp_path, accept=lambda n: n == wanted) == {wanted: SAME}


@needs_unrar
def test_tc1_rar4(tmp_path):
    p = tmp_path / "bon.rar"
    p.write_bytes(_rar4([_entry("a.txt", b"mot"), _entry("d\\b.txt", b"hai")]))
    assert _convert(p, tmp_path) == {"a.txt": b"mot", "d/b.txt": b"hai"}


@needs_unrar
def test_tc1_dong_thoi(tmp_path):
    results, errors = {}, []

    def work(i):
        try:
            out = tmp_path / f"{i}.zip"
            archive.rar_to_zip(DATA / ("thuong.rar" if i % 2 else "solid.rar"), out)
            results[i] = _read(out)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(i,), daemon=True) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not errors and len(results) == 8 and all(v == PLAIN for v in results.values())


@needs_unrar
def test_tc1_ensure_zip_xoa_rar_goc(tmp_path):
    src = tmp_path / "h.rar"
    src.write_bytes((DATA / "thuong.rar").read_bytes())
    out = archive.ensure_zip(src)
    assert out == tmp_path / "h.rar.converted.zip" and not src.exists()
    assert _read(out) == PLAIN
    stream = io.BytesIO((DATA / "thuong.rar").read_bytes())
    with archive.ensure_zip_file(stream) as converted:
        assert converted.tell() == 0 and _read(converted) == PLAIN
    assert not stream.closed


# ---------- TC3 ----------
@needs_unrar
@pytest.mark.parametrize("name,message", [
    ("mat_khau.rar", PASSWORD), ("ma_hoa_tieu_de.rar", PASSWORD),
    ("chia.part1.rar", VOLUME), ("chia.part2.rar", VOLUME), ("chia.part3.rar", VOLUME),
])
def test_tc3_mat_khau_va_chia_phan(tmp_path, name, message):
    assert _run_child(tmp_path, [DATA / name]) == [{"error": message, "left": False}]


@needs_unrar
def test_tc3_chia_phan_thieu_phan_sau(tmp_path):
    lone = tmp_path / "chia.part1.rar"
    lone.write_bytes((DATA / "chia.part1.rar").read_bytes())
    assert _run_child(tmp_path, [lone]) == [{"error": VOLUME, "left": False}]


@needs_unrar
@pytest.mark.parametrize("data", [
    b"Rar!\x1a\x07", b"Rar!\x1a\x07\x01\x00", b"Rar!\x1a\x07\x00",
    b"Rar!\x1a\x07\x01\x00" + b"rac" * 500, b"Rar!\x1a\x07\x00" + b"\xff" * 500,
], ids=["chu-ky-6", "chu-ky-rar5", "chu-ky-rar4", "rac-rar5", "rac-rar4"])
def test_tc3_rac_sau_chu_ky(tmp_path, data):
    p = tmp_path / "rac.rar"
    p.write_bytes(data)
    assert _run_child(tmp_path, [p]) == [{"error": BROKEN, "left": False}]


@needs_unrar
def test_tc3_sai_crc(tmp_path):
    p = tmp_path / "crc.rar"
    p.write_bytes(_rar4([_entry("a.txt"), _entry("b.txt", crc=1)]))
    _fails(p, tmp_path, BROKEN)


def _boundaries(data: bytes) -> list[tuple[int, str]]:
    """Vị trí kết thúc từng khối RAR5: (offset, loại khối)."""
    def vint(pos):
        value = shift = 0
        while True:
            byte = data[pos]
            pos += 1
            value |= (byte & 0x7F) << shift
            shift += 7
            if not byte & 0x80:
                return value, pos

    pos, out = 8, []
    while pos < len(data):
        size, start = vint(pos + 4)
        kind, p = vint(start)
        flags, p = vint(p)
        if flags & 1:
            _, p = vint(p)
        body = vint(p)[0] if flags & 2 else 0
        pos = start + size + body
        out.append((pos, {1: "main", 2: "file", 3: "service", 4: "crypt", 5: "end"}[kind]))
    return out


def _cut_report(tmp_path: Path, data: bytes, cuts: list[int], expected: dict) -> list[str]:
    """Các vị trí cắt cho ra thành công nhưng thiếu/sai nội dung."""
    files = []
    for cut in cuts:
        p = tmp_path / f"cut_{cut}.rar"
        p.write_bytes(data[:cut])
        files.append(p)
    silent = []
    for start in range(0, len(files), 100):
        batch = files[start:start + 100]
        for cut, res in zip(cuts[start:start + 100], _run_child(tmp_path, batch, timeout=120)):
            if "ok" in res:
                got = {k: bytes.fromhex(v) for k, v in res["ok"].items()}
                if got != expected:
                    silent.append(f"cắt tại {cut}/{len(data)}: chỉ có {sorted(got)}")
            else:
                assert res == {"error": BROKEN, "left": False}, (cut, res)
    return silent


@needs_unrar
@pytest.mark.parametrize("name", ["thuong.rar", "solid.rar"])
def test_tc3_cat_giua_khoi(tmp_path, name):
    """Cắt ở mọi byte KHÔNG trùng ranh giới khối: phải báo hỏng."""
    data = (DATA / name).read_bytes()
    edges = {end for end, _ in _boundaries(data)}
    cuts = [c for c in range(8, len(data)) if c not in edges]
    # Phần sau mục file cuối cùng chỉ còn khối dịch vụ/kết thúc: đủ file là được.
    assert _cut_report(tmp_path, data, cuts, PLAIN) == []


@needs_unrar
@pytest.mark.parametrize("name", ["thuong.rar", "solid.rar"])
def test_tc3_cat_dung_ranh_gioi_muc(tmp_path, name):
    """Cắt đúng ranh giới giữa hai khối: không được im lặng thiếu file."""
    data = (DATA / name).read_bytes()
    cuts = [end for end, _ in _boundaries(data) if end < len(data)]
    assert cuts
    assert _cut_report(tmp_path, data, cuts, PLAIN) == []


@needs_unrar
def test_tc3_rar4_cat_dung_ranh_gioi(tmp_path):
    entries = [_entry("a.txt", b"mot"), _entry("b.txt", b"hai")]
    full = _rar4(entries)
    cut = len(_rar4(entries[:1], end=False))
    assert _cut_report(tmp_path, full, [cut], {"a.txt": b"mot", "b.txt": b"hai"}) == []


# ---------- TC4 ----------
TOTAL = sum(map(len, PLAIN.values()))


@needs_unrar
@pytest.mark.parametrize("name", ["thuong.rar", "solid.rar"])
def test_tc4_dung_luong_dung_nguong(tmp_path, name):
    assert _convert(DATA / name, tmp_path, max_total_bytes=TOTAL) == PLAIN
    (tmp_path / "out.zip").unlink()
    _fails(DATA / name, tmp_path, TOO_BIG, max_total_bytes=TOTAL - 1)


@needs_unrar
def test_tc4_so_muc(tmp_path):
    p = tmp_path / "ba.rar"
    p.write_bytes(_rar4([_entry("a"), _entry("b"), _entry("c")]))
    assert len(_convert(p, tmp_path, max_entries=3)) == 3
    (tmp_path / "out.zip").unlink()
    _fails(p, tmp_path, TOO_BIG, max_entries=2)


@needs_unrar
def test_tc4_hang_so_doc_luc_goi(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "MAX_TOTAL_BYTES", TOTAL - 1)
    _fails(DATA / "thuong.rar", tmp_path, TOO_BIG)
    monkeypatch.setattr(archive, "MAX_TOTAL_BYTES", TOTAL)
    monkeypatch.setattr(archive, "MAX_ENTRIES", 1)
    _fails(DATA / "thuong.rar", tmp_path, TOO_BIG)


@needs_unrar
def test_tc4_muc_bi_loai_khong_tinh(tmp_path):
    name = "ghi_chu.txt"
    got = _convert(DATA / "thuong.rar", tmp_path, accept=lambda n: n == name,
                   max_total_bytes=len(PLAIN[name]))
    assert got == {name: PLAIN[name]}


@needs_unrar
def test_tc4_ban_sao_tinh_vao_dung_luong(tmp_path):
    _fails(DATA / "tham_chieu.rar", tmp_path, TOO_BIG, max_total_bytes=2 * len(SAME) - 1)


# ---------- TC5 ----------
@needs_unrar
def test_tc5_ten_nguy_hiem(tmp_path):
    p = tmp_path / "x.rar"
    names = ["../thoat.txt", "/goc.txt", "C:\\win.txt", "a/../../b.txt", "c:d.txt", "..\\..\\e.txt"]
    p.write_bytes(_rar4([_entry(n) for n in names]))
    got = _convert(p, tmp_path)
    assert len(got) == len(names)
    for n in got:
        assert not n.startswith(("/", "\\")) and ":" not in n and "\\" not in n
        assert ".." not in n.split("/")
    dest = tmp_path / "sau" / "giai_nen"
    safe_extract_zip(str(tmp_path / "out.zip"), str(dest))
    assert not (tmp_path / "sau" / "thoat.txt").exists()
    assert sum(1 for f in dest.rglob("*") if f.is_file()) == len(names)


@needs_unrar
def test_tc5_symlink_rar5_bi_bo(tmp_path):
    assert _convert(DATA / "lien_ket.rar", tmp_path) == {"that.txt": b"that\n"}


@needs_unrar
def test_tc5_symlink_rar4_bi_bo(tmp_path):
    p = tmp_path / "l.rar"
    p.write_bytes(_rar4([_entry("that.txt"), _entry("lk", b"/etc/passwd", attr=0o120777)]))
    assert _convert(p, tmp_path) == {"that.txt": b"abc"}


@needs_unrar
def test_tc5_loi_trong_callback(tmp_path, monkeypatch):
    def boom(self, data):
        raise OSError("day dia")

    monkeypatch.setattr(zipfile._ZipWriteFile, "write", boom)
    _fails(DATA / "thuong.rar", tmp_path, BROKEN)


# ---------- TC6 ----------
class _Blocker:
    def __init__(self, error):
        self.error = error

    def find_spec(self, name, path=None, target=None):
        if name == "unrar" or name.startswith("unrar."):
            raise self.error("gia lap thieu unrar")
        return None


@pytest.mark.parametrize("error", [ImportError, OSError])
@pytest.mark.parametrize("version,message", [
    ((3, 12, 0), "Máy chủ chưa đọc được file RAR. Chạy lại START.cmd để cài thêm, "
                 "hoặc nén lại thành ZIP."),
    ((3, 10, 0), "Máy chủ chưa đọc được file RAR. Chạy lại START.cmd để cài thêm, "
                 "hoặc nén lại thành ZIP."),
    ((3, 9, 18), "Máy chủ chưa đọc được file RAR (cần Python 3.10 trở lên). "
                 "Hãy nén lại thành ZIP."),
])
def test_tc6_thieu_unrar(tmp_path, monkeypatch, error, version, message):
    for name in [m for m in sys.modules if m == "unrar" or m.startswith("unrar.")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setattr(sys, "meta_path", [_Blocker(error), *sys.meta_path])
    monkeypatch.setattr(archive, "sys", types.SimpleNamespace(version_info=version))
    _fails(DATA / "thuong.rar", tmp_path, message)


def test_tc6_app_va_zip_van_chay():
    code = """
import io, sys, zipfile
sys.modules["unrar"] = None
sys.modules["unrar.cffi"] = None
from app import app
client = app.test_client()
b = io.BytesIO()
from PIL import Image
img = io.BytesIO(); Image.new("RGB", (4, 4)).save(img, "PNG")
with zipfile.ZipFile(b, "w") as z:
    z.writestr("a.png", img.getvalue())
def post(data, name):
    return client.post("/api/compress/extract-zip", data={"file": (io.BytesIO(data), name)},
                       content_type="multipart/form-data")
r = post(b.getvalue(), "a.zip")
assert r.status_code == 200 and r.headers["X-Image-Count"] == "1"
r = post(b"Rar!\\x1a\\x07\\x01\\x00", "a.rar")
assert r.status_code == 400 and "RAR" in r.get_json()["error"]
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=90)
    assert done.returncode == 0, done.stderr


# ---------- TC2 (KEW) ----------
def _client():
    from app import app
    app.config["TESTING"] = True
    return app.test_client()


@needs_unrar
def test_tc2_kew_doc_upload():
    from app import app
    from modules.kew.kew_api import _read_archive_upload

    rar, zipped = (DATA / "anh.rar").read_bytes(), (DATA / "anh.zip").read_bytes()
    for name, body in (("h.rar", rar), ("h.zip", rar), ("h.rar", zipped)):
        with app.test_request_context(method="POST", data={"file": (io.BytesIO(body), name)},
                                      content_type="multipart/form-data"):
            data, filename, error = _read_archive_upload()
        assert error is None and filename == name
        assert _read(io.BytesIO(data)) == _read(DATA / "anh.zip")


@needs_unrar
@pytest.mark.parametrize("endpoint", [
    "organize-field-zip", "generate-word-report", "generate-chapter4",
    "generate-chapter5", "generate-table6", "generate-excel-mba",
])
@pytest.mark.parametrize("name,message", [("mat_khau.rar", PASSWORD), ("chia.part1.rar", VOLUME)])
def test_tc2_kew_tu_choi(endpoint, name, message):
    body = (DATA / name).read_bytes()
    r = _client().post("/api/kew/" + endpoint, data={"file": (io.BytesIO(body), "h.zip")},
                       content_type="multipart/form-data")
    assert r.status_code == 400 and r.get_json()["error"] == message


# ---------- TC8 ----------
def test_tc8_giao_dien():
    js = (ROOT / "static/js/image_compress.js").read_text(encoding="utf-8")
    html = (ROOT / "templates/components/workspaces/_image_tool.html").read_text(encoding="utf-8")
    body = re.search(r"isZipFile[^\n]*\{?\s*\n?\s*return ([^;]+);", js).group(1)
    assert r"\.(zip|rar)$/i" in body and "/zip|rar/" in body
    accept = re.search(r'accept="([^"]+)"', html).group(1).split(",")
    assert ".zip" in accept and ".rar" in accept
    assert "file RAR/ZIP" in html
    assert "Lỗi kết nối khi giải nén ZIP" not in js and "Lỗi kết nối khi giải nén" in js


def test_tc8_quy_uoc_khop_nhau():
    def section(name):
        text = (ROOT / name).read_text(encoding="utf-8")
        return re.search(r"## Quy ước dự án\n(.*?)(?=\n## |\Z)", text, re.S).group(1).strip()

    assert section("CLAUDE.md") == section("AGENTS.md")
    assert "rar" in section("CLAUDE.md").lower()


@pytest.mark.parametrize("name", ["requirements.txt", "requirements-dev.txt"])
def test_tc8_requirements(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    line = next(x for x in text.splitlines() if x.startswith("unrar2-cffi"))
    assert line.startswith("unrar2-cffi>=0.5.0;") and 'python_version >= "3.10"' in line

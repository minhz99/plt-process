"""Nghiệm thu tải về RAR (TC1-TC9): modules/rar_response.py và zip_to_rar trong modules/archive.py.

Rar giả thay ở ``subprocess.run`` của modules.archive nên chạy được trên máy không có
WinRAR/rar. Test thật (TC4) tự bỏ qua khi PATH không có ``rar``.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import zipfile
from urllib.parse import unquote

import pytest
from flask import Flask, Response, jsonify, send_file
from werkzeug.http import parse_options_header

from app import app as real_app
from modules import archive, rar_response

MAGIC = b"Rar!\x1a\x07\x01\x00"
RAR = {"X-PLT-Archive": "rar"}
FALLBACK = "X-PLT-Archive-Fallback"


def mkzip(entries) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()


def unzip(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {i.filename: zf.read(i) for i in zf.infolist() if not i.is_dir()}


def unfake(data: bytes) -> dict[str, bytes]:
    """Nội dung của "RAR" do trình nén giả tạo ra (chữ ký + ZIP)."""
    assert data.startswith(MAGIC)
    return unzip(data[len(MAGIC):])


class FakeRar:
    """Thay ``subprocess`` trong modules.archive: gói thư mục hiện hành vào out.rar."""

    DEVNULL = subprocess.DEVNULL

    def __init__(self):
        self.calls = []
        self.mode = "ok"

    def run(self, cmd, **kw):
        self.calls.append((cmd, kw))
        if self.mode == "timeout":
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
        if self.mode == "oserror":
            raise OSError("không chạy được")
        if self.mode == "nofile":
            return types.SimpleNamespace(returncode=0)
        with open(cmd[-1], "wb") as handle:
            if self.mode == "badfile":
                handle.write(b"khong phai rar")
            else:
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w") as zf:
                    for root, _, files in os.walk(kw["cwd"]):
                        for name in files:
                            path = os.path.join(root, name)
                            arc = os.path.relpath(path, kw["cwd"]).replace(os.sep, "/")
                            with open(path, "rb") as src:
                                zf.writestr(arc, src.read())
                handle.write(MAGIC + buf.getvalue())
        return types.SimpleNamespace(returncode={"code1": 1, "code2": 2}.get(self.mode, 0))


@pytest.fixture
def spy_tmp(monkeypatch, tmp_path):
    spy = tmp_path / "sys_tmp"
    spy.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(spy))
    return spy


@pytest.fixture
def fake(monkeypatch, tmp_path):
    exe = tmp_path / "Rar.exe"
    exe.write_bytes(b"")
    monkeypatch.setenv("PLT_RAR_EXE", str(exe))
    rar = FakeRar()
    monkeypatch.setattr(archive, "subprocess", rar)
    return rar


@pytest.fixture
def client():
    return real_app.test_client()


def disposition_name(response) -> str:
    return parse_options_header(response.headers["Content-Disposition"])[1]["filename"]


def x_headers(response) -> set[str]:
    return {k.lower() for k in response.headers.keys()
            if k.lower().startswith("x-") or k.lower() == "access-control-expose-headers"}


# ───────────────────────── các endpoint thật ─────────────────────────
def _png(color) -> bytes:
    Image = pytest.importorskip("PIL.Image")
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color).save(buf, "PNG")
    return buf.getvalue()


def _form(client, url, data, headers):
    return client.post(url, data=data, content_type="multipart/form-data", headers=headers)


def _compress_bundle(client, headers, mp):
    return _form(client, "/api/compress/bundle", {"files": [
        (io.BytesIO(b"a"), "Ảnh số 1.jpg"), (io.BytesIO(b"b"), "b.png")]}, headers)


def _compress_process(client, headers, mp):
    return _form(client, "/api/compress/process", {"files": [
        (io.BytesIO(_png("red")), "đỏ.png"), (io.BytesIO(_png("blue")), "xanh.png")]}, headers)


def _pdf_split(client, headers, mp):
    from tests.test_pdf_split_batch import PDF4
    return _form(client, "/api/pdf/split", {
        "file": (io.BytesIO(PDF4), "Tài liệu.pdf"), "two_sided": "false",
        "separate_cover": "true"}, headers)


def _pdf_split_bundle(client, headers, mp):
    from tests.test_pdf_split_batch import PDF4
    part = mkzip([("00-bia-a.pdf", PDF4)])
    return _form(client, "/api/pdf/split-bundle", {
        "files": [(io.BytesIO(part), "a.zip")], "name": "Lô in Đông"}, headers)


def _office_bundle(client, headers, mp):
    return _form(client, "/api/office/bundle", {
        "files": [(io.BytesIO(b"%PDF-1 a"), "Báo cáo.pdf"), (io.BytesIO(b"%PDF-1 b"), "b.pdf")],
        "name": "Bản scan Đông"}, headers)


def _office_scan(client, headers, mp):
    from modules.office import pdf_to_scan
    mp.setattr(pdf_to_scan, "scan_pdf_bytes", lambda data, **kw: b"%PDF scan " + data)
    return _form(client, "/api/office/pdf-to-scan", {
        "files": [(io.BytesIO(b"1"), "một.pdf"), (io.BytesIO(b"2"), "hai.pdf")]}, headers)


def _qr_batch(client, headers, mp):
    pytest.importorskip("qrcode")
    return _form(client, "/api/qr/batch",
                 {"items": json.dumps([{"data": "a"}, {"data": "b"}]), "size": "100"}, headers)


def _ktnl(client, headers, mp):
    pytest.importorskip("docxtpl")
    from modules.ktnl.xlsx_template import write_dlnl_template
    with tempfile.TemporaryDirectory() as work:
        path = os.path.join(work, "dlnl.xlsx")
        write_dlnl_template(path)
        with open(path, "rb") as handle:
            data = handle.read()
    return _form(client, "/api/ktnl/generate-dlnl", {"dlnl": (io.BytesIO(data), "dlnl.xlsx")}, headers)


ENDPOINTS = [_compress_bundle, _compress_process, _pdf_split, _pdf_split_bundle,
             _office_bundle, _office_scan, _qr_batch, _ktnl]


@pytest.mark.parametrize("call", ENDPOINTS, ids=lambda f: f.__name__.strip("_"))
def test_tc1_tc2_endpoint(client, fake, spy_tmp, monkeypatch, call):
    plain = call(client, {}, monkeypatch)
    assert plain.status_code == 200, plain.get_data(as_text=True)
    assert plain.mimetype == "application/zip" and plain.data.startswith(b"PK")
    assert FALLBACK not in plain.headers
    assert disposition_name(plain).endswith(".zip")
    assert not fake.calls, "không có header thì không được nén RAR"

    converted = call(client, RAR, monkeypatch)
    assert converted.status_code == 200
    assert converted.mimetype == "application/vnd.rar"
    assert FALLBACK not in converted.headers
    assert int(converted.headers["Content-Length"]) == len(converted.data)
    assert converted.headers["Content-Disposition"].startswith("attachment")
    assert disposition_name(converted) == disposition_name(plain)[:-4] + ".rar"
    assert x_headers(converted) == x_headers(plain)
    assert sorted(unfake(converted.data)) == sorted(unzip(plain.data))
    assert len(fake.calls) == 1
    assert not list(spy_tmp.glob("plt_rar_*"))


def test_tc2_vietnamese_download_name(client, fake, monkeypatch):
    res = _office_bundle(client, RAR, monkeypatch)
    assert disposition_name(res) == "Bản scan Đông.rar"
    assert "Bản scan Đông.rar" in unquote(res.headers["Content-Disposition"])


def test_tc2_kew_task_file(client, fake, spy_tmp):
    for module in ("openpyxl", "docx", "docxtpl", "PIL"):
        pytest.importorskip(module)
    from modules.kew import kew_api
    from tests import kew_synth as ks

    r = _form(client, "/api/kew/process", {
        "zip": (io.BytesIO(ks.organized_zip_bytes()), "Nhà máy Đông.zip"), "reports": ""}, {})
    assert r.status_code == 200, r.get_data(as_text=True)
    tid = r.get_json()["task_id"]
    try:
        end = time.time() + 120
        while True:
            status = client.get(f"/api/kew/task-status/{tid}").get_json()
            if status["status"] != "processing":
                break
            assert time.time() < end
            time.sleep(0.05)
        assert status["status"] == "completed", status
        url = f"/api/kew/task-file/{tid}/project"
        plain = client.get(url)
        converted = client.get(url, headers=RAR)
        assert plain.data.startswith(b"PK") and plain.mimetype in rar_response._ZIP_MIMETYPES
        assert converted.mimetype == "application/vnd.rar"
        assert int(converted.headers["Content-Length"]) == len(converted.data)
        assert disposition_name(converted) == disposition_name(plain)[:-4] + ".rar"
        assert "Đông" in disposition_name(converted)
        assert unfake(converted.data) == unzip(plain.data)
        head = client.head(url, headers=RAR)
        assert head.mimetype != "application/vnd.rar"
        plain.close()
        converted.close()
        head.close()
    finally:
        task = kew_api.kew_tasks.pop(tid, None)
        if task:
            shutil.rmtree(task.get("work_dir") or "", ignore_errors=True)


# ───────────────────────── app nhỏ để điều khiển phản hồi ─────────────────────────
class Tracked(io.BytesIO):
    """Nguồn ZIP ghi lại cỡ từng lần đọc."""

    def __init__(self, data):
        super().__init__(data)
        self.sizes = []

    def read(self, size=-1):
        self.sizes.append(size)
        return super().read(size)


ZIP = mkzip([("Thư mục/số liệu.txt", b"abc" * 100), ("b.bin", b"\0\1\2")])


def _mini(source=None, *, mimetype="application/zip", name="Kết quả.zip", status=200):
    mini = Flask(__name__)

    @mini.route("/f", methods=["GET", "HEAD"])
    def f():
        response = send_file(source if source is not None else io.BytesIO(ZIP),
                             mimetype=mimetype, as_attachment=True, download_name=name)
        response.status_code = status
        response.headers["X-Stats"] = "1"
        return response

    @mini.route("/err")
    def err():
        return jsonify({"error": "x"}), 400

    @mini.route("/raw")
    def raw():
        return Response(ZIP, mimetype="application/zip")

    rar_response.init_app(mini)
    return mini.test_client()


@pytest.mark.parametrize("value", ["rar", "RAR", " Rar "])
def test_tc2_header_case_insensitive(fake, value):
    r = _mini().get("/f", headers={"X-PLT-Archive": value})
    assert r.mimetype == "application/vnd.rar" and r.headers["X-Stats"] == "1"
    assert disposition_name(r) == "Kết quả.rar"


def test_tc2_windows_zip_mimetype(fake):
    r = _mini(mimetype="application/x-zip-compressed").get("/f", headers=RAR)
    assert r.mimetype == "application/vnd.rar"


@pytest.mark.parametrize("value", ["zip", "", "rar5", "1"])
def test_tc1_other_header_value_keeps_zip(fake, value):
    r = _mini().get("/f", headers={"X-PLT-Archive": value})
    assert r.data == ZIP and r.mimetype == "application/zip"
    assert FALLBACK not in r.headers and not fake.calls


@pytest.mark.parametrize("mimetype,name", [
    ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "a.docx"),
    ("application/vnd.ms-excel.sheet.macroEnabled.12", "a.xlsm"),
    ("application/pdf", "a.pdf"),
])
def test_tc3_documents_untouched(fake, mimetype, name):
    r = _mini(mimetype=mimetype, name=name).get("/f", headers=RAR)
    assert r.data == ZIP and r.mimetype == mimetype and disposition_name(r) == name
    assert FALLBACK not in r.headers and not fake.calls


def test_tc3_errors_head_and_non_200_untouched(fake):
    mini = _mini()
    r = mini.get("/err", headers=RAR)
    assert r.status_code == 400 and r.get_json() == {"error": "x"} and FALLBACK not in r.headers
    r = mini.head("/f", headers=RAR)
    assert r.mimetype == "application/zip" and FALLBACK not in r.headers
    r = _mini(status=206).get("/f", headers=RAR)
    assert r.status_code == 206 and r.data == ZIP and r.mimetype == "application/zip"
    assert not fake.calls


def test_tc5_response_without_file_returns_zip(fake):
    r = _mini().get("/raw", headers=RAR)
    assert r.data == ZIP and r.headers[FALLBACK] == "error"


# ───────────────────────── TC5: thay thế bằng ZIP ─────────────────────────
def test_tc5_no_rar_exe(monkeypatch, tmp_path, spy_tmp):
    monkeypatch.setenv("PLT_RAR_EXE", str(tmp_path / "khong-co" / "Rar.exe"))
    source = Tracked(ZIP)
    r = _mini(source).get("/f", headers=RAR)
    assert r.status_code == 200 and r.data == ZIP
    assert r.headers[FALLBACK] == "missing" and r.headers["X-Stats"] == "1"
    assert r.mimetype == "application/zip" and disposition_name(r) == "Kết quả.zip"
    r.close()
    assert source.closed
    assert not list(spy_tmp.iterdir())


@pytest.mark.parametrize("mode", ["code1", "code2", "timeout", "nofile", "badfile", "oserror"])
def test_tc5_tc8_rar_failure_returns_zip(fake, spy_tmp, mode):
    fake.mode = mode
    source = Tracked(ZIP)
    r = _mini(source).get("/f", headers=RAR)
    assert r.status_code == 200 and r.data == ZIP
    assert r.headers[FALLBACK] == "error" and r.mimetype == "application/zip"
    assert len(fake.calls) == 1
    r.close()
    assert source.closed
    assert not list(spy_tmp.iterdir())


def test_tc8_success_closes_source_reads_in_blocks(fake, spy_tmp):
    source = Tracked(ZIP)
    r = _mini(source).get("/f", headers=RAR)
    assert unfake(r.data) == unzip(ZIP)
    assert source.closed
    assert source.sizes and all(0 < s <= 1 << 20 for s in source.sizes), source.sizes
    r.close()
    assert not list(spy_tmp.glob("plt_rar_*"))


def test_tc8_path_source(fake, spy_tmp, tmp_path):
    path = tmp_path / "nguon.zip"
    path.write_bytes(ZIP)
    r = _mini(str(path), name="nguon.zip").get("/f", headers=RAR)
    assert unfake(r.data) == unzip(ZIP)
    r.close()
    path.unlink()  # trên Windows chỉ xóa được khi file đã đóng
    assert not list(spy_tmp.glob("plt_rar_*"))


# ───────────────────────── TC6: biên ─────────────────────────
def _to_rar(tmp_path, entries):
    src = tmp_path / "in.zip"
    src.write_bytes(mkzip(entries))
    out = tmp_path / "out.rar"
    archive.zip_to_rar(src, out)
    return out


def _rar_fails(tmp_path, data: bytes):
    src = tmp_path / "in.zip"
    src.write_bytes(data)
    out = tmp_path / "out.rar"
    with pytest.raises(archive.ArchiveError) as exc:
        archive.zip_to_rar(src, out)
    assert not isinstance(exc.value, archive.RarUnavailableError)
    assert not out.exists()


@pytest.mark.parametrize("entries", [[], [("thu_muc/", b"")]], ids=["rong", "chi-thu-muc"])
def test_tc6_empty_zip(fake, spy_tmp, tmp_path, entries):
    _rar_fails(tmp_path, mkzip(entries))
    assert not fake.calls and not list(spy_tmp.iterdir())


@pytest.mark.filterwarnings("ignore:Duplicate name")
def test_tc6_duplicate_names_not_lost(fake, spy_tmp, tmp_path):
    data = mkzip([("a.txt", b"1"), ("a.txt", b"2")])
    _rar_fails(tmp_path, data)
    assert not fake.calls and not list(spy_tmp.iterdir())
    r = _mini(io.BytesIO(data)).get("/f", headers=RAR)
    assert r.data == data and r.headers[FALLBACK] == "error"


@pytest.mark.parametrize("name", [
    "CON", "con.txt", "a/NUL.tar.gz", "COM1.csv", "lpt9", "PRN .txt", "AUX/x.txt",
    "a?.txt", "a*b", 'a"b', "a<b", "a>b", "a|b", "duoi.", "thu muc /x.txt",
])
def test_tc6_windows_names_rejected(fake, spy_tmp, tmp_path, name):
    _rar_fails(tmp_path, mkzip([("ok.txt", b"1"), (name, b"2")]))
    assert not fake.calls and not list(spy_tmp.iterdir())


@pytest.mark.parametrize("name", ["CONSOLE.txt", "COM10", "a.con", "nuller/x", ".an"])
def test_tc6_near_reserved_names_accepted(fake, tmp_path, name):
    assert unfake(_to_rar(tmp_path, [(name, b"2")]).read_bytes()) == {name: b"2"}


def test_tc6_traversal_stays_inside(fake, spy_tmp, tmp_path):
    out = _to_rar(tmp_path, [("../../thoat.txt", b"1"), ("/abs/y.txt", b"2")])
    assert unfake(out.read_bytes()) == {"thoat.txt": b"1", "abs/y.txt": b"2"}
    assert not list(tmp_path.rglob("thoat.txt"))
    assert not list(spy_tmp.iterdir())


def test_tc6_corrupt_zip(fake, spy_tmp, tmp_path):
    _rar_fails(tmp_path, b"PK khong phai zip")
    assert not fake.calls and not list(spy_tmp.iterdir())


# ───────────────────────── TC7: cách gọi Rar ─────────────────────────
def test_tc7_command(fake, tmp_path):
    fake.CREATE_NO_WINDOW = 0x08000000
    _to_rar(tmp_path, [("-hpX.txt", b"1"), ("@ds.lst", b"2"), ("Tên khách hàng.txt", b"3")])
    (cmd, kw), = fake.calls
    assert isinstance(cmd, list)
    assert cmd[0] == os.path.abspath(os.environ["PLT_RAR_EXE"])
    assert cmd[1:-1] == ["a", "-r", "-y", "-inul", "-cfg-", "--"]
    assert os.path.isabs(cmd[-1]) and cmd[-1].endswith("out.rar")
    assert not [a for a in cmd for n in ("hpX", "ds.lst", "khách") if n in a]
    assert kw.get("shell") is False
    assert kw["stdin"] == subprocess.DEVNULL
    assert kw["timeout"] == archive.RAR_TIMEOUT == 900
    assert kw["creationflags"] == 0x08000000
    assert os.path.basename(kw["cwd"]) == "d"


@pytest.mark.parametrize("name", ["WinRAR.exe", "winrar.EXE"])
def test_tc7_gui_refused(monkeypatch, tmp_path, name):
    exe = tmp_path / name
    exe.write_bytes(b"")
    monkeypatch.setenv("PLT_RAR_EXE", str(exe))
    monkeypatch.setattr(archive, "shutil", types.SimpleNamespace(which=lambda n: "/x/rar"))
    assert archive.find_rar_exe() is None
    with pytest.raises(archive.RarUnavailableError):
        archive.zip_to_rar(tmp_path / "x.zip", tmp_path / "x.rar")


# ───────────────────────── TC9: thứ tự tìm Rar.exe ─────────────────────────
class _Key:
    def __init__(self, values):
        self.values = values

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_winreg(table):
    """table: {(hive, subkey): {tên giá trị: giá trị}}"""
    def open_key(hive, subkey, reserved, access):
        if (hive, subkey) not in table:
            raise OSError(2, "không có khóa")
        return _Key(table[(hive, subkey)])

    def query(key, name):
        if name not in key.values:
            raise OSError(2, "không có giá trị")
        return key.values[name], 1

    return types.SimpleNamespace(
        HKEY_LOCAL_MACHINE="HKLM", HKEY_CURRENT_USER="HKCU", KEY_READ=1,
        KEY_WOW64_64KEY=0x100, KEY_WOW64_32KEY=0x200, OpenKey=open_key, QueryValueEx=query)


@pytest.fixture
def windows(monkeypatch, tmp_path):
    env: dict[str, str] = {}
    table: dict = {}
    which: list[str] = []

    def lookup(name):
        which.append(name)
        return "tu-PATH"

    # Chỉ đổi ``os``/``shutil`` mà modules.archive thấy: đổi os.name thật sẽ hỏng pathlib.
    monkeypatch.setattr(archive, "os", types.SimpleNamespace(name="nt", environ=env, path=os.path))
    monkeypatch.setattr(archive, "shutil", types.SimpleNamespace(which=lookup))
    monkeypatch.setitem(sys.modules, "winreg", _fake_winreg(table))

    def install(folder):
        directory = tmp_path / folder
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "Rar.exe").write_bytes(b"")
        return str(directory)

    return types.SimpleNamespace(env=env, table=table, which=which, install=install)


_SOFT = r"SOFTWARE\WinRAR"
_APP = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\WinRAR.exe"


def test_tc9_order(windows):
    assert archive.find_rar_exe() == "tu-PATH" and windows.which == ["Rar.exe"]

    program = windows.install("pf")
    os.makedirs(os.path.join(program, "WinRAR"))
    in_program = os.path.join(program, "WinRAR", "Rar.exe")
    open(in_program, "wb").close()
    windows.env["ProgramFiles(x86)"] = program
    assert archive.find_rar_exe() == in_program

    reg = windows.install("reg")
    windows.table[("HKLM", _SOFT)] = {"exe64": os.path.join(reg, "WinRAR.exe")}
    assert archive.find_rar_exe() == os.path.join(reg, "Rar.exe")

    configured = os.path.join(windows.install("env"), "Rar.exe")
    windows.env["PLT_RAR_EXE"] = configured
    assert archive.find_rar_exe() == configured


@pytest.mark.parametrize("hive,subkey,value", [
    ("HKCU", _SOFT, "exe32"), ("HKLM", _APP, ""), ("HKCU", _APP, ""),
])
def test_tc9_registry_sources(windows, hive, subkey, value):
    reg = windows.install("reg")
    windows.table[(hive, subkey)] = {value: '"' + os.path.join(reg, "WinRAR.exe") + '"'}
    assert archive.find_rar_exe() == os.path.join(reg, "Rar.exe")


def test_tc9_stale_registry_and_bad_env(windows, tmp_path):
    windows.table[("HKLM", _SOFT)] = {"exe64": str(tmp_path / "da-go" / "WinRAR.exe")}
    assert archive.find_rar_exe() == "tu-PATH"
    windows.env["PLT_RAR_EXE"] = str(tmp_path / "sai" / "Rar.exe")
    windows.which.clear()
    assert archive.find_rar_exe() is None and not windows.which  # không dò tiếp


# ───────────────────────── TC4: rar thật ─────────────────────────
needs_rar = pytest.mark.skipif(shutil.which("rar") is None, reason="không có rar trên PATH")

REAL = {
    "Thư mục đo/Trạm biến áp số 1.txt": "nội dung tiếng Việt\n".encode() * 20,
    "có khoảng trắng/a b/c d.csv": b"1;2\n",
    "-hpbimat.txt": b"gach dau",
    "@danh_sach.lst": b"khong-co-file-nay\n",
    ".an": b"file an",
    "khong_duoi": b"x",
    "rong.bin": b"",
}


@needs_rar
@pytest.mark.parametrize("locale", ["C", "C.UTF-8"])
def test_tc4_round_trip(monkeypatch, tmp_path, locale):
    pytest.importorskip("unrar.cffi")
    monkeypatch.delenv("PLT_RAR_EXE", raising=False)
    monkeypatch.setenv("LC_ALL", locale)
    out = _to_rar(tmp_path, list(REAL.items()))
    assert archive.is_rar(out)
    back = tmp_path / "back.zip"
    archive.rar_to_zip(out, back)
    assert unzip(back.read_bytes()) == REAL


@needs_rar
def test_tc4_kew_rar_reloads(monkeypatch, client):
    for module in ("openpyxl", "docx", "docxtpl", "PIL", "unrar.cffi"):
        pytest.importorskip(module)
    monkeypatch.delenv("PLT_RAR_EXE", raising=False)
    from modules.kew import kew_api
    from tests import kew_synth as ks

    def process(data, name):
        r = _form(client, "/api/kew/process", {"zip": (io.BytesIO(data), name), "reports": ""}, {})
        assert r.status_code == 200, r.get_data(as_text=True)
        tid = r.get_json()["task_id"]
        end = time.time() + 120
        while True:
            status = client.get(f"/api/kew/task-status/{tid}").get_json()
            if status["status"] != "processing":
                return tid, status
            assert time.time() < end
            time.sleep(0.05)

    tids = []
    try:
        tid, status = process(ks.organized_zip_bytes(), "Đông.zip")
        tids.append(tid)
        assert status["status"] == "completed", status
        got = client.get(f"/api/kew/task-file/{tid}/project", headers=RAR)
        assert got.mimetype == "application/vnd.rar" and archive.is_rar(got.data)
        data = got.data
        got.close()
        tid, status = process(data, "Đông_processed.rar")
        tids.append(tid)
        assert status["status"] == "completed", status
    finally:
        for tid in tids:
            task = kew_api.kew_tasks.pop(tid, None)
            if task:
                shutil.rmtree(task.get("work_dir") or "", ignore_errors=True)


@pytest.mark.parametrize("name", ["Lo.rar", "Lo.RAR"])
def test_tc2_typed_rar_extension_not_doubled(client, fake, name):
    part = mkzip([("p.pdf", b"%PDF-1.4")])
    r = _form(client, "/api/pdf/split-bundle",
              {"files": [(io.BytesIO(part), "a.zip")], "name": name}, RAR)
    assert r.status_code == 200
    assert disposition_name(r) == "Lo.rar"


# ───────────────────────── Windows: mimetype và dọn thư mục tạm ─────────────────────────
def test_kew_task_file_zip_mimetype_explicit(client, monkeypatch, tmp_path):
    import mimetypes
    from modules.kew import kew_api

    monkeypatch.setattr(mimetypes, "guess_type", lambda *a, **k: ("application/x-la", None))
    paths = {}
    for key, name in (("zip", "a.ZIP"), ("other", "a.bin")):
        (tmp_path / name).write_bytes(ZIP)
        paths[key] = str(tmp_path / name)
    monkeypatch.setitem(kew_api.kew_tasks, "mime", {"status": "completed", "paths": paths})
    for key, expected in (("zip", "application/zip"), ("other", "application/x-la")):
        r = client.get(f"/api/kew/task-file/mime/{key}")
        assert r.status_code == 200 and r.mimetype == expected
        r.close()


def test_cleanup_error_keeps_rar(fake, spy_tmp, monkeypatch):
    calls = []

    def rmtree(path, ignore_errors=False, **kw):
        calls.append(ignore_errors)
        if not ignore_errors:
            raise PermissionError("file đang bị giữ")

    monkeypatch.setattr(rar_response, "shutil", types.SimpleNamespace(
        copyfileobj=shutil.copyfileobj, rmtree=rmtree))
    r = _mini().get("/f", headers=RAR)
    assert r.mimetype == "application/vnd.rar" and FALLBACK not in r.headers
    assert unfake(r.data) == unzip(ZIP)
    assert calls == [True]
    r.close()

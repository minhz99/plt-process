"""Nghiệm thu KTNL: kiểm tra đầu vào chặt hơn (TC1-TC15 của kế hoạch)."""
from __future__ import annotations

import io
import json
import struct
import zipfile
import zlib
from pathlib import Path

import pytest
from flask import Flask
from openpyxl import Workbook, load_workbook

from modules.ktnl import catalog, loader_dlnl, loader_gp
from modules.ktnl.ktnl_api import ktnl_bp
from modules.ktnl.loader_dlnl import load_dlnl
from modules.ktnl.loader_gp import load_gp
from modules.ktnl.vnnum import looks_numeric_text, text_num_warnings
from modules.ktnl.xlsx_template import write_dlnl_template, write_gp_template

EN = "07-Energy"


@pytest.fixture(scope="module")
def dlnl_file(tmp_path_factory):
    p = str(tmp_path_factory.mktemp("iv") / "dlnl.xlsx")
    write_dlnl_template(p)
    return p


@pytest.fixture(scope="module")
def gp_file(tmp_path_factory):
    p = str(tmp_path_factory.mktemp("iv") / "gp.xlsx")
    write_gp_template(p)
    return p


@pytest.fixture()
def client():
    app = Flask(__name__)
    app.register_blueprint(ktnl_bp, url_prefix="/api/ktnl")
    return app.test_client()


def _up(path, name=None):
    with open(path, "rb") as f:
        return io.BytesIO(f.read()), name or path.rsplit("/", 1)[-1]


def _post(client, ep, files=None, form=None):
    data = dict(form or {})
    for field, (buf, name) in (files or {}).items():
        data[field] = (buf, name)
    return client.post("/api/ktnl/" + ep, data=data, content_type="multipart/form-data")


def _mod(src, dst, edits, sheet=EN):
    wb = load_workbook(src)
    ws = wb[sheet]
    for coord, v in edits.items():
        ws[coord] = v
    wb.save(dst)
    return dst


# ---------- TC1-TC3: nhầm file ----------
def test_tc1_generate_dlnl_with_gp_file(client, gp_file):
    r = _post(client, "generate-dlnl", {"dlnl": _up(gp_file)})
    assert r.status_code == 400
    assert r.get_json()["error"] == loader_dlnl.ERR_NO_PERIOD


def test_tc2_generate_gp_with_dlnl_file(client, dlnl_file):
    r = _post(client, "generate-gp", {"gp": _up(dlnl_file)})
    assert r.status_code == 400
    assert r.get_json()["error"] == loader_gp.ERR_NO_SUMMARY


def test_tc3_generate_all_swapped(client, dlnl_file, gp_file):
    r = _post(client, "generate-all", {"dlnl": _up(gp_file), "gp": _up(dlnl_file)})
    assert r.status_code == 400
    assert r.get_json()["error"] in (loader_dlnl.ERR_NO_PERIOD, loader_gp.ERR_NO_SUMMARY)


def test_tc3_generate_all_only_dlnl_slot_wrong(client, gp_file):
    r = _post(client, "generate-all", {"dlnl": _up(gp_file)})
    assert r.status_code == 400
    assert r.get_json()["error"] == loader_dlnl.ERR_NO_PERIOD


def test_tc3_generate_all_only_gp_slot_wrong(client, dlnl_file):
    r = _post(client, "generate-all", {"gp": _up(dlnl_file)})
    assert r.status_code == 400
    assert r.get_json()["error"] == loader_gp.ERR_NO_SUMMARY


# ---------- TC4: GP không có giải pháp ----------
def _gp_no_solutions(src, dst):
    wb = load_workbook(src)
    ws = wb["Tong hop"]
    for r in range(5, 5 + 12):
        for c in range(1, 10):
            ws.cell(r, c).value = None
    for n in wb.sheetnames:
        if n[:1].isdigit():
            del wb[n]
    wb.save(dst)
    return dst


def test_tc4_gp_no_solutions(gp_file, tmp_path):
    p = _gp_no_solutions(gp_file, str(tmp_path / "e.xlsx"))
    with pytest.raises(ValueError) as ei:
        load_gp(p, strict=True)
    assert str(ei.value) == loader_gp.ERR_NO_SOLUTION
    g = load_gp(p, strict=False)
    assert not g.solutions
    assert any("Không đọc được giải pháp nào." in w for w in g.warnings)


def test_tc4_strict_missing_summary_sheet(dlnl_file):
    with pytest.raises(ValueError) as ei:
        load_gp(dlnl_file, strict=True)
    assert str(ei.value) == loader_gp.ERR_NO_SUMMARY


# ---------- TC5: lib_only ----------
def _lib_selection():
    cat = catalog.load_catalog()
    sols = cat.get("solutions") or []
    if not sols:
        pytest.skip("catalog rỗng")
    return json.dumps([{"src": "library", "id": sols[0]["id"]}])


def test_tc5_lib_only_generate_gp(client):
    r = _post(client, "generate-gp", form={"selection": _lib_selection()})
    assert r.status_code == 200, r.get_data(as_text=True)[:300]


def test_tc5_lib_only_generate_all(client):
    r = _post(client, "generate-all", form={"selection": _lib_selection()})
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    assert zipfile.is_zipfile(io.BytesIO(r.data))


# ---------- TC6: đúng file ----------
def test_tc6_valid_files(client, dlnl_file, gp_file):
    assert _post(client, "generate-dlnl", {"dlnl": _up(dlnl_file)}).status_code == 200
    assert _post(client, "generate-gp", {"gp": _up(gp_file)}).status_code == 200
    r = _post(client, "generate-all", {"dlnl": _up(dlnl_file), "gp": _up(gp_file)})
    assert r.status_code == 200
    assert zipfile.is_zipfile(io.BytesIO(r.data))


# ---------- TC7 + TC14: inspect ----------
def test_tc7_inspect_wrong_files_still_200(client, dlnl_file, gp_file):
    r = _post(client, "inspect", {"file": _up(gp_file)}, {"kind": "dlnl"})
    assert r.status_code == 200
    assert any("Không đọc được kỳ số liệu nào." in w for w in r.get_json()["warnings"])
    r = _post(client, "inspect", {"file": _up(dlnl_file)}, {"kind": "gp"})
    assert r.status_code == 200
    assert any("Không tìm thấy sheet tổng hợp giải pháp." in w for w in r.get_json()["warnings"])


# ---------- TC8: không phải xlsx ----------
def _bad_files(dlnl_file):
    raw = open(dlnl_file, "rb").read()
    return [("x.xlsx", b"a,b,c\n1,2,3\n"), ("x.xls", bytes(range(256)) * 4),
            ("x.xlsx", raw[: len(raw) // 2])]


@pytest.mark.parametrize("idx", [0, 1, 2])
@pytest.mark.parametrize("ep,field,form", [
    ("generate-dlnl", "dlnl", None), ("generate-gp", "gp", None),
    ("generate-all", "dlnl", None), ("generate-all", "gp", None),
    ("inspect", "file", {"kind": "dlnl"}), ("inspect", "file", {"kind": "gp"})])
def test_tc8_not_xlsx(client, dlnl_file, idx, ep, field, form):
    name, content = _bad_files(dlnl_file)[idx]
    r = _post(client, ep, {field: (io.BytesIO(content), name)}, form)
    assert r.status_code == 400
    err = r.get_json()["error"]
    assert err.startswith("File '")
    assert "không phải file Excel .xlsx hợp lệ" in err
    assert "zip" not in err.lower()


# ---------- TC9 ----------
def test_tc9_unsupported_extension_generate_all(client):
    r = _post(client, "generate-all", {"dlnl": (io.BytesIO(b"a,b\n"), "x.csv")})
    assert r.status_code == 400
    assert "không được hỗ trợ" in r.get_json()["error"]


# ---------- TC10-TC12 ----------
def test_tc10_text_number_dlnl(dlnl_file, tmp_path):
    p = _mod(dlnl_file, str(tmp_path / "a.xlsx"), {"B5": "138.510"})
    d = load_dlnl(p)
    assert f"{EN}!B5: '138.510' là chữ, không phải số — đã bỏ qua. Hãy nhập số thuần." in d.warnings
    assert d.fuel("Điện").qty[("Năm 2024", 1)] is None


def test_tc11_warning_cap(dlnl_file, tmp_path):
    cells = {f"B{r}": f"{r}.500" for r in range(5, 17)}
    cells["D5"] = "1 234,5"
    p = _mod(dlnl_file, str(tmp_path / "b.xlsx"), cells)
    d = load_dlnl(p)
    cw = [w for w in d.warnings if "là chữ, không phải số" in w]
    assert len([w for w in cw if w.startswith(EN + "!")]) == 10
    assert cw.count("… và 3 ô khác là chữ, không phải số — đã bỏ qua.") == 1
    assert len(cw) == 11
    assert len(set(cw)) == len(cw)


def test_tc11_boundary_exactly_limit_and_helper():
    found = {("S", f"A{i}"): "1" for i in range(10)}
    out = text_num_warnings(found)
    assert len(out) == 10 and not any(w.startswith("…") for w in out)
    found[("S", "A11")] = "2"
    out = text_num_warnings(found)
    assert len(out) == 11 and out[-1] == "… và 1 ô khác là chữ, không phải số — đã bỏ qua."
    assert text_num_warnings({}) == []


@pytest.mark.parametrize("s", ["138.510", "259,567", "1 234,5", "-12", "−3,5", "15%", "12,5 %",
                               "2025", "1 234"])
def test_tc12_looks_numeric_true(s):
    assert looks_numeric_text(s) is True


@pytest.mark.parametrize("s", ["Năm 2025", "01 - 08/2026", "kWh", "-", "x", "10 năm", "", "  ",
                               5, 1.5, None])
def test_tc12_looks_numeric_false(s):
    assert looks_numeric_text(s) is False


def test_tc12_label_text_in_numeric_cell_no_warning(dlnl_file, tmp_path):
    p = _mod(dlnl_file, str(tmp_path / "c.xlsx"), {"B5": "không có"})
    d = load_dlnl(p)
    assert not any("là chữ, không phải số" in w for w in d.warnings)
    assert d.fuel("Điện").qty[("Năm 2024", 1)] is None


# ---------- TC13 ----------
def test_tc13_text_number_gp_summary(gp_file, tmp_path):
    p = _mod(gp_file, str(tmp_path / "g.xlsx"), {"D5": "259,567"}, sheet="Tong hop")
    g = load_gp(p)
    assert "Tong hop!D5: '259,567' là chữ, không phải số — đã bỏ qua. Hãy nhập số thuần." in g.warnings
    assert g.solutions[0].save_elec_kwh is None


def test_tc13_text_number_gp_block(gp_file, tmp_path):
    p = _mod(gp_file, str(tmp_path / "g2.xlsx"), {"D6": "125,5"}, sheet="1-BT MNK")
    g = load_gp(p)
    assert "1-BT MNK!D6: '125,5' là chữ, không phải số — sẽ in nguyên văn, không dùng để tính toán. Hãy nhập số thuần." in g.warnings
    assert not any("D6" in w and "đã bỏ qua" in w for w in g.warnings)


def test_tc13_label_text_gp_no_warning(gp_file, tmp_path):
    p = _mod(gp_file, str(tmp_path / "g3.xlsx"), {"D5": "không có"}, sheet="Tong hop")
    g = load_gp(p)
    assert not any("là chữ, không phải số" in w for w in g.warnings)


# ---------- TC14 ----------
def test_tc14_inspect_shows_text_warnings(client, dlnl_file, gp_file, tmp_path):
    d = _mod(dlnl_file, str(tmp_path / "d.xlsx"), {"B5": "138.510"})
    r = _post(client, "inspect", {"file": _up(d, "d.xlsx")}, {"kind": "dlnl"})
    assert r.status_code == 200
    assert any("138.510" in w and "là chữ" in w for w in r.get_json()["warnings"])
    g = _mod(gp_file, str(tmp_path / "g.xlsx"), {"D5": "259,567"}, sheet="Tong hop")
    r = _post(client, "inspect", {"file": _up(g, "g.xlsx")}, {"kind": "gp"})
    assert r.status_code == 200
    assert any("259,567" in w and "là chữ" in w for w in r.get_json()["warnings"])


# ---------- TC15 ----------
def test_tc15_templates_clean(dlnl_file, gp_file):
    assert load_dlnl(dlnl_file).warnings == []
    assert load_gp(gp_file).warnings == []


# ══════════════════════ TC58 (vòng 3): giới hạn file ZIP nội dung ══════════════════════

MB = 1024 * 1024


def _zip_slots(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries:
            z.writestr(name, data)
    buf.seek(0)
    return buf


def _files(n, size=1, prefix=""):
    return [(f"{prefix}gp{i}_hien_trang.md", b"a" * size) for i in range(n)]


def _slots(client, ep, gp_file, entries):
    field = "gp" if ep == "generate-all" else "file"
    return _post(client, ep, {field: _up(gp_file, "g.xlsx"), "slots": (_zip_slots(entries), "s.zip")},
                 {"with_excel": "0"} if ep != "draft" else {"kind": "gp"})


def _text_20mb():
    line = (b"a" * 99 + b"\n")
    two = (line * (2 * MB // 100 + 1))[:2 * MB]
    return [(f"gp{i}_hien_trang.md", two) for i in range(100, 110)]     # số TT không có thật


@pytest.mark.parametrize("ep", ["generate-gp", "generate-all", "draft"])
@pytest.mark.parametrize("entries,needle", [
    (_files(401), "quá 400 file"),
    (_files(200, prefix="a/") + _files(201, prefix="b/"), "quá 400 file"),
    (_text_20mb() + [("gp1_de_xuat.md", b"a")], "lớn hơn 20 MB"),
], ids=["401-file", "401-file-2-thu-muc", "20mb-them-1-byte"])
def test_tc58_over_limit_rejected(client, gp_file, ep, entries, needle):
    r = _slots(client, ep, gp_file, entries)
    assert r.status_code == 400, r.data[:200]
    assert needle in r.get_json()["error"]


@pytest.mark.parametrize("entries", [
    _files(400),
    _text_20mb(),
    _files(400) + [(f"khac{i}.txt", b"a") for i in range(500)],      # file khác tên không tính
], ids=["400-file", "dung-20mb", "them-file-khong-tinh"])
def test_tc58_at_limit_accepted(client, gp_file, entries):
    r = _slots(client, "generate-gp", gp_file, entries)
    assert r.status_code == 200, r.data[:200]


# ══════════════════════ RAR (gói 1: TC2, TC7) ══════════════════════
# Mục RAR4 lưu thẳng dựng ngay trong test (không cần lệnh ``rar``).


def _rar4_slots(entries):
    def block(kind, flags, body):
        head = struct.pack("<BHH", kind, flags, 7 + len(body)) + body
        return struct.pack("<H", zlib.crc32(head) & 0xFFFF) + head

    out = b"Rar!\x1a\x07\x00" + block(0x73, 0, b"\0" * 6)
    for name, data in entries:
        raw = name.encode("ascii")
        body = struct.pack("<IIBIIBBHI", len(data), len(data), 3, zlib.crc32(data),
                           0x58210000, 20, 0x30, len(raw), 0o100644) + raw
        out += block(0x74, 0x8000, body) + data
    return out + block(0x7B, 0x4000, b"")


def _need_unrar():
    pytest.importorskip("unrar.cffi.unrarlib")


def _slots_raw(client, ep, gp_file, content, name):
    field = "gp" if ep == "generate-all" else "file"
    return _post(client, ep, {field: _up(gp_file, "g.xlsx"), "slots": (io.BytesIO(content), name)},
                 {"with_excel": "0"} if ep != "draft" else {"kind": "gp"})


def _extracted_slots(tmp_path, content):
    from werkzeug.datastructures import FileStorage

    from modules.ktnl.ktnl_api import _extract_slots
    work = tmp_path / str(len(list(tmp_path.iterdir())))
    work.mkdir()
    folder = _extract_slots(FileStorage(io.BytesIO(content), filename="s.rar"), str(work))
    return {p.name: p.read_bytes() for p in Path(folder).iterdir()}


SLOT_ENTRIES = [("gp1_hien_trang.md", b"Noi dung A"), ("a/GP2_de_xuat.txt", b"Noi dung B"),
                ("khac.txt", b"bo qua"), ("gp3_hien_trang.pdf", b"bo qua")]


@pytest.mark.parametrize("name", ["s.rar", "s.zip"])
def test_rar_tc7_slots_giong_zip(tmp_path, name):
    _need_unrar()
    want = _extracted_slots(tmp_path, _zip_slots(SLOT_ENTRIES).getvalue())
    assert sorted(want) == ["gp1_hien_trang.md", "gp2_de_xuat.txt"]
    assert _extracted_slots(tmp_path, _rar4_slots(SLOT_ENTRIES)) == want


@pytest.mark.parametrize("ep", ["generate-gp", "generate-all", "draft"])
def test_rar_tc2_slots_endpoint(client, gp_file, ep):
    _need_unrar()
    for content, name in ((_rar4_slots(SLOT_ENTRIES), "s.rar"), (_rar4_slots(SLOT_ENTRIES), "s.zip"),
                          (_zip_slots(SLOT_ENTRIES).getvalue(), "s.rar")):
        r = _slots_raw(client, ep, gp_file, content, name)
        assert r.status_code == 200, r.data[:200]


@pytest.mark.parametrize("entries,needle", [
    (_files(401), "quá 400 file"),
    ([("gp1_hien_trang.md", b"a" * (2 * MB + 1))], "lớn hơn 2 MB"),
    (_text_20mb() + [("gp1_de_xuat.md", b"a")], "lớn hơn 20 MB"),
    ([(f"gp{i}_hien_trang.md", b"a" * (2 * MB)) for i in range(12)], "quá lớn"),
], ids=["401-file", "2mb-them-1", "20mb-them-1", "vuot-tran-giai-nen"])
def test_rar_tc7_slots_gioi_han(client, gp_file, entries, needle):
    _need_unrar()
    r = _slots_raw(client, "generate-gp", gp_file, _rar4_slots(entries), "s.rar")
    assert r.status_code == 400, r.data[:200]
    assert needle in r.get_json()["error"]


@pytest.mark.parametrize("entries", [_files(400), _text_20mb()], ids=["400-file", "dung-20mb"])
def test_rar_tc7_slots_dung_nguong(client, gp_file, entries):
    _need_unrar()
    r = _slots_raw(client, "generate-gp", gp_file, _rar4_slots(entries), "s.rar")
    assert r.status_code == 200, r.data[:200]


@pytest.mark.parametrize("fixture,needle", [
    ("chia.part1.rar", "chia nhiều phần"), ("ma_hoa_tieu_de.rar", "mật khẩu"),
])
def test_rar_tc7_slots_tu_choi(client, gp_file, fixture, needle):
    _need_unrar()
    data = (Path(__file__).parent / "data/rar" / fixture).read_bytes()
    r = _slots_raw(client, "generate-gp", gp_file, data, "s.rar")
    assert r.status_code == 400 and needle in r.get_json()["error"]

"""Hồ sơ dự án: một thư mục gồm ``ho-so.json``, ``nguon/``, ``anh/`` và ``ra/``."""
from __future__ import annotations

import copy
import datetime
import json
import math
import os
import re
import tempfile
import time
import unicodedata

PHIEN_BAN = 1
TEN_FILE = "ho-so.json"
NGANH = ("nha_may", "benh_vien", "toa_nha")
THU_MUC_CON = ("nguon", "anh", "ra")
HE_THONG: dict[str, str] = {
    "chieu_sang": "chiếu sáng",
    "dieu_hoa": "điều hòa không khí",
    "chiller": "chiller",
    "lanh": "lạnh công nghiệp",
    "bom": "bơm",
    "quat": "quạt",
    "khi_nen": "khí nén",
    "lo_hoi": "lò hơi và nhiệt",
    "dien": "điện",
    "nuoc_thai": "xử lý nước thải",
    "dong_co": "động cơ",
    "nang_luong_tai_tao": "năng lượng tái tạo",
    "quan_ly": "quản lý năng lượng",
    "khac": "thiết bị khác",
}
NHOM_GIA_DIEN = ("san_xuat", "benh_vien", "hcsn", "kinh_doanh")
GOC_XOAY = (0, 90, 180, 270)     # độ, theo chiều kim đồng hồ
KHIA_CANH_QLNL = ("chinh_sach", "to_chuc", "dong_luc", "do_luong", "truyen_thong", "dau_tu")


class HoSoError(ValueError):
    """Hồ sơ không đọc được, không hợp lệ hoặc đường dẫn không được phép."""


# ── lược đồ ──
# s: chữ; n: số không âm; x: chữ hoặc số; b: đúng/sai; date: YYYY-MM-DD;
# h24, d366, r01, m4: số có giới hạn; ngd: mã nhóm giá điện; ht: mã hệ thống; dm: mã định mức (chữ); ds: chữ hoặc danh sách chữ; p: đường dẫn
_TT_CHUNG = {
    "ten": "s", "ten_ngan": "s", "dia_chi": "s", "nguoi_dai_dien": "s", "chuc_vu": "s",
    "dien_thoai": "x", "email": "s", "ma_so_thue": "x", "nam_hoat_dong": "x",
    "dien_tich_m2": "n", "so_lao_dong": "n", "ngay_bao_cao": "date",
    "ngay_khao_sat_tu": "date", "ngay_khao_sat_den": "date", "nam_co_so": "x",
    "ty_gia_usd": "n", "gioi_thieu": "s", "lich_su": "s", "nhom_gia_dien": "ngd",
}
_TU_VAN = {"ten": "s", "dia_chi": "s", "dien_thoai": "x", "email": "s",
           "nguoi_dai_dien": "s", "chuc_vu": "s"}
_TEP = {"dlnl": "p", "gp": "p", "kew": "p", "kew_ket_qua": "p"}
_QLNL = {**{k: "m4" for k in KHIA_CANH_QLNL}, "nhan_xet": "s"}
_DOI_TUONG = {"thong_tin_chung": _TT_CHUNG, "don_vi_tu_van": _TU_VAN, "tep": _TEP, "qlnl": _QLNL}

_DANH_SACH: dict[str, dict | None] = {
    "kiem_toan_vien": {"ten": "s", "vai_tro": "s", "so_chung_chi": "x"},
    "nhom_co_so": {"ten": "s", "chuc_vu": "s"},
    "thiet_bi_do": {"ten": "s", "ma_hieu": "x", "so_luong": "n", "nuoc_sx": "s"},
    "thiet_bi": {
        "ten": "s", "he_thong": "ht", "loai": "s", "so_luong": "n", "p_dinh_muc_kw": "n",
        "p_do_kw": "n", "gio_ngay": "h24", "ngay_nam": "d366", "he_so_su_dung": "r01",
        "bien_tan": "x", "tai_pct": "n", "cosphi": "n", "thdi_pct": "n", "thdu_pct": "n",
        "nguon": "s", "khu_vuc": "s", "ghi_chu": "s", "cong_doan": "s",
        "tinh_can_bang": "b", "tdd_pct": "n", "ap_suat": "x", "nang_suat": "x",
        "tinh_trang": "s",
    },
    "nhien_lieu": {"loai": "s", "luong_nam": "n", "don_vi": "s", "don_gia": "n"},
    "dinh_muc": {"ma": "dm", "ten": "s", "quy_mo": "n", "san_luong_qd": "n", "dien_kwh": "n",
                 "nhiet_mj": "n", "sec_thuc_te": "n", "dinh_muc_nhap": "n", "ghi_chu": "s"},
    "van_hanh": {"khu_vuc": "s", "gio_ngay": "h24", "ngay_nam": "d366", "ghi_chu": "s"},
    "cong_doan": {"ten": "s", "mo_ta": "s", "nang_luong": "ds", "dau_vao": "ds",
                  "dau_ra": "ds", "tiem_nang": "ds"},
    "may_bien_ap": {"ten": "s", "s_kva": "n", "dien_ap_vao": "x", "dien_ap_ra": "x",
                    "so_luong": "n", "p0_kw": "n", "pk_kw": "n", "tai_pct": "n"},
    "may_phat": {"ten": "s", "s_kva": "n", "so_luong": "n", "ghi_chu": "s"},
    "chieu_sang_do": {"khu_vuc": "s", "lux_do": "n", "lux_yeu_cau": "n"},
    "dung_cu_do": {"he_thong": "s", "mo_ta": "s"},
    "giai_phap_da_lam": {"ten": "s", "mo_ta": "s"},
    "ke_hoach": {"giai_phap": "x", "bat_dau": "x", "ket_thuc": "x", "phu_trach": "s"},
    "anh": {"file": "p", "muc": "s", "chu_thich": "s", "thu_tu": "n", "xoay": "xoay"},
}
_DS_CHU = ("pham_vi", "khao_sat")

# ký tự không ghi được vào XML của file Word
_XML_CAM = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def rong() -> dict:
    """Hồ sơ rỗng: đủ khoá gốc, vô hướng là None."""
    ho_so: dict = {"phien_ban": PHIEN_BAN, "nganh": None, "nganh_nghe": None}
    for name, fields in _DOI_TUONG.items():
        ho_so[name] = {k: None for k in fields}
    for name in list(_DANH_SACH) + list(_DS_CHU):
        ho_so[name] = []
    ho_so["van_ban"] = {}
    ho_so["vet"] = {}
    return ho_so


def tao(thu_muc: str) -> dict:
    """Tạo thư mục dự án và hồ sơ rỗng; không đè hồ sơ đã có."""
    if os.path.exists(os.path.join(thu_muc, TEN_FILE)):
        raise HoSoError(f"Thư mục đã có {TEN_FILE}, không tạo đè: {thu_muc}")
    for sub in THU_MUC_CON:
        os.makedirs(os.path.join(thu_muc, sub), exist_ok=True)
    ho_so = rong()
    ghi(thu_muc, ho_so)
    return ho_so


def doc(thu_muc: str) -> dict:
    """Đọc hồ sơ, bù khoá thiếu, giữ khoá lạ."""
    path = os.path.join(thu_muc, TEN_FILE)
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except OSError as exc:
        raise HoSoError(f"Không đọc được {path}: {exc.strerror}") from exc
    except json.JSONDecodeError as exc:
        raise HoSoError(f"{TEN_FILE} không phải JSON hợp lệ, lỗi ở dòng {exc.lineno}: "
                        f"{exc.msg}") from exc
    except (UnicodeDecodeError, RecursionError) as exc:
        raise HoSoError(f"{TEN_FILE} không đọc được (cần mã hoá UTF-8).") from exc
    if not isinstance(data, dict):
        raise HoSoError(f"{TEN_FILE}: dòng 1, gốc phải là một đối tượng JSON.")
    ver = data.get("phien_ban")
    if isinstance(ver, (int, float)) and ver > PHIEN_BAN:
        raise HoSoError(f"{TEN_FILE} có phien_ban {ver}, công cụ này chỉ đọc đến {PHIEN_BAN}.")
    base = rong()
    for key, default in base.items():
        value = data.get(key)
        if value is None:
            data[key] = default
        elif key in _DOI_TUONG and isinstance(value, dict):
            for sub in default:
                value.setdefault(sub, None)
    return data


def ghi(thu_muc: str, ho_so: dict) -> str:
    """Ghi hồ sơ qua file tạm rồi thay thế."""
    path = os.path.join(thu_muc, TEN_FILE)
    ghi_json(path, ho_so)
    return path


def _thay(tmp: str, path: str) -> None:
    """os.replace; Windows báo PermissionError khi tiến trình khác đang đọc đích thì thử lại."""
    for cho in (0.05, 0.1, 0.2, 0.2):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(cho)
    os.replace(tmp, path)


def ghi_json(path: str, data) -> None:
    """Ghi JSON nguyên tử: file tạm cùng thư mục, fsync rồi thay thế."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), prefix=".ho-so-",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        _thay(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def duong_dan_trong(thu_muc: str, tuong_doi: str) -> str:
    """Đường dẫn thật của một file trong thư mục dự án; từ chối mọi đường dẫn thoát ra ngoài."""
    if not isinstance(tuong_doi, str) or not tuong_doi.strip() or "\x00" in tuong_doi:
        raise HoSoError("Đường dẫn trong hồ sơ đang trống hoặc không hợp lệ.")
    norm = tuong_doi.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm) or os.path.isabs(tuong_doi):
        raise HoSoError(f"Đường dẫn phải tương đối so với thư mục dự án: {tuong_doi}")
    if ".." in norm.split("/"):
        raise HoSoError(f"Đường dẫn không được chứa '..': {tuong_doi}")
    root = os.path.realpath(thu_muc)
    full = os.path.realpath(os.path.join(root, *norm.split("/")))
    try:
        inside = os.path.commonpath([root, full]) == root
    except ValueError:
        inside = False
    if not inside:
        raise HoSoError(f"Đường dẫn trỏ ra ngoài thư mục dự án: {tuong_doi}")
    return full


# ── ký tự không hợp lệ ──

def _cac_o_chu(ho_so: dict):
    """(tên khoá, nơi chứa, chỉ số) của mọi chữ có thể in ra báo cáo; bỏ qua đường dẫn."""
    yield "nganh_nghe", ho_so, "nganh_nghe"
    for name, fields in _DOI_TUONG.items():
        obj = ho_so.get(name)
        if isinstance(obj, dict):
            for key, kind in fields.items():
                if kind != "p":
                    yield f"{name}.{key}", obj, key
    for name, fields in _DANH_SACH.items():
        rows = ho_so.get(name)
        for i, row in enumerate(rows if isinstance(rows, list) else []):
            if not isinstance(row, dict):
                continue
            for key, kind in fields.items():
                value = row.get(key)
                if kind == "ds" and isinstance(value, list):
                    for j in range(len(value)):
                        yield f"{name}[{i}].{key}[{j}]", value, j
                elif kind != "p":
                    yield f"{name}[{i}].{key}", row, key
    for name in _DS_CHU:
        rows = ho_so.get(name)
        if isinstance(rows, list):
            for i in range(len(rows)):
                yield f"{name}[{i}]", rows, i
    vb = ho_so.get("van_ban")
    if isinstance(vb, dict):
        for key in vb:
            yield f"van_ban.{key}", vb, key


def _gia_tri_o(noi, khoa):
    return noi.get(khoa) if isinstance(noi, dict) else noi[khoa]


def lam_sach(ho_so: dict) -> tuple[dict, list[str]]:
    """
    Bản sao hồ sơ ghi được vào Word: ngắt dòng mềm (U+000B, U+000C) thành xuống dòng,
    ký tự cấm khác bị bỏ.

    Returns:
        (hồ sơ đã làm sạch, các khoá đã sửa)
    """
    out = copy.deepcopy(ho_so)
    da_sua: list[str] = []
    for where, noi, khoa in _cac_o_chu(out):
        value = _gia_tri_o(noi, khoa)
        if isinstance(value, str) and _XML_CAM.search(value):
            noi[khoa] = _XML_CAM.sub("", value.replace("\x0b", "\n").replace("\x0c", "\n"))
            da_sua.append(where)
    return out, da_sua


# ── kiểm ──

def _so(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _loi_gia_tri(v, kind: str) -> str | None:
    if v is None:
        return None
    if _so(v) and not (abs(v) < 1e15 and math.isfinite(v)):
        return "phải là số hữu hạn"
    if kind in ("s", "p", "dm"):
        return None if isinstance(v, str) else "phải là chữ"
    if kind == "x":
        return None if isinstance(v, (str, int, float)) else "phải là chữ hoặc số"
    if kind == "b":
        return None if isinstance(v, bool) else "phải là true hoặc false"
    if kind == "ds":
        if isinstance(v, str) or (isinstance(v, list) and all(isinstance(i, str) for i in v)):
            return None
        return "phải là chữ hoặc danh sách chữ"
    if kind == "date":
        if isinstance(v, str) and re.match(r"^\d{4}-\d{2}-\d{2}$", v):
            try:
                datetime.date.fromisoformat(v)
                return None
            except ValueError:
                pass
        return "phải là ngày dạng YYYY-MM-DD"
    if kind == "ht":
        return None if isinstance(v, str) and v in HE_THONG else f"hệ thống lạ, chọn một trong: {', '.join(HE_THONG)}"
    if kind == "ngd":
        return None if v == "" or v in NHOM_GIA_DIEN \
            else f"nhóm giá lạ, chọn một trong: {', '.join(NHOM_GIA_DIEN)}"
    if kind == "xoay":
        return None if _so(v) and v in GOC_XOAY else "phải là 0, 90, 180 hoặc 270"
    if not _so(v):
        return "phải là số"
    if v < 0:
        return "không được âm"
    limit = {"h24": 24, "d366": 366, "r01": 1, "m4": 4}.get(kind)
    if limit is not None and v > limit:
        return f"không được lớn hơn {limit}"
    if kind == "m4" and v != int(v):
        return "phải là số nguyên từ 0 đến 4"
    return None


def kiem(ho_so: dict, thu_muc: str | None = None) -> list[str]:
    """Danh sách lỗi kiểu và khoá; rỗng là hợp lệ."""
    from modules.baocao_ktnl.mau_cau import CHO_HINH
    from modules.ktnl.review import MAX_TEXT

    if not isinstance(ho_so, dict):
        return ["Hồ sơ phải là một đối tượng JSON."]
    errs: list[str] = []

    def check(where: str, value, kind: str):
        msg = _loi_gia_tri(value, kind)
        if msg:
            errs.append(f"{where}: {msg}")
        elif kind == "p" and value:
            try:
                full = duong_dan_trong(thu_muc or ".", value)
            except HoSoError as exc:
                errs.append(f"{where}: {exc}")
                return
            if thu_muc and not os.path.exists(full):
                errs.append(f"{where}: không tìm thấy file '{value}'")

    if ho_so.get("nganh") is not None and ho_so.get("nganh") not in NGANH:
        errs.append(f"nganh: chọn một trong {', '.join(NGANH)}")
    check("nganh_nghe", ho_so.get("nganh_nghe"), "s")
    for name, fields in _DOI_TUONG.items():
        obj = ho_so.get(name)
        if obj is None:
            continue
        if not isinstance(obj, dict):
            errs.append(f"{name}: phải là một đối tượng")
            continue
        for key, kind in fields.items():
            check(f"{name}.{key}", obj.get(key), kind)
    for name, fields in _DANH_SACH.items():
        rows = ho_so.get(name)
        if rows is None:
            continue
        if not isinstance(rows, list):
            errs.append(f"{name}: phải là một danh sách")
            continue
        for i, row in enumerate(rows):
            if not isinstance(row, dict):
                errs.append(f"{name}[{i}]: phải là một đối tượng")
                continue
            for key, kind in fields.items():
                check(f"{name}[{i}].{key}", row.get(key), kind)
            if name == "anh":
                if not row.get("file"):
                    errs.append(f"anh[{i}].file: thiếu tên file")
                if not isinstance(row.get("muc"), str) or row.get("muc") not in CHO_HINH:
                    errs.append(f"anh[{i}].muc: chỗ đặt hình lạ (xem lệnh `muc`)")
    for name in _DS_CHU:
        rows = ho_so.get(name)
        if rows is not None and not (isinstance(rows, list)
                                     and all(isinstance(v, str) for v in rows)):
            errs.append(f"{name}: phải là danh sách chữ")
    tt = ho_so.get("thong_tin_chung")
    if isinstance(tt, dict):
        tu, den = tt.get("ngay_khao_sat_tu"), tt.get("ngay_khao_sat_den")
        if (isinstance(tu, str) and isinstance(den, str) and not _loi_gia_tri(tu, "date")
                and not _loi_gia_tri(den, "date") and tu > den):
            errs.append("thong_tin_chung.ngay_khao_sat_tu: phải trước ngày kết thúc khảo sát")
    if ho_so.get("vet") is not None and not isinstance(ho_so.get("vet"), dict):
        errs.append("vet: phải là một đối tượng")
    vb = ho_so.get("van_ban")
    if vb is not None:
        if not isinstance(vb, dict):
            errs.append("van_ban: phải là đối tượng {id mục: chữ}")
        else:
            for key, value in vb.items():
                if value is not None and not isinstance(value, str):
                    errs.append(f"van_ban.{key}: phải là chữ")
                elif value and len(value) > MAX_TEXT:
                    errs.append(f"van_ban.{key}: dài quá {MAX_TEXT} ký tự")
    for where, noi, khoa in _cac_o_chu(ho_so):
        value = _gia_tri_o(noi, khoa)
        if isinstance(value, str) and _XML_CAM.search(value):
            errs.append(f"{where}: có ký tự điều khiển không dùng được trong Word "
                        "(thường do dán từ Word); khi xuất sẽ đổi thành xuống dòng hoặc bỏ")
    return errs


# ── gộp ──

_KHOA_DINH_DANH = {
    "nhien_lieu": ("loai",), "van_hanh": ("khu_vuc",), "chieu_sang_do": ("khu_vuc",),
    "ke_hoach": ("giai_phap",), "anh": ("file",), "dung_cu_do": ("he_thong", "mo_ta"),
    "thiet_bi": ("ten", "khu_vuc"), "dinh_muc": ("ma", "ten"),
}


def _chuan(v) -> str:
    return " ".join(unicodedata.normalize("NFC", str("" if v is None else v)).split()).casefold()


def _dinh_danh(ten_ds: str, row: dict):
    keys = _KHOA_DINH_DANH.get(ten_ds, ("ten",))
    values = tuple(_chuan(row.get(k)) for k in keys)
    return values if values[0] else None


def _cung_loai(a, b) -> bool:
    if _so(a) and _so(b):
        return True
    return type(a) is type(b)


def gop(ho_so: dict, moi: dict, nguon: str) -> tuple[dict, list[dict]]:
    """
    Gộp dữ liệu mới vào hồ sơ: chỉ điền chỗ trống và thêm mục mới.

    Returns:
        (hồ sơ sau gộp, danh sách xung đột {khoa, cu, moi, nguon})
    """
    out = copy.deepcopy(ho_so)
    conflicts: list[dict] = []

    def conflict(khoa, cu, new):
        conflicts.append({"khoa": khoa, "cu": copy.deepcopy(cu), "moi": copy.deepcopy(new),
                          "nguon": nguon})

    def merge_dict(cu: dict, new: dict, prefix: str):
        for key, value in new.items():
            if value is None or (not prefix and key == "phien_ban"):
                continue
            khoa = prefix + str(key)
            old = cu.get(key)
            if old is None or old == "":
                cu[key] = copy.deepcopy(value)
            elif isinstance(old, dict) and isinstance(value, dict):
                merge_dict(old, value, khoa + ".")
            elif isinstance(old, list) and isinstance(value, list):
                merge_list(old, value, str(key), khoa)
            elif not _cung_loai(old, value) or old != value:
                if value != "":
                    conflict(khoa, old, value)

    def merge_list(cu: list, new: list, name: str, khoa: str):
        # chỉ khớp với mục đã có, mỗi mục cũ khớp tối đa một lần
        n_old, used = len(cu), set()
        # mục giống hệt được giữ chỗ trước, để mục khác cùng tên không chiếm mất
        giong: set[int] = set()
        for j, item in enumerate(new):
            if isinstance(item, dict):
                i = next((i for i in range(n_old) if i not in used and cu[i] == item), None)
                if i is not None:
                    used.add(i)
                    giong.add(j)
        for j, item in enumerate(new):
            if item is None or j in giong:
                continue
            if isinstance(item, dict):
                ident = _dinh_danh(name, item)
                free = [i for i in range(n_old) if i not in used and isinstance(cu[i], dict)]
                if ident is None:
                    same = [i for i in free if cu[i] == item]
                else:
                    same = sorted((i for i in free if _dinh_danh(name, cu[i]) == ident),
                                  key=lambda i: cu[i] != item)
                if not same:
                    cu.append(copy.deepcopy(item))
                    continue
                used.add(same[0])
                if ident is not None:
                    merge_dict(cu[same[0]], item, f"{khoa}[{same[0]}].")
            elif _chuan(item) not in {_chuan(v) for v in cu}:
                cu.append(copy.deepcopy(item))

    merge_dict(out, moi, "")
    return out, conflicts

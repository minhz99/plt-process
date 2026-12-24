"""Đọc và sửa hồ sơ theo từng ô, trạng thái giải pháp, các khung nhìn của trang."""
from __future__ import annotations

import copy
import functools
import hashlib
import json
import os
import posixpath
import re
import secrets

from modules.baocao_ktnl import bieu_mau, ho_so, kho, mau_cau, viec

MAX_THAO_TAC = 200
MAX_CHU_O = 20_000
MAX_HANG = 2000
MAX_YEU_CAU = 200
_SO_VIET = re.compile(r"[+-]?([1-9]\d{0,2}(\.\d{3})+|\d+)(,\d+)?")
_KIEU_SO = ("n", "h24", "d366", "r01", "m4", "xoay")
_DS_HANG = tuple(k for k in ho_so._DANH_SACH if k != "anh")
_AN = ("van_ban", "vet", "da_nap", "tep", "anh")


def doc_so(text: str):
    """Số kiểu Việt: '1.234,5', '0,85', '1234'. '0.125' bị từ chối."""
    s = str(text).strip().replace("−", "-")
    if not _SO_VIET.fullmatch(s):
        if re.fullmatch(r"[+-]?\d+\.\d+", s):
            raise ValueError("Dùng dấu phẩy cho phần thập phân.")
        raise ValueError(f"'{s[:40]}' không phải số.")
    value = float(s.replace(".", "").replace(",", "."))
    return int(value) if value.is_integer() and "," not in s else value


def _trong(value):
    return None if value in (None, "", []) else value


def _giong(a, b) -> bool:
    return _trong(a) == _trong(b)


class _Loi(Exception):
    def __init__(self, code: str, error: str, **them):
        super().__init__(error)
        self.ket_qua = {"ok": False, "code": code, "error": error, **them}


def _sai(error: str) -> _Loi:
    return _Loi("khong_hop_le", error)


def _lech(hien_tai=None, error: str = "Ô này vừa được sửa ở nơi khác.") -> _Loi:
    return _Loi("lech", error, hien_tai=hien_tai)


def _chu(value: str, gioi_han: int = MAX_CHU_O) -> str:
    value = value.replace("\r\n", "\n")
    if ho_so._XML_CAM.search(value):
        raise _sai("Chữ có ký tự điều khiển không dùng được trong Word.")
    if len(value) > gioi_han:
        raise _sai(f"Chữ dài quá {gioi_han} ký tự.")
    return value


def _gia_tri(value, kind: str, nhan: str):
    """Giá trị đã chuẩn theo kiểu của lược đồ; sai thì _Loi."""
    if isinstance(value, str):
        value = _chu(value)
        if not value.strip():
            return None
        if kind in _KIEU_SO:
            try:
                value = doc_so(value)
            except ValueError as exc:
                raise _sai(f"{nhan}: {exc}") from exc
    elif kind == "ds" and isinstance(value, list):
        if not all(isinstance(v, str) for v in value):
            raise _sai(f"{nhan} phải là danh sách chữ.")
        value = [_chu(v).strip() for v in value[:MAX_HANG] if v.strip()] or None
    error = ho_so._loi_gia_tri(value, kind)
    if error:
        raise _sai(f"{nhan} {error}.")
    return value


# ── khung nhìn hồ sơ ──

def _dd(ds: str, row: dict) -> list:
    keys = dict.fromkeys((*ho_so._KHOA_DINH_DANH.get(ds, ("ten",)), "khu_vuc"))
    return [ho_so._chuan(row.get(k)) for k in keys]


def _hang(ds: str, row) -> dict:
    row = row if isinstance(row, dict) else {}
    return {"dd": _dd(ds, row), "bam": viec.bam_gia_tri(row)}


def _ten_tep(folder: str):
    """Mã nguồn (`T03#d4`) -> tên file; không tra được thì chuỗi rỗng."""
    from modules.baocao_ktnl import nguon

    theo_ma = {t["ma"]: posixpath.basename(t["duong_dan"])
               for t in nguon.chi_muc(folder).get("tep") or []}
    return lambda src: theo_ma.get(str(src or "").split("#")[0], "")


def xem_ho_so(folder: str, biet: str | None = None) -> dict:
    ban = kho.phien_ban(folder)
    if biet and biet == ban:
        return {"phien_ban": ban, "khong_doi": True}
    h = ho_so.doc(folder)
    ten = _ten_tep(folder)
    vet = {}
    for khoa, entry in (h.get("vet") or {}).items():
        if viec.la_may(h, khoa):
            vet[khoa] = {"cach": entry.get("cach"), "trich_dan": entry.get("trich_dan") or "",
                         "tep": ten(entry.get("nguon"))}
    return {"phien_ban": ban, "ho_so": {k: v for k, v in h.items() if k not in _AN},
            "hang": {ds: [_hang(ds, r) for r in h.get(ds) or []] for ds in _DS_HANG}, "vet": vet}


# ── sửa theo ô ──

def _muc_van_ban(folder: str) -> set:
    saved = viec.doc_file(viec.duong(folder, "viec", "nhap.json"), {})
    return set(mau_cau.MUC) | {m.get("id") for m in saved.get("muc") or []}


def _o_don(folder: str, h: dict, khoa) -> tuple[dict, str, str]:
    """(đối tượng chứa, tên trường, kiểu) của một khoá được phép `dat`."""
    if not isinstance(khoa, str):
        raise _sai("Thiếu khoá.")
    if khoa == "nganh":
        return h, khoa, "nganh"
    if khoa == "nganh_nghe":
        return h, khoa, "s"
    if khoa in ho_so._DS_CHU:
        return h, khoa, "dong_chu"
    dau, _cham, duoi = khoa.partition(".")
    if dau == "van_ban" and duoi in _muc_van_ban(folder):
        return h["van_ban"], duoi, "van_ban"
    if dau in bieu_mau.NHAN_DOI_TUONG and duoi in ho_so._DOI_TUONG[dau]:
        if not isinstance(h.get(dau), dict):
            h[dau] = {}
        return h[dau], duoi, ho_so._DOI_TUONG[dau][duoi]
    raise _sai("Ô này không sửa được.")


def _dat(folder: str, h: dict, op: dict) -> dict:
    khoa = op.get("khoa")
    noi, ten, kind = _o_don(folder, h, khoa)
    value, nhan = op.get("gia_tri"), bieu_mau.nhan(khoa)
    if kind == "nganh":
        value = value or None
        if value is not None and value not in ho_so.NGANH:
            raise _sai("Loại cơ sở không hợp lệ.")
    elif kind == "dong_chu":
        if isinstance(value, str):
            value = value.split("\n")
        value = _gia_tri(value or [], "ds", nhan) or []
    elif kind == "van_ban":
        if value is not None and not isinstance(value, str):
            raise _sai(f"{nhan} phải là chữ.")
        value = _chu(value) if value and value.strip() else None
    else:
        value = _gia_tri(value, kind, nhan)
    cu = noi.get(ten)
    if not _giong(cu, value):
        if not _giong(cu, op.get("cu")):
            raise _lech(cu)
        if kind == "van_ban" and value is None:
            noi.pop(ten, None)
        else:
            noi[ten] = value
        if ten.startswith("ngay_khao_sat"):
            tu, den = noi.get("ngay_khao_sat_tu"), noi.get("ngay_khao_sat_den")
            if tu and den and str(tu) > str(den):
                noi[ten] = cu
                raise _sai("Ngày bắt đầu khảo sát phải trước ngày kết thúc.")
    return {"ok": True, "gia_tri": value}


def _ds_cua(h: dict, op: dict) -> tuple[str, list]:
    ds = op.get("ds")
    if ds not in _DS_HANG or not isinstance(h.get(ds), list):
        raise _sai("Bảng không hợp lệ.")
    return ds, h[ds]


def _tim_hang(ds: str, rows: list, op: dict, chi_bam: bool = False) -> int:
    i, biet = op.get("i"), op.get("hang")
    if not isinstance(i, int) or isinstance(i, bool) or not isinstance(biet, dict):
        raise _sai("Thiếu thông tin dòng.")
    bam, dd = biet.get("bam"), biet.get("dd")
    hang = [_hang(ds, r) for r in rows]
    if 0 <= i < len(rows) and hang[i]["bam"] == bam:
        return i
    khop = [j for j, x in enumerate(hang) if x["bam"] == bam]
    if len(khop) == 1:
        return khop[0]
    if not chi_bam and isinstance(dd, list) and any(dd):
        khop = [j for j, x in enumerate(hang) if x["dd"] == dd]
        if len(khop) == 1:
            return khop[0]
    raise _lech(error="Dòng này vừa được sửa hoặc xoá ở nơi khác.")


def _dat_hang(h: dict, op: dict) -> dict:
    ds, rows = _ds_cua(h, op)
    o = op.get("o")
    if not isinstance(o, dict) or not o:
        raise _sai("Thiếu ô cần sửa.")
    i = _tim_hang(ds, rows, op)
    if not isinstance(rows[i], dict):
        raise _sai("Dòng không hợp lệ.")
    fields, out, moi = ho_so._DANH_SACH[ds], {}, {}
    for ten, thay in o.items():
        try:
            if ten not in fields or not isinstance(thay, dict):
                raise _sai("Ô này không sửa được.")
            value = _gia_tri(thay.get("gia_tri"), fields[ten],
                             bieu_mau.nhan(f"{ds}[{i}].{ten}"))
            cu = rows[i].get(ten)
            if not _giong(cu, value):
                if not _giong(cu, thay.get("cu")):
                    raise _lech(cu)
                moi[ten] = value
            out[ten] = {"ok": True, "gia_tri": value}
        except _Loi as exc:
            out[ten] = exc.ket_qua
    if moi:
        with viec.sua_hang(h, ds, i):
            rows[i].update(moi)
    return {"ok": True, "i": i, "hang": _hang(ds, rows[i]), "o": out}


def _them_hang(h: dict, op: dict) -> dict:
    ds, rows = _ds_cua(h, op)
    data = op.get("gia_tri") or {}
    fields = ho_so._DANH_SACH[ds]
    if not isinstance(data, dict) or any(k not in fields for k in data):
        raise _sai("Dòng mới không hợp lệ.")
    if len(rows) >= MAX_HANG:
        raise _sai(f"Bảng tối đa {MAX_HANG} dòng.")
    row = {k: _gia_tri(v, fields[k], bieu_mau.nhan(f"{ds}[{len(rows)}].{k}"))
           for k, v in data.items()}
    rows.append(row)
    return {"ok": True, "i": len(rows) - 1, "hang": _hang(ds, row)}


def _xoa_hang(h: dict, op: dict) -> dict:
    ds, rows = _ds_cua(h, op)
    i = _tim_hang(ds, rows, op, chi_bam=True)
    viec.xoa_hang(h, ds, i)
    return {"ok": True, "i": i}


def _hang_anh(h: dict, file) -> dict:
    row = next((a for a in h["anh"] if isinstance(a, dict) and a.get("file") == file), None)
    if row is None:
        raise _lech(error="Ảnh này không còn trong báo cáo.")
    return row


def _o_anh(ten: str, value):
    from modules.baocao_ktnl import anh

    if ten == "muc":
        if value not in mau_cau.CHO_HINH:
            raise _sai("Chỗ đặt hình không hợp lệ.")
        return value
    if ten == "chu_thich":
        if value is not None and not isinstance(value, str):
            raise _sai("Chú thích phải là chữ.")
        return _chu(value, anh.MAX_CHU_THICH).strip() or None if value else None
    if ten == "xoay":
        return _gia_tri(value, "xoay", "Góc xoay") or 0
    if ten == "thu_tu":
        return _gia_tri(value, "n", "Thứ tự")
    raise _sai("Ô này không sửa được.")


def _dat_anh(h: dict, op: dict) -> dict:
    row = _hang_anh(h, op.get("file"))
    o = op.get("o")
    if not isinstance(o, dict) or not o:
        raise _sai("Thiếu ô cần sửa.")
    out = {}
    for ten, thay in o.items():
        try:
            if not isinstance(thay, dict):
                raise _sai("Ô này không sửa được.")
            value = _o_anh(ten, thay.get("gia_tri"))
            cu = row.get(ten) or (0 if ten == "xoay" else None)
            if not _giong(cu, value):
                truoc = thay.get("cu") or (0 if ten == "xoay" else None)
                if not _giong(cu, truoc):
                    raise _lech(cu)
                row[ten] = value
            out[ten] = {"ok": True, "gia_tri": value}
        except _Loi as exc:
            out[ten] = exc.ket_qua
    return {"ok": True, "o": out}


def _them_anh(folder: str, h: dict, op: dict) -> dict:
    from modules.baocao_ktnl import anh

    if not isinstance(op.get("ma"), str):
        raise _sai("Thiếu mã ảnh.")
    try:
        row = anh.dat_anh(folder, h, op["ma"], op.get("muc"))
    except ho_so.HoSoError as exc:
        raise _sai(str(exc)) from exc
    return {"ok": True, "gia_tri": dict(row)}


def _bo_anh(h: dict, op: dict) -> dict:
    from modules.baocao_ktnl import anh

    row = next((a for a in h["anh"] if a.get("file") == op.get("file")), None)
    if row is None:
        return {"ok": True}
    if op.get("cu") and row.get("muc") != op.get("cu"):
        raise _lech(row.get("muc"))
    anh.bo_anh(h, row["file"])
    return {"ok": True}


def _lo_thao_tac(sua) -> list:
    if not isinstance(sua, list) or len(sua) > MAX_THAO_TAC:
        raise kho.sai(f"'sua' phải là danh sách tối đa {MAX_THAO_TAC} thao tác.")
    return sua


def sua_ho_so(folder: str, sua) -> dict:
    """Áp cả lô trong một khoá ghi; thao tác lỗi không cản thao tác khác."""
    sua = _lo_thao_tac(sua)
    lam = {"dat": lambda h, op: _dat(folder, h, op), "dat_hang": _dat_hang,
           "them_hang": _them_hang, "xoa_hang": _xoa_hang, "dat_anh": _dat_anh,
           "them_anh": lambda h, op: _them_anh(folder, h, op), "bo_anh": _bo_anh}
    out = []
    with viec.khoa_ghi(folder):
        h = ho_so.doc(folder)
        viec.cap_nhat_vet(h)
        truoc = copy.deepcopy(h)
        so_yc = viec.duong(folder, "viec", "yeu-cau.json")
        da_lam, them_moi = viec.doc_file(so_yc, {}), False
        for op in sua:
            try:
                ham = lam.get(op.get("op")) if isinstance(op, dict) \
                    and isinstance(op.get("op"), str) else None
                if ham is None:
                    raise _sai("Thao tác không hợp lệ.")
                yc = op.get("yc") if op["op"] == "them_hang" else None
                yc = yc[:64] if isinstance(yc, str) else None
                if yc and yc in da_lam:             # gửi lại: không thêm dòng nữa
                    out.append(da_lam[yc])
                    continue
                out.append(ham(h, op))
                if yc:
                    da_lam[yc], them_moi = out[-1], True
            except _Loi as exc:
                out.append(exc.ket_qua)
            except (TypeError, ValueError, AttributeError, KeyError):
                out.append(_sai("Thao tác không hợp lệ.").ket_qua)
        viec.cap_nhat_vet(h)
        if h != truoc:
            ho_so.ghi(folder, h)
        if them_moi:
            viec.ghi_file(so_yc, dict(list(da_lam.items())[-MAX_YEU_CAU:]))
        ban = kho.phien_ban(folder)
    return {"phien_ban": ban, "ket_qua": out}


# ── cần xem, nội dung, kết quả ──

def xem_can_xem(folder: str) -> dict:
    h = ho_so.doc(folder)
    ten = _ten_tep(folder)
    out = []
    for m in viec.can_xem_con_lai(folder):
        khoa = str(m.get("khoa"))
        out.append({"id": m["id"], "khoa": khoa, "nhan": bieu_mau.nhan(khoa),
                    "loai": m.get("loai"), "gia_tri": m.get("gia_tri"), "cu": m.get("cu"),
                    "trich_dan": m.get("trich_dan") or "", "tep": ten(m.get("nguon")),
                    "ly_do": kho.sach_loi(m.get("ly_do") or "", folder),
                    "nhan_duoc": viec.nhan_duoc(h, m), "toi": bieu_mau.toi(khoa)})
    return {"muc": out}


def quyet(folder: str, id_muc, nhan) -> dict:
    if not isinstance(id_muc, str) or not isinstance(nhan, bool):
        raise kho.sai("Thiếu 'id' hoặc 'nhan'.")
    try:
        viec.quyet_can_xem(folder, id_muc, nhan)
    except viec.KhongCoMuc as exc:
        raise kho.khong_co("Mục này không còn.") from exc
    except viec.KhongNhanDuoc as exc:
        raise kho.LoiApi("lech", "Không nhận được: ô đã đổi hoặc phải tự nhập vào bảng.",
                         409) from exc
    return {"ok": True, "phien_ban": kho.phien_ban(folder)}


def _cach(h: dict, khoa: str):
    entry = (h.get("vet") or {}).get(khoa)
    if viec.la_may(h, khoa):
        return entry.get("cach")
    return "nguoi" if entry else None


def noi_dung(folder: str) -> dict:
    """Bản nháp đã lưu cùng chữ, ảnh đang có; không dựng nháp trong yêu cầu."""
    from modules.baocao_ktnl import can_bang, ghep, nguon, viet

    ban = kho.phien_ban(folder)
    h = ho_so.doc(folder)
    saved = ghep.nhap_da_luu(folder)
    muc, thieu, gop, canh_bao = [], [], "", []
    if saved:
        kq, con_dung = saved
        for m in kq.muc:
            sid = m["id"]
            key = f"van_ban.{sid}"
            chu = (h.get("van_ban") or {}).get(sid)
            chu = chu if str(chu or "").strip() else None
            may = chu is not None and viec.la_may(h, key)
            muc.append({
                "id": sid, "tieu_de": m["tieu_de"], "nhom": m["nhom"], "mac_dinh": m["chu"],
                "chu": chu, "cach": "ai" if may else ("nguoi" if chu else None),
                "cu": may and h["vet"][key].get("sig") != m["sig"],
                "giu_cho": chu is None and bool(m.get("giu_cho")),
                "ai_duoc": sid in viet.HUONG_DAN and bool(m.get("facts"))
                and (chu is None or may)})
        khac, gop = can_bang.gop_thieu(kq.thieu)
        thieu = [{"khoa": t.khoa, "nhan": t.nhan, "vi_tri": t.vi_tri, "toi": bieu_mau.toi(t.khoa)}
                 for t in khac]
        canh_bao = [kho.sach_loi(c, folder) for c in kq.canh_bao]
    anh = [{"file": a.get("file"), "muc": a.get("muc"), "chu_thich": a.get("chu_thich"),
            "xoay": a.get("xoay") or 0, "thu_tu": a.get("thu_tu"),
            "cach": _cach(h, f"anh[{a.get('file')}]")}
           for a in h.get("anh") or [] if isinstance(a, dict)]
    dat = {a["file"] for a in anh}
    chua = [{"ma": t["ma"], "file": t["duong_dan"], "ten": posixpath.basename(t["duong_dan"])}
            for t in nguon.tep_ai(folder)
            if t["loai"] == "anh" and not t.get("trung_voi") and t["duong_dan"] not in dat
            and f"anh/chuyen/{t['ma']}.jpg" not in dat]
    da_doc = bool(h.get("vet") or h.get("da_nap")) \
        or os.path.isfile(viec.duong(folder, "viec", "da-doc.json"))
    return {"co": bool(saved), "cu": bool(saved) and not saved[1], "da_doc": da_doc,
            "phien_ban": ban, "muc": muc,
            "anh": anh, "anh_chua_dat": chua, "thieu": thieu, "thieu_gop": gop,
            "canh_bao": canh_bao, "gp_cu": _gp_cu(folder, h)}


def ket_qua(folder: str) -> dict | None:
    data = viec.doc_file(viec.duong(folder, "viec", "ket-qua.json"), {})
    if not data:
        return None
    ban = data.pop("phien_ban", None)
    return {**data, "cu": ban != kho.phien_ban(folder)}


# ── lấy phần lặp lại từ dự án khác ──

_BANG_CHUNG = ("kiem_toan_vien", "thiet_bi_do")


def lay_tu(folder: str, nguon_folder: str) -> dict:
    """
    Chép đơn vị tư vấn vào các ô đang trống, kiểm toán viên và thiết bị đo vào bảng đang trống.
    Không đè giá trị đã có.
    """
    if os.path.samefile(folder, nguon_folder):
        raise kho.sai("Hãy chọn một dự án khác dự án đang mở.")
    cu = ho_so.doc(nguon_folder)
    so = {"don_vi_tu_van": 0, **{ds: 0 for ds in _BANG_CHUNG}}

    def co_chu(row) -> bool:
        return isinstance(row, dict) and any(_trong(v) is not None for v in row.values())

    with viec.khoa_ghi(folder):
        h = ho_so.doc(folder)
        viec.cap_nhat_vet(h)
        dich = h.get("don_vi_tu_van")
        if not isinstance(dich, dict):
            dich = h["don_vi_tu_van"] = {}
        for ten in ho_so._DOI_TUONG["don_vi_tu_van"]:
            value = (cu.get("don_vi_tu_van") or {}).get(ten)
            if _trong(value) is not None and _trong(dich.get(ten)) is None:
                dich[ten] = value
                so["don_vi_tu_van"] += 1
        for ds in _BANG_CHUNG:
            rows = [{k: v for k, v in r.items() if k in ho_so._DANH_SACH[ds]}
                    for r in cu.get(ds) or [] if co_chu(r)]
            if rows and not any(co_chu(r) for r in h.get(ds) or []):
                h[ds] = rows
                so[ds] = len(rows)
        if any(so.values()):
            viec.cap_nhat_vet(h)
            ho_so.ghi(folder, h)
        ban = kho.phien_ban(folder)
    return {"ok": True, "da_lay": so, "phien_ban": ban}


# ── điền sẵn "Thông tin chung" của giải pháp từ số liệu của dự án ──

# (mẫu tên không dấu, ô giá, ô lượng năm cơ sở, đơn vị của ô)
_NHIEN_LIEU = (
    (r"(khi )?lpg|khi (hoa long|dau mo hoa long)( \(?lpg\)?)?", "D10", "D29", "kg"),
    (r"(dau )?(do|diesel)|dau diesel \(?do\)?", "D11", "D30", "lit"),
    (r"(dau )?fo|dau mazut( \(?fo\)?)?", "D12", "D31", "kg"),
    (r"than coc", "D13", "D32", "kg"),
    (r"than cam (loai )?1 ?[,-]? ?2", "D14", "D33", "kg"),
    (r"than cam (loai )?3 ?[,-]? ?4", "D15", "D34", "kg"),
    (r"than cam (loai )?5 ?[,-]? ?6", "D16", "D35", "kg"),
    (r"khi (tu nhien|thien nhien)( \(?(cng|lng)\)?)?|cng", "D17", "D36", "m3"),
)
# đơn vị của file -> hệ số sang đơn vị của ô; không có trong bảng thì để trống
_DOI_DON_VI = {"kg": {"kg": 1, "tan": 1000}, "lit": {"lit": 1, "l": 1, "m3": 1000},
               "m3": {"m3": 1, "nm3": 1, "sm3": 1}}
_VAN_PHONG = re.compile(r"van phong|hanh chinh")


def _khong_dau(text) -> str:
    from modules.baocao_ktnl import du_kien

    return " ".join(du_kien.khong_dau(str(text or "").replace("³", "3")).split())


def _tong_nam(series, period, du_thang: bool) -> tuple[float | None, float | None]:
    """(lượng cả năm, giá bình quân VNĐ mỗi đơn vị của file); không chắc thì None."""
    from modules.ktnl.vnnum import is_num

    qty, cost, thieu_gia = [], [], False
    for month in period.months:
        q, c = series.qty.get((period.label, month)), series.cost.get((period.label, month))
        if not is_num(q):
            if du_thang:
                return None, None
            continue
        qty.append(q)
        if is_num(c):
            cost.append(c)
        elif q:
            thieu_gia = True
    tong = float(sum(qty))
    if tong <= 0:
        return None, None
    gia = sum(cost) * 1e6 / tong if cost and not thieu_gia and sum(cost) > 0 else None
    return tong, gia


def _thieu_thang(series, period) -> str:
    from modules.ktnl.vnnum import is_num

    thieu = [str(m) for m in period.months if not is_num(series.qty.get((period.label, m)))]
    return f" (thiếu tháng {', '.join(thieu)})" if thieu else ""


@functools.lru_cache(maxsize=8)
def _so_dlnl(path: str, _mtime: int, _size: int, nam: int | None) -> tuple:
    """(năm lấy số, {ô: số}, ô nhiên liệu file có dùng, {ô: tháng thiếu}) từ Excel năng lượng."""
    from modules.baocao_ktnl import ghep
    from modules.ktnl.loader_dlnl import load_dlnl

    try:
        data = load_dlnl(path, strict=True)
        ghep._chuan_dien(data)
    except Exception:                       # noqa: BLE001 - file hỏng thì không điền sẵn
        return None, {}, (), {}
    period = next((p for p in data.periods if p.year == nam and not p.partial), None) \
        or data.base_period
    if period is None or period.partial:
        return None, {}, (), {}
    so, dung, trung, thieu = {}, set(), set(), {}
    for series in data.fuels:
        ten, don_vi = _khong_dau(series.name), _khong_dau(series.unit)
        if ten == "dien":
            luong, gia = _tong_nam(series, period, du_thang=True)
            if don_vi == "kwh" and (ghi_chu := _thieu_thang(series, period)):
                thieu.update(D28=ghi_chu, D9=ghi_chu)
            if don_vi == "kwh" and luong is not None:
                so["D28"] = round(luong, 2)
                if gia is not None:
                    so["D9"] = round(gia)
            continue
        for mau, o_gia, o_luong, dich in _NHIEN_LIEU:
            if not re.fullmatch(mau, ten):
                continue
            luong, gia = _tong_nam(series, period, du_thang=False)
            if luong is None:
                break
            if o_luong in dung:
                trung.update((o_gia, o_luong))      # hai dòng cùng một nhiên liệu: để người nhập
            dung.update((o_gia, o_luong))
            if ghi_chu := _thieu_thang(series, period):
                thieu.update(dict.fromkeys((o_gia, o_luong), ghi_chu))
            he_so = _DOI_DON_VI[dich].get(don_vi)
            if he_so:
                so[o_luong] = round(luong * he_so, 2)
                if gia is not None:
                    so[o_gia] = round(gia / he_so)
            break
    return period.year, {k: v for k, v in so.items() if k not in trung}, tuple(sorted(dung)), thieu


def _che_do_san_xuat(h: dict) -> dict:
    """Số ngày, số giờ khi mọi khu vực không phải văn phòng cùng một con số."""
    rows = [r for r in h.get("van_hanh") or [] if isinstance(r, dict)
            and not _VAN_PHONG.search(_khong_dau(r.get("khu_vuc")))]
    so = {}
    for truong, o in (("ngay_nam", "D106"), ("gio_ngay", "D107")):
        values = [r.get(truong) for r in rows]
        if values and None not in values and len(set(values)) == 1 and values[0] > 0:
            so[o] = values[0]
    return so


def _dien_san(folder: str, h: dict) -> tuple[dict, dict, set]:
    """({ô: số điền sẵn}, {ô: nguồn}, ô nhiên liệu cơ sở có dùng). Không có số ví dụ nào ở đây."""
    from modules.ktnl.vnnum import is_num

    so, nguon_so, dung = {}, {}, set()
    tt = h.get("thong_tin_chung") or {}
    rel = (h.get("tep") or {}).get("dlnl")
    if rel:
        try:
            path = ho_so.duong_dan_trong(folder, rel)
            st = os.stat(path)
        except (OSError, ho_so.HoSoError):
            st = None
        if st:
            found = re.search(r"(19|20)\d{2}", str(tt.get("nam_co_so") or ""))
            nam, values, o_dung, thieu = _so_dlnl(path, st.st_mtime_ns, st.st_size,
                                                  int(found.group(0)) if found else None)
            so.update(values)
            dung.update(o_dung)
            tu = f"từ Excel năng lượng, năm {nam}"
            nguon_so.update({k: tu + thieu.get(k, "") for k in values})
            # ô không điền được vì thiếu tháng thì vẫn nói lý do
            nguon_so.update({k: f"chưa điền {tu}{v}" for k, v in thieu.items()
                             if k not in values})
    rate = tt.get("ty_gia_usd")
    if is_num(rate) and rate > 0:
        so["D6"], nguon_so["D6"] = rate, "từ hồ sơ, mục Tỷ giá USD"
    che_do = _che_do_san_xuat(h)
    so.update(che_do)
    nguon_so.update(dict.fromkeys(che_do, "từ hồ sơ, bảng Vận hành"))
    return so, nguon_so, dung


def _chung_dung(state: dict, san: dict) -> dict:
    """Số đang dùng: người đã sửa thì giữ (kể cả đã xoá trống), chưa sửa thì số điền sẵn."""
    return {k: v for k, v in {**san, **state["chung"]}.items() if v is not None}


# ── giải pháp ──

_BIEN_TAN = {"có": True, "1": True, "x": True, "đã lắp": True, "không": False, "0": False,
             "chưa": False}


def _duong_thu_vien() -> dict:
    """Đường dẫn tuyệt đối: việc nền có thể đang đổi thư mục làm việc của tiến trình."""
    from modules.baocao_ktnl import ghep
    from modules.ktnl import catalog, gp_workbook

    return {"catalog_path": os.path.join(ghep._GOC, catalog.CATALOG_PATH),
            "calc_dir": os.path.join(ghep._GOC, gp_workbook.CALC_DIR)}


def _thu_muc_vien() -> dict:
    from modules.ktnl import catalog

    path = _duong_thu_vien()["catalog_path"]
    return {e["id"]: e for e in catalog.load_catalog(path).get("solutions", [])}


def _bien_tan(value):
    if value is None or isinstance(value, bool):
        return value
    text = str(int(value) if isinstance(value, float) and value.is_integer() else value)
    return _BIEN_TAN.get(ho_so._chuan(text))


def _goi_y(h: dict) -> dict:
    from modules.ktnl import gp_suggest

    ban = copy.deepcopy(h)
    for row in ban.get("thiet_bi") or []:
        if isinstance(row, dict):
            row["bien_tan"] = _bien_tan(row.get("bien_tan"))
    return gp_suggest.suggest(ban, **_duong_thu_vien())


def _file_gp(folder: str) -> str:
    return viec.duong(folder, "viec", "giai-phap.json")


def _trang_thai_gp(folder: str) -> dict:
    data = viec.doc_file(_file_gp(folder), {})
    return {"gp": data.get("gp") or {}, "thu_tu": data.get("thu_tu") or [],
            "chung": data.get("chung") or {}, "da_tinh": data.get("da_tinh")}


def _da_chon(state: dict) -> list:
    """Giải pháp nội vi luôn đứng đầu, không bỏ được; sau đó theo thứ tự người chọn."""
    from modules.ktnl.loader_gp import GP1_ID

    return [GP1_ID] + [s for s in state["thu_tu"]
                       if s != GP1_ID and (state["gp"].get(s) or {}).get("chon")]


def _muc_cua(state: dict, sid: str, goi_y: dict) -> dict:
    """Nhóm và số đã nhập; chưa từng lưu số thì điền sẵn theo gợi ý."""
    from modules.ktnl.loader_gp import GP1_ID

    muc = state["gp"].get(sid) or {}
    nhap = muc.get("nhap")
    if nhap is None:
        nhap = dict((goi_y.get(sid) or {}).get("nhap") or {})
    return {"nhom": muc.get("nhom") or (1 if sid == GP1_ID else 2), "nhap": nhap}


def _chon_day_du(state: dict, sid: str, goi_y: dict) -> dict:
    from modules.ktnl import gp_engine

    schema = gp_engine.input_schema(sid, **_duong_thu_vien())
    return {"id": sid, "ten": schema["ten"], **_muc_cua(state, sid, goi_y), "o": schema["o"]}


def _theo_id(goi: dict) -> dict:
    return {g["id"]: g for g in goi["giai_phap"]}


def _lua_chon(state: dict, goi_y: dict) -> list:
    return [{"id": sid, **_muc_cua(state, sid, goi_y)} for sid in _da_chon(state)]


def _dau_vao(state: dict, goi_y: dict, chung: dict, ten: str) -> str:
    text = json.dumps([_lua_chon(state, goi_y), chung, ten], ensure_ascii=False,
                      sort_keys=True)
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def _ten_co_so(h: dict) -> str:
    return (h.get("thong_tin_chung") or {}).get("ten") or ""


def _gp_cu(folder: str, h: dict) -> bool:
    """File giải pháp công cụ tính đang dùng nhưng số liệu đã đổi sau đó."""
    if (h.get("tep") or {}).get("gp") != kho.FILE_GP:
        return False
    goi_y = _theo_id(_goi_y(h))
    state = _trang_thai_gp(folder)
    chung = _chung_dung(state, _dien_san(folder, h)[0])
    return state["da_tinh"] != _dau_vao(state, goi_y, chung, _ten_co_so(h))


def xem_giai_phap(folder: str) -> dict:
    from modules.ktnl import gp_engine
    from modules.ktnl.loader_gp import GP1_ID

    h = ho_so.doc(folder)
    goi = _goi_y(h)
    goi_y = _theo_id(goi)
    state = _trang_thai_gp(folder)
    thu_vien_ = _thu_muc_vien()
    keys = ("id", "ten", "nhom_danh_muc", "muc", "thiet_bi", "ly_do", "can_xac_nhan", "thay_the",
            "than_trong", "thieu")
    chung = gp_engine.info_schema(calc_dir=_duong_thu_vien()["calc_dir"])["o"]
    dung = h["tep"].get("gp")
    san, nguon_so, o_dung = _dien_san(folder, h)
    nhap_chung = _chung_dung(state, san)
    # nhiên liệu cơ sở không dùng và chưa nhập gì thì trang gộp lại
    khac = [o for _mau, o_gia, o_luong, _dv in _NHIEN_LIEU
            if not {o_gia, o_luong} & (o_dung | set(nhap_chung)) for o in (o_gia, o_luong)]
    co = os.path.isfile(os.path.join(folder, *kho.FILE_GP.split("/")))
    return {
        "goi_y": [{k: g[k] for k in keys} for g in goi["giai_phap"]],
        "khong_phu_hop": [{"id": r["id"], "ten": (thu_vien_.get(r["id"]) or {}).get("name", r["id"]),
                           "ly_do": r["ly_do"]} for r in goi["khong_phu_hop"]],
        "canh_bao": goi["canh_bao"],
        "chon": [_chon_day_du(state, sid, goi_y) for sid in _da_chon(state)
                 if sid == GP1_ID or sid in thu_vien_],
        "chung": {"nhap": nhap_chung, "o": chung, "khac": khac,
                  "nguon": {k: v for k, v in nguon_so.items() if k not in state["chung"]}},
        "noi_vi": GP1_ID,
        "tep_gp": {"dang_dung": dung, "la_file_tinh": dung == kho.FILE_GP,
                   "file_tinh": {"co": co,
                                 "cu": co and state["da_tinh"] != _dau_vao(
                                     state, goi_y, nhap_chung, _ten_co_so(h))}}}


def thu_vien(q: str) -> dict:
    from modules.ktnl import catalog

    found = catalog.search(str(q)[:200], limit=50, path=_duong_thu_vien()["catalog_path"])
    return {"giai_phap": [{"id": e["id"], "ten": e.get("name", ""),
                           "nhom_danh_muc": e.get("category_name") or ""} for e in found]}


def _so_nhap(value):
    """Số người nhập cho một ô giải pháp; trống là None."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, str):
        try:
            value = doc_so(value)
        except ValueError as exc:
            raise _sai(str(exc)) from exc
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not abs(value) < 1e15:
        raise _sai("Giá trị phải là số.")
    return value


def _op_giai_phap(state: dict, op: dict, goi_y: dict, thu_vien_: dict, san: dict) -> dict:
    from modules.ktnl import gp_engine, gp_workbook
    from modules.ktnl.loader_gp import GP1_ID

    loai = op.get("op")
    if loai == "chung":
        o = op.get("o")
        schema = gp_engine.info_schema(calc_dir=_duong_thu_vien()["calc_dir"])["o"]
        if o not in [x["o"] for x in schema]:
            raise _sai("Không có ô thông tin chung này.")
        value, cu = _so_nhap(op.get("gia_tri")), _chung_dung(state, san).get(o)
        if cu != value:
            if cu != op.get("cu"):
                raise _lech(cu)
            if value is None and o not in san:
                state["chung"].pop(o, None)
            else:
                state["chung"][o] = value
        return {"ok": True, "gia_tri": value}
    sid = op.get("id")
    if not isinstance(sid, str) or not (sid == GP1_ID or sid in thu_vien_):
        raise _sai("Không có giải pháp này trong thư viện.")
    chon = sid in _da_chon(state)
    if loai == "chon":
        value = op.get("gia_tri")
        if not isinstance(value, bool):
            raise _sai("Thiếu giá trị chọn.")
        if sid == GP1_ID and not value:
            raise _sai("Giải pháp quản lý nội vi luôn có trong báo cáo.")
        if value != chon:
            if op.get("cu") is not None and bool(op.get("cu")) != chon:
                raise _lech(chon)
            if value and len(_da_chon(state)) >= gp_workbook.MAX_IDS:
                raise _sai(f"Chỉ chọn được tối đa {gp_workbook.MAX_IDS} giải pháp.")
            muc = state["gp"].setdefault(sid, {})
            muc.update(_muc_cua(state, sid, goi_y), chon=value)
            if sid in state["thu_tu"]:
                state["thu_tu"].remove(sid)
            state["thu_tu"].append(sid)
        out = {"ok": True, "gia_tri": value}
        if value:
            out["chon"] = _chon_day_du(state, sid, goi_y)
        return out
    if loai not in ("nhom", "o"):
        raise _sai("Thao tác không hợp lệ.")
    if not chon:
        raise _lech(error="Giải pháp này không còn được chọn.")
    hien = _muc_cua(state, sid, goi_y)
    if loai == "nhom":
        value, cu = op.get("gia_tri"), hien["nhom"]
        if type(value) is not int or value not in (1, 2, 3):
            raise _sai("Nhóm giải pháp phải là 1, 2 hoặc 3.")
        if cu != value:
            if op.get("cu") != cu:
                raise _lech(cu)
            hien["nhom"] = value
    else:
        o = op.get("o")
        if o not in [x["o"] for x in gp_engine.input_schema(sid, **_duong_thu_vien())["o"]]:
            raise _sai("Không phải ô nhập của giải pháp này.")
        value, cu = _so_nhap(op.get("gia_tri")), hien["nhap"].get(o)
        if cu != value:
            if cu != op.get("cu"):
                raise _lech(cu)
            if value is None:
                hien["nhap"].pop(o, None)
            else:
                hien["nhap"][o] = value
    state["gp"].setdefault(sid, {}).update(hien)
    return {"ok": True, "gia_tri": value}


def sua_giai_phap(folder: str, lo) -> dict:
    lo = _lo_thao_tac(lo)
    h = ho_so.doc(folder)
    goi_y = _theo_id(_goi_y(h))
    san = _dien_san(folder, h)[0]
    thu_vien_ = _thu_muc_vien()
    out = []
    with viec.khoa_ghi(folder):
        state = _trang_thai_gp(folder)
        truoc = copy.deepcopy(state)
        for op in lo:
            try:
                if not isinstance(op, dict):
                    raise _sai("Thao tác không hợp lệ.")
                out.append(_op_giai_phap(state, op, goi_y, thu_vien_, san))
            except _Loi as exc:
                out.append(exc.ket_qua)
            except (TypeError, ValueError, AttributeError, KeyError):
                out.append(_sai("Thao tác không hợp lệ.").ket_qua)
        if state != truoc:
            viec.ghi_file(_file_gp(folder), state)
    return {"phien_ban": kho.phien_ban(folder), "ket_qua": out}


def _tinh(folder: str, out_path: str | None = None) -> tuple[dict, str]:
    """(kết quả trả cho trang, dấu của dữ liệu đã đem tính)."""
    from modules.ktnl import gp_engine

    h = ho_so.doc(folder)
    goi_y = _theo_id(_goi_y(h))
    state = _trang_thai_gp(folder)
    thu_vien_ = _thu_muc_vien()
    from modules.ktnl.loader_gp import GP1_ID

    state["thu_tu"] = [s for s in state["thu_tu"] if s == GP1_ID or s in thu_vien_]
    chung = _chung_dung(state, _dien_san(folder, h)[0])
    kq = gp_engine.compute(_lua_chon(state, goi_y), chung, out_path,
                           company=_ten_co_so(h), **_duong_thu_vien())
    keys = ("id", "ten", "nhom", "du", "thieu", "con_vi_du", "loi", "ket_qua")
    return ({"du": kq["du"], "giai_phap": [{k: g[k] for k in keys} for g in kq["giai_phap"]],
             "chung": kq["thong_tin_chung"]}, _dau_vao(state, goi_y, chung, _ten_co_so(h)))


def tinh(folder: str) -> dict:
    return _tinh(folder)[0]


def ghi_giai_phap(folder: str, dung: bool) -> dict:
    """
    Ghi Excel giải pháp của dự án. Giải pháp nội vi luôn có và không chặn việc ghi;
    giải pháp người chọn mà chưa đủ số liệu thì không ghi.
    """
    from modules.ktnl.loader_gp import GP1_ID

    tam_dir = viec.duong(folder, "viec", "tam")
    os.makedirs(tam_dir, exist_ok=True)
    tam = os.path.join(tam_dir, f"gp-{secrets.token_hex(6)}.xlsx")
    dich = viec.duong(folder, *kho.FILE_GP.split("/"))
    try:
        kq, dau = _tinh(folder, tam)
        if any(not g["du"] for g in kq["giai_phap"] if g["id"] != GP1_ID) or kq["chung"]["loi"]:
            raise kho.LoiApi("chua_du", "Có giải pháp đã chọn chưa đủ số liệu.", 422,
                             giai_phap=kq["giai_phap"], chung=kq["chung"])
        with viec.khoa_ghi(folder):
            os.makedirs(os.path.dirname(dich), exist_ok=True)
            try:
                os.replace(tam, dich)
            except PermissionError as exc:
                raise kho.LoiApi("ban", "Hãy đóng file Excel giải pháp rồi thử lại.", 409) from exc
            state = _trang_thai_gp(folder)
            state["da_tinh"] = dau
            viec.ghi_file(_file_gp(folder), state)
            h = ho_so.doc(folder)
            viec.cap_nhat_vet(h)
            dang_dung = dung or h["tep"].get("gp") in (None, "", kho.FILE_GP)
            if dang_dung:
                # không ghi vết máy để lần quét sau không gỡ
                h["tep"]["gp"] = kho.FILE_GP
                h["vet"].pop("tep.gp", None)
                ho_so.ghi(folder, h)
    finally:
        if os.path.exists(tam):
            os.unlink(tam)
    return {"file": kho.FILE_GP, "dang_dung": dang_dung, "phien_ban": kho.phien_ban(folder)}

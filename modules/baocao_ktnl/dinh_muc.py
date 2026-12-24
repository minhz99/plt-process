"""Định mức tiêu hao năng lượng theo ngành: tra, tính SEC, đánh giá và viết mục so sánh."""
from __future__ import annotations

import functools
import json
import os
import re
from dataclasses import dataclass, field

from modules.baocao_ktnl import mau_cau
from modules.ktnl.docx_kit import C, TableSpec, num_cell, text_cell
from modules.ktnl.vnnum import is_num, norm_text, vn_num

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                     "static", "ktnl-template", "dinh_muc_sec.json")
# đổi đơn vị vật lý, không phải hệ số quy đổi của thông tư
_MJ_KWH = 3.6
_KHOI_LUONG = {"kg": 1.0, "tấn": 1000.0, "tan": 1000.0}
_THE_TICH = {"lít": 1.0, "lit": 1.0, "l": 1.0, "1000 lít": 1000.0, "m3": 1000.0}
_CHUA_CO = ("benh_vien", "toa_nha")


@dataclass
class Dong:
    i: int
    ma: str
    ten: str
    sec: float | None = None
    nguon_sec: str | None = None        # "nhap" | "tinh" | "dlnl"
    dinh_muc: float | None = None
    don_vi: str = ""
    chenh_pct: float | None = None
    so_hieu: str = ""
    giai_doan: str = ""
    danh_gia: str = "Chưa đánh giá"
    thieu: list = field(default_factory=list)       # (khoá, nhãn)
    ghi_chu: str = ""
    chua_co: bool = False               # ngành chưa có định mức
    tham_khao: bool = False             # định mức chỉ để tham khảo
    thieu_quy_mo: bool = False          # mục tra theo quy mô mà chưa nhập quy mô
    ngoai_quy_mo: bool = False          # quy mô ngoài phạm vi của thông tư


def du_lieu() -> dict:
    with open(_PATH, encoding="utf-8") as f:
        return json.load(f)


def _muc_theo_ma(data: dict, ma: str) -> dict | None:
    return next((m for m in data["muc"] if m["id"] == ma), None)


def lua_chon() -> list[list[str]]:
    data = du_lieu()
    out = [[m["id"], f"{m['nganh']} - {m['san_pham']} ({m['don_vi']})"] for m in data["muc"]]
    return out + [[n["id"], f"{n['ten']} - chưa có định mức"] for n in data["nganh_chua_co"]]


def _trong_khoang(k: dict, v: float) -> bool:
    tu, den = k.get("tu"), k.get("den")
    if tu is not None and (v < tu or (v == tu and not k.get("gom_tu"))):
        return False
    return den is None or v < den or (v == den and bool(k.get("gom_den")))


def _ten_giai_doan(g: dict) -> str:
    tu, den = g.get("tu_nam"), g.get("den_nam")
    if tu and den:
        return f"{tu}-{den}"
    if den:
        return f"đến {den}"
    return f"từ {tu}" if tu else ""


def tra(ma: str, quy_mo: float | None, nam: int | None) -> dict:
    """Định mức của một mục theo quy mô và năm của số liệu."""
    data = du_lieu()
    out = {"tinh_trang": "la", "gia_tri": None, "don_vi": "", "tham_khao": False,
           "giai_doan": "", "so_hieu": "", "ghi_chu": ""}
    if any(n["id"] == ma for n in data["nganh_chua_co"]):
        return {**out, "tinh_trang": "nganh_chua_co"}
    muc = _muc_theo_ma(data, ma)
    if muc is None:
        return out
    out.update(don_vi=muc["don_vi"], so_hieu=data["thong_tu"][muc["thong_tu"]]["so_hieu"],
               ghi_chu=muc.get("ghi_chu") or "")
    if muc.get("quy_mo"):
        if not is_num(quy_mo):
            thieu = "chua_xac_nhan" if muc["trang_thai"] == "chua_xac_nhan" else "thieu_quy_mo"
            return {**out, "tinh_trang": thieu}
        khoang = next((k for k in muc["khoang"] if _trong_khoang(k, quy_mo)), None)
        if khoang is None:
            return {**out, "tinh_trang": "khong_ap_dung"}
    else:
        khoang = muc["khoang"][0]
    if muc["trang_thai"] == "chua_xac_nhan":
        return {**out, "tinh_trang": "chua_xac_nhan"}
    stages = khoang["giai_doan"]
    bounded = any(g.get("tu_nam") or g.get("den_nam") for g in stages)
    if bounded and nam is None:
        return {**out, "tinh_trang": "thieu_nam"}
    stage = next((g for g in stages if not bounded
                  or ((g.get("tu_nam") or nam) <= nam <= (g.get("den_nam") or nam))), None)
    ngoai = stage is None
    if ngoai:
        stage = stages[0] if nam < (stages[0].get("tu_nam") or nam) else stages[-1]
    return {**out, "tinh_trang": "co", "gia_tri": stage["gia_tri"],
            "tham_khao": ngoai or muc["trang_thai"] == "tham_khao",
            "giai_doan": _ten_giai_doan(stage)}


def sec_dong(row: dict, muc: dict) -> tuple[float | None, list[str]]:
    """(SEC của một dòng, các trường còn thiếu)."""
    if is_num(row.get("sec_thuc_te")):
        return float(row["sec_thuc_te"]), []
    don_vi = muc["don_vi"]
    if not don_vi.startswith(("MJ", "kWh")):        # kOE: chưa có hệ số đã kiểm
        return None, ["sec_thuc_te"]
    thieu = [k for k in ("san_luong_qd", "dien_kwh", "nhiet_mj") if not is_num(row.get(k))]
    sl = row.get("san_luong_qd")
    if is_num(sl) and sl <= 0:
        thieu.insert(0, "san_luong_qd")
    if thieu:
        return None, thieu
    dien, nhiet = row["dien_kwh"], row["nhiet_mj"]
    if don_vi.startswith("MJ"):
        return (dien * _MJ_KWH + nhiet) / sl, []
    return (dien + nhiet / _MJ_KWH) / sl, []


def _dv(text) -> str:
    return norm_text(text if isinstance(text, str) else "").lower().replace("³", "3")


def _doi(luong: float, tu: str, den: str) -> float | None:
    """Đổi giữa các đơn vị cùng đại lượng; khác đại lượng thì None."""
    tu, den = tu.lower(), den.lower()
    if tu == den:
        return luong
    if tu == "mwh" and den == "kwh":
        return luong * 1000
    for bang in (_KHOI_LUONG, _THE_TICH):
        if tu in bang and den in bang:
            return luong * bang[tu] / bang[den]
    return None


def sec_tu_dlnl(muc: dict, dlnl, ky) -> tuple[float | None, str]:
    """(SEC lấy từ Excel DLNL, lý do không lấy được). Chỉ lấy khi mọi thứ chắc chắn."""
    from modules.baocao_ktnl.doi_chieu import TEN_DIEN
    from modules.ktnl.gen_dlnl import WATER_NAMES

    if muc["pham_vi"] != "toan_co_so":
        return None, "định mức theo công đoạn, số toàn cơ sở không dùng được"
    if muc.get("can_quy_doi"):
        return None, "sản lượng phải quy đổi theo hệ số sản phẩm"
    if dlnl is None or ky is None:
        return None, "chưa có Excel DLNL"
    if ky.partial or len(ky.months) != 12:
        return None, "kỳ số liệu không đủ 12 tháng"
    don_vi = muc["don_vi"]
    if not don_vi.startswith(("MJ/", "kWh/")):
        return None, f"chưa có hệ số quy đổi cho đơn vị {don_vi}"
    nang_luong, _, mau = don_vi.partition("/")
    product = [dlnl.product_month.get((ky.label, m)) for m in ky.months]
    if not all(is_num(v) for v in product):
        return None, "sản lượng không đủ 12 tháng"
    san_luong = _doi(sum(product), _dv(dlnl.product_unit), "1000 lít" if mau == "1000 lít"
                     else _dv(mau))
    if not san_luong or san_luong <= 0:
        return None, f"đơn vị sản lượng '{dlnl.product_unit}' không đổi chắc chắn được sang {mau}"
    fuels = [s for s in dlnl.active_fuels() if s.name.strip().lower() not in WATER_NAMES]
    dien = [s for s in fuels if norm_text(s.name).lower() in TEN_DIEN]
    if len(dien) != 1 or not all(is_num(dien[0].qty.get((ky.label, m))) for m in ky.months):
        return None, "điện không đủ 12 tháng"
    data = du_lieu()
    he_so = data["thong_tu"][muc["thong_tu"]]["he_so"]
    chi_dien = nang_luong == "kWh" and len(fuels) == 1
    tong = 0.0
    for s in fuels:
        qty = s.year_sum(ky)
        if not is_num(qty):
            continue
        unit = _dv(s.unit) or ("kwh" if s is dien[0] else "")
        if chi_dien:
            kwh = _doi(qty, unit, "kwh")
            if kwh is None:
                return None, f"đơn vị điện '{s.unit}' không đổi được"
            tong += kwh
            continue
        name = norm_text(s.name).lower()
        if name in TEN_DIEN:
            name = "điện"
        for h in he_so:
            if name in h["ten_khop"] and (luong := _doi(qty, unit, h["don_vi"])) is not None:
                tong += luong * h["mj"] / (_MJ_KWH if nang_luong == "kWh" else 1)
                break
        else:
            return None, f"thông tư không có hệ số cho '{s.name}' theo đơn vị '{s.unit}'"
    return tong / san_luong, ""


_NHAN = {"ma": "mục định mức", "quy_mo": "quy mô", "san_luong_qd": "sản lượng quy đổi",
         "dien_kwh": "điện (kWh)", "nhiet_mj": "nhiệt (MJ)", "sec_thuc_te": "SEC thực tế",
         "dinh_muc_nhap": "định mức"}


def tinh(rows: list, nam: int | None, dlnl=None, ky=None) -> list[Dong]:
    data = du_lieu()
    rows = [(i, r) for i, r in enumerate(rows or [])
            if isinstance(r, dict) and any(v not in (None, "") for v in r.values())]
    out = []
    for i, row in rows:
        ma = row.get("ma") or ""
        muc = _muc_theo_ma(data, ma)
        chua_co = any(n["id"] == ma for n in data["nganh_chua_co"])
        ten = norm_text(row.get("ten")) or (muc["san_pham"] if muc else "") or f"dòng {i + 1}"
        d = Dong(i, ma, ten, don_vi=muc["don_vi"] if muc else "")
        d.chua_co = chua_co and not is_num(row.get("dinh_muc_nhap"))

        def thieu(truong, them="", d=d):
            d.thieu.append((f"dinh_muc[{d.i}].{truong}",
                            f"{_NHAN[truong]} của {d.ten}{them}"))

        if is_num(row.get("sec_thuc_te")):
            d.sec, d.nguon_sec = float(row["sec_thuc_te"]), "nhap"
        elif muc:
            co_nhap = any(is_num(row.get(k)) for k in ("san_luong_qd", "dien_kwh", "nhiet_mj"))
            d.sec, lack = sec_dong(row, muc)
            if d.sec is not None:
                d.nguon_sec = "tinh"
            elif not co_nhap and dlnl is not None:
                if len(rows) == 1:
                    d.sec, ly_do = sec_tu_dlnl(muc, dlnl, ky)
                else:
                    ly_do = "hồ sơ có nhiều dòng định mức"
                if d.sec is not None:
                    d.nguon_sec = "dlnl"
                else:
                    thieu("sec_thuc_te", f" (không tự lấy từ Excel DLNL: {ly_do})")
            else:
                for k in lack:
                    thieu(k)
        elif not chua_co:
            thieu("sec_thuc_te")

        manual = row.get("dinh_muc_nhap")
        found = tra(ma, row.get("quy_mo"), nam) if ma else None
        if found and muc:
            d.so_hieu = found["so_hieu"]
        tham_khao = khong_ap_dung = False
        if found and muc:
            d.thieu_quy_mo = bool(muc.get("quy_mo")) and not is_num(row.get("quy_mo"))
            d.ngoai_quy_mo = found["tinh_trang"] == "khong_ap_dung"
        if is_num(manual):
            d.dinh_muc, d.ghi_chu = float(manual), "người dùng nhập"
            tham_khao = bool(muc) and muc["trang_thai"] == "tham_khao"
            if d.ngoai_quy_mo:              # số người nhập: so được, không dẫn thông tư
                d.so_hieu = ""
                d.ghi_chu += ", quy mô ngoài phạm vi thông tư"
        elif found is None:
            thieu("ma")
        else:
            status = found["tinh_trang"]
            if status == "co":
                d.dinh_muc, tham_khao = found["gia_tri"], found["tham_khao"]
                d.giai_doan = found["giai_doan"]
            elif status == "khong_ap_dung":
                khong_ap_dung = True
            elif status == "thieu_quy_mo":
                thieu("quy_mo")
            elif status == "thieu_nam":
                d.thieu.append(("thong_tin_chung.nam_co_so", "năm của số liệu để tra định mức"))
            elif status == "chua_xac_nhan":
                thieu("dinh_muc_nhap", " (định mức của văn bản chưa được xác nhận, phải tự nhập)")
            elif status == "la":
                thieu("ma", f" (mã '{ma}' không có trong danh mục)")
        if d.sec is not None and d.dinh_muc:
            d.chenh_pct = (d.sec - d.dinh_muc) / d.dinh_muc * 100
        if khong_ap_dung:
            d.danh_gia = "Không áp dụng"
        elif d.sec is not None and d.dinh_muc is not None:
            d.danh_gia = "Tham khảo" if tham_khao else \
                ("Đạt" if d.sec <= d.dinh_muc * (1 + 1e-9) else "Chưa đạt")
        d.tham_khao = tham_khao
        out.append(d)
    return out


def van_ban_dang_dung(dong: list[Dong]) -> list[dict]:
    data = du_lieu()
    out: dict = {}
    for d in dong:
        muc = _muc_theo_ma(data, d.ma)
        if muc and not (d.thieu_quy_mo or d.ngoai_quy_mo):
            tt = data["thong_tu"][muc["thong_tu"]]
            out[tt["so_hieu"]] = {"so_hieu": tt["so_hieu"], "ten": tt["ten"]}
    return list(out.values())


@functools.lru_cache(maxsize=4)
def _doc_dlnl(path: str, _mtime: int, _size: int):
    from modules.baocao_ktnl import ghep
    from modules.ktnl.loader_dlnl import load_dlnl

    try:
        data = load_dlnl(path, strict=True)
        ghep._chuan_dien(data)
    except Exception:                       # noqa: BLE001 - file hỏng thì không lấy từ DLNL
        return None
    return data


def nam_so_lieu(ho_so_: dict, dlnl):
    """(năm, kỳ DLNL) của số liệu; cùng cách chọn kỳ với lúc xuất báo cáo."""
    tt = ho_so_.get("thong_tin_chung") or {}
    found = re.search(r"(19|20)\d{2}", str(tt.get("nam_co_so") or ""))
    year = int(found.group(0)) if found else None
    if dlnl is None:
        return year, None
    ky = next((p for p in dlnl.periods if p.year == year and not p.partial), None) \
        or dlnl.base_period
    return (ky.year if ky else year), ky


def xem(folder: str) -> dict:
    """Kết quả tra của từng dòng cho màn hình; không ghi file."""
    from modules.baocao_ktnl import ho_so

    h = ho_so.doc(folder)
    dlnl = None
    rel = (h.get("tep") or {}).get("dlnl")
    if rel and h.get("dinh_muc"):
        try:
            path = ho_so.duong_dan_trong(folder, rel)
            st = os.stat(path)
            dlnl = _doc_dlnl(path, st.st_mtime_ns, st.st_size)
        except (OSError, ho_so.HoSoError):
            pass
    nam, ky = nam_so_lieu(h, dlnl)
    rows = h.get("dinh_muc") if isinstance(h.get("dinh_muc"), list) else []
    # ô sai kiểu (sửa tay ho-so.json) thì coi như trống
    fields = ho_so._DANH_SACH["dinh_muc"]
    rows = [{k: v for k, v in r.items() if k in fields
             and ho_so._loi_gia_tri(v, fields[k]) is None} if isinstance(r, dict) else r
            for r in rows]
    dong = []
    for d in tinh(rows, nam, dlnl, ky):
        note = [d.ghi_chu] if d.ghi_chu else []
        if d.thieu:
            note.append("Còn thiếu: " + "; ".join(n for _k, n in d.thieu) + ".")
        if d.chua_co:
            note.append("Ngành này chưa có định mức.")
        dong.append({"i": d.i, "sec": d.sec, "nguon_sec": d.nguon_sec, "dinh_muc": d.dinh_muc,
                     "don_vi": d.don_vi, "chenh_pct": d.chenh_pct, "danh_gia": d.danh_gia,
                     "so_hieu": d.so_hieu, "giai_doan": d.giai_doan, "thong_bao": " ".join(note)})
    return {"nam": nam, "dong": dong}


def so_vn(v) -> str:
    if not is_num(v):
        return "-"
    for d in (0, 1, 2):
        if abs(v - round(v, d)) < 1e-9:
            return vn_num(v, d)
    return vn_num(v, 2 if abs(v) >= 1 else 4)


def _cac_nam(b, ng, cau: str, no: str) -> None:
    """Không có định mức thì so giữa các năm, dẫn mục tổng hợp ngay trước `no`."""
    from modules.baocao_ktnl import muc_su_dung

    data = ng.dlnl
    if data is None or not data.sec:
        b.para(cau)
        return
    chuong_, muc, so = no.rstrip(".").split(".")
    b.para(f"{cau} Mức sử dụng năng lượng thực tế của cơ sở được so sánh giữa các năm theo bảng "
           f"tại mục {chuong_}.{muc}.{int(so) - 1}. {muc_su_dung.cau_thay_doi(data)}".rstrip())


def _giu_danh_muc(b, ng) -> None:
    """Tên và đơn vị của mục định mức giữ nguyên, không qua lọc từ."""
    loc = getattr(b, "loc", None)
    if loc is None:                             # builder không lọc từ
        return
    for d in ng.dinh_muc:
        for text in (d.ten, d.don_vi):
            if not text:
                continue
            khoa = " ".join(text.split()).casefold()
            if khoa in mau_cau.TU_KHOA:         # cụm chung: chỉ giữ khi trùng cả ô
                loc.o_nguyen.add(khoa)
            else:
                loc.chu_giu.append(text)


def viet(b, ng, no: str) -> None:
    """Mục "So sánh với định mức tiêu hao năng lượng"."""
    vi_tri = no.rstrip(".")
    real = [d for d in ng.dinh_muc if not d.chua_co]
    khong_co = [d for d in ng.dinh_muc if d.chua_co]
    chua_co = bool(khong_co) or (not ng.dinh_muc and ng.nganh in _CHUA_CO)
    if not ng.dinh_muc and not chua_co:
        ng.them_thieu("dinh_muc", "ngành, sản phẩm để so định mức tiêu hao năng lượng", vi_tri)
    if ng.dlnl is None and not (real or chua_co):
        return
    b.heading("So sánh với định mức tiêu hao năng lượng", 3, no)
    _giu_danh_muc(b, ng)
    if real:
        rows = []
        for d in real:
            van_ban = [d.so_hieu, f"giai đoạn {d.giai_doan}" if d.giai_doan else "", d.ghi_chu]
            unit = f" {d.don_vi}" if d.don_vi else ""
            rows.append([text_cell(d.ten),
                         C(so_vn(round(d.sec, 2)) + unit if d.sec is not None else "-"),
                         C(so_vn(d.dinh_muc) + unit if d.dinh_muc is not None else "-"),
                         num_cell(d.chenh_pct, 1),
                         text_cell(", ".join(x for x in van_ban if x) or "-"), C(d.danh_gia)])
            for khoa, nhan in d.thieu:
                ng.them_thieu(khoa, nhan, vi_tri)
        b.table(TableSpec(
            caption="So sánh mức tiêu hao năng lượng với định mức",
            header=[[C("Đối tượng" if ng.nganh in ("benh_vien", "toa_nha") else "Sản phẩm"),
                     C("SEC thực tế"), C("Định mức"), C("Chênh lệch (%)"),
                     C("Văn bản và giai đoạn"), C("Đánh giá")]],
            rows=rows, widths=[3.0, 2.4, 2.4, 1.5, 3.0, 1.8]))
        for d in real:
            if d.danh_gia == "Không áp dụng":
                b.para(f"{d.ten}: quy mô không thuộc khoảng nào của định mức trong {d.so_hieu} "
                       "nên không áp dụng.")
            elif d.chenh_pct is not None:
                huong = "cao hơn" if d.chenh_pct > 0 else "thấp hơn"
                muc = ("bằng định mức" if abs(d.chenh_pct) < 0.05
                       else f"{huong} định mức {vn_num(abs(d.chenh_pct), 1)}%")
                them = " (chỉ để tham khảo)" if d.danh_gia == "Tham khảo" else ""
                b.para(f"Nhận xét: mức tiêu hao năng lượng của {d.ten} là "
                       f"{so_vn(round(d.sec, 2))} {d.don_vi}, {muc}{them}.")
        if khong_co:
            b.para(f"Chưa có định mức do Bộ Công Thương ban hành cho: "
                   f"{', '.join(d.ten for d in khong_co)}.")
    elif chua_co:
        _cac_nam(b, ng, "Hiện chưa có định mức tiêu hao năng lượng do Bộ Công Thương ban hành áp "
                        "dụng cho loại hình này.", no)
    else:
        _cac_nam(b, ng, "Chưa chọn định mức tiêu hao năng lượng để so sánh.", no)


def cau_sau_giai_phap(b, ng) -> None:
    """Mục 7.5: nhắc định mức ngành của từng sản phẩm đã tra được."""
    _giu_danh_muc(b, ng)
    for d in ng.dinh_muc:
        if d.dinh_muc is None or d.danh_gia == "Không áp dụng":
            continue
        unit = f" {d.don_vi}" if d.don_vi else ""
        nguon = f" theo {d.so_hieu}" if d.so_hieu and not d.ghi_chu else ""
        muc = f"{so_vn(d.dinh_muc)}{unit}{nguon}"
        if d.tham_khao:
            giai_doan = f" (giai đoạn {d.giai_doan})" if d.giai_doan else ""
            b.para(f"Định mức tham khảo cho {d.ten} là {muc}{giai_doan}; cơ sở theo dõi mức tiêu "
                   "hao sau khi thực hiện giải pháp và chỉ đối chiếu để tham khảo.")
            continue
        if d.ngoai_quy_mo:
            b.para(f"Định mức do người dùng nhập cho {d.ten} là {muc} (quy mô ngoài phạm vi thông "
                   "tư); cơ sở cần theo dõi mức tiêu hao sau khi thực hiện giải pháp so với mức này.")
            continue
        b.para(f"Định mức tiêu hao năng lượng áp dụng cho {d.ten} là {muc}; cơ sở cần theo dõi "
               "mức tiêu hao sau khi thực hiện giải pháp so với định mức này.")

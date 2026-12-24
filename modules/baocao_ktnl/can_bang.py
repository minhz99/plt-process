"""Cân bằng điện năng: ước tính theo thiết bị so với điện năng của kỳ cơ sở."""
from __future__ import annotations

from dataclasses import dataclass, field

from modules.baocao_ktnl.dung import Thieu
from modules.baocao_ktnl.ho_so import HE_THONG
from modules.ktnl.vnnum import is_num, vn_num

NGUONG_KHOP = 0.80
_NHAN = {"so_luong": "số lượng", "gio_ngay": "giờ/ngày", "ngay_nam": "ngày/năm",
         "p_dinh_muc_kw": "công suất định mức", "he_so_su_dung": "hệ số sử dụng"}


@dataclass
class KetQuaCanBang:
    theo_he_thong: dict[str, float] = field(default_factory=dict)
    tong_uoc_tinh: float = 0.0
    tong_dlnl: float | None = None
    khop: float | None = None
    chenh: float | None = None
    chi_tiet: list = field(default_factory=list)        # (tên, hệ thống, kWh/năm)
    thieu: list[Thieu] = field(default_factory=list)
    canh_bao: list[str] = field(default_factory=list)
    nguon_phat: list = field(default_factory=list)     # tên thiết bị phát điện không cộng


def dien_nam(tb: dict) -> tuple[float | None, list[str]]:
    """Điện năng năm (kWh) của một dòng thiết bị, hoặc None kèm các trường còn thiếu."""
    missing = [k for k in ("so_luong", "gio_ngay", "ngay_nam") if not is_num(tb.get(k))]
    if is_num(tb.get("p_do_kw")):
        power, factor = tb["p_do_kw"], 1.0
    else:
        power, factor = tb.get("p_dinh_muc_kw"), tb.get("he_so_su_dung")
        if not is_num(power):
            missing.append("p_dinh_muc_kw")
        if not is_num(factor):
            missing.append("he_so_su_dung")
    if missing:
        return None, missing
    return float(tb["so_luong"] * power * tb["gio_ngay"] * tb["ngay_nam"] * factor), []


def gop_thieu(thieu) -> tuple[list, str]:
    """(mục thiếu khác, một câu gộp các thiết bị chưa tính được ở 4.4)."""
    khac, ten, truong = [], [], []
    for t in thieu:
        if t.vi_tri == "4.4" and t.khoa.startswith("thiet_bi[") and ": thiếu " in t.nhan:
            name, _, fields = t.nhan.rpartition(": thiếu ")
            ten.append(name)
            truong += fields.split(", ")
        else:
            khac.append(t)
    if not ten:
        return khac, ""
    khac = [t for t in khac if (t.khoa, t.vi_tri) != ("thiet_bi", "4.4")]    # đã nằm trong câu gộp
    vi_du = ", ".join(ten[:3]) + ("…" if len(ten) > 3 else "")
    return khac, f"{cau_thieu(truong, len(ten))} (ví dụ: {vi_du})"


def cau_thieu(truong: list, so_thiet_bi: int) -> str:
    co = [n for n in _NHAN.values() if n in truong]
    return f"Cần bổ sung {', '.join(co)} cho {so_thiet_bi} thiết bị"


def phan_tram_khop(khop: float) -> str:
    """Một chữ số thập phân; không để 79,96% hiện thành 80,0%."""
    value = khop * 100
    text = vn_num(value, 1)
    return vn_num(value, 2) if khop < NGUONG_KHOP and text == "80,0" else text


def tinh(thiet_bi: list[dict], tong_dlnl: float | None) -> KetQuaCanBang:
    kq = KetQuaCanBang(tong_dlnl=tong_dlnl)
    for i, tb in enumerate(thiet_bi):
        if tb.get("tinh_can_bang") is False:
            continue
        name = tb.get("ten") or f"thiết bị số {i + 1}"
        if tb.get("he_thong") == "nang_luong_tai_tao" and tb.get("tinh_can_bang") is not True:
            kq.nguon_phat.append(name)
            continue
        value, missing = dien_nam(tb)
        if value is None:
            kq.thieu.append(Thieu(f"thiet_bi[{i}].{missing[0]}",
                                  f"{name}: thiếu {', '.join(_NHAN[m] for m in missing)}", "4.4"))
            continue
        code = tb.get("he_thong") if str(tb.get("he_thong")) in HE_THONG else "khac"
        kq.theo_he_thong[code] = kq.theo_he_thong.get(code, 0.0) + value
        kq.tong_uoc_tinh += value
        kq.chi_tiet.append((name, code, value))
    if kq.nguon_phat:
        kq.canh_bao.append(f"Nguồn phát (năng lượng tái tạo) không cộng vào điện tiêu thụ: "
                           f"{', '.join(kq.nguon_phat)}. Nếu là thiết bị tiêu thụ điện thì đặt "
                           "tinh_can_bang: true.")
    if is_num(tong_dlnl) and tong_dlnl > 0 and kq.tong_uoc_tinh > 0:
        kq.khop = min(kq.tong_uoc_tinh, tong_dlnl) / max(kq.tong_uoc_tinh, tong_dlnl)
        kq.chenh = tong_dlnl - kq.tong_uoc_tinh
        if kq.chenh < 0:
            kq.canh_bao.append(f"Điện năng ước tính theo thiết bị ({vn_num(kq.tong_uoc_tinh, 0)} "
                               f"kWh) vượt số hóa đơn ({vn_num(tong_dlnl, 0)} kWh); hãy soát lại "
                               "công suất, giờ vận hành và hệ số sử dụng.")
        if kq.khop < NGUONG_KHOP:
            kq.canh_bao.append(f"Mức độ khớp cân bằng điện {phan_tram_khop(kq.khop)}% thấp hơn "
                               "80% (TT 70/2026/TT-BCT)")
    return kq

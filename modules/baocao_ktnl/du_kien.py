"""Số liệu (facts) của từng mục văn bản; tổng và phần trăm do code tính sẵn."""
from __future__ import annotations

import re
import unicodedata

from modules.baocao_ktnl import mau_cau
from modules.baocao_ktnl.ho_so import HE_THONG, KHIA_CANH_QLNL
from modules.ktnl.vnnum import is_num, norm_text, vn_num

MAX_THIET_BI = 40

TU_KHOA_HE: dict[str, tuple[str, ...]] = {
    "chieu_sang": ("chieu sang", "den", "bong den", "led"),
    "dieu_hoa": ("dieu hoa", "may lanh", "vrv", "vrf", "ahu", "fcu"),
    "chiller": ("chiller", "giai nhiet", "thap giai nhiet"),
    "bom": ("bom",),
    "quat": ("quat",),
    "lanh": ("he thong lanh", "kho lanh", "may nen lanh", "nh3", "amoniac"),
    "khi_nen": ("khi nen", "nen khi", "may nen"),
    "lo_hoi": ("lo hoi", "noi hoi", "lo nung", "lo say", "lo nhiet"),
    "dien": ("bien ap", "mba", "tu dien", "tram dien", "may phat", "dien"),
    "nuoc_thai": ("nuoc thai",),
    "dong_co": ("dong co",),
    "nang_luong_tai_tao": ("mat troi", "solar", "nang luong tai tao"),
}

_NHAN_TB = (("so_luong", "số lượng", ""), ("p_dinh_muc_kw", "công suất định mức", " kW"),
            ("p_do_kw", "công suất đo", " kW"), ("cosphi", "cosφ", ""),
            ("tdd_pct", "TDD", "%"), ("tai_pct", "mức tải", "%"), ("gio_ngay", "vận hành", " giờ/ngày"),
            ("ngay_nam", "vận hành", " ngày/năm"), ("bien_tan", "biến tần", ""), ("khu_vuc", "khu vực", ""),
            ("ap_suat", "áp suất làm việc", ""), ("nang_suat", "năng suất", ""),
            ("tinh_trang", "tình trạng", ""), ("ghi_chu", "ghi chú", ""))


def khong_dau(text) -> str:
    """Chữ thường không dấu, giữ dấu câu."""
    s = unicodedata.normalize("NFD", str(text or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn").replace("đ", "d")


def la_he_lanh(ten) -> bool:
    """Tên thiết bị chỉ rõ hệ lạnh công nghiệp: máy nén lạnh, bơm dịch của "Hệ -45°C"."""
    plain = khong_dau(str(ten or "").replace("℃", "°C").replace("−", "-"))
    plain = " ".join(plain.split())
    if "nen khi" in plain or "khi nen" in plain:
        return False
    he = re.search(r"(?<![a-z0-9])he ?[+\-–]? ?\d+(?:[.,]\d+)? ?(?:°|º|do )c(?![a-z])", plain)
    if "may nen" in plain:
        return bool(he or re.search(r"(?<![a-z0-9])(lanh|nh3|amoniac|glycol)(?![a-z0-9])", plain))
    return "bom dich" in plain and bool(he or re.search(r"(?<![a-z0-9])he( thong)? lanh(?![a-z0-9])",
                                                        plain))


def _he_giai_phap(ten, nhom, ma: str) -> bool:
    """Giải pháp thuộc hệ thống khi nhóm hoặc tên khớp; "tiết kiệm điện" không phải hệ điện."""
    ten = re.sub(r"tiet kiem dien( nang)?|tieu thu dien( nang)?|dien nang", " ", khong_dau(ten))
    return _khop(f"{nhom or ''}; {ten}", ma)


def _so(v) -> str:
    if not is_num(v):
        return norm_text(v)
    for d in (0, 1, 2):
        if abs(v - round(v, d)) < 1e-9:
            return vn_num(v, d)
    return vn_num(v, 3)


def _chu(v) -> str:
    if isinstance(v, bool):
        return "có" if v else "không"
    if isinstance(v, list):
        return ", ".join(norm_text(x) for x in v if norm_text(x))
    return _so(v)


def _ds(ng, key: str) -> list:
    return ng.ho_so.get(key) or []


def _dong(dau: str, row: dict, nhan) -> str:
    parts = [f"{label} {_chu(row.get(k))}{unit}" for k, label, unit in nhan
             if row.get(k) not in (None, "", [])]
    return "; ".join([dau] + parts)


def gop(*lists) -> list[str]:
    return list(dict.fromkeys(x for items in lists for x in items))


def _khop(text: str, ma: str) -> bool:
    plain = khong_dau(text)
    return any(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", plain)
               for w in TU_KHOA_HE.get(ma, ()))


def he_thong(ng, ma: str) -> list[str]:
    rows = [t for t in _ds(ng, "thiet_bi") if (t.get("he_thong") or "khac") == ma]
    out = [_dong(f"Thiết bị: {norm_text(t.get('ten'))}", t, _NHAN_TB) for t in rows[:MAX_THIET_BI]]
    if rows and all(is_num(t.get("so_luong")) for t in rows):
        out.append(f"Tổng số lượng thiết bị: {_so(sum(t['so_luong'] for t in rows))}")
        if all(is_num(t.get("p_dinh_muc_kw")) for t in rows):
            total = sum(t["so_luong"] * t["p_dinh_muc_kw"] for t in rows)
            out.append(f"Tổng công suất định mức: {_so(round(total, 2))} kW")
    kq = ng.can_bang
    if kq is not None and ma in kq.theo_he_thong:
        value = kq.theo_he_thong[ma]
        base = max(kq.tong_dlnl or 0, kq.tong_uoc_tinh) or 1
        out.append(f"Điện năng ước tính của hệ thống: {vn_num(value, 0)} kWh/năm, chiếm "
                   f"{vn_num(value / base * 100, 1)}%")
    if ma == "chieu_sang":
        lux = _ds(ng, "chieu_sang_do")
        out += [_dong(f"Độ rọi tại {norm_text(r.get('khu_vuc'))}", r,
                      (("lux_do", "đo được", " lux"), ("lux_yeu_cau", "yêu cầu", " lux")))
                for r in lux]
        both = [r for r in lux if is_num(r.get("lux_do")) and is_num(r.get("lux_yeu_cau"))]
        if both:
            dat = sum(1 for r in both if r["lux_do"] >= r["lux_yeu_cau"])
            out.append(f"Số vị trí đạt độ rọi: {dat}; không đạt: {len(both) - dat}")
    if ng.gp is not None:
        dong = giai_phap(ng)            # mỗi giải pháp một dòng, theo đúng thứ tự
        out += [x for x, s in zip(dong, ng.gp.solutions)
                if _he_giai_phap(s.name, _nhom_gp(ng, s), ma)]
    out += [x for x in da_lam(ng) if _he_giai_phap(x, None, ma)]
    out += [x for x in khao_sat(ng) if _khop(x, ma)]
    return out


_CAP_KV = (6, 10, 15, 22, 35, 110, 220, 500)        # cấp điện áp lưới ghi theo kV


def _co_don_vi_ap(m: dict) -> dict:
    """
    Điện áp ghi trần số thì thêm đơn vị sau số, chỉ khi chắc.

    Phía vào chỉ nhận kV ở các cấp lưới; 110 và 220 còn có thể là V (máy biến áp điều khiển) nên
    cần phía ra là lưới. Phía ra: dưới 1 hoặc cấp lưới dưới 100 là kV, từ 100 là V.
    """
    out = dict(m)
    so = {}
    for key in ("dien_ap_vao", "dien_ap_ra"):
        s = str(out.get(key) if out.get(key) is not None else "").strip()
        if re.fullmatch(r"\d+(?:[.,]\d+)?", s):
            so[key] = float(s.replace(",", "."))

    def luoi(v):
        return v is not None and (v < 1 or v < 100 and v in _CAP_KV)

    for key, v in so.items():
        if key == "dien_ap_ra":
            unit = "kV" if luoi(v) else "V" if v >= 100 else ""
        else:
            unit = "kV" if v in _CAP_KV and (v not in (110, 220) or luoi(so.get("dien_ap_ra"))) \
                else ""
        if unit:
            out[key] = f"{_so(v)} {unit}"
    return out


def nguon_dien(ng) -> list[str]:
    out = []
    mba = _ds(ng, "may_bien_ap")
    out += [_dong(f"Máy biến áp: {norm_text(m.get('ten'))}", m,
                  (("s_kva", "công suất", " kVA"), ("so_luong", "số lượng", ""),
                   ("dien_ap_vao", "điện áp vào", ""), ("dien_ap_ra", "điện áp ra", ""),
                   ("tai_pct", "hệ số tải", "%"))) for m in map(_co_don_vi_ap, mba)]
    if mba and all(is_num(m.get("s_kva")) and is_num(m.get("so_luong")) for m in mba):
        total = sum(m["s_kva"] * m["so_luong"] for m in mba)
        out.append(f"Tổng công suất máy biến áp: {_so(total)} kVA")
    out += [_dong(f"Máy phát: {norm_text(g.get('ten'))}", g,
                  (("s_kva", "công suất", " kVA"), ("so_luong", "số lượng", ""),
                   ("ghi_chu", "ghi chú", ""))) for g in _ds(ng, "may_phat")]
    return out


def do_kew(ng) -> list[str]:
    nhan = (("p_do_kw", "P", " kW"), ("cosphi", "cosφ", ""), ("thdu_pct", "THDu", "%"),
            ("tdd_pct", "TDD", "%"))
    rows = [t for t in _ds(ng, "thiet_bi") if any(is_num(t.get(k)) for k, _l, _u in nhan)]
    if not rows:
        return []
    out = [_dong(f"Số đo: {norm_text(t.get('ten'))}", t, nhan) for t in rows[:MAX_THIET_BI]]
    out.append(f"Số thiết bị có số đo: {len(rows)}")
    for key, label, unit in nhan[1:]:
        values = [t[key] for t in rows if is_num(t.get(key))]
        if values:
            out.append(f"{label} nhỏ nhất {_so(min(values))}{unit}, lớn nhất "
                       f"{_so(max(values))}{unit}")
    return out


def tieu_thu(ng) -> list[str]:
    data = ng.dlnl
    if data is None:
        return []
    out, full = [], []
    for period in data.periods:
        parts = []
        for f in data.active_fuels():
            qty = f.year_sum(period)
            if is_num(qty):
                parts.append(f"{f.name} {vn_num(qty, 0)} {norm_text(f.unit)}".strip())
        vals = [v for m in period.months if is_num(v := data.toe_month.get((period.label, m)))]
        toe = float(sum(vals)) if vals else None
        if toe is not None:
            parts.append(f"tổng quy đổi {vn_num(toe, 1)} TOE")
        if parts:
            out.append(f"{period.short}: " + "; ".join(parts))
        if not period.partial and period.n_months == 12:
            full.append((period, toe))
    for (old, a), (new, b) in zip(full, full[1:]):
        changes = []
        for f in data.active_fuels():
            x, y = f.year_sum(old), f.year_sum(new)
            if is_num(x) and is_num(y) and x:
                changes.append(f"{f.name} {vn_num((y - x) / x * 100, 1)}%")
        if a and b is not None:
            changes.append(f"tổng TOE {vn_num((b - a) / a * 100, 1)}%")
        if changes:
            out.append(f"Thay đổi {new.short} so với {old.short}: " + "; ".join(changes))
    return out


def _nhom_gp(ng, s):
    match = ng.gp_matches.get(id(s))
    return match.entry.get("category_name") if match is not None and match.ok and match.entry \
        else None


def giai_phap(ng) -> list[str]:
    if ng.gp is None:
        return []
    nhan = (("save_elec_kwh", "điện tiết kiệm", " kWh/năm"),
            ("save_cost", "chi phí tiết kiệm", " triệu đồng/năm"),
            ("invest", "đầu tư", " triệu đồng"), ("payback_months", "hoàn vốn", " tháng"))
    out = []
    for s in ng.gp.solutions:
        group = _nhom_gp(ng, s)
        parts = [f"Giải pháp: {norm_text(s.name)}"] + ([f"nhóm {group}"] if group else [])
        parts += [f"{label} {_so(round(v, 1))}{unit}" for key, label, unit in nhan
                  if is_num(v := getattr(s, key))]
        out.append("; ".join(parts))
    totals = ng.gp.totals()
    for key, label, unit in nhan[:3]:
        if is_num(totals.get(key)):
            out.append(f"Tổng {label}: {_so(round(totals[key], 1))}{unit}")
    return out


def can_bang(ng) -> list[str]:
    kq = ng.can_bang
    if kq is None or not kq.chi_tiet:
        return []
    base = max(kq.tong_dlnl or 0, kq.tong_uoc_tinh) or 1
    out = [f"Hệ thống {HE_THONG[k]}: {vn_num(v, 0)} kWh/năm, chiếm {vn_num(v / base * 100, 1)}%"
           for k, v in sorted(kq.theo_he_thong.items(), key=lambda x: -x[1])]
    out.append(f"Tổng ước tính: {vn_num(kq.tong_uoc_tinh, 0)} kWh")
    if kq.tong_dlnl is not None:
        out.append(f"Điện năng kỳ cơ sở: {vn_num(kq.tong_dlnl, 0)} kWh")
    if kq.khop is not None:
        out.append(f"Mức độ khớp: {vn_num(kq.khop * 100, 1)}%")
    return out


def cong_doan(ng) -> list[str]:
    nhan = (("mo_ta", "mô tả", ""), ("nang_luong", "năng lượng", ""), ("dau_vao", "đầu vào", ""),
            ("dau_ra", "đầu ra", ""), ("tiem_nang", "tiềm năng", ""))
    return [_dong(f"Công đoạn {i}: {norm_text(c.get('ten'))}", c, nhan)
            for i, c in enumerate(_ds(ng, "cong_doan"), 1)]


def dung_cu(ng) -> list[str]:
    out = []
    for t in _ds(ng, "dung_cu_do"):
        he = HE_THONG.get(t.get("he_thong"), norm_text(t.get("he_thong")))
        he = re.sub(r"(?i)^hệ thống\s+", "", he)
        out.append(f"Dụng cụ đo hệ thống {he}: {norm_text(t.get('mo_ta'))}")
    return out


def da_lam(ng) -> list[str]:
    return ["Đã thực hiện: " + ": ".join(x for x in (norm_text(d.get("ten")),
                                                     norm_text(d.get("mo_ta"))) if x)
            for d in _ds(ng, "giai_phap_da_lam") if norm_text(d.get("ten")) or d.get("mo_ta")]


def khao_sat(ng, ma: str | None = None) -> list[str]:
    return [f"Ghi nhận khảo sát: {norm_text(n)}" for n in _ds(ng, "khao_sat")
            if norm_text(n) and (ma is None or _khop(n, ma))]


def van_hanh(ng) -> list[str]:
    nhan = (("gio_ngay", "vận hành", " giờ/ngày"), ("ngay_nam", "vận hành", " ngày/năm"),
            ("ghi_chu", "ghi chú", ""))
    return [_dong(f"Vận hành {norm_text(r.get('khu_vuc'))}", r, nhan)
            for r in _ds(ng, "van_hanh")]


def qlnl(ng) -> list[str]:
    q = ng.ho_so.get("qlnl") or {}
    if not all(is_num(q.get(k)) and int(q[k]) in mau_cau.MA_TRAN for k in KHIA_CANH_QLNL):
        return []
    return [f"{label}: mức {int(q[key])}. {mau_cau.MA_TRAN[int(q[key])][i]}"
            for i, (key, label) in enumerate(zip(KHIA_CANH_QLNL, mau_cau.COT_QLNL))]

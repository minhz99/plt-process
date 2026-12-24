"""Biểu giá điện mục 5.3 theo nhóm khách hàng và cấp điện áp mua điện."""
from __future__ import annotations

import json
import os
import re

from modules.baocao_ktnl import du_kien, mau_cau
from modules.ktnl.docx_kit import C, TableSpec, num_cell, text_cell

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                     "static", "ktnl-template", "evn_tariff.json")
_THEO_NGANH = {"benh_vien": "benh_vien", "toa_nha": "kinh_doanh"}
_SO = r"\d+(?:[.,]\d+)*"
# "22kV", "22/0,4 kV", "22±2x2,5%/0,4 kV", "22.000 V"
_DIEN_AP = re.compile(rf"^\D*?({_SO})\s*(?:±[^/kKvV]*)?(?:/\s*({_SO})\s*)?(kV|V)(?![A-Za-z])",
                      re.I)


def nhom(ng) -> str | None:
    """Mã nhóm giá; None là dùng biểu giá ngành sản xuất như cũ."""
    chon = (ng.ho_so.get("thong_tin_chung") or {}).get("nhom_gia_dien")
    ma = chon or _THEO_NGANH.get(ng.nganh)
    return None if ma == "san_xuat" else ma


def _so(text: str, la_v: bool) -> float:
    """Đơn vị V: "22.000", "22,000" là hàng nghìn. kV: "22.000" không rõ nghĩa nên ném lỗi."""
    if la_v and re.fullmatch(r"[1-9]\d{0,2}([.,])\d{3}(?:\1\d{3})*", text):
        return float(re.sub(r"[.,]", "", text))
    if not la_v and re.fullmatch(r"[1-9]\d{0,2}(?:\.\d{3})+", text):
        raise ValueError(text)
    return float(text.replace(",", "."))


def _doc_kv(text) -> float | None:
    m = _DIEN_AP.match(str(text or "").strip())
    if not m:
        return None
    la_v = m.group(3).lower() == "v"
    try:
        cao = _so(m.group(1), la_v)
        thap = _so(m.group(2), la_v) if m.group(2) else None
    except ValueError:
        return None
    if thap is not None and thap >= cao:
        return None
    kv = cao / 1000 if la_v else cao
    return kv if 0.1 <= kv <= 500 else None          # ngoài dải lưới thì không chắc


def cap_kv(ng) -> float | None:
    """Điện áp vào lớn nhất đọc chắc chắn được của các máy biến áp."""
    values = [kv for m in ng.ho_so.get("may_bien_ap") or []
              if (kv := _doc_kv(du_kien._co_don_vi_ap(m).get("dien_ap_vao"))) is not None]
    return max(values, default=None)


def _dung_cap(r: dict, kv: float) -> bool:
    return r["tu_kv"] <= kv and (r["den_kv"] is None or kv < r["den_kv"])


def _chon_dong(rows: list, kv: float | None, nam_dau: int) -> list:
    if kv is not None:
        loc = [r for r in rows if _dung_cap(r, kv)]
        # có quyết định không nêu cấp này thì in mọi cấp, không bỏ sót giá
        if {r["decision"] for r in loc} == {r["decision"] for r in rows}:
            rows = loc
    out = [r for r in rows if r["year"] >= nam_dau - 1]
    truoc = [r for r in rows if r["year"] < nam_dau - 1]
    if truoc:
        out = [r for r in truoc if r["decision"] == truoc[-1]["decision"]] + out
    return out


def lap(ng, nam_dau: int) -> dict | None:
    """Lời văn và bảng cho `gen_dlnl._write_price_section`; None là giữ như cũ."""
    ma = nhom(ng)
    if ma is None:
        return None
    with open(_PATH, encoding="utf-8") as f:
        data = json.load(f)
    g = data["nhom"][ma]
    rows_src = _chon_dong(g["rows"], cap_kv(ng), nam_dau)
    ba_gia = g["khung_gio"]
    words = mau_cau.TU_NGANH.get(ng.nganh) or mau_cau.TU_NGANH[None]
    co_so = words["co_so"]
    mo_dau = (f"Điện là năng lượng chính phục vụ hoạt động của {co_so}, được cung cấp từ lưới "
              f"điện quốc gia. {words['Co_so'][:1].upper() + words['Co_so'][1:]} mua điện theo "
              f"biểu giá bán lẻ điện cho {g['ten']} của EVN, ")
    mo_dau += ("áp dụng ba khung giá theo thời điểm sử dụng trong ngày gồm giờ bình thường, giờ "
               "cao điểm và giờ thấp điểm." if ba_gia else
               "nhóm khách hàng này áp dụng một mức giá, không áp dụng giá theo khung giờ.")
    head = [C("TT"), C("Thời điểm áp dụng"), C("Căn cứ pháp lý"), C("Cấp điện áp")]
    head += [C("Giờ bình thường"), C("Giờ thấp điểm"), C("Giờ cao điểm")] if ba_gia \
        else [C("Giá điện")]
    keys = ("bt", "td", "cd") if ba_gia else ("gia",)
    rows = [[C(str(i)), C(f"Từ {r['from']}"), C(r["decision"]),
             text_cell(r["voltage"], align="center")] + [num_cell(r[k]) for k in keys]
            for i, r in enumerate(rows_src, 1)]
    spec = TableSpec(caption=f"{g['caption']} (VNĐ/kWh)", header=[head], rows=rows,
                     widths=[0.8, 2.0, 2.2, 3.4] + ([1.4] * 3 if ba_gia else [2.4])) \
        if rows else None
    return {"mo_dau": mo_dau, "khung_gio": ba_gia, "bang": spec,
            "dan": f"Biểu giá điện cho {g['ten']} của EVN qua các thời kỳ như sau:",
            "ghi_chu": data.get("tou_note", "") if ba_gia else ""}

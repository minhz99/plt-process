# -*- coding: utf-8 -*-
"""
Giải pháp quản lý nội vi (luôn là GP1): nhận dạng, tính số và ghi vào Word.

Nội dung là nguyên văn trong `gp_noi_vi.json`; chỉ thay số (tỷ lệ, năm, điện,
chi phí tiết kiệm, đầu tư). Không lấy từ thư viện, không qua bản nháp.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from functools import lru_cache

from modules.ktnl.loader_gp import GP1_ID, GpData, Solution
from modules.ktnl.vnnum import is_num, norm_text, vn_num

TEMPLATE_DIR = os.path.join("static", "ktnl-template")
JSON_PATH = os.path.join(TEMPLATE_DIR, "gp_noi_vi.json")
IMAGE_DIRS = (os.path.join(TEMPLATE_DIR, "noi_vi"), os.path.join(TEMPLATE_DIR, "noi_vi_rieng"))
RATE = 1.0
INVEST = 200.0
_HOLE = re.compile(r"\{(ty_le|nam|kwh|trieu|dau_tu)\}")


@lru_cache(maxsize=1)
def load() -> dict:
    """Nguyên văn giải pháp nội vi."""
    with open(JSON_PATH, encoding="utf-8") as f:
        return json.load(f)


def is_noi_vi(name: str) -> bool:
    """Tên giải pháp là giải pháp quản lý nội vi."""
    return "nội vi" in unicodedata.normalize("NFC", norm_text(name)).casefold()


def _auto(data: GpData) -> Solution:
    """GP1 tính từ điện năm cơ sở và giá điện khi file không có."""
    s = Solution(index=1, key=GP1_ID, noi_vi_auto=True, rate=RATE)
    kwh, price = data.elec_year_kwh, data.elec_price
    if not (is_num(kwh) and kwh > 0 and is_num(price) and price > 0):
        return s
    s.save_elec_kwh = kwh * RATE / 100
    s.save_cost = s.save_elec_kwh * price / 1e6
    toe = data.constants.get("toe", {}).get("điện")
    co2 = data.constants.get("co2", {}).get("điện")
    if is_num(toe):
        s.save_toe = s.save_elec_kwh * toe
    if is_num(co2):
        # hệ số ghi theo tCO2/MWh; số rất nhỏ là ghi theo kWh
        s.save_co2 = s.save_elec_kwh * (co2 / 1000 if co2 > 0.01 else co2)
    s.invest = INVEST
    s.payback_months = INVEST / s.save_cost * 12
    return s


def _file_rate(data: GpData, s: Solution) -> float | None:
    """Tỷ lệ tiết kiệm (%) theo số liệu trong file; None nếu không tính được."""
    if is_num(s.rate):
        return s.rate
    if is_num(s.save_elec_kwh) and is_num(data.elec_year_kwh) and data.elec_year_kwh:
        return round(s.save_elec_kwh / data.elec_year_kwh * 100, 2)
    return None


def ensure_first(data: GpData, loaded: list[Solution], *, warn: bool = True,
                 renumber: bool = True) -> Solution:
    """
    Đưa giải pháp nội vi lên đầu danh sách, tự thêm nếu file không có.

    Args:
        loaded: Mọi giải pháp đọc từ file, trước khi áp lựa chọn của người dùng.
        warn: Cảnh báo khi phải tự thêm (chỉ khi có file Excel).
        renumber: Đánh số lại 1..n (khoá và số TT gốc giữ nguyên).
    """
    found = [s for s in loaded if s.noi_vi] + [s for s in loaded
                                               if not s.noi_vi and is_noi_vi(s.name)]
    if found:
        gp1 = found[0]
        if len(found) > 1:
            data.warnings.append("File có nhiều giải pháp nội vi; chỉ giải pháp đầu tiên dùng "
                                 "nội dung cố định, các giải pháp còn lại trình bày như giải "
                                 "pháp quản lý.")
        rate = _file_rate(data, gp1)
        if warn and rate is not None and round(rate, 2) != RATE:
            data.warnings.append(f"GP1 trong Excel đang tính theo {_trim(rate)}% điện năng, "
                                 f"mẫu báo cáo dùng {_trim(RATE)}%. Kiểm tra lại nếu không "
                                 "chủ ý.")
    else:
        gp1 = _auto(data)
        if warn:
            text = "Đã tự thêm giải pháp nội vi làm giải pháp số 1"
            text += (" (tiết kiệm 1% điện năm cơ sở, đầu tư 200 triệu VNĐ)."
                     if gp1.invest is not None else
                     "; cần bổ sung điện năng tiêu thụ năm cơ sở và giá điện để tính số liệu.")
            data.warnings.append(text)
    gp1.noi_vi = True
    gp1.name = load()["name"]
    gp1.location = "Toàn Công ty"
    gp1.group = gp1.group or 1
    others = [s for s in data.solutions if s is not gp1]
    phases = [p for s in others for p in s.phases]
    if phases and not gp1.phases:
        gp1.phases = [next((p for p in phases if "ngắn hạn" in p.lower()), "Ngắn hạn")]
    data.solutions = [gp1, *others]
    if renumber:
        for i, s in enumerate(data.solutions, 1):
            s.index = i
    return gp1


def _trim(value: float) -> str:
    """Số tối đa hai chữ số thập phân, bỏ số 0 thừa: '1', '1,5'."""
    text = vn_num(value, 2)
    return text.rstrip("0").rstrip(",") if "," in text else text


def values(data: GpData, s: Solution, base_year_label: str | None = None) -> dict:
    """Chữ thay vào các chỗ trống; số thiếu là None kèm khung nhắc ở 'missing'."""
    rate = _file_rate(data, s)
    if rate is None:
        rate = RATE
    if is_num(s.base_year):
        year = f"năm {s.base_year}"
    elif base_year_label:
        year = base_year_label
    else:
        year = f"năm {data.base_year}" if data.base_year else "năm cơ sở"
    invest = INVEST if s.invest is None and s.noi_vi_auto else s.invest
    out = {"ty_le": _trim(rate), "nam": year,
           "kwh": vn_num(s.save_elec_kwh, 0) if is_num(s.save_elec_kwh) else None,
           "trieu": vn_num(s.save_cost, 1) if is_num(s.save_cost) else None,
           "dau_tu": (vn_num(invest, 0 if float(invest).is_integer() else 1)
                      if is_num(invest) else None)}
    out["missing"] = {"kwh": "[Bổ sung điện tiết kiệm]",
                      "trieu": "[Bổ sung chi phí tiết kiệm]",
                      "dau_tu": "[Bổ sung chi phí đầu tư]"}
    return out


def _fill_runs(runs: list, v: dict) -> list:
    """Thay số vào các run; chỗ thiếu số thành run riêng tô vàng."""
    out = []
    for text, style in runs:
        buf = ""
        for i, part in enumerate(_HOLE.split(text)):
            if not i % 2:
                buf += part
            elif v[part] is not None:
                buf += v[part]
            else:
                if buf:
                    out.append([buf, style])
                out.append([v["missing"][part], style + "h"])
                buf = ""
        if buf:
            out.append([buf, style])
    return out


def _find_image(name: str) -> str | None:
    for folder in IMAGE_DIRS:
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            return path
    return None


def image_warning() -> str | None:
    """Một dòng liệt kê hình còn thiếu của giải pháp nội vi; None nếu đủ."""
    missing = [f for blk in load()["blocks"] if blk["t"] == "img" for f in blk["files"]
               if _find_image(f) is None]
    if not missing:
        return None
    return (f"Thiếu hình của giải pháp nội vi: {', '.join(missing)}. Chép vào thư mục "
            f"{IMAGE_DIRS[1].replace(os.sep, '/')} rồi tạo lại.")


def write(b, data: GpData, s: Solution, no: str, base_year_label: str | None = None) -> None:
    """Ghi giải pháp nội vi vào Word (mục `no`.`s.index`)."""
    v = values(data, s, base_year_label)
    b.heading(f"Giải pháp TKNL số {s.index}: “{s.name}”", 3, f"{no}.{s.index}.")
    for blk in load()["blocks"]:
        t = blk["t"]
        if t == "sub":
            b.subhead(blk["text"])
        elif t == "p":
            b.rich_para(_fill_runs(blk["runs"], v))
        elif t == "b":
            b.bullets(blk["items"])
        elif t == "plus":
            for item in blk["items"]:
                b.para("+ " + item)
        elif t == "img":
            images = [p for f in blk["files"] if (p := _find_image(f))]
            if len(images) >= 3:
                b.figure_row(images, blk["caption"])
            else:
                b.figure(images, blk["caption"])

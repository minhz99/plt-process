"""Chọn căn cứ pháp lý và hệ số phát thải lưới điện theo ngày báo cáo."""
from __future__ import annotations

import datetime
import json
import os

from modules.ktnl.vnnum import is_num, vn_num

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                     "static", "ktnl-template", "can_cu_phap_ly.json")


def _data() -> dict:
    with open(_PATH, encoding="utf-8") as f:
        return json.load(f)


def _hieu_luc(item: dict, ngay: datetime.date) -> bool:
    tu, den = item.get("tu"), item.get("den")
    return (not tu or datetime.date.fromisoformat(tu) <= ngay) and \
           (not den or ngay <= datetime.date.fromisoformat(den))


def ngay_ap_dung(ho_so: dict) -> datetime.date:
    """Ngày báo cáo trong hồ sơ; thiếu thì hôm nay."""
    value = (ho_so.get("thong_tin_chung") or {}).get("ngay_bao_cao")
    return datetime.date.fromisoformat(value) if value else datetime.date.today()


def chon(ngay: datetime.date, dung_cho: str = "can_cu") -> list[dict]:
    """Các văn bản có hiệu lực tại `ngay` dùng cho mục đích `dung_cho`."""
    return [v for v in _data()["van_ban"] if dung_cho in v["dung_cho"] and _hieu_luc(v, ngay)]


def he_so_luoi(ngay: datetime.date) -> dict:
    """Hệ số phát thải lưới điện (tCO2/MWh) hiện hành tại `ngay`."""
    return next(h for h in _data()["he_so_luoi"] if _hieu_luc(h, ngay))


def _theo_mwh(value: float) -> float:
    """Đưa hệ số về tCO2/MWh, dù Excel ghi theo kWh hay theo kg/MWh."""
    if value <= 0.01:
        return value * 1000
    return value / 1000 if value > 10 else value


def canh_bao_he_so(ngay: datetime.date, dlnl, gp) -> list[str]:
    """Cảnh báo khi hệ số phát thải trong Excel khác hệ số hiện hành; không sửa số."""
    hien = he_so_luoi(ngay)
    out = []
    sources = (("DLNL", getattr(dlnl, "factors", None)), ("GP", getattr(gp, "constants", None)))
    for name, table in sources:
        value = ((table or {}).get("co2") or {}).get("điện")
        if not is_num(value):
            continue
        used = _theo_mwh(float(value))
        if abs(used - hien["gia_tri"]) > 0.00005:
            out.append(f"Excel {name} dùng hệ số phát thải điện {vn_num(used, 4)} tCO2/MWh, hệ số "
                       f"hiện hành tại ngày báo cáo là {vn_num(hien['gia_tri'], 4)} (văn bản số "
                       f"{hien['so_hieu']}). Số trong Excel được giữ nguyên.")
    return out

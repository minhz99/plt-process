"""Dựng SEC, đường cơ sở còn thiếu của nhiên liệu chính và bảng tổng hợp trung bình năm."""
from __future__ import annotations

import dataclasses
from statistics import median

from modules.ktnl import gen_dlnl, loader_dlnl
from modules.ktnl.docx_kit import C, TableSpec, num_cell, text_cell
from modules.ktnl.loader_dlnl import SecBlock
from modules.ktnl.vnnum import clean_unit, is_num, norm_text, vn_num

# nhiên liệu chiếm ít hơn mức này của tổng TOE kỳ cơ sở coi là nhỏ, dự phòng
NGUONG_TOE = 0.05
# gen_dlnl.WATER_NAMES chưa có hai cách ghi này; "hơi nước" là năng lượng
_NUOC = gen_dlnl.WATER_NAMES | {"nước sạch", "nước cấp"}
_KHONG_DOC_SEC = "Không đọc được bảng mức sử dụng (sheet 09-Consumption rate)."
# mức sử dụng trung bình tính lại lệch Excel quá mức này thì nhắc
NGUONG_LECH_TB = 0.01
_KHONG_DOC_CO_SO = "Không đọc được dữ liệu đường cơ sở (sheet 10-Baseline)."


def _ten(name) -> str:
    """Tên nhiên liệu để so: bỏ phần đơn vị trong ngoặc, gộp các cách viết của điện."""
    from modules.baocao_ktnl.doi_chieu import TEN_DIEN

    text = norm_text(str(name).partition("(")[0]).lower()
    return "điện" if text in TEN_DIEN else text


def _ty_trong(data, series, period) -> float | None:
    """Tỷ trọng TOE của một nhiên liệu trong kỳ; None nếu không tính được."""
    k = loader_dlnl.toe_k(data, series.name, series.unit)
    qty = series.year_sum(period)
    total = sum(v for m in period.months if is_num(v := data.toe_month.get((period.label, m))))
    if not is_num(k) or not is_num(qty) or not total:
        return None
    return qty * k / total


def _ty_trong_con_lai(data, series, fuels, period) -> float | None:
    """
    Tỷ trọng của nhiên liệu duy nhất không có hệ số TOE, lấy phần còn lại của tổng TOE.

    Chỉ dùng khi đúng một dạng thiếu hệ số: khi đó loader không tự cộng được tổng TOE
    nên `toe_month` chắc chắn là số có sẵn trong Excel.
    """
    ks = {f.name: loader_dlnl.toe_k(data, f.name, f.unit) for f in fuels}
    if [n for n, k in ks.items() if not is_num(k)] != [series.name]:
        return None
    total = known = 0.0
    for m in period.months:
        key = (period.label, m)
        used = [(f, v) for f in fuels if is_num(v := f.qty.get(key))]
        if not used:
            continue
        if not is_num(data.toe_month.get(key)):
            return None
        total += data.toe_month[key]
        known += sum(v * ks[f.name] for f, v in used if f is not series)
    return (total - known) / total if total > 0 and total > known else None


def _tb_tong(data, blk) -> dict | None:
    """
    Mức sử dụng trung bình kỳ = tổng năng lượng / tổng sản lượng, theo đơn vị của cột mức
    sử dụng; kỳ thiếu năng lượng hoặc sản lượng giữ số của Excel.

    None nếu có số để tính nhưng không đối chiếu được đơn vị của cột mức sử dụng.
    """
    pairs = {key: e / sp for key, e in blk.energy.items()
             if is_num(e) and is_num(sp := blk.product.get(key)) and sp > 0}
    # cột mức sử dụng có thể khác bậc đơn vị với cột năng lượng (MWh và kWh/tấn)
    ratios = [blk.rate[k] / v for k, v in pairs.items() if v and is_num(blk.rate.get(k))]
    mid = median(ratios) if ratios else 0.0
    scale = next((f for f in (1.0, 1000.0, 0.001) if abs(mid / f - 1) < 0.01), None)
    if scale is None:
        return None if pairs else dict(blk.avg)
    avg = dict(blk.avg)
    for p in data.periods:
        keys = [(p.label, m) for m in p.months if (p.label, m) in pairs]
        if keys:
            avg[p.label] = (sum(blk.energy[k] for k in keys)
                            / sum(blk.product[k] for k in keys) * scale)
    return avg


def _tinh_lai_tb(data, blocks) -> tuple[list, list[str], list[str]]:
    """(bản sao các khối, tên dạng lệch Excel trên ngưỡng, tên dạng không rõ đơn vị)."""
    out, lech, khong_ro = [], [], []
    for blk in blocks:
        avg = _tb_tong(data, blk)
        if avg is None:
            khong_ro.append(blk.fuel)
            out.append(blk)
            continue
        if any(is_num(old := blk.avg.get(k)) and old and abs(v - old) / abs(old) > NGUONG_LECH_TB
               for k, v in avg.items() if is_num(v)):
            lech.append(blk.fuel)
        out.append(dataclasses.replace(blk, avg=avg))
    return out, lech, khong_ro


def _khoi(data, name: str, unit: str, qty: dict, product_unit: str) -> SecBlock:
    blk = SecBlock(fuel=name, energy_unit=unit,
                   rate_unit=f"{clean_unit(unit) or unit}/{product_unit}")
    for p in data.periods:
        tong_e = tong_sp = 0.0
        for m in p.months:
            key = (p.label, m)
            e, sp = qty.get(key), data.product_month.get(key)
            if is_num(e):
                blk.energy[key] = e
            if is_num(sp):
                blk.product[key] = sp
            if is_num(e) and is_num(sp) and sp > 0:
                blk.rate[key] = e / sp
                tong_e += e
                tong_sp += sp
        if tong_sp > 0:
            blk.avg[p.label] = tong_e / tong_sp
    return blk


def _them_co_so(out, added: list[tuple[str, str, dict]], product_unit: str) -> bool:
    """Thêm cột đường cơ sở cho các khối vừa dựng; True nếu phải dựng cả các hàng."""
    moi_hang = not out.baseline_rows
    if moi_hang:
        x = f"Sản lượng ({product_unit})"
        out.baseline_cols = {1: x}
        out.baseline_rows = [{"period": p.label, "month": m, x: out.product_month.get((p.label, m))}
                             for p in out.periods for m in p.months
                             if is_num(out.product_month.get((p.label, m)))]
    co = {_ten(n) for n in list(out.baseline_cols.values())[1:]}
    khoa = max(out.baseline_cols, default=0)
    for name, unit, qty in added:
        if _ten(name) in co:
            continue
        cot = f"{name} ({clean_unit(unit) or unit})"
        khoa += 1
        out.baseline_cols[khoa] = cot
        for row in out.baseline_rows:
            row[cot] = qty.get((row.get("period"), row.get("month")))
    return moi_hang and bool(out.baseline_rows) and len(out.baseline_cols) > 1


# mức sử dụng TOE trung bình nhỏ hơn mức này thì in theo nghìn đơn vị
NGUONG_NGHIN = 0.01


def don_vi_san_luong(data, nganh: str | None = None) -> str:
    """Đơn vị hoạt động theo Excel; không ghi thì theo ngành."""
    mac_dinh = {"benh_vien": "lượt", "toa_nha": "đơn vị"}.get(nganh, "sản phẩm")
    return clean_unit(data.product_unit or
                      (data.products[0].unit if data.products
                       and not is_num(data.products[0].unit) else "") or mac_dinh)


def doi_nghin(data, nganh: str | None):
    """Bệnh viện, tòa nhà: khối TOE quá nhỏ thì đổi sang TOE/nghìn đơn vị (bản sao)."""
    if nganh not in ("benh_vien", "toa_nha"):
        return data
    sec, doi = [], False
    for blk in data.sec:
        tu, _gach, mau = str(blk.rate_unit or "").partition("/")
        don_vi = clean_unit(mau) or don_vi_san_luong(data, nganh)
        vals = [v for v in blk.avg.values() if is_num(v)]
        if (str(blk.fuel).strip().upper() == "TOE" and tu.strip().upper() in ("", "TOE") and vals
                and 0 < sum(vals) / len(vals) < NGUONG_NGHIN
                and "nghìn" not in don_vi.lower() and "1000" not in don_vi.replace(".", "")):
            blk = dataclasses.replace(
                blk, rate_unit=f"TOE/nghìn {don_vi}",
                rate={k: v * 1000 if is_num(v) else v for k, v in blk.rate.items()},
                avg={k: v * 1000 if is_num(v) else v for k, v in blk.avg.items()})
            doi = True
        sec.append(blk)
    return dataclasses.replace(data, sec=sec) if doi else data


def bo_sung(data):
    """
    Bản sao số liệu DLNL: trung bình kỳ tính lại theo tổng, thêm khối SEC và cột đường
    cơ sở còn thiếu.

    Returns:
        (DlnlData, cảnh báo); không đổi gì thì trả chính `data`.
    """
    warns: list[str] = []
    sec, lech, khong_ro = _tinh_lai_tb(data, data.sec)
    if khong_ro:
        warns.append("Không đối chiếu được đơn vị của cột mức sử dụng với năng lượng và sản "
                     f"lượng, giữ trung bình trong Excel: {', '.join(khong_ro)}.")
    if lech:
        warns.append("Mức sử dụng trung bình năm được tính bằng tổng năng lượng chia tổng sản "
                     f"lượng, lệch trên 1% so với dòng trung bình trong Excel: {', '.join(lech)}.")
    if any(a.avg != b.avg for a, b in zip(sec, data.sec)):
        data = dataclasses.replace(data, sec=sec)
    period = data.base_period or (data.periods[-1] if data.periods else None)
    if period is None or not data.product_month:
        return data, warns
    product_unit = don_vi_san_luong(data)
    co = {_ten(b.fuel) for b in data.sec}
    added: list[tuple[str, str, dict]] = []
    blocks = []
    fuels = [f for f in data.active_fuels()
             if _ten(f.name) not in _NUOC]
    for f in fuels:
        if _ten(f.name) in co:
            continue
        share = _ty_trong(data, f, period)
        if share is None:
            share = _ty_trong_con_lai(data, f, fuels, period)
        if share is None:
            warns.append(f"Không tính được tỷ trọng TOE của '{f.name}'; không tự dựng mức sử dụng "
                         "và đường cơ sở cho dạng này.")
            continue
        if share < NGUONG_TOE:
            continue
        blk = _khoi(data, f.name, f.unit, f.qty, product_unit)
        if blk.has_data():
            blocks.append(blk)
            added.append((f.name, f.unit, f.qty))
    if "toe" not in co and data.toe_month:
        blk = _khoi(data, "TOE", "TOE", data.toe_month, product_unit)
        if blk.has_data():
            blocks.append(blk)
            added.append(("TOE", "TOE", data.toe_month))
    if not blocks:
        return data, warns
    out = dataclasses.replace(data, sec=list(data.sec) + blocks,
                              baseline_rows=[dict(r) for r in data.baseline_rows],
                              baseline_cols=dict(data.baseline_cols),
                              warnings=[w for w in data.warnings if w != _KHONG_DOC_SEC])
    if _them_co_so(out, added, product_unit):
        out.warnings = [w for w in out.warnings if w != _KHONG_DOC_CO_SO]
    return out, warns


def _nam_du(data) -> list:
    return [p for p in data.periods if not p.partial]


def _hai_nam(data) -> list:
    """Hai năm đủ gần nhất; ít hơn hai thì rỗng."""
    full = sorted(_nam_du(data), key=lambda p: p.year)[-2:]
    return full if len(full) == 2 else []


def thay_doi_pct(data, blk) -> float | None:
    """% thay đổi mức sử dụng trung bình giữa hai năm đủ gần nhất."""
    full = _hai_nam(data)
    if not full:
        return None
    a, b = (blk.avg.get(p.label) for p in full)
    return (b - a) / a * 100 if is_num(a) and is_num(b) and a else None


def cau_thay_doi(data) -> str:
    """Mức thay đổi của từng dạng giữa hai năm so, viết thành một câu; không có thì rỗng."""
    parts = []
    for blk in data.sec:
        pct = thay_doi_pct(data, blk)
        if pct is None:
            continue
        huong = "không đổi" if abs(pct) < 0.05 else \
            f"{'tăng' if pct > 0 else 'giảm'} {vn_num(abs(pct), 1)}%"
        parts.append(f"{blk.fuel} {huong}")
    if not parts:
        return ""
    a, b = _hai_nam(data)
    return f"Mức sử dụng năm {b.year} so với năm {a.year}: {', '.join(parts)}."


def bang_tong_hop(b, data, caption: str) -> None:
    """Bảng mức sử dụng trung bình năm: hàng là dạng năng lượng, cột là kỳ."""
    nam = "/".join(str(p.year) for p in reversed(_hai_nam(data)))
    head = [C("Dạng năng lượng"), C("Đơn vị")] + [C(p.short) for p in data.periods] \
        + [C(f"Thay đổi {nam} (%)" if nam else "Thay đổi (%)")]
    rows = []
    for blk in data.sec:
        dec = gen_dlnl._sec_decimals(blk)
        rows.append([text_cell(blk.fuel), C(clean_unit(blk.rate_unit) or "-")]
                    + [num_cell(blk.avg.get(p.label), dec) for p in data.periods]
                    + [num_cell(thay_doi_pct(data, blk), 1)])
    b.table(TableSpec(caption=caption, header=[head], rows=rows,
                      widths=[3.0, 2.0] + [1.8] * len(data.periods) + [2.0]))


def viet_tong_hop(b, ng, no: str) -> None:
    data = ng.dlnl
    b.heading("Tổng hợp mức sử dụng năng lượng trung bình năm", 3, no)
    bang_tong_hop(b, data, "Mức sử dụng năng lượng trung bình năm")
    lines = []
    for blk in data.sec:
        dec = gen_dlnl._sec_decimals(blk)
        parts = [f"{p.short.lower() if not p.partial else 'kỳ ' + p.label} là "
                 f"{vn_num(blk.avg[p.label], dec)}"
                 for p in data.periods if is_num(blk.avg.get(p.label))]
        if parts:
            lines.append(f"{blk.fuel} ({clean_unit(blk.rate_unit) or '-'}): {', '.join(parts)}.")
    if lines:
        b.para("Nhận xét: mức sử dụng năng lượng trung bình từng năm như sau.")
        b.bullets(lines)

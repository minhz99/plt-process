"""Phần đầu, bảy chương và phụ lục của báo cáo."""
from __future__ import annotations

import contextlib
import dataclasses
import datetime
import os
import re

from docx.shared import Pt

from modules.baocao_ktnl import (bang3, bieu_gia, chat_luong, dinh_muc, du_kien, hinh, kew_chen, mau_cau,
                                 muc_su_dung, phap_ly)
from modules.baocao_ktnl.can_bang import cau_thieu, phan_tram_khop
from modules.baocao_ktnl.ho_so import HE_THONG, KHIA_CANH_QLNL
from modules.ktnl import calc, gen_dlnl, gen_gp
from modules.ktnl.docx_kit import C, TableSpec, _borderless, num_cell, text_cell
from modules.ktnl.vnnum import clean_unit, is_num, norm_text, vn_num

MUC_QLNL_SHADE = "FFE699"


# ══════════════════════ Trợ giúp ══════════════════════

def so(v, missing: str = "-") -> str:
    """Số kiểu Việt, tối đa hai chữ số thập phân."""
    if not is_num(v):
        return missing
    for d in (0, 1):
        if abs(v - round(v, d)) < 1e-9:
            return vn_num(v, d)
    return vn_num(v, 2)


def _hoa(text) -> str:
    text = chu(text)
    return text[:1].upper() + text[1:]


def ngay_vn(value: str | None) -> str | None:
    return datetime.date.fromisoformat(value).strftime("%d/%m/%Y") if value else None


def chu(value) -> str:
    if isinstance(value, list):
        return ", ".join(norm_text(v) for v in value if norm_text(v))
    return norm_text(value)


def _ds(ng, key: str) -> list:
    return ng.ho_so.get(key) or []


def _tt(ng) -> dict:
    return ng.ho_so.get("thong_tin_chung") or {}


def ten_chuong(ng, n: int) -> str:
    co_so = mau_cau.TU_NGANH[ng.nganh]["CO_SO"]
    ch4 = {"benh_vien": "MÔ TẢ QUÁ TRÌNH TRONG HOẠT ĐỘNG KHÁM CHỮA BỆNH",
           "toa_nha": "MÔ TẢ CÁC QUÁ TRÌNH VẬN HÀNH TÒA NHÀ"}.get(
               ng.nganh, "MÔ TẢ CÁC QUÁ TRÌNH TRONG DÂY CHUYỀN SẢN XUẤT")
    return ("TÓM TẮT", "GIỚI THIỆU CHUNG", f"HOẠT ĐỘNG CỦA {co_so}", ch4,
            "NHU CẦU VÀ KHẢ NĂNG CUNG CẤP NĂNG LƯỢNG", "RÀNG BUỘC VỀ TÀI CHÍNH - KỸ THUẬT",
            "CÁC GIẢI PHÁP TIẾT KIỆM NĂNG LƯỢNG")[n - 1]


@contextlib.contextmanager
def _loc_hep(b):
    """Phần giải pháp nói cả sản lượng điện mặt trời, hơi...: không thay từ trần."""
    cu, b.loc.rong = b.loc.rong, False
    try:
        yield
    finally:
        b.loc.rong = cu


def _bang(b, caption: str, heads: list[str], rows: list[list], widths=None):
    """Bảng một hàng tiêu đề; cột chữ truyền sẵn C."""
    return b.table(TableSpec(caption=caption, header=[[C(h) for h in heads]], rows=rows,
                             widths=widths), caption=bool(caption))


def _o(value) -> C:
    return text_cell(chu(value) or "-")


def _giua(b, text: str, size: int = 13, *, bold: bool = True, new_page: bool = False):
    p = b.para(text, "Normal", bold=bold, align="center")
    for r in p.runs:
        r.font.size = Pt(size)
    if new_page:
        p.paragraph_format.page_break_before = True
    p.paragraph_format.space_after = Pt(8)
    return p


def _bang_ktv(b, ng, vi_tri: str, chu_ky: bool):
    rows = []
    people = _ds(ng, "kiem_toan_vien") or [{}]
    for i, p in enumerate(people, 1):
        row = [C(str(i)),
               text_cell(b.oc(p.get("ten"), "kiem_toan_vien.ten", "họ tên kiểm toán viên", vi_tri)),
               _o(p.get("vai_tro")),
               C(b.oc(p.get("so_chung_chi"), "kiem_toan_vien.so_chung_chi", "số chứng chỉ", vi_tri))]
        if chu_ky:
            row.append(C(""))
        rows.append(row)
    heads = ["TT", "Họ và tên", "Vai trò", "Số chứng chỉ"] + (["Chữ ký"] if chu_ky else [])
    widths = [0.8, 4.2, 2.8, 2.6] + ([2.8] if chu_ky else [])
    b.table(TableSpec(header=[[C(h) for h in heads]], rows=rows, widths=widths), caption=False)


# ══════════════════════ Phần đầu ══════════════════════

def _bia(b, ng, phu: bool):
    tt = _tt(ng)
    tv = ng.ho_so.get("don_vi_tu_van") or {}
    _giua(b, b.oc(tv.get("ten"), "don_vi_tu_van.ten", "tên đơn vị tư vấn", "bìa"), 14,
          new_page=phu)
    for _ in range(3):
        b.para("")
    _giua(b, "BÁO CÁO KIỂM TOÁN NĂNG LƯỢNG", 22)
    _giua(b, b.oc(tt.get("ten"), "thong_tin_chung.ten", "tên cơ sở", "bìa"), 16)
    _giua(b, "Địa chỉ: " + b.oc(tt.get("dia_chi"), "thong_tin_chung.dia_chi", "địa chỉ cơ sở",
                                "bìa"), 13, bold=False)
    if phu:
        _giua(b, "Số lao động: " + b.oc(so(tt.get("so_lao_dong"), ""),
                                        "thong_tin_chung.so_lao_dong", "số lao động", "bìa phụ"),
              13, bold=False)
        _giua(b, "Người đại diện: " + b.oc(tt.get("nguoi_dai_dien"),
                                           "thong_tin_chung.nguoi_dai_dien", "người đại diện",
                                           "bìa phụ"), 13, bold=False)
    else:
        images = b.anh_cua("bia")
        if images:
            b.anh_giua(images[0][0], rong=14, cao=10)
    for _ in range(4):
        b.para("")
    ngay = tt.get("ngay_bao_cao")
    if ngay:
        d = datetime.date.fromisoformat(ngay)
        _giua(b, f"Tháng {d.month} năm {d.year}", 13)
    else:
        _giua(b, b.oc(None, "thong_tin_chung.ngay_bao_cao", "ngày lập báo cáo", "bìa"), 13)


def phan_dau(b, ng):
    tt = _tt(ng)
    tv = ng.ho_so.get("don_vi_tu_van") or {}
    _bia(b, ng, False)
    b.ngat_phan()
    _bia(b, ng, True)

    _giua(b, "TRANG XÁC NHẬN", 14, new_page=True)
    rows = [[C(b.oc(tt.get("ten"), "thong_tin_chung.ten", "tên cơ sở", "trang xác nhận")),
             C(b.oc(tv.get("ten"), "don_vi_tu_van.ten", "tên đơn vị tư vấn", "trang xác nhận"))]]
    rows.append([C(f"{chu(x.get('chuc_vu')) or 'Người đại diện'}\n(ký, ghi rõ họ tên, đóng dấu)"
                   "\n\n\n\n\n" + chu(x.get("nguoi_dai_dien"))) for x in (tt, tv)])
    t = b.table(TableSpec(header=[[C("ĐẠI DIỆN CƠ SỞ"), C("ĐƠN VỊ TƯ VẤN")]], rows=rows),
                caption=False, header_shade=False)
    _borderless(t)
    b.para("Nhóm kiểm toán năng lượng:")
    _bang_ktv(b, ng, "trang xác nhận", True)

    _giua(b, "MỤC LỤC", 14, new_page=True)
    b.para("[[MUC_LUC]]")
    _giua(b, "DANH MỤC BẢNG", 14, new_page=True)
    b.para("[[DM_BANG]]")
    _giua(b, "DANH MỤC HÌNH", 14)
    b.para("[[DM_HINH]]")
    _giua(b, "DANH MỤC CHỮ VIẾT TẮT", 14, new_page=True)
    words = (("KTNL", "Kiểm toán năng lượng"), ("QLNL", "Quản lý năng lượng"),
             ("TOE", "Tấn dầu tương đương"), ("CO2", "Khí cácbon điôxít"), ("MBA", "Máy biến áp"),
             ("THD", "Tổng độ méo sóng hài"), ("TDD", "Tổng độ méo nhu cầu dòng điện"),
             ("cosφ", "Hệ số công suất"), ("NPV", "Giá trị hiện tại thuần"),
             ("IRR", "Tỷ suất hoàn vốn nội tại"), ("LED", "Đèn đi-ốt phát quang"),
             ("BT", "Biến tần"), ("EVN", "Tập đoàn Điện lực Việt Nam"),
             ("TKNL", "Tiết kiệm năng lượng"))
    _bang(b, "", ["Chữ viết tắt", "Nghĩa"],
          [[C(k), text_cell(v)] for k, v in words], [3, 9])
    b.ngat_phan()


# ══════════════════════ Chương 1 ══════════════════════

def chuong_1(b, ng):
    b.mo_chuong(1, ten_chuong(ng, 1))
    tt, s = _tt(ng), ng.so_lieu
    b.heading("Giới thiệu và hiện trạng sử dụng năng lượng", 2, "1.1.")
    fields = (("Tên cơ sở", "ten"), ("Địa chỉ", "dia_chi"), ("Người đại diện", "nguoi_dai_dien"),
              ("Chức vụ", "chuc_vu"), ("Điện thoại", "dien_thoai"), ("Email", "email"),
              ("Mã số thuế", "ma_so_thue"), ("Năm hoạt động", "nam_hoat_dong"),
              ("Diện tích (m²)", "dien_tich_m2"), ("Số lao động", "so_lao_dong"))
    rows = []
    for label, key in fields:
        value = tt.get(key)
        if is_num(value) and key in ("dien_tich_m2", "so_lao_dong"):
            value = so(value)
        rows.append([text_cell(label),
                     text_cell(b.oc(value, f"thong_tin_chung.{key}", label.lower(), "1.1"))])
    rows.append([text_cell("Lĩnh vực hoạt động"),
                 text_cell(b.oc(ng.ho_so.get("nganh_nghe"), "nganh_nghe",
                                "lĩnh vực hoạt động", "1.1"))])
    _bang(b, "", ["Thông tin", "Nội dung"], rows, [4, 10])
    b.muc("ch1.gioi-thieu", vi_tri="1.1", ten=tt.get("ten"), dia_chi=tt.get("dia_chi"),
          nganh_nghe=ng.ho_so.get("nganh_nghe"),
          khoa={"ten": "thong_tin_chung.ten", "dia_chi": "thong_tin_chung.dia_chi",
                "nganh_nghe": "nganh_nghe"})
    if ng.dlnl is None:
        b.giu_cho("số liệu tiêu thụ năng lượng của kỳ cơ sở (file Excel DLNL)", "tep.dlnl", "1.1")
    else:
        b.muc("ch1.hien-trang", vi_tri="1.1", nam_co_so=s.get("nam_co_so"),
              tong_toe=vn_num(s["tong_toe"], 1) if is_num(s.get("tong_toe")) else None,
              dien_kwh=vn_num(s["dien_kwh"], 0) if is_num(s.get("dien_kwh")) else None,
              khoa={"tong_toe": "tep.dlnl", "dien_kwh": "tep.dlnl"}, facts=du_kien.tieu_thu(ng))
        _bang_tieu_thu(b, ng)

    if ng.gp is not None:
        b.chapter = 1
        with _loc_hep(b):
            gen_gp._write_summary_section(b, ng.gp, "1.2")
        bang3.viet(b, ng, "1.5")
        return
    for no, title, label in (
            ("1.2", "Tóm tắt tiềm năng tiết kiệm năng lượng được phát hiện và đề xuất",
             "bảng tổng hợp giải pháp tiết kiệm năng lượng (file Excel GP)"),
            ("1.3", "Đánh giá khả năng triển khai dự án", "đánh giá khả năng triển khai"),
            ("1.4", "Đề xuất kế hoạch thực hiện", "kế hoạch thực hiện các giải pháp"),
            ("1.5", "Bảng tổng hợp giải pháp theo mẫu của thông tư",
             "bảng tổng hợp theo mẫu của thông tư (file Excel GP)")):
        b.heading(title, 2, no + ".")
        b.giu_cho(label, "tep.gp", no)


def _bang_tieu_thu(b, ng):
    data, period = ng.dlnl, ng.so_lieu.get("ky")
    if period is None:
        b.giu_cho("kỳ cơ sở đủ số liệu trong file Excel DLNL", "tep.dlnl", "1.1")
        return
    from modules.ktnl.loader_dlnl import toe_k

    costs = {norm_text(c.name).lower(): c.qty.get((period.label, 0)) for c in data.costs}
    rows = []
    for f in data.active_fuels():
        qty = f.year_sum(period)
        k = toe_k(data, f.name, f.unit)
        rows.append([text_cell(f.name), C(clean_unit(f.unit) or "-"), num_cell(qty, 0),
                     num_cell(qty * k if is_num(qty) and is_num(k) else None, 1),
                     num_cell(costs.get(norm_text(f.name).lower()), 1)])
    rows.append([C("Tổng quy đổi", bold=True, cs=3), num_cell(ng.so_lieu.get("tong_toe"), 1),
                 C("")])
    _bang(b, f"Tiêu thụ năng lượng kỳ cơ sở ({ng.so_lieu.get('nam_co_so')})",
          ["Dạng năng lượng", "Đơn vị", "Lượng tiêu thụ", "Quy đổi (TOE)",
           "Chi phí (10⁶ VNĐ)"], rows, [3.5, 1.8, 3, 2.2, 2.5])


# ══════════════════════ Chương 2 ══════════════════════

def chuong_2(b, ng):
    b.mo_chuong(2, ten_chuong(ng, 2))
    tt = _tt(ng)
    tv = ng.ho_so.get("don_vi_tu_van") or {}
    b.heading("Giới thiệu", 2, "2.1.")
    b.heading("Cơ sở được kiểm toán", 3, "2.1.1.")
    b.muc("ch2.co-so", vi_tri="2.1.1", ten=tt.get("ten"), dia_chi=tt.get("dia_chi"),
          khoa={"ten": "thong_tin_chung.ten", "dia_chi": "thong_tin_chung.dia_chi"})
    b.heading("Đơn vị tư vấn", 3, "2.1.2.")
    b.muc("ch2.tu-van", vi_tri="2.1.2", tu_van_ten=tv.get("ten"), tu_van_dia_chi=tv.get("dia_chi"),
          khoa={"tu_van_ten": "don_vi_tu_van.ten", "tu_van_dia_chi": "don_vi_tu_van.dia_chi"})
    contact = [f"{label}: {chu(tv.get(key))}" for label, key in
               (("Người đại diện", "nguoi_dai_dien"), ("Chức vụ", "chuc_vu"),
                ("Điện thoại", "dien_thoai"), ("Email", "email")) if chu(tv.get(key))]
    b.bullets(contact)
    b.heading("Căn cứ pháp lý", 3, "2.1.3.")
    b.muc("ch2.can-cu", vi_tri="2.1.3")
    b._khong_loc = True
    docs = phap_ly.chon(ng.ngay)
    co = {v["so_hieu"] for v in docs}
    docs += [v for v in dinh_muc.van_ban_dang_dung(ng.dinh_muc) if v["so_hieu"] not in co]
    b.bullets([f"{v['so_hieu']}: {v['ten']}." for v in docs])
    b._khong_loc = False
    b.heading("Nhóm kiểm toán", 3, "2.1.4.")
    b.para("Đơn vị tư vấn:")
    _bang_ktv(b, ng, "2.1.4", False)
    b.para("Cán bộ phối hợp của cơ sở:")
    people = _ds(ng, "nhom_co_so")
    if people:
        _bang(b, "", ["TT", "Họ và tên", "Chức vụ"],
              [[C(str(i)), _o(p.get("ten")), _o(p.get("chuc_vu"))] for i, p in enumerate(people, 1)],
              [1, 6, 6])
    else:
        b.giu_cho("danh sách cán bộ phối hợp của cơ sở", "nhom_co_so", "2.1.4")
    b.muc("ch2.cam-on", vi_tri="2.1.4")

    b.heading("Thời gian và phạm vi kiểm toán", 2, "2.2.")
    b.muc("ch2.thoi-gian", vi_tri="2.2", khao_sat_tu=ngay_vn(tt.get("ngay_khao_sat_tu")),
          khao_sat_den=ngay_vn(tt.get("ngay_khao_sat_den")),
          ngay_bao_cao=ngay_vn(tt.get("ngay_bao_cao")), nam_co_so=ng.so_lieu.get("nam_co_so"),
          khoa={"khao_sat_tu": "thong_tin_chung.ngay_khao_sat_tu",
                "khao_sat_den": "thong_tin_chung.ngay_khao_sat_den",
                "ngay_bao_cao": "thong_tin_chung.ngay_bao_cao",
                "nam_co_so": "thong_tin_chung.nam_co_so"})
    b.muc("ch2.pham-vi", vi_tri="2.2")
    scope = [s for s in _ds(ng, "pham_vi") if norm_text(s)]
    if scope:
        b.bullets(scope)
    else:
        b.giu_cho("phạm vi kiểm toán", "pham_vi", "2.2")

    b.heading("Phương pháp và bố cục báo cáo", 2, "2.3.")
    b.muc("ch2.phuong-phap", vi_tri="2.3")
    b.muc("ch2.bo-cuc", vi_tri="2.3")
    b.bullets([f"Chương {n}: {ten_chuong(ng, n).capitalize()}" for n in range(1, 8)])

    b.heading("Thiết bị đo", 2, "2.4.")
    tools = _ds(ng, "thiet_bi_do")
    b.muc("ch2.thiet-bi-do", vi_tri="2.4")
    if tools:
        _bang(b, "Thiết bị đo sử dụng trong kiểm toán",
              ["TT", "Tên thiết bị", "Mã hiệu", "Số lượng", "Nước sản xuất"],
              [[C(str(i)), _o(t.get("ten")), _o(t.get("ma_hieu")), C(so(t.get("so_luong"))),
                _o(t.get("nuoc_sx"))] for i, t in enumerate(tools, 1)], [0.8, 5, 2.8, 1.5, 2.4])
    else:
        b.giu_cho("danh mục thiết bị đo", "thiet_bi_do", "2.4")


# ══════════════════════ Chương 3 ══════════════════════

def chuong_3(b, ng):
    b.mo_chuong(3, ten_chuong(ng, 3))
    tt = _tt(ng)
    b.heading("Quá trình phát triển, tổ chức và mặt bằng", 2, "3.1.")
    b.heading("Quá trình phát triển", 3, "3.1.1.")
    b.muc("ch3.qua-trinh", vi_tri="3.1.1", gioi_thieu=tt.get("gioi_thieu"),
          lich_su=tt.get("lich_su"),
          khoa={"gioi_thieu": "thong_tin_chung.gioi_thieu", "lich_su": "thong_tin_chung.lich_su"})
    b.heading("Cơ cấu tổ chức", 3, "3.1.2.")
    b.muc("ch3.to-chuc", vi_tri="3.1.2")
    b.hinh_cho("so_do_to_chuc")
    b.heading("Mặt bằng tổng thể", 3, "3.1.3.")
    b.muc("ch3.mat-bang", vi_tri="3.1.3")
    b.hinh_cho("mat_bang")

    _muc_32(b, ng)
    _muc_qlnl(b, ng)

    b.heading("Các giải pháp tiết kiệm năng lượng đã thực hiện", 2, "3.4.")
    done = [d for d in _ds(ng, "giai_phap_da_lam") if chu(d.get("ten")) or chu(d.get("mo_ta"))]
    if done:
        b.muc("ch3.da-lam", vi_tri="3.4", facts=du_kien.da_lam(ng))
        b.bullets([": ".join(x for x in (chu(d.get("ten")), chu(d.get("mo_ta"))) if x)
                   for d in done])
    else:
        b.giu_cho("các giải pháp đã thực hiện", "giai_phap_da_lam", "3.4")
    b.hinh_cho("giai_phap_da_lam")


def _muc_32(b, ng):
    rows = _ds(ng, "van_hanh")
    if ng.dlnl is not None:
        data = ng.dlnl
        if rows:
            data = dataclasses.replace(data, operating_days=None, operating_hours=None)
        unit = muc_su_dung.don_vi_san_luong(data, ng.nganh)
        gen_dlnl._write_material_section(b, data, ng.tmp, "3.2", unit, b.rv)
    else:
        b.heading("Chế độ vận hành và tình hình sản xuất", 2, "3.2.")
        b.giu_cho("số liệu nguyên liệu, sản phẩm (file Excel DLNL)", "tep.dlnl", "3.2")
    if rows:
        b.muc("ch3.van-hanh", vi_tri="3.2")
        body = []
        for r in rows:
            h, d = r.get("gio_ngay"), r.get("ngay_nam")
            body.append([_o(r.get("khu_vuc")), C(so(h)), C(so(d)),
                         C(so(h * d) if is_num(h) and is_num(d) else "-"), _o(r.get("ghi_chu"))])
        _bang(b, "Chế độ vận hành của các khu vực",
              ["Khu vực", "Giờ/ngày", "Ngày/năm", "Giờ/năm", "Ghi chú"], body,
              [4, 1.6, 1.6, 1.6, 3])
    elif ng.dlnl is None or not (ng.dlnl.operating_days or ng.dlnl.operating_hours):
        b.giu_cho("chế độ vận hành của các khu vực", "van_hanh", "3.2")


def _muc_qlnl(b, ng):
    b.heading("Hiện trạng quản lý năng lượng", 2, "3.3.")
    q = ng.ho_so.get("qlnl") or {}
    b.muc("ch3.qlnl", vi_tri="3.3")
    rows = []
    for level in (4, 3, 2, 1, 0):
        row = [C(str(level), bold=True)]
        for key, text in zip(KHIA_CANH_QLNL, mau_cau.MA_TRAN[level]):
            current = is_num(q.get(key)) and int(q[key]) == level
            row.append(C(text, shade=MUC_QLNL_SHADE if current else None))
        rows.append(row)
    b._khong_loc = True
    t = b.table(TableSpec(
        caption="Ma trận đánh giá hệ thống quản lý năng lượng",
        header=[[C("Mức")] + [C(c) for c in mau_cau.COT_QLNL]], rows=rows,
        widths=[0.8, 2.6, 2.6, 2.6, 2.6, 2.3, 2.5]))
    b._khong_loc = False
    for row in t.rows:
        for cell in row.cells:
            for r in cell.paragraphs[0].runs:
                r.font.size = Pt(9)
    for key, label in zip(KHIA_CANH_QLNL, mau_cau.COT_QLNL):
        if not is_num(q.get(key)):
            ng.them_thieu(f"qlnl.{key}", f"mức quản lý năng lượng: {label.lower()}", "3.3")
    if all(is_num(q.get(k)) for k in KHIA_CANH_QLNL):
        b.figure([hinh.bieu_do_qlnl(ng.tmp, q)], "Biểu đồ đánh giá hệ thống quản lý năng lượng")
    else:
        b.giu_cho("mức đánh giá quản lý năng lượng của đủ 6 khía cạnh", "qlnl", "3.3")
    b.muc("ch3.qlnl-nhan-xet", vi_tri="3.3", qlnl_nhan_xet=q.get("nhan_xet"),
          facts=du_kien.gop(du_kien.qlnl(ng), du_kien.khao_sat(ng)),
          khoa={"qlnl_nhan_xet": "qlnl.nhan_xet"})


# ══════════════════════ Chương 4 ══════════════════════

def chuong_4(b, ng):
    b.mo_chuong(4, ten_chuong(ng, 4))
    steps = _ds(ng, "cong_doan")
    b.heading("Quy trình hoạt động và dòng năng lượng", 2, "4.1.")
    if steps:
        b.muc("ch4.quy-trinh", vi_tri="4.1")
        for i in range(0, len(steps), 8):
            b.figure([hinh.so_do_quy_trinh(ng.tmp, steps[i:i + 8])],
                     "Sơ đồ các quá trình" + (f" (phần {i // 8 + 1})" if len(steps) > 8 else ""))
        _bang(b, "Các quá trình chính và dòng năng lượng, vật chất",
              ["Công đoạn", "Mô tả", "Năng lượng", "Đầu vào", "Đầu ra"],
              [[_o(c.get(k)) for k in ("ten", "mo_ta", "nang_luong", "dau_vao", "dau_ra")]
               for c in steps], [2.5, 4, 2.2, 2.4, 2.4])
        b.muc("ch4.mo-ta-quy-trinh", vi_tri="4.1", facts=du_kien.cong_doan(ng))
    else:
        b.giu_cho("các công đoạn của quy trình", "cong_doan", "4.1")
    b.hinh_cho("quy_trinh")

    b.heading("Dụng cụ đo hiện có", 2, "4.2.")
    tools = _ds(ng, "dung_cu_do")
    if tools:
        b.muc("ch4.dung-cu", vi_tri="4.2", facts=du_kien.dung_cu(ng))
        _bang(b, "Dụng cụ đo hiện có theo hệ thống", ["Hệ thống", "Dụng cụ, đồng hồ đo"],
              [[_o(_hoa(HE_THONG.get(t.get("he_thong"), t.get("he_thong")))), _o(t.get("mo_ta"))]
               for t in tools], [4, 10])
    else:
        b.giu_cho("dụng cụ đo hiện có theo hệ thống", "dung_cu_do", "4.2")
    b.hinh_cho("dung_cu_do")

    b.heading("Đo đạc thiết bị chính", 2, "4.3.")
    if ng.kew.get("chapter4"):
        b.muc("ch4.do-thiet-bi", vi_tri="4.3")
        if not kew_chen.chen(b, ng.kew["chapter4"], "chapter4", "Kết quả đo thiết bị chính"):
            b.giu_cho("kết quả đo thiết bị chính (KEW)", "tep.kew.chapter4", "4.3")
    else:
        b.giu_cho("kết quả đo thiết bị chính (KEW)", "tep.kew.chapter4", "4.3")
    b.muc("ch4.nhan-xet-chung", vi_tri="4.3", facts=du_kien.do_kew(ng))
    b.hinh_cho("thiet_bi_chinh")

    _muc_can_bang(b, ng)

    b.heading("Tiềm năng tiết kiệm theo quá trình", 2, "4.5.")
    rows = [[_o(c.get("ten")), _o(c.get("tiem_nang"))] for c in steps if chu(c.get("tiem_nang"))]
    if rows:
        b.muc("ch4.tiem-nang", vi_tri="4.5", facts=du_kien.gop(
            du_kien.cong_doan(ng), du_kien.van_hanh(ng), du_kien.giai_phap(ng)))
        _bang(b, "Tiềm năng tiết kiệm năng lượng theo quá trình", ["Công đoạn", "Tiềm năng"],
              rows, [4, 10])
    else:
        b.giu_cho("tiềm năng tiết kiệm theo từng quá trình", "cong_doan.tiem_nang", "4.5")


def _muc_can_bang(b, ng):
    b.heading("Cân bằng năng lượng và sơ đồ năng lượng", 2, "4.4.")
    kq = ng.can_bang
    if not kq.chi_tiet:
        nhan = "danh mục thiết bị đủ công suất và chế độ vận hành để lập cân bằng"
        if kq.thieu:                    # chỉ in một ô vàng ngắn ở cuối mục
            ng.them_thieu("thiet_bi", nhan, "4.4")
        else:
            b.giu_cho(nhan, "thiet_bi", "4.4")
    else:
        dlnl = kq.tong_dlnl
        b.muc("ch4.can-bang", vi_tri="4.4", uoc_tinh_kwh=vn_num(kq.tong_uoc_tinh, 0),
              dien_kwh=vn_num(dlnl, 0) if is_num(dlnl) else None,
              khop_pct=phan_tram_khop(kq.khop) if kq.khop is not None else None,
              khoa={"dien_kwh": "tep.dlnl", "khop_pct": "tep.dlnl"})
        base = max(dlnl or 0, kq.tong_uoc_tinh) or 1
        items = sorted(kq.theo_he_thong.items(), key=lambda x: -x[1])
        names = [(_hoa(HE_THONG[k]), v) for k, v in items]
        if kq.chenh is not None and kq.chenh > 0:
            names.append(("Khác/chưa phân bổ", kq.chenh))
        body = [[text_cell(n), num_cell(v, 0), num_cell(v / base * 100, 1)] for n, v in names]
        if kq.chenh is not None and kq.chenh < 0:
            body.append([text_cell("Ước tính vượt số hóa đơn"), num_cell(kq.chenh, 0),
                         num_cell(kq.chenh / base * 100, 1)])
        if is_num(dlnl) and dlnl > 0:
            total = [C("Tổng điện năng kỳ cơ sở", bold=True), num_cell(dlnl, 0),
                     num_cell(dlnl / base * 100, 1)]
        else:
            total = [C("Tổng ước tính", bold=True), num_cell(kq.tong_uoc_tinh, 0),
                     num_cell(100, 1)]
        body.append(total)
        _bang(b, "Cân bằng điện năng theo hệ thống",
              ["Hệ thống", "Điện năng (kWh/năm)", "Tỷ lệ (%)"], body, [7, 4, 2.5])
        source = ([("Điện năng tiêu thụ", dlnl)] if is_num(dlnl) and dlnl > 0
                  else [("Điện năng ước tính", kq.tong_uoc_tinh)])
        b.figure([hinh.so_do_nang_luong(ng.tmp, source, [(n, v) for n, v in names if v > 0])],
                 "Sơ đồ năng lượng điện")
        b.muc("ch4.can-bang.nhan-xet", vi_tri="4.4", facts=du_kien.can_bang(ng))
    if kq.nguon_phat:
        b.para("Nguồn phát điện không tính vào điện tiêu thụ trong cân bằng: "
               f"{', '.join(kq.nguon_phat)}.")
    for t in kq.thieu:
        ng.them_thieu(t.khoa, t.nhan, t.vi_tri)
    if kq.thieu:
        truong = [x for t in kq.thieu for x in t.nhan.rpartition(": thiếu ")[2].split(", ")]
        b.rich_para([(cau_thieu(truong, len(kq.thieu)), "h")], style="Đoạn văn")


# ══════════════════════ Chương 5 ══════════════════════

def chuong_5(b, ng):
    b.mo_chuong(5, ten_chuong(ng, 5))
    b.heading("Các hệ thống cung cấp và sử dụng năng lượng", 2, "5.1.")
    devices = _ds(ng, "thiet_bi")
    lux = _ds(ng, "chieu_sang_do")
    k = 1
    _muc_dien(b, ng, [t for t in devices if t.get("he_thong") == "dien"])
    b.muc("ch5.ht.dien.nhan-xet", vi_tri="5.1.1", facts=du_kien.gop(
        du_kien.he_thong(ng, "dien"), du_kien.nguon_dien(ng), du_kien.do_kew(ng)))
    order = ("chieu_sang", "khi_nen", "lo_hoi", "dieu_hoa", "chiller", "lanh", "bom",
             "quat",
             "nuoc_thai", "dong_co", "nang_luong_tai_tao", "khac")
    for code in order:
        items = [t for t in devices if (t.get("he_thong") or "khac") == code]
        has_image = code in mau_cau.CHO_HINH and any(a.get("muc") == code
                                                     for a in _ds(ng, "anh"))
        if not (items or has_image or (code == "chieu_sang" and lux)):
            continue
        k += 1
        name = HE_THONG[code]
        b.heading(f"Hệ thống {name}" if code != "khac" else "Thiết bị khác", 3, f"5.1.{k}.")
        if items:
            b.muc(f"ch5.ht.{code}", vi_tri=f"5.1.{k}", ten_he_thong=name,
                  facts=du_kien.he_thong(ng, code))
            _bang_thiet_bi(b, items, f"Thiết bị hệ thống {name}" if code != "khac"
                           else "Thiết bị khác", chieu_sang=code == "chieu_sang")
        if code == "chieu_sang" and lux:
            docs = ", ".join(v["so_hieu"] for v in phap_ly.chon(ng.ngay, "chieu_sang"))
            b.muc("ch5.chieu-sang", vi_tri=f"5.1.{k}", vb_chieu_sang=docs or None)
            body = []
            for r in lux:
                got, need = r.get("lux_do"), r.get("lux_yeu_cau")
                verdict = "-" if not (is_num(got) and is_num(need)) else \
                    ("Đạt" if got >= need else "Không đạt")
                body.append([_o(r.get("khu_vuc")), C(so(got)), C(so(need)), C(verdict)])
            _bang(b, "Kết quả đo độ rọi", ["Khu vực", "Độ rọi đo (lux)", "Yêu cầu (lux)",
                                          "Đánh giá"], body, [6, 2.5, 2.5, 2.5])
        if code in mau_cau.CHO_HINH:
            b.hinh_cho(code)
        b.muc(f"ch5.ht.{code}.nhan-xet", vi_tri=f"5.1.{k}", facts=du_kien.he_thong(ng, code))

    _muc_52(b, ng)
    _muc_dlnl(b, ng)


def _muc_dien(b, ng, items):
    b.heading("Hệ thống điện", 3, "5.1.1.")
    b.muc("ch5.dien", vi_tri="5.1.1", facts=du_kien.gop(
        du_kien.nguon_dien(ng), du_kien.khao_sat(ng, "dien")))
    b.hinh_cho("so_do_dien")
    b.hinh_cho("tram_bien_ap")
    mba = _ds(ng, "may_bien_ap")
    if mba:
        _bang(b, "Thông số máy biến áp",
              ["Máy biến áp", "Công suất (kVA)", "Điện áp vào", "Điện áp ra", "Số lượng",
               "P0 (kW)", "Pk (kW)", "Hệ số tải (%)"],
              [[_o(m.get("ten")), C(so(m.get("s_kva"))), _o(m.get("dien_ap_vao")),
                _o(m.get("dien_ap_ra")), C(so(m.get("so_luong"))), C(so(m.get("p0_kw"))),
                C(so(m.get("pk_kw"))), C(so(m.get("tai_pct")))] for m in mba],
              [3, 1.8, 1.5, 1.5, 1.2, 1.2, 1.2, 1.5])
        losses = [m for m in mba if all(is_num(m.get(x)) for x in ("p0_kw", "pk_kw", "tai_pct"))]
        if losses:
            b.muc("ch5.mba", vi_tri="5.1.1")
            _bang(b, "Tổn thất công suất của máy biến áp",
                  ["Máy biến áp", "Tổn thất không tải mỗi máy (kW/máy)",
                   "Tổn thất có tải mỗi máy (kW/máy)", "Tổng tổn thất mỗi máy (kW/máy)"],
                  [[_o(m.get("ten")), num_cell(m["p0_kw"], 2),
                    num_cell(m["pk_kw"] * (m["tai_pct"] / 100) ** 2, 2),
                    num_cell(m["p0_kw"] + m["pk_kw"] * (m["tai_pct"] / 100) ** 2, 2)]
                   for m in losses], [5, 3, 3, 3])
        if any(is_num(m.get("p0_kw")) and is_num(m.get("pk_kw")) for m in mba):
            chat_luong.viet_cong_thuc_ton_that(b)
    else:
        b.giu_cho("thông số máy biến áp", "may_bien_ap", "5.1.1")
    gens = _ds(ng, "may_phat")
    if gens:
        _bang(b, "Máy phát điện dự phòng", ["Máy phát", "Công suất (kVA)", "Số lượng", "Ghi chú"],
              [[_o(g.get("ten")), C(so(g.get("s_kva"))), C(so(g.get("so_luong"))),
                _o(g.get("ghi_chu"))] for g in gens], [5, 2.5, 1.8, 5])
    b.hinh_cho("may_phat")
    if items:
        b.muc("ch5.ht.dien", vi_tri="5.1.1", ten_he_thong="điện",
              facts=du_kien.he_thong(ng, "dien"))
        _bang_thiet_bi(b, items, "Thiết bị hệ thống điện")
    if ng.kew.get("chapter5"):
        b.muc("ch5.chat-luong-dien", vi_tri="5.1.1",
              vb_chat_luong_dien=chat_luong.cau_dan(ng.ngay) or None)
        chat_luong.viet_gioi_han(b, ng)
        if kew_chen.chen(b, ng.kew["chapter5"], "chapter5", "Kết quả đo chất lượng điện"):
            return
    b.giu_cho("kết quả đo chất lượng điện (KEW)", "tep.kew.chapter5", "5.1.1")


# chèn khoảng trắng giữa số và đơn vị: "9000BTU/h"; chừa "m3", "2x9000", "R410A"
_DINH_SO = re.compile(r"(?<![\d.,])(?<![^\W\d_xX])(\d+(?:[.,]\d+)*)(?=(?![xX×]\s*\d)[^\W\d_])")


def _tong_kw(t) -> str:
    p = t.get("p_dinh_muc_kw") if is_num(t.get("p_dinh_muc_kw")) else t.get("p_do_kw")
    n = t.get("so_luong")
    if not (is_num(p) and is_num(n)):
        return "-"
    tong = p * n
    if abs(tong) >= 1:
        return so(tong)
    return vn_num(tong, 3).rstrip("0").rstrip(",")


def _bang_thiet_bi(b, items, caption: str, chieu_sang: bool = False):
    don_vi, he_so = ("W", 1000) if chieu_sang else ("kW", 1)
    cols = [("Tên thiết bị", "ten", 4.0), ("Loại", "loai", 1.8), ("SL", "so_luong", 0.9),
            (f"P định mức ({don_vi})", "p_dinh_muc_kw", 1.4),
            (f"P đo ({don_vi})", "p_do_kw", 1.3),
            ("Giờ/ ngày", "gio_ngay", 1.1), ("Ngày/ năm", "ngay_nam", 1.1),
            ("Áp suất làm việc", "ap_suat", 1.8), ("Năng suất", "nang_suat", 2.4),
            ("Tình trạng", "tinh_trang", 1.6), ("Khu vực", "khu_vuc", 2.0)]
    cols = [c for c in cols if c[1] == "ten" or any(t.get(c[1]) not in (None, "") for t in items)]
    cong_suat = [i for i, c in enumerate(cols) if c[1] in ("p_dinh_muc_kw", "p_do_kw")]
    if chieu_sang and cong_suat:
        cols.insert(cong_suat[-1] + 1, ("Tổng công suất (kW)", "_tong", 1.5))
    rows = []
    for i, t in enumerate(items, 1):
        row = [C(str(i))]
        for _h, key, _w in cols:
            v = t.get(key)
            if key in ("ten", "loai", "khu_vuc", "tinh_trang"):
                row.append(text_cell(chu(v) or "-"))
            elif key in ("ap_suat", "nang_suat"):          # giữ đơn vị người nhập
                text = _DINH_SO.sub(r"\1 ", chu(v))
                if text != chu(v) and getattr(b, "loc", None):     # dạng đã chèn khoảng trắng vẫn là chữ người nhập
                    b.loc.chu_giu.append(text)
                row.append(C(so(v) if is_num(v) else text or "-"))
            elif key == "_tong":
                row.append(C(_tong_kw(t)))
            else:
                row.append(C(so(v * he_so if is_num(v) and key.startswith("p_") else v)))
        rows.append(row)
    _bang(b, caption, ["TT"] + [c[0] for c in cols], rows, [0.8] + [c[2] for c in cols])


def _muc_52(b, ng):
    b.heading("Tiềm năng tiết kiệm năng lượng theo hệ thống", 2, "5.2.")
    items = []
    if ng.gp is not None:
        items += [_theo_he_thong(ng, s) for s in ng.gp.solutions]
    items += [f"{chu(c.get('ten'))}: {chu(c.get('tiem_nang'))}" for c in _ds(ng, "cong_doan")
              if chu(c.get("tiem_nang"))]
    notes = [n for n in _ds(ng, "khao_sat") if norm_text(n)]
    if items:
        b.muc("ch5.tiem-nang", vi_tri="5.2", facts=du_kien.gop(
            du_kien.giai_phap(ng), du_kien.da_lam(ng), du_kien.khao_sat(ng)))
        b.bullets(items)
    else:
        b.giu_cho("tiềm năng tiết kiệm theo hệ thống", "tep.gp", "5.2")
    if notes:
        b.para("Ghi nhận khi khảo sát:")
        b.bullets(notes)


def _theo_he_thong(ng, s) -> str:
    m = ng.gp_matches.get(id(s))
    group = m.entry.get("category_name") if m is not None and m.ok and m.entry else None
    return f"{group}: {norm_text(s.name)}" if group else norm_text(s.name)


def _muc_dlnl(b, ng):
    data = ng.dlnl
    if data is None:
        for no, title, label in (
                ("5.3", "Giá năng lượng", "biểu giá và giá trung bình năng lượng (file Excel DLNL)"),
                ("5.4", "Dữ liệu tiêu thụ năng lượng", "số liệu tiêu thụ theo tháng (file Excel DLNL)"),
                ("5.5", "Mức sử dụng năng lượng và đường cơ sở năng lượng",
                 "mức sử dụng năng lượng và đường cơ sở (file Excel DLNL)")):
            b.heading(title, 2, no + ".")
            b.giu_cho(label, "tep.dlnl", no)
            fuels = _ds(ng, "nhien_lieu")
            if no == "5.5":
                dinh_muc.viet(b, ng, "5.5.1.")
            if no == "5.4" and fuels:
                _bang(b, "Nhiên liệu, năng lượng sử dụng trong năm",
                      ["Loại", "Lượng/năm", "Đơn vị", "Đơn giá"],
                      [[_o(f.get("loai")), C(so(f.get("luong_nam"))), _o(f.get("don_vi")),
                        C(so(f.get("don_gia")))] for f in fuels], [4, 3, 2, 3])
        return
    unit = muc_su_dung.don_vi_san_luong(data, ng.nganh)
    tariff = bieu_gia.lap(ng, data.periods[0].year) if data.periods else None
    if tariff and not tariff["khung_gio"] and data.elec_tiers:
        ng.canh_bao.append("Nhóm giá điện đang chọn không áp dụng giá theo khung giờ nhưng Excel "
                           "DLNL có số liệu điện ba giá; kiểm tra lại thong_tin_chung."
                           "nhom_gia_dien.")
    gen_dlnl._write_price_section(b, data, "5.3", True, tariff=tariff)
    gen_dlnl._write_use_sections(b, data, calc.period_stats(data), ng.tmp, "5.4", b.rv)
    explain = mau_cau.giai_thich_co_so(ng.nganh) if ng.nganh in mau_cau.NGANH_DOI_TU else None
    regs = gen_dlnl._write_sec_sections(b, data, ng.tmp, "5.5", unit, b.rv, explain=explain)
    _cau_bo_diem(b, regs)
    k = 3 if regs else 2 if data.sec else 1
    if data.sec:
        muc_su_dung.viet_tong_hop(b, ng, f"5.5.{k}.")
        k += 1
    dinh_muc.viet(b, ng, f"5.5.{k}.")
    ng.canh_bao.extend(gen_dlnl._dlnl_warnings(data, regs))


def _cau_bo_diem(b, regs) -> None:
    """Đường cơ sở loại quá 20% số tháng thì nói rõ số tháng dùng."""
    parts = []
    for r in regs or []:
        if r.n_all and len(r.excluded or []) / r.n_all > 0.2:
            ten = r.name.partition("(")[0].strip()
            ten = ten if ten.upper() in ("TOE", "LPG", "CNG", "LNG", "DO", "FO") \
                else ten[:1].lower() + ten[1:]
            parts.append(f"{ten} dùng {r.n_all - len(r.excluded)}/{r.n_all} tháng")
    if parts:
        b.para("Do nhiều tháng bị loại, đường cơ sở chỉ được xây dựng từ một phần số liệu: "
               f"{', '.join(parts)}.")


# ══════════════════════ Chương 6 ══════════════════════

def chuong_6(b, ng):
    b.mo_chuong(6, ten_chuong(ng, 6))
    tt = _tt(ng)
    b.heading("Ràng buộc về tài chính", 2, "6.1.")
    rate = tt.get("ty_gia_usd")
    b.muc("ch6.tai-chinh", vi_tri="6.1", nam_co_so=ng.so_lieu.get("nam_co_so"),
          ty_gia_usd=vn_num(rate, 0) if is_num(rate) else None,
          khoa={"nam_co_so": "thong_tin_chung.nam_co_so",
                "ty_gia_usd": "thong_tin_chung.ty_gia_usd"})
    b.muc("ch6.chi-tieu", vi_tri="6.1")

    b.heading("Năng lượng và tiêu chuẩn áp dụng", 2, "6.2.")
    luoi = phap_ly.he_so_luoi(ng.ngay)
    b.muc("ch6.nang-luong", vi_tri="6.2", he_so_luoi=vn_num(luoi["gia_tri"], 4),
          vb_luoi=luoi["so_hieu"])
    _bang_nhiet_tri(b, ng, luoi)
    _bang_toe(b, ng)

    b.heading("Đánh giá các giải pháp", 2, "6.3.")
    b.muc("ch6.danh-gia", vi_tri="6.3")
    if not (ng.kew.get("table6") and kew_chen.chen(
            b, ng.kew["table6"], "table6", "Tổng hợp kết quả đo kiểm")):
        b.giu_cho("bảng tổng hợp kết quả đo kiểm (KEW)", "tep.kew.table6", "6.3")
    b.muc("ch6.thiet-ke", vi_tri="6.3", so_sanh_thiet_ke=_so_sanh(ng),
          khoa={"so_sanh_thiet_ke": "thiet_bi.p_do_kw"})
    b.muc("ch6.phan-nhom", vi_tri="6.3")
    groups = ng.gp.by_group() if ng.gp is not None else {}
    if groups:
        feature = {1: "Không hoặc chi phí đầu tư không đáng kể",
                   2: "Chi phí đầu tư trung bình",
                   3: "Chi phí đầu tư cao, có thể gián đoạn hoạt động khi lắp đặt"}
        rows = [[C(str(gen_gp.GROUP_NAME.get(g, g))),
                 text_cell("\n".join(f"Giải pháp {s.index}: {norm_text(s.name)}" for s in items)),
                 text_cell(feature.get(g, "-"))] for g, items in groups.items()]
        _bang(b, "Phân nhóm các giải pháp tiết kiệm năng lượng", ["Nhóm", "Giải pháp", "Đặc điểm"],
              rows, [1.5, 8, 4.5])
    else:
        b.giu_cho("phân nhóm giải pháp I, II, III (file Excel GP)", "tep.gp", "6.3")

    b.heading("Hạn chế và chiến lược năng lượng", 2, "6.4.")
    b.heading("Hạn chế", 3, "6.4.1.")
    b.muc("ch6.han-che", vi_tri="6.4.1", facts=du_kien.gop(
        du_kien.khao_sat(ng), du_kien.giai_phap(ng)))
    b.heading("Chiến lược sử dụng nhiên liệu hiện hành", 3, "6.4.2.")
    b.muc("ch6.hien-hanh", vi_tri="6.4.2", facts=du_kien.gop(
        du_kien.tieu_thu(ng), du_kien.da_lam(ng), du_kien.khao_sat(ng)))
    names = _nang_luong(ng)
    if names:
        b.para(f"Các dạng năng lượng đang sử dụng: {names}.")
    b.heading("Chiến lược năng lượng dài hạn", 3, "6.4.3.")
    b.muc("ch6.dai-han", vi_tri="6.4.3", facts=du_kien.gop(
        du_kien.giai_phap(ng), du_kien.tieu_thu(ng), du_kien.qlnl(ng)))


def _nang_luong(ng) -> str:
    if ng.dlnl is not None:
        names = [f.name for f in ng.dlnl.active_fuels()
                 if norm_text(f.name).lower() not in gen_dlnl.WATER_NAMES]
    else:
        names = [chu(f.get("loai")) for f in _ds(ng, "nhien_lieu")]
    return ", ".join(n for n in names if n)


def _so_sanh(ng) -> str | None:
    pairs = [(chu(t.get("ten")), t["p_do_kw"] / t["p_dinh_muc_kw"] * 100) for t in _ds(ng, "thiet_bi")
             if is_num(t.get("p_do_kw")) and is_num(t.get("p_dinh_muc_kw")) and t["p_dinh_muc_kw"] > 0]
    if not pairs:
        return None
    values = [v for _n, v in pairs]
    text = (f"So sánh thông số vận hành với thiết kế trên {len(pairs)} thiết bị có số đo: công suất "
            f"đo bằng từ {vn_num(min(values), 1)}% đến {vn_num(max(values), 1)}% công suất định "
            f"mức, trung bình {vn_num(sum(values) / len(values), 1)}%.")
    low = [n for n, v in pairs if v < 50 and n]
    if low:
        text += f" Thiết bị vận hành dưới 50% công suất định mức: {', '.join(low)}."
    return text


def _ten_nhien_lieu(name) -> str:
    """Hoa chữ đầu; DO, FO, LPG, CNG, LNG, TOE viết hoa cả từ."""
    text = norm_text(name)
    text = text[:1].upper() + text[1:]
    text = re.sub(r"(?<!\w)(fo|lpg|cng|lng|toe)(?!\w)", lambda m: m.group(1).upper(), text,
                  flags=re.I)
    # "do" còn là một từ tiếng Việt: chỉ đổi khi đi sau "dầu", "diesel"
    return re.sub(r"(?<!\w)(dầu|diesel)(\s+)do(?!\w)", lambda m: f"{m.group(1)}{m.group(2)}DO",
                  text, flags=re.I)


def _bang_nhiet_tri(b, ng, luoi):
    factors = getattr(ng.dlnl, "factors", None) or {}
    units = _don_vi_he_so(ng)
    heat, co2 = factors.get("nhiet_tri", {}), factors.get("co2", {})
    kg = luoi["gia_tri"] * 1000
    rows = [[text_cell("Điện lưới"), C("3.600 MJ/MWh"),
             C(f"{vn_num(kg, 1)} kg CO2/MWh ({vn_num(kg / 3.6, 1)} kg CO2/GJ)"),
             text_cell(f"Văn bản số {luoi['so_hieu']}")]]
    for name in sorted(set(heat) | set(co2)):
        if name == "điện":
            continue
        def o(section, values, label):
            if not is_num(values.get(name)):
                return C("-")
            unit = units.get((section, name)) or b.oc(
                None, f"tep.dlnl.don_vi.{section}.{name}",
                f"đơn vị {label} của {_ten_nhien_lieu(name)}", "6.2")
            return C(f"{_heso(values[name])} {unit}")

        rows.append([text_cell(_ten_nhien_lieu(name)), o("nhiet_tri", heat, "nhiệt trị"),
                     o("co2", co2, "hệ số phát thải"), text_cell("Excel DLNL")])
    _bang(b, "Nhiệt trị và hệ số phát thải",
          ["Dạng năng lượng", "Nhiệt trị", "Hệ số phát thải CO2", "Nguồn"], rows, [3, 2.6, 4.4, 3.6])


def _don_vi_he_so(ng) -> dict[tuple[str, str], str]:
    """(nhóm, tên nhiên liệu) -> đơn vị ở cột C sheet 01-Information (DlnlData không giữ)."""
    if ng.dlnl is None or not ng.dlnl.source_file:
        return {}
    import openpyxl

    out: dict[tuple[str, str], str] = {}
    try:
        wb = openpyxl.load_workbook(ng.dlnl.source_file, data_only=True)
        try:
            ws = next((w for w in wb.worksheets if "information" in w.title.lower()), None)
            section = None
            for r in range(1, ws.max_row + 1 if ws is not None else 1):
                a, name, unit = (norm_text(ws.cell(r, col).value) for col in (1, 2, 3))
                if a.isdigit():
                    low = name.lower()
                    section = next((s for word, s in (("nhiệt trị", "nhiet_tri"), ("co2", "co2"),
                                                      ("toe", "toe")) if word in low), None)
                elif section and name and unit:
                    out.setdefault((section, name.lower()), unit)
        finally:
            wb.close()
    except Exception as exc:                # noqa: BLE001 - thiếu đơn vị thì giữ chỗ
        ng.canh_bao.append(f"Không đọc được đơn vị hệ số trong Excel DLNL: {exc}")
    return out


_TOE = (("Điện", 0.0001543, "TOE/kWh"), ("Than cám loại 1, 2", 0.70, "TOE/tấn"),
        ("Than cám loại 3, 4", 0.60, "TOE/tấn"), ("Than cám loại 5, 6", 0.50, "TOE/tấn"),
        ("Dầu DO", 1.02, "TOE/tấn"), ("Khí tự nhiên", 900, "TOE/triệu m³"),
        ("Nhiên liệu phản lực", 1.05, "TOE/tấn"))


def _bang_toe(b, ng):
    docs = ", ".join(v["so_hieu"] for v in phap_ly.chon(ng.ngay, "toe"))
    rows = [[text_cell(n), C(_heso(v)), C(u), text_cell(f"Công văn {docs}")] for n, v, u in _TOE]
    known = {"điện", "dầu do"}
    extra = (getattr(ng.dlnl, "factors", None) or {}).get("toe", {})
    units = _don_vi_he_so(ng)
    for name, value in extra.items():
        if name not in known:
            unit = units.get(("toe", name)) or b.oc(
                None, f"tep.dlnl.don_vi.toe.{name}",
                f"đơn vị hệ số TOE của {_ten_nhien_lieu(name)}", "6.2")
            rows.append([text_cell(_ten_nhien_lieu(name)), C(_heso(value)), C(unit),
                         text_cell("Excel DLNL")])
    _bang(b, "Hệ số quy đổi TOE", ["Nhiên liệu", "Hệ số", "Đơn vị", "Nguồn"], rows,
          [4.5, 2, 3, 4])


def _heso(v) -> str:
    if not is_num(v):
        return "-"
    text = f"{v:,.7f}".rstrip("0").rstrip(".")
    return text.translate(str.maketrans(",.", ".,"))


# ══════════════════════ Chương 7 ══════════════════════

def chuong_7(b, ng):
    b.mo_chuong(7, ten_chuong(ng, 7))
    if ng.gp is not None:
        with _loc_hep(b):
            gen_gp._build_gp(b, ng.gp, ng.gp_matches, b.rv, include_summary=False,
                             base_year_toe=ng.so_lieu.get("tong_toe"),
                             base_year_label=ng.so_lieu.get("nam_co_so"))
    else:
        for no, title, label in (
                ("7.1", "Danh sách các giải pháp tiết kiệm năng lượng",
                 "danh sách giải pháp (file Excel GP)"),
                ("7.2", "Phân tích các giải pháp tiết kiệm năng lượng (TKNL)",
                 "phân tích từng giải pháp (file Excel GP)"),
                ("7.3", "Kết luận và kiến nghị", "kết luận, kiến nghị (file Excel GP)")):
            b.heading(title, 2, no + ".")
            b.giu_cho(label, "tep.gp", no)

    b.heading("Chương trình thực hiện các giải pháp", 2, "7.4.")
    _chuong_trinh(b, ng)
    b.muc("ch7.cac-ben", vi_tri="7.4")
    b.muc("ch7.thuan-loi", vi_tri="7.4", facts=du_kien.gop(
        du_kien.giai_phap(ng), du_kien.van_hanh(ng), du_kien.qlnl(ng)))

    b.heading("Giám sát, đo lường, kiểm chứng và định mức sau giải pháp", 2, "7.5.")
    b.muc("ch7.giam-sat", vi_tri="7.5", facts=du_kien.gop(
        du_kien.giai_phap(ng), du_kien.dung_cu(ng)))
    base = ng.so_lieu.get("dien_kwh")
    saved = ng.gp.totals()["save_elec_kwh"] if ng.gp is not None else None
    if is_num(base) and is_num(saved):
        b.muc("ch7.dinh-muc", vi_tri="7.5", tiet_kiem_kwh=vn_num(saved, 0),
              dien_sau_kwh=vn_num(base - saved, 0))
    else:
        b.giu_cho("định mức tiêu thụ sau giải pháp (cần số liệu DLNL và GP)",
                  "tep.gp" if ng.gp is None else "tep.dlnl", "7.5")
    dinh_muc.cau_sau_giai_phap(b, ng)
    b.hinh_cho("do_luong")

    b.heading("Tổ chức quản lý năng lượng và khuyến nghị", 2, "7.6.")
    b.muc("ch7.qlnl", vi_tri="7.6", facts=du_kien.qlnl(ng))
    if ng.gp is not None and ng.gp.solutions:
        b.muc("ch7.khuyen-nghi", vi_tri="7.6")
        b.bullets([_theo_he_thong(ng, s) for s in ng.gp.solutions])
    else:
        b.giu_cho("khuyến nghị theo hệ thống", "tep.gp", "7.6")


def _chuong_trinh(b, ng):
    plan = _ds(ng, "ke_hoach")
    gp = ng.gp
    if plan:
        # số trong ke_hoach là số của Excel GP (orig_index), không phải số trong báo cáo
        by_index: dict = {}
        trung: set = set()
        for s in gp.solutions if gp else []:
            number = s.orig_index
            if number is None and not s.library_only:
                number = s.index
            if number is not None and by_index.setdefault(str(number), s) is not s:
                trung.add(str(number))
        rows = []
        for p in plan:
            raw = p.get("giai_phap")
            name = chu(int(raw) if is_num(raw) and raw == int(raw) else raw)
            if gp is None and name.isdigit():
                ng.canh_bao.append(f"ke_hoach: chưa có Excel GP nên không tra được tên giải pháp "
                                   f"số {name}.")
                name = ""
            elif name.isdigit():
                s = by_index.get(name)
                if name in trung:
                    ng.canh_bao.append(f"ke_hoach: số {name} bị trùng trong Excel GP; đang lấy "
                                       "giải pháp đầu tiên, hãy đánh số lại.")
                if s is None:
                    ng.canh_bao.append(f"ke_hoach: Excel GP không có giải pháp số {name}.")
                    name = ""
                else:
                    if str(s.index) != name:
                        ng.canh_bao.append(f"ke_hoach: giải pháp số {name} trong Excel GP là Giải "
                                           f"pháp {s.index} trong báo cáo.")
                    name = norm_text(s.name)
            rows.append([text_cell(b.oc(name, "ke_hoach.giai_phap", "tên giải pháp", "7.4"))]
                        + [C(b.oc(p.get(k), f"ke_hoach.{k}", label, "7.4")) for k, label in
                           (("bat_dau", "thời điểm bắt đầu"), ("ket_thuc", "thời điểm kết thúc"),
                            ("phu_trach", "người phụ trách"))])
        heads = ["Giải pháp", "Bắt đầu", "Kết thúc", "Phụ trách"]
        widths = [7, 2.2, 2.2, 3]
    elif gp is not None and gp.solutions:
        _phases, by_solution = gen_gp._phases_of(gp)
        rows = []
        for s in gp.solutions:
            phase = ", ".join(x.replace("\n", " ") for x in by_solution.get(id(s), []))
            rows.append([text_cell(norm_text(s.name)),
                         C(b.oc(phase, "ke_hoach.giai_doan", "giai đoạn", "7.4")),
                         C(b.oc(None, "ke_hoach.bat_dau", "bắt đầu", "7.4")),
                         C(b.oc(None, "ke_hoach.ket_thuc", "kết thúc", "7.4")),
                         C(b.oc(None, "ke_hoach.phu_trach", "phụ trách", "7.4"))])
        heads = ["Giải pháp", "Giai đoạn", "Bắt đầu", "Kết thúc", "Phụ trách"]
        widths = [5, 2.8, 2.2, 2.2, 2.2]
    else:
        b.giu_cho("chương trình thực hiện các giải pháp", "ke_hoach", "7.4")
        return
    b.muc("ch7.chuong-trinh", vi_tri="7.4")
    _bang(b, "Chương trình thực hiện các giải pháp", heads, rows, widths)


# ══════════════════════ Phụ lục ══════════════════════

def phu_luc(b, ng):
    b.end_landscape()
    b.chapter = "PL"
    p = b.heading("PHỤ LỤC", 1)
    p.paragraph_format.page_break_before = True
    p._p.get_or_add_pPr().get_or_add_numPr().get_or_add_numId().val = 0

    b.heading("Phụ lục 1. Chứng chỉ kiểm toán viên năng lượng", 2)
    images = b.anh_cua("chung_chi_ktv")
    for path, _caption in images:
        b.anh_giua(path, rong=15, cao=21)
    if not images:
        b.giu_cho("ảnh chứng chỉ kiểm toán viên năng lượng", "anh.chung_chi_ktv", "Phụ lục 1")

    b.heading("Phụ lục 2. Bảng tính và hình ảnh", 2)
    tep = ng.ho_so.get("tep") or {}
    files = [os.path.basename(tep[k].replace("\\", "/")) for k in ("dlnl", "gp") if tep.get(k)]
    if files:
        b.muc("phu-luc.bang-tinh", vi_tri="Phụ lục 2")
        b._khong_loc = True
        b.bullets(files)
        b._khong_loc = False
    else:
        b.giu_cho("các file Excel tính toán gửi kèm", "tep.gp", "Phụ lục 2")
    for path, caption in b.anh_cua("phu_luc"):
        b.anh_giua(path)
        if caption:
            b._khong_loc = True
            b.para(caption, italic=True, align="center")
            b._khong_loc = False

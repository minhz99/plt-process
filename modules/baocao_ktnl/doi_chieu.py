"""Đối chiếu báo cáo với các mục của Phụ lục III.B TT 64/2026/TT-BCT và kiểm số chéo."""
from __future__ import annotations

import os
import re

from docx import Document
from docx.oxml.ns import qn

from modules.ktnl.vnnum import is_num, norm_text, vn_num

DU, THIEU, MOT_PHAN = "đủ", "thiếu", "một phần"
TEN_DIEN = ("điện", "điện năng", "điện lưới")
_TEN_NUOC = ("nước", "nuoc", "water", "nước sạch")
_BAC = {THIEU: 0, MOT_PHAN: 1, DU: 2}


def _d(id_muc: str, chuong: int, noi_dung: str, de_muc: str, *khoa: str) -> dict:
    return {"id": id_muc, "chuong": chuong, "noi_dung": noi_dung, "de_muc": de_muc,
            "khoa_thieu": list(khoa)}


# de_muc: số mục "4.4", hoặc "@chữ" để tìm theo tên đề mục
DANH_MUC: list[dict] = [
    _d("ch1.giai-phap", 1, "Bảng tổng hợp giải pháp", "1.5", "tep.gp"),
    _d("ch1.kha-nang", 1, "Khả năng triển khai", "1.3", "tep.gp"),
    _d("ch1.ke-hoach", 1, "Kế hoạch thực hiện", "1.4", "tep.gp"),
    _d("ch2.co-so", 2, "Thông tin cơ sở", "2.1.1", "thong_tin_chung.ten", "thong_tin_chung.dia_chi"),
    _d("ch2.thoi-gian", 2, "Thời gian kiểm toán", "2.2", "thong_tin_chung.ngay_khao_sat_tu",
       "thong_tin_chung.ngay_khao_sat_den"),
    _d("ch2.nhom", 2, "Nhóm kiểm toán", "2.1.4", "kiem_toan_vien.ten", "nhom_co_so"),
    _d("ch2.pham-vi", 2, "Phạm vi", "2.2", "pham_vi"),
    _d("ch2.phuong-phap", 2, "Phương pháp", "2.3"),
    _d("ch2.thiet-bi-do", 2, "Thiết bị đo", "2.4", "thiet_bi_do"),
    _d("ch3.phat-trien", 3, "Quá trình phát triển", "3.1.1", "thong_tin_chung.gioi_thieu",
       "thong_tin_chung.lich_su"),
    _d("ch3.nguyen-lieu", 3, "Nguyên liệu, sản phẩm", "3.2", "tep.dlnl"),
    _d("ch3.gio-van-hanh", 3, "Giờ vận hành", "3.2", "van_hanh"),
    _d("ch3.bieu-do", 3, "Biểu đồ sử dụng năng lượng", "5.4", "tep.dlnl"),
    _d("ch4.cong-doan", 4, "Công đoạn và sơ đồ", "4.1", "cong_doan"),
    _d("ch4.can-bang", 4, "Cân bằng và sơ đồ năng lượng", "4.4", "thiet_bi"),
    _d("ch4.tiem-nang", 4, "Tiềm năng theo quá trình", "4.5", "cong_doan.tiem_nang"),
    _d("ch5.so-do", 5, "Sơ đồ cấp điện", "5.1.1", "anh.so_do_dien"),
    _d("ch5.bieu-gia", 5, "Biểu giá năng lượng", "5.3", "tep.dlnl"),
    _d("ch5.dien", 5, "Điện theo tháng, ba khung giá", "5.4", "tep.dlnl"),
    _d("ch5.nhien-lieu", 5, "Nhiên liệu", "5.4", "tep.dlnl"),
    _d("ch5.khi-nen", 5, "Khí nén", "@Hệ thống khí nén"),
    _d("ch5.nuoc", 5, "Nước", "5.4", "tep.dlnl"),
    _d("ch5.muc-su-dung", 5, "Mức sử dụng năng lượng", "5.5", "tep.dlnl"),
    _d("ch5.dinh-muc", 5, "So sánh định mức tiêu hao năng lượng", "@So sánh với định mức",
       "dinh_muc"),
    _d("ch6.thiet-ke", 6, "So sánh vận hành với thiết kế", "6.3", "thiet_bi.p_do_kw"),
    _d("ch6.phan-nhom", 6, "Phân nhóm giải pháp", "6.3", "tep.gp"),
    _d("ch6.tai-chinh", 6, "Ràng buộc tài chính", "6.1", "thong_tin_chung.ty_gia_usd"),
    _d("ch6.tieu-chuan", 6, "Năng lượng và tiêu chuẩn", "6.2"),
    _d("ch6.danh-gia", 6, "Đánh giá giải pháp", "6.3", "tep.kew.table6"),
    _d("ch6.han-che", 6, "Hạn chế", "6.4.1"),
    _d("ch6.hien-hanh", 6, "Chiến lược nhiên liệu hiện hành", "6.4.2", "ch6.hien-hanh"),
    _d("ch6.dai-han", 6, "Chiến lược dài hạn", "6.4.3"),
    _d("ch7.mo-ta", 7, "Mô tả giải pháp", "7.2", "tep.gp"),
    _d("ch7.chuong-trinh", 7, "Chương trình thực hiện", "7.4", "ke_hoach", "ke_hoach.bat_dau"),
    _d("ch7.cac-ben", 7, "Các bên tham gia, khó khăn, thuận lợi", "7.4", "ch7.thuan-loi"),
    _d("ch7.chi-phi", 7, "Chi phí và hoàn vốn", "7.2", "tep.gp"),
    _d("ch7.dinh-muc", 7, "Định mức sau giải pháp", "7.5", "tep.gp", "tep.dlnl"),
    _d("ch7.to-chuc", 7, "Tổ chức quản lý năng lượng", "7.6"),
    _d("ch7.khuyen-nghi", 7, "Khuyến nghị", "7.6", "tep.gp"),
]

_SO_MUC = re.compile(r"^(\d+(?:\.\d+)+)\.\s")
_GIU = "[Cần bổ sung"


def _text(el) -> str:
    return "".join(t.text or "" for t in el.iter(qn("w:t")))


def _khoi(docx_path: str):
    """(phần tử thân, cấp đề mục hoặc None) theo thứ tự."""
    doc = Document(docx_path)
    levels = {doc.styles[f"heading {n}"].style_id: n for n in (1, 2, 3)}
    out = []
    for el in doc.element.body.iterchildren():
        level = None
        if el.tag == qn("w:p"):
            st = el.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
            level = levels.get(st.get(qn("w:val"))) if st is not None else None
        out.append((el, level))
    return out


def _muc(blocks, de_muc: str):
    """Các phần tử thuộc một đề mục; None nếu không có đề mục."""
    for i, (el, level) in enumerate(blocks):
        if not level:
            continue
        title = norm_text(_text(el))
        hit = (de_muc[1:] in title) if de_muc.startswith("@") else title.startswith(de_muc + ". ")
        if not hit:
            continue
        body = []
        for other, other_level in blocks[i + 1:]:
            if other_level and other_level <= level:
                break
            body.append((other, other_level))
        return title, body
    return None


def _co_noi_dung(body) -> tuple[bool, bool]:
    """(có nội dung thật, có giữ chỗ)."""
    content = holder = False
    for el, level in body:
        if level:
            continue
        if el.tag == qn("w:sectPr"):
            continue
        text = _text(el).strip()
        if _GIU in text:
            holder = True
            if el.tag == qn("w:tbl"):
                content = True
        elif text or next(el.iter(qn("w:drawing")), None) is not None:
            content = True
    return content, holder


def _co_so(values) -> bool:
    return any(is_num(v) and v != 0 for v in values)


def _theo_du_lieu(ng, id_muc: str) -> tuple[str, str] | None:
    """Trạng thái theo số liệu thật của các mục dùng chung một đề mục; None nếu không xét."""
    data = ng.dlnl
    fuels = data.active_fuels() if data is not None else []
    names = [norm_text(f.name).lower() for f in fuels]

    def hai_phan(a: bool, b: bool, ten_a: str, ten_b: str):
        lack = [t for ok, t in ((a, ten_a), (b, ten_b)) if not ok]
        status = DU if not lack else MOT_PHAN if len(lack) == 1 else THIEU
        return status, f"chưa có số liệu {', '.join(lack)}" if lack else ""

    if id_muc == "ch3.nguyen-lieu":
        mat = data is not None and any(_co_so(s.qty.values()) for s in data.materials)
        prod = data is not None and (_co_so(data.product_month.values())
                                     or any(_co_so(s.qty.values()) for s in data.products))
        return hai_phan(mat, prod, "nguyên liệu", "sản phẩm")
    if id_muc == "ch5.dien":
        month = any(n in TEN_DIEN for n in names)
        tiers = data is not None and _co_so(data.elec_tiers.values())
        return hai_phan(month, tiers, "điện theo tháng", "điện ba khung giá")
    if id_muc == "ch5.nhien-lieu":
        if any(not n.startswith("điện") and n not in _TEN_NUOC for n in names):
            return DU, ""
        return THIEU, "chưa có số liệu nhiên liệu; nếu cơ sở không dùng thì ghi rõ trong báo cáo"
    if id_muc == "ch5.nuoc":
        if any(n in _TEN_NUOC for n in names):
            return DU, ""
        return THIEU, "chưa có số liệu nước"
    return None


def doi_chieu(ng, docx_path: str) -> list[dict]:
    blocks = _khoi(docx_path)
    missing = {t.khoa for t in ng.thieu}
    out = []
    for item in DANH_MUC:
        found = _muc(blocks, item["de_muc"])
        note, place = "", item["de_muc"].lstrip("@")
        lack = [k for k in item["khoa_thieu"] if k in missing]
        if found is None:
            status = THIEU
            if item["id"] == "ch5.khi-nen":
                note = ("chưa khai báo hệ thống khí nén; nếu cơ sở không có thì ghi rõ trong "
                        "báo cáo")
            else:
                note = "không có đề mục"
        else:
            place = found[0]
            content, holder = _co_noi_dung(found[1])
            if not content or (lack and len(lack) == len(item["khoa_thieu"])):
                status = THIEU
            elif holder or lack:
                status = MOT_PHAN
            else:
                status = DU
            note = ", ".join(lack)
        real = _theo_du_lieu(ng, item["id"])
        if real is not None:
            status = min(status, real[0], key=_BAC.get)
            note = "; ".join(x for x in (note, real[1]) if x)
        out.append({**item, "trang_thai": status, "vi_tri": place, "ghi_chu": note})
    return out


# ── kiểm số chéo ──

def _so(text: str) -> float | None:
    s = text.strip().replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _bang_sau_chu_thich(docx_path: str) -> dict[str, list[list[str]]]:
    """Chú thích bảng (bỏ số) -> các hàng chữ của bảng ngay sau."""
    doc = Document(docx_path)
    out: dict[str, list[list[str]]] = {}
    caption = None
    for el in doc.element.body.iterchildren():
        if el.tag == qn("w:p"):
            m = re.match(r"^Bảng \w+\.\d+\.\s*(.*)$", _text(el).strip())
            if m and next(el.iter(qn("w:hyperlink")), None) is None:
                caption = m.group(1)
            elif _text(el).strip():
                caption = None
        elif el.tag == qn("w:tbl") and caption:
            out.setdefault(caption, [[norm_text(_text(c)) for c in tr.findall(qn("w:tc"))]
                                     for tr in el.findall(qn("w:tr"))])
            caption = None
    return out


def _tim_bang(tables, prefix: str):
    return next((rows for cap, rows in tables.items() if cap.startswith(prefix)), None)


def _lech(a, b) -> bool:
    return abs(a - b) > max(1.0, abs(b) * 0.005)


def kiem_so(ng, docx_path: str) -> list[str]:
    """Đọc lại số từ bảng trong file đã lưu và so giữa các chương."""
    tables = _bang_sau_chu_thich(docx_path)
    out: list[str] = []
    base = ng.so_lieu.get("dien_kwh")

    def compare(value, where, other, other_where, label):
        if value is not None and other is not None and _lech(value, other):
            out.append(f"{label} lệch: {where} ghi {vn_num(value, 1)}, {other_where} ghi "
                       f"{vn_num(other, 1)}.")

    energy = _tim_bang(tables, "Tiêu thụ năng lượng kỳ cơ sở")
    if energy and is_num(base):
        for row in energy:
            if len(row) > 2 and row[0].lower() in TEN_DIEN:
                value = _so(row[2])
                if value is not None and row[1].lower() == "mwh":
                    value *= 1000
                compare(value, "bảng mục 1.1", base, "Excel DLNL", "Điện năng kỳ cơ sở")
    balance = _tim_bang(tables, "Cân bằng điện năng")
    if balance and is_num(base):
        for row in balance:
            if row and row[0].startswith("Tổng điện năng"):
                compare(_so(row[1]), "bảng cân bằng mục 4.4", base, "Excel DLNL",
                        "Điện năng kỳ cơ sở")
    gp = ng.gp
    if gp is None:
        return out
    if is_num(gp.elec_year_kwh) and is_num(base):
        compare(float(gp.elec_year_kwh), "Excel GP", base, "Excel DLNL",
                "Tổng điện năng kỳ cơ sở")
    summary = _tim_bang(tables, "Tiềm năng tiết kiệm năng lượng và ước tính")
    table15 = _tim_bang(tables, "Tổng hợp các giải pháp tiết kiệm năng lượng")
    totals = gp.totals()
    if summary and summary[-1] and summary[-1][0].startswith("Tổng"):
        invest = _so(summary[-1][-3])
        save = _so(summary[-1][-2])
        compare(invest, "bảng mục 1.2", totals["invest"], "Excel GP", "Tổng đầu tư (triệu VNĐ)")
        compare(save, "bảng mục 1.2", totals["save_cost"], "Excel GP",
                "Tổng tiết kiệm chi phí (triệu VNĐ/năm)")
        if table15 and invest is not None:
            v15 = _so(table15[-1][-3])
            compare(None if v15 is None else v15 / 1000, "bảng mục 1.5", invest, "bảng mục 1.2",
                    "Tổng đầu tư (triệu VNĐ)")
    n = len(gp.solutions)
    counts = []
    if table15:
        counts.append(("bảng mục 1.5", len(table15) - 2))
    groups = _tim_bang(tables, "Phân nhóm các giải pháp")
    if groups:
        counts.append(("bảng phân nhóm mục 6.3",
                       sum(len(re.findall(r"Giải pháp \d+:", r[1])) for r in groups[1:])))
    listing = _tim_bang(tables, "Danh sách các giải pháp")
    if listing:
        counts.append(("danh sách mục 7.1", len(listing) - 1))
    for where, count in counts:
        if count != n:
            out.append(f"Số giải pháp lệch: {where} có {count}, Excel GP có {n}.")
    return out


def ghi_md(thu_muc: str, ket_qua: list[dict], canh_bao: list[str], thieu=()) -> str:
    """Ghi ra/doi-chieu.md."""
    lines = ["# Đối chiếu với Phụ lục III.B Thông tư 64/2026/TT-BCT", "",
             "| Chương | Nội dung | Trạng thái | Vị trí | Ghi chú |", "|---|---|---|---|---|"]
    lines += [f"| {i['chuong']} | {i['noi_dung']} | {i['trang_thai']} | {i['vi_tri']} | "
              f"{i['ghi_chu']} |" for i in ket_qua]
    lines += ["", "## Cảnh báo", ""] + ([f"- {c}" for c in canh_bao] or ["(Không có)"])
    lines += ["", "## Còn thiếu", ""] + ([f"- {t.vi_tri}: {t.nhan} ({t.khoa})" for t in thieu]
                                        or ["(Không có)"])
    folder = os.path.join(thu_muc, "ra")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "doi-chieu.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path

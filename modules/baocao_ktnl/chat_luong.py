"""Giới hạn chất lượng điện theo QCVN 26:2025/BCT và công thức tổn thất máy biến áp."""
from __future__ import annotations

from modules.baocao_ktnl import phap_ly
from modules.ktnl.docx_kit import C, TableSpec, text_cell

# (thông số, phạm vi áp dụng, giới hạn) theo mục 1.6.1 QCVN 26:2025/BCT
_GIOI_HAN = (
    ("Độ lệch điện áp", "Tại điểm đấu nối khách hàng", "±5%"),
    ("Hệ số công suất cosφ", "Khách hàng có công suất cực đại từ 40 kW", "≥ 0,9"),
    ("THD điện áp (tổng / riêng lẻ)", "Cấp 110 kV", "3,0% / 1,5%"),
    ("THD điện áp (tổng / riêng lẻ)", "Trung áp", "5,0% / 3,0%"),
    ("THD điện áp (tổng / riêng lẻ)", "Hạ áp", "8,0% / 5,0%"),
    ("TDD dòng điện (tổng / riêng lẻ)", "Cấp 110 kV", "4,0% / 3,5%"),
    ("TDD dòng điện (tổng / riêng lẻ)", "Trung áp", "8,0% / 7,0%"),
    ("TDD dòng điện (tổng / riêng lẻ)", "Hạ áp, từ 50 kW", "12% / 10%"),
    ("TDD dòng điện (tổng / riêng lẻ)", "Hạ áp, dưới 50 kW", "20% / 15%"),
)


def van_ban(ngay) -> list[dict]:
    """Văn bản dẫn ở mục chất lượng điện: có QCVN hiệu lực thì chỉ dẫn QCVN."""
    docs = phap_ly.chon(ngay, "chat_luong_dien")
    return [v for v in docs if v["so_hieu"].startswith("QCVN")] or docs


def cau_dan(ngay) -> str:
    return ", ".join(v["so_hieu"] if v["so_hieu"].startswith("QCVN")
                     else f"Thông tư số {v['so_hieu']}" for v in van_ban(ngay))


def viet_gioi_han(b, ng) -> None:
    if not any(v["so_hieu"].startswith("QCVN") for v in van_ban(ng.ngay)):
        return
    b.table(TableSpec(
        caption="Giới hạn chất lượng điện theo QCVN 26:2025/BCT (mục 1.6.1)",
        header=[[C("Thông số"), C("Phạm vi áp dụng"), C("Giới hạn")]],
        rows=[[text_cell(a), text_cell(p), C(v)] for a, p, v in _GIOI_HAN], widths=[5, 6, 3]))


def viet_cong_thuc_ton_that(b) -> None:
    b.para("Tổn thất công suất tác dụng của máy biến áp được tính theo công thức:")
    b.para("ΔP = P0 + Pk × β²", italic=True, align="center")
    b.para("Trong đó: P0 là tổn thất không tải (kW), Pk là tổn thất có tải định mức (kW), "
           "β là hệ số tải của máy biến áp.")

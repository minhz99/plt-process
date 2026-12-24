"""Nhóm, thứ tự và nhãn tiếng Việt của biểu mẫu hồ sơ; kiểu dữ liệu đọc từ `ho_so`."""
from __future__ import annotations

import re

from modules.baocao_ktnl import dinh_muc, ho_so, mau_cau

TEN_NGANH = {"nha_may": "Nhà máy", "benh_vien": "Bệnh viện", "toa_nha": "Toà nhà"}
TEN_NHOM_GIA = {"san_xuat": "Sản xuất", "benh_vien": "Bệnh viện, trường học",
                "hcsn": "Hành chính sự nghiệp, chiếu sáng công cộng",
                "kinh_doanh": "Kinh doanh"}
_DAI = ("gioi_thieu", "lich_su", "nhan_xet", "mo_ta", "ghi_chu")

NHAN_DOI_TUONG = {
    "thong_tin_chung": {
        "ten": "Tên cơ sở", "ten_ngan": "Tên viết tắt", "dia_chi": "Địa chỉ",
        "nguoi_dai_dien": "Người đại diện", "chuc_vu": "Chức vụ", "dien_thoai": "Điện thoại",
        "email": "Email", "ma_so_thue": "Mã số thuế", "nam_hoat_dong": "Năm bắt đầu hoạt động",
        "dien_tich_m2": "Diện tích (m2)", "so_lao_dong": "Số lao động",
        "ngay_bao_cao": "Ngày lập báo cáo", "ngay_khao_sat_tu": "Khảo sát từ ngày",
        "ngay_khao_sat_den": "Khảo sát đến ngày", "nam_co_so": "Năm cơ sở",
        "ty_gia_usd": "Tỷ giá USD (đồng)", "gioi_thieu": "Giới thiệu cơ sở",
        "lich_su": "Lịch sử hình thành", "nhom_gia_dien": "Nhóm giá điện"},
    "don_vi_tu_van": {
        "ten": "Tên đơn vị tư vấn", "dia_chi": "Địa chỉ", "dien_thoai": "Điện thoại",
        "email": "Email", "nguoi_dai_dien": "Người đại diện", "chuc_vu": "Chức vụ"},
    "qlnl": {
        "chinh_sach": "Chính sách năng lượng", "to_chuc": "Tổ chức quản lý",
        "dong_luc": "Tạo động lực", "do_luong": "Đo lường, theo dõi",
        "truyen_thong": "Truyền thông, đào tạo", "dau_tu": "Đầu tư", "nhan_xet": "Nhận xét"},
}

# ds: (tên bảng, {trường: nhãn})
NHAN_BANG = {
    "kiem_toan_vien": ("Kiểm toán viên", {
        "ten": "Họ tên", "vai_tro": "Vai trò", "so_chung_chi": "Số chứng chỉ"}),
    "nhom_co_so": ("Nhóm phối hợp của cơ sở", {"ten": "Họ tên", "chuc_vu": "Chức vụ"}),
    "thiet_bi_do": ("Thiết bị đo sử dụng", {
        "ten": "Tên thiết bị đo", "ma_hieu": "Mã hiệu", "so_luong": "Số lượng",
        "nuoc_sx": "Nước sản xuất"}),
    "thiet_bi": ("Thiết bị tiêu thụ năng lượng", {
        "ten": "Tên thiết bị", "he_thong": "Hệ thống", "loai": "Loại", "so_luong": "Số lượng",
        "p_dinh_muc_kw": "Công suất định mức (kW)", "p_do_kw": "Công suất đo (kW)",
        "gio_ngay": "Giờ mỗi ngày", "ngay_nam": "Ngày mỗi năm",
        "he_so_su_dung": "Hệ số sử dụng (0-1)", "bien_tan": "Biến tần", "tai_pct": "Mức tải (%)",
        "cosphi": "Cos phi", "thdi_pct": "THDi (%)", "thdu_pct": "THDu (%)",
        "nguon": "Nguồn cấp", "khu_vuc": "Khu vực", "ghi_chu": "Ghi chú",
        "cong_doan": "Công đoạn", "tinh_can_bang": "Tính vào cân bằng", "tdd_pct": "TDD (%)",
        "ap_suat": "Áp suất làm việc", "nang_suat": "Năng suất", "tinh_trang": "Tình trạng"}),
    "nhien_lieu": ("Nhiên liệu", {
        "loai": "Loại nhiên liệu", "luong_nam": "Lượng mỗi năm", "don_vi": "Đơn vị",
        "don_gia": "Đơn giá"}),
    "dinh_muc": ("Định mức năng lượng", {
        "ma": "Mục định mức", "ten": "Tên sản phẩm, công đoạn",
        "quy_mo": "Quy mô (theo đơn vị của định mức)",
        "san_luong_qd": "Sản lượng quy đổi theo đơn vị định mức", "dien_kwh": "Điện (kWh)",
        "nhiet_mj": "Nhiệt (MJ)", "sec_thuc_te": "SEC thực tế nhập tay",
        "dinh_muc_nhap": "Định mức nhập tay", "ghi_chu": "Ghi chú"}),
    "van_hanh": ("Chế độ vận hành", {
        "khu_vuc": "Khu vực", "gio_ngay": "Giờ mỗi ngày", "ngay_nam": "Ngày mỗi năm",
        "ghi_chu": "Ghi chú"}),
    "cong_doan": ("Công đoạn", {
        "ten": "Tên công đoạn", "mo_ta": "Mô tả", "nang_luong": "Năng lượng sử dụng",
        "dau_vao": "Đầu vào", "dau_ra": "Đầu ra", "tiem_nang": "Tiềm năng tiết kiệm"}),
    "may_bien_ap": ("Máy biến áp", {
        "ten": "Tên máy", "s_kva": "Công suất (kVA)", "dien_ap_vao": "Điện áp vào",
        "dien_ap_ra": "Điện áp ra", "so_luong": "Số lượng", "p0_kw": "Tổn hao không tải (kW)",
        "pk_kw": "Tổn hao ngắn mạch (kW)", "tai_pct": "Mức tải (%)"}),
    "may_phat": ("Máy phát điện", {
        "ten": "Tên máy", "s_kva": "Công suất (kVA)", "so_luong": "Số lượng",
        "ghi_chu": "Ghi chú"}),
    "chieu_sang_do": ("Đo độ rọi", {
        "khu_vuc": "Khu vực", "lux_do": "Độ rọi đo (lux)", "lux_yeu_cau": "Độ rọi yêu cầu (lux)"}),
    "dung_cu_do": ("Dụng cụ đo hiện có", {"he_thong": "Hệ thống", "mo_ta": "Mô tả"}),
    "giai_phap_da_lam": ("Giải pháp đã thực hiện", {"ten": "Tên giải pháp", "mo_ta": "Mô tả"}),
    "ke_hoach": ("Kế hoạch thực hiện", {
        "giai_phap": "Giải pháp", "bat_dau": "Bắt đầu", "ket_thuc": "Kết thúc",
        "phu_trach": "Phụ trách"}),
}
NHAN_DONG_CHU = {"pham_vi": "Phạm vi kiểm toán", "khao_sat": "Ghi nhận khi khảo sát"}
NHAN_GOC = {"nganh": "Loại cơ sở", "nganh_nghe": "Ngành nghề"}

# (mã nhóm, tên, [(loại phần, khoá)])
_NHOM = (
    ("co_so", "Cơ sở", (("goc", None), ("doi_tuong", "thong_tin_chung"), ("bang", "nhom_co_so"),
                        ("dong_chu", "pham_vi"), ("dong_chu", "khao_sat"))),
    ("tu_van", "Đơn vị tư vấn", (("doi_tuong", "don_vi_tu_van"),)),
    ("kiem_toan", "Nhóm kiểm toán", (("bang", "kiem_toan_vien"),)),
    ("van_hanh", "Vận hành", (("bang", "van_hanh"),)),
    ("thiet_bi", "Thiết bị", (("bang", "thiet_bi"), ("bang", "may_bien_ap"), ("bang", "may_phat"),
                              ("bang", "dung_cu_do"))),
    ("cong_doan", "Công đoạn", (("bang", "cong_doan"),)),
    ("nhien_lieu", "Nhiên liệu", (("bang", "nhien_lieu"),)),
    ("dinh_muc", "Định mức năng lượng", (("bang", "dinh_muc"),)),
    ("do_roi", "Đo rọi", (("bang", "chieu_sang_do"),)),
    ("thiet_bi_do", "Thiết bị đo", (("bang", "thiet_bi_do"),)),
    ("qlnl", "Quản lý năng lượng", (("doi_tuong", "qlnl"),)),
    ("da_lam", "Giải pháp đã làm", (("bang", "giai_phap_da_lam"),)),
    ("ke_hoach", "Kế hoạch", (("bang", "ke_hoach"),)),
)


def _truong(ten: str, nhan: str, kieu: str) -> dict:
    return {"ten": ten, "nhan": nhan, "kieu": kieu, "dai": ten in _DAI}


def _phan(loai: str, khoa: str | None) -> dict:
    if loai == "goc":
        return {"loai": "goc", "truong": [
            {**_truong("nganh", NHAN_GOC["nganh"], "chon"),
             "chon": [[m, TEN_NGANH[m]] for m in ho_so.NGANH]},
            _truong("nganh_nghe", NHAN_GOC["nganh_nghe"], "s")]}
    if loai == "dong_chu":
        return {"loai": loai, "khoa": khoa, "nhan": NHAN_DONG_CHU[khoa]}
    if loai == "doi_tuong":
        nhan = NHAN_DOI_TUONG[khoa]
        truong = [_truong(k, nhan.get(k, k), kind)
                  for k, kind in ho_so._DOI_TUONG[khoa].items()]
        for t in truong:
            if t["kieu"] == "ngd":
                t.update(kieu="chon",
                         chon=[[m, TEN_NHOM_GIA[m]] for m in ho_so.NHOM_GIA_DIEN])
        return {"loai": loai, "khoa": khoa, "truong": truong}
    ten, nhan = NHAN_BANG[khoa]
    return {"loai": loai, "khoa": khoa, "nhan": ten, "truong": [
        _truong(k, nhan.get(k, k), kind) for k, kind in ho_so._DANH_SACH[khoa].items()]}


def danh_muc() -> dict:
    return {
        "nganh": [{"ma": m, "ten": TEN_NGANH[m]} for m in ho_so.NGANH],
        "nhom": [{"ma": ma, "ten": ten, "phan": [_phan(*p) for p in phan]}
                 for ma, ten, phan in _NHOM],
        "he_thong": [[k, v] for k, v in ho_so.HE_THONG.items()],
        "muc_qlnl": [[i, str(i)] for i in range(5)],
        "dinh_muc": dinh_muc.lua_chon(),
        "cho_hinh": [{"id": c.id, "tieu_de": c.tieu_de, "vi_tri": c.vi_tri,
                      "bat_buoc": c.bat_buoc} for c in mau_cau.CHO_HINH.values()],
    }


def _nhom_cua(khoa_phan: str) -> str | None:
    for ma, _ten, phan in _NHOM:
        if any(k == khoa_phan for _l, k in phan):
            return ma
    return None


_KHOA_O = re.compile(r"^(\w+)(?:\[(\d+)\])?(?:\.(\w+))?$")


def tach(khoa: str) -> tuple[str, int | None, str | None] | None:
    """(phần, chỉ số hàng, trường) của một khoá biểu mẫu; không phải thì None."""
    m = _KHOA_O.match(str(khoa))
    if not m:
        return None
    dau, i, truong = m.group(1), m.group(2), m.group(3)
    i = int(i) if i is not None else None
    if dau in NHAN_GOC:
        return (dau, None, None) if i is None and truong is None else None
    if dau in NHAN_DOI_TUONG:
        ok = i is None and (truong is None or truong in ho_so._DOI_TUONG[dau])
    elif dau in NHAN_BANG:
        ok = truong is None or truong in ho_so._DANH_SACH[dau]
    else:
        ok = dau in NHAN_DONG_CHU and truong is None
    return (dau, i, truong) if ok else None


def nhan(khoa: str) -> str:
    """Nhãn tiếng Việt của một khoá; không biết thì trả chính khoá."""
    if khoa.startswith("van_ban."):
        muc = mau_cau.MUC.get(khoa[8:])
        return muc.tieu_de if muc else khoa
    if khoa.startswith("anh["):
        return f"Chú thích ảnh {khoa[4:-1].rsplit('/', 1)[-1]}"
    found = tach(khoa)
    if not found:
        return khoa
    dau, i, truong = found
    if dau in NHAN_GOC:
        return NHAN_GOC[dau]
    if dau in NHAN_DONG_CHU:
        return NHAN_DONG_CHU[dau]
    if dau in NHAN_DOI_TUONG:
        return NHAN_DOI_TUONG[dau].get(truong, dau) if truong else dau
    ten, truong_nhan = NHAN_BANG[dau]
    out = ten + (f", dòng {i + 1}" if i is not None else "")
    return f"{out}: {truong_nhan.get(truong, truong)}" if truong else out


def toi(khoa: str) -> dict | None:
    """Đích nhảy của một mục thiếu hoặc cần xem."""
    khoa = str(khoa)
    if khoa == "tep.gp":
        return {"buoc": 3}
    if khoa == "tep" or khoa.startswith("tep."):
        return {"buoc": 1}
    if khoa.startswith(("anh[", "anh.", "van_ban.")) or khoa == "anh" \
            or khoa in mau_cau.MUC or khoa in mau_cau.CHO_HINH \
            or khoa.split(".")[0] in mau_cau.CHO_HINH:
        return {"buoc": 4, "khoa": khoa}
    head = khoa.rsplit(".", 1)[0]
    if head in mau_cau.MUC:
        return {"buoc": 4, "khoa": head}
    found = tach(khoa)
    if not found:
        return None
    nhom = "co_so" if found[0] in NHAN_GOC else _nhom_cua(found[0])
    return {"buoc": 2, "nhom": nhom, "khoa": khoa}

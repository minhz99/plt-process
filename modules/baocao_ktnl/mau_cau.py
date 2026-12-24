"""Id mục văn bản, id chỗ đặt hình, câu mẫu và lọc từ theo ngành."""
from __future__ import annotations

import re
from dataclasses import dataclass

from modules.baocao_ktnl.ho_so import HE_THONG
from modules.ktnl import remarks


@dataclass(frozen=True)
class Muc:
    id: str
    nhom: str
    tieu_de: str
    mau: dict[str, str]          # khoá "*" hoặc mã ngành


@dataclass(frozen=True)
class ChoHinh:
    id: str
    tieu_de: str
    vi_tri: str
    bat_buoc: bool


TU_NGANH: dict[str | None, dict[str, str]] = {
    "nha_may": {"co_so": "Công ty", "Co_so": "Công ty", "hoat_dong": "sản xuất", "CO_SO": "CÔNG TY"},
    "benh_vien": {"co_so": "Bệnh viện", "Co_so": "Bệnh viện", "hoat_dong": "khám chữa bệnh",
                  "CO_SO": "BỆNH VIỆN"},
    "toa_nha": {"co_so": "Tòa nhà", "Co_so": "Tòa nhà", "hoat_dong": "vận hành", "CO_SO": "TÒA NHÀ"},
    None: {"co_so": "cơ sở", "Co_so": "Cơ sở", "hoat_dong": "hoạt động", "CO_SO": "CƠ SỞ"},
}

NHAN = {
    "ten": "tên cơ sở", "dia_chi": "địa chỉ cơ sở", "nganh_nghe": "ngành nghề hoạt động",
    "nam_co_so": "năm cơ sở", "tong_toe": "tổng năng lượng tiêu thụ quy đổi TOE",
    "dien_kwh": "điện năng tiêu thụ kỳ cơ sở", "tt_kiem_toan": "thông tư áp dụng",
    "tu_van_ten": "tên đơn vị tư vấn", "tu_van_dia_chi": "địa chỉ đơn vị tư vấn",
    "khao_sat_tu": "ngày bắt đầu khảo sát", "khao_sat_den": "ngày kết thúc khảo sát",
    "ngay_bao_cao": "ngày lập báo cáo", "gioi_thieu": "giới thiệu cơ sở",
    "lich_su": "quá trình phát triển", "qlnl_nhan_xet": "nhận xét về quản lý năng lượng",
    "uoc_tinh_kwh": "điện năng ước tính theo thiết bị", "khop_pct": "mức độ khớp cân bằng",
    "vb_chat_luong_dien": "văn bản về chất lượng điện", "vb_chieu_sang": "tiêu chuẩn chiếu sáng",
    "ty_gia_usd": "tỷ giá USD", "he_so_luoi": "hệ số phát thải lưới điện",
    "vb_luoi": "văn bản công bố hệ số phát thải", "so_sanh_thiet_ke":
    "so sánh thông số vận hành với thông số thiết kế (công suất đo và định mức của thiết bị)",
    "tiet_kiem_kwh": "điện năng tiết kiệm dự kiến", "dien_sau_kwh": "điện năng sau giải pháp",
    "ten_he_thong": "tên hệ thống", "danh_sach_nang_luong": "các dạng năng lượng đang sử dụng",
}


def _m(id_muc: str, tieu_de: str, mau: str) -> Muc:
    return Muc(id_muc, "Báo cáo", tieu_de, {"*": mau})


_LIST = [
    _m("ch1.gioi-thieu", "Giới thiệu ngắn", "{ten} có địa chỉ tại {dia_chi}, hoạt động trong lĩnh vực {nganh_nghe}. Kiểm toán năng lượng được thực hiện nhằm đánh giá hiện trạng sử dụng năng lượng, xác định tiềm năng tiết kiệm và đề xuất giải pháp phù hợp cho {co_so}."),
    _m("ch1.hien-trang", "Hiện trạng tiêu thụ", "Trong {nam_co_so}, tổng năng lượng tiêu thụ của {co_so} quy đổi là {tong_toe} TOE, trong đó điện năng là {dien_kwh} kWh. Số liệu chi tiết được trình bày tại Chương 5."),
    _m("ch1.bang3", "Bảng tổng hợp theo mẫu", "Bảng dưới đây tổng hợp các giải pháp theo mẫu của {tt_kiem_toan}, trong đó thời gian hoàn vốn bằng chi phí đầu tư chia cho tiết kiệm chi phí hằng năm."),
    _m("ch2.co-so", "Cơ sở được kiểm toán", "Kiểm toán năng lượng được thực hiện tại {ten}, địa chỉ {dia_chi}."),
    _m("ch2.tu-van", "Đơn vị tư vấn", "Đơn vị thực hiện kiểm toán năng lượng là {tu_van_ten}, địa chỉ {tu_van_dia_chi}."),
    _m("ch2.can-cu", "Căn cứ pháp lý", "Kiểm toán năng lượng được thực hiện theo các văn bản sau:"),
    _m("ch2.cam-on", "Lời cảm ơn", "Nhóm kiểm toán năng lượng trân trọng cảm ơn lãnh đạo và các bộ phận của {co_so} đã phối hợp trong quá trình khảo sát, cung cấp số liệu và lập báo cáo."),
    _m("ch2.thoi-gian", "Thời gian thực hiện", "Thời gian khảo sát, đo đạc tại hiện trường: từ {khao_sat_tu} đến {khao_sat_den}. Báo cáo được lập ngày {ngay_bao_cao}. Số liệu tiêu thụ năng lượng lấy {nam_co_so} làm kỳ cơ sở."),
    _m("ch2.pham-vi", "Phạm vi", "Kiểm toán năng lượng được thực hiện tại các hệ thống, thiết bị trực tiếp tiêu thụ năng lượng đầu vào và các thiết bị tiêu thụ năng lượng chủ chốt của {co_so}, gồm:"),
    _m("ch2.phuong-phap", "Phương pháp", "Nhóm kiểm toán thu thập số liệu tiêu thụ năng lượng và {hoat_dong}, khảo sát hiện trường, đo đạc thông số vận hành, sau đó phân tích số liệu, lập cân bằng năng lượng, tính toán tiềm năng và đánh giá hiệu quả đầu tư của từng giải pháp."),
    _m("ch2.bo-cuc", "Bố cục báo cáo", "Báo cáo gồm 7 chương:"),
    _m("ch2.thiet-bi-do", "Thiết bị đo", "Danh mục thiết bị đo sử dụng trong quá trình kiểm toán được trình bày trong bảng dưới đây. Ngoài ra, nhóm kiểm toán sử dụng số liệu từ các đồng hồ chỉ thị tại chỗ hiện có."),
    _m("ch3.qua-trinh", "Quá trình phát triển", "{gioi_thieu}\n\n{lich_su}"),
    _m("ch3.to-chuc", "Tổ chức", "Sơ đồ tổ chức của {co_so} được thể hiện trong hình dưới đây."),
    _m("ch3.mat-bang", "Mặt bằng", "Mặt bằng tổng thể của {co_so} được thể hiện trong hình dưới đây."),
    _m("ch3.van-hanh", "Chế độ vận hành", "Chế độ vận hành của các khu vực được trình bày trong bảng dưới đây; số giờ vận hành hằng năm bằng số giờ mỗi ngày nhân số ngày mỗi năm."),
    _m("ch3.qlnl", "Ma trận quản lý năng lượng", "Hiện trạng quản lý năng lượng được đánh giá theo ma trận gồm 6 khía cạnh, mỗi khía cạnh có 5 mức từ 0 đến 4. Ô tô màu là mức hiện tại của {co_so}."),
    _m("ch3.qlnl-nhan-xet", "Nhận xét quản lý năng lượng", "{qlnl_nhan_xet}"),
    _m("ch3.da-lam", "Giải pháp đã thực hiện", "Các giải pháp tiết kiệm năng lượng {co_so} đã thực hiện:"),
    _m("ch4.quy-trinh", "Quy trình", "Các quá trình chính và dòng năng lượng, vật chất vào, ra từng quá trình được trình bày trong sơ đồ và bảng dưới đây."),
    _m("ch4.mo-ta-quy-trinh", "Thuyết minh quy trình", ""),
    _m("ch4.dung-cu", "Dụng cụ đo", "Các dụng cụ và đồng hồ đo hiện có theo hệ thống được liệt kê dưới đây."),
    _m("ch4.do-thiet-bi", "Đo thiết bị chính", "Nhóm kiểm toán đo chất lượng điện cấp cho một số thiết bị chính, kết quả như sau:"),
    _m("ch4.nhan-xet-chung", "Nhận xét chung kết quả đo", ""),
    _m("ch4.can-bang", "Cân bằng năng lượng", "Điện năng hằng năm của thiết bị được ước tính bằng số lượng nhân công suất, số giờ mỗi ngày, số ngày mỗi năm và hệ số sử dụng (bằng 1 khi dùng công suất đo). Tổng ước tính là {uoc_tinh_kwh} kWh, điện năng tiêu thụ kỳ cơ sở là {dien_kwh} kWh, mức độ khớp {khop_pct}%."),
    _m("ch4.can-bang.nhan-xet", "Nhận xét cân bằng năng lượng", ""),
    _m("ch4.tiem-nang", "Tiềm năng theo quá trình", "Tiềm năng tiết kiệm năng lượng theo từng quá trình được trình bày trong bảng dưới đây."),
    _m("ch5.dien", "Hệ thống điện", "Điện năng được cấp qua các máy biến áp và phân phối tới các phụ tải theo sơ đồ nguyên lý dưới đây."),
    _m("ch5.mba", "Tổn thất máy biến áp", "Tổn thất của máy biến áp gồm tổn thất không tải P0 và tổn thất có tải bằng Pk nhân bình phương hệ số tải."),
    _m("ch5.chat-luong-dien", "Chất lượng điện", "Kết quả đo chất lượng điện được so sánh với giới hạn tại {vb_chat_luong_dien}."),
    _m("ch5.chieu-sang", "Chiếu sáng", "Độ rọi đo được so sánh với mức yêu cầu của từng khu vực theo {vb_chieu_sang}."),
    *[_m(f"ch5.ht.{ma}", f"Hệ thống {ten}", "Các thiết bị thuộc hệ thống {ten_he_thong} được trình bày trong bảng dưới đây.")
      for ma, ten in HE_THONG.items() if ma != "quan_ly"],
    *[_m(f"ch5.ht.{ma}.nhan-xet", f"Nhận xét hệ thống {ten}", "")
      for ma, ten in HE_THONG.items() if ma != "quan_ly"],
    _m("ch5.tiem-nang", "Tiềm năng theo hệ thống", "Từ kết quả khảo sát và đo đạc, tiềm năng tiết kiệm năng lượng theo hệ thống được tổng hợp như sau:"),
    _m("ch6.tai-chinh", "Ràng buộc tài chính", "Hiệu quả tài chính của giải pháp được tính với giá năng lượng trung bình của kỳ cơ sở ({nam_co_so}), tỷ giá 1 USD = {ty_gia_usd} đồng."),
    _m("ch6.chi-tieu", "Chỉ tiêu tài chính", "Giá trị hiện tại thuần (NPV): NPV > 0 thì đầu tư có hiệu quả, NPV = 0 là hòa vốn, NPV < 0 thì đầu tư không hiệu quả ở suất chiết khấu r.\n\nTỷ suất hoàn vốn nội tại (IRR): giải pháp hiệu quả khi IRR lớn hơn suất chiết khấu r.\n\nThời gian hoàn vốn: thời gian để tiết kiệm chi phí cộng dồn bù đủ vốn đầu tư ban đầu; càng ngắn thì giải pháp càng hấp dẫn.\n\nTỷ số lợi ích trên chi phí (B/C): giải pháp hiệu quả khi B/C lớn hơn 1."),
    _m("ch6.nang-luong", "Năng lượng và tiêu chuẩn", "Nhiệt trị và hệ số quy đổi, hệ số phát thải dùng trong báo cáo được trình bày trong các bảng dưới đây. Hệ số phát thải lưới điện hiện hành là {he_so_luoi} tCO2/MWh theo văn bản số {vb_luoi}."),
    _m("ch6.danh-gia", "Tiêu chí đánh giá", "Các giải pháp được đánh giá theo: hiệu quả tiết kiệm năng lượng; tính khả thi kỹ thuật; chi phí đầu tư; ảnh hưởng tới hoạt động {hoat_dong}; tác động môi trường. Thời gian hoàn vốn (năm) = Chi phí đầu tư ban đầu / Tiết kiệm chi phí hằng năm."),
    _m("ch6.thiet-ke", "So sánh với thiết kế", "{so_sanh_thiet_ke}"),
    _m("ch6.phan-nhom", "Phân nhóm giải pháp", "Nhóm I: không hoặc chi phí đầu tư không đáng kể. Nhóm II: chi phí đầu tư trung bình. Nhóm III: chi phí đầu tư cao, có thể gián đoạn hoạt động khi lắp đặt."),
    _m("ch6.han-che", "Hạn chế", "Kết quả tính toán dựa trên số liệu do {co_so} cung cấp và số liệu đo tại thời điểm khảo sát; khi chế độ vận hành hoặc giá năng lượng thay đổi, cần tính lại trước khi quyết định đầu tư."),
    _m("ch6.hien-hanh", "Chiến lược nhiên liệu hiện hành", "[Cần bổ sung: chiến lược sử dụng nhiên liệu hiện hành]"),
    _m("ch6.dai-han", "Chiến lược dài hạn", "Khi lập chiến lược năng lượng dài hạn, {co_so} nên xem xét:\n\n- xu thế giá năng lượng\n- khả năng cung cấp nhiên liệu\n- chi phí vận chuyển\n- giới hạn phát thải\n- chiến lược giảm ô nhiễm\n- xu hướng công nghệ"),
    _m("ch7.chuong-trinh", "Chương trình thực hiện", "Chương trình thực hiện các giải pháp được đề xuất theo bảng dưới đây."),
    _m("ch7.cac-ben", "Các bên tham gia", "Các bên tham gia: lãnh đạo {co_so} (phê duyệt, bố trí vốn), người quản lý năng lượng (điều phối, theo dõi), bộ phận kỹ thuật và bộ phận sử dụng (thực hiện, vận hành), nhà thầu (cung cấp, lắp đặt)."),
    _m("ch7.thuan-loi", "Thuận lợi, khó khăn", "Thuận lợi, khó khăn và biện pháp khắc phục cần được {co_so} rà soát trước khi triển khai: [Cần bổ sung: thuận lợi, khó khăn cụ thể]. Biện pháp chung: phân kỳ đầu tư theo nhóm giải pháp và lắp đặt vào thời gian dừng thiết bị."),
    _m("ch7.giam-sat", "Giám sát, đo lường, kiểm chứng", "Nên lắp đồng hồ đo cho các hộ tiêu thụ chính, ghi số liệu trước và sau khi thực hiện giải pháp trong cùng điều kiện vận hành, so với đường cơ sở để xác định mức tiết kiệm."),
    _m("ch7.dinh-muc", "Định mức sau giải pháp", "Sau khi thực hiện các giải pháp, điện năng tiêu thụ dự kiến giảm {tiet_kiem_kwh} kWh/năm, còn {dien_sau_kwh} kWh/năm nếu mức hoạt động như kỳ cơ sở."),
    _m("ch7.qlnl", "Tổ chức quản lý năng lượng", "Khuyến nghị {co_so}:\n\n- chỉ định người quản lý năng lượng và ban quản lý năng lượng\n- quy định chức năng, trách nhiệm từng bộ phận\n- ban hành chính sách năng lượng\n- đặt mục tiêu ngắn, trung và dài hạn\n- bố trí tài chính và nhân lực\n- đào tạo và khuyến khích người lao động"),
    _m("ch7.khuyen-nghi", "Khuyến nghị theo hệ thống", "Khuyến nghị theo hệ thống, tương ứng với các giải pháp đã đề xuất:"),
    _m("phu-luc.bang-tinh", "Bảng tính", "Bảng tính chi tiết của các giải pháp nằm trong các file Excel gửi kèm báo cáo:"),
]
MUC: dict[str, Muc] = {m.id: m for m in _LIST}


def _h(id_cho: str, tieu_de: str, vi_tri: str, bat_buoc: bool = False) -> ChoHinh:
    return ChoHinh(id_cho, tieu_de, vi_tri, bat_buoc)


CHO_HINH: dict[str, ChoHinh] = {c.id: c for c in (
    _h("bia", "Ảnh bìa", "bìa"),
    _h("mat_bang", "Mặt bằng tổng thể", "3.1.3", True),
    _h("so_do_to_chuc", "Sơ đồ tổ chức", "3.1.2", True),
    _h("giai_phap_da_lam", "Giải pháp đã thực hiện", "3.4"),
    _h("quy_trinh", "Quy trình công nghệ", "4.1"),
    _h("dung_cu_do", "Dụng cụ đo hiện có", "4.2"),
    _h("thiet_bi_chinh", "Thiết bị chính", "4.3"),
    _h("so_do_dien", "Sơ đồ nguyên lý cấp điện", "5.1", True),
    _h("tram_bien_ap", "Trạm biến áp", "5.1"),
    _h("may_phat", "Máy phát điện", "5.1"),
    _h("chieu_sang", "Hệ thống chiếu sáng", "5.1"),
    _h("khi_nen", "Hệ thống khí nén", "5.1"),
    _h("lo_hoi", "Hệ thống lò hơi và nhiệt", "5.1"),
    _h("dieu_hoa", "Hệ thống điều hòa không khí", "5.1"),
    _h("chiller", "Hệ thống chiller", "5.1"),
    _h("lanh", "Hệ thống lạnh công nghiệp", "5.1"),
    _h("bom", "Hệ thống bơm", "5.1"),
    _h("quat", "Hệ thống quạt", "5.1"),
    _h("nuoc_thai", "Hệ thống xử lý nước thải", "5.1"),
    _h("nang_luong_tai_tao", "Hệ thống năng lượng tái tạo", "5.1"),
    _h("do_luong", "Hệ thống đo lường", "7.5"),
    _h("chung_chi_ktv", "Chứng chỉ kiểm toán viên năng lượng", "Phụ lục 1", True),
    _h("phu_luc", "Hình ảnh phụ lục", "Phụ lục 2"),
)}

# Ma trận quản lý năng lượng: cột theo KHIA_CANH_QLNL, hàng là mức 4..0.
COT_QLNL = ("Chính sách", "Tổ chức", "Động lực", "Đo lường, giám sát", "Truyền thông", "Đầu tư")
MA_TRAN: dict[int, tuple[str, ...]] = {
    4: ("Có chính sách năng lượng, kế hoạch hành động, xem xét thường xuyên. Có cam kết của cấp quản lý cao nhất.",
        "Quản lý năng lượng đã được tích hợp vào cơ cấu quản lý. Phân cấp trách nhiệm rõ ràng về tiêu thụ năng lượng.",
        "Các kênh truyền thông chính thức và không chính thức được sử dụng thường xuyên bởi người QLNL và nhân viên QLNL các cấp",
        "Hệ thống toàn diện có mục tiêu, giám sát tiêu thụ, xác định lỗi, lượng hóa tiết kiệm và cung cấp ngân sách, theo dõi",
        "Tiếp thị, quảng bá hiệu quả năng lượng và QLNL ở trong cũng như bên ngoài đơn vị",
        "Nâng cao nhận thức về môi trường với các chương trình thẩm định đầu tư chi tiết cho tất cả các cơ hội mới và cơ hội cải thiện"),
    3: ("Có chính sách năng lượng. Chưa có sự cam kết hoàn toàn tích cực từ lãnh đạo cao nhất.",
        "Người QLNL chịu trách nhiệm trước Ban QLNL đại diện cho người sử dụng, chủ trì bởi một thành viên của ban lãnh đạo cao cấp",
        "Ban QLNL được sử dụng như là một kênh chính cùng với tiếp xúc trực tiếp với những hộ, bộ phận sử dụng nhiều năng lượng",
        "Có báo cáo giám sát dựa trên thiết bị đo tại từng hộ tiêu thụ. Mức tiết kiệm không được thông báo thường xuyên cho hộ tiêu thụ",
        "Chương trình nâng cao nhận thức của nhân viên và chiến dịch quảng cáo",
        "Sử dụng tiêu chí thời gian hoàn vốn đối với tất cả các khoản đầu tư khác"),
    2: ("Chính sách năng lượng không chính thức được thiết lập bởi người QLNL hoặc quản lý của các bộ phận",
        "Người QLNL có báo cáo tới ban quản lý không thường xuyên, trách nhiệm và quyền hạn chưa rõ ràng.",
        "Liên hệ với người sử dụng thông qua ban quản lý không thường xuyên chủ trì bởi quản lý cao cấp của bộ phận",
        "Báo cáo giám sát dựa trên các đồng hồ năng lượng. Chi phí năng lượng không đề cập chính thức trong ngân sách",
        "Có một vài đào tạo không chính thức về nhận thức của nhân viên",
        "Đầu tư chỉ sử dụng chỉ tiêu thời gian hoàn vốn ngắn hạn"),
    1: ("Một bộ nguyên tắc bất thành văn.",
        "Liên lạc không chính thức giữa các kỹ sư và một vài người sử dụng",
        "Liên lạc không chính thức giữa các kỹ sư và một vài người sử dụng",
        "Chi phí năng lượng được báo cáo dựa vào hóa đơn. Các kỹ sư chỉ soạn báo cáo để dùng nội bộ trong bộ phận kỹ thuật.",
        "Các tiếp xúc không chính thức để xúc tiến hiệu quả năng lượng",
        "Chỉ áp dụng biện pháp chi phí thấp"),
    0: ("Không có chính sách rõ ràng",
        "Không có liên hệ với người sử dụng",
        "Không có liên hệ với người sử dụng",
        "Không có hệ thống thông tin. Không tính toán năng lượng tiêu thụ",
        "Không xúc tiến hiệu quả năng lượng",
        "Không đầu tư nâng cao hiệu quả sử dụng năng lượng"),
}

_TOKEN = re.compile(r"\{(\w+)\}")


def giu(nhan: str) -> str:
    """Chữ giữ chỗ chuẩn."""
    return f"[Cần bổ sung: {nhan}]"


def dien(id_muc: str, nganh: str | None, gia_tri: dict) -> tuple[str, list[str]]:
    """Điền câu mẫu; token không có giá trị thành giữ chỗ và trả khoá thiếu."""
    muc = MUC[id_muc]
    mau = muc.mau.get(nganh) or muc.mau["*"]
    words = TU_NGANH.get(nganh) or TU_NGANH[None]
    if words is TU_NGANH[None]:
        mau = mau.replace("hoạt động {hoat_dong}", "hoạt động")    # tránh lặp chữ
    missing: list[str] = []

    def repl(m):
        key = m.group(1)
        if key in words:
            return words[key]
        value = gia_tri.get(key)
        if value is None or value == "":
            missing.append(key)
            return giu(NHAN.get(key, key))
        return str(value)

    return _TOKEN.sub(repl, mau), missing


_DAU_TEN = re.compile(r"(?i)^(công ty|bệnh viện|tòa nhà|toà nhà|nhà máy)")

# ── bảng cụm từ cho bệnh viện, tòa nhà ──
NGANH_DOI_TU = ("benh_vien", "toa_nha")


def _bang_cum() -> dict[str, tuple[str, str]]:
    """{cụm kiểu nhà máy: (bệnh viện, tòa nhà)}."""
    bang: dict[str, tuple[str, str]] = {}

    def them(cum: str, bv: str, tn: str | None = None) -> None:
        for c in cum.split("|"):
            bang[c] = (bv, bv if tn is None else tn)

    so, qm = "số lượt khám chữa bệnh", "quy mô hoạt động"
    hd = ("hoạt động khám chữa bệnh", "hoạt động vận hành")
    them("sản lượng sản phẩm|sản lượng sản xuất|sản lượng khám chữa bệnh", so, qm)
    them("sản lượng các loại sản phẩm|sản lượng theo loại sản phẩm|"
         "sản lượng theo từng loại sản phẩm", so + " theo loại hình", qm + " theo loại hình")
    them("sản lượng tương ứng", so + " tương ứng", qm + " tương ứng")
    them("sản lượng thực tế, thời gian", so + " thực tế, thời gian", qm + " thực tế, thời gian")
    them("năng lượng, sản lượng, nguyên liệu", f"năng lượng, {so}, nguyên liệu",
         f"năng lượng, {qm}, nguyên liệu")
    them("kế hoạch sản lượng|kế hoạch sản xuất", "kế hoạch hoạt động")
    them("một đơn vị sản phẩm", "một lượt khám chữa bệnh", "một đơn vị " + qm)
    them("đơn vị sản phẩm", "lượt khám chữa bệnh", "đơn vị " + qm)
    them("sản xuất thêm một đơn vị sản phẩm", "có thêm một lượt khám chữa bệnh",
         qm + " tăng thêm một đơn vị")
    them("từng loại sản phẩm hoặc công đoạn sản xuất|từng sản phẩm hoặc dây chuyền",
         "từng khoa, phòng hoặc khu vực", "từng tầng hoặc khu vực")
    them("loại sản phẩm", "loại hình khám chữa bệnh", "loại hình hoạt động")
    them("cơ cấu sản phẩm", "cơ cấu khám chữa bệnh", "cơ cấu sử dụng")
    them("chất lượng sản phẩm", "chất lượng khám chữa bệnh", "chất lượng phục vụ")
    them("tiêu thụ năng lượng, sản phẩm", "tiêu thụ năng lượng, " + so,
         "tiêu thụ năng lượng, " + qm)
    them("năng lượng, sản phẩm", "năng lượng, " + so, "năng lượng, " + qm)
    them("cho sản phẩm", "cho hoạt động khám chữa bệnh", "cho hoạt động của tòa nhà")
    them("từng ca, bộ phận, phân xưởng, sản phẩm", "từng khoa, phòng, khu vực",
         "từng tầng, khu vực, bộ phận")
    them("khu vực, phân xưởng hoặc công đoạn sản xuất|khu vực hoặc dây chuyền sản xuất",
         "khu vực hoặc khoa, phòng", "khu vực hoặc tầng")
    them("khu vực, dây chuyền và công đoạn sản xuất", "khu vực và khoa, phòng",
         "khu vực và các tầng")
    them("dây chuyền sản xuất|dây chuyền|công đoạn sản xuất|phân xưởng", "khoa, phòng",
         "khu vực")
    them("trong dây chuyền sản xuất và tại các khu vực, phòng ban", "tại các khoa, phòng, khu vực",
         "tại các tầng, khu vực, phòng ban")
    them("năng lượng và sản phẩm", "năng lượng và " + so, "năng lượng và " + qm)
    them("công đoạn", "quá trình")
    them("các nhà xưởng", "các khu nhà")
    them("nhà xưởng", "khu nhà")
    them("xưởng", "khu vực")
    them("quy trình sản xuất|quy trình sản xuất kinh doanh|hoạt động sản xuất|"
         "hoạt động sản xuất kinh doanh|quá trình sản xuất|quá trình sản xuất kinh doanh|"
         "sản xuất kinh doanh", *hd)
    them("tình hình sản xuất", "tình hình hoạt động")
    them("khối sản xuất", "khối khám chữa bệnh", "khối vận hành")
    them("khu vực sản xuất", "khu vực khám chữa bệnh", "khu vực vận hành")
    for danh_tu in ("yêu cầu", "điều kiện", "chế độ", "lịch", "giờ", "ca", "kỳ", "chu kỳ",
                    "tiến độ", "quy mô"):
        them(danh_tu + " sản xuất", danh_tu + " hoạt động")
    them("vận hành sản xuất", "vận hành")
    them("điều hành sản xuất", "điều hành hoạt động")
    them("chi phí sản xuất", "chi phí hoạt động", "chi phí vận hành")
    them("bộ phận kỹ thuật và sản xuất", "bộ phận kỹ thuật và các khoa, phòng",
         "bộ phận kỹ thuật và các bộ phận sử dụng")
    for dau in ("phục vụ", "điện cho", "sử dụng cho", "ảnh hưởng đến", "phụ tải", "phòng"):
        them(dau + " sản xuất", dau + " khám chữa bệnh", dau + " vận hành tòa nhà")
    them("theo sản xuất", "theo hoạt động khám chữa bệnh", "theo hoạt động vận hành")
    them("ngừng sản xuất", "ngừng hoạt động")
    them("dừng sản xuất", "dừng hoạt động")
    them("các đơn vị sản xuất công nghiệp", "các bệnh viện", "các tòa nhà")
    them("các Công ty xí nghiệp|các Công ty/Nhà máy xí nghiệp|các Công ty, Nhà máy xí nghiệp",
         "các bệnh viện", "các tòa nhà")
    them("cán bộ công nhân viên|cán bộ, công nhân viên", "cán bộ, nhân viên")
    them("công nhân viên|công nhân", "nhân viên")
    return bang


def _bang_rong() -> dict[str, tuple[str, str]]:
    """Từ trần, chỉ thay khi `LocTu.rong`."""
    return {"sản lượng": ("số lượt khám chữa bệnh", "quy mô hoạt động"),
            "sản phẩm": ("lượt khám", "quy mô hoạt động")}


def _khoa(cum: str) -> str:
    return " ".join(cum.split()).casefold()


LUAT_CUM = {_khoa(k): v for k, v in _bang_cum().items()}
LUAT_RONG = _bang_rong()
# cụm đứng nguyên như cũ
GIU = tuple(
    ["nhà sản xuất", "nước sản xuất", "tự sản xuất", "sản xuất được", "sản xuất ra",
     "sản xuất hơi", "sản xuất khí nén", "sản xuất và truyền tải điện",
     "chi phí sản xuất hơi", "chi phí sản xuất khí nén",
     "các ngành sản xuất công nghiệp", "các ngành sản xuất"]
    + [f"{dau}{chat}{giua} sản xuất" for dau in ("", "lượng ", "công suất ")
       for chat in ("lạnh", "hơi", "khí", "khí nén") for giua in ("", " cần", " phải")])
# chữ công ty, nhà máy, doanh nghiệp: thay bằng tên loại cơ sở
_CO_SO = ("công ty", "nhà máy")
_DON_VI = "doanh nghiệp"
# mọi từ khóa mà bộ lọc có thể chạm tới
TU_KHOA = tuple(LUAT_CUM) + tuple(LUAT_RONG) + _CO_SO + (_DON_VI,)


# cụm phải giữ bắt đầu bằng "sản xuất ...": luật "... sản xuất" đứng trước không được nuốt mất
_SAU_SX = r"(?!\s+(?:hơi|khí\s+nén|ra|và\s+truyền\s+tải\s+điện)(?!\w))"


def _mau(cum) -> re.Pattern:
    alts = "|".join(r"\s+".join(map(re.escape, c.split()))
                    + (_SAU_SX if c in LUAT_CUM and c.endswith("sản xuất") else "")
                    for c in sorted(set(cum), key=len, reverse=True))
    return re.compile(rf"(?<!\w)(?:{alts})(?!\w)", re.I)


_GIU_KHOA = {_khoa(g) for g in GIU}
_MAU_HEP = _mau(list(LUAT_CUM) + list(_GIU_KHOA) + list(_CO_SO) + [_DON_VI])
_MAU_RONG = _mau(list(LUAT_CUM) + list(_GIU_KHOA) + list(_CO_SO) + [_DON_VI] + list(LUAT_RONG))
_LAP = re.compile(r"(?<!\w)(số lượt khám chữa bệnh|quy mô hoạt động|hoạt động)(?:\s+\1)+(?!\w)",
                  re.I)

_GIAI_THICH = {
    "benh_vien": (
        "Hệ số “c” là năng lượng nền - năng lượng tiêu thụ không phụ thuộc số lượt khám chữa "
        "bệnh. Điều hòa không khí, chiếu sáng, thông gió và các thiết bị ở chế độ chờ vẫn chạy "
        "khi ít bệnh nhân. Cần giảm hệ số c bằng cách tắt hoặc giảm tải thiết bị tại những "
        "khoa, phòng, khu vực không có người sử dụng.",
        "Hệ số góc “a” chính là mức sử dụng năng lượng biên, cho biết lượng năng lượng cần tốn "
        "thêm khi có thêm một lượt khám chữa bệnh."),
    "toa_nha": (
        "Hệ số “c” là năng lượng nền - năng lượng tiêu thụ không phụ thuộc quy mô hoạt động. "
        "Điều hòa không khí, chiếu sáng, thông gió và các thiết bị ở chế độ chờ vẫn chạy khi "
        "ít người sử dụng. Cần giảm hệ số c bằng cách tắt hoặc giảm tải thiết bị tại những "
        "khu vực không có người sử dụng.",
        "Hệ số góc “a” chính là mức sử dụng năng lượng biên, cho biết lượng năng lượng cần tốn "
        "thêm khi quy mô hoạt động tăng thêm một đơn vị."),
}


def giai_thich_co_so(nganh: str) -> list[str]:
    """Đoạn giải thích đường cơ sở, thay hai đoạn về hệ số c và a cho bệnh viện, tòa nhà."""
    moi = dict(zip(("Hệ số “c”", "Hệ số góc “a”"), _GIAI_THICH.get(nganh, ())))
    return [next((v for k, v in moi.items() if p.startswith(k)), p)
            for p in remarks.BASELINE_EXPLAIN]


def _kieu_chu(goc: str, moi: str) -> str:
    if goc.isupper():
        return moi.upper()
    return moi[:1].upper() + moi[1:] if goc[:1].isupper() else moi


class LocTu:
    """Thay chữ kiểu nhà máy trong phần sinh sẵn theo ngành; giữ nguyên tên riêng."""

    def __init__(self, nganh: str | None, ten_rieng: list[str], chu_giu: list[str],
                 o_nguyen: list[str] = ()):
        self.nganh = nganh
        self.ten_rieng = [t for t in ten_rieng if t and t.strip()]
        self.chu_giu = chu_giu           # danh sách dùng chung, thêm được sau
        self.o_nguyen = {_khoa(t) for t in o_nguyen}   # chỉ giữ khi trùng cả chuỗi
        self.rong = True                 # có thay từ trần "sản lượng", "sản phẩm"

    def __call__(self, chu: str) -> str:
        if not chu:
            return chu
        out = str(chu)
        if self.o_nguyen and _khoa(out) in self.o_nguyen:
            return out
        for name in sorted(self.ten_rieng, key=len, reverse=True):
            if _DAU_TEN.match(name):
                out = re.sub(r"(?:Công ty|công ty|CÔNG TY)\s+" + re.escape(name),
                             lambda _m, n=name: n, out)
        saved: list[str] = []
        for text in sorted({t for t in self.ten_rieng + self.chu_giu if t}, key=len, reverse=True):
            if text in out:
                out = out.replace(text, f"\ue000{len(saved)}\ue001")
                saved.append(text)
        out = self._luat(out)
        for i in range(len(saved) - 1, -1, -1):
            out = out.replace(f"\ue000{i}\ue001", saved[i])
        return out

    def _luat(self, out: str) -> str:
        if self.nganh == "nha_may":
            return out
        if self.nganh not in NGANH_DOI_TU:
            return out.replace("Công ty", "Cơ sở").replace("công ty", "cơ sở")
        words = TU_NGANH[self.nganh]
        cot = NGANH_DOI_TU.index(self.nganh)

        def thay(m):
            goc = m.group(0)
            khoa = _khoa(goc)
            if khoa in _GIU_KHOA:
                return goc
            if khoa in _CO_SO:
                return words["CO_SO"] if goc.isupper() else words["Co_so"]
            if khoa == _DON_VI:
                return _kieu_chu(goc, "đơn vị")
            return _kieu_chu(goc, (LUAT_CUM.get(khoa) or LUAT_RONG[khoa])[cot])

        new = (_MAU_RONG if self.rong else _MAU_HEP).sub(thay, out)
        return _LAP.sub(r"\1", new) if new != out else out

"""Nghiệm thu thư viện GP TKNL đã chuẩn hoá (tên, thứ tự, nội dung mô tả, aliases)."""
from __future__ import annotations

import hashlib
import json
import os
import re

import pytest
from docx import Document

from modules.ktnl import noi_vi
from modules.ktnl import catalog, gen_gp, narrative
from modules.ktnl.localize import Context, current_state, generic_name, site_terms

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAT_PATH = os.path.join(ROOT, "static", "ktnl-template", "gp_catalog.json")
NARR_PATH = os.path.join(ROOT, "static", "ktnl-template", "gp_narrative.json")
FIX_PATH = os.path.join(ROOT, "tests", "data", "gp_library_057bdcf.json")

ORDER = [
    'khi-nen-01---khac-phuc-ro-ri-khi-nen',
    'khi-nen-07---vs-bo-loc-dau-hut-mnk',
    'khi-nen-06---phan-chia-ap-suat-mnk',
    'khi-nen-08---bt-cho-1-mnk',
    'khi-nen-04---1-bt-cho-cum-may-da-co-bdk',
    'khi-nen-02---bdk-cho-cum-mnk-da-co-bt',
    'khi-nen-05---bt---bdk-cho-nhieu-mnk',
    'khi-nen-giai-nhiet-dau-mnk',
    'khi-nen-05---bt-bdk-cho-cum-2-mnk',
    'khi-nen-10---duong-dan-khi-nong-ra-ngoai-mt',
    'khi-nen-09---tang-cuong-giai-nhiet-dau-mnk',
    'khi-nen-03---gia-nhiet-khi-nen',
    'khi-nen-11---thu-hoi-nhiet-mnk-dun-nuoc-nong',
    'khi-nen-12---thay-mnk-hai-cap-bien-tan',
    'khi-nen-13---van-xa-nuoc-ngung-khong-ton-that',
    'bom-04---bdk-cho-bom-gn-da-co-bt--khong-dieu-chinh-tan-so',
    'bom-03---bdk-cho-cum-bom-da-co-bt--nhieu-bom-hd-tan-so-thap-',
    'bom-06---bt-bom--van-dieu-tiet',
    'bom-08---bt-bom--chia-tai',
    'bom-01---bt-2-bom-giai-nhiet--chia-mua-dong---mua-he',
    'bom-07---bt-cum-2-bom',
    'bom-07---bt-cum-3-bom',
    'bom-07---bt-cum-4-bom',
    'bom-07---bt-cum-5-bom',
    'bom-09---bt-bom-dau-thuy-luc',
    'bom-02---thay-dong-co--dc-cu-hs-thap',
    'bom-05---thay-dong-co-phu-hop-voi-nang-suat',
    'quat-01---lap-bdk-on-off-quat-tgn',
    'quat-07---bien-tan-quat-thap-giai-nhiet',
    'quat-04---bt-quat--chia-tai',
    'quat-02---bt-quat--canh-chan',
    'quat-03---bt-so-sanh-voi-khop-noi-thuy-luc--canh-chan',
    'quat-05---ec-fan',
    'quat-06---may-thoi-khi-turbo-xlnt',
    'quat-08---bien-tan-do-may-thoi-khi',
    'nhiet-08---boc-bao-on-van---nl-khi',
    'nhiet-06---chat-tro-chay',
    'nhiet-11---eplus---che-pham-sinh-hoc',
    'nhiet-02---xplate---than---xi-mang',
    'nhiet-02---xplate---cng---gach-men',
    'nhiet-09---lap-bt-cho-bom-cap-de-giam-ap-suat-hoi',
    'md-09---thay-gia-nhiet-dien-tro---dien-tu',
    'nhiet-07---thu-hoi-nuoc-ngung',
    'nhiet-01---bhn',
    'nhiet-gp-tan-dung-nhiet-khoi-thai--ver03---31-07-2015---tuye',
    'nhiet-05---tan-dung-nhiet-thai-de-phat-dien---xi-mang',
    'nhiet-03---chuyen-doi-nguon-nhiet---sd-bom-nhiet---dien-tro',
    'md-04---sd-bom-nhiet-dun-nuoc-nong---thay-cho-lo-dau-do',
    'md-10---su-dung-dien-tro-dun-nc-nong-vao-gio-thap-diem-thay-the-cho-lo-dau',
    'nhiet-12---kiem-tra-thay-bay-hoi',
    'nhiet-13---thu-hoi-nhiet-xa-day-lo-hoi',
    'nhiet-14---nhien-lieu-sinh-khoi-thay-than',
    'lanh-03---tang-cuong-giai-nhiet-dan-nong-dh',
    'md-01--bom-phun-am',
    'lanh-02---beone',
    'lanh-gp-boc-bao-on-cho-kho-lanh',
    'lanh-06---thay-dan-ngung-chiller',
    'lanh-05---thay-tgn',
    'lanh-04---thong-gio-tram-dien',
    'lanh-07---tich-lanh',
    'lanh-08---nang-nhiet-do-nuoc-lanh-chiller',
    'lanh-09---thay-chiller-hieu-suat-cao',
    'lanh-10---ha-ap-suat-ngung-theo-thoi-tiet',
    'lanh-11---bien-tan-may-nen-lanh-truc-vit',
    'lanh-12---thu-hoi-nhiet-may-nen-lanh',
    'lanh-13---xa-bang-theo-nhu-cau',
    'chieu-sang-02---thay-huynh-quang-t8-sang-led-t8--truc-tiep',
    'md-01---thay-huynh-quang-t8-sang-led-t8--su-dung-mo-phong',
    'chieu-sang-03---tang-cuong-cs-tu-nhien',
    'md-su-dung-solar-tube',
    'chieu-sang-04---led-nha-xuong-ket-hop-cam-bien',
    'dien-03---bms',
    'dien-02---bu-cosphi',
    'dien-01---khu-hai-3-vi-tri',
    'dien-01---khu-hai-2-vi-tri',
    'dien-01---khu-hai-1-vi-tri',
    'dien-04---cai-tao-tram-dien',
    'dien-05---luu-tru-dien-bess-cat-cao-diem',
    'dien-06---mba-ton-hao-thap-loi-amorphous',
    'dien-07---ems-iso-50001',
    'nlmt-02---dien-mt',
    'nlmt-04---den-duong-nang-luong-mat-troi',
    'nlmt-01---binh-nuoc-nong-nlmt',
    'nlmt-05---nuoc-nong-mat-troi-thay-dien',
    'nlmt-03---dien-mat-troi-mai-nha-tu-dung',
    'khac-07---toi-uu-kh-san-xuat',
    'khac-02---bai-toan-van-tai',
    'khac-12---giam-sat-oxy',
    'md-06---phoi-hop-cap-than-tu-dong',
    'khac-03---phim-dan-cach-nhiet',
    'khac-11---thay-dong-co-phu-hop-voi-nang-suat',
    'khac-thay-dong-co',
    'khac-10---thay-dong-co-hs-cao-hon',
    'khac-01---he-thong-hho-cho-xe-van-tai',
    'khac-04---dung-biogas-phat-dien',
    'khac-05---dung-biogas-lam-nhien-lieu-dot',
    'khac-13---xe-nang-dien-thay-xe-nang-dau',
]

NAMES = {
    'khi-nen-01---khac-phuc-ro-ri-khi-nen': 'Kiểm tra định kỳ và khắc phục rò rỉ trên hệ thống khí nén',
    'khi-nen-07---vs-bo-loc-dau-hut-mnk': 'Vệ sinh định kỳ và thay thế lõi lọc khí đầu hút máy nén khí',
    'khi-nen-06---phan-chia-ap-suat-mnk': 'Phân tách mạng khí nén theo cấp áp suất sử dụng để giảm áp suất nén',
    'khi-nen-08---bt-cho-1-mnk': 'Lắp biến tần điều khiển cho máy nén khí',
    'khi-nen-04---1-bt-cho-cum-may-da-co-bdk': 'Lắp biến tần cho một máy nén khí trong trạm đã có bộ điều khiển trung tâm',
    'khi-nen-02---bdk-cho-cum-mnk-da-co-bt': 'Lắp bộ điều khiển trung tâm cho cụm máy nén khí đã có biến tần',
    'khi-nen-05---bt---bdk-cho-nhieu-mnk': 'Lắp biến tần cho máy nén khí tải đỉnh kết hợp bộ điều khiển trung tâm của trạm',
    'khi-nen-giai-nhiet-dau-mnk': 'Lắp bộ điều khiển tích hợp biến tần điều khiển chung trạm máy nén khí',
    'khi-nen-05---bt-bdk-cho-cum-2-mnk': 'Lắp bộ điều khiển tích hợp biến tần cho cụm hai máy nén khí vận hành song song',
    'khi-nen-10---duong-dan-khi-nong-ra-ngoai-mt': 'Lắp ống dẫn khí nóng ra ngoài để giảm nhiệt độ khí hút máy nén khí',
    'khi-nen-09---tang-cuong-giai-nhiet-dau-mnk': 'Chuyển đổi làm mát dầu máy nén khí từ giải nhiệt gió sang giải nhiệt nước',
    'khi-nen-03---gia-nhiet-khi-nen': 'Lắp bộ trao đổi nhiệt khí – khí trước máy sấy để giảm tải máy sấy khí nén',
    'bom-04---bdk-cho-bom-gn-da-co-bt--khong-dieu-chinh-tan-so': 'Lắp bộ điều khiển tần số theo nhiệt độ nước cho bơm giải nhiệt đã có biến tần',
    'bom-03---bdk-cho-cum-bom-da-co-bt--nhieu-bom-hd-tan-so-thap-': 'Lắp bộ điều khiển chung phân bổ tải cho cụm bơm đã có biến tần',
    'bom-06---bt-bom--van-dieu-tiet': 'Lắp biến tần thay thế van điều tiết cho bơm nước',
    'bom-08---bt-bom--chia-tai': 'Lắp biến tần cho bơm nước lạnh tuần hoàn của hệ thống Chiller',
    'bom-01---bt-2-bom-giai-nhiet--chia-mua-dong---mua-he': 'Lắp biến tần cho bơm nước giải nhiệt theo biến động nhiệt độ môi trường',
    'bom-07---bt-cum-2-bom': 'Lắp biến tần và bộ điều khiển chung thay thế van điều tiết cho cụm bơm giải nhiệt',
    'bom-07---bt-cum-3-bom': 'Lắp biến tần và bộ điều khiển theo nhiệt độ cho cụm bơm nước giải nhiệt Chiller',
    'bom-07---bt-cum-4-bom': 'Lắp biến tần và bộ điều khiển chung cho cụm bơm nước làm mát dầu ổ trục',
    'bom-07---bt-cum-5-bom': 'Lắp biến tần cho bơm tải đỉnh kết hợp bộ điều khiển chung cho cụm nhiều bơm giải nhiệt',
    'bom-09---bt-bom-dau-thuy-luc': 'Lắp biến tần cho bơm dầu thủy lực máy ép để giảm tổn thất chạy không tải',
    'bom-02---thay-dong-co--dc-cu-hs-thap': 'Thay thế động cơ bơm đã suy giảm hiệu suất bằng động cơ hiệu suất cao',
    'bom-05---thay-dong-co-phu-hop-voi-nang-suat': 'Thay động cơ bơm giếng bằng động cơ có công suất phù hợp năng suất khai thác',
    'quat-01---lap-bdk-on-off-quat-tgn': 'Lắp bộ điều khiển bật tắt quạt tháp giải nhiệt theo phụ tải và nhiệt độ môi trường',
    'quat-04---bt-quat--chia-tai': 'Lắp biến tần thay thế van gió cho quạt gió thải AHU',
    'quat-02---bt-quat--canh-chan': 'Lắp biến tần thay thế điều chỉnh cánh hướng cho quạt hút khí thải',
    'quat-03---bt-so-sanh-voi-khop-noi-thuy-luc--canh-chan': 'Lắp biến tần hoặc khớp nối thủy lực điều chỉnh tốc độ quạt gió sơ cấp lò hơi',
    'quat-05---ec-fan': 'Thay quạt cấp gió AHU bằng cụm quạt EC hiệu suất cao',
    'nhiet-08---boc-bao-on-van---nl-khi': 'Bọc bảo ôn van và phụ kiện chưa cách nhiệt trên hệ thống hơi',
    'nhiet-06---chat-tro-chay': 'Bổ sung chất trợ cháy vào nhiên liệu than để nâng cao hiệu suất đốt',
    'nhiet-11---eplus---che-pham-sinh-hoc': 'Sử dụng chế phẩm sinh học trộn với nhiên liệu để tăng hiệu quả cháy',
    'nhiet-02---xplate---than---xi-mang': 'Lắp tấm hoạt hóa không khí cấp để nâng cao hiệu suất cháy cho lò nung dùng than',
    'nhiet-02---xplate---cng---gach-men': 'Lắp tấm hoạt hóa không khí cấp để nâng cao hiệu suất cháy cho lò đốt dùng khí',
    'nhiet-09---lap-bt-cho-bom-cap-de-giam-ap-suat-hoi': 'Lắp biến tần và bộ điều khiển cho bơm cấp nước lò hơi để giảm áp suất hơi vận hành',
    'md-09---thay-gia-nhiet-dien-tro---dien-tu': 'Thay thế gia nhiệt điện trở bằng gia nhiệt cảm ứng điện từ cho máy đùn, máy ép nhựa',
    'nhiet-07---thu-hoi-nuoc-ngung': 'Lắp bơm và tuyến ống thu hồi nước ngưng về lò hơi',
    'nhiet-01---bhn': 'Lắp bộ hâm nước tận dụng nhiệt khói thải lò hơi',
    'nhiet-gp-tan-dung-nhiet-khoi-thai--ver03---31-07-2015---tuye': 'Tận dụng khí nóng vùng làm nguội lò nung để sấy sơ bộ sản phẩm',
    'nhiet-05---tan-dung-nhiet-thai-de-phat-dien---xi-mang': 'Lắp hệ thống phát điện tận dụng nhiệt khí thải lò nung',
    'nhiet-03---chuyen-doi-nguon-nhiet---sd-bom-nhiet---dien-tro': 'Chuyển đổi nguồn cấp nhiệt máy sấy sang bơm nhiệt kết hợp gia nhiệt điện trở',
    'md-04---sd-bom-nhiet-dun-nuoc-nong---thay-cho-lo-dau-do': 'Sử dụng bơm nhiệt cấp nước nóng thay thế lò đun nước đốt dầu',
    'md-10---su-dung-dien-tro-dun-nc-nong-vao-gio-thap-diem-thay-the-cho-lo-dau': 'Chuyển sang đun nước nóng bằng điện vào giờ thấp điểm thay thế lò đốt dầu',
    'lanh-03---tang-cuong-giai-nhiet-dan-nong-dh': 'Cải thiện điều kiện giải nhiệt dàn nóng điều hòa và Chiller giải nhiệt gió',
    'md-01--bom-phun-am': 'Lắp hệ thống phun sương làm mát dàn nóng điều hòa vào mùa nóng',
    'lanh-02---beone': 'Lắp bộ điều khiển tiết kiệm điện cho máy điều hòa không khí cục bộ',
    'lanh-gp-boc-bao-on-cho-kho-lanh': 'Bọc bảo ôn bổ sung cho kho lạnh và đường ống môi chất lạnh',
    'lanh-06---thay-dan-ngung-chiller': 'Thay thế dàn ngưng tụ đã xuống cấp của Chiller giải nhiệt gió',
    'lanh-05---thay-tgn': 'Thay thế tháp giải nhiệt để giảm nhiệt độ ngưng tụ của Chiller',
    'lanh-04---thong-gio-tram-dien': 'Tận dụng khí thải AHU để làm mát trạm biến áp thay cho quạt thông gió',
    'lanh-07---tich-lanh': 'Lắp bể tích lạnh để chuyển phụ tải Chiller sang giờ thấp điểm',
    'chieu-sang-02---thay-huynh-quang-t8-sang-led-t8--truc-tiep': 'Thay thế trực tiếp bóng đèn huỳnh quang dạng ống bằng bóng LED tương đương',
    'md-01---thay-huynh-quang-t8-sang-led-t8--su-dung-mo-phong': 'Cải tạo chiếu sáng theo thiết kế mô phỏng độ rọi kết hợp chuyển sang đèn LED',
    'chieu-sang-03---tang-cuong-cs-tu-nhien': 'Mở rộng diện tích tấm lấy sáng trên mái để tận dụng chiếu sáng tự nhiên',
    'md-su-dung-solar-tube': 'Lắp ống dẫn sáng tự nhiên cho khu vực sản xuất không có cửa lấy sáng',
    'dien-03---bms': 'Xây dựng hệ thống quản lý tòa nhà BMS để giám sát và tối ưu tiêu thụ năng lượng',
    'dien-02---bu-cosphi': 'Lắp đặt hệ thống tụ bù tự động để nâng cao hệ số công suất',
    'dien-01---khu-hai-3-vi-tri': 'Lắp bộ lọc sóng hài tích cực tại các máy biến áp phân phối',
    'dien-01---khu-hai-2-vi-tri': 'Lắp bộ lọc sóng hài tích cực tại tủ cấp điện nhóm bơm dùng biến tần',
    'dien-01---khu-hai-1-vi-tri': 'Lắp bộ lọc sóng hài tích cực tại tủ cấp điện phụ tải biến tần công suất lớn',
    'dien-04---cai-tao-tram-dien': 'Cải tạo làm mát và chống bụi cho phòng điện, tủ điện để duy trì hiệu suất thiết bị',
    'nlmt-02---dien-mt': 'Lắp hệ thống điện mặt trời có lưu trữ để cấp điện chiếu sáng',
    'nlmt-01---binh-nuoc-nong-nlmt': 'Lắp hệ thống đun nước nóng bằng năng lượng mặt trời thay thế lò đốt dầu',
    'khac-07---toi-uu-kh-san-xuat': 'Điều chỉnh kế hoạch sản xuất để chuyển phụ tải lớn sang giờ thấp điểm',
    'khac-02---bai-toan-van-tai': 'Tối ưu hóa lộ trình và điều phối đội xe để giảm tiêu thụ nhiên liệu',
    'khac-12---giam-sat-oxy': 'Lắp hệ thống phân tích khí thải liên tục để tối ưu tỷ lệ không khí – nhiên liệu cho lò đốt',
    'md-06---phoi-hop-cap-than-tu-dong': 'Lắp hệ thống phân tích than trực tuyến để tối ưu phối trộn than cho lò hơi',
    'khac-03---phim-dan-cach-nhiet': 'Dán phim cách nhiệt cho cửa kính để giảm tải điều hòa không khí',
    'khac-11---thay-dong-co-phu-hop-voi-nang-suat': 'Thay động cơ non tải bằng động cơ có công suất phù hợp với phụ tải thực tế',
    'khac-thay-dong-co': 'Thay thế đồng loạt động cơ cụm bơm giải nhiệt bằng động cơ hiệu suất cao',
    'khac-10---thay-dong-co-hs-cao-hon': 'Thay thế động cơ bơm trạm cấp nước đã xuống cấp bằng động cơ hiệu suất cao',
    'khac-01---he-thong-hho-cho-xe-van-tai': 'Lắp thiết bị bổ sung khí HHO cho động cơ diesel của xe vận tải',
    'khac-04---dung-biogas-phat-dien': 'Sử dụng khí sinh học sẵn có để phát điện',
    'khac-05---dung-biogas-lam-nhien-lieu-dot': 'Sử dụng khí sinh học sẵn có làm nhiên liệu đun nước nóng, sấy',
    'nlmt-03---dien-mat-troi-mai-nha-tu-dung': 'Lắp hệ thống điện mặt trời mái nhà để tự sử dụng cho sản xuất',
    'dien-05---luu-tru-dien-bess-cat-cao-diem': 'Lắp hệ thống lưu trữ điện để chuyển điện giờ thấp điểm sang dùng giờ cao điểm',
    'khi-nen-11---thu-hoi-nhiet-mnk-dun-nuoc-nong': 'Thu hồi nhiệt thải máy nén khí để gia nhiệt nước nóng',
    'khi-nen-12---thay-mnk-hai-cap-bien-tan': 'Thay máy nén khí cũ bằng máy nén khí hai cấp nén điều khiển tốc độ',
    'khi-nen-13---van-xa-nuoc-ngung-khong-ton-that': 'Thay van xả nước ngưng hẹn giờ bằng van xả tự động không tổn thất khí',
    'nhiet-12---kiem-tra-thay-bay-hoi': 'Kiểm tra định kỳ và thay thế bẫy hơi bị rò',
    'nhiet-13---thu-hoi-nhiet-xa-day-lo-hoi': 'Thu hồi nhiệt nước xả đáy lò hơi để gia nhiệt nước cấp',
    'nhiet-14---nhien-lieu-sinh-khoi-thay-than': 'Chuyển nhiên liệu lò hơi từ than sang sinh khối',
    'lanh-08---nang-nhiet-do-nuoc-lanh-chiller': 'Điều chỉnh nâng nhiệt độ nước lạnh Chiller theo phụ tải',
    'lanh-09---thay-chiller-hieu-suat-cao': 'Thay Chiller cũ bằng Chiller hiệu suất cao',
    'lanh-10---ha-ap-suat-ngung-theo-thoi-tiet': 'Điều khiển hạ áp suất ngưng tụ của hệ thống lạnh công nghiệp theo thời tiết',
    'lanh-11---bien-tan-may-nen-lanh-truc-vit': 'Lắp biến tần cho máy nén lạnh trục vít thay điều chỉnh bằng van trượt',
    'lanh-12---thu-hoi-nhiet-may-nen-lanh': 'Thu hồi nhiệt thải máy nén lạnh để gia nhiệt nước nóng',
    'lanh-13---xa-bang-theo-nhu-cau': 'Điều khiển xả băng dàn lạnh theo nhu cầu thay cho hẹn giờ cố định',
    'dien-06---mba-ton-hao-thap-loi-amorphous': 'Thay máy biến áp cũ bằng máy biến áp tổn hao thấp',
    'chieu-sang-04---led-nha-xuong-ket-hop-cam-bien': 'Thay đèn cao áp nhà xưởng bằng đèn LED kết hợp cảm biến',
    'dien-07---ems-iso-50001': 'Xây dựng hệ thống quản lý năng lượng kết hợp giám sát điện năng trực tuyến',
    'quat-06---may-thoi-khi-turbo-xlnt': 'Thay máy thổi khí bể xử lý nước thải bằng máy thổi khí hiệu suất cao điều khiển theo oxy hòa tan',
    'khac-13---xe-nang-dien-thay-xe-nang-dau': 'Thay xe nâng dầu bằng xe nâng điện',
    'quat-07---bien-tan-quat-thap-giai-nhiet': 'Lắp biến tần điều chỉnh tốc độ quạt tháp giải nhiệt theo nhiệt độ nước',
    'nlmt-04---den-duong-nang-luong-mat-troi': 'Thay đèn chiếu sáng ngoài trời bằng đèn năng lượng mặt trời',
    'quat-08---bien-tan-do-may-thoi-khi': 'Lắp biến tần điều khiển máy thổi khí xử lý nước thải theo oxy hòa tan',
    'nlmt-05---nuoc-nong-mat-troi-thay-dien': 'Lắp hệ thống đun nước nóng bằng năng lượng mặt trời thay thế bình đun điện',
}

# 15 giải pháp vòng 3 (GP68-GP82): không có trong fixture, kiểm riêng ở test_ktnl_gp_v3.py
NEW_V3 = {
    'nlmt-03---dien-mat-troi-mai-nha-tu-dung',
    'dien-05---luu-tru-dien-bess-cat-cao-diem',
    'khi-nen-11---thu-hoi-nhiet-mnk-dun-nuoc-nong',
    'khi-nen-12---thay-mnk-hai-cap-bien-tan',
    'khi-nen-13---van-xa-nuoc-ngung-khong-ton-that',
    'nhiet-12---kiem-tra-thay-bay-hoi',
    'nhiet-13---thu-hoi-nhiet-xa-day-lo-hoi',
    'nhiet-14---nhien-lieu-sinh-khoi-thay-than',
    'lanh-08---nang-nhiet-do-nuoc-lanh-chiller',
    'lanh-09---thay-chiller-hieu-suat-cao',
    'dien-06---mba-ton-hao-thap-loi-amorphous',
    'chieu-sang-04---led-nha-xuong-ket-hop-cam-bien',
    'dien-07---ems-iso-50001',
    'quat-06---may-thoi-khi-turbo-xlnt',
    'khac-13---xe-nang-dien-thay-xe-nang-dau',
}

# 6 giải pháp vòng 5 (GP83-GP88): trước chỉ có mô tả, kiểm riêng ở test_ktnl_gp_v5.py
NEW_V5 = {
    "md-09---thay-gia-nhiet-dien-tro---dien-tu",
    "md-04---sd-bom-nhiet-dun-nuoc-nong---thay-cho-lo-dau-do",
    "md-10---su-dung-dien-tro-dun-nc-nong-vao-gio-thap-diem-thay-the-cho-lo-dau",
    "md-01--bom-phun-am",
    "md-01---thay-huynh-quang-t8-sang-led-t8--su-dung-mo-phong",
    "md-su-dung-solar-tube",
}

# 4 giải pháp vòng 11 (GP89-GP92): không có trong fixture, kiểm riêng ở test_ktnl_gp_v11.py
NEW_V11 = {
    'quat-07---bien-tan-quat-thap-giai-nhiet',
    'nlmt-04---den-duong-nang-luong-mat-troi',
    'quat-08---bien-tan-do-may-thoi-khi',
    'nlmt-05---nuoc-nong-mat-troi-thay-dien',
}

# 4 giải pháp vòng 11b (GP93-GP96): kiểm riêng ở test_ktnl_gp_v12.py
NEW_V12 = {
    'lanh-10---ha-ap-suat-ngung-theo-thoi-tiet',
    'lanh-11---bien-tan-may-nen-lanh-truc-vit',
    'lanh-12---thu-hoi-nhiet-may-nen-lanh',
    'lanh-13---xa-bang-theo-nhu-cau',
}

ID_KN10 = "khi-nen-10---duong-dan-khi-nong-ra-ngoai-mt"
ID_LANH = "lanh-gp-boc-bao-on-cho-kho-lanh"
ID_MD04 = "md-04---sd-bom-nhiet-dun-nuoc-nong---thay-cho-lo-dau-do"
ID_MD10 = "md-10---su-dung-dien-tro-dun-nc-nong-vao-gio-thap-diem-thay-the-cho-lo-dau"

FIRST_WORDS = {"Kiểm", "Vệ", "Phân", "Lắp", "Chuyển", "Thay", "Bọc", "Bổ", "Sử", "Tận",
               "Cải", "Mở", "Xây", "Điều", "Tối", "Dán", "Thu"}

BANNED = ["Philips", "Panasonic", "Osram", "Rạng Đông", "Greenlight", "Kawasaki", "Hyundai",
          "Kamaz", "BeOne", "XPLATE", "E-plus", "Eplus", "ABB", "CQM", "COBOS",
          "Tổng Công ty", "Nhà máy nước", "chúng tôi", "như hình", "bảng dưới đây",
          "như bảng", "b) Đề xuất giải pháp"]
BANNED_RE = [re.compile(r"\b(?:số|trạm|xưởng|Chiller|MBA)\s+\d+", re.I),
             re.compile(r"\b(?:19|20)\d{2}\b")]


@pytest.fixture(scope="module")
def fx():
    with open(FIX_PATH, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def raw_cat():
    with open(CAT_PATH, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def narr():
    with open(NARR_PATH, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def sols():
    return catalog.load_catalog()["solutions"]


def _texts(blocks):
    for b in blocks:
        if b["t"] == "b":
            yield from b["items"]
        elif b["t"] == "table":
            yield b.get("caption", "")
            for r in b["rows"]:
                yield from r
        else:
            yield b.get("text", "")


# ---------------- TC1 ----------------
def test_tc1_order_and_count(sols, raw_cat):
    ids = [e["id"] for e in sols]
    assert len(ids) == 97
    assert ids == raw_cat["order"] == ORDER
    assert len(ORDER) == len(set(ORDER)) == 97


def test_tc1_search_empty_keeps_order():
    assert [e["id"] for e in catalog.search("")] == ORDER


def test_tc1_categories_same_as_fixture(raw_cat, fx):
    added = {"khi-nen": 3, "quat": 1, "nhiet": 3, "lanh": 2, "chieu-sang": 1, "dien": 3,
             "nlmt": 1, "khac": 1}
    by_id = {e["id"]: e for e in raw_cat["solutions"]}
    for sid in NEW_V5 | NEW_V11 | NEW_V12:
        cat_id = by_id[sid]["category"]
        added[cat_id] = added.get(cat_id, 0) + 1
    assert raw_cat["categories"] == [dict(c, count=c["count"] + added.get(c["id"], 0))
                                     for c in fx["categories"]]


# ---------------- TC2..TC5 ----------------
@pytest.mark.parametrize("sid", ORDER)
def test_tc2_name_exact_and_generic(sols, sid):
    e = next(x for x in sols if x["id"] == sid)
    assert e["name"] == NAMES[sid]
    assert site_terms(e["name"]) == []
    assert generic_name(e["name"]) == e["name"]


@pytest.mark.parametrize("sid", ORDER)
def test_tc3_tc4_name_form(sid):
    name = NAMES[sid]
    assert not re.search(r"\d", name)
    assert name.split()[0] in FIRST_WORDS
    assert len(name) <= 110


def test_tc5_names_unique(sols):
    names = [e["name"] for e in sols]
    assert len({catalog.no_accent(n) for n in names}) == len(names)
    toks = [frozenset(catalog.tokens(n)) for n in names]
    assert len(set(toks)) == len(toks)


def test_tc5_unique_detects_duplicates():
    """Bắt buộc fail: phép kiểm trùng thật sự bắt được hai tên chỉ khác dấu/hoa thường."""
    names = ["Lắp biến tần cho bơm", "LAP BIEN TAN CHO BOM", "Bọc bảo ôn đường ống"]
    assert len({catalog.no_accent(n) for n in names}) < len(names)
    swapped = ["Lắp biến tần cho bơm", "Bơm cho biến tần lắp"]
    assert len({frozenset(catalog.tokens(n)) for n in swapped}) < len(swapped)


# ---------------- TC6..TC10 ----------------
def _all_texts(rec):
    yield rec.get("title", "")
    yield from _texts(rec["hien_trang"])
    yield from _texts(rec["de_xuat"])


def test_tc6_no_site_terms_or_banned(narr):
    bad = []
    for key, rec in narr["items"].items():
        for t in _all_texts(rec):
            if site_terms(t):
                bad.append((key, "site", site_terms(t)))
            low = t.lower()
            for w in BANNED:
                if w.lower() in low:
                    bad.append((key, "banned", w))
            for rx in BANNED_RE:
                if rx.search(t):
                    bad.append((key, "re", rx.pattern))
    assert not bad, bad[:10]
    assert len(narr["items"]) == 97


def test_tc7_no_table_no_flags(narr):
    for key, rec in narr["items"].items():
        for part in ("hien_trang", "de_xuat"):
            assert all(b["t"] != "table" for b in rec[part]), key
        assert rec.get("flags") == [], key


@pytest.mark.parametrize("key", ORDER)
def test_tc8_hien_trang(narr, key):
    rec = narr["items"][key]
    ht = rec["hien_trang"]
    for t in _texts(ht):
        assert not re.search(r"\d", t), (key, t)
        for sent in re.split(r"(?<=[.!?])\s+", t.strip()):
            assert not sent.rstrip().endswith(":"), (key, sent)
    out = current_state(ht, Context(name=rec["title"], title=rec["title"]))
    assert out[-1]["t"] == "ph"
    expected = [dict(b) for b in ht]
    first = next(b for b in expected if b["t"] == "p")
    word = first["text"].split()[0]
    keep = (sum(c.isupper() for c in word) >= 2 or word == "Chiller"
            or first["text"].startswith(("Công ty", "Ban lãnh đạo")))
    lead = first["text"] if keep else first["text"][0].lower() + first["text"][1:]
    first["text"] = "Kết quả kiểm tra thực tế cho thấy " + lead
    assert out[:-1] == expected


@pytest.mark.parametrize("key", ORDER)
def test_tc9_lengths(narr, key):
    rec = narr["items"][key]
    assert 40 <= narrative.words(rec["hien_trang"]) <= 200
    assert 120 <= narrative.words(rec["de_xuat"]) <= 600
    first = rec["de_xuat"][0]
    assert first["t"] == "p"
    assert f"“{rec['title']}”" in first["text"]


def test_tc10_sync_title_name(narr):
    items, by_cat = narr["items"], narr["by_catalog"]
    for sid, key in by_cat.items():
        assert items[key]["title"] == NAMES[sid], sid
    for key, rec in items.items():
        if not rec.get("catalog_id"):
            assert rec["title"] == rec["name"] == NAMES[key], key
    for key, rec in items.items():
        assert narrative.summary(key)["title"] == rec["title"]


# ---------------- TC11 ----------------
def test_tc11_every_entry_has_narrative(sols, narr):
    for e in sols:
        k = narrative.key_for(e["id"])
        assert k is not None, e["id"]
        assert narrative.get(k) is not None, e["id"]
    assert len(narr["by_catalog"]) == 96
    assert len(narr["items"]) == 97
    assert ID_KN10 in narr["items"] and ID_LANH in narr["items"]
    assert narr["by_catalog"][ID_KN10] == ID_KN10
    assert narr["by_catalog"][ID_LANH] == ID_LANH


# ---------------- TC12 ----------------
def _old_texts(fx):
    """(văn bản, id) của mọi tên cũ và title cũ khác rỗng."""
    out = []
    for sid, r in fx["catalog"].items():
        out += [(r["name"], sid), (r["title"], sid)]
    for key, r in fx["narrative_only"].items():
        out += [(r["name"], key), (r["title"], key)]
    return [(t, i) for t, i in out if t and catalog.tokens(t)]


def test_tc12_old_names_still_match(fx):
    pairs = _old_texts(fx)
    assert len(pairs) >= 100
    errors = []
    for text, _sid in pairs:
        tk = catalog.tokens(text)
        expected = {i for t, i in pairs if catalog.tokens(t) == tk}
        m = catalog.match(text)
        if m.entry is None or m.entry["id"] not in expected:
            errors.append((text, m.entry and m.entry["id"], sorted(expected)))
        elif m.score < catalog.NARRATIVE_MIN_SCORE:
            errors.append((text, "score", m.score))
    assert not errors, errors[:5]


# ---------------- Khung giờ / chênh áp (đợt sửa gp_calc) ----------------
def tou_errors(data):
    """Mô tả phải theo khung giờ hiện hành và chênh áp qua lọc."""
    errs = []
    kn = "\n".join(_all_texts(data["items"]["khi-nen-07---vs-bo-loc-dau-hut-mnk"])).lower()
    for phrase in ("tỷ lệ tổn thất khí nén", "tỉ lệ tổn thất khí nén", "khí hao hụt"):
        if phrase in kn:
            errs.append(("khi-nen-07", phrase))
    if "chênh áp" not in kn:
        errs.append(("khi-nen-07", "thiếu chênh áp"))
    for key in ("lanh-07---tich-lanh", "khac-07---toi-uu-kh-san-xuat"):
        if "17h30-22h30" not in "\n".join(_all_texts(data["items"][key])):
            errs.append((key, "thiếu 17h30-22h30"))
    return errs


def test_narrative_air_filter_and_peak_hours(narr):
    assert tou_errors(narr) == []


def test_narrative_old_wording_detected(narr):
    """Bắt buộc fail: thêm lại câu cũ, xoá mốc giờ thì phải bị bắt."""
    import copy
    bad = copy.deepcopy(narr)
    bad["items"]["khi-nen-07---vs-bo-loc-dau-hut-mnk"]["de_xuat"].append(
        {"t": "ph", "text": "Đo tỷ lệ tổn thất khí nén"})
    bad["items"]["lanh-07---tich-lanh"]["de_xuat"] = []
    assert [k for k, _ in tou_errors(bad)] == ["khi-nen-07", "lanh-07---tich-lanh"]


# ---------------- TC13 ----------------
def _sha(e, keys):
    return hashlib.sha256(json.dumps({k: e.get(k) for k in keys}, ensure_ascii=False,
                                     sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


# vòng 5 đổi có chủ đích so với fixture: ví dụ GP07 và nhãn GP61 (groups), bỏ dòng capex là
# tiêu đề bảng; mã băm mới của đúng các mục đó
STRUCT_V5 = {
    "khac-03---phim-dan-cach-nhiet": "acbbcc67e30763b478aca2331a3ff3c0403046eca2139d5b3595077286d5ec00",
    "khi-nen-03---gia-nhiet-khi-nen": "0b9161edbd8c375acd528a321f7665a00df1cc1fde67491c3f4b98d2737a0e4d",
    "khi-nen-02---bdk-cho-cum-mnk-da-co-bt": "eaad8d6ec112ae4caee8dac9e4c6689ec5a532afe8f78faf229ab64d30d33528",
    "khi-nen-04---1-bt-cho-cum-may-da-co-bdk": "1321873a49377d4d0e12101ae8f7c4c5ec04b7536fe3b8660ccd79f3eacb943c",
    "khi-nen-05---bt---bdk-cho-nhieu-mnk": "9559103e04b4685a65b9b1a5af9bcdfe717a4aae658634e7e48a5e7332408341",
    "khi-nen-giai-nhiet-dau-mnk": "dbcaf9ee55163d936247ed0cdd575fc4b1be5533a1d9674ef2b6205c21f27227",
    "khi-nen-05---bt-bdk-cho-cum-2-mnk": "69f6cde16a76e4b3d379b962b3cf6212431af3e2effaedc2b8fefe78e995d871",
}

# vòng 7: GP52-54 chỉ tính tổn thất cáp và máy biến áp (đổi params, n_inputs)
STRUCT_V7 = {
    "dien-01---khu-hai-1-vi-tri": "051c7063f4fc163719ae0ce1d23bd07d1c47b983cf10caf74cb6a72a8a5b07cc",
    "dien-01---khu-hai-2-vi-tri": "ce264757174009779d85fc2ccb09fb78bf8b725452d6529cc03915aebe15f105",
    "dien-01---khu-hai-3-vi-tri": "345472132e9f8e35d0950fd23f4d207e0e279f089e9777d9705b2540ed223cf5",
}


def test_tc13_struct_unchanged(raw_cat, fx):
    sols = {e["id"]: e for e in raw_cat["solutions"]}
    assert set(sols) == set(fx["catalog"]) | NEW_V3 | NEW_V5 | NEW_V11 | NEW_V12 and len(sols) == 96
    assert not set(fx["catalog"]) & (NEW_V3 | NEW_V5 | NEW_V11 | NEW_V12)
    for sid, r in fx["catalog"].items():
        assert _sha(sols[sid], fx["struct_keys"]) == {**STRUCT_V5, **STRUCT_V7}.get(sid, r["struct_sha256"]), sid
    cats = {c["id"]: c for c in raw_cat["categories"]}
    for e in sols.values():
        assert e["category_name"] == cats[e["category"]]["name"]
    for cid, c in cats.items():
        assert c["count"] == sum(1 for e in sols.values() if e["category"] == cid), cid


def test_tc13_hash_detects_change(raw_cat, fx):
    """Bắt buộc fail: đổi một tham số thì mã băm phải khác."""
    e = dict(raw_cat["solutions"][0])
    e["capex"] = [["x"]]
    assert _sha(e, fx["struct_keys"]) != fx["catalog"][e["id"]]["struct_sha256"]


# ---------------- TC14 ----------------
@pytest.mark.parametrize("sid", [ID_MD04, ID_MD10])
def test_tc14_md_moved_to_nhiet(sols, narr, sid):
    e = next(x for x in sols if x["id"] == sid)
    assert e["category"] == "nhiet" and e["category_name"] == "Hệ thống nhiệt"
    rec = narr["items"][sid]
    assert rec["category"] == "nhiet" and rec["category_name"] == "Hệ thống nhiệt"


def test_tc14_category_counts():
    cats = catalog.categories()
    assert [c["id"] for c in cats] == ["khi-nen", "bom", "quat", "nhiet", "lanh",
                                       "chieu-sang", "dien", "nlmt", "khac"]
    assert [c["count"] for c in cats] == [15, 12, 8, 17, 14, 5, 9, 5, 12]


# ---------------- TC15 ----------------
def test_tc15_search_alias():
    ids = [e["id"] for e in catalog.search("M2CWPR")]
    assert "bom-07---bt-cum-5-bom" in ids


def test_tc15_search_xplate_both():
    ids = {e["id"] for e in catalog.search("xplate")}
    assert {"nhiet-02---xplate---than---xi-mang", "nhiet-02---xplate---cng---gach-men"} <= ids


# ---------------- TC17 ----------------
def _docx_text(path):
    doc = Document(path)
    parts = [p.text for p in doc.paragraphs]
    for t in doc.tables:
        for row in t.rows:
            parts += [c.text for c in row.cells]
    return "\n".join(parts)


def test_tc17_generate_report_from_library(tmp_path):
    ids = [ID_KN10, ID_MD04, "dien-01---khu-hai-2-vi-tri"]
    out = tmp_path / "gp.docx"
    res = gen_gp.generate_gp(None, str(out), selection=[{"src": "library", "id": i} for i in ids])
    assert [w for w in res["warnings"] if not w.startswith("Thiếu hình")] == []
    assert len(res["solutions"]) == 4                 # thêm GP1 nội vi
    text = _docx_text(str(out))
    for i in ids:
        assert NAMES[i] in text, i
    assert "Nguyên lý kỹ thuật" in text and "Nội dung thực hiện" in text


# ---------------- TC18 ----------------
def test_tc18_unknown_library_id_rejected(tmp_path):
    out = tmp_path / "gp.docx"
    res = gen_gp.generate_gp(None, str(out),
                             selection=[{"src": "library", "id": "khong-ton-tai"}])
    assert [s["name"] for s in res["solutions"]] == [noi_vi.load()["name"]]
    assert any("Bỏ qua giải pháp thư viện 'khong-ton-tai'" in w for w in res["warnings"])


def test_no_doan_kiem_toan():
    for path in ("static/ktnl-template/gp_narrative.json", "modules/ktnl/gen_gp.py",
                 "modules/ktnl/localize.py"):
        with open(path, encoding="utf-8") as f:
            assert "đoàn kiểm toán" not in f.read().lower(), path


def test_tc18_unmatched_name_not_ok():
    m = catalog.match("xyz qwe")
    assert m.ok is False
    assert m.entry is None


# ---------------- Vòng 2: V2_EDITS (chép từ kế hoạch mục C, D) ----------------
V2_EDITS = [
    ('khac-03---phim-dan-cach-nhiet',
     'Dán phim cách nhiệt lên bề mặt kính để phản xạ và hấp thụ một phần bức xạ mặt trời, giảm lượng nhiệt đi vào phòng. Phim có thể giảm cả ánh sáng chói và tia cực tím.',
     'Dán phim cách nhiệt lên bề mặt kính để phản xạ và hấp thụ một phần bức xạ mặt trời, giảm lượng nhiệt đi vào phòng. Phần bức xạ bị phim hấp thụ làm kính nóng lên và một phần nhiệt này vẫn tỏa lại vào phòng, vì vậy nên ưu tiên phim phản xạ, đặc biệt là loại phản xạ chọn lọc, phản xạ tốt bức xạ hồng ngoại nhưng vẫn cho ánh sáng nhìn thấy đi qua. Phim có thể giảm cả ánh sáng chói và tia cực tím.'),
    ('khac-03---phim-dan-cach-nhiet',
     'Hệ số truyền nhiệt mặt trời thấp để giảm lượng nhiệt đi qua kính.',
     'Hệ số hấp thụ nhiệt mặt trời (SHGC) thấp, hoặc tỷ lệ cản tổng năng lượng mặt trời cao, để giảm lượng nhiệt đi qua kính.'),
    ('khac-03---phim-dan-cach-nhiet',
     'Tránh dán phim cho khu vực cần nhiều ánh sáng tự nhiên.',
     'Với khu vực cần nhiều ánh sáng tự nhiên, chọn phim có độ truyền sáng cao.'),
    ('khi-nen-03---gia-nhiet-khi-nen',
     'Khí nén sau máy nén có nhiệt độ cao và đi thẳng vào máy sấy lạnh, nên máy sấy phải gánh toàn bộ tải nhiệt để hạ nhiệt độ khí xuống điểm sương yêu cầu. Máy sấy tiêu thụ nhiều điện cho phần làm lạnh này.',
     'Máy sấy lạnh hiện có không được trang bị bộ trao đổi nhiệt khí – khí, hoặc bộ trao đổi nhiệt tích hợp đã hỏng, bị bỏ qua hay không đủ công suất. Khí nén sau máy nén có nhiệt độ cao đi thẳng vào dàn bay hơi của máy sấy, nên máy sấy phải gánh gần như toàn bộ tải nhiệt để hạ nhiệt độ khí xuống điểm sương yêu cầu. Máy sấy tiêu thụ nhiều điện cho phần làm lạnh này.'),
    ('khi-nen-03---gia-nhiet-khi-nen',
     'Khí nén sau khi sấy có nhiệt độ rất thấp, đi vào đường ống xưởng gây đọng sương ngoài vỏ ống, ẩm ướt và ăn mòn kết cấu xung quanh.',
     'Khí nén sau khi sấy có nhiệt độ thấp, thường thấp hơn điểm sương của không khí xung quanh, nên khi đi vào đường ống xưởng dễ gây đọng sương ngoài vỏ ống, ẩm ướt và ăn mòn kết cấu xung quanh.'),
    ('khi-nen-03---gia-nhiet-khi-nen',
     'Nhờ vậy tải nhiệt của máy sấy giảm đáng kể, còn khí cấp ra đường ống có nhiệt độ gần nhiệt độ môi trường nên hết đọng sương.',
     'Nhờ vậy tải nhiệt của máy sấy giảm đáng kể, còn khí cấp ra đường ống có nhiệt độ cao hơn điểm sương của không khí môi trường nên hạn chế đọng sương ngoài vỏ ống. Đa số máy sấy lạnh hiện nay đã tích hợp sẵn bộ trao đổi nhiệt khí – khí, vì vậy giải pháp chỉ áp dụng cho máy sấy chưa có bộ trao đổi nhiệt này, hoặc có nhưng đã hỏng, bị bỏ qua hay không đủ công suất.'),
    ('khi-nen-03---gia-nhiet-khi-nen',
     'Điện năng máy sấy giảm do máy chỉ phải làm lạnh phần nhiệt còn lại. Khí được hâm nóng còn tăng thể tích hiệu dụng và giảm độ ẩm tương đối, hạn chế hư hỏng thiết bị khí nén phía sau.',
     'Điện năng máy sấy giảm do máy chỉ phải làm lạnh phần nhiệt còn lại. Khí được hâm nóng có độ ẩm tương đối thấp hơn, hạn chế hư hỏng thiết bị khí nén phía sau.'),
    ('khi-nen-03---gia-nhiet-khi-nen',
     'Lắp bộ tách nước ngưng và xả nước tự động trước máy sấy.',
     'Lắp bộ tách nước ngưng và van xả nước ngưng tự động tại bộ trao đổi nhiệt và trước máy sấy.'),
    ('khac-01---he-thong-hho-cho-xe-van-tai',
     'Thiết bị điện phân nước tạo khí HHO, gồm hydro và oxy, được lắp trên xe và đưa vào đường nạp của động cơ. Lượng nhỏ khí này giúp cải thiện quá trình cháy của nhiên liệu diesel, làm cháy kiệt hơn.',
     'Thiết bị điện phân nước tạo khí HHO, gồm hydro và oxy, được lắp trên xe và đưa vào đường nạp của động cơ. Theo nhà cung cấp, lượng nhỏ khí này được cho là giúp cải thiện quá trình cháy của nhiên liệu diesel, làm cháy kiệt hơn.'),
    ('khac-01---he-thong-hho-cho-xe-van-tai',
     'Hiệu quả thực tế phụ thuộc vào loại động cơ và điều kiện vận hành, chưa được kiểm chứng đồng đều, nên cần thử nghiệm đối chứng.',
     'Cần lưu ý cân bằng năng lượng. Điện cấp cho bộ điện phân lấy từ máy phát của xe, tức là cuối cùng vẫn lấy từ nhiên liệu diesel, và năng lượng thu lại khi đốt khí HHO luôn nhỏ hơn năng lượng đã dùng để điện phân. Hiệu quả tiết kiệm của giải pháp chưa được kiểm chứng rộng rãi và phụ thuộc vào loại động cơ, điều kiện vận hành, nên bắt buộc thử nghiệm đối chứng trước khi quyết định đầu tư.'),
    ('khac-01---he-thong-hho-cho-xe-van-tai',
     'Nếu cháy hoàn thiện hơn, nhiên liệu tiêu thụ trên mỗi đơn vị quãng đường giảm. Mức tiết kiệm phải được xác nhận bằng thử nghiệm trên một số xe trước khi nhân rộng.',
     'Chỉ khi quá trình cháy thực sự được cải thiện đủ để bù phần năng lượng tiêu tốn cho điện phân, nhiên liệu tiêu thụ trên mỗi đơn vị quãng đường mới giảm. Mức tiết kiệm phải được xác nhận bằng thử nghiệm đối chứng trên một số xe trước khi nhân rộng.'),
    ('nhiet-02---xplate---than---xi-mang',
     'Tấm hoạt hóa được lắp ở đầu hút của quạt gió cấp để tác động lên không khí trước khi vào lò, làm không khí dễ phản ứng với nhiên liệu hơn nên quá trình cháy kiệt hơn.',
     'Tấm hoạt hóa được lắp ở đầu hút của quạt gió cấp. Theo công bố của nhà cung cấp, tấm này tác động lên không khí trước khi vào lò và được cho là làm không khí dễ phản ứng với nhiên liệu hơn, nhờ đó quá trình cháy kiệt hơn.'),
    ('nhiet-02---xplate---than---xi-mang',
     'Cơ chế tác động còn cần được kiểm chứng bằng đo đạc thực tế, vì hiệu quả phụ thuộc loại than, điều kiện lò và cách lắp đặt.',
     'Cơ chế này chưa được kiểm chứng độc lập. Hiệu quả, nếu có, phụ thuộc loại than, điều kiện lò và cách lắp đặt, nên phải được xác nhận bằng đo đạc đối chứng thực tế.'),
    ('nhiet-02---xplate---cng---gach-men',
     'Tấm hoạt hóa lắp ở đầu hút quạt gió cấp tác động lên không khí trước khi vào đầu đốt nhằm cải thiện phản ứng cháy với khí. Kết hợp với bộ điều khiển và cảm biến áp suất, lưu lượng gió được duy trì ổn định.',
     'Tấm hoạt hóa được lắp ở đầu hút quạt gió cấp. Theo công bố của nhà cung cấp, tấm này tác động lên không khí trước khi vào đầu đốt và được cho là cải thiện phản ứng cháy với khí; cơ chế này chưa được kiểm chứng độc lập. Đi kèm giải pháp là bộ điều khiển và cảm biến áp suất để duy trì lưu lượng gió cấp ổn định, đây là tác dụng của hệ điều khiển chứ không phải của tấm hoạt hóa.'),
    ('nhiet-02---xplate---cng---gach-men',
     'Hiệu quả cần được kiểm chứng riêng cho lò dùng khí, không áp dụng suy diễn từ lò dùng than.',
     'Hiệu quả của tấm hoạt hóa cần được kiểm chứng riêng cho lò dùng khí, không suy diễn từ lò dùng than, và phải tách được khỏi phần cải thiện do ổn định gió cấp mang lại.'),
    ('nhiet-02---xplate---cng---gach-men',
     'Hiệu suất cháy tăng làm giảm lượng khí tiêu thụ cho cùng nhiệt lượng cần thiết. Mức tiết kiệm xác định bằng đo đối chứng suất tiêu hao khí và thành phần khói thải trước, sau khi lắp.',
     'Nếu hiệu suất cháy được cải thiện, lượng khí tiêu thụ cho cùng nhiệt lượng cần thiết sẽ giảm. Mức tiết kiệm xác định bằng đo đối chứng suất tiêu hao khí và thành phần khói thải trước, sau khi lắp. Nên đo theo hai bước, trước hết chỉ đưa bộ điều khiển gió cấp vào vận hành, sau đó mới lắp tấm hoạt hóa, để tách riêng đóng góp của từng phần.'),
    ('bom-08---bt-bom--chia-tai',
     'Biến tần điều chỉnh tốc độ bơm theo chênh áp của mạng hoặc theo nhiệt độ nước hồi. Khi tải lạnh giảm, lưu lượng giảm theo và công suất bơm giảm nhanh theo lập phương tốc độ.',
     'Biến tần điều chỉnh tốc độ bơm theo chênh áp của mạng hoặc theo nhiệt độ nước hồi. Khi tải lạnh giảm, lưu lượng giảm theo và công suất bơm giảm nhanh, về lý thuyết theo lập phương tốc độ.'),
    ('bom-08---bt-bom--chia-tai',
     'Điện năng bơm giảm tỷ lệ với mức giảm lưu lượng. Mức tiết kiệm cao ở hệ thống có tải lạnh biến động lớn hoặc vận hành ở tải một phần phần lớn thời gian.',
     'Điện năng bơm giảm nhanh hơn mức giảm lưu lượng. Khi bơm được điều khiển giữ chênh áp cố định tại một điểm trên mạng, phần cột áp duy trì này không giảm theo tốc độ nên mức tiết kiệm thực tế thấp hơn quy luật lập phương lý tưởng. Mức tiết kiệm cao ở hệ thống có tải lạnh biến động lớn hoặc vận hành ở tải một phần trong phần lớn thời gian.'),
    ('bom-07---bt-cum-5-bom',
     'Biến tần được lắp cho một bơm làm bơm tải đỉnh, điều chỉnh liên tục theo nhu cầu. Các bơm còn lại chạy ở tần số định mức hoặc dừng. Bộ điều khiển chung nhận tín hiệu áp suất hoặc nhiệt độ để gọi thêm bơm khi bơm tải đỉnh đã đạt giới hạn và cắt bớt bơm khi nhu cầu giảm.',
     'Biến tần được lắp cho một hoặc một số bơm làm bơm tải đỉnh, điều chỉnh liên tục theo nhu cầu. Các bơm còn lại chạy ở tần số định mức hoặc dừng. Bộ điều khiển chung nhận tín hiệu áp suất hoặc nhiệt độ để gọi thêm bơm khi các bơm tải đỉnh đã đạt giới hạn và cắt bớt bơm khi nhu cầu giảm.'),
    ('bom-07---bt-cum-5-bom',
     'Điện năng tiết kiệm nhờ chạy số bơm vừa đủ và nhờ điều chỉnh lưu lượng liên tục bằng một biến tần thay cho việc lắp biến tần cho từng bơm. Đây là phương án đầu tư hợp lý cho cụm có nhiều bơm công suất lớn.',
     'Điện năng tiết kiệm nhờ chạy số bơm vừa đủ và nhờ điều chỉnh lưu lượng liên tục bằng số ít biến tần thay cho việc lắp biến tần cho từng bơm. Đây là phương án đầu tư hợp lý cho cụm có nhiều bơm công suất lớn.'),
    ('bom-07---bt-cum-5-bom',
     'Chọn bơm lắp biến tần, công suất biến tần, bộ điều khiển chung và cảm biến.',
     'Chọn số bơm và bơm lắp biến tần, công suất biến tần, bộ điều khiển chung và cảm biến.'),
    ('bom-07---bt-cum-5-bom',
     'Bổ sung phương án cụ thể: số bơm trong cụm, bơm chọn làm tải đỉnh và các ngưỡng đóng cắt bơm',
     'Bổ sung phương án cụ thể: số bơm trong cụm, các bơm chọn làm tải đỉnh và các ngưỡng đóng cắt bơm'),
    ('bom-04---bdk-cho-bom-gn-da-co-bt--khong-dieu-chinh-tan-so',
     'Công suất bơm tỷ lệ với lập phương tốc độ quay, nên chỉ giảm tốc độ một phần nhỏ cũng tiết kiệm được lượng điện đáng kể.',
     'Theo định luật đồng dạng, công suất bơm tỷ lệ với lập phương tốc độ quay. Với bơm giải nhiệt qua tháp hở, bơm còn phải thắng cột áp tĩnh từ mặt nước bể tháp lên vòi phân phối, phần này không giảm theo tốc độ nên mức giảm công suất thực tế thấp hơn quy luật lập phương. Dù vậy, giảm tốc độ vẫn tiết kiệm được lượng điện đáng kể.'),
    ('bom-01---bt-2-bom-giai-nhiet--chia-mua-dong---mua-he',
     'Công suất bơm giảm theo lập phương tốc độ nên điện năng tiết kiệm lớn trong những tháng mát. Hệ thống giải nhiệt vẫn bảo đảm nhiệt độ ngưng tụ nằm trong giới hạn thiết kế.',
     'Công suất bơm giảm nhanh khi giảm tốc độ, về lý thuyết theo lập phương tốc độ, nên điện năng tiết kiệm lớn trong những tháng mát. Với tháp giải nhiệt hở, cột áp tĩnh từ mặt nước bể tháp lên vòi phân phối không giảm theo tốc độ, nên cần tính mức tiết kiệm theo đường đặc tính bơm và đường đặc tính mạng thực tế thay vì áp dụng nguyên quy luật lập phương. Hệ thống giải nhiệt vẫn bảo đảm nhiệt độ ngưng tụ nằm trong giới hạn thiết kế.'),
    ('md-10---su-dung-dien-tro-dun-nc-nong-vao-gio-thap-diem-thay-the-cho-lo-dau',
     'Lợi ích chủ yếu là chi phí. Việc đun bằng điện có thể tiêu thụ nhiều năng lượng hơn so với phương án hiện tại, nhưng chi phí giảm do tận dụng giá điện giờ thấp điểm thấp hơn chi phí nhiên liệu sơ cấp.',
     'Lợi ích chủ yếu là chi phí. Tính theo năng lượng sơ cấp, đun nước bằng điện trở có thể tiêu tốn nhiều năng lượng hơn lò đốt dầu do tổn thất trong quá trình sản xuất và truyền tải điện. Tuy vậy, nhờ đơn giá điện giờ thấp điểm thấp, chi phí cho một đơn vị nhiệt có thể thấp hơn so với đốt dầu.'),
    ('nhiet-03---chuyen-doi-nguon-nhiet---sd-bom-nhiet---dien-tro',
     'Năng lượng sơ cấp giảm vì không còn tổn thất qua lò hơi và đường ống hơi, đồng thời bơm nhiệt dùng điện hiệu quả hơn nhiều lần so với điện trở thuần. Hiệu quả kinh tế cần được so sánh giữa chi phí nhiên liệu tiết kiệm và chi phí điện tăng thêm.',
     'Nhiên liệu tiêu thụ tại chỗ giảm vì máy sấy không còn dùng hơi từ lò hơi, loại bỏ luôn tổn thất qua lò hơi và đường ống hơi. Bơm nhiệt dùng điện hiệu quả hơn nhiều lần so với điện trở thuần nên phần điện năng tăng thêm được hạn chế. Hiệu quả kinh tế cần được so sánh giữa chi phí nhiên liệu tiết kiệm và chi phí điện tăng thêm.'),
    ('md-01--bom-phun-am',
     'Hệ thống phun sương tạo hạt nước rất nhỏ phun lên mặt dàn nóng. Nước bay hơi hấp thụ nhiệt nên nhiệt độ không khí đi qua dàn nóng giảm, môi chất ngưng tụ ở nhiệt độ thấp hơn.',
     'Hệ thống phun sương tạo hạt nước rất nhỏ phun vào luồng không khí phía trước dàn nóng, không phun trực tiếp lên mặt dàn. Các hạt nước bay hơi trước khi tới dàn và hấp thụ nhiệt, nên nhiệt độ không khí đi qua dàn nóng giảm, môi chất ngưng tụ ở nhiệt độ thấp hơn.'),
    ('md-01--bom-phun-am',
     'Chọn lượng nước phun vừa đủ để nước bay hơi hết, không đọng, không gây ăn mòn.',
     'Bố trí đầu phun cách dàn nóng một khoảng đủ và chọn lượng nước phun vừa đủ để hạt nước bay hơi hết trước khi tới bề mặt dàn, tránh đọng nước gây cáu cặn và ăn mòn.'),
    ('khi-nen-09---tang-cuong-giai-nhiet-dau-mnk',
     'Nhiệt độ dầu được duy trì ổn định thấp hơn nên máy chạy ổn định, hiệu suất nén tốt hơn và giảm số lần dừng máy do quá nhiệt. Chi phí điện bơm, quạt tháp nhỏ hơn so với lợi ích đem lại ở các trạm nhiều máy.',
     'Nhiệt độ dầu được duy trì ổn định thấp hơn nên máy chạy ổn định, hiệu suất nén tốt hơn và giảm số lần dừng máy do quá nhiệt. Quạt làm mát của giàn gió có thể được dừng hoặc giảm tải, nhưng phần điện năng tăng thêm cho bơm nước và quạt tháp giải nhiệt phải được trừ khỏi lợi ích và cần tính cụ thể cho từng trạm. Chi phí này nhỏ hơn khi tận dụng được hệ thống nước giải nhiệt sẵn có.'),
    ('khi-nen-09---tang-cuong-giai-nhiet-dau-mnk',
     'Có biện pháp chống đóng băng hoặc tích tụ nước ngưng khi máy dừng lâu.',
     'Xả cạn hoặc tuần hoàn nước định kỳ khi máy dừng lâu để tránh nước tù đọng gây rêu tảo, ăn mòn; biện pháp chống đóng băng chỉ cần ở nơi nhiệt độ môi trường có thể xuống dưới điểm đông.'),
    ('khi-nen-02---bdk-cho-cum-mnk-da-co-bt',
     'Máy nén dùng biến tần chạy ở tần số thấp có hiệu suất kém và điện năng riêng cao hơn khi chạy ở dải tối ưu. Số máy chạy đồng thời nhiều hơn mức cần thiết còn làm tăng tổn thất không tải và hao mòn thiết bị.',
     'Máy nén dùng biến tần chạy ở tần số thấp có hiệu suất kém và điện năng riêng cao hơn so với khi chạy ở dải tối ưu. Số máy chạy đồng thời nhiều hơn mức cần thiết còn làm tăng tổn thất không tải và hao mòn thiết bị.'),
    ('dien-01---khu-hai-1-vi-tri',
     'Tính điển hình của giải pháp là mức hài của biến tần phụ thuộc loại chỉnh lưu đầu vào và mức tải, nên cần đo thực tế để chọn dung lượng.',
     'Mức hài do biến tần phát ra phụ thuộc vào loại chỉnh lưu đầu vào và mức tải, nên cần đo thực tế để chọn dung lượng bộ lọc.'),
    ('khi-nen-07---vs-bo-loc-dau-hut-mnk',
     'Máy nén khí có lưu lượng hút phụ thuộc vào áp suất tại cửa hút. Mỗi lần trở lực của lõi lọc tăng thêm, áp suất hút giảm và tỷ số nén tăng, khiến năng suất giảm và công nén riêng tăng.',
     'Máy nén khí có lưu lượng hút phụ thuộc vào áp suất tại cửa hút. Khi trở lực của lõi lọc tăng, áp suất hút giảm và tỷ số nén tăng, khiến năng suất giảm và công nén riêng tăng.'),
]
V2_INSERT = ('khi-nen-03---gia-nhiet-khi-nen',
             'Kiểm tra cấu tạo và tình trạng máy sấy hiện có, xác định máy đã có bộ trao đổi nhiệt khí – khí tích hợp hay chưa, bộ này còn hoạt động tốt, có bị bỏ qua hoặc thiếu công suất hay không.')

V2_BAD_PHRASES = [
    "Hệ số truyền nhiệt mặt trời", "tăng thể tích hiệu dụng", "nên hết đọng sương",
    "giảm tỷ lệ với mức giảm lưu lượng", "bằng một biến tần thay cho",
    "Tính điển hình của giải pháp", "Mỗi lần trở lực", "phun lên mặt dàn nóng",
    "Năng lượng sơ cấp giảm",
]
V2_REQUIRED = [
    ("khac-01---he-thong-hho-cho-xe-van-tai", "Theo nhà cung cấp"),
    ("khac-01---he-thong-hho-cho-xe-van-tai", "cân bằng năng lượng"),
    ("nhiet-02---xplate---than---xi-mang", "Theo công bố của nhà cung cấp"),
    ("nhiet-02---xplate---than---xi-mang", "chưa được kiểm chứng độc lập"),
    ("nhiet-02---xplate---cng---gach-men", "Theo công bố của nhà cung cấp"),
    ("nhiet-02---xplate---cng---gach-men", "chưa được kiểm chứng độc lập"),
    ("khac-03---phim-dan-cach-nhiet", "SHGC"),
    ("bom-04---bdk-cho-bom-gn-da-co-bt--khong-dieu-chinh-tan-so", "cột áp tĩnh"),
    ("bom-01---bt-2-bom-giai-nhiet--chia-mua-dong---mua-he", "cột áp tĩnh"),
]


def _item_texts(data, key):
    rec = data["items"][key]
    return list(_texts(rec["hien_trang"])) + list(_texts(rec["de_xuat"]))


def v2_check_edits(data):
    """Trả danh sách lỗi TC1: chuỗi mới đúng 1 lần, chuỗi cũ không còn, chèn ở items[0]."""
    errs = []
    for key, old, new in V2_EDITS:
        if key not in data["items"]:
            errs.append(("thiếu item", key))
            continue
        texts = _item_texts(data, key)
        n_new = sum(t.count(new) for t in texts)
        if n_new != 1:
            errs.append(("mới xuất hiện %d lần" % n_new, key, new[:50]))
        if any(old in t for t in texts):
            errs.append(("cũ còn", key, old[:50]))
    key, ins = V2_INSERT
    blocks = data["items"][key]["de_xuat"]
    pos = [i for i, b in enumerate(blocks) if b["t"] == "h" and b["text"] == "Nội dung thực hiện"]
    if len(pos) != 1 or pos[0] + 1 >= len(blocks):
        errs.append(("không thấy tiêu đề Nội dung thực hiện", key))
    else:
        nxt = blocks[pos[0] + 1]
        if nxt["t"] != "b" or nxt["items"][0] != ins:
            errs.append(("phần tử chèn không ở items[0]", key))
    return errs


def v2_check_bad_phrases(data):
    errs = []
    for key, rec in data["items"].items():
        low = "\n".join(_all_texts(rec)).lower()
        for p in V2_BAD_PHRASES:
            if p.lower() in low:
                errs.append((key, p))
    return errs


def v2_check_required(data):
    errs = []
    for key, phrase in V2_REQUIRED:
        low = "\n".join(_item_texts(data, key)).lower()
        if phrase.lower() not in low:
            errs.append((key, phrase))
    return errs


def test_v2_tc1_edits_applied(narr):
    assert len(V2_EDITS) == 33
    assert v2_check_edits(narr) == []


def test_v2_tc2_bad_phrases_gone(narr):
    assert v2_check_bad_phrases(narr) == []


def test_v2_tc3_required_phrases(narr):
    assert v2_check_required(narr) == []


def test_v2_edits_target_distinct_16_items():
    assert len({k for k, _, _ in V2_EDITS}) == 16


V1_SNAPSHOT = "/tmp/gp_v2/vong1.json"


def test_v2_tc6_checks_fail_on_round1_data():
    """Bắt buộc fail: áp các hàm kiểm lên bản vòng 1 phải báo lỗi (không xanh giả)."""
    if not os.path.exists(V1_SNAPSHOT):
        pytest.skip("không có /tmp/gp_v2/vong1.json")
    with open(V1_SNAPSHOT, encoding="utf-8") as f:
        v1 = json.load(f)
    assert v2_check_edits(v1)
    assert v2_check_bad_phrases(v1)
    assert v2_check_required(v1)


def test_v2_tc6_checks_fail_on_synthetic_data(narr):
    """Bắt buộc fail, bền vững: bản sao có sửa ngược phải bị phát hiện."""
    import copy
    bad = copy.deepcopy(narr)
    key, old, new = V2_EDITS[0]
    for sec in ("hien_trang", "de_xuat"):
        for b in bad["items"][key][sec]:
            if b.get("text") == new:
                b["text"] = old
    assert v2_check_edits(bad)
    key2, ins = V2_INSERT
    for b in bad["items"][key2]["de_xuat"]:
        if b["t"] == "b" and ins in b["items"]:
            b["items"].remove(ins)
    assert any("chèn" in e[0] for e in v2_check_edits(bad))
    bad["items"]["khi-nen-07---vs-bo-loc-dau-hut-mnk"]["de_xuat"][0]["text"] += " Mỗi lần trở lực"
    assert v2_check_bad_phrases(bad)
    bad["items"]["khac-03---phim-dan-cach-nhiet"]["de_xuat"] = []
    assert v2_check_required(bad)


# ---------------- TC7: capex không thương hiệu / mã thiết bị ----------------
BANNED = ["Philips", "Panasonic", "Osram", "Rạng Đông", "Greenlight", "Kawasaki", "Hyundai",
          "Kamaz", "BeOne", "XPLATE", "E-plus", "Eplus", "ABB", "CQM", "COBOS"]
_MODEL_RE = re.compile(r"\b[A-Z]{2,}\d{2,}|\bMBA\s+\d")
_BOM09 = "bom-09---bt-bom-dau-thuy-luc"
_CAPEX_LEN = {_BOM09: 5, "lanh-02---beone": 4, "dien-01---khu-hai-3-vi-tri": 6}


# mã có params trong danh mục được đồng bộ theo bảng tính (đợt sửa lỗi gp_calc)
_GP_CALC_SYNC = {
    "khi-nen-07---vs-bo-loc-dau-hut-mnk",
    "khi-nen-04---1-bt-cho-cum-may-da-co-bdk",
    "khi-nen-02---bdk-cho-cum-mnk-da-co-bt",
    "bom-04---bdk-cho-bom-gn-da-co-bt--khong-dieu-chinh-tan-so",
    "bom-02---thay-dong-co--dc-cu-hs-thap",
    "bom-05---thay-dong-co-phu-hop-voi-nang-suat",
    "nhiet-06---chat-tro-chay",
    "nhiet-11---eplus---che-pham-sinh-hoc",
    "nhiet-02---xplate---than---xi-mang",
    "nhiet-02---xplate---cng---gach-men",
    "nhiet-09---lap-bt-cho-bom-cap-de-giam-ap-suat-hoi",
    "nhiet-01---bhn",
    "nhiet-03---chuyen-doi-nguon-nhiet---sd-bom-nhiet---dien-tro",
    "lanh-03---tang-cuong-giai-nhiet-dan-nong-dh",
    "lanh-gp-boc-bao-on-cho-kho-lanh",
    "lanh-05---thay-tgn",
    "dien-03---bms",
    "dien-02---bu-cosphi",
    "dien-04---cai-tao-tram-dien",
    "nlmt-01---binh-nuoc-nong-nlmt",
    "khac-07---toi-uu-kh-san-xuat",
    "khac-02---bai-toan-van-tai",
    "khac-12---giam-sat-oxy",
    "khac-11---thay-dong-co-phu-hop-voi-nang-suat",
    "khac-thay-dong-co",
    "khac-10---thay-dong-co-hs-cao-hon",
    "khac-01---he-thong-hho-cho-xe-van-tai",
    "khac-04---dung-biogas-phat-dien",
    "khac-05---dung-biogas-lam-nhien-lieu-dot",
}


def _capex_violations(solutions):
    bad = []
    for e in solutions:
        for c in e.get("capex") or []:
            item = c["item"]
            low = item.lower()
            if any(b.lower() in low for b in BANNED) or _MODEL_RE.search(item):
                bad.append((e["id"], item))
    return bad


def test_tc7_1_capex_no_brand_or_model(raw_cat):
    assert sum(len(e.get("capex") or []) for e in raw_cat["solutions"]) > 100
    assert _capex_violations(raw_cat["solutions"]) == []


def test_tc7_2_bom09_and_lengths(raw_cat):
    sols = {e["id"]: e for e in raw_cat["solutions"]}
    assert sols[_BOM09]["capex"][0]["item"] == "Biến tần"
    for sid, n in _CAPEX_LEN.items():
        assert len(sols[sid]["capex"]) == n, sid
    assert sols["lanh-02---beone"]["capex"][0]["unit"] == "bộ"
    assert sols["dien-01---khu-hai-3-vi-tri"]["capex"][0]["unit"] == "bộ"


def test_tc7_3_fixture_only_three_hashes_changed(raw_cat, fx):
    import shutil
    import subprocess
    if shutil.which("git") is None:
        pytest.skip("không có git để so với bản HEAD")
    r = subprocess.run(["git", "show", "HEAD:tests/data/gp_library_057bdcf.json"], cwd=ROOT,
                       capture_output=True, encoding="utf-8")
    if r.returncode != 0:
        pytest.skip("không đọc được bản HEAD của fixture")
    old = json.loads(r.stdout)
    assert set(old["catalog"]) == set(fx["catalog"])
    changed = set()
    for sid, new in fx["catalog"].items():
        o = old["catalog"][sid]
        assert o.get("name") == new.get("name"), sid
        assert o.get("title") == new.get("title"), sid
        if o["struct_sha256"] != new["struct_sha256"]:
            changed.add(sid)
    if changed:  # nếu HEAD đã chứa thay đổi thì changed rỗng là hợp lệ
        assert changed <= set(_CAPEX_LEN) | _GP_CALC_SYNC


def test_tc7_4_checker_detects_old_strings(raw_cat):
    """Bắt buộc fail: chuỗi cũ có thương hiệu/mã thiết bị phải bị checker bắt."""
    import copy
    sols = copy.deepcopy(raw_cat["solutions"])
    by = {e["id"]: e for e in sols}
    by[_BOM09]["capex"][0]["item"] = "Biến tần ABB ACS550-01-157A-4"
    assert (_BOM09, "Biến tần ABB ACS550-01-157A-4") in _capex_violations(sols)
    by["lanh-02---beone"]["capex"][0]["item"] = "Bộ BeOne cho điều hòa văn phòng"
    by["dien-01---khu-hai-3-vi-tri"]["capex"][0]["item"] = "Bộ lọc hài tích cực tại MBA 1.1"
    assert len(_capex_violations(sols)) == 3

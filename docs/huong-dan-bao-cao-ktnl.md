# Hồ sơ dự án và báo cáo KTNL đủ 7 chương

## Luồng dùng
```
python -m modules.baocao_ktnl tao <thư mục>          # tạo ho-so.json, nguon/, anh/, ra/
python -m modules.baocao_ktnl kiem <thư mục>         # kiểm kiểu, khoá, file
python -m modules.baocao_ktnl xuat <thư mục> [-o FILE] [--khong-word]
python -m modules.baocao_ktnl muc                    # id mục văn bản và chỗ đặt hình
python -m modules.baocao_ktnl mau                    # hồ sơ rỗng kèm giải thích
```
Chạy ở gốc repo. Thêm `--json` để đọc kết quả bằng chương trình. Mã thoát: 0 xong (kể cả còn thiếu), 1 lỗi hồ sơ
hoặc không xuất được, 2 sai lệnh hoặc không có hồ sơ. Kết quả: `ra/bao-cao-ktnl.docx` và `ra/doi-chieu.md`.

## Khoá `tep` (đường dẫn tương đối trong thư mục dự án)
| Khoá | Nội dung |
|---|---|
| `dlnl` | Excel dữ liệu năng lượng |
| `gp` | Excel giải pháp tiết kiệm năng lượng |
| `kew_ket_qua` | Thư mục đã có `Chương 4 …`, `Chương 5 …`, `Bảng 6.3 …` (ưu tiên dùng) |
| `kew` | ZIP/RAR file đo; công cụ xử lý trên bản sao, kết quả chép vào `ra/kew/` |

## Thay đoạn văn bằng `van_ban`
`{"van_ban": {"ch6.han-che": "Đoạn viết riêng."}}`. Cú pháp: đoạn cách nhau dòng trống, `- ` là gạch đầu dòng.
Chữ trong `van_ban` giữ nguyên, không đổi từ theo ngành. Id phần DLNL/GP (ví dụ `dlnl:dien`) cũng dùng được.

## Ảnh
`{"anh": [{"file": "anh/so-do.png", "muc": "so_do_dien", "chu_thich": "...", "thu_tu": 1}]}`. Chỉ nhận PNG, JPG.
Chỗ bắt buộc mà chưa có ảnh thì báo cáo có khung giữ chỗ.

## Cân bằng điện năng
`số lượng × công suất × giờ/ngày × ngày/năm × hệ số`; có `p_do_kw` thì hệ số 1, không thì
`p_dinh_muc_kw × he_so_su_dung`. Thiết bị đã tính ở tổng cấp thì đặt `"tinh_can_bang": false`.

Thiết bị `"he_thong": "nang_luong_tai_tao"` được coi là nguồn phát, không cộng vào tiêu thụ (trừ khi đặt
`"tinh_can_bang": true`).

## Kế hoạch thực hiện (`ke_hoach`)
`giai_phap` là tên, hoặc số thứ tự giải pháp **trong file Excel GP** (không phải số in trong báo cáo); hai số khác
nhau thì có cảnh báo.

## Gộp dữ liệu
`gop` chỉ khớp với mục đã có trong hồ sơ, mỗi mục một lần: hai dòng trùng tên trong dữ liệu mới được giữ cả hai.

## Cảnh báo
- Văn bản pháp lý chưa đối chiếu ngày hiệu lực: soát với văn bản gốc trước khi phát hành.
- Khớp cân bằng dưới 80%: soát công suất, giờ vận hành, bổ sung thiết bị.
- Hệ số phát thải Excel khác hệ số hiện hành: số trong Excel được giữ nguyên, tự quyết có sửa Excel không.
- Tên, năm cơ sở, tổng điện lệch giữa hồ sơ, DLNL, GP: báo cáo dùng tên trong hồ sơ, không sửa số.

## Giới hạn
- Không có Microsoft Word thì mục lục chưa có số trang; mở bằng Word và cập nhật trường (Ctrl+A, F9).
- Nhận xét KEW chèn nguyên văn. Bảng KEW khổ ngang được thu về khổ dọc, chữ trong bảng 9 pt.
- Phần DLNL của bệnh viện, tòa nhà còn thuật ngữ "sản xuất", "sản lượng sản phẩm".
- Chưa gọi AI, chưa có giao diện web.

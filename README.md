# PLT Process

Hệ thống Web (Flask) tích hợp các công cụ hỗ trợ xử lý dữ liệu đo chất lượng điện (máy Kyoritsu KEW), tự động hóa báo cáo Word/Excel và một số tiện ích văn phòng.

## Tính năng chính

### Đo chất lượng điện & báo cáo
- **Phân tích KEW** (`/kew`): Xử lý dữ liệu điện năng từ máy đo Kyoritsu trong một lần nạp file đo RAR/ZIP: sắp xếp file đo, phát hiện sự cố PQ, sinh báo cáo Word (chương 4, chương 5, bảng 6) và Excel MBA. Xem [docs/huong-dan-xu-ly-kew.md](docs/huong-dan-xu-ly-kew.md).
- **Sửa ảnh KEW** (`/img`): Thay đổi thông số trực tiếp trên ảnh `.BMP` của máy đo, xử lý hàng loạt, đóng dấu thời gian, sửa đảo chiều CT.
- **Kiểm toán năng lượng – KTNL** (`/ktnl`): Sinh các phần Word cho báo cáo kiểm toán năng lượng: Dữ liệu năng lượng (DLNL) và Giải pháp tiết kiệm năng lượng (GP-TKNL) từ file Excel. Có bước xem, sửa và duyệt nội dung trước khi xuất Word; phần nhờ AI viết lại tắt mặc định, bật bằng khoá API của dịch vụ do bạn chọn. Xem [docs/huong-dan-ktnl.md](docs/huong-dan-ktnl.md).

### Tiện ích văn phòng
- **Xử lý PDF**:
  - Tách file in (`/pdf`): Phân loại tự động trang bìa, trang màu và trang trắng đen để tối ưu chi phí in.
  - PDF → Scan (`/pdf-scan`): Chuyển PDF thành bản scan chỉ còn ảnh, bỏ chữ và metadata; xử lý được nhiều file.
- **Nén ảnh** (`/compress`): Nén và thu nhỏ hàng loạt ảnh JPG/PNG/WebP/TIFF/BMP/HEIC hoặc cả file RAR/ZIP; chỉnh chất lượng, kích thước tối đa, xóa metadata, tự xoay theo EXIF.
- **Tạo mã QR** (`/qr`): Tạo QR cho URL, văn bản, email, điện thoại, Wi-Fi, vCard, SMS; tùy chỉnh màu, gradient, logo, nhãn chữ; xuất PNG/SVG; tạo hàng loạt.
- **Dịch tài liệu Word** (`/translate`): Dịch file `.docx`/`.docm`/`.doc` bằng cách sửa chữ ngay trong file gốc nên giữ định dạng, ảnh, trường, chú thích và macro; dịch tự động qua Google (dự phòng MyMemory) có tiến trình và báo câu chưa dịch được, hoặc chỉnh tay song ngữ, xuất/nhập CSV.

## File nén tải về
Trang web mặc định tải file nén dạng RAR, có thể chọn ZIP ngay cạnh nút tải (lựa chọn dùng chung mọi công cụ và được nhớ trên trình duyệt). Tạo RAR cần WinRAR cài trên máy chạy server; không có hoặc nén lỗi thì tự trả ZIP và báo trên trang.

API vẫn trả ZIP như trước, trừ khi yêu cầu có header `X-PLT-Archive: rar`. Khi phải trả ZIP thay, phản hồi có header `X-PLT-Archive-Fallback` = `missing` (không tìm thấy WinRAR) hoặc `error` (nén lỗi).

## Yêu cầu
- Python 3.9+.
- Windows + Microsoft Office (pywin32) cho dịch file `.doc` và cập nhật mục lục báo cáo KTNL bằng Word.
- File RAR: cần Python 3.10+ trên máy x86_64 (gói `unrar2-cffi` cài theo `requirements.txt`); không nhận RAR chia nhiều phần hoặc có mật khẩu. Máy không đáp ứng thì dùng ZIP.
- Tạo file RAR để tải về: `Rar.exe` của WinRAR (Linux: lệnh `rar`), tìm theo `PLT_RAR_EXE`, registry WinRAR, `Program Files\WinRAR` rồi `PATH`.

## Cài đặt & Khởi chạy

### Windows (khuyến nghị)
Chạy `START.cmd`. Script tự tạo môi trường ảo `.venv` nếu chưa có, chỉ chạy `pip install` khi `requirements.txt` đổi (băm lưu ở `.venv\.req-hash`; xoá file này để buộc cài lại), rồi khởi động server bằng Waitress trên cổng `5525`.

```bat
START.cmd
```

### Chạy thủ công
```bash
pip install -r requirements.txt
python app.py
```

Truy cập: `http://localhost:5525`

Không cần file cấu hình. Biến môi trường tùy chọn:

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `PORT` | `5525` | Cổng server (khi chạy `python app.py`) |
| `HOST` | `0.0.0.0` | Địa chỉ lắng nghe |
| `FLASK_DEBUG` | tắt | Bật chế độ debug (`1`/`true`) |
| `MAX_UPLOAD_MB` | `0` (không giới hạn) | Giới hạn dung lượng upload |
| `PLT_RAR_EXE` | tự dò | Đường dẫn `Rar.exe` để tạo file RAR (không dùng `WinRAR.exe`) |

### Lõi Rust mã hoá PNG
Xuất PNG luôn do lõi `plt-imgcore` (Rust) mã hoá. `requirements.txt` tự cài wheel dựng sẵn từ GitHub Release `imgcore-v0.3.0` (Windows x64, Linux x86_64). Thiếu lõi thì PNG bị từ chối (ẩn khỏi danh sách định dạng, yêu cầu trả lỗi 400), OCR chữ số KEW và Tách file in PDF báo lỗi yêu cầu chạy lại `START.cmd`; JPG/WebP/AVIF vẫn chạy bằng Pillow. Các biến `PLT_COMPRESS_RUST*` đã bị xoá. Xem `docs/huong-dan-rust-compress.md`.

## Cấu trúc dự án
- `app.py`: Flask entry point, đăng ký các blueprint dưới `/api/<module>`.
- `modules/`: Các module xử lý:
  - `kew/`: phân tích dữ liệu KEW, sắp xếp file đo hiện trường.
  - `report/`: sinh báo cáo Word và Excel MBA.
  - `ktnl/`: báo cáo kiểm toán năng lượng (DLNL, GP-TKNL).
  - `image/`, `pdf/`: các công cụ tương ứng.
  - `compress/`, `qr/`, `translate/`, `office/`: tiện ích văn phòng (`office/`: PDF → Scan).
- `rust/plt_imgcore/`: lõi Rust (PyO3/maturin): mã hoá PNG, OCR chữ số KEW, nhận diện trang màu PDF.
- `templates/`: Giao diện dashboard (`dashboard.html`) và các workspace con trong `templates/components/`.
- `static/`: CSS/JS phía client và tài liệu mẫu (`word-template/`, `excel-template/`, `ktnl-template/`).
- `docs/`: Hướng dẫn sử dụng chi tiết.
- `START.cmd`: Script khởi chạy trên Windows.

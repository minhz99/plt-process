# PLT Process

Hệ thống Web (Flask) tích hợp các công cụ hỗ trợ xử lý dữ liệu đo chất lượng điện (máy Kyoritsu KEW), tự động hóa báo cáo Word/Excel và một số tiện ích văn phòng.

## Tính năng chính

### Đo chất lượng điện & báo cáo
- **Phân tích KEW** (`/kew`): Xử lý dữ liệu điện năng từ máy đo Kyoritsu, sắp xếp ZIP dữ liệu hiện trường, phát hiện sự cố PQ, sinh báo cáo Word (chương 4, chương 5, bảng 6) và Excel MBA. Xem [docs/huong-dan-xu-ly-kew.md](docs/huong-dan-xu-ly-kew.md).
- **Kiểm toán năng lượng – KTNL** (`/ktnl`): Sinh các phần Word cho báo cáo kiểm toán năng lượng: Dữ liệu năng lượng (DLNL) và Giải pháp tiết kiệm năng lượng (GP-TKNL) từ file Excel. Xem [docs/huong-dan-ktnl.md](docs/huong-dan-ktnl.md).
- **Tự động hóa Excel** (`/excel`): Đọc dữ liệu thô, điền biểu mẫu Excel, đọc hóa đơn tiền điện, xuất báo cáo điện năng. Xem [docs/excel-readme.md](docs/excel-readme.md).
- **Trích xuất biểu đồ** (`/chart`): Trích xuất hàng loạt biểu đồ từ file Excel thành ảnh vector SVG (cần Windows có Microsoft Excel).
- **Chỉnh sửa ảnh** (`/img`): Thay đổi thông số trực tiếp trên ảnh `.BMP` của máy đo, xử lý hàng loạt, đóng dấu thời gian, sửa đảo chiều CT.

### Tiện ích văn phòng
- **OCR** (`/ocr`): Trích xuất văn bản từ ảnh, PDF hoặc ZIP. Hai engine: VietOCR (chính xác cho tiếng Việt) và RapidOCR (nhanh). Tải kết quả dạng TXT hoặc ZIP.
- **Video OCR** (`/video`): Trích xuất dữ liệu và văn bản từ video.
- **Tách file PDF** (`/pdf`): Phân loại tự động trang bìa, trang màu và trang trắng đen để tối ưu chi phí in.
- **Nén ảnh** (`/compress`): Nén và thu nhỏ hàng loạt ảnh JPG/PNG/WebP/TIFF/BMP/HEIC hoặc cả file ZIP; chỉnh chất lượng, kích thước tối đa, xóa metadata, tự xoay theo EXIF.
- **Tạo mã QR** (`/qr`): Tạo QR cho URL, văn bản, email, điện thoại, Wi-Fi, vCard, SMS; tùy chỉnh màu, gradient, logo, nhãn chữ; xuất PNG/SVG; tạo hàng loạt.
- **Dịch tài liệu Word** (`/translate`): Dịch file `.docx`/`.doc` giữ nguyên định dạng, dịch tự động qua Google/MyMemory (`deep-translator`) hoặc chỉnh tay trước khi áp dụng.
- **Chuyển đổi Office ↔ ZIP** (`/office`): Đóng gói Word/Excel/PowerPoint (cả định dạng mới và cũ 97-2003) thành ZIP và chuyển ngược lại. Định dạng cũ (`.doc`, `.xls`, `.ppt`) cần Windows có Microsoft Office.

## Yêu cầu
- Python 3.9+.
- Windows + Microsoft Office (pywin32) cho các chức năng trích xuất biểu đồ Excel và chuyển đổi định dạng Office cũ.
- Tesseract OCR cho Video OCR.
- OCR dùng `torch`/`vietocr`/`rapidocr`; lần chạy đầu sẽ tải model.

## Cài đặt & Khởi chạy

### Windows (khuyến nghị)
Tạo môi trường ảo `.venv` rồi chạy `START.cmd`. Script tự cài `requirements.txt` và khởi động server bằng Waitress trên cổng `5525`.

```bat
python -m venv .venv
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

## Cấu trúc dự án
- `app.py`: Flask entry point, đăng ký các blueprint dưới `/api/<module>`.
- `modules/`: Các module xử lý:
  - `kew/`: phân tích dữ liệu KEW, sắp xếp ZIP hiện trường.
  - `report/`: sinh báo cáo Word và Excel MBA.
  - `ktnl/`: báo cáo kiểm toán năng lượng (DLNL, GP-TKNL).
  - `excel/`, `image/`, `pdf/`, `video/`: các công cụ tương ứng.
  - `ocr/`, `compress/`, `qr/`, `translate/`, `office/`: tiện ích văn phòng.
- `templates/`: Giao diện dashboard (`dashboard.html`) và các workspace con trong `templates/components/`.
- `static/`: CSS/JS phía client và tài liệu mẫu (`word-template/`, `excel-template/`, `ktnl-template/`).
- `docs/`: Hướng dẫn sử dụng chi tiết.
- `START.cmd`: Script khởi chạy trên Windows.

# Hướng dẫn cài đặt và cấu hình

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

### Lõi Rust
Xuất ảnh PNG, OCR chữ số KEW và Tách file in PDF cần gói `plt-imgcore`. `requirements.txt` tự cài bản dựng sẵn (Windows x64, Linux x86_64). Thiếu gói này thì các chức năng trên báo lỗi yêu cầu chạy lại `START.cmd`, phần còn lại vẫn chạy. Xem [huong-dan-rust-compress.md](huong-dan-rust-compress.md).

## Tải file nén qua API
API trả ZIP, trừ khi yêu cầu có header `X-PLT-Archive: rar`. Khi phải trả ZIP thay, phản hồi có header `X-PLT-Archive-Fallback` = `missing` (không tìm thấy WinRAR) hoặc `error` (nén lỗi).

# Lõi Rust mã hoá PNG (`plt_imgcore` 0.3.0)

Xuất PNG của `modules/compress` luôn do lõi Rust (oxipng) mã hoá, không còn đường mã hoá PNG bằng Pillow. JPG/WebP/AVIF luôn dùng Pillow (Rust không nhanh hơn khi đo, nên crate đã bỏ các bộ mã hoá này).

## Hai đường PNG
- **Nhanh** (`convert_png`): Rust giải mã, xoay EXIF, resize Lanczos và mã hoá. Áp dụng khi nguồn là JPEG/PNG/WebP/BMP/TIFF, mode 1/L/LA/P/RGB/RGBA, một khung hình, không ICC và `strip_metadata=true`.
- **Pillow giải mã + `encode_png`**: các ca còn lại (HEIC/HEIF, nguồn AVIF/MPO/GIF, CMYK/16-bit/mode lạ, nhiều khung hình, có ICC, `strip_metadata=false`). Pillow giải mã/xoay/resize/đổi mode rồi đưa pixel thô sang Rust; khi giữ metadata thì chèn iCCP và eXIf. Đường nhanh lỗi cũng rơi về đường này (ghi log WARNING).

## Khi thiếu lõi
- PNG bị ẩn khỏi `GET /api/compress/formats`.
- Yêu cầu `format=png` trả 400: "Máy chủ thiếu gói plt-imgcore để xuất PNG, chạy lại START.cmd".
- Định dạng `original` với ảnh nguồn PNG báo lỗi cùng thông báo (ảnh đó tính `failed` trong `/process`).
- OCR chữ số KEW (sắp xếp ZIP hiện trường, sửa ảnh ngược CT, sửa DOCX KEW) báo lỗi `OCR_UNAVAILABLE_MSG` ("... plt-imgcore 0.3.0 ... chạy lại START.cmd").
- Tách file in PDF trả 503 với `PDF_COLOR_UNAVAILABLE_MSG`. Không có bản Python dự phòng cho OCR và nhận diện trang màu.
- JPG/WebP/AVIF vẫn chạy. Lõi bản cũ (thiếu `encode_png`, `scan_digits` hoặc `page_has_color`) được coi như thiếu lõi.

Các biến `PLT_COMPRESS_RUST`, `PLT_COMPRESS_RUST_FORMATS`, `PLT_COMPRESS_RUST_MIN_PIXELS` đã bị xoá, không còn tác dụng.

## Cài đặt
- `requirements.txt` tự cài wheel dựng sẵn từ GitHub Release `imgcore-v0.3.0` (Windows x64, Linux x86_64). `START.cmd` kiểm tra `import plt_imgcore` cùng ba hàm `encode_png`, `scan_digits`, `page_has_color` mỗi lần khởi động (kể cả khi bỏ qua pip) và cảnh báo nếu thiếu (server vẫn khởi động).
- Nền tảng khác: cài Rust toolchain rồi `pip install maturin && pip install ./rust/plt_imgcore`.

Kiểm tra: `python -c "import plt_imgcore; print(plt_imgcore.version())"` (phải là 0.3.0). `modules.compress.rust_backend.status()["import_error"]` cho biết lý do không import được.

## Phát hành
Workflow `.github/workflows/build-imgcore-wheels.yml` dựng wheel Windows x64 + manylinux x86_64 (`--locked`) và đăng lên Release `imgcore-v0.3.0` (chạy khi push `main` đổi `rust/**` hoặc `workflow_dispatch`). Nếu Release đó đã có wheel thì job `release` bỏ qua bước đăng, không ghi đè wheel đã phát hành; muốn đăng wheel mới thì đổi version crate. Đổi version crate = đổi `IMGCORE_TAG` trong workflow và version/URL wheel trong `requirements.txt`, `requirements-dev.txt`, `README.md`, `docs/huong-dan-rust-compress.md`, `START.cmd`.

## Đo
`python scripts/bench_compress.py --repeat 3` (thêm `--images DIR`, `--max-width`, `--max-height`): so Pillow thuần (chỉ nằm trong script) với Rust cho PNG.

## Test
- Python: `python -m pytest`
- Rust thuần: `cd rust/plt_imgcore && cargo test --no-default-features`
- Build lỗi do phiên bản crate: giữ `Cargo.lock`, chạy `cargo build --release --locked`.

## OCR chữ số KEW (từ 0.3.0)
`modules/image/ocr_kew.py` quét chữ số bằng `plt_imgcore.scan_digits` (mã ở `rust/plt_imgcore/src/ocr.rs`). Chỉ chạy qua Rust; kết quả được khoá bằng golden lấy từ bản Python cũ trong `tests/test_ocr_rust.py`. Thiếu lõi hoặc lõi cũ hơn 0.3.0 thì báo lỗi, không có bản dự phòng. Trước khi quét, Python tách dấu chấm thập phân trên ô rồi gọi Rust quét từng phần (golden không đổi).

## Nhận diện trang màu PDF (từ 0.3.0)
`modules/pdf/pdf_api.py` (Tách file in) đếm pixel màu bằng `plt_imgcore.page_has_color` (`rust/plt_imgcore/src/color.rs`). Chỉ chạy qua Rust; kết quả được khoá bằng golden lấy từ bản Python cũ trong `tests/test_pdf_color_rust.py`. Thiếu lõi thì báo lỗi, không có bản dự phòng. Dựng trang vẫn do PDFium, chạy tuần tự vì PDFium không an toàn đa luồng.

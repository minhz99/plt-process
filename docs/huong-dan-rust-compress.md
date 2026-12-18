# Lõi Rust mã hoá PNG (`plt_imgcore` 0.2.0)

Xuất PNG của `modules/compress` luôn do lõi Rust (oxipng) mã hoá, không còn đường mã hoá PNG bằng Pillow. JPG/WebP/AVIF luôn dùng Pillow (Rust không nhanh hơn khi đo, nên crate đã bỏ các bộ mã hoá này).

## Hai đường PNG
- **Nhanh** (`convert_png`): Rust giải mã, xoay EXIF, resize Lanczos và mã hoá. Áp dụng khi nguồn là JPEG/PNG/WebP/BMP/TIFF, mode 1/L/LA/P/RGB/RGBA, một khung hình, không ICC và `strip_metadata=true`.
- **Pillow giải mã + `encode_png`**: các ca còn lại (HEIC/HEIF, nguồn AVIF/MPO/GIF, CMYK/16-bit/mode lạ, nhiều khung hình, có ICC, `strip_metadata=false`). Pillow giải mã/xoay/resize/đổi mode rồi đưa pixel thô sang Rust; khi giữ metadata thì chèn iCCP và eXIf. Đường nhanh lỗi cũng rơi về đường này (ghi log WARNING).

## Khi thiếu lõi
- PNG bị ẩn khỏi `GET /api/compress/formats`.
- Yêu cầu `format=png` trả 400: "Máy chủ thiếu gói plt-imgcore để xuất PNG, chạy lại START.cmd".
- Định dạng `original` với ảnh nguồn PNG báo lỗi cùng thông báo (ảnh đó tính `failed` trong `/process`).
- JPG/WebP/AVIF vẫn chạy. Lõi bản cũ (0.1.x, thiếu `encode_png`) được coi như thiếu lõi.

Các biến `PLT_COMPRESS_RUST`, `PLT_COMPRESS_RUST_FORMATS`, `PLT_COMPRESS_RUST_MIN_PIXELS` đã bị xoá, không còn tác dụng.

## Cài đặt
- `requirements.txt` tự cài wheel dựng sẵn từ GitHub Release `imgcore-v0.2.0` (Windows x64, Linux x86_64). `START.cmd` kiểm tra `import plt_imgcore` và cảnh báo nếu thiếu (server vẫn khởi động).
- Nền tảng khác: cài Rust toolchain rồi `pip install maturin && pip install ./rust/plt_imgcore`.

Kiểm tra: `python -c "import plt_imgcore; print(plt_imgcore.version())"` (phải là 0.2.0). `modules.compress.rust_backend.status()["import_error"]` cho biết lý do không import được.

## Phát hành
Workflow `.github/workflows/build-imgcore-wheels.yml` dựng wheel Windows x64 + manylinux x86_64 (`--locked`) và đăng lên Release `imgcore-v0.2.0` (chạy khi push `main` đổi `rust/**` hoặc `workflow_dispatch`). Đổi version crate = đổi `IMGCORE_TAG` trong workflow và URL trong `requirements.txt`, `requirements-dev.txt`.

## Đo
`python scripts/bench_compress.py --repeat 3` (thêm `--images DIR`, `--max-width`, `--max-height`): so Pillow thuần (chỉ nằm trong script) với Rust cho PNG.

## Test
- Python: `python -m pytest`
- Rust thuần: `cd rust/plt_imgcore && cargo test --no-default-features`
- Build lỗi do phiên bản crate: giữ `Cargo.lock`, chạy `cargo build --release --locked`.

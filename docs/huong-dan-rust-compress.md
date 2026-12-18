# Lõi Rust nén ảnh (`plt_imgcore`)

Tùy chọn. Không cài thì `modules/compress` dùng Pillow như cũ. Có cài thì giải mã, xoay EXIF, resize Lanczos, ghép nền trắng và mã hoá JPG/PNG/WebP/AVIF chạy bằng Rust (nhả GIL). Mọi trường hợp lõi không hỗ trợ hoặc lỗi đều tự rơi về Pillow.

## Build

**Linux** (trong venv, cần Rust toolchain qua rustup):
```
pip install maturin
pip install ./rust/plt_imgcore
# hoặc
maturin develop --release -m rust/plt_imgcore/Cargo.toml
```

**Windows**: cài rustup cùng MSVC Build Tools; trong `.venv` chạy `pip install .\rust\plt_imgcore`.
Hoặc build wheel ở máy khác bằng `maturin build --release -m rust/plt_imgcore/Cargo.toml` (wheel abi3 nằm ở `rust/plt_imgcore/target/wheels/*.whl`, dùng cho Python 3.9 trở lên) rồi `pip install <wheel>` trên máy không có Rust.

Kiểm tra: `python -c "import plt_imgcore; print(plt_imgcore.version())"`

> Cảnh báo: bản debug (thiếu `--release`) rất chậm, nhất là AVIF.

## Biến môi trường
| Biến | Ý nghĩa |
|---|---|
| `PLT_COMPRESS_RUST` | `0`/`false`/`no`/`off` (không phân biệt hoa thường) = tắt Rust. Không đặt = bật. |
| `PLT_COMPRESS_RUST_FORMATS` | Mặc định `png`: Rust chỉ xử lý đích PNG (nhanh ~2x, nhỏ hơn hoặc bằng). Danh sách cách nhau dấu phẩy trong `jpg,png,webp,avif`; `jpeg` = `jpg`; rỗng/không hợp lệ = `png`. **Cảnh báo:** AVIF qua Rust chậm ~9x và thang `quality` khác Pillow (file nhỏ hơn hẳn, chất lượng không tương đương); JPG chậm hơn Pillow; WebP ngang nhau. Chỉ bật khi đã tự đo. |
| `PLT_COMPRESS_RUST_MIN_PIXELS` | Mặc định 4096. Ảnh có w*h nhỏ hơn thì đi Pillow. Không hợp lệ = 4096, âm = 0. |

## Khi nào đi Pillow
| Trường hợp | Lý do |
|---|---|
| HEIC/HEIF, nguồn AVIF, GIF, MPO | Rust không giải mã |
| Mode CMYK, I;16, I, F, YCbCr... | Rust chỉ nhận 1, L, LA, P, RGB, RGBA |
| Ảnh nhiều khung hình (TIFF nhiều trang) | Chỉ Pillow xử lý |
| Ảnh có ICC profile | Giữ nguyên hành vi Pillow |
| `strip_metadata=false` | Cần giữ EXIF/ICC |
| Đích AVIF mà lõi build không có AVIF | |
| Đích không thuộc `PLT_COMPRESS_RUST_FORMATS` (mặc định chỉ `png`) | Rust không có lợi cho các đích còn lại |
| w*h < `PLT_COMPRESS_RUST_MIN_PIXELS` | Ảnh tí hon, FFI không đáng |
| Rust ném lỗi/panic | Tự thử lại bằng Pillow, ghi log WARNING |

## Đo
`python scripts/bench_compress.py --repeat 3` (thêm `--images DIR`, `--formats jpg,png`, `--quality`, `--max-width`, `--max-height`).

## Test
- Có Rust: `python -m pytest`
- Tắt Rust: `PLT_COMPRESS_RUST=0 python -m pytest tests/test_compress_api.py`
- Rust thuần: `cd rust/plt_imgcore && cargo test --no-default-features --features avif`

## Sự cố
- `status()["import_error"]` (từ `modules.compress.rust_backend.status()`) cho biết vì sao không import được.
- Windows báo thiếu DLL: cài lại Visual C++ Redistributable.
- Build lỗi do phiên bản crate: giữ `Cargo.lock`, chạy `cargo build --release --locked`.

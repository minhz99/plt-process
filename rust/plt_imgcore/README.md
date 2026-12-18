# plt_imgcore 0.2.0

Lõi Rust (PyO3) mã hoá PNG cho plt-process (oxipng, giữ RGB/RGBA). Bắt buộc để xuất PNG; JPG/WebP/AVIF vẫn do Pillow.

API Python:
- `convert_png(data, max_width, max_height, auto_orient)` -> `(bytes, w, h, resized, had_exif)`: giải mã, xoay EXIF, resize Lanczos, mã hoá PNG.
- `encode_png(raw, width, height, channels, icc=None, exif=None)` -> `bytes`: mã hoá pixel thô RGB (3) / RGBA (4), có thể kèm iCCP/eXIf.
- `thumbnail_size(w, h, max_w, max_h)`: bản port `Image.thumbnail` của Pillow.
- `version()`.

Cài: `requirements.txt` tự cài wheel từ GitHub Release `imgcore-v0.2.0`. Build từ nguồn: `pip install maturin && pip install ./rust/plt_imgcore`. Test Rust: `cargo test --no-default-features`.

Chi tiết: `docs/huong-dan-rust-compress.md`.

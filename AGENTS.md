# plt-process

Flask app (cổng 5525) xử lý dữ liệu đo chất lượng điện (máy Kyoritsu KEW) và sinh báo cáo Word/Excel. Chạy chủ yếu trên Windows (`START.cmd`, Waitress, pywin32).

## Hệ thống agent 4 cấp
Việc thay đổi code theo dây chuyền bốn chặng. Cấu hình các agent Codex nằm trong `.codex/agents/`. Quy trình `/noi-ca <yêu cầu>` được mô tả trong `.claude/commands/noi-ca.md`.

1. **planner** (opus) — thiết kế, ghi `.bangiao/ke-hoach.md`; không sửa code.
2. **coder** (sonnet) — làm đúng kế hoạch, chỉ sửa file trong "Phạm vi file", ghi `.bangiao/thay-doi.md`.
3. **tester** (sonnet) — chỉ viết/sửa test, chạy toàn bộ pytest, ghi `.bangiao/ket-qua-test.md`. Rớt = dừng.
4. **reviewer** (opus) — chỉ đọc, trả CHỐT / CẦN SỬA / CHẶN vào `.bangiao/danh-gia.md`.

Bàn giao giữa các chặng chỉ qua `.bangiao/` . Chi tiết: `docs/huong-dan-agent.md`.

## Quy ước dự án
- Code nằm trong `modules/<tên>/`; `modules/report/gen_word.py` là lõi sinh báo cáo Word.
- Test: `python -m pytest` ở gốc repo (cần `pip install -r requirements-dev.txt`). Không cập nhật snapshot (`UPDATE_GOLDEN=1`) nếu kế hoạch không yêu cầu.
- GP TKNL: thêm tên công trình mới vào `SITE_NAMES` trong `modules/ktnl/localize.py`.
- Rust `rust/plt_imgcore` là đường duy nhất, không còn bản Python dự phòng: OCR chữ số KEW `src/ocr.rs` (gọi từ `modules/image/ocr_kew.py`, golden ở `tests/test_ocr_rust.py`); nhận diện trang màu PDF `src/color.rs` (gọi từ `modules/pdf/pdf_api.py`, golden ở `tests/test_pdf_color_rust.py`). Thiếu lõi hoặc lõi cũ hơn 0.3.0 thì ném `ImgcoreMissingError` (`modules/compress/rust_backend.py`) với thông báo "chạy lại START.cmd", không chạy thay bằng cách khác. Đổi thuật toán thì cập nhật golden có chủ đích và ghi rõ trong kế hoạch.
- Đổi version crate (`rust/plt_imgcore/Cargo.toml`) = đổi `IMGCORE_TAG` trong `.github/workflows/build-imgcore-wheels.yml` và version/URL wheel trong `requirements.txt`, `requirements-dev.txt`, `docs/huong-dan-rust-compress.md`, `START.cmd`.
- RAR: mọi công cụ nhận ZIP đều nhận thêm RAR qua `modules/archive.py` (đổi sang ZIP rồi đi tiếp đường ZIP, nhận theo chữ ký file). Cần `unrar2-cffi` (Python 3.10+, x86_64); thiếu thì chỉ RAR báo lỗi, ZIP vẫn chạy. Không nhận RAR chia phần hoặc có mật khẩu. Tạo RAR tải về ở `zip_to_rar` (`modules/archive.py`, cần Rar.exe của WinRAR) + `modules/rar_response.py`: endpoint mới chỉ cần trả ZIP, JS gửi `PltArchive.headers()`.
- CI `.github/workflows/tests.yml` chạy pytest (Ubuntu + Windows, Python 3.12) và `cargo test --no-default-features` mỗi push/pull request; test cần MS Office tự skip khi máy không có Office.
- Python tối thiểu 3.9: file dùng `X | Y` trong annotation phải có `from __future__ import annotations` (`tests/test_py39_annotations.py`).
- Báo cáo KTNL: gói `modules/baocao_ktnl` (lõi, dòng lệnh, API `api.py`; giao diện `static/js/baocao_ktnl*.js`). Dự án nằm dưới gốc đổi được bằng `PLT_BAOCAO_KTNL_DIR`. Thêm trường vào `ho_so` thì thêm nhãn vào `bieu_mau.py`. So định mức SEC theo ngành: số liệu ở `static/ktnl-template/dinh_muc_sec.json` (chỉ thêm số đã kiểm với văn bản), tính ở `dinh_muc.py`.
- Trả lời người dùng bằng tiếng Việt, ngắn gọn.

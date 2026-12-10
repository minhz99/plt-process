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
- Sankey có hai bản: macro `excel-macros/modSankey.bas` và `modules/ktnl/sankey.py`. Sửa bố cục/màu thì sửa cả hai, giữ hằng số `SK_*` khớp nhau.
- GP TKNL: thêm tên công trình mới vào `SITE_NAMES` trong `modules/ktnl/localize.py`.
- Trả lời người dùng bằng tiếng Việt, ngắn gọn.

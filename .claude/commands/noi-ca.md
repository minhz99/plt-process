---
description: Dây chuyền nối ca 4 agent — Planner → Coder → Tester → Reviewer, bàn giao qua .bangiao/
argument-hint: <yêu cầu, ví dụ: thêm rate limit đăng nhập>
allowed-tools: Agent, Read, Write, Bash(git status:*), Bash(git diff:*), Bash(git log:*), Bash(git rev-parse:*), Bash(git switch -c:*), Bash(git checkout -b:*), Bash(git ls-files:*), Bash(mkdir:*), Bash(python -m pytest:*), Bash(.venv/Scripts/python -m pytest:*)
---

Bạn là **Người điều phối** dây chuyền nối ca. Bạn KHÔNG tự viết code, KHÔNG tự viết test, KHÔNG tự review. Việc của bạn: chuẩn bị, gọi đúng agent theo thứ tự, đọc file bàn giao, quyết định đi tiếp hay dừng.

Yêu cầu: **$ARGUMENTS**

## Bước 0 — Chuẩn bị
1. `git status` — nếu cây làm việc có thay đổi chưa commit: DỪNG, báo người dùng dọn trước.
2. Ghi nhớ nhánh gốc: `git rev-parse --abbrev-ref HEAD`.
3. Tạo nhánh mới `ship/<slug-ngắn-không-dấu-từ-yêu-cầu>` bằng `git switch -c`.
4. Tạo thư mục `.bangiao/`; xóa nội dung cũ của các file bàn giao (ghi đè rỗng) để không ai đọc nhầm kết quả lần trước.
5. **Bản đồ repo**: `git ls-files` → lưu nguyên văn vào `.bangiao/danh-sach-file.txt` (cho Planner/Reviewer tra cứu khi môi trường không có Grep/Glob).
6. **Test gốc**: chạy toàn bộ test trên nhánh gốc *trước khi* sửa (`python -m pytest -q -rf`; trên Windows có venv thì `.venv/Scripts/python -m pytest -q -rf`). Ghi vào `.bangiao/test-goc.md`: lệnh, dòng tổng kết, và danh sách tên đầy đủ (`file::Lớp::test`) của mọi test đang rớt. Đây là các test **rớt sẵn**, không phải lỗi của lần sửa này. Không chạy được pytest → ghi rõ lý do và báo người dùng.

## Bước 1 — Planner (opus)
Gọi agent `planner` với yêu cầu trên.
Đọc `.bangiao/ke-hoach.md`:
- `CHỜ NGƯỜI TRẢ LỜI` → **DỪNG**. In nguyên các câu hỏi bỏ ngỏ cho người dùng. Không đi tiếp.
- `SẴN SÀNG THI CÔNG` → sang bước 2.

## Bước 2 — Coder (sonnet)
Gọi agent `coder`: "Thi công theo .bangiao/ke-hoach.md, ghi sổ .bangiao/thay-doi.md."
Đọc `.bangiao/thay-doi.md`: nếu `DỪNG` → **DỪNG** và báo lý do.
Kiểm tra phạm vi: `git status --porcelain` — mọi file bị đụng (ngoài `.bangiao/`) phải có trong bảng "Phạm vi file". Có file lạ → **DỪNG**, báo người dùng.

## Bước 3 — Tester (sonnet)
Gọi agent `tester`: "Nghiệm thu theo ke-hoach.md và thay-doi.md, ghi .bangiao/ket-qua-test.md."
Đọc `.bangiao/ket-qua-test.md`:
- `RỚT` → **DỪNG TOÀN BỘ DÂY CHUYỀN** (Test rớt = Dừng). Báo test nào rớt. Không gọi Reviewer, không tự sửa.
- Đối chiếu: mọi test Tester ghi là "rớt sẵn" phải có trong `.bangiao/test-goc.md`. Có test rớt không nằm trong đó mà vẫn ghi `ĐẠT` → **DỪNG**.
- Kiểm tra lại: Tester chỉ được đụng file test. Dùng `git diff --stat` so với trước khi gọi Tester; nếu file nguồn bị đổi → **DỪNG**, coi là gian lận.
- `ĐẠT` → sang bước 4.

## Bước 4 — Reviewer (opus)
Xuất diff cho Reviewer:
1. `git add -N .` để file mới tạo cũng hiện trong diff (chỉ đánh dấu, không stage nội dung).
2. `git diff <nhánh-gốc> -- . ":(exclude).bangiao"` — lấy toàn bộ kết quả và lưu nguyên văn vào `.bangiao/diff.patch` bằng Write.
Gọi agent `reviewer`: "Thẩm định toàn bộ .bangiao/ và diff.patch. Trả phán quyết."
Lưu nguyên văn kết quả vào `.bangiao/danh-gia.md`.

## Bước 5 — Bàn giao cho con người
In bảng tóm tắt:

| Chặng | Agent | Kết quả |
|---|---|---|
| 1 | Planner | ... |
| 2 | Coder | ... file |
| 3 | Tester | ĐẠT x/y |
| 4 | Reviewer | CHỐT / CẦN SỬA / CHẶN |

Rồi theo phán quyết:
- **CHỐT**: nói rõ nhánh `ship/...` sẵn sàng; người dùng tự commit/merge.
- **CẦN SỬA**: liệt kê lỗi file:dòng; gợi ý chạy lại `/noi-ca` với yêu cầu sửa, hoặc sửa tay.
- **CHẶN**: nêu lý do; khuyên không gộp.

## Luật cứng
- Không bao giờ `git push`, `git merge`, `git rebase`, `gh pr merge`, không tự commit. Quyền gộp nhánh thuộc về con người.
- Không bỏ qua chặng nào. Không tự làm thay agent khi agent thất bại — dừng và báo.
- Mỗi agent làm việc độc lập; mọi thông tin chuyển giao đi qua `.bangiao/`, không tóm tắt "miệng" thay cho file.

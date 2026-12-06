# Hướng dẫn biểu đồ Sankey

Có hai cách vẽ Sankey (dòng năng lượng), cùng bố cục, bảng màu và cách định dạng số:

| Cách | Dùng khi | Kết quả |
| --- | --- | --- |
| App (tab **Kiểm toán năng lượng**, mục 6) | Cần ảnh để chèn báo cáo Word | Ảnh PNG 220 dpi |
| Macro `excel-macros/modSankey.bas` | Cần hình Shape chỉnh tay trong Excel | Nhóm Shape trên sheet |

## 1. Vẽ trong app

1. Bấm **Tải file mẫu** để lấy `Mau Sankey.xlsx`.
2. Điền bảng 3 cột **Nguồn | Đích | Giá trị**, mỗi dòng một luồng. Ô B1 (sau chữ
   `Tiêu đề` ở A1) là tiêu đề hình, có thể để trống.
3. Chọn file, bấm **Vẽ Sankey**: ảnh hiện ngay dưới và tự tải về.

Quy tắc:
- Cột được tự xếp theo chuỗi nguồn → đích; nút cuối luôn ở cột cuối.
- Luồng chỉ được nối hai cột liền nhau. Nếu `A → C` nhảy qua cột của `B`, thêm nút
  trung gian (ví dụ `A → A (trực tiếp) → C`).
- Giá trị âm bị từ chối; giá trị 0 hoặc trống bị bỏ qua. Nhiều dòng trùng cặp nguồn/đích được cộng dồn.

API: `POST /api/ktnl/sankey` (form `file`, tuỳ chọn `title`, `legend=0/1`) trả PNG;
`GET /api/ktnl/sankey-template` trả file mẫu. Trong code Python:

```python
from modules.ktnl import sankey
stages, matrices = sankey.from_edges([("Điện", "Sản xuất", 500), ("Điện", "Chiếu sáng", 20)])
png = sankey.draw_sankey(outdir, "sankey", stages, matrices, title="...")
```

## 2. Macro Excel

1. Trong Excel: **Alt + F11** → **File → Import File…** → chọn `excel-macros/modSankey.bas`.
2. Lưu workbook dạng `.xlsm`.
3. Bố trí trên cùng một sheet: mỗi cột Sankey là một vùng nhãn (một hàng hoặc một cột);
   mỗi cặp cột liền nhau có một ma trận luồng `n1 x n2` (hàng = nguồn, cột = đích, cho phép chuyển vị).
4. Chạy macro `RunSankey`: chọn nhãn cột 1, rồi lặp lại "nhãn cột k → ma trận từ cột k-1 sang k".
   Bấm **Cancel** ở bước chọn nhãn để kết thúc và vẽ (cần ít nhất 2 cột).
   Bấm **Cancel** ngay bước đầu để chỉ cập nhật các Sankey đã vẽ theo số liệu mới.

Khi sửa bố cục hoặc màu, giữ hai bản (`modSankey.bas` và `modules/ktnl/sankey.py`) đồng bộ:
hằng số đầu file Python trùng tên với hằng số `SK_*` của macro.

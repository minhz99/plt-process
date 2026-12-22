# Tài nguyên vẽ đồ thị KEW (a.png)

`frame.png` (nền cửa sổ trend 1920x865), `glyphs.png` + `glyphs.json` (ô chữ cao 18 px, mỗi mục là `[pha x, x trong atlas, bề rộng]`) được cắt từ ảnh chụp phần mềm KEW trên Windows, đã xoá số liệu.
`modules/report/overview_chart.py` nạp ba file này mỗi lần vẽ; thiếu hoặc hỏng thì dùng ảnh TEMPLATE kèm cảnh báo.
Không sửa bằng trình nén/chỉnh ảnh: ảnh sinh ra ghép từng điểm ảnh lên các file này.

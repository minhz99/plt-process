# PLT Process

Bộ công cụ chạy trên trình duyệt, phục vụ công việc kiểm toán năng lượng: từ file đo của máy Kyoritsu KEW và file Excel số liệu, tạo ra các phần báo cáo Word và Excel. Đi kèm là các tiện ích PDF, ảnh, mã QR và dịch Word.

| Công cụ | Đưa vào | Nhận về |
|---|---|---|
| [Xử lý KEW](#xử-lý-kew) | File đo KEW 6315 (RAR/ZIP) | Chương 4, Chương 5, Bảng 6.3 (Word), Excel MBA, file đo đã xử lý |
| [Sửa ảnh KEW](#sửa-ảnh-kew) | Ảnh màn hình `.BMP` hoặc báo cáo `.docx` | Ảnh, báo cáo đã sửa số liệu và thời gian |
| [Dữ liệu năng lượng](#dữ-liệu-năng-lượng) | Excel số liệu năng lượng | Phần Word và Excel tính toán |
| [Giải pháp TKNL](#giải-pháp-tknl) | Giải pháp chọn từ thư viện, số liệu khảo sát | Phần Word và Excel tính toán |
| [Báo cáo KTNL](#báo-cáo-ktnl) | Tài liệu, ảnh, file đo của một cơ sở | Báo cáo kiểm toán năng lượng 7 chương (Word) |
| [Xử lý PDF](#xử-lý-pdf) | PDF | File tách để in, hoặc bản scan |
| [Xử lý ảnh](#xử-lý-ảnh) | Ảnh, hoặc file RAR/ZIP chứa ảnh | Ảnh đã nén hoặc đổi định dạng |
| [Tạo mã QR](#tạo-mã-qr) | Nội dung cần mã hoá | PNG, SVG |
| [Dịch thuật Word](#dịch-thuật-word) | `.docx`, `.docm`, `.doc` | File Word đã dịch, giữ định dạng |

## Báo cáo

### Xử lý KEW

Nạp file đo một lần, chọn báo cáo cần tạo rồi tải từng file hoặc tải tất cả.

- Tự nhận file đo thô (Excel hiện trường, thư mục `Sxxxx`, ảnh gốc) hay file đã sắp xếp theo từng thiết bị.
- Xếp ảnh và dữ liệu về đúng thiết bị, đọc số liệu từ ảnh màn hình máy đo để điền vào Excel.
- Vẽ đồ thị dòng điện 3 pha và ước lượng đặc tính dòng điện từ dữ liệu đo.
- Viết nhận xét chất lượng điện cho từng thiết bị: điện áp, mất cân bằng pha, cosφ, sóng hài, mức mang tải.
- Sửa **Bảng thiết bị** ngay trên trang (tên, loại, công suất, số liệu, thứ tự; dán được từ Excel) rồi cập nhật báo cáo mà không cần nạp lại file.

Chi tiết: [Hướng dẫn xử lý KEW](docs/huong-dan-xu-ly-kew.md).

### Sửa ảnh KEW

- Thay số liệu trên ảnh màn hình KEW 6315: điện áp, dòng điện, công suất, hệ số công suất, góc pha, sóng hài; có thể tự tính các ô để trống.
- Đặt thời gian cho loạt ảnh, có độ trễ giữa các ảnh, hoặc xoá thời gian.
- Sửa toàn bộ ảnh KEW nằm trong một file Word: sửa dấu âm do đấu ngược CT, cắt ngày tháng trên ảnh trend, dời, đặt cố định hoặc xoá thời gian.

### Dữ liệu năng lượng

Tạo phần Dữ liệu năng lượng của báo cáo kiểm toán từ file Excel; có file mẫu để tải.

- Trình bày nguyên liệu, sản phẩm, giá năng lượng, tiêu thụ từng dạng năng lượng, quy đổi TOE, nước, chi phí và mức sử dụng năng lượng, kèm bảng, biểu đồ và nhận xét.
- Dựng đường cơ sở từ sản lượng và năng lượng tiêu thụ.
- Kiểm tra dữ liệu trước khi tạo báo cáo và cảnh báo chỗ thiếu hoặc lệch.

### Giải pháp TKNL

Tạo phần Giải pháp tiết kiệm năng lượng theo các bước: chọn giải pháp, tải Excel nhập số liệu, nạp lại, xuất Word.

- Thư viện 88 giải pháp có bảng tính, chia 9 nhóm: khí nén, bơm, quạt và máy thổi khí, nhiệt, lạnh và điều hòa, chiếu sáng, điện, năng lượng mặt trời, giải pháp khác.
- Giải pháp quản lý nội vi luôn có sẵn ở đầu danh sách.
- Tính điện tiết kiệm, TOE, CO₂, vốn đầu tư, NPV, IRR, B/C và thời gian hoàn vốn.
- Điền sẵn mô tả hiện trạng và đề xuất từ thư viện; phần chưa duyệt được tô vàng trong Word để rà soát.

### Báo cáo KTNL

Làm trọn một báo cáo kiểm toán trên trang web, 4 bước: bỏ tài liệu vào, kiểm tra hồ sơ, chọn giải pháp, tải Word. Có đối chiếu nội dung theo Thông tư 64/2026.

Chi tiết: [Hướng dẫn báo cáo KTNL](docs/huong-dan-bao-cao-ktnl.md).

### Xem, sửa và duyệt nội dung

Dữ liệu năng lượng và Giải pháp TKNL đều cho xem, sửa và đánh dấu đã duyệt từng đoạn trước khi xuất Word, có cảnh báo khi đoạn văn chứa số không có trong dữ liệu. File Excel tính toán đi kèm giữ nguyên công thức để kiểm tra lại.

Có thể nhờ AI viết lại từng đoạn. Tính năng này tắt mặc định và cần khoá API của Google Gemini, OpenAI hoặc dịch vụ tương thích. Khi bấm nhờ AI, nội dung và số liệu của đoạn đó được gửi tới dịch vụ đã chọn.

Chi tiết: [Hướng dẫn kiểm toán năng lượng](docs/huong-dan-ktnl.md).

## Tiện ích

### Xử lý PDF

- **Tách file in**: tự nhận trang màu và trang đen trắng, tách thành tệp bìa, tệp màu và tệp không màu để giảm chi phí in. Hỗ trợ in 1 mặt, 2 mặt và chỉ định trang ngoại lệ.
- **PDF → Scan**: chuyển PDF thành bản chỉ còn ảnh, không sao chép được chữ; chỉnh được độ phân giải, chất lượng và ảnh xám.

Cả hai đều xử lý được nhiều file một lượt.

### Xử lý ảnh

- **Nén ảnh**: giảm dung lượng ảnh JPG, PNG, WebP, AVIF, HEIC, TIFF, BMP.
- **Chuyển đổi ảnh**: đổi sang JPG, PNG, WebP hoặc AVIF (nếu máy chủ hỗ trợ).

Cả hai đều chỉnh được chất lượng và kích thước tối đa, xoá thông tin EXIF, tự xoay đúng chiều và xử lý hàng loạt.

### Tạo mã QR

- Nội dung: URL, văn bản, email, điện thoại, WiFi, danh bạ, SMS.
- Tuỳ chỉnh màu, gradient, nền trong suốt, logo, nhãn chữ và mức sửa lỗi.
- Tạo hàng loạt từ danh sách, mỗi dòng một mã.

### Dịch thuật Word

- Dịch ngay trong file gốc, giữ font chữ, định dạng, bảng và hình ảnh. Hỗ trợ 13 ngôn ngữ, gồm Việt, Anh, Trung, Nhật, Hàn.
- Dịch tự động toàn bộ, hoặc biên tập song ngữ từng câu; xuất và nhập bản dịch bằng CSV.
- Cần Internet: nội dung được gửi tới Google (hoặc MyMemory) để dịch. Chữ trong ảnh, biểu đồ và SmartArt không được dịch.

## File nén

Các công cụ nhận file nén đều đọc được RAR và ZIP, trừ RAR chia nhiều phần hoặc có mật khẩu. File nén tải về mặc định là RAR, chọn được ZIP ngay cạnh nút tải. Nếu máy chủ không tạo được RAR thì tự trả ZIP và báo trên trang.

Xem [Hướng dẫn cài đặt và cấu hình](docs/huong-dan-cai-dat.md).

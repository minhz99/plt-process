# Hướng dẫn và cấu trúc phần Xử lý KEW

Tài liệu này tổng hợp theo code hiện tại của dự án `plt-process`, tập trung vào mục **Xử lý KEW** trên giao diện.

## 1. Cấu trúc chức năng trong code

### Giao diện

Một cửa sổ duy nhất (`templates/components/workspaces/kew.html`, `static/js/kew_tool.js`):

1. Chọn hoặc kéo thả một file đo nén RAR hoặc ZIP.
2. Kiểm tra **Tên dự án** (mặc định lấy từ tên file nén) và các báo cáo cần tạo: Chương 4, Chương 5, Excel MBA, Bảng 6.3.
3. Bấm **Xử lý và tạo báo cáo**. Xong, bấm **Tải tất cả** để tải lần lượt từng file, hoặc bỏ tích file không cần rồi bấm **Tải N file đã chọn**; mỗi dòng cũng có nút **Tải** riêng. Tải từ 2 file, trình duyệt có thể hỏi quyền tải nhiều file, hãy chọn cho phép. Cảnh báo nằm trong khung gập trên trang.
4. Sửa **Bảng thiết bị** ngay trên trang (tên, loại, Pđm, số liệu, đặc tính dòng điện, thứ tự; dán được nhiều ô từ Excel), rồi bấm **Cập nhật báo cáo**. Ảnh không bị đọc lại. Trong báo cáo, MBA luôn đứng trước.

Kết quả và bảng được giữ trên máy chủ đến khi không dùng 4 giờ. Tải lại trang trong cùng thẻ trình duyệt vẫn thấy kết quả.

### API Flask

- `POST /api/kew/process` (multipart, nhận RAR và ZIP): `zip` (hoặc `file`); `project_name` tùy chọn; `reports` là các khóa `chapter4,chapter5,excel_mba,table6` ngăn bằng dấu phẩy (không gửi = tất cả, gửi rỗng = chỉ file đo đã xử lý). Trả `{"task_id", "project_name"}`.
- `GET /api/kew/task-status/<task_id>`: `status`, `progress`, `step`, `warnings`, `errors`; task của `/process` có thêm `input` (loại file đo, số thiết bị) và `files` (từng file với `status` = `ok`/`skipped`/`failed`).
- `GET /api/kew/devices/<task_id>`: bảng thiết bị (`revision`, `devices`, `type_groups`, `current_chars`).
- `POST /api/kew/rebuild/<task_id>` (JSON): `{"revision", "devices": [...theo thứ tự mới], "reports"}`; ghi bảng vào Excel và dựng lại báo cáo. `400` kèm `errors` theo ô, `409` khi đang chạy hoặc bảng đã cũ.
- `GET /api/kew/task-file/<task_id>/<key>`: tải một file (`project` hoặc khóa báo cáo). File `project` là ZIP; gửi header `X-PLT-Archive: rar` thì nhận RAR (trang web gửi header này khi chọn loại file nén RAR).

API cũ vẫn giữ cho script bên ngoài:

- `POST /api/kew/organize-field-zip` (kèm `GET /api/kew/download-task/<task_id>`): chỉ sắp xếp file đo, trả `<tên>_processed.zip`.
- `POST /api/kew/generate-chapter4`, `generate-chapter5`, `generate-excel-mba`, `generate-table6`: tạo từng báo cáo từ `<tên>_processed.zip`. Không nạp ZIP trọn bộ của bản cũ vào các API này vì chúng có thể chọn nhầm file Excel trong `BAO_CAO/`.
- `POST /api/kew/generate-word-report`: endpoint tổng hợp cũ.

### Module xử lý

- `modules/kew/pipeline.py`: nhận dạng loại file đo, vẽ `a.png`, tạo báo cáo, đóng gói và dựng lại theo bảng thiết bị.
- `modules/kew/device_table.py`: đọc, kiểm và ghi bảng thiết bị vào Excel.
- `modules/kew/organize_field_zip.py`: đọc Excel hiện trường, map thư mục `Sxxxx`, copy ảnh BMP, chạy OCR, tạo `Project_Output`.
- `modules/image/ocr_kew.py`: OCR các ảnh màn hình KEW6315 để điền các cột thông số vào Excel.
- `modules/kew/analyse_kew.py`: parse file `INPSxxxx.KEW` và tổng hợp thông số.
- `modules/report/gen_word.py`: đọc file đo đã sắp xếp, lấy metadata Excel, chọn ảnh, render/merge Word.
- `modules/report/gen_excel_mba.py`: đọc `INPSxxxx.KEW`, điền vào template `MBA.xlsm`.

### Template và tài nguyên bắt buộc của dự án

- Word templates:
  - `static/word-template/mba.docx`
  - `static/word-template/device.docx`
  - `static/word-template/device4.docx`
  - `static/word-template/totalmba.docx`
  - `static/word-template/table6.docx`
- Excel template:
  - `static/excel-template/MBA.xlsm`
  - Template này cần có sheet `MBA1`; nếu có sheet `Tổn thất MBA` thì hệ thống sẽ điền bảng tổng hợp MBA vào sheet đó.
- OCR digits:
  - `static/digits/*.bmp`

## 2. Excel hiện trường: cấu trúc đúng với code hiện tại

File Excel nên là `.xlsx` hoặc `.xlsm`, dữ liệu đặt ở sheet đầu tiên/active sheet, dòng đầu tiên là header.

Tên cột được so khớp không phân biệt hoa thường và bỏ khoảng trắng đầu/cuối, nhưng nên dùng đúng tên sau đây để tránh lệch schema.

### Cột bắt buộc

| Cột | Ý nghĩa | Ví dụ |
| --- | --- | --- |
| `stt` | Thứ tự thiết bị trong báo cáo/bảng tổng hợp | `1` |
| `name` | Tên hiển thị của thiết bị; cũng là tên thư mục sau khi sắp xếp | `MBA T1` |
| `file` | Mã thư mục record trên máy đo; chấp nhận `1`, `0001`, `S0001` | `S0001` |
| `img` | Số ảnh BMP đầu tiên trong dải ảnh của thiết bị | `641` |
| `imgend` | Số ảnh BMP cuối cùng trong dải ảnh của thiết bị | `646` |
| `type` | Loại section và phân loại thiết bị: <br>- **Chương 5:** `mba`, `vfd`, `vsd`, `servo`, `cs`/`lighting`, `building`/`1pha`, `chiller`/`hvac`/`ahu`, `device`.<br>- **Chương 4:** `4`/`device4`, `4vfd`, `4vsd`, `4servo`, `4cs`/`4lighting`, `4building`, `4chiller`. | `4vfd`, `MBA` |
| `pdm` | Công suất định mức (kW/kVA). Dùng cho MBA và thiết bị đo kiểm. Nếu thiết bị ngoài MBA có `pdm` và `p`, hệ thống tự động sinh nhận xét % tiêu thụ so với công suất định mức. | `1600`, `75` |
| `current_char` | Đặc tính dòng điện để sinh nhận xét | `ổn định`, `tương đối ổn định`, `ổn định nhưng có biến đổi`, `dao động quanh ngưỡng`, `dao động biên độ lớn`, `dao động nhẹ`, `biến đổi nhẹ`, `biến đổi liên tục`, `biên độ nhỏ`, `biến đổi liên tục theo tải`, `load/unload`, `cao đột biến và có tính chu kỳ`, `biến đổi theo bậc tải`, `dòng đỉnh nhọn khi khởi động`, `biến đổi mượt mà theo tần số`, `biến đổi theo ca sản xuất`, `biến đổi tuần hoàn theo chu kỳ công nghệ` |


### Cột tùy chọn

| Cột | Ý nghĩa | Ví dụ |
| --- | --- | --- |
| `imgomit` | Danh sách ảnh cần bỏ qua trong dải `img` - `imgend` | `944,945` hoặc `PS-SD944.BMP` |
| `imglu` | Ảnh riêng cho load/unload; được copy thành `load-unload-xxx.BMP` | `647` |

### Cột thông số đo/OCR

Với file đo thô, các cột này được tạo nếu chưa có; số liệu đọc được từ ảnh và `current_char` **luôn được tính lại và ghi đè** lên ô đã có. Muốn sửa số, dùng Bảng thiết bị trên trang.

| Cột | Cách dùng |
| --- | --- |
| `p` | Công suất tác dụng kW |
| `cos_phi` | Hệ số công suất; nên nhập dạng `0.987` |
| `i_max` | Dòng điện lớn nhất A |
| `u_min` | Điện áp nhỏ nhất V |
| `u_max` | Điện áp lớn nhất V |
| `delta_u` | Mất cân bằng/lệch pha điện áp % |
| `delta_i` | Mất cân bằng/lệch pha dòng điện % |
| `thd` | THD điện áp lớn nhất % |
| `tdd` | TDD dòng điện lớn nhất % |

Lưu ý: Một số mô tả cũ trong giao diện/readme nhắc đến `pf`, `i1`, `i2`, `i3`, `di`. Code hiện tại không đọc các cột đó cho nhận xét chính; schema đúng là `cos_phi`, `i_max`, `delta_i`.

## 3. Một lần nạp: hai loại file đo đầu vào

Hệ thống tự nhận loại, người dùng không phải chọn. Nén bằng RAR hoặc ZIP đều được.

| Loại | Dấu hiệu | Xử lý |
| --- | --- | --- |
| Thô (`raw`) | Có Excel, cột `file` trỏ tới thư mục `Sxxxx` | Sắp xếp, OCR, điền `current_char`, tạo báo cáo |
| Đã sắp xếp (`arranged`) | Mỗi thiết bị một thư mục đặt tên sẵn | Có Excel thì giữ số liệu trong Excel, chỉ đọc ảnh cho phần còn trống; không có Excel thì tạo Excel và OCR |

### 3.1. File đo thô

```text
FileDoGoc.rar
├── ke-hoach-hien-truong.xlsx
├── S0001/
│   └── INPS0001.KEW
├── S0002/
│   └── INPS0002.KEW
├── PS-SD641.BMP
├── PS-SD642.BMP
└── ...
```

Quy tắc:

- Phải có ít nhất 1 file Excel `.xlsx`/`.xlsm` trong file nén.
- Phải có các thư mục record tên đúng dạng `S0001`, `S0002`, ...
- Giá trị cột `file` trong Excel được chuẩn hóa về `Sxxxx` và phải tìm thấy thư mục tương ứng.
- File ảnh phải có tên dạng `PS-SDxxx.BMP`; dải ảnh `img` đến `imgend` là inclusive.
- Các dải ảnh giữa các dòng Excel không được chồng lấn, kể cả khi có `imgomit`.
- `imgomit` chỉ loại ảnh khỏi việc copy/OCR nếu nằm trong dải.
- `a.png` trong thư mục `Sxxxx` không bắt buộc: bước này chỉ copy nguyên thư mục record, còn bước tạo Word sẽ tự vẽ `a.png` từ `INPSxxxx.KEW` khi thiếu.

Thứ tự ảnh để OCR:

- Màn hình của từng ảnh (sau khi bỏ `imgomit`) được nhận diện theo nội dung ảnh, nên chụp đảo thứ tự hoặc thừa ảnh vẫn đọc đúng màn.
- Vị trí chỉ là mặc định khi không nhận diện được: ảnh thứ 1 là `SD140`, thứ 2 là `SD141`, thứ 5 là `SD144`, thứ 6 là `SD145`.
- Nhiều ảnh cùng một màn (vd hai ảnh `SD140`): ưu tiên ảnh nằm trong chuỗi liên tiếp dài nhất theo thứ tự `SD140` → `SD145`; hòa thì lấy ảnh đứng trước.
- Thiếu ảnh của một màn (ảnh ở vị trí mặc định là màn khác hoặc không có): để trống các giá trị của màn đó.
- Có cảnh báo khi dùng ảnh khác vị trí mặc định, khi có nhiều ảnh `SD140` (nêu ảnh được dùng) và khi thiếu màn.
- OCR điền các cột: `p`, `cos_phi`, `i_max`, `u_min`, `u_max`, `delta_u`, `delta_i`, `thd`, `tdd`.

Sai cột `file`, thiếu thư mục `Sxxxx`, thiếu ảnh hoặc trùng dải ảnh thì dừng toàn bộ và nêu lỗi.

### 3.1b. File đo đã sắp xếp

Mỗi thiết bị là một thư mục đặt tên sẵn, có `INPSxxxx.KEW` và ảnh `PS-SDxxx.BMP`. Có thể nén thẳng các thư mục thiết bị, hoặc **nén cả thư mục mẹ**:

```text
FileDo.rar
└── Nhà máy A/
    ├── file-hien-truong.xlsx   (không bắt buộc)
    ├── MBA T1/
    │   ├── INPS0001.KEW
    │   └── PS-SD100.BMP ...
    └── Máy nén khí 2/
        ├── INPS0002.KEW
        └── PS-SD200.BMP ...
```

- Ảnh BMP nằm ngoài thư mục thiết bị bị bỏ qua và có cảnh báo.
- Không có Excel: Excel được tạo mới để trống `file`, `type`, `pdm`, nên mọi thiết bị vào Chương 5. Chọn loại và nhập Pđm trong bảng thiết bị rồi bấm **Cập nhật báo cáo**.
- Có Excel trùng tên (cột `name`): thư mục chưa có dòng được thêm dòng; thiết bị trống cả 9 cột số liệu được đọc từ ảnh; `current_char` trống được ước lượng từ INPS. Không có gì để điền thì Excel giữ nguyên từng byte.
- Excel không khớp tên nhưng thư mục có đủ INPS và ảnh: bỏ Excel đó, đọc số liệu từ ảnh, có cảnh báo.

Excel `.xls` cũ chưa được hỗ trợ: lưu lại thành `.xlsx`.

### 3.1c. File đầu ra

Mỗi file tải riêng, không gói chung. File đo đã xử lý mặc định tải về dạng RAR, chọn được ZIP ngay cạnh nút tải:

```text
<tên>_processed.rar
└── KEW_<tên>/
    ├── file-hien-truong.xlsx
    ├── MBA T1/
    │   ├── INPS0001.KEW
    │   ├── a.png
    │   └── PS-SD641.BMP ...
    └── ...
Chương 4 <tên>.docx
Chương 5 <tên>.docx
NX MBA <tên>.xlsm
Bảng 6.3 <tên>.docx
```

- File đo đã xử lý tải từ trang này nạp lại được, cả RAR lẫn ZIP. File trọn bộ của bản cũ cũng nạp lại được, thư mục `BAO_CAO/` bị bỏ qua.
- Thiết bị chưa có `a.png` thì được vẽ từ `INPSxxxx.KEW` và lưu vào file đo đã xử lý; `a.png` có sẵn giữ nguyên. Muốn dùng ảnh riêng thì đặt `a.png` vào thư mục thiết bị trước khi nén.
- Một báo cáo lỗi không làm mất file đo đã xử lý và các báo cáo khác; lý do hiện ở đúng dòng.

### 3.2. Tạo chương 4

Trên giao diện: ô chọn **Chương 4** (khóa `chapter4`).

API: `POST /api/kew/generate-chapter4`.

Input của API này là `<tên>_processed.zip`. Hệ thống tự tìm thư mục chứa các thiết bị.

Chỉ các dòng Excel có `type = 4` hoặc `type = device4` mới được đưa vào Chương 4. Mỗi thư mục thiết bị cần có:

- `a.png` (không bắt buộc: thiếu thì hệ thống tự vẽ đồ thị dòng điện 3 pha từ `INPSxxxx.KEW`; chỉ khi INPS thiếu hoặc hỏng mới dùng ảnh mặc định `static/word-template/a.png` kèm cảnh báo)
- Các file `PS-SDxxx.BMP` theo thứ tự số. Template device cần 6 ảnh; nếu ít hơn, code sẽ lặp lại ảnh đầu tiên cho slot thiếu, nhưng nên chuẩn bị đủ 6 ảnh để báo cáo đúng.

Template sử dụng: `static/word-template/device4.docx`.

### 3.3. Tạo chương 5

Trên giao diện: ô chọn **Chương 5** (khóa `chapter5`).

API: `POST /api/kew/generate-chapter5`.

Chương 5 gồm:

- Tất cả MBA.
- Các thiết bị không phải `type = 4`/`device4`.
- Bảng tổng hợp MBA chèn trước phần thiết bị nếu có MBA.

Quy tắc phân loại:

- Nếu file đo có Excel metadata: nên điền rõ `type = MBA` cho MBA, `type = 4` cho Chương 4, `type = device` hoặc để thiết bị thường.
- Không đoán loại thiết bị theo tên: không có Excel hoặc `type` trống thì là thiết bị thường.
- Nếu có Excel nhưng cột `type` trong dòng bị trống/không nhận diện, phần Word sẽ xem là `device`, không đoán theo tên.

Mỗi thư mục MBA/thiết bị cần có:

- `a.png` (không bắt buộc: thiếu thì hệ thống tự vẽ đồ thị dòng điện 3 pha từ `INPSxxxx.KEW`; chỉ khi INPS thiếu hoặc hỏng mới dùng ảnh mặc định `static/word-template/a.png` kèm cảnh báo)
- `PS-SDxxx.BMP`
- Với MBA, nên có `INPSxxxx.KEW` để bảng thông số trong template lấy dữ liệu thật. Nếu thiếu, một số bảng sẽ hiện dấu `—`.

Templates sử dụng:

- MBA: `static/word-template/mba.docx`
- Thiết bị: `static/word-template/device.docx`
- Bảng tổng hợp MBA: `static/word-template/totalmba.docx`

### 3.4. Excel MBA

Trên giao diện: ô chọn **Excel MBA** (khóa `excel_mba`).

API: `POST /api/kew/generate-excel-mba`.

Tên file trên giao diện: `NX MBA <Tên dự án>.xlsm`.

Input:

- File đo đã sắp xếp có Excel metadata và các thư mục thiết bị.
- Nên điền `type = MBA` cho tất cả MBA.
- Mỗi thư mục MBA nên có file `INPSxxxx.KEW`.

Xử lý:

- Lọc danh sách MBA.
- Mở template `static/excel-template/MBA.xlsm`.
- Dùng sheet `MBA1` làm sheet mẫu, copy thành nhiều sheet nếu có nhiều MBA.
- Đọc `INPSxxxx.KEW`, bỏ dòng đầu, map các cột `AVG_A1[A]`, `AVG_P[W]`, `AVG_VL1[V]`, `AVG_THDVR1[%]`, ...
- Ghi bảng dữ liệu vào từng sheet MBA và điền đánh giá vào cột `AE`.
- Nếu không đọc được `INPSxxxx.KEW`, chỉ fallback một số ô đánh giá từ Excel metadata: `u_min`, `u_max`, `delta_u`, `cos_phi`, `thd`, `tdd`.
- Nếu có sheet `Tổn thất MBA`, hệ thống điền STT, tên MBA, `pdm` và công thức link về sheet từng MBA.

### 3.5. Tạo Bảng 6.3

Trên giao diện: ô chọn **Bảng 6.3** (khóa `table6`).

API: `POST /api/kew/generate-table6`.

Input cần có Excel metadata trong file đo. Nếu không có Excel, file Word vẫn được tạo nhưng bảng sẽ rỗng.

Cột Excel được đọc:

- `stt`: sắp xếp dòng.
- `name`: tên thiết bị.
- `i_max`: cột I trong bảng.
- `delta_i`: cột delta I.
- `cos_phi`: cột cos phi.
- `p`: cột P.
- `tdd`: cột TDD.
Cột TDD thiếu số liệu (trống/không đọc được) hiển thị `> 100%`; các ô khác thiếu số liệu hiển thị dấu `—`.

Code hiện tại đưa tất cả dòng Excel vào Bảng 6.3, không lọc theo `type`.

Nhận xét tự động (Bảng 6.3 không nêu cosφ thấp và không nêu sóng hài cao THD/TDD, cả thiết bị và MBA):

- Dùng chung bộ ngưỡng với nhận xét Word (hàm `_assess_power_quality`): δU ngoài ±5%, ΔU > 5%, ΔI > 10%, quá tải P/Pđm > 100% (MBA: S/Sđm, S = P/cosφ). THD/TDD vẫn được đánh giá trong nhận xét Word đầy đủ và nhận xét ngắn (THD > 8%; TDD > 20%, hoặc 12% khi P > 50 kW/nhóm biến tần/VSD/MBA); nhận xét đầy đủ của MBA không đánh giá sóng hài.
- Nhận xét nhập tay (cột nhận xét) được lọc bỏ các cụm nói cosφ thấp và sóng hài cao; nếu sau khi lọc rỗng thì ghi "Thiết bị vận hành ổn định".
- Thiếu số liệu thì không nêu; không nhận xét cosφ (cosφ chỉ dùng để quy đổi S của MBA).
- Nếu Excel có `type`, `pdm`, `u_min`, `u_max`, `delta_u`, `thd`, `nominal_voltage` thì được dùng cho nhận xét (không hiển thị thêm cột).
- Nếu không có vi phạm: chọn một câu đồng nghĩa trong `T6_STABLE_REMARKS` (`modules/report/remark_templates.py`). Khi có 1–2 chỉ tiêu vi phạm: liệt kê chỉ tiêu rồi thêm một đuôi khuyến nghị cùng mức theo dõi/kiểm tra (ví dụ "; cần tiếp tục theo dõi"), lấy từ `T6_ISSUE_SUFFIXES`. Khi có từ 3 chỉ tiêu trở lên: chỉ liệt kê chỉ tiêu. Các thiết bị liền nhau trong một bảng không trùng câu; cùng dữ liệu thì luôn ra cùng kết quả.

Template sử dụng: `static/word-template/table6.docx`.

## 4. Lỗi thường gặp

- **Không tìm thấy Excel**: file đo không có `.xlsx`/`.xlsm`, hoặc Excel nằm trong file ẩn/thư mục bị bỏ qua.
- **Thiếu cột bắt buộc**: Excel cần đủ `stt`, `name`, `file`, `img`, `imgend`, `type`, `pdm`, `current_char`.
- **Sai tên cột**: `pf` không thay cho `cos_phi`; `di` không thay cho `delta_i`.
- **Không có thư mục Sxxxx**: cột `file` trỏ tới record không có trong file đo.
- **Thiếu ảnh BMP**: dải `img` - `imgend` có ảnh không tồn tại.
- **Trùng dải ảnh**: hai thiết bị có dải ảnh giao nhau.
- **Thiếu `a.png`**: không phải lỗi. `a.png` không bắt buộc: ở bước tạo Word, thiếu thì hệ thống tự vẽ đồ thị dòng điện 3 pha từ `INPSxxxx.KEW`; chỉ khi INPS thiếu hoặc hỏng mới dùng ảnh mặc định `static/word-template/a.png` kèm cảnh báo.
- **Chương 4 rỗng**: không có dòng Excel nào có `type = 4`/`device4`.
- **Excel MBA báo không tìm thấy MBA**: cột `type` chưa điền `MBA` (hệ thống không đoán loại theo tên thư mục).

## 5. Đề xuất cải tiến và tinh gọn

1. Đồng bộ schema trong UI, `excel-readme.md` và code: thay `pf`, `i1`, `i2`, `i3`, `di` bằng `cos_phi`, `i_max`, `delta_i`; bỏ mô tả `pdm` là điện áp định mức.
2. Tạo file Excel template hiện trường mẫu để người dùng tải về, gồm đầy đủ 19 cột hiện tại và validation dropdown cho `type`, `current_char`.
3. Expose tùy chọn OCR trên UI: bật/tắt `run_ocr`, cho phép/không cho phép `ocr_overwrite`.
4. Chuẩn hóa lại phân loại MBA/device: Word và Excel MBA đang có hành vi khác nhau khi Excel có `type` trống/không hợp lệ.
5. Hỗ trợ alias cột để tương thích dữ liệu cũ: `pf -> cos_phi`, `di -> delta_i`, `i1/i2/i3 -> i_max` nếu cần.
6. Kiểm tra `INPSxxxx.KEW` có số liệu dòng điện ngay ở bước xử lý file đo, vì thiếu số liệu thì bước tạo Word không tự vẽ được `a.png`.
7. Làm rõ hỗ trợ định dạng Excel: bước xử lý file đo thông báo `.xls` nhưng code chỉ tìm `.xlsx/.xlsm`; nếu cần `.xls` thì thêm engine đọc phù hợp.
8. Gom các hằng số ngưỡng đánh giá (`5%`, `0.9`, `8%`, `12%`, `20%`) vào `config.json` thay vì rải trong `gen_word.py`.
9. Quyết định số phận của endpoint `/generate-word-report`: nếu cần trên UI thì thêm nút "Tạo báo cáo tổng hợp"; nếu không thì xóa/gom để tránh API thừa.
10. Làm rõ vai trò `imglu`: hiện được copy thành `load-unload-xxx.BMP` nhưng chưa được template Word tự động sử dụng.

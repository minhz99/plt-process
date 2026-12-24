# Hồ sơ dự án và báo cáo KTNL đủ 7 chương

## Làm trên trang web (cách thường dùng)
Mở phần mềm (`START.cmd`), chọn **Báo cáo KTNL** ở menu bên trái, làm lần lượt 4 bước. Đi lại giữa các bước lúc nào cũng được.

1. **Dữ liệu.** Tạo dự án (tên, loại cơ sở). Kéo thả tài liệu, ảnh, file đo vào ô lớn (hoặc "Chọn file", "Chọn thư mục").
   Xem mục "File đang dùng", chọn lại nếu máy nhận chưa đúng. Bấm "Đọc dữ liệu bằng AI"; chưa cài khoá AI thì bấm
   "Cài đặt AI" hoặc "Đọc không dùng AI".
2. **Hồ sơ.** Kiểm tra từng ô, điền chỗ còn trống. Gõ xong là máy tự lưu. Số thập phân dùng dấu phẩy.
   Ô có biểu tượng nhỏ bên cạnh là do máy điền, bấm vào để xem lấy từ đâu. Mục "Cần xem": bấm "Nhận" hoặc "Bỏ".
   Mục "Còn thiếu": bấm vào một dòng để tới đúng ô. "Lấy từ dự án khác" chép đơn vị tư vấn, kiểm toán viên,
   thiết bị đo vào chỗ đang trống.
3. **Giải pháp.** Đánh dấu giải pháp muốn đưa vào báo cáo (quản lý nội vi luôn có), nhập số, bấm "Tính", rồi
   "Đưa vào báo cáo". Đã nạp file Excel giải pháp của bạn thì máy hỏi trước khi thay; file của bạn không bị sửa.
   "Thông tin chung" được điền sẵn từ Excel năng lượng và hồ sơ (có ghi nguồn); sửa được, đã sửa thì giữ.
4. **Nội dung và xuất.** Sửa lời văn nếu muốn. Đặt ảnh: đánh dấu nhiều ảnh, chọn chỗ đặt, bấm "Đặt ảnh đã đánh dấu".
   Bấm "Tạo báo cáo", chờ xong rồi "Tải Word".

### Dữ liệu nằm ở đâu
- Windows: `%LOCALAPPDATA%\plt-process\bao-cao-ktnl\<mã dự án>`. Linux, macOS: `~/.local/share/plt-process/bao-cao-ktnl`.
  Đổi chỗ bằng biến môi trường `PLT_BAOCAO_KTNL_DIR`.
- Chép sang máy khác: chép cả thư mục dự án (đặt đúng chỗ trên) sang máy kia. Nút "Tải cả dự án" cho một file nén
  để lưu hoặc gửi đi; muốn mở trên máy khác thì giải nén vào một thư mục tên 12 ký tự (chữ a-f và số) dưới chỗ trên.
- Xoá dự án chỉ chuyển vào thư mục `da-xoa`. Muốn lấy lại dung lượng thì tự xoá thư mục đó.

### Dữ liệu gửi tới AI
Chỉ khi bấm "Đọc dữ liệu bằng AI" hoặc "Nhờ AI viết", nội dung tài liệu và ảnh của dự án mới được gửi tới dịch vụ AI
ghi ngay trên trang. Phần mềm không có đăng nhập: người cùng mạng mở được trang thì xem được dự án và chạy được AI
bằng khoá đã cài.

## Luồng dùng bằng dòng lệnh
```
python -m modules.baocao_ktnl tao <thư mục>          # tạo ho-so.json, nguon/, anh/, ra/
python -m modules.baocao_ktnl kiem <thư mục>         # kiểm kiểu, khoá, file
python -m modules.baocao_ktnl xuat <thư mục> [-o FILE] [--khong-word]
python -m modules.baocao_ktnl muc                    # id mục văn bản và chỗ đặt hình
python -m modules.baocao_ktnl mau                    # hồ sơ rỗng kèm giải thích
```
Chạy ở gốc repo. Thêm `--json` để đọc kết quả bằng chương trình. Mã thoát: 0 xong (kể cả còn thiếu), 1 lỗi hồ sơ
hoặc không xuất được, 2 sai lệnh hoặc không có hồ sơ, 3 (riêng `nop`) có mục bị bỏ. Kết quả: `ra/bao-cao-ktnl.docx` và `ra/doi-chieu.md`.

## Điền hồ sơ và viết nội dung bằng AI
Bỏ tài liệu của cơ sở (docx, pdf, xlsx, txt, md, csv, ZIP/RAR, Excel DLNL/GP, ZIP file đo KEW) vào `nguon/`, ảnh
khảo sát vào `anh/`. Đặt `nganh` trong `ho-so.json`. Mỗi việc AI là một "gói việc"; hai cách dưới đây dựng cùng gói
và dùng chung bước kiểm, nên cùng câu trả lời cho cùng hồ sơ.

### Cách A: tool tự gọi API
Cần khoá API Chat Completions: nhập trong phần cài đặt AI của ứng dụng, hoặc đặt `PLT_KTNL_AI_URL`,
`PLT_KTNL_AI_KEY`, `PLT_KTNL_AI_MODEL`. Mô hình phải đọc được ảnh nếu có ảnh khảo sát hoặc PDF quét.
```
python -m modules.baocao_ktnl tu-dong <thư mục>      # quét, trích, xếp ảnh, viết, xuất Word
python -m modules.baocao_ktnl con-lai <thư mục>      # việc còn thiếu, mục cần xem, câu hỏi cho KTV
```

### Cách B: AI agent làm (Claude Code, Cowork…), không cần khoá
1. `viec <thư mục>`: ghi mỗi gói ra `viec/<mã>.json` (`chi_dan`, `du_lieu`, `khuon`, danh sách `anh` cần nhìn).
2. Agent đọc gói, ghi câu trả lời JSON ra file, chạy `nop <thư mục> <mã> <file.json>`; có lỗi thì sửa và nộp lại.
   `nop` gộp các thông báo giống nhau (kèm số lần) và in dòng tổng "Nhận N mục, bỏ M mục, M' trường". Mã thoát 3:
   sửa rồi nộp lại cùng mã gói, chỉ gửi các mục bị bỏ cũng được; phần đã nhận được giữ.
3. Chạy lại `viec` đến khi hết gói (gói viết chỉ xuất hiện khi đã nộp xong gói trích).
4. `con-lai`, rồi `xuat`.

Cách B không gửi qua API của công cụ, nhưng agent phải đọc gói và nhìn ảnh: nội dung tài liệu (`du_lieu`), tên file
và ảnh được gửi tới nhà cung cấp của agent đó. Xem mục "Gửi ra ngoài" bên dưới và điều khoản dữ liệu của agent trước
khi dùng.

### Lệnh
| Lệnh | Việc | Tuỳ chọn |
|---|---|---|
| `quet` | quét `nguon/`, `anh/`; tự điền `tep` khi chỉ có một ứng viên; gỡ giá trị AI không còn trong nguồn | |
| `trich` | quét, lấy bảng KEW bằng code, trích dữ liệu qua API | `--ky-tu` (mặc định 40000), `--lam-lai` |
| `anh` | xếp ảnh; không có khoá thì xếp theo tên file, thư mục | `--lo` (8), `--canh` (1024), `--moi-cho` (4), `--lam-lai` |
| `viet` | viết phần nhận xét qua API | `--lam-lai` (không đè chữ của KTV) |
| `tu-dong` | quét, KEW, trích, ảnh, viết, xuất; không có khoá thì chỉ chạy phần code rồi xuất | các tuỳ chọn trên, `-o`, `--khong-word` |
| `viec` | xuất gói cho agent | `--loai trich\|anh\|viet`, `--ky-tu`, `--lo`, `--canh`, `--moi-cho` |
| `nop` | kiểm và ghi câu trả lời của một gói; mã thoát 0 nhận đủ, 3 có mục bị bỏ, 1 từ chối toàn bộ | |
| `con-lai` | gói chưa xong, mục cần xem, ứng viên phải chọn, câu hỏi cho KTV | |

Mọi lệnh có `--json`. Tuỳ chọn khác mặc định được lưu ở `viec/cau-hinh.json`. Chạy lại chỉ làm phần chưa xong hoặc
nguồn đã đổi.

### File sinh ra
```
trich/   nguon.json (chỉ mục tệp), T03.txt (đoạn có mã), giai-nen/, trang/ (trang PDF quét),
         anh-gui/ (ảnh thu nhỏ), can-xem.json
viec/    <mã>.json (gói), trang-thai.json, anh.json, nhap.json, cau-hinh.json
anh/chuyen/   ảnh HEIC, BMP, WEBP đã đổi sang JPG
```

### Vết và cách KTV sửa
`ho-so.json` có khoá `vet`: mỗi giá trị máy điền ghi mã đoạn nguồn (`T03#b1-2`), trích dẫn, cách (`ai`, `cong_cu`,
`nguoi`) và thời điểm. KTV sửa thẳng `ho-so.json`: giá trị đã sửa hoặc tự nhập được coi là của người, máy không ghi
đè; khác với tài liệu thì vào danh sách xung đột. Ảnh KTV đã xoá không được thêm lại. Chữ AI viết được viết lại khi
số liệu đổi; chưa viết lại mà xuất thì dùng câu mẫu và có cảnh báo.

`ho-so.json` còn có khoá `da_nap`: các hàng, ô và dòng khảo sát, phạm vi mà AI hoặc KEW đã nạp. Hàng KTV đã xoá hoặc đổi tên không được thêm
lại (chỉ ghi "cần xem"), ô KTV xoá trống không được điền lại; muốn nạp lại thì xoá mục tương ứng trong `da_nap`. KTV
chèn hoặc sắp xếp lại hàng thì các giá trị bị lệch vị trí được coi là của người.

### Mục cần người xem (lệnh `con-lai`)
Giá trị không đạt kiểm (không vào hồ sơ), xung đột với giá trị đang có, số đọc được hai cách (`1.234`), giá trị từ
ảnh trang PDF quét và mức quản lý năng lượng (chỉ đề xuất, KTV tự nhập vào hồ sơ).

### Gửi ra ngoài khi dùng API hoặc AI agent
Cách A gửi tới máy chủ AI đã cấu hình; Cách B gửi tới nhà cung cấp của agent. Cùng những nội dung sau:

- Chữ của tài liệu trong `nguon/` (kể cả trong ZIP/RAR) và tên file.
- Ảnh trang của PDF quét.
- Ảnh khảo sát đã thu nhỏ, không còn EXIF, GPS.
- Số liệu (facts) và câu mẫu của từng mục khi viết; tên cơ sở được thay bằng "Công ty", "Bệnh viện"…
- Không gửi: khoá, file khoá/mật khẩu, Excel DLNL/GP, dữ liệu KEW thô (số liệu tổng hợp từ chúng có trong facts).

Kiểm trước nội dung `nguon/`: công cụ không tự lọc thông tin nhạy cảm nằm trong tài liệu. Với Cách A, tên máy chủ
nhận dữ liệu được in ra trước khi gửi. Với Cách B, agent có quyền đọc cả thư mục dự án nên công cụ không giới hạn
được nó gửi gì.

### Giới hạn của phần AI
- Code kiểm trích dẫn, con số, đơn vị; không bắt được số đúng nhưng gán sai đối tượng hay số viết bằng chữ. KTV vẫn
  phải đọc lại báo cáo.
- Trích dẫn từ ảnh trang quét không kiểm được bằng code.
- Chú thích ảnh: code chỉ kiểm số và mã chữ-số (đối chiếu chữ đọc được trong ảnh và tên file, tối đa 150 ký tự).
  Không kiểm được mô tả có đúng ảnh hay không, cũng không bắt tên hãng viết bằng chữ; KTV phải xem từng chú thích.
- Trường chữ tự do (giới thiệu, lịch sử, mô tả, ghi chú…): tên riêng, viết tắt, mã phải có trong tài liệu được dẫn;
  chữ không chép nguyên văn thì ghi "cần xem". Kiểm tên riêng theo chữ viết hoa nên không bắt được tên viết thường,
  hoặc tên đứng đầu câu trông giống âm tiết tiếng Việt.
- Tên giải pháp đã làm, công đoạn được tóm tắt (không chữ số, tối đa 12 từ, mục có trích dẫn thật) và được ghi vào
  "cần xem"; không đạt thì trích dẫn được lấy làm tên (tối đa 80 ký tự).
- `khu_vuc` ghép ("Khu vực - Vị trí"): mỗi mảnh phải có nguyên văn trong đoạn được dẫn. Tiêu chuẩn rọi dạng khoảng
  lấy cận dưới. "22/0,4 kV" là vào 22 kV, ra 0,4 kV.
- Tài liệu viết số kiểu Việt (có 12,5 hoặc 1.234.567, không có 1,234.5) thì "1.600" là một nghìn sáu trăm.
- Thiết bị đến từ kết quả đo KEW có `so_luong` mặc định 1 (suy ra: mỗi phép đo một thiết bị); tài liệu hoặc KTV ghi
  khác thì thay.
- Phần viết: tối thiểu 60 ký tự, khoảng độ dài trong chỉ dẫn là gợi ý, chỉ giới hạn trên là bắt buộc.
- Không đọc `.xls`, `.doc`, ảnh nhúng trong docx/pdf; thư mục đo KEW phải nén thành ZIP.
- Ảnh trong `nguon/` cũng là ứng viên xếp vào báo cáo; ảnh trong `anh/` được ưu tiên.
- Thư mục kết quả KEW (chứa docx "Chương 4/5", "Bảng 6.3", hoặc khai ở `tep.kew_ket_qua`): mọi tệp trong đó không
  gửi AI, ảnh trong đó không xếp vào báo cáo. Nếu docx kết quả nằm thẳng trong `nguon/` thì chỉ các docx đó bị bỏ,
  nên hãy để chúng trong thư mục con. Workbook "NX MBA …" ở bất kỳ đâu cũng không gửi AI.
- Thiết bị từ KEW có tên bắt đầu bằng "tủ điện", "tủ tổng", "tủ phân phối", "trạm biến áp", "tổng cấp", "MBA" được
  đặt `tinh_can_bang: false`. Nhiều Excel KEW ghi khác nhau cho cùng một tên thì giữ giá trị đọc trước, còn lại vào
  "cần xem".
- Số có đơn vị (kW, kVA, m2, lux, %, lượng nhiên liệu) chỉ được nhận khi tài liệu ghi đơn vị khớp hoặc đổi được:
  ngay sau số, ở tiêu đề cột hoặc ở cột "Đơn vị"/"ĐVT". Không thấy đơn vị thì vào danh sách cần xem.

## Khoá `tep` (đường dẫn tương đối trong thư mục dự án)
| Khoá | Nội dung |
|---|---|
| `dlnl` | Excel dữ liệu năng lượng |
| `gp` | Excel giải pháp tiết kiệm năng lượng |
| `kew_ket_qua` | Thư mục đã có `Chương 4 …`, `Chương 5 …`, `Bảng 6.3 …` (ưu tiên dùng) |
| `kew` | ZIP/RAR file đo; công cụ xử lý trên bản sao, kết quả chép vào `ra/kew/` |

## Thay đoạn văn bằng `van_ban`
`{"van_ban": {"ch6.han-che": "Đoạn viết riêng."}}`. Cú pháp: đoạn cách nhau dòng trống, `- ` là gạch đầu dòng.
Chữ trong `van_ban` giữ nguyên, không đổi từ theo ngành. Id phần DLNL/GP (ví dụ `dlnl:dien`) cũng dùng được.

## Ảnh
`{"anh": [{"file": "anh/so-do.png", "muc": "so_do_dien", "chu_thich": "...", "thu_tu": 1}]}`. Chỉ nhận PNG, JPG.
Chỗ bắt buộc mà chưa có ảnh thì báo cáo có khung giữ chỗ. `xoay` (0, 90, 180, 270) là góc quay theo chiều kim đồng
hồ, áp khi chèn vào Word sau EXIF, không sửa file gốc; AI trả `xoay` khi ảnh chụp ngược, nghiêng.

## Cân bằng điện năng
`số lượng × công suất × giờ/ngày × ngày/năm × hệ số`; có `p_do_kw` thì hệ số 1, không thì
`p_dinh_muc_kw × he_so_su_dung`. Thiết bị đã tính ở tổng cấp thì đặt `"tinh_can_bang": false`.

Thiết bị `"he_thong": "nang_luong_tai_tao"` được coi là nguồn phát, không cộng vào tiêu thụ (trừ khi đặt
`"tinh_can_bang": true`).

Thiết bị còn thiếu dữ liệu được gộp thành một dòng trong Word và ở dòng lệnh; danh sách theo khoá nằm trong
`--json` và `ra/doi-chieu.md`.

Hệ thống `lanh` (lạnh công nghiệp): máy nén lạnh, bơm dịch "Hệ -45°C"…; máy lạnh (điều hoà) và máy nén khí không
thuộc hệ này.

## Kế hoạch thực hiện (`ke_hoach`)
`giai_phap` là tên, hoặc số thứ tự giải pháp **trong file Excel GP** (không phải số in trong báo cáo); hai số khác
nhau thì có cảnh báo.

## Gộp dữ liệu
`gop` chỉ khớp với mục đã có trong hồ sơ, mỗi mục một lần: hai dòng trùng tên trong dữ liệu mới được giữ cả hai.

## Định mức tiêu hao năng lượng (`dinh_muc`)

Nhập ở bước Hồ sơ, nhóm "Định mức năng lượng": mỗi dòng một sản phẩm hoặc công đoạn, chọn mục định mức từ danh mục. Định mức tra được hiện ngay dưới bảng; báo cáo có mục 5.5 "So sánh với định mức tiêu hao năng lượng".

- SEC thực tế: ưu tiên ô nhập tay; sau đó tính từ sản lượng quy đổi, điện (kWh), nhiệt (MJ) của dòng đó (không dùng nhiệt thì nhập 0). Chỉ tự lấy từ Excel DLNL khi định mức tính toàn cơ sở, hồ sơ có đúng một dòng, không cần quy đổi sản phẩm, đủ 12 tháng, đơn vị đổi được và thông tư có hệ số cho mọi nhiên liệu. Thiếu gì thì báo ở phần còn thiếu.
- Định mức nhập tay thắng số tra. Ngành nhựa phải nhập tay.
- Năm ngoài giai đoạn của định mức, hoặc ngành hoá chất (nguồn thứ cấp): chỉ đánh giá "Tham khảo".
- Ngành chưa có định mức hoặc chưa chọn: báo cáo dẫn bảng trung bình năm phía trên và nêu mức thay đổi giữa hai năm của từng dạng.
- AI chỉ gợi ý tên sản phẩm ở mục cần xem, không tự nhập định mức.

## Một số mục báo cáo tự dựng

- Excel DLNL thiếu bảng mức sử dụng của nhiên liệu chính (từ 5% tổng TOE) thì báo cáo tự dựng mức sử dụng, đường cơ sở và bảng tổng hợp trung bình năm. Một dạng thiếu hệ số TOE (vd hơi nước mua ngoài) thì tỷ trọng lấy phần còn lại của tổng TOE trong Excel.
- Mức sử dụng trung bình năm = tổng năng lượng / tổng sản lượng (không lấy trung bình cộng các tháng); lệch Excel trên 1% thì có cảnh báo.
- Ngày báo cáo từ 01/6/2026: mục 5.1.1 dẫn QCVN 26:2025/BCT và in bảng giới hạn chất lượng điện.
- Công suất đọc từ ảnh hoặc Excel KEW lệch trên 20% so với trung bình INPS: hồ sơ lấy số INPS và cảnh báo mỗi lần xuất; sửa ở bảng thiết bị nếu không đúng.
- Bảng tổn thất máy biến áp của KEW được điền TTKT, TTCT khi tên máy khớp bảng "Máy biến áp" của hồ sơ.
- Thiết bị có thêm các ô tuỳ chọn áp suất làm việc, năng suất, tình trạng.

## Bệnh viện và tòa nhà

- **Từ ngữ:** phần sinh sẵn đổi chữ kiểu nhà máy theo ngành ("sản lượng" thành "số lượt khám
  chữa bệnh" hoặc "quy mô hoạt động"; đơn vị thật lấy theo Excel). Chữ người dùng nhập, tên
  riêng và chữ từ Excel được giữ nguyên. Đoạn AI đã viết từ trước có thể bị báo cần chạy lại `viet`.
- **Nhóm giá điện** (mục 5.3): bệnh viện theo nhóm bệnh viện, trường học; tòa nhà theo nhóm kinh
  doanh. Ghi đè bằng `thong_tin_chung.nhom_gia_dien`: `san_xuat`, `benh_vien`, `hcsn`,
  `kinh_doanh`. Biết điện áp vào của máy biến áp thì chỉ in dòng đúng cấp. Khách sạn từ QĐ
  1279/QĐ-BCT có giá riêng, chưa có trong `evn_tariff.json`, phải tự kiểm tra.
- **Mức sử dụng quá nhỏ:** TOE trên một đơn vị trung bình dưới 0,01 thì in TOE/nghìn đơn vị.

## Cảnh báo
- Văn bản pháp lý chưa đối chiếu ngày hiệu lực: soát với văn bản gốc trước khi phát hành.
- Khớp cân bằng dưới 80%: soát công suất, giờ vận hành, bổ sung thiết bị.
- Hệ số phát thải Excel khác hệ số hiện hành: số trong Excel được giữ nguyên, tự quyết có sửa Excel không.
- Tên, năm cơ sở, tổng điện lệch giữa hồ sơ, DLNL, GP: báo cáo dùng tên trong hồ sơ, không sửa số.

## Giới hạn
- Không có Microsoft Word thì mục lục chưa có số trang; mở bằng Word và cập nhật trường (Ctrl+A, F9).
- Nhận xét KEW chèn nguyên văn. Bảng KEW khổ ngang được thu về khổ dọc, chữ trong bảng 9 pt.
- Phần DLNL của bệnh viện, tòa nhà còn thuật ngữ "sản xuất", "sản lượng sản phẩm".

# Hướng dẫn module KTNL - Báo cáo kiểm toán năng lượng

Module `ktnl` sinh hai phần Word của báo cáo kiểm toán năng lượng, **kèm file Excel
tính toán** cho từng phần, từ hai file Excel đang dùng:

- **Dữ liệu năng lượng (DLNL)**: mục nguyên liệu/sản phẩm, giá năng lượng, tiêu thụ
  từng dạng năng lượng, quy đổi TOE, nước, chi phí, mức sử dụng, đường cơ sở.
- **Giải pháp tiết kiệm năng lượng (GP-TKNL)**: danh sách giải pháp, nội dung chi tiết
  từng giải pháp, kết luận và kiến nghị phân theo nhóm I/II/III.

Giao diện: tab **Kiểm toán năng lượng** trên dashboard, hoặc mở trực tiếp
`http://localhost:5525/ktnl`.

---

## 1. Cấu trúc code

```
modules/ktnl/
├── ktnl_api.py        Blueprint Flask: /api/ktnl/...
├── vnnum.py           Định dạng số kiểu Việt Nam, chuẩn hoá chuỗi
├── docx_kit.py        Bộ dựng Word: bảng, hình, caption SEQ, style
├── loader_dlnl.py     Đọc file Excel dữ liệu năng lượng
├── loader_gp.py       Đọc file Excel giải pháp
├── calc.py            Đường cơ sở, tỷ trọng, tổng hợp theo kỳ
├── finance.py         NPV, IRR, B/C, thời gian hoàn vốn
├── charts.py          Vẽ biểu đồ bằng matplotlib
├── remarks.py         Mẫu câu nhận xét
├── review.py          Bản nháp để duyệt: văn bản thuần, áp bản sửa, kiểm tra số lạ
├── ai_assist.py       Prompt và gọi AI (tuỳ chọn, tắt mặc định)
├── gen_dlnl.py        Sinh Word phần dữ liệu năng lượng
├── gen_gp.py          Sinh Word phần giải pháp (có chọn giải pháp, đánh số lại)
├── gp_workbook.py     Tạo file Excel nhập số liệu theo các giải pháp đã chọn
├── noi_vi.py          Giải pháp nội vi cố định (GP1)
├── catalog.py         Danh mục giải pháp thư viện, ghép tên giải pháp với mẫu
├── narrative.py       Nội dung mô tả hiện trạng/đề xuất của thư viện, ghi vào Word
├── word_post.py       Cập nhật trường, mục lục và xuất PDF bằng Word COM
├── xlsx_kit.py        Bộ dựng Excel: kiểu ô đầu vào/công thức/đối chiếu, tiêu đề bảng
├── xlsx_template.py   Sinh file Excel mẫu DLNL và GP (khớp bộ đọc, không công thức)
├── xlsx_dlnl.py       Sinh Excel tính toán phần dữ liệu năng lượng
└── xlsx_gp.py         Sinh Excel tính toán phần giải pháp (dòng tiền, NPV, IRR, B/C)

static/ktnl-template/base.docx   File nền chứa style và khổ trang của báo cáo
static/ktnl-template/gp_catalog.json    Danh mục giải pháp (tools/build_catalog.py)
static/ktnl-template/gp_narrative.json  Mô tả hiện trạng/đề xuất (tools/build_narratives.py)
static/ktnl-template/gp_calc.xlsx, gp_calc.json  Sheet tính toán của từng giải pháp và cấu hình ô
static/ktnl-template/gp_noi_vi.json, noi_vi/     Nguyên văn và hình của GP1 nội vi
static/ktnl-template/noi_vi_rieng/               Hình GP1 người dùng tự chép vào (không commit)
static/js/ktnl_handler.js        Giao diện phía trình duyệt
templates/components/workspaces/ktnl.html
```

Phụ thuộc thêm so với các module khác: `matplotlib` (đã thêm vào `requirements.txt`).

---

## 2. API

| Endpoint | Phương thức | Mô tả |
| --- | --- | --- |
| `/api/ktnl/health` | GET | Kiểm tra module, file nền và Word COM |
| `/api/ktnl/inspect` | POST | Đọc thử file Excel, trả tóm tắt và cảnh báo |
| `/api/ktnl/generate-dlnl` | POST | Sinh phần dữ liệu năng lượng: ZIP gồm Word + Excel tính toán |
| `/api/ktnl/generate-gp` | POST | Sinh phần giải pháp: ZIP gồm Word + Excel tính toán |
| `/api/ktnl/generate-all` | POST | Sinh cả hai phần, trả về một ZIP gồm 2 file Word và 2 file Excel |
| `/api/ktnl/gp-workbook` | POST | JSON `{ids, company?}`: tải file Excel nhập số liệu (tối đa 120 giải pháp; GP nội vi luôn có) |
| `/api/ktnl/draft` | POST | Cùng form với `generate-*` và `kind`=`dlnl`/`gp`: trả `{kind, company, warnings, sections}` (mỗi mục có `id, group, title, text, facts, source, sig`) |
| `/api/ktnl/check-numbers` | POST | JSON `{text, original, facts}`: trả các số không có trong dữ liệu |
| `/api/ktnl/ai/rewrite` | POST | JSON `{title, text, original, facts, instruction}`: AI viết lại (503 nếu chưa bật, 502 nếu dịch vụ lỗi) |
| `/api/ktnl/ai/settings` | GET | Chỉ từ máy chạy app. Cài đặt AI đang dùng `{url, model, has_key, source, host}`, không trả khoá |
| `/api/ktnl/ai/settings` | POST | Chỉ từ máy chạy app. JSON `{url, key, model}`: lưu cài đặt; `key` rỗng là giữ khoá cũ nếu địa chỉ gốc không đổi |
| `/api/ktnl/ai/settings` | DELETE | Chỉ từ máy chạy app. Xoá cài đặt đã lưu (gửi `Content-Type: application/json`) |
| `/api/ktnl/ai/models` | POST | Chỉ từ máy chạy app. JSON `{url, key}`: trả `{models}` của dịch vụ |
| `/api/ktnl/template/<kind>` | GET | Tải file Excel mẫu: `kind` = `dlnl` (`Mau DLNL.xlsx`) hoặc `gp` (`Mau GP TKNL.xlsx`); giá trị khác trả 404 kèm `error` |

Các endpoint `generate-*` mặc định trả ZIP; gửi header `X-PLT-Archive: rar` thì nhận RAR (trang web gửi header này khi chọn loại file nén RAR). Máy chủ không tạo được RAR thì vẫn trả ZIP kèm header `X-PLT-Archive-Fallback`.

Tham số form chính:

| Tên | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `file` / `dlnl` / `gp` | - | File Excel tải lên |
| `kind` | `dlnl` | Loại file khi gọi `/inspect`: `dlnl` hoặc `gp` |
| `chapter_material` | 3 | Chương chứa mục nguyên liệu, sản phẩm |
| `chapter_energy` | 5 | Chương chứa các mục năng lượng |
| `chapter` | 7 | Chương chứa các giải pháp |
| `include_summary` | 1 | Sinh kèm bảng tổng hợp cho chương mở đầu |
| `photo_slots` | 0 | Số khung ảnh trống sinh cho mỗi giải pháp |
| `slots` | - | File RAR hoặc ZIP chứa nội dung hiện trạng/đề xuất |
| `base_year_toe` | - | Tổng tiêu thụ năng lượng năm cơ sở (TOE) dùng cho kết luận |
| `update_fields` | 1 | Dùng Word cập nhật trường và mục lục sau khi sinh (`0` để tắt); máy không có Word hoặc Word lỗi thì vẫn trả file đã sinh |
| `with_excel` | 1 | Kèm file Excel tính toán; `0` thì `/generate-dlnl` và `/generate-gp` trả về riêng file Word |
| `sec_term` | - | Đã bỏ; gửi giá trị nào cũng bị bỏ qua, mục 5.5 luôn dùng "Mức sử dụng" |
| `include_tariff` | 1 | Chèn bảng biểu giá điện EVN và ghi chú khung giờ vào mục Giá năng lượng |
| `edits` | - | JSON `{id: {text?, approved?, sig?}}` cho `generate-dlnl`, `generate-gp`, `generate-all` (xem mục 2A) |

Số mục suy theo số chương (GP: `{ch}.1/.2/.3`; DLNL: `{ch nguyên liệu}.2`, `{ch năng lượng}.3/.4/.5`)
trừ khi gửi `section_*`. Số chương nhận 1..20, `photo_slots` 0..20.

---

## 2A. Xem, sửa và duyệt nội dung

1. Chọn file, bấm **Xem và sửa nội dung**: danh sách gồm các đoạn "Nhận xét" (DLNL) hoặc hiện
   trạng, đề xuất, đánh giá hiệu quả đầu tư của từng giải pháp (GP), kèm số liệu nguồn.
2. Sửa nội dung, đánh dấu **Đã duyệt** nếu muốn. Số không có trong dữ liệu được cảnh báo, không chặn.
3. Tạo Word như thường: các mục đã sửa hoặc đã duyệt được gửi kèm. Không duyệt vẫn xuất được.

Quy tắc của `edits`: `text` thay nội dung mục (ưu tiên hơn file nén nội dung và thư viện); `text`
rỗng thì bỏ cả đoạn; `approved` bỏ tô vàng nội dung thư viện (khung nhắc vẫn vàng); mục lạ hoặc
`sig` cũ bị bỏ qua, cảnh báo trả về ở header `X-Ktnl-Edit-Warnings` (JSON, mã hoá URL).
Tối đa 500 mục, mỗi mục 20.000 ký tự. Bản sửa dở được lưu trong trình duyệt theo tên, kích thước
và thời điểm sửa của file.

- Báo cáo chỉ gồm giải pháp thư viện (không có file GP): bản sửa lưu từ trước không tự áp, chỉ hiện
  thành đề xuất *Bản bạn sửa ở báo cáo trước*. Nút × bỏ file xoá luôn bản lưu này.
- Có bản sửa đã lưu mà chưa mở nháp thì khi xuất Word có lời nhắc ở dòng trạng thái.
- Mục có bản gốc dài hơn 20.000 ký tự không sửa được trên web.

Cú pháp văn bản (dùng cả cho file trong file nén nội dung):

| Viết | Thành |
| --- | --- |
| Các dòng liền nhau, cách đoạn khác một dòng trống | Đoạn văn |
| `- ý` | Gạch đầu dòng |
| `## Tiêu đề` | Tiêu đề phụ |
| `[Nội dung cần bổ sung]` (riêng một dòng) | Khung nhắc tô vàng |
| `[[BẢNG 1: tên]]` | Vị trí bảng của thư viện; xoá dòng này thì không in bảng |

### Bật nhờ AI viết lại

Mặc định tắt. Nút **Nhờ AI viết lại** chỉ hiện khi đã cấu hình dịch vụ (trong app hoặc bằng biến
môi trường), dùng dịch vụ nào hỗ trợ giao thức Chat Completions cũng được. Ví dụ:

| Dịch vụ | Địa chỉ |
| --- | --- |
| Google Gemini | `https://generativelanguage.googleapis.com/v1beta/openai` |
| OpenAI | `https://api.openai.com/v1` |

**Cách 1: nhập trong app.** Trên chính máy chạy app, mở `http://localhost:5525` (mở bằng địa chỉ
IP của máy thì bị từ chối), bấm **Cài đặt AI**, chọn dịch vụ, nhập khoá, chọn mô hình (nút **Lấy
danh sách mô hình**) rồi **Lưu**. Có hiệu lực ngay, không phải khởi động lại.

- File lưu: Windows `%LOCALAPPDATA%\plt-process\ktnl_ai.json`, máy khác
  `~/.config/plt-process/ktnl_ai.json`. Khoá lưu dạng chữ thường, không mã hoá.
- Cài đặt trong app được ưu tiên hơn biến môi trường; **Xoá khoá đã lưu** thì quay về biến môi trường.
- Máy khác trong mạng không xem hay đổi được cài đặt, nhưng vẫn dùng được nút **Nhờ AI viết lại**.
  Trang đang mở ở máy khác vẫn ghi tên dịch vụ cũ cho tới khi tải lại, trong khi nội dung đã đi tới
  dịch vụ mới.

**Cách 2: biến môi trường** (đủ cả ba):

```
setx PLT_KTNL_AI_URL <địa chỉ ở bảng trên>
setx PLT_KTNL_AI_KEY <khoá API>
setx PLT_KTNL_AI_MODEL <tên mô hình của dịch vụ>
```

Đóng cửa sổ lệnh, mở lại rồi chạy `START.cmd`. Địa chỉ phải là `https` (trừ mô hình chạy ngay trên máy).

**Lưu ý:** bấm nút này sẽ gửi nội dung và số liệu khách hàng của mục đó tới dịch vụ đã chọn, trong
khi máy chủ không có đăng nhập. Gemini gói miễn phí dùng nội dung gửi lên để cải thiện sản phẩm và có
thể có người đọc, nên dùng khoá trả phí. Kết quả AI không tự áp dụng.

---

## 3. File Excel đầu vào

### 3.1. Dữ liệu năng lượng

Giữ nguyên biểu mẫu hiện tại. Bộ đọc định vị theo nhãn trong ô chứ không theo số
dòng cố định, nên thêm hoặc bớt dòng vẫn đọc được.

| Sheet | Nội dung được đọc |
| --- | --- |
| `01-Information` | Hệ số nhiệt trị, CO₂, TOE, số ngày hoạt động |
| `02-Materials` | Danh mục nguyên liệu và lượng tiêu thụ theo kỳ |
| `04-Product` | Sản lượng theo tháng và danh mục sản phẩm |
| `06-3 Prices` | Điện ba giá theo tháng: lượng và chi phí từng khung giờ |
| `07-Energy` | Tiêu thụ từng dạng năng lượng, TOE, giá, chi phí, tổng hợp |
| `09-Consumption rate` | Mức sử dụng từng dạng năng lượng (đọc được cả file ghi "suất tiêu hao") |
| `10-Baseline` | Dữ liệu dựng đường cơ sở |

Yêu cầu:

- Nhãn kỳ ghi dạng `Năm 2025` hoặc `01-08/2026`, `T1-T8/2026`. Các cách viết khác
  nhau của cùng một kỳ được quy về một nhãn chuẩn.
- Tháng chưa có số liệu để trống hoặc ghi `-`; công cụ tự hiển thị dấu gạch ngang
  và chỉ cộng các tháng có số liệu.
- Các sheet ghi nhãn khác nhau cho cùng một năm (ví dụ `Năm 2026` và `01 - 09/2026`) được gộp
  vào kỳ của báo cáo, kèm cảnh báo. Số đã có ở kỳ đích không bị ghi đè.
- Kỳ mới nhất ghi đủ năm nhưng mọi nguồn (điện, TOE, sản lượng) đều chưa đến tháng 12 được đổi
  thành kỳ dở dang (`01 - 09/2026`), không dùng làm năm cơ sở. Nhãn kỳ dở dang lệch với số liệu
  cũng được đổi theo số liệu. Tháng cuối lấy theo điện ba giá, không có thì bảng điện, TOE, sản lượng.
- Nhận xét theo năm bỏ qua các năm đầu chưa có số liệu (trống hoặc 0).
- Kỳ dở dang bắt đầu từ tháng 1 (`01 - 09/2025`, `01 - 12/2025`) mà số liệu đủ đến tháng 12 được coi
  là đủ năm (`Năm 2025`).
- Số liệu tháng nằm ngoài kỳ dở dang không vào biểu đồ và bảng tháng, có cảnh báo; các bảng cộng
  sẵn theo kỳ (chi phí, giá, tổng, quy đổi TOE) có thể đã gồm cả các tháng này.
- Đường cơ sở lấy đúng các cặp điểm có cả sản lượng và năng lượng, giống cách Excel
  vẽ đường xu thế trên đồ thị phân tán. Muốn loại một tháng khỏi đường cơ sở thì xoá
  giá trị năng lượng của tháng đó trong sheet `10-Baseline`. Ngoài ra công cụ tự loại
  điểm khi R² thấp, xem mục 4.1.

### File mẫu

Tab DLNL có nút **Tải mẫu Excel DLNL**. Mẫu GP kiểu cũ chỉ còn qua API
(`GET /api/ktnl/template/<dlnl|gp>`); phần GP trên giao diện dùng file nhập số liệu (mục 3.2). File mẫu do `xlsx_template.py` sinh bằng code,
bố cục khớp bộ đọc nên nạp lại không phát sinh cảnh báo và sinh được báo cáo ngay.

- Sheet đầu tiên `Hướng dẫn` giải thích từng sheet, nhãn kỳ, ô nhãn mốc (nền xám hoặc
  in đậm, không đổi chữ), ô nhập số (nền vàng), cách thêm dòng/sheet; bản GP giải thích
  thêm nhóm 1/2/3, cách đặt tên sheet `N-...` và giải pháp quản lý không có sheet riêng.
- Số liệu là số giả định (DLNL: `Năm 2024`, `Năm 2025`, `01-08/2026`), mọi ô là giá trị
  thuần, không có công thức. Thay bằng số liệu thực trước khi dùng.

### 3.2. Giải pháp tiết kiệm năng lượng

**File nhập số liệu (cách dùng trên giao diện).** Chọn giải pháp, bấm **Tải file Excel nhập số
liệu**. File có `Hướng dẫn`, `Thong tin chung`, `Tong hop` (công thức liên kết), `1 - GP noi vi`,
mỗi giải pháp một sheet và sheet ẩn `_PLT`.

- Ô nền vàng là ô cần nhập hoặc thay số (rê chuột xem ví dụ); ô vàng không dùng thì nhập 0.
- Nhập xong bấm **Lưu bằng Excel** rồi nạp lại. Ô bắt buộc còn trống được cảnh báo, số tính từ ô
  đó để trống chứ không in thành 0. Bảng phụ còn nguyên số ví dụ cũng được cảnh báo; chỉ
  thay một phần thì cảnh báo "còn X/Y ô giữ số ví dụ". Xoá trống ô vàng có sẵn số ví dụ hoặc ô
  có sẵn giá trị giả định cũng được coi là ô còn trống.
- Đổi tên, xoá, thêm sheet vẫn đọc được: ghép theo `_PLT`, không đoán theo số.

**GP1 nội vi.** Mọi báo cáo GP có giải pháp nội vi là số 1 với nguyên văn cố định, chỉ thay số
(1% điện năm cơ sở, đầu tư 200 triệu VNĐ). File cũ có giải pháp tên chứa "nội vi" thì dùng số của
nó; không có thì tự thêm từ điện năm cơ sở và giá điện, thiếu số thì để khung nhắc. Hình lấy từ
`noi_vi/` rồi `noi_vi_rieng/` (tự chép vào: `04_giam_sat_nl.png`, `05_giam_sat_dien.png`,
`06_do_dem_1..3.png`, `07_phan_mem.png`, `08_bao_cao.png`).

**File dự án kiểu cũ** (không có `_PLT`) vẫn đọc theo bảng dưới.

| Sheet | Nội dung được đọc |
| --- | --- |
| `Thong tin chung` | Giá điện, lượng tiêu thụ năm cơ sở, hệ số quy đổi |
| `Tong hop` | Danh sách giải pháp, nhóm, tiết kiệm, đầu tư, hoàn vốn, tiến độ |
| Mỗi sheet giải pháp | Bảng thông số kỹ thuật, bảng chi phí đầu tư, bảng chỉ tiêu kinh tế |

Yêu cầu:

- Cột của bảng `Tong hop` được dò theo tiêu đề (hai hàng, cột `TT` hoặc `STT`): điện, TOE, CO2,
  đầu tư, tiết kiệm chi phí, hoàn vốn. Thiếu cột nào thì chỉ tiêu đó để trống và có cảnh báo;
  không nhận ra tiêu đề nào thì đọc theo vị trí D..I. Cột nhiên liệu không trình bày riêng.
- Tên sheet giải pháp nên bắt đầu bằng số thứ tự, ví dụ `4-BT MNK`, `7 - Thay dây curoa`.
- Ghép sheet theo số liệu trước: sheet có cả tổng đầu tư và tiết kiệm chi phí khớp (1%) với dòng
  trong `Tong hop` được ghép, kể cả khi số ở tên sheet khác hoặc sheet đang ẩn (có cảnh báo).
  Giải pháp còn lại ghép với sheet hiện cùng số TT. Mỗi sheet chỉ thuộc một giải pháp.
- Thời gian hoàn vốn ghi theo năm hoặc tháng đều được; công cụ đối chiếu với đầu tư / tiết kiệm,
  không đối chiếu được thì theo đơn vị ở tiêu đề cột.
- Ô số TT bị lỗi công thức (`#REF!`…) mà dòng vẫn có tên và số liệu thì được đánh số tạm.
  Số tạm không dùng để ghép sheet: giải pháp đó chỉ ghép được theo số liệu.
- Giải pháp quản lý (tên có `quản lý`, `nội vi`, `đào tạo`, `nhận thức`, `bảo dưỡng`, hoặc dạng "tắt … khi không …") không cần
  sheet riêng. Tên có dấu hiệu đầu tư thiết bị (`BMS`, `EMS`, `SCADA`, `hệ thống quản lý`, `phần mềm`,
  `lắp đặt`, `thay thế`, `đầu tư`) không tính là giải pháp quản lý, dù có các chữ trên. Giải pháp khác có số liệu mà không ghép được sheet thì có cảnh báo; Word chỉ có
  bảng kinh tế lấy từ `Tong hop` và khung nhắc bổ sung bảng tính kỹ thuật.
- Bảng tiến độ ghép theo tên giải pháp trước, sau đó theo số TT.
- Cột đầu tiên bên trái bảng tổng hợp là **nhóm** (1, 2, 3), dùng cho mục kiến nghị
  Nhóm I/II/III. Giải pháp chưa phân nhóm sẽ bị cảnh báo.
- Bảng trong sheet giải pháp nhận dạng theo tên cột: `TT`, `THÔNG SỐ`, `ĐƠN VỊ`,
  `GIÁ TRỊ` cho bảng kỹ thuật và kinh tế; `THIẾT BỊ`, `SỐ LƯỢNG`, `ĐƠN GIÁ`,
  `THÀNH TIỀN` cho bảng chi phí. Cột phụ như `CÔNG THỨC`, `KÝ HIỆU`, `GHI CHÚ`
  được bỏ qua khi đưa vào Word.
- Bảng kỹ thuật nhiều vị trí: dòng ngay dưới tiêu đề để trống `TT`, `THÔNG SỐ`,
  `ĐƠN VỊ` và ghi nhãn (`Máy 1`, `Máy 2`, `TỔNG`, tối đa 8 cột liền nhau) từ cột
  `GIÁ TRỊ`; Word và Excel kèm theo hiện đủ các cột. Trong file Excel tải về, ô
  xám nhạt là chưa đủ số liệu, sẽ tự tính khi điền xong.
- Hàng nhãn nhóm (`Thông tin vận hành`, `Thông tin hiện trạng`…) nhận biết bằng việc
  không có số thứ tự và không có đơn vị.
- Bảng dòng tiền chi tiết cuối sheet không được đưa vào báo cáo.

---

## 3A. Thư viện giải pháp mẫu

Module kèm một danh mục giải pháp dựng sẵn từ thư viện Excel của phòng kỹ thuật
(thư mục `04 - GP TKNL`), lưu ở `static/ktnl-template/gp_catalog.json`:
**96 giải pháp Excel thuộc 9 nhóm** (cộng 1 giải pháp chỉ có file mô tả), tổng cộng 1.536 thông số trong đó 677 thông số cần
khảo sát nhập tay.

Ba giải pháp lọc sóng hài (GP52, GP53, GP54) chỉ tính phần tổn thất I²R trên cáp và cuộn dây máy biến áp
giảm được theo (1 + THDi sau²) / (1 + THDi trước²), trừ công suất tổn hao của bộ lọc; không tính tổn thất xoáy tăng
theo bậc hài và không dùng THDu, nên mức tiết kiệm nhỏ và NPV có thể âm.

| Nhóm | Mã | Số giải pháp |
| --- | --- | --- |
| Hệ thống khí nén | `khi-nen` | 15 |
| Hệ thống bơm | `bom` | 12 |
| Quạt và máy thổi khí | `quat` | 8 |
| Hệ thống nhiệt | `nhiet` | 17 |
| Hệ thống lạnh và điều hòa | `lanh` | 14 |
| Hệ thống chiếu sáng | `chieu-sang` | 5 |
| Hệ thống điện | `dien` | 9 |
| Năng lượng mặt trời | `nlmt` | 5 |
| Giải pháp khác | `khac` | 11 |

Hai mươi chín giải pháp bổ sung (bảng tính dùng chung một khuôn):

| Sheet | Nhóm | Giải pháp |
| --- | --- | --- |
| GP68 | Năng lượng mặt trời | Lắp hệ thống điện mặt trời mái nhà để tự sử dụng cho sản xuất |
| GP69 | Hệ thống điện | Lắp hệ thống lưu trữ điện để chuyển điện giờ thấp điểm sang dùng giờ cao điểm |
| GP70 | Hệ thống khí nén | Thu hồi nhiệt thải máy nén khí để gia nhiệt nước nóng |
| GP71 | Hệ thống khí nén | Thay máy nén khí cũ bằng máy nén khí hai cấp nén điều khiển tốc độ |
| GP72 | Hệ thống khí nén | Thay van xả nước ngưng hẹn giờ bằng van xả tự động không tổn thất khí |
| GP73 | Hệ thống nhiệt | Kiểm tra định kỳ và thay thế bẫy hơi bị rò |
| GP74 | Hệ thống nhiệt | Thu hồi nhiệt nước xả đáy lò hơi để gia nhiệt nước cấp |
| GP75 | Hệ thống nhiệt | Chuyển nhiên liệu lò hơi từ than sang sinh khối |
| GP76 | Hệ thống lạnh và điều hòa | Điều chỉnh nâng nhiệt độ nước lạnh Chiller theo phụ tải |
| GP77 | Hệ thống lạnh và điều hòa | Thay Chiller cũ bằng Chiller hiệu suất cao |
| GP78 | Hệ thống điện | Thay máy biến áp cũ bằng máy biến áp tổn hao thấp |
| GP79 | Hệ thống chiếu sáng | Thay đèn cao áp nhà xưởng bằng đèn LED kết hợp cảm biến |
| GP80 | Hệ thống điện | Xây dựng hệ thống quản lý năng lượng kết hợp giám sát điện năng trực tuyến |
| GP81 | Quạt và máy thổi khí | Thay máy thổi khí bể xử lý nước thải bằng máy thổi khí hiệu suất cao điều khiển theo oxy hòa tan |
| GP82 | Giải pháp khác | Thay xe nâng dầu bằng xe nâng điện |
| GP83 | Hệ thống nhiệt | Thay thế gia nhiệt điện trở bằng gia nhiệt cảm ứng điện từ cho máy đùn, máy ép nhựa |
| GP84 | Hệ thống nhiệt | Sử dụng bơm nhiệt cấp nước nóng thay thế lò đun nước đốt dầu |
| GP85 | Hệ thống nhiệt | Chuyển sang đun nước nóng bằng điện vào giờ thấp điểm thay thế lò đốt dầu |
| GP86 | Hệ thống lạnh và điều hòa | Lắp hệ thống phun sương làm mát dàn nóng điều hòa vào mùa nóng |
| GP87 | Hệ thống chiếu sáng | Cải tạo chiếu sáng theo thiết kế mô phỏng độ rọi kết hợp chuyển sang đèn LED |
| GP88 | Hệ thống chiếu sáng | Lắp ống dẫn sáng tự nhiên cho khu vực sản xuất không có cửa lấy sáng |
| GP89 | Quạt và máy thổi khí | Lắp biến tần điều chỉnh tốc độ quạt tháp giải nhiệt theo nhiệt độ nước |
| GP90 | Năng lượng mặt trời | Thay đèn chiếu sáng ngoài trời bằng đèn năng lượng mặt trời |
| GP91 | Quạt và máy thổi khí | Lắp biến tần điều khiển máy thổi khí xử lý nước thải theo oxy hòa tan |
| GP92 | Năng lượng mặt trời | Lắp hệ thống đun nước nóng bằng năng lượng mặt trời thay thế bình đun điện |
| GP93 | Hệ thống lạnh và điều hòa | Điều khiển hạ áp suất ngưng tụ của hệ thống lạnh công nghiệp theo thời tiết |
| GP94 | Hệ thống lạnh và điều hòa | Lắp biến tần cho máy nén lạnh trục vít thay điều chỉnh bằng van trượt |
| GP95 | Hệ thống lạnh và điều hòa | Thu hồi nhiệt thải máy nén lạnh để gia nhiệt nước nóng |
| GP96 | Hệ thống lạnh và điều hòa | Điều khiển xả băng dàn lạnh theo nhu cầu thay cho hẹn giờ cố định |

Nhóm này không có file mẫu gốc trong thư viện Excel (`file` để trống), nên chạy lại
`tools/build_catalog.py` sẽ làm mất chúng.

Mỗi mục trong danh mục ghi: tên giải pháp, nhóm, danh sách thông số theo từng khối
(kèm đơn vị, giá trị mẫu và đánh dấu thông số nào phải nhập tay, thông số nào Excel
tự tính), hạng mục đầu tư thường có, tuổi thọ và hệ số chiết khấu mặc định, đường
dẫn tới file mẫu trong thư viện.

### Dựng lại danh mục khi thư viện thay đổi

```
python tools/build_catalog.py "<đường dẫn thư mục 04 - GP TKNL>" static/ktnl-template/gp_catalog.json
```

Script tự nhận dạng sheet tính toán trong từng file mẫu, bỏ qua sheet dữ liệu chung
và sheet tổng hợp. Thông số nào trong ô là công thức thì được coi là giá trị tính ra;
ô hằng số là thông số cần nhập.

### Ghép giải pháp của dự án với thư viện

Khi đọc file giải pháp của một dự án, công cụ ghép tên từng giải pháp với danh mục
theo tỷ lệ từ khoá trùng nhau, có cộng điểm khi nhóm đoán từ tên khớp với nhóm của
mục. Kết quả ghép được dùng để:

- Điền sẵn cột **Vị trí thực hiện** trong Bảng 7.1 nếu file Excel chưa ghi.
- Ghi nguồn tham khảo vào khung nhắc nội dung, ví dụ
  `[Mô tả hiện trạng của giải pháp số 4 — tham khảo thư viện: 01 - Compressed air systems/08 - BT cho 1 MNK]`,
  để kiểm toán viên mở đúng file mẫu mà lấy nội dung.
- Hiển thị trong bảng kiểm tra dữ liệu, kèm cảnh báo *chưa chắc* khi điểm ghép thấp.

Tắt tính năng này bằng tham số `use_catalog=0` khi gọi `/api/ktnl/generate-gp`.

### API

| Endpoint | Mô tả |
| --- | --- |
| `GET /api/ktnl/catalog?q=&category=` | Tra cứu danh mục theo từ khoá và nhóm |
| `GET /api/ktnl/catalog/<id>` | Chi tiết một giải pháp mẫu: thông số cần khảo sát, đoạn mô tả mẫu |
| `POST /api/ktnl/match` | Ghép một danh sách tên giải pháp với danh mục |

### 3B. Mô tả hiện trạng và đề xuất lấy từ thư viện

Các file `.doc` mô tả giải pháp được chuyển sang `.md` (thư mục `04 - GP TKNL\MD-doc`)
rồi trích thành `static/ktnl-template/gp_narrative.json`:

```
python tools/build_narratives.py "<đường dẫn MD-doc>" static/ktnl-template/gp_catalog.json static/ktnl-template/gp_narrative.json
```

- Chỉ lấy mục **a) Hiện trạng** và **b) Đề xuất giải pháp**. Bảng tính toán và chỉ tiêu kinh
  tế do công cụ sinh từ file Excel của dự án nên không lấy từ file mô tả.
- Giữ đoạn văn, gạch đầu dòng, tiêu đề phụ và bảng tra tham khảo (đánh số lại bằng trường SEQ).
  **Không lấy ảnh** và bỏ caption ảnh. Công thức dạng ảnh được thay bằng khung nhắc
  `[Chèn công thức: …]`.
- 65 file khớp tên với giải pháp có Excel mẫu; 7 file mô tả không có Excel mẫu gốc.
  Sáu mục trong đó nay có bảng tính GP83 đến GP88, mục còn lại mang nhãn *chỉ có mô tả*. Ba file báo cáo đầy đủ (`03 - Tang cuong Cs tu nhien`,
  `05 - Dung Biogas lam nhien lieu dot`, `10 - Duong dan khi nong ra ngoai mt`) được cắt đúng mục
  giải pháp theo tên; riêng file 10 không chứa giải pháp cùng tên nên bị bỏ qua.
  File `00 - BC KTNL`, `Mau.md` và file ghi *Chua xong* bị bỏ qua.
- Giải pháp nào không tìm được mốc a)/b) thì lấy phần trước mục tính toán làm hiện trạng;
  file không có mốc b) mà phần hiện trạng dài thì tự tách phần đề xuất, có ghi chú trong
  cờ cảnh báo của mục đó.

**Độ tin cậy khi ghép.** Nội dung chỉ tự điền khi điểm ghép từ **0,55** trở lên (tên giải pháp
trong Excel so với tên sheet và tên trong file mô tả). Dưới ngưỡng, giao diện để *không dùng*
và liệt kê các mẫu gần nhất để bạn chọn tay; chèn nhầm nội dung tệ hơn để trống.

**Nội dung thư viện viết cho công trình khác**, có số liệu và tên thiết bị riêng, nên trước khi
chèn công cụ đưa về báo cáo đang sinh (`modules/ktnl/localize.py`):

- Tên giải pháp mẫu (trong ngoặc kép) được thay bằng tên giải pháp của báo cáo; "Công ty TNHH/Cổ
  phần …" thay bằng tên công ty của báo cáo.
- Câu còn dính mã thiết bị (M2CWPR-U101, AHU13…), danh sách số hiệu ("Chiller 01, 02, 06", "trạm
  số 3") hoặc tên công trình (danh sách `SITE_NAMES`) bị bỏ; bảng số liệu của công trình mẫu
  thành khung nhắc.
- **Hiện trạng**: câu "Qua quá trình khảo sát, đơn vị Kiểm toán ghi nhận <hệ thống> tại <Công ty>
  có các thông số vận hành chính: …" (tối đa 6 thông số đầu vào từ bảng tính kỹ thuật), tiếp theo
  "Kết quả kiểm tra thực tế cho thấy …" và các câu nguyên lý không có số liệu của mẫu, cuối cùng
  là khung nhắc bổ sung ảnh hiện trường và kết quả đo.

- **Tên giải pháp** trong danh mục (danh sách thư viện trên giao diện, ô chọn mẫu, tiêu đề giải
  pháp thêm từ thư viện) cũng được bỏ mã/số hiệu thiết bị ngay khi nạp danh mục, ví dụ "Lắp biến
  tần điều khiển cho máy nén khí trạm số 3 cấp cho xưởng C" → "Lắp biến tần điều khiển cho máy
  nén khí". Tên gốc giữ ở trường `source_name`, vẫn tìm kiếm được. Khung xem trước cũng hiện nội
  dung đã lọc.

Khi dựng lại thư viện có thêm tên công trình mới, bổ sung vào `SITE_NAMES`; test
`tests/test_ktnl_localize.py` báo các tên còn sót. Mặc định công cụ vẫn tô nền vàng chữ lấy từ
thư viện để rà soát; bỏ tích *Tô vàng…* nếu không muốn.
Thứ tự ưu tiên cho mỗi mục: file bạn soạn (`gpN_hien_trang.md`, `gpN_de_xuat.md`, N là số thứ tự
trong file Excel) → mô tả thư viện → khung nhắc trống.

### 3C. Chọn giải pháp đưa vào báo cáo

Giao diện GP có 4 bước:

1. **Chọn giải pháp**: tìm, lọc nhóm, tick. GP nội vi luôn đứng đầu. Đổi thứ tự bằng ↑ ↓, bỏ bằng ×.
   Bấm **Tải file Excel nhập số liệu**.
2. **Nạp file Excel đã nhập**: tự kiểm tra, hiện danh sách giải pháp và cảnh báo. Bỏ tick để bớt
   giải pháp, đổi thứ tự, chọn mẫu mô tả (*Tự động*, *Không dùng*, hoặc mẫu gần nhất).
3. **Xem và sửa nội dung** (không bắt buộc).
4. **Tạo Word**: mặc định chương 7, luôn kèm Excel tính toán. Chưa nạp file thì Word chỉ có phần mô tả
   của các giải pháp đã chọn.

Tham số gọi API `POST /api/ktnl/generate-gp`:

| Trường | Ý nghĩa |
| --- | --- |
| `selection` | JSON, ví dụ `[{"src":"excel","index":3,"narr":null},{"src":"library","id":"nlmt-02---dien-mt"}]`. `narr`: null tự chọn, `""` không dùng mẫu, hoặc khoá mẫu. Bỏ trường này để đưa toàn bộ giải pháp trong Excel. |
| `use_library_text` | `1` (mặc định) tự điền hiện trạng và đề xuất từ thư viện |
| `highlight_library` | `1` (mặc định) tô vàng nội dung lấy từ thư viện |

---

## 3D. File Excel tính toán

Mỗi phần Word đi kèm một file `... - Tinh toan.xlsx` dựng bằng công thức, để kiểm toán viên
soát lại số liệu và sửa trực tiếp. Quy ước màu ô:

| Màu nền | Ý nghĩa |
| --- | --- |
| Vàng nhạt | Số liệu đầu vào chép từ file Excel gốc, sửa được |
| Trắng | Công thức, tự tính lại khi đầu vào đổi |
| Xanh nhạt | Số trong file gốc để đối chiếu, không tham gia tính toán |

**Excel dữ liệu năng lượng**

| Sheet | Nội dung |
| --- | --- |
| Tổng quan | Thông tin chung, tổng điện, TOE, chi phí, sản lượng theo kỳ (liên kết), cảnh báo |
| Hệ số | Hệ số TOE, khối lượng riêng, CO₂; hệ số quy đổi k theo đơn vị (kWh, MWh, lít, kg, tấn, m³) |
| Điện 3 giá | Từng kỳ: tổng kWh, tổng chi phí, giá bình quân, tỷ trọng ba khung giờ |
| Năng lượng | Lượng và chi phí từng dạng năng lượng, nước theo tháng; giá bình quân; so với kỳ trước (kỳ dở dang so cùng tháng) |
| TOE | TOE từng dạng = lượng × k, tổng theo tháng, cột *File gốc* và *Chênh lệch* |
| Chi phí - Giá | Chi phí theo kỳ, cơ cấu chi phí, giá bình quân tính lại so với file gốc |
| Sản phẩm | Sản lượng theo tháng, nguyên liệu, sản phẩm |
| Mức sử dụng | Mức sử dụng = năng lượng / sản lượng (tự nhận hệ số nhân như 1.000), trung bình kỳ theo đúng cách file gốc tính |
| Đường cơ sở | `SLOPE`, `INTERCEPT`, `RSQ` trên dữ liệu tháng, đồ thị phân tán có đường xu thế |

**Excel giải pháp tiết kiệm năng lượng** — theo đúng danh sách, thứ tự và số thứ tự đã chọn cho Word:

| Sheet | Nội dung |
| --- | --- |
| Thông tin | Giá điện, hệ số TOE/CO₂ của điện, giả định kinh tế (2% vận hành, tăng 10%/năm, tiết kiệm tăng 5%/năm), TOE năm cơ sở |
| Tổng hợp | Mỗi giải pháp một dòng, liên kết tới sheet giải pháp (bấm để mở); tổng tiết kiệm, đầu tư, hoàn vốn, tỷ lệ tiết kiệm so với năm cơ sở |
| Nhóm | Tổng hợp nhóm I/II/III bằng `COUNTIF`/`SUMIF` |
| GP01, GP02… | Bảng thông số kỹ thuật; bảng chi phí đầu tư (thành tiền = số lượng × đơn giá, tổng `SUM`); thông số kinh tế; dòng tiền 20 năm (năm vượt tuổi thọ tự bằng 0); NPV, IRR, B/C, hoàn vốn giản đơn và có chiết khấu |

Tiết kiệm chi phí, TOE và CO₂ là công thức theo điện tiết kiệm × giá điện / hệ số khi số liệu
gốc khớp quy tắc đó; ngược lại giữ nguyên giá trị gốc làm đầu vào. Giải pháp thêm từ thư viện
chưa có số liệu nên chỉ có một dòng trong *Tổng hợp*.

Khi file gốc ghi thời gian hoàn vốn bằng **năm** dưới nhãn *tháng* (ví dụ 3,49 thay vì 41,9),
sheet giải pháp có dòng ghi chú đỏ và cảnh báo trong sheet *Thông tin*.

Đã đối chiếu bằng cách mở trong Excel và tính lại trên 4 dự án:
không có ô lỗi; TOE tính lại lệch file gốc dưới 10⁻¹¹; đường cơ sở trùng với kết quả công cụ;
NPV, IRR, B/C, hoàn vốn khớp bảng tính gốc.

---

## 3E. Tính giải pháp ngay trong app (không cần Excel)

Từ 1.14.0, công thức của `gp_calc.xlsx` được tính bằng Python (`xlsx_calc.py`, `gp_engine.py`);
nơi gọi (kể cả luồng viết báo cáo bằng AI) chỉ điền ô nhập.

- `GET /api/ktnl/gp-schema`: ô nhập của `Thong tin chung`; `GET /api/ktnl/gp-schema/<mã>`: ô nhập
  của một giải pháp (ô, nhãn, đơn vị, loại `nhap`/`mau`/`giu`, ví dụ).
- `POST /api/ktnl/gp-compute` với `{"selections": [{"id", "nhom", "nhap": {ô: số}}],
  "info": {ô hoặc nhãn: số}, "company", "xlsx"}`. Trả kết quả từng giải pháp (GP nội vi luôn
  đứng đầu); `"xlsx": true` thì trả file Excel đã điền và tính sẵn, nạp lại được như file lưu
  từ Excel.
- Nên gửi số JSON. Chuỗi được đọc theo kiểu Việt: `"1.250"` là 1250, `"1.234,5"` là 1234,5;
  `"0.125"`, `"10.6"` bị báo lỗi. Ô thiếu không được thay bằng ví dụ: kết
  quả phụ thuộc nó là `null`, `du` = false, ô nêu trong `thieu`. Ô loại `mau` không truyền thì
  giữ số ví dụ, nêu trong `con_vi_du` và `du` = false. Ô loại `giu` là giả định mặc định (ví dụ
  GP nội vi: tỷ lệ 1%, đầu tư 200 triệu), không bị coi là thiếu.
- `irr` tính bằng %, `dau_tu`, `tiet_kiem`, `npv` bằng triệu VNĐ, `hoan_von_thang` bằng tháng.
- IRR theo Excel: Newton tối đa 20 bước, không hội tụ thì hiện "-" (kết quả `null`).

### Gợi ý giải pháp từ hồ sơ khảo sát

`POST /api/ktnl/gp-suggest` nhận `{"ho_so": {...}, "toi_da": 15}` (hoặc gọi
`gp_suggest.suggest(ho_so, toi_da)`). Hồ sơ:

```json
{"nganh": "benh_vien",
 "thiet_bi": [{"ten": "Bơm nước lạnh", "he_thong": "bom", "loai": "", "so_luong": 2,
               "p_dinh_muc_kw": 45, "p_do_kw": 37, "gio_ngay": 24, "ngay_nam": null,
               "he_so_su_dung": null, "bien_tan": false, "tai_pct": null, "cosphi": 0.86,
               "thdi_pct": null, "thdu_pct": null, "nguon": "đo kiểm"}],
 "khao_sat": ["Van và đường ống hơi chưa được bảo ôn."]}
```

- Chưa biết thì để `null`, khoá lạ được bỏ qua. `he_thong` là một trong: `chieu_sang`, `dieu_hoa`,
  `chiller`, `lanh` (lạnh công nghiệp, kho lạnh), `bom`, `quat`, `khi_nen`, `lo_hoi`, `dien`, `nuoc_thai`, `dong_co`,
  `nang_luong_tai_tao`, `quan_ly`, `khac`. `p_do_kw`, `p_dinh_muc_kw` là của một máy.
- Trả về `giai_phap` (GP nội vi đứng đầu), `khong_phu_hop` (đúng loại thiết bị nhưng trượt điều kiện
  bắt buộc) và `canh_bao` (dữ liệu sai kiểu, số đo mâu thuẫn).
- `muc`: `manh` khi có thiết bị khớp, đủ điều kiện bắt buộc và có số đo đạt điều kiện hoặc câu khảo
  sát nêu tình trạng; `can_xac_nhan` thì đọc câu hỏi trong `can_xac_nhan` trước khi đưa vào báo cáo.
- `nganh`: nhận mã (`nha_may`) hoặc tên ("Nhà máy"); không nhận ra thì cảnh báo và coi là chưa biết.
- Câu khảo sát: câu phủ định ("không phát hiện ... , ...", "chưa bị", "đã thay ... bằng") không tính;
  "một phần", "một số", "30 %" không coi là đã làm xong. Nên gõ tiếng Việt có dấu: câu không dấu dễ
  nhầm ("bẫy hơi"/"bay hơi").
- Thiết bị đã có công suất đo dưới một nửa định mức mà thiếu `tai_pct` thì được hỏi mức tải.
- `nhap` nạp thẳng vào `gp_engine.compute` (`selections: [{"id", "nhap"}]`), `nguon_nhap` cho biết số
  lấy từ đâu, `thieu` là các ô còn phải nhập. `thay_the` là phương án cùng loại trên cùng thiết bị,
  chỉ chọn một.
- Gợi ý chỉ là danh sách để kiểm toán viên xét, không kèm mức tiết kiệm; `than_trong` là giải pháp
  chưa kiểm chứng, cần thử đối chứng.
- Luật khớp ở `static/ktnl-template/gp_goi_y.json`: `tu_khoa` (không dấu, khớp tên/loại thiết bị),
  `khong_gom` (loại nhầm), `khao_sat`, `dieu_kien`, `nhom_trung`, `nganh`, `dien_o` (`khoá`,
  `khoá#n` = máy thứ n, `khoá*tong` = cộng các máy), `can_dau_hieu` (chỉ gợi ý khi có câu khảo sát
  hoặc số đo chứng minh). Thêm giải pháp vào thư viện thì thêm mục tương ứng ở đây.
  - `khao_sat` viết có dấu (`bẫy hơi`) thì câu có dấu phải khớp đúng dấu.
  - `ngu_canh`: `{"tu_chung": [...], "can": [...]}`; từ khoá chung trong `tu_chung` chỉ tính khi cùng
    câu có một từ ngữ cảnh trong `can` (đúng hệ thống).
  - `da_co`: đối tượng của giải pháp lắp mới; câu "đã có/đã trang bị/đã lắp/đang vận hành ..." khớp
    thì không gợi ý và không hỏi.
  - `luon_hoi`: câu hỏi vẫn đưa ra (mức `can_xac_nhan`, điểm 0) khi hồ sơ có thiết bị mà không có
    dấu hiệu nào; câu khảo sát đã nhắc tới thì không hỏi.
  - `dung_he_thong`: `true` thì chỉ nhận thiết bị ghi đúng `he_thong` (ví dụ "Máy nén số 1" mã `lanh`),
    thiết bị chưa rõ hệ thống thì bỏ qua. Khoá này không chặn câu khảo sát, phải thêm `ngu_canh`.
  - `loc_o`: `{ô: "từ" | "!từ" | "^từ"}`, ô chỉ lấy thiết bị có (không có, mở đầu bằng) từ đó.
  - `dung_so_may`: `{"tu_khoa": [...], "so_may": n}`, các từ khoá này chỉ nhận khi có đúng n máy đạt điều kiện.
- Điều kiện số máy đếm theo cụm cùng hệ thống và cùng kiểu (bơm giải nhiệt, bơm nước lạnh, máy nén
  khí...), gồm cả máy đã có biến tần.
- `so_luong` là số máy chạy đồng thời; máy dự phòng nên ghi dòng riêng có chữ "dự phòng".
- Câu khảo sát nên nêu đúng tên máy: có nhiều kiểu bơm mà câu chỉ ghi "bơm" thì gợi ý ở mức
  `can_xac_nhan` và để trống ô công suất.
- Chưa dùng `thong_tin_chung`, `nhien_lieu`.

## 4. Quy ước tính toán

### 4.1. Đường cơ sở

Hồi quy tuyến tính `y = a.x + c` theo phương pháp bình phương nhỏ nhất, trên các cặp
(sản lượng, năng lượng) có đủ hai giá trị. Kết quả khớp với đường xu thế Excel vẽ
trên đồ thị phân tán.

**Tự loại điểm khi R² thấp** (`calc.regress_trimmed`, mặc định của `calc.baselines`):

- Nếu R² < 0,6 (`R2_MIN`), lần lượt loại điểm có |phần dư| lớn nhất rồi hồi quy lại, dừng
  ngay khi R² ≥ 0,6.
- Giới hạn: loại tối đa `min(50% số điểm, số điểm - 3)` (`MAX_DROP_FRAC`, `MIN_POINTS`),
  luôn giữ tối thiểu 3 điểm.
- Hết lượt loại mà R² vẫn dưới 0,6 thì dùng trạng thái có R² cao nhất đã đi qua (kể cả
  trạng thái ban đầu) và phát cảnh báo "chỉ mang tính tham khảo".
- Các điểm bị loại được ghi: một câu dưới biểu đồ trong Word (chỉ nêu số điểm), dấu `x`
  xám trên biểu đồ phân tán, `info["baselines"]` (khoá `excluded`, `n_all`, `r2_all`) và
  `info["warnings"]` trong kết quả, và bảng "Các điểm đã loại khỏi đường cơ sở" ở sheet
  `Đường cơ sở` của Excel tính toán (ô năng lượng của điểm bị loại để trống).
- `calc.baselines(data, trim=False)` giữ hồi quy trên toàn bộ điểm như trước.

### 4.2. Phân tích kinh tế

Lấy đúng quy ước của bảng tính Excel hiện dùng:

- Chi phí vận hành năm đầu bằng 2% vốn đầu tư, tăng 10% mỗi năm.
- Tiết kiệm chi phí tăng bình quân 5% mỗi năm.
- Hệ số chiết khấu và vòng đời tính toán đọc từ bảng chỉ tiêu kinh tế của từng giải
  pháp; mặc định 10% và 6 năm.
- Thời gian hoàn vốn giản đơn không trừ chi phí vận hành.
- Thời gian hoàn vốn chiết khấu nội suy tuyến tính trên dòng NPV cộng dồn.
- NPV, IRR và B/C lấy tại năm cuối của vòng đời tính toán.

Công cụ tính lại các chỉ tiêu này và đối chiếu với số trong Excel; chênh lệch quá 1%
sẽ xuất hiện trong danh sách cảnh báo.

---

## 5. Caption, đánh số và mục lục

Caption bảng và hình dùng trường `SEQ` riêng cho từng chương, giống báo cáo mẫu:

```
Bảng 5.{ SEQ Bảng_5. \* ARABIC }. <tiêu đề>
Hình 5.{ SEQ Hình_5. \* ARABIC }. <tiêu đề>
```

Công cụ ghi sẵn số thứ tự vào từng trường nên mở file là thấy đúng `Bảng 5.1`,
`Bảng 5.2`… mà không cần cập nhật. Khi ghép phần sinh ra vào báo cáo đầy đủ, số sẽ
đánh lại theo vị trí mới sau khi cập nhật trường:

- Máy có Microsoft Word: công cụ tự cập nhật trường và mục lục sau khi sinh.
- Máy không có Word: mở file trong Word, nhấn `Ctrl + A` rồi `F9`.

Caption bảng nằm phía trên bảng, caption hình nằm dưới hình, đúng như báo cáo mẫu.

---

## 6. Nội dung viết tay và ảnh

Phần mô tả hiện trạng và đề xuất của từng giải pháp do kiểm toán viên viết. Có ba cách,
theo thứ tự ưu tiên khi trùng nhau:

1. Soạn trước thành file văn bản và nén thành RAR (cách bên dưới); N là số thứ tự giải pháp
   **trong file Excel**, không đổi khi bạn tick chọn lại hay đổi thứ tự trong báo cáo.
2. Để công cụ tự điền từ thư viện mô tả (mục 3B), tô vàng để rà soát.
3. Khi không có cả hai, công cụ chèn khung nhắc `[Mô tả hiện trạng của giải pháp số N]` để điền trong Word.

Cách soạn file nén RAR (ZIP cũng được):

```
gp1_hien_trang.md
gp1_de_xuat.md
gp2_hien_trang.md
...
```

Dòng bắt đầu bằng `-` được chuyển thành gạch đầu dòng; các đoạn cách nhau bằng một
dòng trống.

Giới hạn: mỗi file tối đa 2 MB, tối đa 400 file nội dung và tổng giải nén 20 MB.

Ảnh hiện trường **không được sinh tự động**. Nếu đặt số khung ảnh
lớn hơn 0 (tham số API `photo_slots`), công cụ chèn sẵn khung trống kèm caption có đánh số tự động
để dán ảnh vào; số hình vẫn liền mạch sau khi dán. Giao diện GP không còn ô này; riêng GP1 nội vi
có hình cố định (mục 3.2).

---

## 7. Hình thức bảng và hình

- Khổ A4, lề và font lấy từ `base.docx` (trích từ báo cáo mẫu). Bề rộng vùng nội dung
  16,64 cm.
- Trang ngang: header cách mép 2,29 cm, lề trên 2,9 cm. Hàng dữ liệu của bảng ở trang
  ngang cao tối thiểu 0,85 cm, chữ căn giữa dọc.
- Đoạn chữ đầu tiên ngay dưới một bảng số liệu dùng style *Đoạn văn dưới bảng* (cách
  trên 6pt). Heading 1-3 và các mục con a./b./c. luôn đi cùng đoạn kế tiếp (keep with next).
- Bảng biểu giá, bảng giá trung bình và bảng phương trình đường cơ sở căn giữa mọi ô.
- Bảng rộng hết vùng nội dung, bố cục cột cố định, hàng tiêu đề nền xám `D9D9D9` và
  lặp lại ở mỗi trang. Một hàng không bị tách sang hai trang.
- **Cỡ chữ trong mọi bảng số liệu là 12**, đúng như báo cáo mẫu. Bảng chỉ dùng để
  chứa ảnh (bảng ảo) theo style `Hinh-trong-bang`, không áp dụng cỡ chữ này.
- Lề trong ô thu hẹp còn 30 dxa để số nhiều chữ số vừa một dòng ở cỡ chữ 12.
- Bảng từ 11 cột trở lên tự chuyển sang **trang ngang**; ngưỡng đặt ở
  `docx_kit.WIDE_TABLE_COLS`. Bảng 1.1 và bảng tiến độ luôn nằm trang ngang.
- **Hình đặt trong bảng 1 ô không viền** (rộng bằng vùng nội dung, căn giữa, mọi viền
  `nil`); caption hình nằm ngay dưới bảng. Hai hình cạnh nhau nằm chung một ô, mỗi hình
  rộng 7,9 cm; hình đơn rộng 15,5 cm. Khung nhắc dán ảnh (khi thiếu ảnh hoặc dùng
  `photo_slots`) cũng nằm trong bảng 1 ô như vậy.
- Số hiển thị theo kiểu Việt Nam: dấu chấm ngăn hàng nghìn, dấu phẩy thập phân, giá
  trị thiếu ghi `-`.

### Biểu đồ

- Mọi đường viền (khung hình, khung vùng vẽ, cột, lát, điểm) xám nhẹ `#BFBFBF`, lưới ngang
  `#D9D9D9`, nền vùng vẽ `#F7F7F7`; không có bóng đổ.
- Trục Y của biểu đồ cột và đường có đúng 5 mức chia đều từ 0 (`Y_LEVELS`), bước chia chọn
  bằng `nice_ylim`, đỉnh dữ liệu luôn thấp hơn trần. Có giá trị âm thì trục tự chia.
- Khoảng trắng hai bên hình bằng nhau, tính theo bề rộng nhãn trục thật; biểu đồ hai trục
  có khung vẽ ở chính giữa. Chú giải canh giữa phía trên vùng vẽ (biểu đồ tròn: phía dưới).
- Biểu đồ cột ghi đơn vị ở trục đứng; biểu đồ đường và phân tán ghi hai dòng (tên in đậm,
  đơn vị in nghiêng). Nhãn quá dài thì thu cỡ chữ, tối thiểu 8,5pt, rồi xuống dòng.
- Đường cơ sở: hai trục bám theo khoảng dữ liệu cộng đệm 10% mỗi phía; phương trình và R²
  đặt ở góc không đè lên điểm; điểm bị loại vẽ dấu `x` xám kèm chú giải.
- Biểu đồ tròn: lát từ 10% ghi phần trăm bên trong, lát nhỏ hơn ghi bên ngoài có đường dẫn;
  kỳ không có số liệu được bỏ qua.
- Chữ dùng font chân cùng hệ với báo cáo; kích thước hình tính bằng inch đúng bằng bề rộng
  sẽ chèn vào Word.
- Bảng màu Office cổ điển: xanh `#4F81BD`, đỏ `#C0504D`, xanh lá `#9BBB59`,
  tím `#8064A2`.
- Đơn vị tự đổi cho dễ đọc: điện vượt 100.000 kWh thì biểu đồ hiển thị theo MWh.

---

## 8. Cảnh báo thường gặp

| Cảnh báo | Cách xử lý |
| --- | --- |
| Tổng điện ba giá lệch quá 0,5% so với bảng tiêu thụ điện | Soát lại sheet `06-3 Prices` và `07-Energy` |
| Thiếu số liệu TOE theo tháng | Kiểm tra khối TOE trong sheet `07-Energy` |
| Sheet 07-Energy/04-Product không theo mẫu mới… | File theo mẫu cũ: điện được cộng từ ba khung giờ ở `06-3 Prices`, nhiên liệu khác và sản lượng lấy từ bảng mức sử dụng, TOE tính bằng lượng tiêu thụ × hệ số quy đổi. Nên soát lại các bảng tiêu thụ trong file Word |
| Không đọc được bảng mức sử dụng / đường cơ sở | Kiểm tra tên sheet và dòng tiêu đề |
| Giải pháp chưa được phân nhóm | Điền cột nhóm (1/2/3) bên trái bảng tổng hợp |
| Đã ghép sheet theo số liệu… | Soát đúng cặp giải pháp và sheet; nên đổi số ở tên sheet cho khớp số TT |
| Số liệu trong sheet lệch bảng tổng hợp… | Kiểm tra ghép nhầm sheet, sửa số ở sheet hoặc bảng tổng hợp |
| Đã đổi thời gian hoàn vốn từ năm sang tháng… | Kiểm tra lại đơn vị cột hoàn vốn |
| Không tìm thấy sheet tính toán của giải pháp… | Thêm sheet, hoặc sửa số ở tên sheet / số liệu cho khớp `Tong hop` (xem phần "Sheet chưa dùng"); sửa ô TT lỗi nếu có rồi tạo lại |
| Ô số TT / tên giải pháp bị lỗi công thức… | Sửa công thức trong sheet tổng hợp; dòng lỗi tên bị bỏ |
| Nhãn kỳ ghi khác nhau giữa các sheet… | Ghi nhãn kỳ thống nhất |
| Có kỳ không khớp các kỳ của báo cáo… | Số liệu của năm đó không vào báo cáo; kiểm tra nhãn |
| Kỳ … mới có số liệu đến tháng… / Nhãn kỳ … không khớp số liệu | Đổi nhãn kỳ trong file cho đúng; nếu cả năm đã có số thì điền đủ các tháng |
| Thời gian hoàn vốn trong Excel lệch so với tính lại | Soát lại vốn đầu tư và tiết kiệm chi phí trong sheet giải pháp |

---

## 8A. Bố cục và câu chữ theo báo cáo mẫu

Bố cục, tên mục, tên bảng và câu dẫn bám theo các báo cáo mẫu trong
`temp/BC-Mau` (đặc biệt báo cáo mẫu năm 2026).

**Phần dữ liệu năng lượng**

| Mục | Nội dung sinh ra |
| --- | --- |
| 3.2. Chế độ vận hành và tình hình sản xuất | Bảng giờ vận hành; nguyên liệu (bảng + biểu đồ); tổng sản lượng theo tháng (bảng + biểu đồ); sản lượng từng loại sản phẩm |
| 5.3. Giá năng lượng | Biểu giá điện EVN từ năm đầu giai đoạn (`static/ktnl-template/evn_tariff.json`), ghi chú khung giờ; bảng giá trung bình |
| 5.4. Dữ liệu tiêu thụ năng lượng | 5.4.1 Tình hình tiêu thụ điện (bảng ba giá từng năm, bảng tổng hợp đổi sang MWh khi số lớn, biểu đồ, tỷ trọng ba khung giờ cho mọi kỳ); 5.4.x từng nhiên liệu; Tổng hợp TOE kèm *Bảng quy đổi các dạng năng lượng sang đơn vị quy chuẩn* (TOE và %); nước; chi phí năng lượng và nước |
| 5.5. Mức sử dụng năng lượng và đường cơ sở năng lượng | Công thức, bảng mức sử dụng có dòng TB, biểu đồ; đường cơ sở từng dạng năng lượng, bảng phương trình và các đoạn giải thích hệ số a, c, R² |

Caption dùng cụm `giai đoạn 2023 - 08/2026`, câu văn dùng `8 tháng đầu năm 2026`.
Mỗi bảng/hình có một đoạn **_Nhận xét:_** (nhãn "Nhận xét:" in đậm, nghiêng, gạch chân;
phần nội dung in nghiêng, không đậm, không gạch chân) dựng từ số liệu. Nhận xét tập trung vào
xu hướng (tăng, giảm, ổn định, biến động), tháng cao/thấp, so sánh cùng kỳ cho năm chưa đủ 12
tháng, cơ cấu khung giờ và chi phí, mức sử dụng năng lượng và độ tin cậy của đường cơ sở; mỗi
đoạn tối đa một con số (ưu tiên %), nguyên nhân chỉ nêu ở mức khả năng ("có thể do").

Biểu giá điện EVN mới ban hành thì thêm một dòng vào `evn_tariff.json`
(`from`, `decision`, `voltage`, `bt`, `td`, `cd`, `year`). Báo cáo KTNL của bệnh viện, tòa nhà
dùng khóa `nhom` trong cùng file: thêm dòng vào đúng nhóm (`benh_vien`, `hcsn`: một giá `gia`;
`kinh_doanh`: `bt`, `td`, `cd`), kèm `tu_kv`, `den_kv` (đọc là `tu_kv <= kV < den_kv`, `null`
là không giới hạn).

**Phần giải pháp**

| Mục | Nội dung sinh ra |
| --- | --- |
| 1.2. Tóm tắt tiềm năng tiết kiệm năng lượng được phát hiện và đề xuất | Đoạn dẫn chuẩn, *Bảng 1.1. Tiềm năng tiết kiệm năng lượng và ước tính chi phí đầu tư* (mọi số một chữ số thập phân, ô hoàn vốn dòng Tổng để trống) |
| 1.3. Đánh giá khả năng triển khai dự án | Đoạn văn chuẩn |
| 1.4. Đề xuất kế hoạch thực hiện | Bảng kế hoạch theo giai đoạn khai báo trong Excel; chưa khai báo thì chia Ngắn hạn / Trung hạn / Dài hạn theo nhóm I/II/III |
| 7.1. Danh sách các giải pháp tiết kiệm năng lượng | Bảng TT / Giải pháp / Vị trí |
| 7.2. Phân tích các giải pháp tiết kiệm năng lượng (TKNL) | `7.2.N. Giải pháp TKNL số N: “tên”` với các mục a. Hiện trạng, b. Đề xuất giải pháp, c. Tính toán tiềm năng tiết kiệm của giải pháp (*Bảng tính kỹ thuật của giải pháp “tên”*), d. Sơ bộ phân tích tính khả thi đầu tư cho giải pháp (*Ước tính chi phí đầu tư giải pháp “tên”* và *Tóm tắt kết quả tính toán kinh tế giải pháp “tên”*) |
| 7.3. Kết luận và kiến nghị | Kết luận theo tổng TOE năm cơ sở; kiến nghị viết theo dòng nghiêng `- Nhóm I: Giải pháp 1: …; Giải pháp 2: …` kèm đoạn đánh giá và tổng đầu tư, tiết kiệm của nhóm |

Giải pháp quản lý (không có bảng tính) dùng mục d. *Ước tính chi phí đầu tư*; giải pháp
có bảng tính nhưng thiếu bảng chi phí dùng mục gộp *a. Hiện trạng và đề xuất giải pháp*.

---

## 9. Đối chiếu với báo cáo mẫu

Bộ sinh đã được đối chiếu với một báo cáo mẫu năm 2026:

- Bảng quy đổi TOE khớp từng ô với bảng tương ứng trong báo cáo đã phát hành.
- Đường cơ sở điện: `y = 1,8876x + 438.809`, R² = 0,7039 — trùng với bản in.
- Chỉ tiêu kinh tế của các giải pháp trùng tới bốn chữ số thập phân với bảng tính Excel.

Hai điểm lệch đã biết, do bản báo cáo gốc:

- Mục kết luận của bản in ghi tổng tiêu thụ năm 2025 là 2.362,9 TOE, đây là phần
  **chỉ riêng điện**. Bản sinh ra dùng tổng điện và dầu DO là 2.412,4 TOE.
- Hệ số tự do của đường cơ sở TOE trong bản in là 69,168; tính trên dữ liệu hiện tại
  của file Excel được 69,386, do dữ liệu đã thay đổi sau khi báo cáo được gửi đi.

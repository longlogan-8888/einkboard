# EinkBoard: quota Claude Pro + lịch trên thẻ e-ink

Biến một **thẻ nhãn giá e-ink Bluetooth** (mua trên Shopee, khoảng vài chục nghìn đồng) thành bảng nhỏ để bàn. Laptop Windows tự dựng ảnh ba màu rồi gửi qua Bluetooth theo các mốc giờ cố định:

- **Trái:** % quota Claude Pro của phiên 5 giờ và của tuần, phần còn lại, giờ reset.
- **Phải:** lịch Google Calendar hôm nay. Hôm nay hết việc thì hiện việc của 2 ngày tới.
- **Đầu trang:** ngày, giờ lấy quota, mốc cập nhật kế tiếp.

![Ảnh mẫu (dữ liệu DEMO), phóng to 3 lần](docs/demo.png)

Ý tưởng lấy từ một bài trong nhóm Nghiện AI và repo [bg1ttr/EleksCava-InkPet](https://github.com/bg1ttr/EleksCava-InkPet). Ở đây không cần nạp firmware: thẻ giữ nguyên firmware của shop, máy tính lo phần vẽ.

> ⚠️ **Đọc trước khi dùng**
> - Quota lấy qua endpoint **không chính thức** của Anthropic (`/api/oauth/usage`), bằng đăng nhập Claude Code CLI **của chính bạn**. Anthropic có thể đổi hoặc chặn bất kỳ lúc nào; khi đó màn hiện số cũ kèm chữ đỏ "cũ", không hiện số sai.
> - Chỉ chạy với thẻ nạp **bản fork tiếng Việt của EPD-nRF5** (tên Bluetooth `NRF_EPD…`, gửi ảnh qua trang https://tanhoangphuc842002-rgb.github.io/). Thẻ chạy [EPD-nRF5 gốc](https://github.com/tsl0922/EPD-nRF5) thì đặt `protocol = "upstream"` (chưa thử trên thẻ thật).
> - Chỉ thử trên Windows 11, màn 2.13" (250×128, đen/trắng/đỏ). Màn 2.9" đã viết theo mã web của shop nhưng chưa thử trên thẻ thật.

## Cần chuẩn bị

| Thứ | Ghi chú |
|---|---|
| Thẻ e-ink BLE `NRF_EPD` | Màn 2.13" hoặc 2.9", đen/trắng/đỏ, pin cúc áo CR2450 |
| Laptop Windows có Bluetooth LE | Thẻ chỉ nhận **một** kết nối: tắt trang web của shop trước khi chạy |
| Python 3.12 | https://www.python.org/downloads/ (tick "Add to PATH" hoặc dùng `py`) |
| Tài khoản Claude Pro/Max | Để lấy quota |
| Claude Code CLI | Đi kèm app Claude Desktop, hoặc cài riêng: https://docs.claude.com/claude-code |
| Google Calendar | Dùng "Địa chỉ bí mật ở định dạng iCal" (chỉ đọc) |

## Cài đặt

1. **Tải code và cài thư viện** (PowerShell, trong thư mục project):
   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   copy config.example.toml config.toml
   ```
2. **Tìm thẻ:** bấm nút trên thẻ cho thẻ thức dậy, rồi chạy lệnh dưới. Chép địa chỉ MAC của dòng `NRF_EPD…` vào `device.address` trong `config.toml`. Màn 2.9" thì đổi `width = 296`; nếu đặt sai, script tự báo và dừng, không ghi gì lên thẻ.
   ```powershell
   .\.venv\Scripts\python.exe -m einkboard scan
   ```
3. **Lịch:** trên máy tính, vào Google Calendar → ⚙ Cài đặt → chọn lịch ở cột trái → *Tích hợp lịch* → copy **"Địa chỉ bí mật ở định dạng iCal"**. Chạy lệnh dưới và dán URL khi được hỏi. URL được cất trong Windows Credential Manager, không nằm trong file nào của project.
   ```powershell
   .\.venv\Scripts\python.exe -m einkboard set-ical chinh
   ```
   Có nhiều lịch thì thêm tên vào `calendar.sources` rồi chạy `set-ical <tên>` cho từng lịch.
4. **Quota:** đăng nhập Claude Code CLI một lần. Lệnh này mở trình duyệt; nếu trang hiện mã thì dán mã vào terminal.
   ```powershell
   claude auth login
   ```
   Nếu `claude` chưa có trong PATH, dùng bản đi kèm app desktop: `%APPDATA%\Claude\claude-code\<phiên bản>\<mã>\claude.exe`. Script tự tìm bản này.
5. **Tên hiển thị:** sửa `render.owner_label` trong `config.toml` (mặc định "Claude Pro").
6. **Thử:**
   ```powershell
   .\.venv\Scripts\python.exe -m einkboard preview
   .\.venv\Scripts\python.exe -m einkboard run --force
   ```
   Ảnh xem trước nằm ở `data\out\latest.png` và `latest_x3.png` (phóng to 3 lần).
7. **Bật chạy tự động:**
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1
   ```

## Lệnh

| Việc | Lệnh |
|---|---|
| Ảnh mẫu (gắn nhãn DEMO) | `.\.venv\Scripts\python.exe -m einkboard preview --demo` |
| Ảnh từ dữ liệu thật, không gửi | `.\.venv\Scripts\python.exe -m einkboard preview` |
| Gửi ngay 1 lần | `.\.venv\Scripts\python.exe -m einkboard run --force` |
| Trạng thái lần chạy cuối | `.\.venv\Scripts\python.exe -m einkboard status` |
| Tắt chạy tự động | `powershell -ExecutionPolicy Bypass -File scripts\uninstall_task.ps1` |
| Kiểm thử | `.\.venv\Scripts\python.exe -m pytest -q` |

## Hiển thị gì

| Khối | Nội dung |
|---|---|
| Đầu trang | Thứ, ngày; `Quota HH:MM` là lúc lấy số (đỏ + "cũ" nếu cũ hơn 3 giờ); `Tới HH:MM` là mốc gửi kế tiếp; "Lịch lỗi/cũ" nếu có |
| Trái | Biểu tượng Claude + tên; mỗi cửa sổ quota: % đã dùng, thanh mức (đỏ khi ≥ 80%), "còn X%", giờ reset. Không lấy được thì hiện "Chưa lấy được quota", không bao giờ hiện 0% |
| Phải: HÔM NAY | Đang diễn ra (▶ đỏ), cả ngày, sắp tới theo giờ. Việc đã qua giờ bị ẩn nhưng **không** bị coi là xong. `[Event]` có dấu ◆ đỏ. Tiêu đề (kèm địa điểm nếu đủ chỗ) hiện **đầy đủ**, tự xuống dòng; ghi chú (mô tả sự kiện) hiện bên dưới bằng chữ nhỏ. Không cắt chữ giữa chừng: hết chỗ thì các mục còn lại gộp thành "+N mục nữa" |
| Phải: SẮP TỚI | Hôm nay hết việc: việc chưa xong của `lookahead_days` ngày tới, kèm thứ (`T3 09:00`). Vẫn trống: "Hôm nay rất là rảnh rỗi, kiếm gì nghiên cứu/vọc vạch gì đi!" |

Quy ước lịch: tiêu đề `[Xong] …` hoặc mô tả có `(Đã xong toàn bộ)` là đã xong (chỉ đếm ở góc "đã xong N"); tiêu đề `[Event] …` là sự kiện bên ngoài. Đổi được trong mục `[calendar]`.

## Khối trái: quota hoặc giá

Đặt `render.left_panel` trong `config.toml`:

- `"quota"` (mặc định): quota Claude Pro như mô tả bên dưới.
- `"market"`: bảng giá 3 cột **Tên | Mua vô | Bán ra** (theo phía nơi giao dịch, giống bảng giá ngân hàng; tiêu đề cột chữ đỏ đậm):

  | Dòng | Mua | Bán | Nguồn |
  |---|---|---|---|
  | BTC | % 24 giờ | giá USD | CoinGecko, lỗi thì Binance |
  | USDT | giá bạn bán được | giá bạn phải trả | Binance P2P USDT/VND, trung vị 5 quảng cáo đầu mỗi chiều |
  | USD | mua tiền mặt | bán | Vietcombank |
  | SJC | mua | bán (triệu đồng/lượng) | SJC, vàng miếng 1 lượng, TP.HCM |
  | 95-III | — | giá bán lẻ xăng E10 RON 95 mức 3 / RON 95-III (đồng/lít) | Petrolimex vùng 1 qua webgia.com, lỗi thì giaxanghomnay.com |
  | 95-V | — | giá bán lẻ xăng E10 RON 95 mức 5 / RON 95-V (đồng/lít) | Petrolimex vùng 1 qua webgia.com, lỗi thì giaxanghomnay.com |

  ![Ảnh mẫu bảng giá (dữ liệu DEMO), phóng to 3 lần](docs/demo_market.png)

  Mũi tên sau tên: ▲ đen là tăng, ▼ đỏ là giảm. BTC so với 24 giờ trước (theo CoinGecko/Binance); USDT, USD, vàng so với giá bán script tự lưu khoảng 24 giờ trước, nên **ngày đầu chưa có mũi tên**; xăng so với mức giá trước lần điều chỉnh gần nhất. Đầu trang đổi thành `Giá HH:MM`. Nguồn nào lỗi thì tên dòng chuyển đỏ và dùng giá đã lưu; chưa từng lấy được thì ghi "chưa lấy được". Không nguồn nào là API công bố chính thức. Chỉ để xem, không phải lời khuyên đầu tư.

## Quota: lấy từ đâu

Theo thứ tự, script dùng nguồn **mới nhất** trong 3 nguồn:

1. **API usage (không chính thức):** mỗi lượt gửi, script gọi `GET https://api.anthropic.com/api/oauth/usage` bằng token trong `%USERPROFILE%\.claude\.credentials.json`. Token chỉ dùng cho request đó, không ghi log, không chép ra file khác. Token sắp hết hạn hoặc bị từ chối (401) thì script chạy `claude auth status` để CLI tự làm mới, rồi thử lại 1 lần; script không bao giờ tự sửa file đăng nhập. Tắt bằng `quota.use_usage_api = false`.
2. **Statusline của Claude Code (chính thức):** thêm vào `%USERPROFILE%\.claude\settings.json` (đường dẫn dùng `/`):
   ```json
   "statusLine": { "type": "command",
     "command": "<thư mục project>/.venv/Scripts/python.exe <thư mục project>/statusline_hook.py" }
   ```
   Nguồn này chỉ có số mới khi bạn đang dùng Claude Code CLI.
3. **`%APPDATA%\Claude\plan-usage-history.json`** do app Claude Desktop ghi (không chính thức, không có giờ reset, chỉ ghi khi app mở).

Đã qua giờ reset mà chưa có số mới thì cửa sổ đó hiện "đã reset". Hạn mức `spend_limit`, đếm token cục bộ và số dư API **không** được tính là quota gói.

## Lập lịch tự động

Tác vụ Windows Task Scheduler tên `EinkBoard` chạy khi đăng nhập (trễ 1 phút) và mỗi 30 phút. Mỗi lượt script tự quyết định có gửi hay không:

- Mốc gửi cố định từ `active_start` tới `active_end`, cách nhau `interval_minutes` (mặc định 08:00 → 18:00, mỗi 2 giờ).
- Máy ngủ thì khi thức dậy chỉ gửi **1 lần** cho mốc gần nhất. Mốc cuối được gửi bù tối đa `tick_minutes` phút.
- Khoá file chặn 2 tiến trình chạy trùng. Mạng và Bluetooth thử lại tối đa 3 lần. Một nguồn lỗi không làm hỏng nguồn kia; lịch lỗi thì dùng cache trong ngày và đánh dấu "cũ".

## Giao thức Bluetooth (bản fork tiếng Việt)

Lấy từ mã nguồn trang web của shop:

- Service `62750001-d828-918d-fb46-b6c11c675aec`, characteristic `…0002` (ghi + thông báo).
- Lúc kết nối, thẻ gửi gói cấu hình: byte 7 là model, byte 13 là panel (`0x21` = 2.13" 250×128, `0x29` = 2.9" 296×128). Script tự nhận loại màn; khác cấu hình thì dừng.
- Trình tự màn 2.13": `SET_TIME` (`0x20`, mode 0) → `INIT` (`0x01`) → lớp đen → lớp đỏ → `REFRESH` (`0x05`) → giữ kết nối 32 giây. Màn 2.9" chờ thẻ báo `t=…` sau INIT và gửi `SET_TIME` mode 3 trước REFRESH.
- Ảnh xếp **theo cột** (x từ phải sang trái, mỗi cột 16 byte, bit cao trước). Lớp đen: 1 = trắng/đỏ. Lớp đỏ: 0 = đỏ.
- Gói ảnh `[0x30, cờ, dữ liệu]`: gói đầu cờ `0x00`, gói sau `0xF0`, lớp đen OR thêm `0x0F`. Cỡ gói `mtu-2`, luôn ghi có phản hồi.
- Firmware **không** báo đã vẽ xong. "Thành công" nghĩa là đã truyền đủ dữ liệu và thẻ nhận lệnh refresh; muốn chắc thì nhìn màn. Firmware cũng không báo pin.

## Bảo mật và dữ liệu riêng

- URL iCal nằm trong Windows Credential Manager; token Claude nằm trong file đăng nhập của Claude Code. Không có secret nào trong source hay `config.toml`.
- `config.toml` (địa chỉ thẻ, tên) và `data/` (log, cache lịch, ảnh đã gửi) nằm trong `.gitignore`. Log chỉ ghi số lượng, không ghi tiêu đề lịch.
- Script chỉ **đọc** lịch: không tạo, sửa hay xoá sự kiện.

## Cấu trúc

| File | Việc |
|---|---|
| `einkboard/quota.py` | Chọn nguồn quota mới nhất, đánh dấu cũ |
| `einkboard/quota_api.py` | Gọi API usage, nhờ CLI làm mới token |
| `einkboard/calendar_src.py` | Đọc iCal, lịch lặp, cache, sắp thứ tự |
| `einkboard/render.py` | Dựng ảnh, biểu tượng, đóng gói bit |
| `einkboard/ble_epd.py` | Giao thức Bluetooth (bản shop + bản gốc) |
| `einkboard/app.py` | Mốc giờ, khoá chạy trùng, trạng thái |
| `statusline_hook.py` | Ghi quota từ statusline Claude Code |
| `scripts/*.ps1` | Bật / tắt tác vụ tự động |
| `tests/` | Kiểm thử (`pytest`) |

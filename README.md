# Karen trên Telegram

Karen là bot cá nhân chạy thủ công bằng polling trên Windows. Dùng Python 3.11 trở lên với SQLite 3.37.0 trở lên. Chạy các lệnh sau trong PowerShell tại thư mục repo.

## Cài đặt và cấu hình

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
```

Mở `.env` và điền hai giá trị sau. Biến môi trường đã đặt trong PowerShell được ưu tiên hơn giá trị trong `.env`.

| Biến | Giá trị |
| --- | --- |
| `KAREN_BOT_TOKEN` | Token của bot riêng do [BotFather](https://t.me/BotFather) cấp. |
| `KAREN_OWNER_ID` | ID dạng số của tài khoản Telegram dùng để nhắn cho bot. |

`KAREN_OWNER_ID` là mã người gửi `message.from.id` khi tài khoản chủ gửi tin nhắn trong chat riêng với bot. Mã này có thể xem qua `getUpdates` của bot trước khi chạy polling. Giữ token trong `.env` hoặc biến môi trường cục bộ. [Telegram Bot API — getUpdates](https://core.telegram.org/bots/api#getupdates)

## Chạy bot

```powershell
.\.venv\Scripts\python.exe karen.py
```

Mở chat riêng với bot trên Telegram Desktop từ tài khoản có ID đã cấu hình và gửi `/start`. Karen trả lời “Chào bạn! Karen đang chạy.” Dùng `Ctrl+C` trong PowerShell để dừng. Mỗi token chỉ nên có một tiến trình polling đang chạy. [aiogram — Long-polling](https://docs.aiogram.dev/en/latest/dispatcher/long_polling.html)

Karen lưu các việc tại `data/tasks.sqlite3`. Git bỏ qua tệp `.env` và thư mục `data/`.

## Thử luồng trên Telegram Desktop

1. Gửi `/add Rà PR` để thêm việc cho hôm nay theo giờ Việt Nam. Gửi `/add Chốt báo cáo | YYYY-MM-DD`, thay `YYYY-MM-DD` bằng một ngày trong tương lai.
2. Gửi `/list`. **Rà PR** nằm trong **Hôm nay**, **Chốt báo cáo** nằm trong **Sắp tới**. Việc đến hạn trước hôm nay và còn mở nằm trong **Còn dang dở**. Nếu có nhiều việc, dùng **Trang trước** hoặc **Trang sau** để xem tiếp.
3. Bấm nút **Xong** có cùng mã `#` với dòng **Rà PR**. Karen xác nhận và cập nhật tin nhắn danh sách đang mở. Hai việc cùng tên có mã riêng. Nếu bấm lại từ một danh sách cũ, Karen báo việc đã xong.
4. Dừng bot bằng `Ctrl+C`, chạy lại `karen.py` rồi gửi `/list`. **Chốt báo cáo** vẫn còn, còn **Rà PR** đã xong vẫn ẩn.
5. Gửi `/add` hoặc `/add Rà PR | 2026-02-30` để kiểm tra phản hồi nhập sai. Số việc đang mở giữ nguyên.

## Chạy kiểm thử

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Bộ kiểm thử gửi cập nhật Telegram mẫu qua dispatcher và dùng SQLite trong một thư mục tạm. Các ca kiểm thử bao gồm chuyển ngày theo giờ Việt Nam, dữ liệu nhập sai, hoàn thành lặp lại, việc trùng tên, mở lại cơ sở dữ liệu và quyền truy cập. Chạy kiểm thử được khi chưa cấu hình `.env`.

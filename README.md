# Karen trên Telegram

Karen là bot cá nhân chạy thủ công bằng polling trên Windows. Dùng Python 3.11 trở lên và chạy các lệnh sau trong PowerShell tại thư mục repo.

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

## Chạy và kiểm tra `/start`

```powershell
.\.venv\Scripts\python.exe karen.py
```

Mở chat riêng với bot trên Telegram Desktop từ tài khoản có ID đã cấu hình và gửi `/start`. Karen trả lời “Chào bạn! Karen đang chạy.”. Dùng `Ctrl+C` trong PowerShell để dừng. Mỗi token chỉ nên có một tiến trình polling đang chạy. [aiogram — Long-polling](https://docs.aiogram.dev/en/latest/dispatcher/long_polling.html)

## Chạy kiểm thử

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Bộ kiểm thử nhận cập nhật Telegram mẫu qua dispatcher và kiểm tra phản hồi cục bộ. Kiểm thử chạy được khi chưa cấu hình `.env`.

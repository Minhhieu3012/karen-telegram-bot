# Karen trên Telegram

Karen là bot cá nhân chạy bằng polling trên Windows. Dùng Python 3.11 trở lên với SQLite 3.37.0 trở lên. Chạy các lệnh sau trong PowerShell tại thư mục repo.

Nếu dùng nhánh Python 3.13, hãy tạo `.venv` bằng Python 3.13.1 trở lên. Launcher `pythonw.exe` của môi trường ảo tạo bằng Python 3.13.0 có lỗi mở một tiến trình console. [CPython — bản sửa lỗi launcher Windows](https://docs.python.org/3.13/whatsnew/changelog.html#python-3-13-1-final)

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

Mở chat riêng với bot trên Telegram Desktop từ tài khoản có ID đã cấu hình và gửi `/start`. Karen chào và liệt kê các chức năng hiện có (`/add`, `/list`, nút **Xong**). Dùng `Ctrl+C` trong PowerShell để dừng. Mỗi token chỉ nên có một tiến trình polling đang chạy. [aiogram — Long-polling](https://docs.aiogram.dev/en/latest/dispatcher/long_polling.html)

Karen lưu các việc tại `data/tasks.sqlite3`. Git bỏ qua tệp `.env` và thư mục `data/`.

## Tự chạy khi đăng nhập Windows

### Thiết lập một lần

Cài thư viện và điền `.env` như ở trên. Nếu Karen đang chạy trong PowerShell, dừng bằng `Ctrl+C` trước khi thử tác vụ. Mở PowerShell bằng tài khoản Windows sẽ dùng để đăng nhập, chuyển vào thư mục repo rồi chạy khối sau.

```powershell
$karenRoot = (Get-Location).Path
$karenPython = (Get-Item -LiteralPath '.venv\Scripts\pythonw.exe' -ErrorAction Stop).FullName
$karenScript = (Get-Item -LiteralPath 'karen.py' -ErrorAction Stop).FullName
$karenAccount = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$karenActionArgs = @{
    Execute          = $karenPython
    Argument         = ('"{0}" --background' -f $karenScript)
    WorkingDirectory = $karenRoot
}
$karenAction = New-ScheduledTaskAction @karenActionArgs
$karenTrigger = New-ScheduledTaskTrigger -AtLogOn -User $karenAccount
$karenRetryTrigger = New-ScheduledTaskTrigger -AtLogOn -User $karenAccount
$karenRetryTrigger.Delay = 'PT30S'
$karenRepeat = @{
    Interval          = 'PT1M'
    Duration          = 'PT10M'
    StopAtDurationEnd = $false
}
$karenRetryTrigger.Repetition = New-CimInstance -ClientOnly -Namespace 'Root/Microsoft/Windows/TaskScheduler' -ClassName 'MSFT_TaskRepetitionPattern' -Property $karenRepeat
$karenPrincipal = New-ScheduledTaskPrincipal -UserId $karenAccount -LogonType Interactive -RunLevel Limited
$karenSettingsArgs = @{
    MultipleInstances          = 'IgnoreNew'
    ExecutionTimeLimit         = [TimeSpan]::Zero
    AllowStartIfOnBatteries    = $true
    DontStopIfGoingOnBatteries = $true
    RestartCount              = 3
    RestartInterval           = (New-TimeSpan -Minutes 1)
}
$karenSettings = New-ScheduledTaskSettingsSet @karenSettingsArgs
$karenTask = @{
    TaskName    = 'Karen - Logon'
    Action      = $karenAction
    Trigger     = @($karenTrigger, $karenRetryTrigger)
    Principal   = $karenPrincipal
    Settings    = $karenSettings
    Description = 'Chay Karen Telegram khi dang nhap Windows.'
}
Register-ScheduledTask @karenTask -Force
```

Tác vụ **Karen - Logon** chạy trong phiên đăng nhập của bạn bằng `pythonw.exe`, nên cửa sổ console không bật lên. Karen dùng `.env` và `data/tasks.sqlite3` hiện có. Windows khởi chạy tác vụ ngay khi đăng nhập. Lượt dự phòng bắt đầu sau 30 giây và lặp mỗi phút trong 10 phút đầu. Task Scheduler bỏ qua các lượt dự phòng khi Karen đang chạy. Nếu mạng chưa sẵn sàng, Karen thử kết nối lại sau mỗi 15 giây. Nếu chuyển thư mục repo, chạy lại khối thiết lập từ vị trí mới để cập nhật đường dẫn tuyệt đối. [Microsoft Learn — Hành động của tác vụ](https://learn.microsoft.com/en-us/powershell/module/scheduledtasks/new-scheduledtaskaction) · [Trigger khi đăng nhập](https://learn.microsoft.com/en-us/windows/win32/taskschd/logontrigger)

Để thử ngay, vào **Task Scheduler Library**, chọn **Karen - Logon** và bấm **Run**. Để kiểm tra tự khởi động, khởi động lại Windows, đăng nhập cùng tài khoản rồi mở Telegram và gửi `/list`. Nếu bạn gửi lúc bot còn đang kết nối, Telegram giữ lệnh để Karen nhận khi bắt đầu polling. [Telegram Bot API — Nhận cập nhật](https://core.telegram.org/bots/api#getting-updates)

### Tắt và bật lại

- **Tắt tự chạy.** Chọn tác vụ rồi bấm **Disable**. Nếu Karen đang chạy, bấm thêm **End** để dừng phiên hiện tại.
- **Bật tự chạy.** Chọn **Enable**. Karen sẽ chạy ở lần đăng nhập tiếp theo. Để chạy ngay trong phiên hiện tại, chọn thêm **Run**.

### Xem trạng thái và lỗi

Trong **Task Scheduler Library**, xem **Status**, **Last Run Time**, **Last Run Result** và tab **History** của **Karen - Logon**. Nếu **History** trống, có thể bật **Enable All Tasks History** từ bảng **Actions** để ghi các lần chạy sau. Mở nhật ký `data/karen.log` để xem Karen đã kết nối Telegram hay đang gặp lỗi.

```powershell
Get-ScheduledTask -TaskName 'Karen - Logon' | Select-Object TaskName, State
Get-ScheduledTaskInfo -TaskName 'Karen - Logon' | Select-Object LastRunTime, LastTaskResult
Get-Content -LiteralPath 'data\karen.log' -Encoding UTF8 -Tail 40
```

Nếu lịch sử báo lỗi trước khi có `data/karen.log`, kiểm tra các đường dẫn ở tab **Actions** và thư viện trong `.venv`. Nếu nhật ký báo lỗi xác thực, kiểm tra `.env`. Nếu báo xung đột polling, dừng phiên Karen chạy thủ công hoặc tiến trình khác dùng cùng token. [Microsoft Learn — Get-ScheduledTaskInfo](https://learn.microsoft.com/en-us/powershell/module/scheduledtasks/get-scheduledtaskinfo)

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

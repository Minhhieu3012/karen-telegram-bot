# Karen 1 • Nhắc đúng lúc — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** “Nhắc mình nộp bài lúc 16h30 ngày mai, hạn là 17h.”

**Architecture:** Quét lịch SQLite trong vòng lặp asyncio có quản lý vòng đời. Lệnh và AI dùng chung nghiệp vụ.

**Tech Stack:** Python, aiogram, asyncio, SQLite, unittest, Gemini tùy chọn.

**Spec:** Lộ trình A+B, giai đoạn nhắc việc một lần · 5–8 ngày công. Bắt đầu từ TaskStore và vòng đời bot hiện tại.

## Global Constraints

- Python 3.11–3.13 theo CI, SQLite 3.37+ STRICT, aiogram 3, Gemini tùy chọn. Giữ /start, /add, /list, /reset và nút Xong.
- Một chủ tài khoản, chat riêng, kiểm tra lại trên từng callback. Dùng Asia/Ho_Chi_Minh cho ngày, lưu thời điểm bằng giây UTC, datetime có múi giờ.
- Không dùng dữ liệu thật trong kiểm thử. Dùng unittest, SQLite tạm, đồng hồ và client giả. Không ghi token, tin nhắn hay ký ức vào log.
- Trước khi đổi schema, sao lưu và thử khôi phục trên bản sao. Mỗi thay đổi tăng user_version, chạy được từ DB rỗng và bản trước. Không giữ giao dịch trong lúc gọi mạng.

## Review Focus

- Nâng cấp hai lần từ bản cũ có #7 đã xong và #8 đang mở. Giữ ID, ngày, trạng thái, không tự sinh nhắc. Lỗi giữa chừng phải rollback.
- 23h50 ngày 01/01 cộng 30 phút ra 00h20 ngày 02/01. Hẹn 16h30 không đổi hạn 17h. Giờ sai hoặc ID lạ không ghi gì.
- Hai lượt quét cùng mốc chỉ gọi bot một lần. Mô phỏng mất phản hồi sau gửi, restart không gửi lại mù. Lỗi một tin không làm ngừng polling.
- Tin hoặc callback từ nhóm và tài khoản khác bị từ chối trước khi truy cập dữ liệu.
- Không có Gemini vẫn dùng được các lệnh cục bộ. Thao tác chỉ có qua AI phải báo rõ khi không khả dụng.

## Các đầu việc

### 1.1 • Mở rộng SQLite an toàn

**Tệp liên quan** — `migrations.py`, `tasks.py`. Tạo mới nếu chưa có. Test trong `tests/test_reminders_1.py`.

**Đầu vào** — TaskStore.__init__(path: Path). **Giao diện đề xuất** — `migrate(db: sqlite3.Connection) -> None`.

- [x] Viết `test_legacy_twice` và các ca biên trong cùng tệp. Nâng cấp hai lần từ bản cũ có #7 đã xong và #8 đang mở. Giữ ID, ngày, trạng thái, không tự sinh nhắc. Lỗi giữa chừng phải rollback.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_reminders_1.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] Sau bước chuyển bảng legacy, dùng PRAGMA user_version trong giao dịch hiện có. Thêm due_at_utc tùy chọn và bảng reminders(id, task_id, fire_utc, status, revision). Bật khóa ngoại trên mọi kết nối. Giữ due_date theo ngày Việt Nam. Sao lưu bằng SQLite backup trước nâng cấp.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(reminders): Mở rộng SQLite an toàn` khi triển khai theo quy trình Git đã thống nhất.

### 1.2 • Đặt, xem và hủy lời nhắc

**Tệp liên quan** — `reminders.py`, `karen.py`, `assistant.py`. Tạo mới nếu chưa có. Test trong `tests/test_reminders_2.py`.

**Đầu vào** — TaskStore.get(task_id: int). **Giao diện đề xuất** — `schedule(path: Path, task_id: int, fire: datetime, now: datetime) -> int`.

- [x] Viết `test_relative_time` và các ca biên trong cùng tệp. 23h50 ngày 01/01 cộng 30 phút ra 00h20 ngày 02/01. Hẹn 16h30 không đổi hạn 17h. Giờ sai hoặc ID lạ không ghi gì.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_reminders_2.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] Dùng /remind 8 2027-01-02 16:30, /reminders và /cancelreminder ID. Thêm công cụ Gemini dùng chung hàm. Truyền giờ hiện tại vào prompt, hỏi lại khi thiếu buổi, từ chối giờ đã qua. Tách giờ nhắc khỏi hạn. Khi tạo mới kèm nhắc, ghi cả hai trong một giao dịch.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(reminders): Đặt, xem và hủy lời nhắc` khi triển khai theo quy trình Git đã thống nhất.

### 1.3 • Gửi tin và khôi phục sau lỗi

**Tệp liên quan** — `delivery.py`, `karen.py`, `reminders.py`. Tạo mới nếu chưa có. Test trong `tests/test_reminders_3.py`.

**Đầu vào** — schedule và karen.run(settings, background=...). **Giao diện đề xuất** — `async dispatch_due(path: Path, bot: Bot, owner_id: int, now: datetime) -> int`.

- [x] Viết `test_restart` và các ca biên trong cùng tệp. Hai lượt quét cùng mốc chỉ gọi bot một lần. Mô phỏng mất phản hồi sau gửi, restart không gửi lại mù. Lỗi một tin không làm ngừng polling.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_reminders_3.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] Sau /start riêng tư của chủ tài khoản mới bật gửi. Trong run tạo vòng lặp mỗi 15 giây, hủy và chờ khi dừng. Nhận việc bằng UPDATE có điều kiện, commit trước khi gửi. Lưu sent, failed hoặc uncertain. Chỉ thử lại lỗi chắc chắn chưa gửi, tối đa 3 lần. Sau restart, bản ghi đang gửi chuyển uncertain để chủ kiểm tra qua /reminders. Trễ dưới 2 giờ gửi kèm giờ gốc, còn lại gộp một bản tin.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(reminders): Gửi tin và khôi phục sau lỗi` khi triển khai theo quy trình Git đã thống nhất.

## Nghiệm thu

- [x] Bổ sung test tích hợp ở `tests/test_karen.py` cho hai trường hợp cuối trong Review Focus với các lệnh và nút mới.
- [ ] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -v` và kiểm tra kết quả OK. Rà thay đổi với CI Python 3.11–3.13.
- [ ] Thử trên bot riêng. Tạo lời nhắc → khởi động lại → nhận đúng một tin trong điều kiện bình thường → bấm Xong. Thử lại khi tắt Gemini.
- [x] Ghi kết quả, cập nhật README và hoàn tất commit kiểm thử tích hợp cùng tài liệu của giai đoạn.

## Kết quả cục bộ

- Đã triển khai trên feature/phase-1-reminders qua 54aa8fa, e8c8280 và 37557c0.
- 65 kiểm thử offline đạt trên Windows Python 3.13, bao gồm bot giả lập qua restart và nút Xong khi tắt Gemini.
- Đã sửa hai lỗi sau rà soát về ngày xa trên Windows và thời gian chờ chung khi Telegram giới hạn tốc độ.
- Đã thử trên Telegram với Gemini. Bot gửi một lần sau khi khởi động lại, nút Xong cập nhật đúng việc, lệnh hủy và kiểm tra ngày sai hoạt động. Ca tắt Gemini được kiểm tra bằng mô phỏng.
- Đã sửa lỗi tạo việc trước khi đặt nhắc. Khi thử lại, hạn 17h và giờ nhắc 16h30 được lưu cùng nhau. Đã dọn các bản ghi thử.
- /list ẩn mã mặc định. Dùng /list ids khi cần xem mã để đặt nhắc.
- Kết quả trên Python 3.11–3.13 được theo dõi trong GitHub Actions của Pull Request.

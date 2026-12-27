# Karen 2 • Lịch lặp và bản tin hằng ngày — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** “Mỗi thứ Hai lúc 8h nhắc mình họp nhóm. Buổi tối chỉ tổng kết nếu còn việc.”

**Architecture:** Mỗi kỳ có bản ghi riêng. Dùng lại cơ chế gửi để chống gửi lặp.

**Tech Stack:** Python, aiogram, asyncio, SQLite, unittest, Gemini tùy chọn.

**Spec:** Lộ trình A+B, phần trợ lý hằng ngày · 4–7 ngày công. Thứ tự đề xuất sau [giai đoạn 1](2026-12-27-karen-01-reminders.md).

## Global Constraints

- Python 3.11–3.13 theo CI, SQLite 3.37+ STRICT, aiogram 3, Gemini tùy chọn. Giữ /start, /add, /list, /reset và nút Xong.
- Một chủ tài khoản, chat riêng, kiểm tra lại trên từng callback. Dùng Asia/Ho_Chi_Minh cho ngày, lưu thời điểm bằng giây UTC, datetime có múi giờ.
- Không dùng dữ liệu thật trong kiểm thử. Dùng unittest, SQLite tạm, đồng hồ và client giả. Không ghi token, tin nhắn hay ký ức vào log.
- Trước khi đổi schema, sao lưu và thử khôi phục trên bản sao. Mỗi thay đổi tăng user_version, chạy được từ DB rỗng và bản trước. Không giữ giao dịch trong lúc gọi mạng.

## Review Focus

- Bấm Hoãn hai lần chỉ tạo một lần hẹn mới. Bấm nút cũ sau khi dời ngày không thay đổi việc. Hoàn thành qua /list cũng hủy nhắc.
- Hoãn thứ Hai 08h sang 08h15 vẫn giữ kỳ sau 08h. Xong một kỳ không kết thúc chuỗi. Dừng chuỗi không xóa lịch sử.
- Khoảng 22h–07h chặn bản tin 23h. Restart không lặp bản tin. Việc cũ thiếu ngày hoàn tất không tính vào hôm nay. Không còn việc thì bỏ bản tin tối nếu đã chọn.
- Tin hoặc callback từ nhóm và tài khoản khác bị từ chối trước khi truy cập dữ liệu.
- Không có Gemini vẫn dùng được các lệnh cục bộ. Thao tác chỉ có qua AI phải báo rõ khi không khả dụng.

## Các đầu việc

### 2.1 • Nút thao tác và thay đổi công việc

**Tệp liên quan** — `reminders.py`, `tasks.py`, `karen.py`. Tạo mới nếu chưa có. Test trong `tests/test_routine_1.py`.

**Đầu vào** — TaskStore.complete, reschedule, delete. **Giao diện đề xuất** — `act(path: Path, reminder_id: int, revision: int, action: str, now: datetime) -> bool`.

- [x] Viết `test_stale_button` và các ca biên trong cùng tệp. Bấm Hoãn hai lần chỉ tạo một lần hẹn mới. Bấm nút cũ sau khi dời ngày không thay đổi việc. Hoàn thành qua /list cũng hủy nhắc.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_routine_1.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] Thêm Xong, Hoãn 15 phút, Bỏ lần này. Kiểm tra owner và revision trong mọi callback. Hoàn tất hoặc xóa hủy các nhắc liên quan. Dời ngày dịch cả hạn giờ và nhắc theo chênh lệch ngày, hỏi lại nếu rơi vào quá khứ. Dùng cùng giao dịch cho lệnh và AI.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(routine): Nút thao tác và thay đổi công việc` khi triển khai theo quy trình Git đã thống nhất.

### 2.2 • Lặp theo ngày và tuần

**Tệp liên quan** — `recurrence.py`, `migrations.py`, `delivery.py`, `karen.py`, `assistant.py`. Tạo mới nếu chưa có. Test trong `tests/test_routine_2.py`.

**Đầu vào** — dispatch_due, act. **Giao diện đề xuất** — `next_occurrence(anchor: datetime, weekdays: set[int], after: datetime) -> datetime`.

- [x] Viết `test_monday` và các ca biên trong cùng tệp. Hoãn thứ Hai 08h sang 08h15 vẫn giữ kỳ sau 08h. Xong một kỳ không kết thúc chuỗi. Dừng chuỗi không xóa lịch sử.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_routine_2.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] Thêm bảng series và khóa duy nhất (series_id, local_date) cho từng kỳ. /repeat theo ngày hoặc thứ trong tuần, /stoprepeat cho cả chuỗi. Tạo task riêng từng kỳ theo giờ gốc. Khi bật lại sau nhiều ngày, tóm tắt các kỳ lỡ và tính kỳ tiếp theo, không phát hàng loạt.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(routine): Lặp theo ngày và tuần` khi triển khai theo quy trình Git đã thống nhất.

### 2.3 • Bản tin và giờ yên tĩnh

**Tệp liên quan** — `briefings.py`, `migrations.py`, `tasks.py`, `delivery.py`, `karen.py`. Tạo mới nếu chưa có. Test trong `tests/test_routine_3.py`.

**Đầu vào** — TaskStore.list_open(today: date), dispatch_due. **Giao diện đề xuất** — `daily_summary(path: Path, day: date) -> str`.

- [x] Viết `test_quiet_midnight` và các ca biên trong cùng tệp. Khoảng 22h–07h chặn bản tin 23h. Restart không lặp bản tin. Việc cũ thiếu ngày hoàn tất không tính vào hôm nay. Không còn việc thì bỏ bản tin tối nếu đã chọn.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_routine_3.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] Thêm completed_at_utc khi đánh dấu xong lần đầu. /briefing bật riêng sáng và tối, /quiet đặt giờ yên tĩnh cho tin chủ động. Lưu khóa duy nhất (kind, local_date). Sáng liệt kê 3 việc gần hạn và số quá hạn, tối thống kê việc có thời điểm hoàn thành và hỏi dời từng việc. Không tự dời. Nhắc đặt rõ giờ vẫn gửi theo hẹn, cảnh báo khi đặt trong giờ yên tĩnh.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(routine): Bản tin và giờ yên tĩnh` khi triển khai theo quy trình Git đã thống nhất.

## Nghiệm thu

- [x] Bổ sung test tích hợp ở `tests/test_karen.py` cho hai trường hợp cuối trong Review Focus với các lệnh và nút mới.
- [ ] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -v` và kiểm tra kết quả OK. Rà thay đổi với CI Python 3.11–3.13.
- [ ] Thử trên bot riêng. Hoãn lần này 15 phút, hoàn tất, kiểm tra thứ Hai sau vẫn còn lịch. Bật bản tin rồi thử một ngày trống.
- [x] Ghi kết quả, cập nhật README và hoàn tất commit kiểm thử tích hợp cùng tài liệu của giai đoạn.

## Kết quả kiểm tra trên nhánh Phase 2

- Đạt 90 kiểm thử cục bộ với Python 3.13, SQLite tạm và client giả. Đã thử luồng Telegram giả lập từ tạo lịch thứ Hai đến hoãn, khởi động lại, hoàn tất và kiểm tra kỳ sau.
- Kiểm tra nâng cấp từ v1 lên v4 có sao lưu, giữ lời nhắc cũ và không tạo thêm bản sao khi mở lại.
- Đã kiểm tra ngày trống, ranh giới giờ yên tĩnh, dừng chuỗi trong lúc Telegram giới hạn tốc độ và hiển thị bản tin chưa rõ kết quả gửi.
- Ngày 27/12/2026, đã thử trong chat Telegram riêng với dữ liệu QA. Kiểm tra tạo và dừng lịch, bỏ kỳ, dời riêng, hoãn từ 12:03 đến 12:18 qua nhiều lần khởi động lại, hoàn thành bằng hội thoại và giữ kỳ hôm sau lúc 12:03.
- Đã nhận bản tin sáng, tổng kết tối, kiểm tra giờ yên tĩnh và đổi giờ bản tin bị bỏ qua. Lúc 17:08 hệ thống ghi nhận bỏ qua tổng kết khi không còn việc đến hạn. Thử cả câu tiếng Việt nhiều ý, nút và lệnh dự phòng.
- Dùng mốc thời gian giả lập để kiểm tra kỳ thứ Hai tuần sau và tạo các kỳ quá hạn để thử gửi gộp trên Telegram. Còn chờ CI Python 3.11–3.13.

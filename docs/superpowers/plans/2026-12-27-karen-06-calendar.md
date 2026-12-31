# Karen 6 • Lịch cá nhân và vận hành dài hạn — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** “Mai mình rảnh lúc nào để học thêm một tiếng?”

**Architecture:** Đặt bộ đọc lịch sau giao diện có thể thay bằng client giả. Sao lưu chạy độc lập với kết nối lịch.

**Tech Stack:** Python, aiogram, asyncio, SQLite, unittest, Gemini tùy chọn.

**Spec:** [Lộ trình A+B](../specs/2026-12-27-karen-ab.md) · 5–8 ngày công. Thứ tự đề xuất sau [giai đoạn 5](2026-12-27-karen-05-planning.md).

## Global Constraints

- Python 3.11–3.13 theo CI, SQLite 3.37+ STRICT, aiogram 3, Gemini tùy chọn. Giữ /start, /add, /list, /reset và nút Xong.
- Một chủ tài khoản, chat riêng, kiểm tra lại trên từng callback. Dùng Asia/Ho_Chi_Minh cho ngày, lưu thời điểm bằng giây UTC, datetime có múi giờ.
- Không dùng dữ liệu thật trong kiểm thử. Dùng unittest, SQLite tạm, đồng hồ và client giả. Không ghi token, tin nhắn hay ký ức vào log.
- Trước khi đổi schema, sao lưu và thử khôi phục trên bản sao. Mỗi thay đổi tăng user_version, chạy được từ DB rỗng và bản trước. Không giữ giao dịch trong lúc gọi mạng.

## Review Focus

- Fake provider hết quyền trả lỗi rõ ràng, không diễn giải thành lịch trống. Ngắt kết nối bỏ token cục bộ.
- Bận 14h–15h30 và 15h–16h chỉ cho bắt đầu từ 16h. Sự kiện cả ngày và lịch mới phát sinh trước duyệt được xử lý.
- Bản sao hỏng không ghi đè DB. Phục hồi bản tốt trên thư mục tạm giữ task, fact và lịch lặp, không gửi tin thử ra Telegram.
- Tin hoặc callback từ nhóm và tài khoản khác bị từ chối trước khi truy cập dữ liệu.
- Không có Gemini vẫn dùng được các lệnh cục bộ. Thao tác chỉ có qua AI phải báo rõ khi không khả dụng.

## Các đầu việc

### 6.1 • Đọc lịch bận tùy chọn

**Tệp liên quan** — `calendar_reader.py`, `karen.py`, `requirements.txt`, `.env.example`. Tạo mới nếu chưa có. Test trong `tests/test_calendar_1.py`.

**Đầu vào** — /private và owner filter. **Giao diện đề xuất** — `async busy_between(start: datetime, end: datetime) -> list[tuple[datetime, datetime]]`.

- [x] Viết `test_calendar_failure` và các ca biên trong cùng tệp. Fake provider hết quyền trả lỗi rõ ràng, không diễn giải thành lịch trống. Ngắt kết nối bỏ token cục bộ.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_calendar_1.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] Google Calendar chỉ đọc thời gian bận qua OAuth, kết nối cục bộ ngoài chat. Chọn SDK tương thích CI khi triển khai, lưu token ngoài git và log. /calendar hiển thị kết nối, cập nhật và ngắt kết nối. Tắt truy vấn trong chế độ riêng tư. Không gửi nội dung sự kiện cho Gemini.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(calendar): Đọc lịch bận tùy chọn` khi triển khai theo quy trình Git đã thống nhất.

### 6.2 • Ghép lịch với kế hoạch

**Tệp liên quan** — `planning.py`, `calendar_reader.py`, `karen.py`. Tạo mới nếu chưa có. Test trong `tests/test_calendar_2.py`.

**Đầu vào** — busy_between, draft_plan. **Giao diện đề xuất** — `free_slots(windows: list[tuple[datetime, datetime]], busy: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]`.

- [x] Viết `test_conflict` và các ca biên trong cùng tệp. Bận 14h–15h30 và 15h–16h chỉ cho bắt đầu từ 16h. Sự kiện cả ngày và lịch mới phát sinh trước duyệt được xử lý.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_calendar_2.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] /free trừ khoảng bận đã hợp nhất khỏi giờ rảnh, dùng khoảng nửa mở. Dùng lại khi lập và duyệt kế hoạch. Nếu lịch ngoài lỗi, chỉ dùng lịch nội bộ khi người dùng chọn và ghi rõ giới hạn. Không ghi ngược sự kiện.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(calendar): Ghép lịch với kế hoạch` khi triển khai theo quy trình Git đã thống nhất.

### 6.3 • Sao lưu và chạy liên tục

**Tệp liên quan** — `backup.py`, `docs/operations.md`, `docs/windows-startup.md`, `karen.py`. Tạo mới nếu chưa có. Test trong `tests/test_calendar_3.py`.

**Đầu vào** — SQLite backup, dispatch_due. **Giao diện đề xuất** — `backup_db(source: Path, target: Path) -> None`.

- [x] Viết `test_restore` và các ca biên trong cùng tệp. Bản sao hỏng không ghi đè DB. Phục hồi bản tốt trên thư mục tạm giữ task, fact và lịch lặp, không gửi tin thử ra Telegram.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_calendar_3.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] Tạo bản sao hằng ngày ngoài git, giới hạn quyền truy cập, giữ 7 bản tốt. Thử phục hồi vào đường dẫn mới, kiểm tra integrity_check, đối chiếu số bản ghi, hủy phiên và xác nhận cũ, đối soát nhắc trước bật gửi. Viết hướng dẫn Windows hoặc máy luôn bật, một tiến trình polling, log lần quét gần nhất, lỗi và giờ sao lưu, không ghi nội dung.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(calendar): Sao lưu và chạy liên tục` khi triển khai theo quy trình Git đã thống nhất.

## Nghiệm thu

- [x] Bổ sung test tích hợp ở `tests/test_karen.py` cho hai trường hợp cuối trong Review Focus với các lệnh và nút mới.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -v` và kiểm tra kết quả OK. Rà thay đổi với CI Python 3.11–3.13.
- [ ] Thử trên bot riêng. Thêm một lịch bận thử, kiểm tra gợi ý, ngắt kết nối và khôi phục dữ liệu trên bản sao.
- [x] Ghi kết quả, cập nhật README và hoàn tất commit kiểm thử tích hợp cùng tài liệu của giai đoạn.

## Kiểm chứng cục bộ

- 6.1 · 4d44913 · Đã thử lỗi cấp quyền, xóa token và riêng tư bằng provider giả.
- 6.2 · 0836bd7 · Đã thử bận chồng nhau, bận cả ngày và lịch thay đổi trước khi duyệt. Chỉ đọc lịch chính. Giờ rảnh dựa trên khung tuần do chủ tài khoản đặt.
- 6.3 · 1c4dd04 · Đã thử phục hồi, giữ bảy bản tốt và cách ly bản hỏng bằng SQLite tạm. Khi dừng bot cần chờ luồng sao lưu đóng tệp.
- 153 kiểm thử đạt trên Python 3.13. Đã kiểm tra ngăn truy cập ngoài chat riêng, không có Gemini, và trường hợp giờ bắt đầu trôi qua trong lúc chờ Google.
- Chưa chạy GitHub Actions, cấp quyền OAuth thật hoặc nghiệm thu Telegram thật.

# Karen 5 • Mục tiêu, lịch học và thói quen — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** “Chia kế hoạch học FastAPI thành 14 buổi, mỗi buổi 60 phút.”

**Architecture:** Gemini đề xuất nội dung, Python kiểm tra lịch. Chỉ ghi việc sau khi duyệt.

**Tech Stack:** Python, aiogram, asyncio, SQLite, unittest, Gemini tùy chọn.

**Spec:** [Lộ trình A+B](../specs/2026-12-27-karen-ab.md) · 6–9 ngày công. Thứ tự đề xuất sau [giai đoạn 4](2026-12-27-karen-04-companion.md).

## Global Constraints

- Python 3.11–3.13 theo CI, SQLite 3.37+ STRICT, aiogram 3, Gemini tùy chọn. Giữ /start, /add, /list, /reset và nút Xong.
- Một chủ tài khoản, chat riêng, kiểm tra lại trên từng callback. Dùng Asia/Ho_Chi_Minh cho ngày, lưu thời điểm bằng giây UTC, datetime có múi giờ.
- Không dùng dữ liệu thật trong kiểm thử. Dùng unittest, SQLite tạm, đồng hồ và client giả. Không ghi token, tin nhắn hay ký ức vào log.
- Trước khi đổi schema, sao lưu và thử khôi phục trên bản sao. Mỗi thay đổi tăng user_version, chạy được từ DB rỗng và bản trước. Không giữ giao dịch trong lúc gọi mạng.

## Review Focus

- Hai việc cùng ngày ưu tiên 1 đứng trước 3. Thời lượng âm bị từ chối. Task cũ vẫn hiển thị.
- 14 buổi với 10 chỗ chỉ đề xuất 10, báo thiếu 4. Hủy tạo 0 task. Hai lần duyệt chỉ ghi một bộ.
- Lịch thứ Hai–Tư–Sáu hoàn thành 2/3 cho kết quả 2/3. Tuần trống không chia 0. Hoàn thành 00h01 thứ Hai thuộc tuần mới.
- Tin hoặc callback từ nhóm và tài khoản khác bị từ chối trước khi truy cập dữ liệu.
- Không có Gemini vẫn dùng được các lệnh cục bộ. Thao tác chỉ có qua AI phải báo rõ khi không khả dụng.

## Các đầu việc

### Task 1: 5.1 • Ưu tiên và khung giờ

**Tệp liên quan** — `planning.py`, `tasks.py`, `migrations.py`, `karen.py`, `assistant.py`. Tạo mới nếu chưa có. Test trong `tests/test_planning_1.py`.

**Đầu vào** — TaskStore.list_open. **Giao diện đề xuất** — `rank_open(path: Path, today: date) -> list[int]`.

- [x] Viết `test_rank_order` và các ca biên trong cùng tệp. Hai việc cùng ngày ưu tiên 1 đứng trước 3. Thời lượng âm bị từ chối. Task cũ vẫn hiển thị.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_planning_1.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] Thêm priority 1–3 (1 cao nhất, mặc định 2), category, duration_min và bảng availability theo thứ. /edit sửa tên và thuộc tính, /availability đặt giờ rảnh. Xếp quá hạn trước, rồi gần hạn theo ngày, ưu tiên, ID. Dùng cho bản tin.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(planning): Ưu tiên và khung giờ` khi triển khai theo quy trình Git đã thống nhất.

### Task 2: 5.2 • Chia mục tiêu và duyệt kế hoạch

**Tệp liên quan** — `planning.py`, `migrations.py`, `assistant.py`, `karen.py`. Tạo mới nếu chưa có. Test trong `tests/test_planning_2.py`.

**Đầu vào** — rank_open, schedule. **Giao diện đề xuất** — `draft_plan(path: Path, goal: str, minutes: list[int], start: date) -> list[tuple[datetime, int]]`.

- [x] Viết `test_capacity` và các ca biên trong cùng tệp. 14 buổi với 10 chỗ chỉ đề xuất 10, báo thiếu 4. Hủy tạo 0 task. Hai lần duyệt chỉ ghi một bộ.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_planning_2.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] /plan nhận danh sách buổi thủ công hoặc Gemini đề xuất. Python xếp tuần tự vào giờ trống, trừ lịch đã đặt, báo số buổi thiếu chỗ. Lưu bản nháp có ID, phiên bản. Chỉ khi duyệt mới kiểm tra lại và ghi goals, tasks, khoảng bận, nhắc đã chọn trong một giao dịch. Từ chối duyệt trùng.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(planning): Chia mục tiêu và duyệt kế hoạch` khi triển khai theo quy trình Git đã thống nhất.

### Task 3: 5.3 • Thói quen và báo cáo tuần

**Tệp liên quan** — `progress.py`, `recurrence.py`, `briefings.py`, `karen.py`. Tạo mới nếu chưa có. Test trong `tests/test_planning_3.py`.

**Đầu vào** — next_occurrence, completed_at_utc, goals. **Giao diện đề xuất** — `weekly_report(path: Path, monday: date) -> str`.

- [x] Viết `test_week_boundary` và các ca biên trong cùng tệp. Lịch thứ Hai–Tư–Sáu hoàn thành 2/3 cho kết quả 2/3. Tuần trống không chia 0. Hoàn thành 00h01 thứ Hai thuộc tuần mới.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_planning_3.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] /habit dùng chuỗi lặp, phân biệt bỏ qua và hoàn thành. /week hiển thị số kỳ xong trên số kỳ đến hạn, chuỗi liên tiếp theo lịch, tiến độ từng mục tiêu. Cho đề xuất lịch bù qua bản nháp. Báo cáo chủ động cần bật riêng.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(planning): Thói quen và báo cáo tuần` khi triển khai theo quy trình Git đã thống nhất.

## Nghiệm thu

- [x] Bổ sung test tích hợp ở `tests/test_karen.py` cho hai trường hợp cuối trong Review Focus với các lệnh và nút mới.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -v` và kiểm tra kết quả OK. Rà thay đổi với CI Python 3.11–3.13.
- [ ] Thử trên bot riêng. Xem trước lịch, bỏ một buổi, duyệt, đánh dấu xong và kiểm tra tiến độ tuần.
- [x] Ghi kết quả, cập nhật README và hoàn tất commit kiểm thử tích hợp cùng tài liệu của giai đoạn.

## Kiểm chứng cục bộ

- 139 kiểm thử cục bộ đạt. Đã thử bằng SQLite tạm, Telegram và Gemini giả lập, gồm duyệt trùng, lịch thiếu chỗ, thay đổi giờ rảnh trước duyệt, bỏ buổi và tiến độ tuần. Chưa nghiệm thu Telegram thật hoặc chạy GitHub Actions.
- Mặc định tìm chỗ trong 14 ngày tính cả hôm nay. Chỉ tính giờ rảnh đã đặt và khoảng bận nội bộ. Bản nháp mới thay thế bản cũ.

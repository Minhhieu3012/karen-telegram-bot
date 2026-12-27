# Karen 3 • Bộ nhớ có kiểm soát — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** “Nhớ giúp mình mục tiêu TOEIC 800.”

**Architecture:** Tách dữ liệu dài hạn khỏi phiên Gemini. Áp dụng quyền chia sẻ trước khi tạo prompt.

**Tech Stack:** Python, aiogram, asyncio, SQLite, unittest, Gemini tùy chọn.

**Spec:** [Lộ trình A+B](../specs/2026-12-27-karen-ab.md) · 4–6 ngày công. Thứ tự đề xuất sau [giai đoạn 2](2026-12-27-karen-02-routine.md).

## Global Constraints

- Python 3.11–3.13 theo CI, SQLite 3.37+ STRICT, aiogram 3, Gemini tùy chọn. Giữ /start, /add, /list, /reset và nút Xong.
- Một chủ tài khoản, chat riêng, kiểm tra lại trên từng callback. Dùng Asia/Ho_Chi_Minh cho ngày, lưu thời điểm bằng giây UTC, datetime có múi giờ.
- Không dùng dữ liệu thật trong kiểm thử. Dùng unittest, SQLite tạm, đồng hồ và client giả. Không ghi token, tin nhắn hay ký ức vào log.
- Trước khi đổi schema, sao lưu và thử khôi phục trên bản sao. Mỗi thay đổi tăng user_version, chạy được từ DB rỗng và bản trước. Không giữ giao dịch trong lúc gọi mạng.

## Review Focus

- Xác nhận hết hạn hoặc sai người không lưu. Sửa mục tiêu chỉ còn một giá trị hiện hành.
- Sau /reset chỉ mục được phép vào prompt. Sau /forget không gửi lại mục cũ hay ID cũ. Văn bản lưu không có quyền cấp phép thao tác.
- Restart vẫn chặn client, /list hoạt động. Tắt chế độ không gửi bù.
- Tin hoặc callback từ nhóm và tài khoản khác bị từ chối trước khi truy cập dữ liệu.
- Không có Gemini vẫn dùng được các lệnh cục bộ. Thao tác chỉ có qua AI phải báo rõ khi không khả dụng.

## Các đầu việc

### Task 1: 3.1 • Lưu và quản lý ký ức

**Tệp liên quan** — `memory.py`, `migrations.py`, `karen.py`. Tạo mới nếu chưa có. Test trong `tests/test_memory_1.py`.

**Đầu vào** — migrate, bộ lọc owner. **Giao diện đề xuất** — `save_fact(path: Path, key: str, value: str, share: bool) -> int`.

- [x] Viết `test_explicit_save` và các ca biên trong cùng tệp. Xác nhận hết hạn hoặc sai người không lưu. Sửa mục tiêu chỉ còn một giá trị hiện hành.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_memory_1.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] Tạo facts(id,key,value,share,revision,updated_at_utc). /remember cho xem trước, xác nhận theo ID và revision trong 10 phút. Mặc định chỉ lưu cục bộ. /memories xem và sửa, /forget xóa có xác nhận. Không tự trích ký ức từ chat.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(memory): Lưu và quản lý ký ức` khi triển khai theo quy trình Git đã thống nhất.

### Task 2: 3.2 • Ngữ cảnh và quyền quên

**Tệp liên quan** — `memory.py`, `assistant.py`, `karen.py`. Tạo mới nếu chưa có. Test trong `tests/test_memory_2.py`.

**Đầu vào** — save_fact, KarenAssistant.reply và reset. **Giao diện đề xuất** — `context_for(path: Path, keys: set[str]) -> list[str]`.

- [x] Viết `test_forget_context` và các ca biên trong cùng tệp. Sau /reset chỉ mục được phép vào prompt. Sau /forget không gửi lại mục cũ hay ID cũ. Văn bản lưu không có quyền cấp phép thao tác.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_memory_2.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] Chọn tối đa 5 mục liên quan đã cho phép chia sẻ, dưới dạng dữ liệu. Sửa, xóa hoặc thu hồi quyền phải bỏ previous_interaction_id. /reset giữ facts và hủy xác nhận đang chờ. Giải thích xóa cục bộ không thu hồi dữ liệu đã gửi.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(memory): Ngữ cảnh và quyền quên` khi triển khai theo quy trình Git đã thống nhất.

### Task 3: 3.3 • Chế độ riêng tư

**Tệp liên quan** — `karen.py`, `assistant.py`, `memory.py`. Tạo mới nếu chưa có. Test trong `tests/test_memory_3.py`.

**Đầu vào** — KarenAssistant.reset. **Giao diện đề xuất** — `set_private(path: Path, enabled: bool) -> None`.

- [x] Viết `test_private_restart` và các ca biên trong cùng tệp. Restart vẫn chặn client, /list hoạt động. Tắt chế độ không gửi bù.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_memory_3.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] /private on chặn gửi tin mới tới Gemini, xóa tham chiếu phiên, giữ lệnh cục bộ và nhắc việc. Hiển thị trạng thái khi /start. /private off tạo phiên mới. Giải thích tin vẫn qua Telegram.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(memory): Chế độ riêng tư` khi triển khai theo quy trình Git đã thống nhất.

## Nghiệm thu

- [x] Bổ sung test tích hợp ở `tests/test_karen.py` cho hai trường hợp cuối trong Review Focus với các lệnh và nút mới.
- [ ] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -v` và kiểm tra kết quả OK. Rà thay đổi với CI Python 3.11–3.13.
- [ ] Thử trên bot riêng. Lưu, /reset, hỏi lại, sửa thành 850 rồi xóa. Kiểm tra payload ở từng bước.
- [x] Ghi kết quả, cập nhật README và hoàn tất commit kiểm thử tích hợp cùng tài liệu của giai đoạn.

## Kiểm chứng trên nhánh Phase 3

- Đã chạy 105 kiểm thử cục bộ. Đã dùng SQLite tạm, dispatcher aiogram, Telegram và Gemini giả lập. Đã thử lưu, xem, sửa, xóa, hủy, quyền chia sẻ, đặt lại phiên và chế độ riêng tư. Chưa chạy trên bot Telegram riêng hoặc CI.
- Bản xem trước chỉ ở trong RAM. Khởi động lại sẽ hủy yêu cầu. Khi sửa, quyền chia sẻ trở về cục bộ.
- Lượt tư vấn có ký ức dùng dữ liệu JSON và không cấp công cụ. Lượt quản lý công việc dùng luồng riêng.

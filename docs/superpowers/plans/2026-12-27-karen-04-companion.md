# Karen 4 • Tính cách và trò chuyện đồng hành — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** “Gọi mình là Hiếu, nói ngắn gọn. Tối nay mình chỉ muốn trò chuyện.”

**Architecture:** Thiết lập giọng điệu độc lập với quyền thực thi. Tin chủ động dùng vòng lặp gửi có sẵn.

**Tech Stack:** Python, aiogram, asyncio, SQLite, unittest, Gemini tùy chọn.

**Spec:** [Lộ trình A+B](../specs/2026-12-27-karen-ab.md) · 3–5 ngày công. Thứ tự đề xuất sau [giai đoạn 3](2026-12-27-karen-03-memory.md).

## Global Constraints

- Python 3.11–3.13 theo CI, SQLite 3.37+ STRICT, aiogram 3, Gemini tùy chọn. Giữ /start, /add, /list, /reset và nút Xong.
- Một chủ tài khoản, chat riêng, kiểm tra lại trên từng callback. Dùng Asia/Ho_Chi_Minh cho ngày, lưu thời điểm bằng giây UTC, datetime có múi giờ.
- Không dùng dữ liệu thật trong kiểm thử. Dùng unittest, SQLite tạm, đồng hồ và client giả. Không ghi token, tin nhắn hay ký ức vào log.
- Trước khi đổi schema, sao lưu và thử khôi phục trên bản sao. Mỗi thay đổi tăng user_version, chạy được từ DB rỗng và bản trước. Không giữ giao dịch trong lúc gọi mạng.

## Review Focus

- Sau restart /start và bản tin dùng tên đã chọn. Tên có dấu < không phá định dạng.
- ‘Hôm nay mình mệt quá’ không tạo việc. Fake client đòi xóa trong /chat bị chặn.
- Tạm dừng qua restart đủ 7 ngày, không chặn deadline. Không gửi bù lời hỏi thăm.
- Tin hoặc callback từ nhóm và tài khoản khác bị từ chối trước khi truy cập dữ liệu.
- Không có Gemini vẫn dùng được các lệnh cục bộ. Thao tác chỉ có qua AI phải báo rõ khi không khả dụng.

## Các đầu việc

### Task 1: 4.1 • Cách giao tiếp

**Tệp liên quan** — `profile.py`, `karen.py`, `assistant.py`, `briefings.py`. Tạo mới nếu chưa có. Test trong `tests/test_companion_1.py`.

**Đầu vào** — TaskStore.get_state và set_state. **Giao diện đề xuất** — `load_style(path: Path) -> tuple[str, str, bool]`.

- [x] Viết `test_style_restart` và các ca biên trong cùng tệp. Sau restart /start và bản tin dùng tên đã chọn. Tên có dấu < không phá định dạng.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_companion_1.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] /style chọn tên gọi, giọng thân thiện hoặc chuyên nghiệp, bật tắt emoji. Dùng chung trong mẫu tin và chỉ dẫn AI. Giữ mặc định Boss, escape tên khi hiển thị, báo trước phần gửi AI.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(companion): Cách giao tiếp` khi triển khai theo quy trình Git đã thống nhất.

### Task 2: 4.2 • Chế độ tâm sự

**Tệp liên quan** — `assistant.py`, `karen.py`, `gemini_client.py`. Tạo mới nếu chưa có. Test trong `tests/test_companion_2.py`.

**Đầu vào** — KarenAssistant.reply, GeminiInteractionClient.create. **Giao diện đề xuất** — `tools_for_mode(mode: str) -> list[dict]`.

- [x] Viết `test_chat_only` và các ca biên trong cùng tệp. ‘Hôm nay mình mệt quá’ không tạo việc. Fake client đòi xóa trong /chat bị chặn.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_companion_2.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] /chat bỏ snapshot việc, không cấp công cụ sửa dữ liệu và chặn tại nơi thực thi. /work khôi phục. Đổi chế độ tạo phiên mới. Lệnh trực tiếp vẫn chạy. Hỏi lại khi yêu cầu mơ hồ.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(companion): Chế độ tâm sự` khi triển khai theo quy trình Git đã thống nhất.

### Task 3: 4.3 • Hỏi thăm vừa đủ

**Tệp liên quan** — `checkins.py`, `delivery.py`, `karen.py`. Tạo mới nếu chưa có. Test trong `tests/test_companion_3.py`.

**Đầu vào** — load_style, giờ yên tĩnh giai đoạn 2. **Giao diện đề xuất** — `should_check_in(path: Path, now: datetime) -> bool`.

- [x] Viết `test_pause` và các ca biên trong cùng tệp. Tạm dừng qua restart đủ 7 ngày, không chặn deadline. Không gửi bù lời hỏi thăm.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_companion_3.py" -v`. Xác nhận thất bại do thiếu hành vi đang xét.
- [x] /checkin mặc định tắt. Chọn giờ và ngày. Tối đa một lần/ngày, gộp bản tin cùng giờ. Nút Tạm dừng 7 ngày hoặc Tắt. Dùng mẫu cục bộ, không tự lưu tâm trạng hay truy hỏi khi im lặng.
- [x] Chạy lại lệnh trên, tất cả ca phải đạt. Ghi ví dụ sử dụng hoặc thay đổi schema vào tài liệu tương ứng.
- [x] Sau khi rà diff, chỉ stage tệp của đầu việc và tạo commit `feat(companion): Hỏi thăm vừa đủ` khi triển khai theo quy trình Git đã thống nhất.

## Nghiệm thu

- [x] Bổ sung test tích hợp ở `tests/test_karen.py` cho hai trường hợp cuối trong Review Focus với các lệnh và nút mới.
- [x] Chạy `.\.venv\Scripts\python.exe -m unittest discover -s tests -v` và kiểm tra kết quả OK. Rà thay đổi với CI Python 3.11–3.13.
- [ ] Thử trên bot riêng. Đổi cách xưng hô, tâm sự, tạm ngưng hỏi thăm và kiểm tra lời nhắc đã đặt.
- [x] Ghi kết quả, cập nhật README và hoàn tất commit kiểm thử tích hợp cùng tài liệu của giai đoạn.

## Kết quả cục bộ

- Đã đạt 122 kiểm thử cục bộ. Dùng SQLite tạm, đồng hồ cố định, dispatcher aiogram và client giả. Đã kiểm tra phong cách qua restart, cô lập phiên, chặn công cụ, hạn nhắc trong lúc tạm dừng, giờ yên tĩnh, chống gửi trùng và nút cũ.
- Dùng companion.py để tránh trùng tên với profile trong thư viện chuẩn. Không đổi schema. Lưu thiết lập trong assistant_state.
- Đã rà cấu hình CI Python 3.11–3.13. Chưa chạy GitHub Actions hoặc thử trên Telegram thật.

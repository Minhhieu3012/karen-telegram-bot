# Thiết kế: Trợ lý hội thoại tự nhiên cho Karen bằng Gemini API (Cách 3)

**Ngày:** 2026-12-14  
**Trạng thái:** Đã qua kiểm tra kỹ thuật — chờ chủ dự án phê duyệt  
**Phạm vi:** Dự án hoàn chỉnh (Project)

---

## 1. Mục tiêu & Lý do (Intent & Why)

Hiện tại Karen chỉ phản hồi 3 lệnh cứng (`/start`, `/add <tên việc> [| YYYY-MM-DD]`, `/list`) cùng nút bấm inline **Xong** / phân trang, còn toàn bộ tin nhắn chat bình thường đều bị bỏ qua. Trải nghiệm vì vậy khá khô cứng và chưa giống một trợ lý cá nhân.

Bản nâng cấp này nhắm tới hai mục tiêu song hành:
1. **Trải nghiệm người dùng kiểu Iron Man (JARVIS / Karen):** Boss có thể nhắn tiếng Việt tự nhiên để trò chuyện và quản lý công việc (thêm, xem, hoàn thành, dời hạn, xóa việc) mà không cần nhớ cú pháp lệnh hay định dạng ngày `YYYY-MM-DD`.
2. **Chất lượng kỹ thuật phù hợp đưa vào CV Python Backend Developer:** Tích hợp LLM theo chuẩn backend thực tế — tách lớp rõ ràng, AI tương tác với dữ liệu chỉ qua Function Calling có kiểm soát, I/O bất đồng bộ không chặn event loop, bảo vệ secret khỏi log, chịu lỗi mượt mà, và toàn bộ bộ test chạy 100% offline không cần API key thật.

---

## 2. Goals, Non-Goals & Anti-Goals

### Goals
- Hỗ trợ hội thoại tiếng Việt tự nhiên nhiều lượt trong chat riêng với chủ bot, mang phong cách Karen / JARVIS (xưng **em**, gọi **Boss**, điềm đạm, sắc sảo, ngắn gọn, thỉnh thoảng dí dỏm nhẹ).
- Hỗ trợ đủ 5 thao tác công việc qua Gemini Function Calling:
  1. Xem danh sách việc đang mở (phân nhóm theo giờ Việt Nam: **Hôm nay**, **Sắp tới**, **Còn dang dở**).
  2. Thêm một hoặc nhiều việc với ngày tự nhiên (ví dụ: *"hôm nay"*, *"mai"*, *"thứ 6 tuần này"*, *"20/12"*).
  3. Đánh dấu hoàn thành việc.
  4. Dời ngày hạn của việc đang mở (`reschedule_task`).
  5. Xóa việc an toàn có xác nhận bắt buộc ở tầng backend (`delete_task`).
- Duy trì ngữ cảnh hội thoại qua nhiều lượt (và sống sót sau khi khởi động lại bot) bằng Gemini Interactions API (`previous_interaction_id`) lưu trong SQLite, có tự phục hồi khi ngữ cảnh phía server hết hạn và lệnh `/reset` để bắt đầu cuộc trò chuyện mới.
- Giữ nguyên các lệnh nhanh (`/start`, `/add`, `/list`) và nút bấm inline (**Xong**, chuyển trang) chạy tức thì, không gọi Gemini và không tốn token.
- Cập nhật `/start` để giới thiệu cả chế độ chat tự nhiên, các thao tác mới và lệnh `/reset`.
- Đảm bảo kỷ luật production: không rò rỉ `KAREN_BOT_TOKEN` và `GEMINI_API_KEY` trong log/`repr`, hiển thị trạng thái đang gõ (`typing`), có timeout, giới hạn vòng lặp tool, xử lý lỗi có fallback, và bộ kiểm thử offline toàn diện.

### Non-Goals
- Hỗ trợ nhiều người dùng hoặc chat nhóm (giữ nguyên mô hình bot cá nhân khóa theo `KAREN_OWNER_ID` và `ChatType.PRIVATE`).
- Nhắc việc chủ động theo giờ (push reminder / cron).
- Xử lý giọng nói (voice note), hình ảnh, tìm kiếm web hay đồng bộ lịch bên thứ ba (chỉ xử lý tin nhắn chữ trong phạm vi này).
- Chuyển đổi cơ sở dữ liệu sang Postgres hoặc ORM (giữ SQLite với bảng `STRICT`).

### Anti-Goals (Thất bại dù code vẫn chạy)
- **Xóa hoặc chốt nhầm việc:** Karen xóa việc khi Boss chưa xác nhận rõ ràng, hoặc tự đoán bừa khi có nhiều việc trùng/gần giống tên.
- **Ảo giác trạng thái dữ liệu:** Karen báo đã thêm/xong/dời/xóa việc trong khi tool backend thực tế thất bại hoặc chưa được gọi.
- **Lộ bí mật:** `GEMINI_API_KEY` hoặc `KAREN_BOT_TOKEN` xuất hiện trong `data/karen.log`, thông báo lỗi cấu hình, hoặc `repr(Settings)`.
- **Đứng bot hoặc sập vòng polling:** Gọi SDK đồng bộ làm chặn event loop của `aiogram`, vòng lặp tool vô hạn, hoặc lỗi API từ Gemini làm dừng tiến trình bot.
- **Phá vỡ khả năng chạy/test offline:** Yêu cầu key Gemini thật để chạy `unittest`, hoặc khiến `/add` / `/list` ngừng hoạt động khi Gemini lỗi hay chưa cấu hình key.

---

## 3. Ràng buộc kỹ thuật (Constraints)

- **Môi trường:** Python 3.11+ trên Windows (hiện chạy Python 3.13 trong `.venv`), SQLite 3.37+ hỗ trợ bảng `STRICT`.
- **SDK & API Gemini:** Dùng SDK chính thức `google-genai>=3.8.0` và **Interactions API** (`client.aio.interactions.create`) trên `v1` ổn định. Không dùng SDK cũ `google-generativeai`, không dùng `generateContent` cũ, không dùng model đã deprecated (`gemini-2.5-*`, `gemini-2.0-*`, `gemini-1.5-*`).
- **Model mặc định:** `gemini-4-hydrogen` (nhanh, cân bằng cho function calling), cho phép đổi qua biến môi trường `KAREN_GEMINI_MODEL` (ví dụ `gemini-3.5-flash-lite`).
- **Múi giờ:** Mọi mốc ngày tương đối ("hôm nay", "ngày mai", "thứ 6") quy chiếu tuyệt đối theo `Asia/Ho_Chi_Minh`.
- **Lưu trữ phía Gemini:** Interactions API lưu trạng thái mặc định (`store=True`; free tier giữ 1 ngày, paid tier giữ 55 ngày). Tham số `system_instruction` và `tools` mang phạm vi từng lượt gọi (interaction-scoped), nên **bắt buộc truyền lại ở mọi lượt** `interactions.create`.
- **Giới hạn Telegram:** Mỗi tin nhắn tối đa 4096 đơn vị UTF-16. Phản hồi tự do từ LLM có thể chứa ký tự `<`, `>`, `&` hoặc Markdown không khớp chuẩn HTML của Telegram, nên phản hồi từ assistant sẽ được gửi ở dạng **plain text** (không bật `ParseMode.HTML`) và tự động tách tin nhắn nếu vượt 4096 đơn vị UTF-16, tránh lỗi `TelegramBadRequest: can't parse entities`.

---

## 4. Các hướng tiếp cận đã cân nhắc (Approaches)

1. **Cách 1 — Interactions API + Function Calling trên 3 thao tác hiện có (`list`, `add`, `complete`):** Gọn, sạch, ít rủi ro, nhưng chưa cho phép dời lịch hay xóa việc bằng lời nói tự nhiên.
2. **Cách 2 — Structured Output JSON Router + mẫu câu Python:** Chỉ tốn 1 lượt API mỗi tin nhắn, nhưng kém tự nhiên với yêu cầu gộp nhiều ý hoặc hỏi đáp làm rõ nhiều lượt, dễ phình logic `if/else`.
3. **Cách 3 *(Chủ dự án đã chọn)* — Interactions API + Function Calling + Stateful `previous_interaction_id` + mở rộng dời lịch & xóa việc an toàn:** Đem lại trải nghiệm trợ lý cá nhân trọn vẹn nhất kiểu Iron Man đồng thời thể hiện sâu nhất năng lực thiết kế backend Python (tool loop, cơ chế xác nhận 2 bước ở tầng backend, khôi phục trạng thái hết hạn, đồng bộ concurrency và offline test).

---

## 5. Kiến trúc & Quyết định thiết kế

Các mục đánh dấu **[Đề xuất kỹ thuật]** là quyết định thiết kế mặc định của kiến trúc sư; chủ dự án có thể chỉnh lại trước khi chốt.

### 5.1. Cấu trúc module

```
d:\karen-telegram-bot\
├── tasks.py        # Tầng domain & lưu trữ SQLite (tasks + assistant_state)
├── assistant.py    # [MỚI] Tầng điều phối AI (Protocol client, Gemini adapter, tool loop, persona)
├── karen.py        # Tầng giao tiếp Telegram, cấu hình Settings, secret redaction, lifecycle
└── tests/
    ├── test_karen.py       # Luồng Telegram, quyền truy cập, /start, /reset, Settings
    ├── test_tasks.py       # [MỚI] Kiểm thử chuyên sâu TaskStore (reschedule, delete, state)
    ├── test_assistant.py   # [MỚI] Kiểm thử offline KarenAssistant với fake client
    └── test_background.py  # Retry mạng & redaction nhiều secret trong log
```

### 5.2. Tầng dữ liệu (`tasks.py`)

Giữ nguyên bảng `tasks` hiện có (tương thích ngược 100% với tệp `data/tasks.sqlite3` đang chạy), bổ sung thêm bảng trạng thái gọn:

```sql
CREATE TABLE IF NOT EXISTS assistant_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT;
```

Các phương thức trên `TaskStore`:
- `add(title: str, due_date: date) -> Task`: Mở rộng trả về `Task` vừa tạo (chứa `id` mới từ `RETURNING id, title, due_date`, tương thích ngược với caller cũ bỏ qua giá trị trả về).
- `get(task_id: int) -> Task | None` *(kèm trạng thái `is_done` nếu cần, hoặc `Task` hiện tại và tách rõ open/all)*: **[Đề xuất kỹ thuật]** giữ `Task(id, title, due_date)` không đổi để không phá code cũ, và thêm `get_open(task_id: int) -> Task | None` (hoặc `is_done: bool` mặc định `False` nếu cần phân biệt). Cụ thể hơn:
  - `reschedule(task_id: int, new_due_date: date) -> tuple[Task | None, str]`:
    - Cập nhật `due_date` khi `id = ? AND is_done = 0`.
    - Trả về trạng thái rõ ràng: `"updated"` (kèm `Task` sau khi cập nhật), `"already_done"` (việc đã hoàn thành nên không dời hạn), hoặc `"not_found"`.
  - `delete(task_id: int) -> Task | None`:
    - Thực thi `DELETE FROM tasks WHERE id = ? RETURNING id, title, due_date`. Trả về `Task` đã xóa nếu tồn tại, hoặc `None` nếu không tìm thấy.
  - `get_state(key: str) -> str | None`, `set_state(key: str, value: str) -> None`, `delete_state(key: str) -> None`: Đọc/ghi/xóa khóa trạng thái (`last_interaction_id`, `pending_delete`).

### 5.3. Tầng điều phối AI (`assistant.py`)

#### Trừu tượng hóa client (`InteractionClient` Protocol)
- Định nghĩa một `Protocol` tối giản đại diện cho việc gọi Interactions API bất đồng bộ (`create(...)`) và đóng tài nguyên (`aclose()`).
- `GeminiInteractionClient` bọc `google.genai.Client(api_key=..., http_options={"timeout": timeout_ms})` và gọi `await client.aio.interactions.create(...)`.
- Nhờ có `Protocol`, `KarenAssistant` nhận `InteractionClient` qua dependency injection và có thể unit test toàn diện 100% offline.

#### Persona & `system_instruction` **[Đề xuất kỹ thuật]**
- Mỗi lượt gọi tạo `system_instruction` động chứa:
  - Ngày hiện tại và thứ trong tuần theo giờ Việt Nam (`Asia/Ho_Chi_Minh`), ví dụ: `Hôm nay là Thứ Hai, 14/12/2026 (giờ Việt Nam, UTC+7)`.
  - Tính cách Karen: lấy cảm hứng từ JARVIS & Karen trong phim Iron Man / Spider-Man — điềm đạm, thông minh, trung thành, gần gũi vừa đủ; xưng **em**, gọi người dùng là **Boss**; trả lời ngắn gọn, tự nhiên bằng tiếng Việt, thỉnh thoảng dí dỏm nhẹ đúng ngữ cảnh, không dài dòng hay sến.
  - Quy tắc dữ liệu bắt buộc:
    - Không bao giờ tự bịa danh sách việc hay mã `#id`. Khi cần thao tác theo tên việc, luôn gọi `list_tasks` trước để lấy đúng `#id`.
    - Nếu nhiều việc đang mở cùng khớp tên/mô tả mơ hồ, hỏi lại Boss chọn mã `#id` nào trước khi đánh dấu xong, dời lịch hoặc xóa.
    - Chỉ khẳng định đã thay đổi dữ liệu khi tool trả về `"ok": true`.
    - Khi `delete_task` trả về `"status": "confirmation_required"`, phải hỏi xác nhận rõ ràng (nêu mã `#id`, tên việc, ngày hạn) và chỉ gọi xóa lại sau khi Boss đồng ý.
    - Đầu ra là văn bản thuần gọn gàng (tránh spam Markdown phức tạp vì Telegram gửi dạng plain text).

#### Bộ 5 Tools khai báo cho Gemini
Tất cả tool đều trả về JSON-serializable `dict` có cấu trúc nhất quán (`{"ok": True, ...}` hoặc `{"ok": False, "error": "..."}`), kiểm tra chặt kiểu dữ liệu và giới hạn số nguyên `0 < task_id <= 2**63 - 1`, ngày chuẩn `YYYY-MM-DD` trước khi chạm SQLite:

1. `list_tasks()`  
   - Trả về danh sách việc đang mở chia 3 nhóm (`Hôm nay`, `Sắp tới`, `Còn dang dở`) cùng `id`, `title`, `due_date` (`YYYY-MM-DD`) và tổng số việc.
2. `add_task(title: str, due_date: str | None = None)`  
   - Cắt khoảng trắng đầu/cuối của `title`; từ chối nếu rỗng.
   - Nếu `due_date` rỗng/bỏ qua, mặc định lấy ngày hôm nay theo `Asia/Ho_Chi_Minh`. Nếu có giá trị, kiểm tra hợp lệ `YYYY-MM-DD`.
   - Lưu vào SQLite và trả về `task` vừa tạo (`id`, `title`, `due_date`).
3. `complete_task(task_id: int)`  
   - Gọi `store.complete(task_id)`. Trả rõ trạng thái `"completed"`, `"already_done"`, hoặc `"not_found"`.
4. `reschedule_task(task_id: int, new_due_date: str)`  
   - Kiểm tra `new_due_date` hợp lệ `YYYY-MM-DD`, gọi `store.reschedule(task_id, parsed_date)`.
   - Trả rõ trạng thái `"updated"`, `"already_done"`, hoặc `"not_found"`.
5. `delete_task(task_id: int)` — **Xác nhận 2 bước cưỡng chế ở tầng backend** **[Đề xuất kỹ thuật]**
   - Không chỉ trông chờ vào prompt: backend dùng trạng thái `pending_deletes` (lưu map `{task_id: armed_turn}` trong `assistant_state` để hỗ trợ cả trường hợp Boss yêu cầu xóa nhiều việc cùng lúc, đồng thời chặn tuyệt đối việc LLM tự gọi xóa 2 lần trong cùng một lượt tin nhắn).
   - **Lượt 1** (ví dụ Boss nhắn *"xóa việc test đi"*): `delete_task(task_id)` kiểm tra việc có tồn tại không; nếu có và chưa được vũ trang từ lượt trước, backend lưu `pending_deletes[task_id] = current_turn` rồi trả về `{"ok": False, "status": "confirmation_required", "task": {...}}`. Karen hỏi lại Boss xác nhận.
   - **Lượt 2** (Boss nhắn *"ừ xóa đi"*): `delete_task(task_id)` thấy `task_id` nằm trong `pending_deletes` với `armed_turn < current_turn` → thực thi `store.delete(task_id)`, gỡ `task_id` khỏi `pending_deletes`, và trả về `{"ok": True, "status": "deleted", "task": {...}}`.
   - Cuối mỗi lượt tin nhắn, mọi mục trong `pending_deletes` có `armed_turn < current_turn` (tức đã hỏi từ lượt trước nhưng Boss không xác nhận xóa) sẽ tự động được dọn sạch để tránh trạng thái xác nhận cũ bị treo.

#### Vòng lặp gọi tool, đồng bộ hóa & phục hồi lỗi
- **Concurrency lock:** `KarenAssistant` giữ một `asyncio.Lock` để tuần tự hóa các tin nhắn từ Boss, tránh race condition làm lệch chuỗi `previous_interaction_id` khi Boss gửi 2 tin nhắn liên tiếp nhanh.
- **Tool loop:** Trong mỗi lượt tin nhắn, lặp tối đa `MAX_TOOL_ROUNDS = 5`:
  1. Gửi `input` kèm `model`, `system_instruction`, `tools`, và `previous_interaction_id` (nếu có).
  2. Lấy tất cả step có `type == "function_call"`. Nếu không có, thoát vòng lặp và trả về `interaction.output_text`.
  3. Nếu có một hoặc nhiều `function_call`, thực thi lần lượt và gom kết quả thành danh sách `[{"type": "function_result", "call_id": ..., "name": ..., "result": ...}]`, rồi tiếp tục vòng lặp với `previous_interaction_id = interaction.id`.
  4. Nếu vượt `MAX_TOOL_ROUNDS` mà model chưa trả câu kết, dừng an toàn và báo Boss một câu lịch sự.
- **Tự phục hồi `previous_interaction_id` hết hạn:** Nếu lượt gọi đầu tiên dùng `previous_interaction_id` gặp lỗi phía API do interaction cũ không tồn tại/hết hạn (ví dụ quá 1 ngày ở free tier), backend xóa `last_interaction_id` trong SQLite và thử gọi lại đúng **1 lần** như cuộc trò chuyện mới.
- **Cập nhật trạng thái sau lượt thành công:** Chỉ lưu `last_interaction_id` mới vào SQLite khi vòng lặp hoàn tất (không bị mắc kẹt giữa chừng ở `requires_action`), tránh làm kẹt phiên chat ở trạng thái chờ `function_result`.
- **Timeout & Fallback:** Đặt timeout gọi API (mặc định **30 giây**). Khi gặp timeout, lỗi mạng, lỗi quota (429), hoặc lỗi xác thực, ghi log có che secret và trả câu trả lời giữ đúng phong cách Karen (ví dụ: *"Boss ơi, kết nối AI của em đang tạm trục trặc. Boss vẫn dùng nhanh `/add` và `/list` bình thường nhé."*).

### 5.4. Tầng Telegram & Cấu hình (`karen.py`)

- **`Settings`:**
  - `KAREN_BOT_TOKEN`: bắt buộc (`repr=False`).
  - `KAREN_OWNER_ID`: bắt buộc, số nguyên dương.
  - `GEMINI_API_KEY`: **[Đề xuất kỹ thuật]** tùy chọn (`str | None = None`, `repr=False`). Khi có key, bật chế độ chat tự nhiên; khi chưa đặt, bot vẫn khởi chạy bình thường với `/start`, `/add`, `/list`, và nếu Boss nhắn văn bản thường sẽ báo nhẹ cần thêm `GEMINI_API_KEY` vào `.env`.
  - `KAREN_GEMINI_MODEL`: tùy chọn, mặc định `"gemini-4-hydrogen"`.
- **Che secret trong log:** Mở rộng `TokenRedactingFormatter` thành `SecretRedactingFormatter` che cả `KAREN_BOT_TOKEN` (`[TOKEN]`) lẫn `GEMINI_API_KEY` (`[GEMINI_API_KEY]`).
- **Định tuyến lệnh & tin nhắn trong `create_dispatcher`:**
  - Bộ lọc chủ sở hữu (`ChatType.PRIVATE`, `chat.id == owner_id`, `from_user.id == owner_id`) áp dụng chung cho **toàn bộ** `dispatcher.message` và `dispatcher.callback_query` — bảo đảm người lạ và nhóm chat không thể kích hoạt Gemini (tránh lộ dữ liệu lẫn tốn quota).
  - `/start`: Cập nhật nội dung giới thiệu rõ cả trò chuyện tự nhiên (khi Gemini sẵn sàng) lẫn các lệnh nhanh `/add`, `/list`, `/reset` và nút **Xong**.
  - `/add`, `/list`, callback `done:<id>` / `page:<n>`: Giữ nguyên tốc độ tức thì.
  - `/reset`: Xóa `last_interaction_id` và `pending_delete` trong `TaskStore`, phản hồi kiểu Karen (*"Đã làm mới cuộc trò chuyện rồi, Boss. Em sẵn sàng nghe lệnh mới."*).
  - Lệnh lạ dạng `/...`: **[Đề xuất kỹ thuật]** trả lời ngắn gọn báo lệnh chưa hỗ trợ và gợi ý nhắn tự nhiên hoặc gõ `/start` (tránh cảm giác bot im lặng).
  - Tin nhắn văn bản thường (`F.text & ~F.text.startswith("/")`):
    - Gửi `ChatAction.TYPING` trước khi gọi `assistant.reply(text)`.
    - Gửi câu trả lời plain text; nếu vượt 4096 UTF-16 code units thì tách thành nhiều tin nhắn gọn theo ranh giới dòng.
- **Vòng đời tài nguyên:** Đóng `GeminiInteractionClient` gọn gàng khi `run()` thoát (qua `async with` / `try...finally`).

### 5.5. Giao diện dòng chat minh họa

> **Boss:** Hôm nay anh có việc gì thế Karen?  
> **Karen:** Chào Boss. Hôm nay Boss có 1 việc là #2 Rà PR, và còn 1 việc dang dở từ 13/12 là #1 Kiểm tra ma trận RFP. Boss muốn xử lý việc nào trước không?
>
> **Boss:** Dời cái kiểm tra RFP sang thứ 6 tuần này, rồi xóa giúp anh việc Rà PR nhé  
> **Karen:** Em đã dời #1 Kiểm tra ma trận RFP sang ngày 18/12/2026 rồi ạ. Còn việc #2 Rà PR (hạn 14/12/2026), Boss chắc chắn muốn em xóa hẳn không ạ?
>
> **Boss:** Ừ xóa đi  
> **Karen:** Đã xóa xong #2 Rà PR rồi, Boss.

---

## 6. Chiến lược kiểm thử (Testing)

Toàn bộ kiểm thử chạy bằng `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`, **không cần mạng và không cần `GEMINI_API_KEY` thật**:

1. **`tests/test_tasks.py`**: Kiểm thử `add` trả về `Task`, `reschedule` (thành công, việc đã xong, không tồn tại), `delete` (tồn tại, không tồn tại), `assistant_state` (đọc/ghi/xóa và bền vững sau khi mở lại SQLite).
2. **`tests/test_assistant.py`**: Dùng fake `InteractionClient` kiểm thử:
   - Chat tán gẫu thuần không gọi tool.
   - Gọi 1 tool và nhiều tool song song trong cùng một lượt tin nhắn.
   - Truyền lại `system_instruction` và `tools` trên mọi lượt nối tiếp `previous_interaction_id`.
   - Cơ chế xác nhận xóa 2 bước ở backend: chặn xóa ngay lượt đầu, chặn LLM tự gọi xóa 2 lần trong cùng 1 lượt, cho xóa khi Boss xác nhận ở lượt kế tiếp, và tự hủy trạng thái chờ nếu Boss đổi ý sang việc khác.
   - Tự phục hồi khi `previous_interaction_id` hết hạn (xóa state và gọi lại 1 lần).
   - Giới hạn `MAX_TOOL_ROUNDS` chống vòng lặp vô hạn.
   - Xử lý lỗi/timeout mượt mà, không lưu `interaction_id` dở dang.
   - `asyncio.Lock` tuần tự hóa tin nhắn gửi đồng thời.
3. **`tests/test_karen.py` & `tests/test_background.py`**:
   - Tin nhắn tự do gọi `SendChatAction(typing)` và trả về câu đáp từ assistant dưới dạng plain text (an toàn với `<>&`).
   - Người lạ và group chat bị chặn hoàn toàn, không bao giờ gọi vào assistant.
   - `/reset` xóa trạng thái hội thoại; `/start` hiển thị đúng tính năng mới.
   - Khi thiếu `GEMINI_API_KEY`, bot vẫn chạy lệnh `/add`, `/list` và hướng dẫn nhẹ khi nhận tin nhắn thường.
   - `SecretRedactingFormatter` và `Settings` che kín cả `KAREN_BOT_TOKEN` lẫn `GEMINI_API_KEY`.
   - Toàn bộ 11 test hiện có vẫn pass.

---

## 7. Những phần để lại cho bước lập kế hoạch & cài đặt (Left to Builder)

- Kiểm tra chính xác tên thuộc tính của step `function_call` trong phiên bản `google-genai` thực tế cài vào `.venv` (ví dụ `step.id` vs `step.call_id`, `step.arguments` vs `step.args`) khi viết `GeminiInteractionClient`.
- Tinh chỉnh chi tiết lời nhắc `system_instruction` và văn phong mẫu của Karen sao cho tự nhiên nhất.
- Chi tiết chia chunk tin nhắn dài (>4096 UTF-16) và mã lỗi cụ thể của `google-genai` SDK để nhận diện interaction hết hạn.
- Cập nhật `README.md` và `.env.example` (thêm `GEMINI_API_KEY`, `KAREN_GEMINI_MODEL`, hướng dẫn sử dụng và kiến trúc cho mục đích portfolio/CV).

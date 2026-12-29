# Task 02 — Thiết kế dữ liệu cho danh sách việc

Bảng `tasks` lưu danh sách việc cá nhân của Karen trong [hội thoại Task 01](telegram-flow.md).

## Các trường

| Trường | Kiểu SQLite | Bắt buộc | Mặc định khi thêm | Ràng buộc |
| --- | --- | --- | --- | --- |
| `id` | `INTEGER` | Có trong bản ghi | SQLite tự cấp khi bỏ qua cột | Khóa chính duy nhất, giữ nguyên trong suốt vòng đời của việc. |
| `title` | `TEXT` | Có | Không có | Cho phép trùng tên. Karen bỏ khoảng trắng Unicode ở hai đầu và từ chối tên rỗng trước khi ghi. SQLite chặn giá trị `NULL`, chuỗi rỗng và chuỗi chỉ có khoảng trắng ASCII. |
| `due_date` | `TEXT` | Có | Karen dùng ngày hiện tại theo giờ Việt Nam cho lệnh `/add` không kèm ngày | Ngày có thật theo lịch Gregory, lưu dạng `YYYY-MM-DD`, với năm từ `0001` đến `9999`. |
| `is_done` | `INTEGER` | Có | `0` | `0` là chưa xong, `1` là đã xong. |

## Lược đồ SQLite

```sql
CREATE TABLE tasks (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL
        CHECK (length(trim(title, char(9, 10, 11, 12, 13, 32))) > 0),
    due_date TEXT NOT NULL
        CHECK (
            due_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
            AND substr(due_date, 1, 4) <> '0000'
            AND date(due_date, '+0 days') IS due_date
        ),
    is_done INTEGER NOT NULL DEFAULT 0
        CHECK (is_done IN (0, 1))
) STRICT;
```

`STRICT` yêu cầu SQLite từ 3.37.0. Điều kiện `GLOB` kiểm tra định dạng ngày, còn điều kiện `date(...) IS due_date` yêu cầu ngày sau chuẩn hóa khớp với ngày đã nhập. [SQLite STRICT Tables](https://sqlite.org/stricttables.html) · [SQLite Date and Time Functions](https://sqlite.org/lang_datefunc.html) · [SQLite Expressions](https://sqlite.org/lang_expr.html)

Với `/add`, Karen kiểm tra tên và ngày trước khi `INSERT`. Nếu người dùng bỏ qua phần ngày, Karen truyền ngày hiện tại theo `Asia/Ho_Chi_Minh` vào `due_date`. Nếu người dùng có nhập phần ngày, kể cả để trống sau dấu phân cách, phần ngày đó phải hợp lệ thì mới tạo bản ghi.

## Quy tắc `/list`

Karen lấy ngày hiện tại một lần cho mỗi lượt gọi theo múi giờ `Asia/Ho_Chi_Minh` và truyền ngày dạng `YYYY-MM-DD` vào `:today`. Ba mục được tính khi đọc danh sách. Mỗi việc có `is_done = 0` chỉ khớp một điều kiện.

| Điều kiện | Mục hiển thị |
| --- | --- |
| `due_date < :today` | **Còn dang dở** |
| `due_date = :today` | **Hôm nay** |
| `due_date > :today` | **Sắp tới** |

```sql
SELECT id, title, due_date,
       CASE
           WHEN due_date < :today THEN 'Còn dang dở'
           WHEN due_date = :today THEN 'Hôm nay'
           ELSE 'Sắp tới'
       END AS section
FROM tasks
WHERE is_done = 0
ORDER BY due_date, id;
```

Karen hiển thị các mục theo thứ tự **Hôm nay**, **Sắp tới**, **Còn dang dở** như Task 01. Một mục rỗng hiện “Chưa có việc.”

## Khi bấm Xong

Nút **Xong** mang `callback_data` dạng `done:<id>`, ví dụ `done:1`. Karen lấy `id` từ nút được bấm và truyền vào `:id`. Hai việc cùng tên có hai mã khác nhau, nên câu lệnh chỉ có thể cập nhật bản ghi mang mã đã chọn. [Telegram Bot API — InlineKeyboardButton](https://core.telegram.org/bots/api#inlinekeyboardbutton)

```sql
UPDATE tasks
SET is_done = 1
WHERE id = :id AND is_done = 0;
```

Sau khi lưu thành công, Karen xác nhận đã hoàn thành và cập nhật ngay tin nhắn danh sách đang mở bằng quy tắc `/list`. Bản ghi vẫn được lưu với `is_done = 1` và biến mất khỏi cả ba mục. Nếu cùng nút được bấm lại, câu lệnh cập nhật 0 dòng và trạng thái vẫn là `1`.

## Tình huống kiểm tra

Ba việc đều được thêm trước lần gọi `/list` đầu tiên trong bảng. Ngày 14/12, bạn bấm **Xong** cho việc kiểm tra ma trận RFP. Hai việc còn lại vẫn mở đến hết kịch bản.

| Việc từ Task 01 | `due_date` | `/list` ngày 14/12/2026 trước khi bấm **Xong** | `/list` ngày 14/12/2026 sau khi bấm **Xong** | `/list` ngày 16/12/2026 |
| --- | --- | --- | --- | --- |
| Kiểm tra ma trận yêu cầu RFP | `2026-12-13` | **Còn dang dở** | Ẩn ở cả ba mục | Ẩn ở cả ba mục |
| Rà bảng tổng hợp báo cáo Tuần 7 | `2026-12-14` | **Hôm nay** | **Hôm nay** | **Còn dang dở** |
| Đối chiếu bằng chứng Gate G1 | `2026-12-16` | **Sắp tới** | **Sắp tới** | **Hôm nay** |

| Tình huống | Kết quả mong đợi |
| --- | --- |
| Gửi `/add Rà bảng tổng hợp báo cáo Tuần 7` ngày 14/12 theo giờ Việt Nam | Việc mới có `due_date = '2026-12-14'` và `is_done = 0`. |
| Bấm lại cùng nút **Xong** của việc kiểm tra ma trận RFP | Cập nhật 0 dòng. Việc vẫn có `is_done = 1` và không xuất hiện trong danh sách. |
| Thêm hai việc trùng tên và trùng ngày, rồi bấm **Xong** ở một dòng | Chỉ bản ghi mang `id` của dòng đã bấm được đánh dấu xong. Việc còn lại vẫn xuất hiện đúng mục theo ngày dự kiến. |
| Gửi `/add` thiếu tên hoặc tên chỉ có khoảng trắng | Karen yêu cầu nhập tên. Số bản ghi giữ nguyên. |
| Nhập `2026-12-32`, `2026-02-29`, sai định dạng hoặc để trống phần ngày sau dấu phân cách | Karen yêu cầu nhập lại ngày hợp lệ. Số bản ghi giữ nguyên. |
| Gọi `/list` vào 17:00 UTC ngày 15/12/2026, tức 00:00 ngày 16/12/2026 tại Việt Nam | `:today` là `2026-12-16`. Việc đối chiếu Gate G1 nằm trong **Hôm nay**. |

## Reminder schema v1

Before upgrading an existing v0 task database Karen creates a sibling
`*.backup.sqlite3`, restores it into memory and checks integrity. Keep the
backup private. To roll back, stop Karen, preserve the current database and
restore the backup to a clean location with the old application version.
Later changes must be reconciled separately.

The migration adds nullable tasks.due_at_utc and reminders keyed by task ID
with cascading deletion. Times are Unix seconds. due_date stays a Vietnamese
calendar date. Existing tasks do not acquire reminders automatically.

## Daily Assistant · schema v2–v4

- v2 stores task revisions and first completion timestamps. Existing completed tasks keep a null timestamp.
- v3 adds series and a unique pair (series_id, local_date) for each original occurrence. Snoozing changes only the pending alert. Moving an occurrence preserves its original key. Skipped items are excluded from open tasks and completion counts.
- v4 stores one briefing per kind and Vietnam date. A reservation is committed before sending. Interrupted sends become uncertain on restart. Only a confirmed rate limit triggers automatic retries.
- The same verified SQLite backup procedure runs before upgrading any earlier supported schema. Stop the bot before restoring backups.

## Memory (v5)

The strict facts table has one current value per normalized key. IDs never
repeat. A preview belongs to one private owner and expires after ten minutes
or on restart. A transaction checks the original ID and revision before
applying the change. Facts are plain text in SQLite. Protect the database
and its backups. Removing a fact does not erase older backups.

## Companion (schema v5)

Existing assistant_state holds style, mode, listening_id, checkin and
checkin_day. A style preview is held in memory for at most ten minutes of
validity and is never submitted for AI confirmation. A confirmed style is
included in AI requests. The listening reference supports follow-up turns
without reusing the task conversation. Reset, privacy changes and memory
changes clear both references. There is no local mood history.

Check-ins default to off. The schedule stores weekdays, Vietnam clock time,
a UTC pause deadline and a button token that rotates on each schedule change.
A transaction reserves the local date before sending a standalone greeting
or appending it to a matching briefing. A failed attempt still consumes that
day to avoid duplicates. The next scan will not replay a missed greeting.

## Planning (v6–v9)

- v6 stores task priority, category, duration and weekly availability in
  Vietnam local time. Existing tasks start at priority 2.
- v7 stores a versioned draft and adds goals and busy_slots. An approval
  rechecks the ID, revision, current availability, time and half-open busy
  intervals under BEGIN IMMEDIATE. Goal, tasks, busy slots and optional start
  reminders commit together. The end time is the task deadline. Moving the
  task also moves the reserved interval. Deletion releases it.
- v8 marks habit series and extends the existing briefing queue for weekly
  reports. Monday midnight in Vietnam starts the week. Completed task counts
  use the completion timestamp. Habit ratios count due occurrences, including
  skips in the denominator. Goal progress counts approved sessions.
- v9 records when a series was stopped so cancelled future occurrences do not count as skipped habits.

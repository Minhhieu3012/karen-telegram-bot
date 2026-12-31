# Karen

Karen is a Python backend for a personal task manager on Telegram. In a private chat, you can add tasks, see what is due and mark work complete. An optional Gemini integration lets you manage the same SQLite task list in conversational Vietnamese.

## Optional Google Calendar

Enable Google Calendar API, create a Desktop OAuth client and save its JSON as
`data/calendar-client.json` (never in chat). Restrict access to this directory
to the bot account. Run `python calendar_reader.py` in the virtual environment
and authorize in your local browser. Only the primary calendar's busy intervals
are read via [FreeBusy](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query).
The token lives in `data/calendar-token.json`. Neither file belongs in Git or a DB backup.
Ask “Cập nhật lịch Google” to check access or “Ngắt kết nối lịch Google” to
remove the local token. Revoke the grant separately in your Google account.
Fallback commands are `/calendar`, `/calendar refresh`, `/calendar disconnect`.

Set a weekly window with “Mình rảnh mỗi ngày từ 14h đến 17h”, then ask
“Mai mình rảnh lúc nào để học thêm một tiếng?” or `/free mai 60 phút`.
Karen subtracts approved sessions and Google busy time, including all-day blocks.
If Google is unavailable, append “chỉ lịch nội bộ” to the question or new plan
(`/free local mai`, `/plan local SQL | JOIN=60`). Approval checks the calendar
again unless the draft was explicitly local. Nothing is written to Google.

## Try it

| Telegram input                     | Result                                                                                           |
| ---------------------------------- | ------------------------------------------------------------------------------------------------ |
| `/start`                           | Shows available commands.                                                                        |
| `/add Review pull request`         | Adds a task for today in Vietnam time.                                                           |
| `/add Submit report \| YYYY-MM-DD` | Adds a task for a specific date.                                                                 |
| `/list`                            | Shows open tasks grouped into Today, Upcoming and Overdue. Use **Xong** to mark a task complete. |
| `/reset`                           | Clears the saved conversation reference and pending delete confirmations.                        |

With Gemini enabled, try `Mai thêm việc PR` to schedule a task for tomorrow. Natural-language requests also support listing, completing, rescheduling and requesting deletion. To authorize a deletion, reply `Xác nhận xóa #ID` when Karen asks, replacing `#ID` with the task number. Telegram replies are in Vietnamese.

## Goals and study plans

Say “Mình rảnh thứ Hai, Tư và Sáu từ 19h đến 21h”, then “Chia kế hoạch
học FastAPI thành 14 buổi, mỗi buổi 60 phút”. Add “nhắc khi bắt đầu”
to request reminders. Gemini can propose session names using only the goal
and minutes. Local scheduling works without it. Use “Bỏ buổi 2” to remove a
session, then “Duyệt kế hoạch” or “Hủy bản nháp”. A new preview replaces
the previous one. No task is created before approval.

- `/availability 2,4,6 08:00-10:00 19:00-20:00` replaces those weekdays.
  `/availability daily off` clears all windows.
- `/plan Web | HTML=30; CSS=60 | remind` uses manual titles and minutes.
  Omit the final field for no reminder. Use `/plan` to reopen the draft,
  `/plan drop 2`, `/plan approve` or `/plan cancel`. Reopen after restarting
  before approving by text. Buttons always reference a specific version.
- `/edit 1 priority 1` uses priority 1 (highest) to 3. Other fields are
  title, category and duration in minutes. Get IDs with `/list ids`.
- `/habit 2,4,6 20:00 Đọc sách` creates a recurring habit. `/week` shows
  progress and `/week makeup` previews moving overdue study sessions.
  Sunday reports require `/week 21:00` and can be disabled with `/week off`.

Scheduling uses the next 14 Vietnam dates including today, up to 50
sessions, local reserved intervals and optional Google Calendar busy time.
Deadlines are not busy periods. See [operations](docs/operations.md) for daily
backups, restore drills and the delivery review required before restart.

## Companion

Try these messages in the owner's private chat. Settings are local and
survive restarts. Free-form conversation requires Gemini.

- “Gọi mình là Hiếu, nói ngắn gọn, không dùng emoji nhé.” Review the name
  and style Gemini will receive in AI chats, then say “Đồng ý” within ten
  minutes. Try “Nói chuyện chuyên nghiệp” or “Nói chuyện thân thiện”.
- “Mình chỉ muốn tâm sự.” Karen starts a separate chat without a task
  snapshot or AI tools. Say “Quay lại làm việc” to return, even if you
  originally said “Tối nay”. Direct local commands and deadlines still work.
  Private mode continues to block Gemini.
- “Mỗi tối lúc 9 giờ hỏi thăm mình nhé.” Or “Hỏi thăm anh lúc 20:30 mỗi
  thứ Hai và Chủ nhật”. Check-ins are off by default. After `/start`, at
  most one local greeting per Vietnam day is attempted during the chosen
  minute. Quiet hours apply. A briefing at the same time can carry the
  greeting. Missed greetings are not replayed. No mood record is created.
- “Tạm dừng hỏi thăm 7 ngày” or “Tắt hỏi thăm”. Neither changes reminders.

Fallbacks: `/style`, `/style name Hiếu`, `/style professional`, `/style friendly`,
`/style emoji off`, `/style emoji on`, `/style brief`, `/style normal`, `/chat`,
`/work`, `/checkin`, `/checkin daily 21:00`, `/checkin 2,4,6 20:30`,
`/checkin pause` and `/checkin off`.

## Personal memory

Try “Karen ơi, nhớ giúp mình mục tiêu TOEIC 800 nhé.” Check the preview
and reply “Đồng ý” or “Hủy” within ten minutes. Try “Mục tiêu TOEIC của
mình là gì?”, “Sửa mục tiêu TOEIC thành 850” or “Quên mục tiêu TOEIC đi”.
Immediately after looking up a fact, try “Sửa thành 850 nhé” or “Quên mục đó đi”.
These patterns work locally without Gemini. For other wording use
`/remember name = value`, `/memories`, `/memories name = value` or `/forget name`.
`/reset` keeps saved facts and clears the pending preview and chat reference.

New and edited facts are local by default. Say “Chia sẻ mục tiêu TOEIC với
Gemini” or “Ngừng chia sẻ mục tiêu TOEIC với Gemini” and confirm.
Fallback commands are `/memories share name` and `/memories unshare name`.
Advice requests can include up to five shared facts matched by topic.
These calls run without tools and do not carry over to future turns.

Say “Bật chế độ riêng tư” or use `/private on` before sending sensitive text.
Wait for confirmation. Telegram still receives messages. Local commands
and reminders keep working. “Tắt chế độ riêng tư” or `/private off`
starts a fresh session without replaying chat. Open tasks can again be sent
to Gemini, including tasks added while private. Deleting local data cannot
recall messages, external copies or backups.

## One-time reminders

Send `/start` once in the owner's private chat after upgrading. This enables
delivery for that owner across restarts. Use `/list ids` to find a task ID. The default `/list` hides IDs.

- `/remind 8 2027-01-02 16:30` schedules task #8. Substitute a future
  date and 24-hour time in Vietnam. Use `/reminders` to check the queue.
- `/cancelreminder 1` cancels pending reminder #1, keeping its task.
  Completing a task cancels its pending reminders. Use
  `/move 8 2027-01-03` to shift the due date and pending alerts together.
  A delivered reminder offers Done, Snooze 15 minutes and Skip once.
- With Gemini, try “30 phút nữa nhắc mình kiểm tra email” or “Mai hạn
  nộp báo cáo lúc 17h, nhắc trước 30 phút”. A new task and its reminder
  are saved together. Scheduled delivery works without Gemini.

Keep one bot process running and the machine awake. The worker scans every
15 seconds between passes. After downtime, alerts under two hours late show
the original time. Older alerts are grouped into one digest. Telegram rate
limits allow up to three retries. When delivery is ambiguous (including an
interrupted send), check the chat and `/reminders` before scheduling again.
Karen does not automatically resend uncertain alerts.

The first upgrade backs up an existing database next to the original.
See [data design](docs/data-design.md) for restoration notes.

## Recurring tasks

With Gemini, try “Nhắc mình đọc sách mỗi ngày lúc 8 giờ”, then “Hoãn việc
đọc sách vừa nhắc thêm 15 phút” or “Bỏ riêng lần này nhé”. Mention the
task by name if several reminders arrived together.

As a fallback, use `/repeat daily 08:00 Đọc sách` or `/repeat 2,4,6 08:00 Họp nhóm`
(Monday, Wednesday, Friday). Use CN for Sunday. List series with `/repeat`
and stop one with `/stoprepeat ID`. Snoozing, skipping, moving or completing
one occurrence leaves the original cadence intact. Missed occurrences more
than two hours late share the overdue digest. Stopping cancels pending
occurrences and keeps history.

## Daily Assistant

Briefings are off by default. Send /start in your private chat first.
All clock times are in Vietnam time. Try “Mỗi sáng lúc 7 giờ cho mình biết
hôm nay cần làm gì. Tối 9 giờ chỉ tổng kết nếu còn việc” or “Để mình
yên tĩnh từ 22 giờ đến 7 giờ sáng”. The commands below also work
without Gemini.

| Command | Effect |
| --- | --- |
| `/briefing morning 07:00` | Up to three nearest tasks and the overdue count. |
| `/briefing evening 21:00 open` | Today's completions and remaining work, only when something is due today or overdue. Omit `open` to always receive it. |
| `/briefing` | Inspect settings. Replace either time with `off` to disable that briefing. |
| `/quiet 22:00 07:00` | Suppress briefings from 22:00 until 07:00. Explicit alerts still fire. |
| `/quiet` or `/quiet off` | Inspect or clear quiet hours. |

Briefings are eligible for one hour on the scheduled local day. Skipped
briefings are not replayed. Only a button press moves a selected task to
tomorrow. Old buttons expire after a date change. Moving a task shifts its
pending reminders. Alerts already sent are not recreated.

## Backend architecture

Telegram updates reach the application through aiogram long polling. Commands write directly to SQLite. Local memory and privacy requests are handled first. Other free-text messages go through the assistant, which validates Gemini tool arguments and uses the same storage methods as commands.

| Module                                 | Responsibility                                                                          |
| -------------------------------------- | --------------------------------------------------------------------------------------- |
| [`karen.py`](karen.py)                 | Entry point, configuration, Telegram routing, owner checks and message rendering.       |
| [`tasks.py`](tasks.py)                 | Task storage, SQLite constraints and date validation shared by both input paths.        |
| [`assistant.py`](assistant.py)         | Conversation state, tool execution and the task context sent to Gemini.                 |
| [`gemini_client.py`](gemini_client.py) | Async Gemini SDK adapter with bounded retries and a client interface for offline tests. |

- Access is restricted to the configured Telegram account in a private chat.
- SQLite persists tasks and assistant state across restarts. Completing a task twice leaves it complete.
- `/add`, `/list` and completion buttons stay available when Gemini is disabled or unavailable.
- When Gemini is enabled and private mode is off, AI chat sends the conversation input and a snapshot of open tasks to Gemini.

## Run locally

Use Python 3.11+ with SQLite 3.37+ (required for `STRICT` tables). Run these commands in PowerShell from the repository root.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
```

Set `KAREN_BOT_TOKEN` to your bot token from [BotFather](https://t.me/BotFather) and `KAREN_OWNER_ID` to your numeric Telegram user ID (`message.from.id` in a private update). You can find it through [`getUpdates`](https://core.telegram.org/bots/api#getupdates) before starting polling.

Set `GEMINI_API_KEY` to enable natural-language chat. The [example configuration](.env.example) shows optional model, thinking-level and output-token settings. Environment variables take precedence over `.env`. Git ignores `.env` and the local database at `data/tasks.sqlite3`.

```powershell
.\.venv\Scripts\python.exe karen.py
```

Open the bot's private chat in Telegram and send `/start`. Use one polling process per bot token. For automatic launch at Windows sign-in and background logs, see the [Windows startup guide](docs/windows-startup.md).

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The suite runs offline with temporary SQLite databases and simulated Telegram and Gemini clients. It covers owner-only access, task validation, date grouping, completion, conversation state and retry behavior.

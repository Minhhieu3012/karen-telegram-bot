# Karen Gemini Assistant Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade Karen from a 3-command task bot into an Iron Man-inspired Vietnamese conversational Telegram assistant powered by the Gemini Interactions API with backend-enforced tool calling, rescheduling, safe 2-step deletion, secret redaction, and 100% offline unit tests.

**Architecture:** Split responsibilities cleanly across three modules: `tasks.py` owns SQLite `STRICT` persistence (`tasks` + `assistant_state`), `assistant.py` owns the `InteractionClient` protocol, `GeminiInteractionClient` adapter, Iron Man persona prompt, bounded async tool-calling loop, backend-enforced 2-step delete confirmation, and expired-interaction recovery, and `karen.py` owns Telegram routing, optional Gemini configuration, multi-secret log redaction, typing indicator, plain-text UTF-16 message splitting, and lifecycle cleanup.

**Tech Stack:** Python 3.11+ (3.13 in `.venv`), `aiogram>=3.26,<4`, `google-genai>=3.8.0` (Interactions API `v1`), SQLite 3.37+ (`STRICT`), `unittest` (`IsolatedAsyncioTestCase`).

**Spec:** `docs/superpowers/specs/2026-12-14-karen-gemini-assistant-design.md`

## Global Constraints

- Python 3.11+ on Windows (`.venv` uses Python 3.13) with SQLite 3.37+ `STRICT` tables; preserve backward compatibility with existing `data/tasks.sqlite3` (`tasks` table schema unchanged).
- Use official `google-genai>=3.8.0` SDK and async Interactions API (`client.aio.interactions.create`) on stable `v1`; never use legacy `google-generativeai`, legacy `generateContent`, or deprecated models (`gemini-2.5-*`, `gemini-2.0-*`, `gemini-1.5-*`).
- Default Gemini model is `"gemini-4-hydrogen"`, overridable via `KAREN_GEMINI_MODEL`.
- All relative date resolution and task grouping strictly use `Asia/Ho_Chi_Minh`.
- `system_instruction` and `tools` are interaction-scoped in Gemini Interactions API and MUST be re-passed on every `interactions.create` call, including chained `previous_interaction_id` and `function_result` turns.
- All Telegram messages and callback queries remain restricted to `ChatType.PRIVATE` and `KAREN_OWNER_ID`; unauthorized users and group chats must never reach `KarenAssistant`.
- `KAREN_BOT_TOKEN` and `GEMINI_API_KEY` must have `repr=False` in `Settings` and must be redacted from logs and error messages.
- Existing fast-path slash commands (`/start`, `/add`, `/list`) and inline buttons (`done:<id>`, `page:<n>`) must continue working instantaneously without calling Gemini, even when `GEMINI_API_KEY` is unset or Gemini API is unavailable.
- AI replies must be sent as plain text (`parse_mode=None`) and split at <= 4096 UTF-16 code units per Telegram message so raw `<`, `>`, `&` or long Unicode/emoji text never fails Telegram delivery.
- Full test suite (`.\.venv\Scripts\python.exe -m unittest discover -s tests -v`) must run 100% offline with zero network calls and no real `GEMINI_API_KEY`.

## Review Focus

1. **Boolean passed as integer tool argument (`isinstance(True, int) == True`):** Gemini JSON arguments with `task_id: true` or string `"3"` must be rejected by tool validation instead of mutating task `#1` — pinned by `test_tool_validation_rejects_bool_and_invalid_arguments` in Task 2.
2. **Same-turn delete bypass attempt:** If the model calls `delete_task(id)` twice inside one user turn after receiving `confirmation_required`, the backend must still refuse until a subsequent user turn — pinned by `test_delete_cannot_be_confirmed_in_same_turn` in Task 2.
3. **Multi-task delete & stale pending delete expiration:** Arming `#1` and `#2` in one turn must allow confirming both on the next turn; switching topic without confirming must clear stale armed deletes at end of turn so they cannot fire unexpectedly later — pinned by `test_delete_supports_multiple_tasks_and_expires_when_unconfirmed` in Task 2.
4. **Raw HTML characters and >4096 UTF-16 Unicode AI replies:** LLM replies containing `<script>`, `&`, or >4096 UTF-16 code units with surrogate-pair emoji must be sent as plain text split cleanly at UTF-16 boundaries — pinned by `test_chat_sends_plain_text_and_splits_long_unicode_replies` in Task 3.
5. **Concurrent messages & mid-loop error state hygiene:** Simultaneous owner messages must serialize via `asyncio.Lock` so `last_interaction_id` chaining never races, and hitting `MAX_TOOL_ROUNDS` or an API error mid-loop must NOT overwrite `last_interaction_id` with a half-finished `requires_action` interaction — pinned by `test_concurrent_replies_serialize_interaction_chain` and `test_tool_round_cap_and_errors_do_not_persist_incomplete_interaction` in Task 2.

---

### Task 1: Extend `TaskStore` with `Task` Return, `get`, `reschedule`, `delete`, and `assistant_state`

**Files:**
- Modify: `tasks.py`
- Create: `tests/test_tasks.py`

**Interfaces:**
- Consumes: Existing `Task`, `SECTIONS`, `SCHEMA` in `tasks.py`.
- Produces:
  - `STATE_SCHEMA`: creates `assistant_state (key TEXT PRIMARY KEY, value TEXT NOT NULL) STRICT`.
  - `TaskStore.add(self, title: str, due_date: date) -> Task`
  - `TaskStore.get(self, task_id: int) -> Task | None`
  - `TaskStore.reschedule(self, task_id: int, new_due_date: date) -> tuple[Task | None, str]` returning `(Task, "updated")`, `(Task, "already_done")`, or `(None, "not_found")`.
  - `TaskStore.delete(self, task_id: int) -> Task | None`
  - `TaskStore.get_state(self, key: str) -> str | None`
  - `TaskStore.set_state(self, key: str, value: str) -> None`
  - `TaskStore.delete_state(self, key: str) -> None`

- [ ] **Step 1: Write failing unit tests in `tests/test_tasks.py`**

Cover:
- `test_add_returns_created_task_and_get_fetches_it`: `added = store.add("Rà PR", date(2026, 12, 14))` equals `Task(1, "Rà PR", date(2026, 12, 14))`, `store.get(1) == added`, `store.get(999) is None`.
- `test_reschedule_updates_open_task_and_handles_done_or_missing`: updates open task -> `(Task(1, "Rà PR", date(2026, 12, 18)), "updated")` and shows under `"Sắp tới"` for `2026-12-14`; completing it then calling `reschedule` -> `(Task(1, "Rà PR", date(2026, 12, 18)), "already_done")` with date unchanged; missing ID -> `(None, "not_found")`.
- `test_delete_removes_task_and_returns_deleted_record`: deletes existing task -> returns `Task(1, ...)`, disappears from `list_open` and `get(1)` is `None`; second delete returns `None`.
- `test_assistant_state_persists_overwrites_and_deletes_across_reopen`: `get_state` missing -> `None`; `set_state("last_interaction_id", "int_1")` -> `"int_1"`; overwrite with `"int_2"`; reopen new `TaskStore(self.database)` -> still `"int_2"`; `delete_state` -> `None`; deleting missing key is a no-op.
- `test_existing_tasks_only_database_upgrades_cleanly`: create a DB with only the old `tasks` table and 1 row, open with `TaskStore`, verify existing row intact and `assistant_state` works.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\.venv\Scripts\python.exe -m unittest tests.test_tasks -v`
Expected: FAIL (`AttributeError` / `AssertionError` because new methods and `Task` return do not exist yet).

- [ ] **Step 3: Implement `TaskStore` extensions in `tasks.py`**

- Add `STATE_SCHEMA` and execute both `SCHEMA` and `STATE_SCHEMA` in `TaskStore.__init__`.
- Update `add` to use `INSERT INTO tasks (title, due_date) VALUES (?, ?) RETURNING id, title, due_date` and return `Task(row[0], row[1], date.fromisoformat(row[2]))`.
- Implement `get`, `reschedule`, `delete`, `get_state`, `set_state` (`INSERT INTO assistant_state ... ON CONFLICT(key) DO UPDATE SET value = excluded.value`), and `delete_state`.

- [ ] **Step 4: Run full test suite to verify pass**

Run: `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`
Expected: All tests in `tests/test_tasks.py`, `tests/test_karen.py`, and `tests/test_background.py` PASS with 0 errors and pristine output.

- [ ] **Step 5: Commit**

```bash
git add tasks.py tests/test_tasks.py
git commit -m "feat(tasks): add reschedule, delete, get, and assistant state persistence"
```

---

### Task 2: Build `assistant.py` — Protocol, Tool Engine, Backend-Enforced 2-Step Delete, Recovery & `GeminiInteractionClient`

**Files:**
- Modify: `requirements.txt` (add `google-genai>=3.8.0`)
- Create: `assistant.py`
- Create: `tests/test_assistant.py`

**Interfaces:**
- Consumes: `Task`, `TaskStore`, `SECTIONS` from `tasks.py`.
- Produces:
  - `DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"`
  - `MAX_TOOL_ROUNDS = 5`
  - `DEFAULT_GEMINI_TIMEOUT_SECONDS = 30.0`
  - `STATE_LAST_INTERACTION_ID = "last_interaction_id"`
  - `STATE_PENDING_DELETES = "pending_deletes"`
  - `STATE_TURN_COUNTER = "turn_counter"`
  - `@dataclass(frozen=True) class FunctionCall`: `id: str`, `name: str`, `arguments: dict[str, Any]`
  - `@dataclass(frozen=True) class InteractionResponse`: `id: str`, `output_text: str | None`, `function_calls: tuple[FunctionCall, ...]`
  - `class InteractionError(Exception)`: `def __init__(self, message: str, *, is_invalid_previous_id: bool = False)`
  - `class InteractionClient(Protocol)`:
    - `async def create(self, *, model: str, input: Any, system_instruction: str, tools: list[dict[str, Any]], previous_interaction_id: str | None = None) -> InteractionResponse`
    - `async def aclose(self) -> None`
  - `class GeminiInteractionClient`: wraps `google.genai.Client(api_key=api_key, http_options={"timeout": int(timeout_seconds * 1000)})`, calls `await self._client.aio.interactions.create(...)`, extracts `function_call` steps safely using the actual installed `google-genai` step schema, maps expired/invalid `previous_interaction_id` API errors (HTTP 400/404 when `previous_interaction_id` was passed) to `InteractionError(..., is_invalid_previous_id=True)`, and closes async client in `aclose()`.
  - `class KarenAssistant`:
    - `__init__(self, store: TaskStore, client: InteractionClient, *, model: str = DEFAULT_GEMINI_MODEL, now: Callable[[], datetime] = lambda: datetime.now(timezone.utc), timeout_seconds: float = DEFAULT_GEMINI_TIMEOUT_SECONDS)`
    - `async def reply(self, user_text: str) -> str`
    - `async def reset(self) -> None`
    - `async def aclose(self) -> None`

- [ ] **Step 1: Add `google-genai>=3.8.0` to `requirements.txt` and verify installed SDK step schema**

- Update `requirements.txt`.
- Confirm `google-genai` is installed in `.venv` (already installed or install via `.venv\Scripts\python.exe -m pip install -r requirements.txt` before running tests) and inspect `google.genai` `interactions.create` signature & step attributes (`id`/`call_id`, `arguments`/`args`, `output_text`, `aclose`).

- [ ] **Step 2: Write failing offline unit tests in `tests/test_assistant.py`**

Use a lightweight `FakeInteractionClient` implementing `InteractionClient` (no network, no API key) and real temporary SQLite `TaskStore`:
- `test_casual_chat_chains_interaction_id_and_resends_system_instruction_and_tools`: verifies turn 1 saves `last_interaction_id`, turn 2 sends `previous_interaction_id`, both turns include `tools` (all 5 tool names) and `system_instruction` containing Vietnam date `"14/12/2026"` and Vietnamese weekday `"Thứ Hai"`.
- `test_parallel_tool_calls_execute_and_return_matching_call_ids`: one turn emits `complete_task` + `add_task` + `reschedule_task` + `list_tasks` across rounds; verifies exact `function_result` list with matching `call_id`s and final SQLite state.
- `test_tool_validation_rejects_bool_and_invalid_arguments`: calls tools with `task_id=True`, `task_id="1"`, `task_id=0`, `task_id=2**63`, empty `title="   "`, invalid `due_date="2026-02-30"`, unknown tool name; verifies every case returns `{"ok": False, ...}` and leaves SQLite untouched.
- `test_delete_cannot_be_confirmed_in_same_turn`: turn 1 emits `delete_task(1)` -> gets `confirmation_required`; model tries calling `delete_task(1)` AGAIN in round 2 of the same turn -> STILL gets `confirmation_required`, task #1 still exists in SQLite.
- `test_delete_confirms_on_next_turn_even_after_restart`: turn 1 arms `#1`; instantiate fresh `KarenAssistant` on same SQLite DB; turn 2 calls `delete_task(1)` -> deletes task #1 (`status="deleted"`), task gone from SQLite.
- `test_delete_supports_multiple_tasks_and_expires_when_unconfirmed`:
  - Part A: turn 1 arms `#1` and `#2` in parallel; turn 2 calls `delete_task(1)` and `delete_task(2)` -> both deleted.
  - Part B: turn 3 arms `#3`; turn 4 is casual chat ("thôi khỏi") without calling `delete_task(3)`; turn 5 calls `delete_task(3)` -> must require confirmation again (stale pending delete expired!).
- `test_expired_previous_interaction_id_recovers_with_single_retry`: seed `last_interaction_id="expired_id"`; fake client raises `InteractionError("not found", is_invalid_previous_id=True)` when `previous_interaction_id="expired_id"`, succeeds when `previous_interaction_id=None`; verifies assistant retries once cleanly and saves the new interaction ID.
- `test_tool_round_cap_and_errors_do_not_persist_incomplete_interaction`:
  - Loop exceeding `MAX_TOOL_ROUNDS` stops safely, returns polite Karen fallback, and keeps previous valid `last_interaction_id` unchanged.
  - `TimeoutError` or `InteractionError` returns graceful fallback mentioning `/add` and `/list`, and keeps previous valid `last_interaction_id` unchanged.
- `test_concurrent_replies_serialize_interaction_chain`: fire two `asyncio.gather(assistant.reply("A"), assistant.reply("B"))` where turn 1 yields briefly; verify turn 2 receives turn 1's `interaction.id` as `previous_interaction_id` (no race).
- `test_reset_clears_interaction_id_and_pending_deletes`: verifies `await assistant.reset()` removes both keys from `store`.
- `test_gemini_interaction_client_parses_sdk_response_and_flags_expired_id`: unit-tests `GeminiInteractionClient`'s step extraction and error classification using lightweight stub response/error objects matching the installed `google-genai` SDK shape.

- [ ] **Step 3: Run tests to verify they fail**

Run: `.\.venv\Scripts\python.exe -m unittest tests.test_assistant -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'assistant'`).

- [ ] **Step 4: Implement `assistant.py`**

Implement:
- Iron Man / Karen Vietnamese `build_system_instruction(today: date)` with Vietnamese weekday mapping (`Thứ Hai`..`Chủ Nhật`), `DD/MM/YYYY`, persona ("Boss / em"), grounding & confirmation rules, plain-text guidance.
- `TOOL_DEFINITIONS` list of 5 JSON-schema function declarations (`list_tasks`, `add_task`, `complete_task`, `reschedule_task`, `delete_task`).
- Strict argument validators (`_parse_task_id` rejecting `bool`, non-`int`, `<= 0`, `> 2**63 - 1`; `_parse_iso_date` matching `YYYY-MM-DD` and valid calendar date).
- `KarenAssistant` with `asyncio.Lock`, persistent `turn_counter` + `pending_deletes` JSON map in `TaskStore`, tool execution loop capped at `MAX_TOOL_ROUNDS`, single-retry recovery on `is_invalid_previous_id`, `asyncio.wait_for(..., timeout=self.timeout_seconds)`, and graceful fallback copy.
- `GeminiInteractionClient` wrapping `google.genai.Client` (`client.aio.interactions.create`), mapping response steps to `InteractionResponse` and `FunctionCall`, and closing the async client cleanly in `aclose()`.

- [ ] **Step 5: Run full test suite to verify pass**

Run: `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`
Expected: All tests across `test_tasks`, `test_assistant`, `test_karen`, `test_background` PASS cleanly.

- [ ] **Step 6: Commit**

```bash
git add requirements.txt assistant.py tests/test_assistant.py
git commit -m "feat(assistant): add Gemini Interactions API assistant with safe tool calling"
```

---

### Task 3: Integrate `KarenAssistant` into `karen.py` — Settings, Multi-Secret Redaction, Chat Routing, `/reset`, `/start` & Tests

**Files:**
- Modify: `karen.py`
- Modify: `tests/test_karen.py`
- Modify: `tests/test_background.py`

**Interfaces:**
- Consumes: `DEFAULT_GEMINI_MODEL`, `GeminiInteractionClient`, `KarenAssistant` from `assistant.py`; `TaskStore` from `tasks.py`.
- Produces:
  - `SecretRedactingFormatter` (with `TokenRedactingFormatter` retained as alias/subclass if anything imports it) and `make_log_handler(log_file: Path | None, secrets: str | Iterable[str] = ()) -> logging.Handler`.
  - `Settings(token: str, owner_id: int, gemini_api_key: str | None = None, gemini_model: str = DEFAULT_GEMINI_MODEL)` with `repr=False` on both `token` and `gemini_api_key`.
  - `split_telegram_message(text: str, limit: int = 4096) -> list[str]` (splits by UTF-16 code units cleanly without breaking surrogate pairs).
  - `render_start(ai_enabled: bool) -> str`
  - `create_dispatcher(owner_id: int, store: TaskStore, *, assistant: KarenAssistant | None = None, now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> Dispatcher`
  - Updated `run(settings: Settings, *, background: bool = False)` and `main()`.

- [ ] **Step 1: Write failing tests in `tests/test_karen.py` and `tests/test_background.py`**

In `tests/test_karen.py`:
- Update `test_start_replies_in_the_owners_private_chat` and add test for `/start` both with `assistant` enabled (mentions chatting naturally + `/reset` + `/add` + `/list` + `Xong`) and disabled (mentions commands + `GEMINI_API_KEY`).
- `test_chat_sends_typing_plain_text_and_splits_long_unicode_replies`: feed non-command Vietnamese text with a fake assistant returning raw `<tag> & text` plus a separate test returning `> 4096` UTF-16 code units containing `"🌱"` emoji; verify `SendChatAction(action="typing")` precedes `SendMessage`, `parse_mode is None`, raw `<tag> & text` intact, and every chunk is `<= 4096` UTF-16 code units and reassembles cleanly.
- `test_reset_clears_conversation_state_and_replies_as_karen`: verifies `/reset` calls `assistant.reset()` (and clears `last_interaction_id` in SQLite) and replies in Karen's "Boss" persona.
- `test_unknown_slash_command_guides_owner_without_calling_assistant`: feed `/unknown` -> polite reply referencing `/start`, assistant never called.
- `test_free_text_without_gemini_key_guides_owner_while_commands_still_work`: dispatcher with `assistant=None` responds politely mentioning `GEMINI_API_KEY` and `/add` / `/list`, while `/add` and `/list` still work normally.
- `test_other_users_and_groups_cannot_trigger_ai_chat_or_reset`: non-owner private message and group message produce `[]` and never invoke `assistant`.
- Update `SettingsTests`: optional `GEMINI_API_KEY` and `KAREN_GEMINI_MODEL` (default `gemini-4-hydrogen`), `gemini_api_key` excluded from `repr(settings)`.

In `tests/test_background.py`:
- `test_background_log_redacts_both_bot_token_and_gemini_api_key`: pass `[token, api_key]` to `make_log_handler` and assert neither secret appears in `data/karen.log`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\.venv\Scripts\python.exe -m unittest tests.test_karen tests.test_background -v`
Expected: FAIL on the new test cases.

- [ ] **Step 3: Implement `karen.py` updates**

- Generalize `TokenRedactingFormatter` -> `SecretRedactingFormatter` supporting a sequence of secrets (keep `TokenRedactingFormatter` compatible for single-token usage); accept `str | Iterable[str]` in `make_log_handler`.
- Extend `Settings.from_env()` to read optional `GEMINI_API_KEY` (empty string -> `None`) and `KAREN_GEMINI_MODEL` (default `DEFAULT_GEMINI_MODEL`).
- Add `split_telegram_message(text: str, limit: int = 4096) -> list[str]` using UTF-16-LE byte counts (`len(s.encode("utf-16-le")) // 2 <= limit`), preferring newline splits, falling back to safe code-point splits without splitting surrogate pairs.
- Add `render_start(ai_enabled: bool) -> str` and wire `/start`, `/reset`, unknown slash commands (`F.text.startswith("/")`), and natural chat (`F.text & ~F.text.startswith("/")`) in `create_dispatcher` (with `ChatAction.TYPING`).
- Update `run()` to construct `GeminiInteractionClient` + `KarenAssistant` when `settings.gemini_api_key` is present (and log cleanly whether AI chat is active), closing `assistant.aclose()` in `finally`.
- Update `main()` to pass `[token, gemini_api_key]` to `make_log_handler`.

- [ ] **Step 4: Run full test suite to verify pass**

Run: `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`
Expected: All tests across all 4 test files PASS cleanly with 0 failures and pristine output.

- [ ] **Step 5: Commit**

```bash
git add karen.py tests/test_karen.py tests/test_background.py
git commit -m "feat(telegram): wire Gemini conversational assistant, /reset, and secret redaction"
```

---

### Task 4: Update `.env.example` and `README.md` for Setup, Natural Chat & Portfolio Architecture

**Files:**
- Modify: `.env.example`
- Modify: `README.md`

**Interfaces:**
- Consumes: Finalized env vars (`KAREN_BOT_TOKEN`, `KAREN_OWNER_ID`, `GEMINI_API_KEY`, `KAREN_GEMINI_MODEL`), commands (`/start`, `/add`, `/list`, `/reset`), and module layout (`tasks.py`, `assistant.py`, `karen.py`) from Tasks 1–3.
- Produces: Up-to-date setup guide, natural conversation examples, architecture overview (CV-ready), and test instructions.

- [ ] **Step 1: Update `.env.example`**

Include:
```env
KAREN_BOT_TOKEN=
KAREN_OWNER_ID=
GEMINI_API_KEY=
KAREN_GEMINI_MODEL=gemini-4-hydrogen
```

- [ ] **Step 2: Update `README.md`**

- Add `GEMINI_API_KEY` (tùy chọn — bật hội thoại tự nhiên) and `KAREN_GEMINI_MODEL` (mặc định `gemini-4-hydrogen`) to the environment table.
- Add a crisp **Kiến trúc** section summarizing the 3-layer separation (`karen.py` / `assistant.py` / `tasks.py`), Function Calling, 2-step backend-enforced delete confirmation, secret redaction, and offline testability.
- Document natural conversation examples (thêm, xem, hoàn thành, dời lịch, xóa có xác nhận), `/reset`, and fallback to `/add` / `/list` when offline or without key.
- Keep Windows logon Task Scheduler instructions accurate and intact.

- [ ] **Step 3: Verify full test suite and git status**

Run: `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`
Expected: All tests PASS cleanly.

- [ ] **Step 4: Commit**

```bash
git add .env.example README.md
git commit -m "docs: document Gemini assistant setup, architecture, and chat flow"
```

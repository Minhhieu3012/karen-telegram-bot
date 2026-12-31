# Operating Karen

Use one machine, one bot account and one polling process. The lock in
`data/polling.lock` is released by the OS on exit. It protects this data
directory only. Stop the scheduled task before running manually. Windows
must be awake and signed in for the logon task. Use an always-on host if
delivery during sleep is required.

The background log is `data/karen.log`. Look for "Run polling", "Reminder
scan completed" (UTC, normally every 15 seconds), "Daily backup verified"
(Vietnam time) and scan/backup failures. The backup worker starts even
when Telegram is unreachable. It checks the local date every five minutes,
copies SQLite online, tests a restore, checks integrity, foreign keys and
row counts, and keeps seven verified daily snapshots under `data/backups`.
Inspect quarantined .invalid files separately. A daily snapshot captures the
first successful run that day, not later changes. Keep independent protected
copies off the machine for disk failure.

## Restore drill

Use a local filesystem supporting hard links (e.g. NTFS). Restrict the data
and recovery directories to the operating account. On Windows check the
Security tab and remove inherited access for other users before first use.
On Unix use mode 700 for directories and 600 for files. Backups contain
private records in plaintext. Never commit or send them in chat.

1. Stop polling and delivery. Keep the current DB and any SQLite sidecars
   together. Preserve that directory separately. Use the same schema version
   (currently 9) and trusted snapshots only.
2. From the activated environment create a new test copy with
   `python backup.py restore data/backups/karen-2027-01-04.sqlite3 data/review.sqlite3`
   using an actual snapshot date. The destination must be new. No messages
   are sent. For a manual snapshot use
   `python backup.py backup data/tasks.sqlite3 data/manual.sqlite3`.
3. Compare printed counts with your expected data. Inspect the copy locally
   using SQLite. Compare reminders (fire_utc, status, task_id), briefings
   (kind, local_date, status), series.next_fire and checkin_day with the
   last running DB and Telegram history. Account for changes since backup,
   including private mode. Resolve already delivered pending alerts and
   recurring occurrences before resuming. In-flight deliveries become
   uncertain and are not retried automatically. Sessions, drafts and
   previously issued approvals are invalidated. Do not proceed if unsure.
4. A drill ends here. For actual recovery only, after reconciliation run
   `python backup.py confirm data/review.sqlite3`. This clears the startup
   block. With the bot stopped and original files safely moved aside,
   place the reviewed standalone database at `data/tasks.sqlite3`. Start
   one worker and verify the scan log. Keep the previous copy for rollback.

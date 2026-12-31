# Windows startup

Karen can run in the background through the `Karen - Logon` task in Windows Task Scheduler. It starts when you sign in to Windows and uses the same `.env` and `data/tasks.sqlite3` as a manual run.

See [operations](operations.md) for single-instance locking, restricted data access, daily backup and safe recovery.

## Register the task

Follow the [local setup](../README.md#run-locally) first. For Python 3.13, use 3.13.1 or later when creating `.venv`. The `pythonw.exe` launcher in 3.13.0 may open a console window. [CPython 3.13.1 changelog](https://docs.python.org/3.13/whatsnew/changelog.html#python-3-13-1-final)

Stop any manual Karen process with `Ctrl+C`. Open PowerShell as the Windows user who will sign in, change to the repository root and run this block.

```powershell
$karenRoot = (Get-Location).Path
$karenPython = (Get-Item -LiteralPath '.venv\Scripts\pythonw.exe' -ErrorAction Stop).FullName
$karenScript = (Get-Item -LiteralPath 'karen.py' -ErrorAction Stop).FullName
$karenAccount = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$karenActionArgs = @{
    Execute          = $karenPython
    Argument         = ('"{0}" --background' -f $karenScript)
    WorkingDirectory = $karenRoot
}
$karenAction = New-ScheduledTaskAction @karenActionArgs
$karenTrigger = New-ScheduledTaskTrigger -AtLogOn -User $karenAccount
$karenRetryTrigger = New-ScheduledTaskTrigger -AtLogOn -User $karenAccount
$karenRetryTrigger.Delay = 'PT30S'
$karenRepeat = @{
    Interval          = 'PT1M'
    Duration          = 'PT10M'
    StopAtDurationEnd = $false
}
$karenRetryTrigger.Repetition = New-CimInstance -ClientOnly -Namespace 'Root/Microsoft/Windows/TaskScheduler' -ClassName 'MSFT_TaskRepetitionPattern' -Property $karenRepeat
$karenPrincipal = New-ScheduledTaskPrincipal -UserId $karenAccount -LogonType Interactive -RunLevel Limited
$karenSettingsArgs = @{
    MultipleInstances          = 'IgnoreNew'
    ExecutionTimeLimit         = [TimeSpan]::Zero
    AllowStartIfOnBatteries    = $true
    DontStopIfGoingOnBatteries = $true
    RestartCount              = 3
    RestartInterval           = (New-TimeSpan -Minutes 1)
}
$karenSettings = New-ScheduledTaskSettingsSet @karenSettingsArgs
$karenTask = @{
    TaskName    = 'Karen - Logon'
    Action      = $karenAction
    Trigger     = @($karenTrigger, $karenRetryTrigger)
    Principal   = $karenPrincipal
    Settings    = $karenSettings
    Description = 'Starts Karen when you sign in to Windows.'
}
Register-ScheduledTask @karenTask -Force
```

The first trigger starts Karen at sign-in. A backup trigger starts 30 seconds later and repeats every minute for ten minutes. Task Scheduler ignores additional starts while the task is running. If the checkout moves, run the registration block from its new location to update the paths.

## Verify or stop the task

In **Task Scheduler Library**, select **Karen - Logon** and click **Run** to test immediately. To verify automatic startup, restart Windows, sign in and send `/list` in Telegram. Karen should return the tasks saved before the restart.

Use **Disable** to prevent the next automatic start. Choose **End** to stop a running instance. Use **Enable** to restore startup at the next sign-in, or **Run** to start in the current session.

## Troubleshoot

```powershell
Get-ScheduledTask -TaskName 'Karen - Logon' | Select-Object TaskName, State
Get-ScheduledTaskInfo -TaskName 'Karen - Logon' | Select-Object LastRunTime, LastTaskResult
Get-Content -LiteralPath 'data\karen.log' -Encoding UTF8 -Tail 40
```

If the task fails before creating `data/karen.log`, check the executable, script and working directory on the **Actions** tab. If the log shows an authentication error, check `.env`. For a polling conflict, stop other Karen processes using the same token. Enable **All Tasks History** in Task Scheduler to record future task events.

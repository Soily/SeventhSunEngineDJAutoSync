# Removes only the AutoSync logon task. Leaves configuration, music and databases intact.
$ErrorActionPreference = 'Stop'
$name = 'Seventh Sun - Engine DJ AutoSync'
$task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if (-not $task) { Write-Host 'AutoSync logon task is not registered.'; return }
if ($task.State -eq 'Running') { throw 'Choose Exit safely from the tray and wait for the task to finish first.' }
Unregister-ScheduledTask -TaskName $name -Confirm:$false
Write-Host 'AutoSync autostart removed. Local data preserved.'

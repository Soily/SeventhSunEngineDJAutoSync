# Migrate only the known development logon task. Never terminate an active delivery.
$ErrorActionPreference = 'Stop'
try {
    $task = Get-ScheduledTask -TaskPath '\' | Where-Object { $_.TaskName -eq 'Seventh Sun - Engine DJ AutoSync' }
    if (-not $task) { exit 0 }
    $running = $task.State -in @('Running', 'Queued')
    $logon = @($task.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' -and $_.Enabled })
    if ($logon.Count -and $task.State -ne 'Disabled') {
        Disable-ScheduledTask -InputObject $task | Out-Null
        Write-Output 'Legacy development autostart disabled; configuration retained.'
    }
    if ($running) {
        Write-Output 'Development AutoSync is still running. Exit safely before opening production.'
        exit 2
    }
    exit 0
} catch {
    Write-Output "Could not inspect or disable the development task: $_"
    exit 1
}

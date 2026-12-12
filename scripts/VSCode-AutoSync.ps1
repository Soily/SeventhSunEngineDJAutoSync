# VS Code commands run over SSH; native imports remain in the interactive logon task.
param(
    [Parameter(Mandatory=$true)]
    [ValidateSet('Start','Status','Log','Playlist','Tests')][string]$Action
)
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $project
$python = Join-Path $project '.venv\Scripts\python.exe'
$taskName = 'Seventh Sun - Engine DJ AutoSync'
function Invoke-ProjectPython {
    param([string[]]$Arguments)
    & $python @Arguments
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
switch ($Action) {
    'Start' {
        $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
        if (-not $task) { throw 'AutoSync is not registered. Run the Install AutoSync Autostart task first.' }
        if ($task.State -in @('Running','Queued')) {
            Write-Host "AutoSync already $($task.State). No duplicate started."
        } elseif ($task.State -eq 'Ready') {
            Start-ScheduledTask -TaskName $taskName
            Write-Host 'Start requested in the interactive Windows session; use Status to verify.'
        } else { throw "AutoSync task state: $($task.State). Check Windows Task Scheduler." }
        Write-Host 'The existing requested mode is preserved.'
    }
    'Status' {
        $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
        if ($task) {
            Get-ScheduledTaskInfo -TaskName $taskName | Select-Object LastRunTime,LastTaskResult | Format-List
            Write-Host "Scheduled task: $($task.State)"
        } else { Write-Host 'AutoSync logon task not registered.' }
        Write-Host 'Runtime snapshot (may be stale if the worker is stopped):'
        Invoke-ProjectPython -Arguments @('-m','engine_dj_auto_sync','sync-status')
        # Avoid creating an empty inventory merely to inspect status.
        Invoke-ProjectPython -Arguments @('-c', "from pathlib import Path; from engine_dj_auto_sync.core.config import AppConfig; from engine_dj_auto_sync.__main__ import main; p=Path(AppConfig.load(Path('config.json')).inventory_database); print('Inventory:', p); raise SystemExit(main(['status']) if p.is_file() else 0)")
    }
    'Log' {
        $log = Join-Path $project 'logs\engine_dj_auto_sync.log'
        if (-not (Test-Path -LiteralPath $log)) { throw 'No log yet. Start AutoSync first.' }
        Write-Host 'Ctrl+C stops only this log viewer. Reopen after log rotation if necessary.'
        Get-Content -LiteralPath $log -Encoding UTF8 -Tail 30 -Wait
    }
    'Playlist' {
        Invoke-ProjectPython -Arguments @('-c', "from pathlib import Path; from engine_dj_auto_sync.core.config import AppConfig; from engine_dj_auto_sync.engine_inspect import main; raise SystemExit(main(['--playlist', AppConfig.load(Path('config.json')).target_playlist]))")
    }
    'Tests' {
        Invoke-ProjectPython -Arguments @('-m','pytest','-q')
        Invoke-ProjectPython -Arguments @('-m','unittest','discover','-s','Dev03e2','-v')
        & (Join-Path $project 'tests\test_playlist_navigation.ps1')
    }
}

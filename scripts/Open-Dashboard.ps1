# Invoke from the project checkout via SSH. Reuse the interactive logon task.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $root
$task = Get-ScheduledTask -TaskName 'Seventh Sun - Engine DJ AutoSync' -TaskPath '\'
$action = $task.Actions[0]
if ($task.Principal.LogonType -ne 'Interactive' -or
    $action.WorkingDirectory -ne $root -or
    $action.Execute -ne (Join-Path $root '.venv\Scripts\pythonw.exe') -or
    $action.Arguments -notmatch '^-m engine_dj_auto_sync tray --config "([^"]+)"$') {
    throw 'Check the installed interactive AutoSync task and its project directory.'
}
$configPath = $Matches[1]
$cfg = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
$db = if ($cfg.inventory_database) { $cfg.inventory_database } else { 'data/library.db' }
$state = [IO.Path]::GetFullPath($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($db)) + '.import'
[IO.Directory]::CreateDirectory($state) | Out-Null
$request = Join-Path $state 'show-dashboard'
[IO.File]::WriteAllText($request, '')
try {
    if ($task.State -ne 'Running') {
        Start-ScheduledTask -InputObject $task
    }
    $deadline = (Get-Date).AddSeconds(30)
    while (Test-Path -LiteralPath $request) {
        if ((Get-Date) -ge $deadline) {
            throw 'No dashboard response. Check the interactive login, task and AutoSync log.'
        }
        Start-Sleep -Milliseconds 250
    }
    Write-Host 'The desktop instance received the dashboard request.'
} finally {
    Remove-Item -LiteralPath $request -ErrorAction SilentlyContinue
}

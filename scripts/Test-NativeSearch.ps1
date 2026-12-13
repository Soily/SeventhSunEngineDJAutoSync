# Temporarily set an empty search field. May select a result and open its menu. No removal.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $root
$session = (Get-Process -Id $PID).SessionId
if (!$session) {
    $runner = Join-Path $PSScriptRoot 'Invoke-InteractiveDiagnostic.ps1'
    if (!(Test-Path -LiteralPath $runner)) { throw 'Install Invoke-InteractiveDiagnostic.ps1 for SSH diagnostics.' }
    & $runner -ProjectRoot $root -ScriptPath $PSCommandPath -TimeoutSeconds 120
    return
}
$target = & .\.venv\Scripts\python.exe -c 'from engine_dj_auto_sync.removal import probe_payload; probe_payload()'
if ($LASTEXITCODE -or !$target) { throw 'No sample available.' }
& .\src\engine_dj_auto_sync\windows\RemoveTrack.ps1 -Target $target -Probe

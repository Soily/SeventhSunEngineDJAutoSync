# Run as the intended Windows user. No administrator, autologon or power changes.
param(
    [string]$Config = 'config.json',
    [string]$InventoryDatabase,
    [ValidateSet('automatic','performance','paused')][string]$Mode,
    [switch]$NoStart
)
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $project
$python = Join-Path $project '.venv\Scripts\python.exe'
$pythonw = Join-Path $project '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Create the project virtual environment first.' }
if (-not (Test-Path -LiteralPath $pythonw)) { throw 'pythonw.exe is missing from the virtual environment.' }
$configPath = (Resolve-Path -LiteralPath $Config).Path
$taskName = 'Seventh Sun - Engine DJ AutoSync'
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing -and $existing.State -eq 'Running') { throw 'AutoSync is already running. Exit safely from the tray before replacing its startup task.' }
# Only update the configured inventory when explicitly requested. Preserve other keys.
$configureArgs = @((Join-Path $PSScriptRoot 'Configure-AutoSync.py'), $configPath)
if ($InventoryDatabase) { $configureArgs += @('--inventory-database', $InventoryDatabase) }
& $python @configureArgs
if ($LASTEXITCODE -ne 0) { throw 'Configuration or installation check failed.' }
if ($Mode) {
    & $python -m engine_dj_auto_sync sync-mode --config $configPath $Mode
    if ($LASTEXITCODE -ne 0) { throw 'Mode configuration failed.' }
}
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $pythonw -Argument "-m engine_dj_auto_sync tray --config `"$configPath`"" -WorkingDirectory $project
$productionStartup = Join-Path ([Environment]::GetFolderPath('Startup')) 'Seventh Sun Engine DJ AutoSync.lnk'
$triggerArgs = @{}
if (-not (Test-Path -LiteralPath $productionStartup)) {
    $triggerArgs.Trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
}
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $taskName -Action $action @triggerArgs -Principal $principal -Settings $settings -Description 'Interactive per-user Engine DJ music synchronization and tray control.' -Force | Out-Null
if ($triggerArgs.Count) {
    Write-Host "Installed development logon task: $taskName"
} else {
    Write-Host "Production autostart is enabled; installed on-demand development task: $taskName"
}
if (-not $NoStart) { Start-ScheduledTask -TaskName $taskName; Write-Host 'Start requested.' }

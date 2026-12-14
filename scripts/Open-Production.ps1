# Start the installed GUI from SSH in the current user's interactive session.
param(
    [Parameter(Mandatory=$true)][string]$Interpreter,
    [Parameter(Mandatory=$true)][string]$Profile
)
$ErrorActionPreference = 'Stop'
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
# Distinct from the development logon task; no login trigger is registered.
$name = 'Seventh Sun - Engine DJ AutoSync (Production)'
$task = Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction SilentlyContinue
if ($task -and $task.State -in @('Running','Queued')) {
    # A running installed GUI consumes the same profile-local request as a second launch.
    $config = Join-Path $Profile 'config.json'
    if (Test-Path -LiteralPath $config -PathType Leaf) {
        $cfg = Get-Content -LiteralPath $config -Raw -Encoding UTF8 | ConvertFrom-Json
        $db = if ($cfg.inventory_database) { [string]$cfg.inventory_database } else { 'data/library.db' }
        if (-not [IO.Path]::IsPathRooted($db)) { $db = Join-Path $Profile $db }
        $state = [IO.Path]::GetFullPath($db) + '.import'
        if (Test-Path -LiteralPath $state -PathType Container) {
            [IO.File]::WriteAllText((Join-Path $state 'show-dashboard'), '')
        }
    }
    Write-Host 'Production GUI already running or queued; dashboard requested if initialized.'
    return
}
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$action = New-ScheduledTaskAction -Execute $Interpreter -Argument '-m engine_dj_auto_sync gui' -WorkingDirectory $Profile
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $name -TaskPath '\' -Action $action -Principal $principal -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName $name -TaskPath '\'
Write-Host 'Production GUI start requested in the interactive Windows session; use Status or Log to verify.'

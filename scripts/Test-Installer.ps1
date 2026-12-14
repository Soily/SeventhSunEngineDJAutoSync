# Run the existing installer test in the logged-in user's desktop, not SSH Session 0.
param(
    [Parameter(Mandatory=$true)][string]$Interpreter,
    [Parameter(Mandatory=$true)][string]$Builder
)
$ErrorActionPreference = 'Stop'
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$name = 'Seventh Sun - Engine DJ AutoSync (Test Installer)'
$root = Split-Path $PSScriptRoot -Parent
$task = Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction SilentlyContinue
if ($task -and $task.State -in @('Running','Queued')) {
    throw 'An installer test is already running or queued. Complete Setup on the Windows desktop first.'
}
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$action = New-ScheduledTaskAction -Execute $Interpreter -Argument "-u `"$Builder`" --test" -WorkingDirectory $root
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $name -TaskPath '\' -Action $action -Principal $principal -Settings $settings -Force | Out-Null
try {
    $before = (Get-ScheduledTaskInfo -TaskName $name -TaskPath '\').LastRunTime
    Start-ScheduledTask -TaskName $name -TaskPath '\'
    Write-Host 'Installer test requested on the interactive Windows desktop. Complete Setup there; the runtime probe follows automatically.'
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $started = $false
    while ($true) {
        $state = (Get-ScheduledTask -TaskName $name -TaskPath '\').State
        $info = Get-ScheduledTaskInfo -TaskName $name -TaskPath '\'
        if ($state -eq 'Running' -or $info.LastRunTime -ne $before) { $started = $true }
        if ($started -and $state -notin @('Running','Queued')) {
            if ($info.LastTaskResult -ne 0) {
                throw "Installer test failed (task result $($info.LastTaskResult)). Check the Windows desktop."
            }
            Write-Host 'PASS: Setup completed and the installed runtime probe succeeded.'
            break
        }
        if (!$started -and $clock.Elapsed.TotalSeconds -ge 30) {
            throw "Installer test did not start (task result $($info.LastTaskResult)). Check the interactive Windows login."
        }
        Start-Sleep -Milliseconds 500
    }
} finally {
    # Do not terminate an installer that is still in use if SSH is interrupted.
    $task = Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction SilentlyContinue
    if ($task -and $task.State -notin @('Running','Queued')) {
        Unregister-ScheduledTask -TaskName $name -TaskPath '\' -Confirm:$false
    }
}

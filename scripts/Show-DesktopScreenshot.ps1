param([Parameter(Mandatory=$true)][string]$Interpreter)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $root
$task = "Seventh Sun - Screenshot $([guid]::NewGuid().ToString('N'))"
$data = Join-Path $root 'data'
New-Item -ItemType Directory -Path $data -Force | Out-Null
$image = Join-Path $data 'desktop-screenshot.png'
$result = Join-Path $data 'desktop-screenshot.json'
Remove-Item $image, $result -ErrorAction SilentlyContinue
if (-not (Test-Path -LiteralPath $Interpreter -PathType Leaf)) { throw "Python launcher not found: $Interpreter" }
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$action = New-ScheduledTaskAction -Execute $Interpreter `
    -Argument "`"$root\scripts\Capture-Desktop.py`" `"$image`" `"$result`"" -WorkingDirectory $root
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 1) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
try {
    Register-ScheduledTask -TaskName $task -Action $action -Principal $principal -Settings $settings -Force | Out-Null
    Start-ScheduledTask -TaskName $task
    $deadline = (Get-Date).AddSeconds(25)
    while (!(Test-Path -LiteralPath $result)) {
        if ((Get-Date) -gt $deadline) { throw 'Desktop screenshot timed out.' }
        Start-Sleep -Milliseconds 250
    }
    $info = Get-Content -LiteralPath $result -Raw | ConvertFrom-Json
    Write-Host "`n========== DESKTOP SCREENSHOT =========="
    $info | Format-List
    if (!$info.success) { throw $info.error }
    Write-Host "Screenshot: $image"
    if ($env:VSCODE_IPC_HOOK_CLI -and (Get-Command code -ErrorAction SilentlyContinue)) {
        & code --reuse-window $image
    } else { Write-Host 'Open data/desktop-screenshot.png in VS Code.' }
}
finally {
    Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue
}

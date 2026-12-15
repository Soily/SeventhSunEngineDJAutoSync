$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName @('System.Windows.Forms','System.Drawing','UIAutomationClient','UIAutomationTypes','WindowsBase')
$refs=@('System.Windows.Forms','System.Drawing','System','UIAutomationClient','UIAutomationTypes','WindowsBase') | ForEach-Object { [Reflection.Assembly]::LoadWithPartialName($_).Location }
Add-Type -Path (Join-Path $PSScriptRoot 'AutoDrop.cs') -ReferencedAssemblies $refs
[SssAutoDrop]::InitializeDpi()
$session=(Get-Process -Id $PID).SessionId
if (!$session) { throw 'Engine DJ window setup requires the interactive desktop.' }
$deadline=[DateTime]::UtcNow.AddSeconds(25)
while ([DateTime]::UtcNow -lt $deadline) {
    $engine=@(Get-Process -Name 'Engine DJ' -ErrorAction SilentlyContinue | Where-Object SessionId -eq $session)
    if ($engine.Count -eq 1 -and $engine[0].MainWindowHandle -ne 0) {
        $bounds=[SssAutoDrop]::MaximizeEngineWindow($engine[0].Id)
        Write-Output "Engine DJ window verified: $bounds"
        exit 0
    }
    Start-Sleep -Milliseconds 250
}
throw 'Engine DJ main window not ready at startup.'

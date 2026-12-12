param([Parameter(Mandatory=$true)][string]$RequestPath)
$ErrorActionPreference = 'Stop'
$started = $false
try {
    $project = (Get-Location).Path
    $item = Get-Content -LiteralPath $RequestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $session = [System.Diagnostics.Process]::GetCurrentProcess().SessionId
    $engine = @(Get-Process -Name 'Engine DJ' | Where-Object SessionId -eq $session)
    if ($session -eq 0 -or $engine.Count -ne 1) { throw 'Expected one Engine DJ process in the interactive session.' }
    Add-Type -AssemblyName System.Windows.Forms,System.Drawing,UIAutomationClient,UIAutomationTypes,WindowsBase
    $refs = @('System.Windows.Forms','System.Drawing','System','UIAutomationClient','UIAutomationTypes','WindowsBase') | ForEach-Object { [Reflection.Assembly]::LoadWithPartialName($_).Location }
    Add-Type -Path (Join-Path $PSScriptRoot 'AutoDrop.cs') -ReferencedAssemblies $refs
    [SssAutoDrop]::InitializeDpi()
    . (Join-Path $PSScriptRoot 'Find-PlaylistTarget.ps1')
    $resolver = [Func[int,string,System.Drawing.Point]] { param($pidValue,$nameValue) Find-OcrTarget $pidValue $nameValue }
    [SssAutoDrop]::ActivateEngineWindow($engine[0].Id)
    Start-Sleep -Milliseconds 500
    $null = Find-OcrTarget $engine[0].Id $item.playlist
    $file = Get-Item -LiteralPath $item.music_file
    if ($file.PSIsContainer -or $file.Length -le 0 -or $file.Length -ne $item.size) { throw 'Source file changed or is invalid.' }
    $started = $true
    $result = [SssAutoDrop]::Run($file.FullName, $engine[0].Id, $item.playlist, $resolver)
    Write-Output $result
    if ($result -eq 'OLE result: Copy') { exit 0 }
    # These messages are emitted before the mouse-down/drag in the validated worker.
    if ($result -eq 'Cancelled: source or target obscured' -or $result -eq 'Cancelled: target is not Engine DJ' -or $result -eq 'Cancelled: mouse unavailable') { exit 10 }
    exit 11
} catch {
    Write-Output ($_ | Out-String)
    if ($started) { exit 11 }
    exit 10
}

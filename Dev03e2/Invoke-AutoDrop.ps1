param([switch]$DiagnosticOnly)
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $project
$request = Join-Path $project 'data\import-probe-request.json'
$log = Join-Path $project 'data\import-probe-result.txt'
if ($DiagnosticOnly) { $log = Join-Path $project 'data\playlist-ocr-result.txt' }
$python = Join-Path $project '.venv\Scripts\python.exe'
$prepare = Join-Path $PSScriptRoot 'prepare.py'
function Write-Result($message) { Add-Content -LiteralPath $log -Value $message -Encoding UTF8 }
try {
    Set-Content -LiteralPath $log -Value (Get-Date -Format o) -Encoding UTF8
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
    Write-Result 'Engine DJ foreground window verified.'

    if ($DiagnosticOnly) {
        $cfg = Get-Content config.json -Raw -Encoding UTF8 | ConvertFrom-Json
        $point = Find-OcrTarget $engine[0].Id $cfg.target_playlist
        Write-Result "OCR diagnostic: exact target '$($cfg.target_playlist)' at $point. No import performed."
        return
    }
    if (Test-Path -LiteralPath $request) {
        & $python $prepare --verify | ForEach-Object { Write-Result $_ }
        if ($LASTEXITCODE -eq 0) { Write-Result 'Previous import verified; no further file submitted.'; return }
        if ($LASTEXITCODE -ne 3) { throw 'Existing request could not be verified; retained.' }
    }
    & $python $prepare | ForEach-Object { Write-Result $_ }
    if ($LASTEXITCODE -ne 0) { throw 'Preparation failed; no file submitted.' }
    $item = Get-Content -LiteralPath $request -Raw -Encoding UTF8 | ConvertFrom-Json
    $file = Get-Item -LiteralPath $item.music_file
    if ($file.PSIsContainer -or $file.Length -le 0 -or $file.Length -ne $item.size) { throw 'Source file changed or is invalid.' }
    $result = [SssAutoDrop]::Run($file.FullName, $engine[0].Id, $item.playlist, $resolver)
    Write-Result "$result`r`n$($file.FullName)"
    if ($result -ne 'OLE result: Copy') { throw 'OLE drop was not confirmed; request retained.' }
    for ($i=0; $i -lt 6; $i++) {
        & $python $prepare --verify | ForEach-Object { Write-Result $_ }
        if ($LASTEXITCODE -eq 0) { Write-Result 'SUCCESS: database verified.'; return }
        if ($LASTEXITCODE -ne 3) { throw 'Verification failed; request retained.' }
        Start-Sleep -Seconds 5
    }
    throw 'Database confirmation not yet available; request retained. No automatic repeat.'
} catch {
    Write-Result ($_ | Out-String)
    throw
}

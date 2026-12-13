$ErrorActionPreference = 'Stop'
$session = (Get-Process -Id $PID).SessionId
$engine = @(Get-Process -Name 'Engine DJ' | Where-Object { $_.SessionId -eq $session -and $_.MainWindowHandle -ne 0 })
if ($engine.Count -ne 1) { throw 'Expected one Engine DJ desktop window.' }
$enginePid = $engine[0].Id
$windows = Join-Path (Get-Location).Path 'src\engine_dj_auto_sync\windows'
$project = Join-Path $env:TEMP ('AutoSync-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($project)
try {
    Add-Type -AssemblyName @('System.Windows.Forms','System.Drawing','UIAutomationClient','UIAutomationTypes','WindowsBase')
    $refs = @('System.Windows.Forms','System.Drawing','System','UIAutomationClient','UIAutomationTypes','WindowsBase') | ForEach-Object { [Reflection.Assembly]::LoadWithPartialName($_).Location }
    Add-Type -Path (Join-Path $windows 'AutoDrop.cs') -ReferencedAssemblies $refs
    [SssAutoDrop]::InitializeDpi()
    . (Join-Path $windows 'Find-PlaylistTarget.ps1')
    $rootElement = [Windows.Automation.AutomationElement]::FromHandle($engine[0].MainWindowHandle)
    "Engine PID: $enginePid"
    foreach ($id in @('CollectionNavigationBar.AllCollections.Collection.Craylist','FilterBoxButton','DevicePanelButton')) {
        $filter = [Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::AutomationIdProperty,$id)
        $hits = $rootElement.FindAll([Windows.Automation.TreeScope]::Descendants,$filter)
        "$id : $($hits.Count) found, $(@($hits | Where-Object { !$_.Current.IsOffscreen }).Count) visible"
    }
    try {
        $region = [SssAutoDrop]::PlaylistRegion($enginePid)
        "PlaylistRegion: $region"
        $rows = @(Read-OcrRows $enginePid)
        "OCR rows: $($rows.Count)"
        $target = (Get-Content -LiteralPath '.\config.json' -Raw -Encoding UTF8 | ConvertFrom-Json).target_playlist
        "Configured target matches: $(@($rows | Where-Object { $_.Name -ceq $target -or $_.Raw -ceq $target }).Count)"
    } catch { "Dev04 recognition failed: $($_.Exception.Message)" }
} finally {
    Remove-Item -LiteralPath $project -Recurse -Force -ErrorAction SilentlyContinue
}

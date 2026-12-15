param([Parameter(Mandatory=$true)][string]$RequestPath)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
$source=Join-Path (Split-Path -Parent $PSScriptRoot) 'src\engine_dj_auto_sync\windows'
Add-Type -AssemblyName @('System.Windows.Forms','System.Drawing','UIAutomationClient','UIAutomationTypes','WindowsBase')
$refs=@('System.Windows.Forms','System.Drawing','System','UIAutomationClient','UIAutomationTypes','WindowsBase') | ForEach-Object { [Reflection.Assembly]::LoadWithPartialName($_).Location }
Add-Type -Path (Join-Path $source 'AutoDrop.cs') -ReferencedAssemblies $refs
[SssAutoDrop]::InitializeDpi()
$session=(Get-Process -Id $PID).SessionId
$engine=@(Get-Process -Name 'Engine DJ' | Where-Object SessionId -eq $session)
if (!$session -or $engine.Count -ne 1) { throw 'Run this probe on the interactive Engine DJ desktop, not in Session 0.' }
$item=Get-Content -LiteralPath $RequestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$project=Split-Path -Parent $RequestPath
. (Join-Path $source 'Find-PlaylistTarget.ps1')
$script:OcrNavigation=@($item.navigation)
$script:NavigationModeFile=$item.mode_file
$script:NavigationProbe=$true
$enginePid=$engine[0].Id
[SssAutoDrop]::ActivateEngineWindow($enginePid)
$before=[SssAutoDrop]::PlaylistRegion($enginePid)
Write-Output "Sidebar width before: $($before.Width) px"
try {
    $target=Find-ModelHierarchyTarget $enginePid $script:OcrNavigation $item.limit
    # Select for visual inspection only. No context menu or write command.
    [SssAutoDrop]::LibraryClick($enginePid,$target.Point,$false)
    Start-Sleep -Milliseconds 400
    $bounds=[SssAutoDrop]::ClientArea((Get-Process -Id $enginePid).MainWindowHandle)
    $footer=[Drawing.Rectangle]::FromLTRB($bounds.Left,$bounds.Bottom-50,$bounds.Right,$bounds.Bottom)
    $labels=@(Read-RegionLabels $enginePid $footer)
    $name=$script:OcrNavigation[-1].name
    $pattern='^'+[regex]::Escape($name)+'\s*\(\s*[\d,]+\s+Tracks?\b'
    if (@($labels | Where-Object {$_.Raw -match $pattern}).Count -ne 1) { throw "Selected footer not confirmed: $($labels.Raw -join ' | ')" }
    Write-Output "NAVIGATION PASS: $name | $($target.Point) | $($labels.Raw -join ' | ')"
} finally {
    try {
        $after=[SssAutoDrop]::PlaylistRegion($enginePid)
        Write-Output "Sidebar width after: $($after.Width) px (change: $($after.Width - $before.Width) px)"
    } catch { Write-Warning "Final sidebar width unavailable: $($_.Exception.Message)" }
}

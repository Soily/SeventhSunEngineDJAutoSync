param([Parameter(Mandatory=$true)][string]$TargetFile,[Parameter(Mandatory=$true)][string]$ModeFile,[Parameter(Mandatory=$true)][string]$Guard)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
$opened=$false
$submitted=$false
$editing=$false
$clipboard=$null
try {
    Add-Type -AssemblyName @('System.Windows.Forms','System.Drawing','UIAutomationClient','UIAutomationTypes','WindowsBase')
    $refs=@('System.Windows.Forms','System.Drawing','System','UIAutomationClient','UIAutomationTypes','WindowsBase') | ForEach-Object { [Reflection.Assembly]::LoadWithPartialName($_).Location }
    Add-Type -Path (Join-Path $PSScriptRoot 'AutoDrop.cs') -ReferencedAssemblies $refs
    [SssAutoDrop]::InitializeDpi()
    $session=(Get-Process -Id $PID).SessionId
    $engine=@(Get-Process -Name 'Engine DJ' | Where-Object SessionId -eq $session)
    if (!$session -or $engine.Count -ne 1) { throw 'Expected one interactive Engine DJ.' }
    $processId=$engine[0].Id
    $item=Get-Content -LiteralPath $TargetFile -Raw -Encoding UTF8 | ConvertFrom-Json
    $project=Split-Path -Parent $ModeFile
    $script:OcrNavigation=@($item.navigation)
    . (Join-Path $PSScriptRoot 'Find-PlaylistTarget.ps1')
    . (Join-Path $PSScriptRoot 'RenameEditor.ps1')
    $script:NavigationModeFile = $ModeFile
    function Confirm-Mode {
        if ((Get-Content -LiteralPath $ModeFile -Raw | ConvertFrom-Json).mode -ne 'automatic') { throw 'Mode changed.' }
    }
    function Confirm-Guard([string]$stage) {
        $request=Join-Path $Guard $stage
        [IO.File]::WriteAllText($request,'check')
        $deadline=[DateTime]::UtcNow.AddSeconds(30)
        while (![IO.File]::Exists("$request.reply")) {
            if ([DateTime]::UtcNow -ge $deadline) { throw 'Playlist verification timeout.' }
            Start-Sleep -Milliseconds 50
        }
        if ([IO.File]::ReadAllText("$request.reply") -cne 'ok') { throw 'Playlist verification cancelled.' }
        Confirm-Mode
    }
    function Confirm-EditorWindow {
        [SssAutoDrop]::CheckLibrary($processId)
        if (!([SssAutoDrop]::ClientArea($engine[0].MainWindowHandle)).Equals($bounds)) {
            throw 'Engine DJ window changed during rename.'
        }
    }
    Confirm-Mode
    [SssAutoDrop]::ActivateEngineWindow($processId)
    $target=Find-ModelHierarchyTarget $processId $script:OcrNavigation $item.limit
    $bounds=[SssAutoDrop]::ClientArea($engine[0].MainWindowHandle)
    $point=$target.Point
    $menu=[Drawing.Rectangle]::FromLTRB([Math]::Max($bounds.Left,$point.X-360),[Math]::Max($bounds.Top,$point.Y-420),[Math]::Min($bounds.Right,$point.X+420),[Math]::Min($bounds.Bottom,$point.Y+420))
    Confirm-Mode
    [SssAutoDrop]::CheckLibrary($processId)
    $before=[SssAutoDrop]::CaptureRegion($menu)
    [SssAutoDrop]::LibraryClick($processId,$point,$true)
    $opened=$true
    Start-Sleep -Milliseconds 400
    function Find-Rename {
        [SssAutoDrop]::CheckLibrary($processId)
        $after=[SssAutoDrop]::CaptureRegion($menu)
        try { $popup=[SssAutoDrop]::PlaylistPopupBounds($before,$after,$menu,$point) }
        finally { $after.Dispose() }
        # Preserve the previous broad OCR fallback for other themes or renderers.
        $regions=@($menu)
        if (!$popup.IsEmpty) { $regions=@($popup,$menu) }
        $details=@()
        foreach ($region in $regions) {
            foreach ($scale in @(3,2,1)) {
                $labels=@(Read-RegionLabels $processId $region -PreferredScale $scale)
                $rename=@($labels | Where-Object {$_.Raw -ieq 'Rename'})
                $remove=@($labels | Where-Object {$_.Raw -ieq 'Remove'})
                $export=@($labels | Where-Object {$_.Raw -ieq 'Export'})
                if ($rename.Count -eq 1 -and $remove.Count -eq 1 -and $export.Count -eq 1 -and
                    $rename[0].Y -lt $remove[0].Y -and $remove[0].Y -lt $export[0].Y) {
                    $dy1=$remove[0].Y-$rename[0].Y; $dy2=$export[0].Y-$remove[0].Y
                    if ([Math]::Abs($rename[0].X-$remove[0].X) -le $dy1 -and
                        [Math]::Abs($rename[0].X-$export[0].X) -le $dy2 -and
                        [Math]::Abs($dy1-$dy2) -le [Math]::Max($dy1,$dy2)/2) {
                        return $rename[0].Point
                    }
                }
                $details += "region=$region scale=$scale labels=$($labels.Raw -join ' | ')"
            }
        }
        throw "Playlist Rename menu not verified. $($details -join '; ')"
    }
    $command=Find-Rename
    Confirm-Guard 'menu'
    if (!$command.Equals((Find-Rename))) { throw 'Rename command moved.' }
    [SssAutoDrop]::LibraryClick($processId,$command,$false)
    $opened=$false
    $editing=$true
    Start-Sleep -Milliseconds 250
    $clipboard=[SssAutoDrop+RenameClipboard]::new($processId)
    Invoke-VerifiedRenameEditor -Old $item.old -New $item.new `
        -Check { Confirm-Mode; Confirm-EditorWindow } `
        -Read { param($text) $clipboard.Matches($text) } `
        -Replace { param($text) $clipboard.Paste($text) } `
        -Verify { Confirm-Guard 'dialog' } `
        -Commit { $script:submitted=$true; [Windows.Forms.SendKeys]::SendWait('{ENTER}') }
    exit 0
} catch {
    Write-Output $_.Exception.Message
    if ($submitted) { exit 11 }
    exit 10
} finally {
    if ($before) { $before.Dispose() }
    if ($editing -and !$submitted) {
        # The verified native menu was clicked; cancel in the same window
        # even if the custom editor exposes no readable accessibility value.
        try { Confirm-Mode; Confirm-EditorWindow; [Windows.Forms.SendKeys]::SendWait('{ESC}') } catch {}
    }
    if ($clipboard) { $clipboard.Dispose() }
    if ($opened) {
        try { [SssAutoDrop]::CheckLibrary($processId); [Windows.Forms.SendKeys]::SendWait('{ESC}') }
        catch { Write-Warning 'Could not verify menu dismissal.' }
    }
}

param([Parameter(Mandatory=$true)][string]$TargetFile,[Parameter(Mandatory=$true)][string]$ModeFile,[Parameter(Mandatory=$true)][string]$Guard)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
$submitted=$false
$opened=$false
$before=$null
try {
    Add-Type -AssemblyName @('System.Windows.Forms','System.Drawing','UIAutomationClient','UIAutomationTypes','WindowsBase')
    $refs=@('System.Windows.Forms','System.Drawing','System','UIAutomationClient','UIAutomationTypes','WindowsBase') | ForEach-Object { [Reflection.Assembly]::LoadWithPartialName($_).Location }
    Add-Type -Path (Join-Path $PSScriptRoot 'AutoDrop.cs') -ReferencedAssemblies $refs
    [SssAutoDrop]::InitializeDpi()
    $session=(Get-Process -Id $PID).SessionId
    $engine=@(Get-Process -Name 'Engine DJ' | Where-Object SessionId -eq $session)
    if (!$session -or $engine.Count -ne 1) { throw 'Expected one interactive Engine DJ.' }
    $processId=$engine[0].Id
    [SssAutoDrop]::ActivateEngineWindow($processId)
    $track=Get-Content -LiteralPath $TargetFile -Raw -Encoding UTF8 | ConvertFrom-Json
    $project=Split-Path -Parent $ModeFile
    $script:OcrNavigation=@($track.navigation)
    if (!$script:OcrNavigation.Count -or $track.kind -notin @('tracks','playlist')) { throw 'Incomplete folder action.' }
    $name=$script:OcrNavigation[-1].name
    . (Join-Path $PSScriptRoot 'Find-PlaylistTarget.ps1')
    $script:NavigationModeFile = $ModeFile
    . (Join-Path $PSScriptRoot 'CollectionSearch.ps1')
    . (Join-Path $PSScriptRoot 'FolderMenu.ps1')
    $window=[Windows.Automation.AutomationElement]::FromHandle($engine[0].MainWindowHandle)
    $anchor=$window.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::AutomationIdProperty,'FilterBoxButton'))
    if ($anchor.Count -ne 1) { throw 'Library search anchor unavailable.' }
    $height=[int]$anchor[0].Current.BoundingRectangle.Height
    $bounds=[SssAutoDrop]::ClientArea($engine[0].MainWindowHandle)
    $footer=[Drawing.Rectangle]::new([int]($bounds.Left+$bounds.Width/4),[int]($bounds.Bottom-2*$height),[int]($bounds.Width/2),2*$height)
    function Confirm-Footer {
        [SssAutoDrop]::CheckLibrary($processId)
        if (!([SssAutoDrop]::ClientArea($engine[0].MainWindowHandle)).Equals($bounds)) { throw 'Engine DJ window moved.' }
        $pattern='^'+[regex]::Escape($name)+'\s*\(\s*([\d,]+)\s+Tracks?\b'
        $hits=@(Read-RegionLabels $processId $footer | Where-Object {$_.Raw -match $pattern})
        if ($hits.Count -ne 1) { throw 'Expected exact playlist view.' }
        $match=[regex]::Match($hits[0].Raw,$pattern,[Text.RegularExpressions.RegexOptions]::IgnoreCase)
        if (!$match.Success -or [int]($match.Groups[1].Value -replace ',','') -ne [int]$track.count) { throw "Expected $($track.count) tracks." }
    }
    function Confirm-Source {
        if ((Get-Content -LiteralPath $ModeFile -Raw | ConvertFrom-Json).mode -ne 'automatic') { throw 'Mode changed.' }
        if (![IO.Directory]::Exists($track.source_root) -or !([IO.Directory]::EnumerateFileSystemEntries($track.source_root) | Select-Object -First 1)) { throw 'Source offline or empty.' }
        if ($track.remove_playlist) {
            try { [void][IO.File]::GetAttributes($track.folder); throw 'Folder returned.' }
            catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] { }
        } else {
            foreach ($path in $track.paths) {
                try { [void][IO.File]::GetAttributes($path); throw 'Source file returned.' }
                catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] { }
            }
        }
    }
    function Confirm-Guard {
        $request=Join-Path $Guard 'menu'
        [IO.File]::WriteAllText($request,'check')
        $deadline=[DateTime]::UtcNow.AddSeconds(30)
        while (![IO.File]::Exists("$request.reply")) {
            if ([DateTime]::UtcNow -ge $deadline) { throw 'Folder verification timeout.' }
            Start-Sleep -Milliseconds 50
        }
        if ([IO.File]::ReadAllText("$request.reply") -cne 'ok') { throw 'Folder verification cancelled.' }
    }
    Confirm-Source
    $targetRow=Find-ModelHierarchyTarget $processId $script:OcrNavigation $track.limit
    [SssAutoDrop]::LibraryClick($processId,$targetRow.Point,$false)
    Start-Sleep -Milliseconds 600
    Confirm-Footer
    if ($track.kind -eq 'tracks') {
        # Same verified first-row geometry used by CollectionSearch.ps1.
        $sidebar=[SssAutoDrop]::PlaylistRegion($processId)
        $point=[SssAutoDrop]::FirstTrackPoint($bounds,$sidebar,$height)
        [SssAutoDrop]::LibraryClick($processId,$point,$false)
        [SssAutoDrop]::CheckLibrary($processId)
        [Windows.Forms.SendKeys]::SendWait('^a')
        Start-Sleep -Milliseconds 300
        Confirm-Footer
    } else { $point=$targetRow.Point }
    # Capture the selected rows before opening the popup; the menu detector
    # must not mistake the selected-track highlight for a newly painted menu.
    $left=[Math]::Max($bounds.Left,$point.X-10*$height)
    $top=[Math]::Max($bounds.Top,$point.Y-12*$height)
    $right=[Math]::Min($bounds.Right,$point.X+12*$height)
    $bottom=[Math]::Min($bounds.Bottom,$point.Y+12*$height)
    $menu=[Drawing.Rectangle]::FromLTRB($left,$top,$right,$bottom)
    [SssAutoDrop]::CheckLibrary($processId)
    $before=[SssAutoDrop]::CaptureRegion($menu)
    [SssAutoDrop]::LibraryClick($processId,$point,$true)
    $opened=$true
    Start-Sleep -Milliseconds 400
    function Get-FolderCommand {
        [SssAutoDrop]::CheckLibrary($processId)
        $after=[SssAutoDrop]::CaptureRegion($menu)
        try {
            $popup=[SssAutoDrop]::PlaylistPopupBounds($before,$after,$menu,$point)
            Find-FolderMenuPoint $track.kind $menu $popup {
                param($region,$scale)
                [SssAutoDrop]::CheckLibrary($processId)
                Read-RegionLabels $processId $region -PreferredScale $scale
            }
        } catch {
            # Reuse the opt-in navigation recorder location for actual menu
            # images, so a failed popup can be analyzed without another build.
            if ($env:AUTOSYNC_NAV_TRACE_DIR) {
                try {
                    $dir=Join-Path $env:AUTOSYNC_NAV_TRACE_DIR ('folder-menu-'+[guid]::NewGuid().ToString('N'))
                    [void][IO.Directory]::CreateDirectory($dir)
                    $before.Save((Join-Path $dir 'before.png'),[Drawing.Imaging.ImageFormat]::Png)
                    $after.Save((Join-Path $dir 'after.png'),[Drawing.Imaging.ImageFormat]::Png)
                    Set-Content -LiteralPath (Join-Path $dir 'details.txt') -Value "kind=$($track.kind) click=$point region=$menu popup=$popup error=$($_.Exception.Message)" -Encoding UTF8
                } catch { Write-Warning "Could not save folder menu diagnostics: $($_.Exception.Message)" }
            }
            throw
        } finally { $after.Dispose() }
    }
    $command=Get-FolderCommand
    Confirm-Footer
    Confirm-Guard
    Confirm-Source
    Confirm-Footer
    if (!$command.Equals((Get-FolderCommand))) { throw 'Folder command changed.' }
    $submitted=$true
    [SssAutoDrop]::LibraryClick($processId,$command,$false)
    $opened=$false
    exit 0
} catch {
    Write-Output $_.Exception.Message
    if ($submitted) { exit 2 }
    exit 10
} finally {
    if ($before) { $before.Dispose() }
    if ($opened -and !$submitted) {
        try { [SssAutoDrop]::CheckLibrary($processId); [Windows.Forms.SendKeys]::SendWait('{ESC}') }
        catch { Write-Warning 'Could not verify menu dismissal.' }
    }
}

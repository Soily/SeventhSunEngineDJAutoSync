param([Parameter(Mandatory=$true)][string]$TargetFile,[Parameter(Mandatory=$true)][string]$ModeFile,[Parameter(Mandatory=$true)][string]$Guard)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
$submitted=$false
$opened=$false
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
    $window=[Windows.Automation.AutomationElement]::FromHandle($engine[0].MainWindowHandle)
    $anchor=$window.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::AutomationIdProperty,'FilterBoxButton'))
    if ($anchor.Count -ne 1) { throw 'Library search anchor unavailable.' }
    $height=[int]$anchor[0].Current.BoundingRectangle.Height
    $bounds=[SssAutoDrop]::ClientArea($engine[0].MainWindowHandle)
    $sidebar=[SssAutoDrop]::PlaylistRegion($processId)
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
        $point=[Drawing.Point]::new([int]($sidebar.Right+($bounds.Right-$sidebar.Right)/4),[int]($sidebar.Top+$height/2))
        [SssAutoDrop]::LibraryClick($processId,$point,$false)
        [SssAutoDrop]::CheckLibrary($processId)
        [Windows.Forms.SendKeys]::SendWait('^a')
        Start-Sleep -Milliseconds 300
        Confirm-Footer
    } else { $point=$targetRow.Point }
    [SssAutoDrop]::LibraryClick($processId,$point,$true)
    $opened=$true
    Start-Sleep -Milliseconds 400
    # Read a bounded region around the click, allowing upward/left opening.
    $left=[Math]::Max($bounds.Left,$point.X-10*$height)
    $top=[Math]::Max($bounds.Top,$point.Y-12*$height)
    $right=[Math]::Min($bounds.Right,$point.X+12*$height)
    $bottom=[Math]::Min($bounds.Bottom,$point.Y+12*$height)
    $menu=[Drawing.Rectangle]::FromLTRB($left,$top,$right,$bottom)
    function Get-FolderCommand {
        $labels=@(Read-RegionLabels $processId $menu)
        if ($track.kind -eq 'tracks') {
            $from=@($labels | Where-Object {$_.Raw -ieq 'Remove from Playlist'})
            $collection=@($labels | Where-Object {$_.Raw -ieq 'Remove from Collection'})
            if ($from.Count -ne 1 -or $collection.Count -ne 1 -or $collection[0].Y -le $from[0].Y -or [Math]::Abs($collection[0].X-$from[0].X) -gt $collection[0].Y-$from[0].Y) { throw 'Track group menu not verified.' }
            return $collection[0].Point
        }
        $hits=@($labels | Where-Object {$_.Raw -ieq 'Remove'})
        $rename=@($labels | Where-Object {$_.Raw -ieq 'Rename'})
        $export=@($labels | Where-Object {$_.Raw -ieq 'Export'})
        if ($hits.Count -ne 1 -or $rename.Count -ne 1 -or $export.Count -ne 1 -or $rename[0].Y -ge $hits[0].Y -or $export[0].Y -le $hits[0].Y -or @($labels | Where-Object {$_.Raw -ieq 'Remove from Collection' -or $_.Raw -ieq 'Remove from Playlist' -or $_.Raw -ieq 'Remove from Drive'}).Count) { throw 'Empty playlist menu not verified.' }
        return $hits[0].Point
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
    if ($opened -and !$submitted) {
        try { [SssAutoDrop]::CheckLibrary($processId); [Windows.Forms.SendKeys]::SendWait('{ESC}') }
        catch { Write-Warning 'Could not verify menu dismissal.' }
    }
}

$ErrorActionPreference = 'Stop'
$refs = @('System.Windows.Forms','System.Drawing','System','UIAutomationClient','UIAutomationTypes','WindowsBase')
Add-Type -AssemblyName $refs
$assemblies = $refs | ForEach-Object { [Reflection.Assembly]::LoadWithPartialName($_).Location }
Add-Type -Path "$PSScriptRoot\..\src\engine_dj_auto_sync\windows\AutoDrop.cs" -ReferencedAssemblies $assemblies
foreach ($scale in @(1,1.25,2)) {
    foreach ($left in @(-1200,0,350)) {
        $sidebar = [Drawing.Rectangle]::new($left,400,240*$scale,500)
        $filter = [Drawing.Rectangle]::new($sidebar.Right-32*$scale,400-32*$scale,32*$scale,32*$scale)
        $point = [SssAutoDrop]::SearchPoint($sidebar,$filter)
        if ($point.X -le $left -or $point.X -ge $filter.Left -or
            $point.Y -ne 400-16*$scale) { throw 'Click outside search area.' }
    }
}
$rejected = $false
try {
    [SssAutoDrop]::SearchPoint($sidebar,[Drawing.Rectangle]::Empty)
} catch [System.Management.Automation.MethodInvocationException] { $rejected = $true }
if (!$rejected) { throw 'Missing filter accepted.' }

. "$PSScriptRoot\..\src\engine_dj_auto_sync\windows\CollectionSearch.ps1"
Assert-OneTrack @([pscustomobject]@{Raw='Collection (1 Track - 5m1s)'})
foreach ($label in @('Collection (11 Tracks - 5m1s)','Other (1 Track - 5m1s)','Collection (0 Tracks)')) {
    $rejected = $false
    try { Assert-OneTrack @([pscustomobject]@{Raw=$label}) } catch { $rejected = $true }
    if (!$rejected) { throw "Accepted incorrect count $label" }
}
$remove = [pscustomobject]@{Raw='Remove from Collection'; X=50; Y=90; Point=[Drawing.Point]::new(110,90)}
$stems = [pscustomobject]@{Raw='Remove stems from Collection'; X=51; Y=120}
if (!(Get-RemovalPoint @($remove,$stems)).Equals($remove.Point)) { throw 'Wrong menu command.' }
foreach ($labels in @(@($stems),@($remove,$remove,$stems),@($remove))) {
    $rejected = $false
    try { Get-RemovalPoint $labels } catch { $rejected = $true }
    if (!$rejected) { throw 'Ambiguous or incomplete menu accepted.' }
}

$sidebar = [Drawing.Rectangle]::new(50,400,280,500)
$label = [pscustomobject]@{Name='> Collection +';Y=460;Point=[Drawing.Point]::new(120,460)}
if (!(Find-CollectionLabel @($label) $sidebar 40).Equals($label.Point)) { throw 'Collection with icons missed.' }
$label.Name = 'My Collection'
if (Find-CollectionLabel @($label) $sidebar 40) { throw 'Playlist mistaken for Collection.' }
$label.Name = 'Collection'
$label.Y = 700
if (Find-CollectionLabel @($label) $sidebar 40) { throw 'Nested playlist accepted.' }
if (Test-CollectionFooter @([pscustomobject]@{Raw='NAS Music (11944 Tracks)'})) { throw 'Playlist footer accepted.' }
if (!(Test-CollectionFooter @([pscustomobject]@{Raw='Collection (15,699 Tracks)'}))) { throw 'Collection footer rejected.' }

foreach ($origin in @([Drawing.Point]::new(-1920,0),[Drawing.Point]::new(0,-1440),[Drawing.Point]::new(3840,300))) {
    $work = [Drawing.Rectangle]::new($origin,[Drawing.Size]::new(1920,1040))
    $size = [Drawing.Size]::new(460,160)
    foreach ($dx in @(150,1700)) {
        $target = [Drawing.Point]::new($origin.X+$dx,$origin.Y+80)
        $location = [SssAutoDrop]::SourcePosition($work,$target,$size)
        $form = [Drawing.Rectangle]::new($location,$size)
        if (!$work.Contains($form) -or $form.Contains($target)) { throw 'Import window misplaced.' }
    }
}

$playlistCommand = [pscustomobject]@{Raw='Remove from Playlist'; X=50; Y=60; Point=[Drawing.Point]::new(110,60)}
if (!(Get-MoveRemovalPoint @($playlistCommand,$remove,$stems)).Equals($remove.Point)) { throw 'Move must remove from Collection.' }
Assert-PlaylistFooter @([pscustomobject]@{Raw='Techno (1 Track - 4m5s)'}) 'Techno' -Single
$rejected = $false
try { Get-MoveRemovalPoint @($remove,$stems) } catch { $rejected = $true }
if (!$rejected) { throw 'Unverified playlist menu accepted for move.' }
foreach ($label in @('Techno (11 Tracks)','House (1 Track - 4m5s)','Collection (1 Track - 4m5s)')) {
    $rejected = $false
    try { Assert-PlaylistFooter @([pscustomobject]@{Raw=$label}) 'Techno' -Single } catch { $rejected = $true }
    if (!$rejected) { throw "Accepted incorrect playlist $label" }
}

$rejected = $false
try { Get-MoveRemovalPoint @($playlistCommand,$stems) } catch { $rejected = $true }
if (!$rejected) { throw 'Playlist-only command accepted for move.' }

# A popup may open inside a widened sidebar or flip near a monitor edge.
foreach ($scale in @(1,2)) {
    foreach ($flip in @($false,$true)) {
        $region=[Drawing.Rectangle]::new(-200,100,620*$scale,420*$scale)
        $before=[Drawing.Bitmap]::new($region.Width,$region.Height)
        $after=[Drawing.Bitmap]::new($region.Width,$region.Height)
        try {
            $g=[Drawing.Graphics]::FromImage($before)
            try { $g.Clear([Drawing.Color]::FromArgb(21,21,21)) } finally { $g.Dispose() }
            $g=[Drawing.Graphics]::FromImage($after)
            try {
                $g.DrawImageUnscaled($before,0,0)
                $g.FillRectangle([Drawing.Brushes]::DarkSlateBlue,0,160*$scale,$region.Width,28*$scale)
                $panel=[Drawing.Rectangle]::new(280*$scale,170*$scale,98*$scale,130*$scale)
                $brush=[Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(68,68,68))
                try {
                    $g.FillRectangle($brush,$panel)
                    $g.FillRectangle($brush,10*$scale,15*$scale,115*$scale,110*$scale)
                } finally { $brush.Dispose() }
                foreach ($y in @(182,208,234,260,286)) {
                    $g.FillRectangle([Drawing.Brushes]::White,290*$scale,$y*$scale,65*$scale,5*$scale)
                }
            } finally { $g.Dispose() }
            if ($flip) { $anchor=[Drawing.Point]::new($region.X+$panel.Right,$region.Y+$panel.Bottom) }
            else { $anchor=[Drawing.Point]::new($region.X+$panel.Left,$region.Y+$panel.Top) }
            $hit=[SssAutoDrop]::PlaylistPopupBounds($before,$after,$region,$anchor)
            $expected=[Drawing.Rectangle]::new($region.X+$panel.X,$region.Y+$panel.Y,$panel.Width,$panel.Height)
            if (!$hit.Contains($expected) -or $hit.Width -gt $expected.Width+8 -or $hit.Height -gt $expected.Height+8) { throw "Popup not isolated: $hit" }
            if (!([SssAutoDrop]::PlaylistPopupBounds($after,$after,$region,$anchor)).IsEmpty) { throw 'Unchanged image accepted as popup.' }
        } finally { $before.Dispose(); $after.Dispose() }
    }
}
Write-Host 'PASS: Isolate playlist popup from widened sidebar at both scales and opening directions.'

. "$PSScriptRoot\..\src\engine_dj_auto_sync\windows\RenameEditor.ps1"
# Exercise the exact workflow used by the native script without assuming any
# accessibility editor implementation or requiring an Engine DJ installation.
foreach ($scenario in @('success','wrong-original','wrong-replacement','changed-before-commit','cancelled')) {
    $script:renameEvents=@()
    $script:renameText='Mix; Live (2026)'
    $script:renameReads=0
    $failed=$false
    try {
        Invoke-VerifiedRenameEditor -Old 'Mix; Live (2026)' -New 'Mix, Live (2026)' `
            -Check { $script:renameEvents += 'check' } `
            -Read { param($text)
                $script:renameReads++
                $script:renameEvents += "read:$text"
                if ($scenario -eq 'wrong-original' -and $script:renameReads -eq 1) { return $false }
                if ($scenario -eq 'wrong-replacement' -and $script:renameReads -eq 2) { return $false }
                if ($scenario -eq 'changed-before-commit' -and $script:renameReads -eq 3) { return $false }
                return ($script:renameText -ceq $text)
            } `
            -Replace { param($text) $script:renameText=$text; $script:renameEvents += 'replace' } `
            -Verify { $script:renameEvents += 'verify'; if ($scenario -eq 'cancelled') { throw 'cancelled' } } `
            -Commit { $script:renameEvents += 'commit' }
    } catch { $failed=$true }
    if ($scenario -eq 'success') {
        $expected='check|read:Mix; Live (2026)|check|replace|check|read:Mix, Live (2026)|verify|check|read:Mix, Live (2026)|check|commit'
        if ($failed -or ($script:renameEvents -join '|') -cne $expected) { throw 'Verified rename order incorrect.' }
    } else {
        if (!$failed -or $script:renameEvents -contains 'commit') { throw "Unsafe rename accepted: $scenario" }
        if ($scenario -eq 'wrong-original' -and $script:renameEvents -contains 'replace') { throw 'Wrong editor was modified.' }
    }
    Write-Host "PASS: Native custom rename editor - $scenario"
}

$before=[Drawing.Bitmap]::new(300,400)
$after=[Drawing.Bitmap]::new(300,400)
try {
    $g=[Drawing.Graphics]::FromImage($before)
    try { $g.Clear([Drawing.Color]::FromArgb(20,20,20)); $g.FillRectangle([Drawing.Brushes]::White,30,40,120,12) } finally { $g.Dispose() }
    $g=[Drawing.Graphics]::FromImage($after)
    try { $g.DrawImageUnscaled($before,0,0) } finally { $g.Dispose() }
    if (![SssAutoDrop]::SameNavigationFrame($before,$after)) { throw 'Identical viewport rejected.' }
    $g=[Drawing.Graphics]::FromImage($after)
    try { $g.Clear([Drawing.Color]::FromArgb(20,20,20)); $g.FillRectangle([Drawing.Brushes]::White,30,70,120,12) } finally { $g.Dispose() }
    if ([SssAutoDrop]::SameNavigationFrame($before,$after)) { throw 'Moved viewport accepted.' }
} finally { $before.Dispose(); $after.Dispose() }
Write-Host 'PASS: Native viewport verification distinguishes physical movement from an unchanged frame.'

# An adaptive layout change must move the first track click into the new table.
$client=[Drawing.Rectangle]::new(-1200,0,1600,1160)
foreach ($width in @(220,680,850)) {
    $sidebar=[Drawing.Rectangle]::new(-1150,400,$width,580)
    $point=[SssAutoDrop]::FirstTrackPoint($client,$sidebar,34)
    if ($point.X -le $sidebar.Right -or !$client.Contains($point) -or $point.Y -ne 417) {
        throw 'Track row point not recalculated after sidebar resize.'
    }
}
Write-Host 'PASS: track table coordinates follow resized sidebar.'

# Folder removal uses the same visual popup localization as Rename. A broad
# OCR pass can miss a label even though a smaller crop and another scale work.
. "$PSScriptRoot\..\src\engine_dj_auto_sync\windows\FolderMenu.ps1"
$menu=[Drawing.Rectangle]::new(0,0,800,600)
$popup=[Drawing.Rectangle]::new(200,100,250,260)
$from=[pscustomobject]@{Raw='Remove from Playlist'; X=215; Y=220; Point=[Drawing.Point]::new(275,220)}
$collection=[pscustomobject]@{Raw='Remove from Collection'; X=215; Y=244; Point=[Drawing.Point]::new(285,244)}
$rename=[pscustomobject]@{Raw='Rename'; X=215; Y=160; Point=[Drawing.Point]::new(235,160)}
$delete=[pscustomobject]@{Raw='Remove'; X=215; Y=184; Point=[Drawing.Point]::new(235,184)}
$export=[pscustomobject]@{Raw='Export'; X=215; Y=208; Point=[Drawing.Point]::new(235,208)}
if (!(Get-FolderMenuPoint @($from,$collection) 'tracks').Equals($collection.Point)) { throw 'Wrong group command.' }
if (!(Get-FolderMenuPoint @($rename,$delete,$export) 'playlist').Equals($delete.Point)) { throw 'Wrong empty playlist command.' }
$script:folderReads=@()
$hit=Find-FolderMenuPoint 'tracks' $menu $popup {
    param($region,$scale)
    $script:folderReads += "$($region.Width):$scale"
    if ($region.Equals($popup) -and $scale -eq 2) { return @($from,$collection) }
    return @($from)
}
if (!$hit.Equals($collection.Point) -or ($script:folderReads -join '|') -ne '250:3|250:2') { throw 'Popup OCR scale recovery failed.' }
$hit=Find-FolderMenuPoint 'playlist' $menu ([Drawing.Rectangle]::Empty) {
    param($region,$scale)
    if ($scale -eq 1) { return @($rename,$delete,$export) }
    return @($rename,$delete)
}
if (!$hit.Equals($delete.Point)) { throw 'Broad-region scale fallback failed.' }
foreach ($bad in @(@($from),@($collection),@($from,$collection,$collection),@($rename,$delete,$export))) {
    $rejected=$false
    try { Get-FolderMenuPoint $bad 'tracks' } catch { $rejected=$true }
    if (!$rejected) { throw 'Unsafe track command accepted.' }
}
$rejected=$false
try { Get-FolderMenuPoint @($rename,$delete,$export,$collection) 'playlist' } catch { $rejected=$true }
if (!$rejected) { throw 'Track menu accepted for empty playlist removal.' }
$rejected=$false
try {
    Find-FolderMenuPoint 'tracks' $menu $popup {
        param($region,$scale)
        if ($scale -eq 3) { return @($from) }
        return @($collection)
    }
} catch { $rejected=$_.Exception.Message -like '*labels=*' }
if (!$rejected) { throw 'Incomplete observations combined or diagnostics missing.' }
Write-Host 'PASS: Folder popup commands, independent OCR scale recovery, and failure diagnostics.'

# The actual narrow and wide Engine DJ dividers remain recognizable even when
# a custom Qt cursor does not have the Windows IDC_SIZEWE handle.
foreach ($name in @('divider-windows-narrow.png','divider-windows-wide.png')) {
    $bitmap=[Drawing.Bitmap]::new((Join-Path $PSScriptRoot "fixtures\navigation\$name"))
    try {
        $columns=@([SssAutoDrop]::SidebarDividerColumns($bitmap,25))
        if ($columns.Count -lt 1 -or $columns[0] -ne 24) { throw "Actual splitter not localized at measured inside edge: $name / $columns" }
    } finally { $bitmap.Dispose() }
}
$bitmap=[Drawing.Bitmap]::new(19,200)
try {
    $g=[Drawing.Graphics]::FromImage($bitmap)
    try { $g.Clear([Drawing.Color]::FromArgb(20,20,20)) } finally { $g.Dispose() }
    if (@([SssAutoDrop]::SidebarDividerColumns($bitmap,9)).Count -ne 0) { throw 'Flat pane accepted as visual divider.' }
    $g=[Drawing.Graphics]::FromImage($bitmap)
    try {
        $brush=[Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(12,12,12))
        try { $g.FillRectangle($brush,6,0,1,200); $g.FillRectangle($brush,11,0,1,200) } finally { $brush.Dispose() }
    } finally { $g.Dispose() }
    if (@([SssAutoDrop]::SidebarDividerColumns($bitmap,9)).Count -ne 0) { throw 'Ambiguous visual divider accepted.' }
} finally { $bitmap.Dispose() }
$before=[Drawing.Rectangle]::new(-1150,400,220,590)
if (![SssAutoDrop]::SidebarWidthIncreased($before,[Drawing.Rectangle]::new(-1150,400,244,590))) { throw 'Measured probe growth not accepted.' }
if ([SssAutoDrop]::SidebarWidthIncreased($before,$before)) { throw 'Unchanged splitter accepted.' }
if ([SssAutoDrop]::SidebarWidthIncreased($before,[Drawing.Rectangle]::new(-1174,400,244,590))) { throw 'Shift of whole left pane accepted as splitter growth.' }
Write-Host 'PASS: Actual visual divider at one-pixel inside edge, ambiguous dividers rejected, real width growth required.'

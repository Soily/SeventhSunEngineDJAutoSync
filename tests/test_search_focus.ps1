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

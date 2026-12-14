# Qt fallback. Text recognition is restricted to navigation, the footer and context commands.
function Assert-OneTrack($labels) {
    $counts = @($labels | Where-Object { $_.Raw -match '^Collection\s*\(' })
    if ($counts.Count -ne 1 -or $counts[0].Raw -notmatch '^Collection\s*\(\s*1\s+Track\s*[-\u2013]') {
        throw 'Expected a single Collection result.'
    }
}

function Get-RemovalPoint($labels) {
    $commands = @($labels | Where-Object { $_.Raw -ieq 'Remove from Collection' })
    if ($commands.Count -ne 1) { throw 'No unique collection command.' }
    $below = @($labels | Where-Object { $_.Raw -ieq 'Remove stems from Collection' -and
        $_.Y -gt $commands[0].Y -and [Math]::Abs($_.X - $commands[0].X) -lt ($_.Y - $commands[0].Y) })
    if ($below.Count -ne 1) { throw 'Collection menu context unverified.' }
    return $commands[0].Point
}

function Find-CollectionLabel($labels,$sidebar,[int]$height) {
    $hits = @($labels | Where-Object {
        $_.Y -ge $sidebar.Top -and $_.Y -lt $sidebar.Top + 3*$height -and
        ($_.Name -replace '[^\p{L}\p{N}]','') -ieq 'Collection'
    })
    if ($hits.Count -gt 1) { throw 'Ambiguous Collection labels.' }
    if ($hits.Count -eq 1) { return $hits[0].Point }
}

function Test-CollectionFooter($labels) {
    return @($labels | Where-Object { $_.Raw -match '^Collection\s*\(\s*\d' }).Count -eq 1
}

function Open-CollectionView([int]$enginePid,$sidebar,$footer,[int]$height) {
    if (Test-CollectionFooter @(Read-RegionLabels $enginePid $footer)) { return }
    # Exclude the disclosure arrow and settings buttons on the second pass.
    $strip = [Drawing.Rectangle]::new(
        [int]($sidebar.Left + $height/2), $sidebar.Top,
        [int]($sidebar.Width - 2*$height), [int][Math]::Min($sidebar.Height,3*$height))
    $scrollPoint = [Drawing.Point]::new(
        [int]($sidebar.Left+$sidebar.Width/2),[int]($sidebar.Top+$sidebar.Height/2))
    $previous = $null
    for ($page=0; $page -lt 12; $page++) {
        $rows = @(Read-RegionLabels $enginePid $sidebar)
        $point = Find-CollectionLabel $rows $sidebar $height
        if (!$point -and $strip.Width -gt $height) {
            foreach ($scale in @(3,2,1)) {
                $labels = @(Read-RegionLabels $enginePid $strip -PreferredScale $scale)
                $point = Find-CollectionLabel $labels $sidebar $height
                if ($point) { break }
            }
        }
        if ($point) {
            [SssAutoDrop]::LibraryClick($enginePid,$point,$false)
            foreach ($scale in @(3,2,1)) {
                Start-Sleep -Milliseconds 350
                if (Test-CollectionFooter @(Read-RegionLabels $enginePid $footer -PreferredScale $scale)) { return }
            }
            throw 'Collection label clicked but view change was not confirmed.'
        }
        if ($null -ne $previous -and (Same-TreeView $previous $rows)) { break }
        $previous = $rows
        [SssAutoDrop]::ScrollTree($enginePid,$scrollPoint,1200)
    }
    throw "Collection label unavailable after scrolling up (visible rows: $($rows.Count))."
}

function Assert-PlaylistFooter($labels, [string]$name, [switch]$Single) {
    $caption = '^' + [regex]::Escape($name) + '\s*\(\s*'
    $caption += if ($Single) { '1\s+Track\s*[-\u2013]' } else { '\d' }
    if (!$name -or $name -ieq 'Collection' -or
        @($labels | Where-Object { $_.Raw -match $caption }).Count -ne 1) {
        throw 'Playlist or result count unverified.'
    }
}

function Get-MoveRemovalPoint($labels) {
    $hits = @($labels | Where-Object { $_.Raw -ieq 'Remove from Playlist' })
    $other = @($labels | Where-Object { $_.Raw -ieq 'Remove from Collection' })
    if ($hits.Count -ne 1 -or $other.Count -ne 1 -or $other[0].Y -le $hits[0].Y -or
        [Math]::Abs($other[0].X-$hits[0].X) -ge ($other[0].Y-$hits[0].Y)) {
        throw 'Original playlist context menu unavailable or ambiguous.'
    }
    return Get-RemovalPoint $labels
}

function Invoke-CollectionSearch([switch]$PlaylistMove) {
    $sidebar = [SssAutoDrop]::PlaylistRegion($processId)
    $hwnd = $engine[0].MainWindowHandle
    $bounds = [SssAutoDrop]::ClientArea($hwnd)
    $monitor = [Windows.Forms.Screen]::FromHandle($hwnd)
    if (!$monitor.Bounds.Contains($bounds) -or !$bounds.Contains($sidebar)) {
        throw 'Keep the Engine DJ client area visible on one monitor.'
    }
    $height = [int]$box.Height
    $footer = [Drawing.Rectangle]::new([int]($bounds.Left+$bounds.Width/4),
        [int]($bounds.Bottom-2*$height),[int]($bounds.Width/2),2*$height)
    $opened = $false
    $typed = $false
    $clicked = $false
    try {
        [SssAutoDrop]::CheckLibrary($processId)
        if ($PlaylistMove) {
            $script:OcrNavigation = @($track.navigation)
            $playlistName = $script:OcrNavigation[-1].name
            $selected = Find-ModelHierarchyTarget $processId $script:OcrNavigation $track.limit
            [SssAutoDrop]::LibraryClick($processId,$selected.Point,$false)
            Start-Sleep -Milliseconds 600
            Assert-PlaylistFooter @(Read-RegionLabels $processId $footer) $playlistName
        } else {
            Open-CollectionView $processId $sidebar $footer $height
        }
        # Navigation may have widened the sidebar; use the live geometry.
        $sidebar=[SssAutoDrop]::PlaylistRegion($processId)
        $rowPoint=[SssAutoDrop]::FirstTrackPoint($bounds,$sidebar,$height)
        $menu = [Drawing.Rectangle]::new($rowPoint.X,$rowPoint.Y,
            [int][Math]::Min(10*$height,$bounds.Right-$rowPoint.X),
            [int][Math]::Min(8*$height,$bounds.Bottom-$rowPoint.Y))
        [void][SssAutoDrop]::FocusLibrarySearch($processId)
        Start-Sleep -Milliseconds 200
        [SssAutoDrop]::CheckLibrary($processId)
        $escaped = [regex]::Replace($track.title,'[+^%~(){}\[\]]','{$0}')
        [Windows.Forms.SendKeys]::SendWait('^a')
        [SssAutoDrop]::CheckLibrary($processId)
        $typed = $true
        [Windows.Forms.SendKeys]::SendWait($escaped)
        Start-Sleep -Milliseconds 300
        [SssAutoDrop]::CheckLibrary($processId)
        [Windows.Forms.SendKeys]::SendWait('^a')
        if (![SssAutoDrop]::SearchTextMatches($processId,$track.title)) {
            throw 'Cannot confirm search input.'
        }
        Start-Sleep -Milliseconds 700
        $labels = @(Read-RegionLabels $processId $footer)
        if ($PlaylistMove) { Assert-PlaylistFooter $labels $playlistName -Single }
        else { Assert-OneTrack $labels }
        if (!([SssAutoDrop]::ClientArea($hwnd)).Equals($bounds)) { throw 'Engine DJ moved during search.' }
        [SssAutoDrop]::LibraryClick($processId,$rowPoint,$false)
        Start-Sleep -Milliseconds 250
        [SssAutoDrop]::LibraryClick($processId,$rowPoint,$true)
        $opened = $true
        Start-Sleep -Milliseconds 400
        $labels = @(Read-RegionLabels $processId $menu)
        $command = if ($PlaylistMove) { Get-MoveRemovalPoint $labels } else { Get-RemovalPoint $labels }
        $labels = @(Read-RegionLabels $processId $footer)
        if ($PlaylistMove) { Assert-PlaylistFooter $labels $playlistName -Single }
        else { Assert-OneTrack $labels }
        $labels = @(Read-RegionLabels $processId $menu)
        if ($track.replacement) {
            Confirm-MoveCleanup 'menu'
            if ($PlaylistMove) { Assert-PlaylistFooter @(Read-RegionLabels $processId $footer) $playlistName -Single }
            else { Assert-OneTrack @(Read-RegionLabels $processId $footer) }
            $labels = @(Read-RegionLabels $processId $menu)
        }
        $again = if ($PlaylistMove) { Get-MoveRemovalPoint $labels } else { Get-RemovalPoint $labels }
        if (!$command.Equals($again) -or !([SssAutoDrop]::ClientArea($hwnd)).Equals($bounds)) {
            throw 'Menu or window changed.'
        }
        if ($Probe) {
            Write-Output 'Search text, single Collection result and menu verified. No removal.'
            return
        }
        Confirm-SourceMissing
        if ($PlaylistMove) {
            $destination = Get-Item -LiteralPath $track.move_to -ErrorAction Stop
            if ($destination.PSIsContainer -or $destination.Length -ne $track.move_size) {
                throw 'Move destination changed.'
            }
        }
        $clicked = $true
        [SssAutoDrop]::LibraryClick($processId,$command,$false)
        $opened = $false
        Start-Sleep -Milliseconds 600
    } catch {
        if ($clicked) { Write-Output 'Review collection after click.'; exit 2 }
        throw
    } finally {
        try {
            [SssAutoDrop]::CheckLibrary($processId)
            if ($opened) { [Windows.Forms.SendKeys]::SendWait('{ESC}'); Start-Sleep -Milliseconds 200 }
            if ($typed -and $window.Current.IsEnabled) {
                [void][SssAutoDrop]::FocusLibrarySearch($processId)
                Start-Sleep -Milliseconds 150
                [SssAutoDrop]::CheckLibrary($processId)
                [Windows.Forms.SendKeys]::SendWait('^a')
                if ([SssAutoDrop]::SearchTextMatches($processId,$track.title)) {
                    [SssAutoDrop]::CheckLibrary($processId)
                    [Windows.Forms.SendKeys]::SendWait('{BACKSPACE}')
                } else { Write-Warning 'Search changed. Left untouched.' }
            }
        } catch { Write-Warning 'Check search field and any open dialog.' }
    }
}

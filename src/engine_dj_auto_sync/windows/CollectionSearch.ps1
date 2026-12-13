# Qt fallback. Text recognition is restricted to the footer and context commands.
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

function Invoke-CollectionSearch {
    $sidebar = [SssAutoDrop]::PlaylistRegion($processId)
    $bounds = $window.Current.BoundingRectangle
    $height = [int]$box.Height
    $rowPoint = [Drawing.Point]::new(
        [int]($sidebar.Right + ($bounds.Right-$sidebar.Right)/4),
        [int]($sidebar.Top + $height/2))
    $footer = [Drawing.Rectangle]::new([int]($bounds.Left+$bounds.Width/4),
        [int]($bounds.Bottom-2*$height),[int]($bounds.Width/2),2*$height)
    $menu = [Drawing.Rectangle]::new($rowPoint.X,$rowPoint.Y,
        [int][Math]::Min(10*$height,$bounds.Right-$rowPoint.X),
        [int][Math]::Min(8*$height,$bounds.Bottom-$rowPoint.Y))
    $opened = $false
    $typed = $false
    $clicked = $false
    try {
        [SssAutoDrop]::CheckLibrary($processId)
        $footerLabels = @(Read-RegionLabels $processId $footer)
        if (!($footerLabels | Where-Object { $_.Raw -match '^Collection\s*\(' })) {
            $top = [Drawing.Rectangle]::new($sidebar.Left,$sidebar.Top,$sidebar.Width,
                [int][Math]::Min($sidebar.Height,3*$height))
            $collection = @(Read-RegionLabels $processId $top | Where-Object { $_.Name -ieq 'Collection' })
            if ($collection.Count -ne 1) { throw 'Open Collection in Engine DJ.' }
            [SssAutoDrop]::LibraryClick($processId,$collection[0].Point,$false)
            Start-Sleep -Milliseconds 400
        }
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
        if (![SssAutoDrop]::CopyMatches($processId,$track.title,$true)) {
            throw 'Cannot confirm search input.'
        }
        Start-Sleep -Milliseconds 700
        Assert-OneTrack @(Read-RegionLabels $processId $footer)
        [SssAutoDrop]::LibraryClick($processId,$rowPoint,$false)
        Start-Sleep -Milliseconds 250
        if (![SssAutoDrop]::CopyMatches($processId,$track.path,$false)) {
            throw 'Engine DJ did not copy exactly the expected file path. Selection unverified.'
        }
        [SssAutoDrop]::LibraryClick($processId,$rowPoint,$true)
        $opened = $true
        Start-Sleep -Milliseconds 400
        $command = Get-RemovalPoint @(Read-RegionLabels $processId $menu)
        Assert-OneTrack @(Read-RegionLabels $processId $footer)
        $again = Get-RemovalPoint @(Read-RegionLabels $processId $menu)
        if (!$command.Equals($again) -or !$window.Current.BoundingRectangle.Equals($bounds)) {
            throw 'Menu or window changed.'
        }
        if ($Probe) {
            Write-Output 'Single Collection result, selected path and menu verified. No removal.'
            return
        }
        Confirm-SourceMissing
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
                if ([SssAutoDrop]::CopyMatches($processId,$track.title,$true)) {
                    [SssAutoDrop]::CheckLibrary($processId)
                    [Windows.Forms.SendKeys]::SendWait('{BACKSPACE}')
                } else { Write-Warning 'Search changed. Left untouched.' }
            }
        } catch { Write-Warning 'Check search field and any open dialog.' }
    }
}

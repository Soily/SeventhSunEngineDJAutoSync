# Dot-source from Windows PowerShell 5.1 in the interactive desktop.
$script:NavigationBridgePath=Join-Path (Split-Path -Parent $PSScriptRoot) 'windows_navigation.py'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStreamWithContentType,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$script:asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Await-Ocr($operation, [type]$type) {
    $task = $script:asTask.MakeGenericMethod($type).Invoke($null,@($operation))
    if (-not $task.Wait(15000)) { throw 'Windows OCR operation timed out.' }
    return $task.Result
}
# Only canonicalize a navigation label proven unique in the fresh database snapshot.
# Keep Raw and the on-screen position intact for subsequent viewport checks.
function Resolve-OcrSpacing($rows, $navigation) {
    foreach ($node in $navigation) {
        if (!$node.space_unique -or !$node.unique) { continue }
        $key = $node.name -replace '\s',''
        if (!$key) { continue }
        $hits = @($rows | Where-Object {
            [string]::Equals(($_.Name -replace '\s',''), $key, [StringComparison]::OrdinalIgnoreCase)
        })
        if ($hits.Count -gt 1) { throw "Ambiguous visible playlist: $($node.name)" }
        if ($hits.Count -eq 1) { $hits[0].Name = $node.name }
    }
}

function Confirm-NavigationMode {
    $expectedMode=if ($script:NavigationProbe) { 'paused' } else { 'automatic' }
    if ($script:NavigationModeFile -and
        (Get-Content -LiteralPath $script:NavigationModeFile -Raw | ConvertFrom-Json).mode -ne $expectedMode) {
        throw 'Mode changed during playlist navigation.'
    }
}
function Read-OcrRows([int]$enginePid) {
    Confirm-NavigationMode
    $region = [SssAutoDrop]::PlaylistRegion($enginePid)
    Read-RegionLabels $enginePid $region -Playlist -PreferredScale $script:PlaylistScale
}
function Read-RegionLabels([int]$enginePid,[Drawing.Rectangle]$region,[switch]$Playlist,[int]$PreferredScale=0) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if ($null -eq $engine) { throw 'No Windows OCR language available.' }
    $scale = [Math]::Min(3, [Math]::Floor([Windows.Media.Ocr.OcrEngine]::MaxImageDimension / [Math]::Max($region.Width,$region.Height)))
    if ($PreferredScale -gt 0) { $scale = [Math]::Min([int]$scale,$PreferredScale) }
    if ($scale -lt 1) { throw 'Playlist region exceeds OCR limits.' }
    $raw = [Drawing.Bitmap]::new($region.Width,$region.Height)
    $large = [Drawing.Bitmap]::new([int]($region.Width*$scale),[int]($region.Height*$scale))
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ('sss-ocr-' + [guid]::NewGuid().ToString() + '.png')
    $stream = $null; $bitmap = $null
    try {
        $g = [Drawing.Graphics]::FromImage($raw)
        try { $g.CopyFromScreen($region.Location,[Drawing.Point]::Empty,$region.Size) } finally { $g.Dispose() }
        $g = [Drawing.Graphics]::FromImage($large)
        try { $g.DrawImage($raw,0,0,$large.Width,$large.Height) } finally { $g.Dispose() }
        $large.Save($tmp,[Drawing.Imaging.ImageFormat]::Png)
        $file = Await-Ocr ([Windows.Storage.StorageFile]::GetFileFromPathAsync($tmp)) ([Windows.Storage.StorageFile])
        $stream = Await-Ocr ($file.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
        $decoder = Await-Ocr ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await-Ocr ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $ocr = Await-Ocr ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $rows = @()
        $lines = @()
        foreach ($line in $ocr.Lines) {
            $lines += $line.Text
            $words = @($line.Words)
            if ($words.Count -eq 0) { continue }
            $name = ($line.Text.Trim() -replace '\s+',' ')
            $disclosure = $null
            if ($Playlist -and $words.Count -gt 1 -and $words[0].Text -in @('>','›','▸')) {
                $arrow = $words[0].BoundingRect
                $disclosure = [Drawing.Point]::new(
                    [int]($region.X+($arrow.X+$arrow.Width/2)/$scale),
                    [int]($region.Y+($arrow.Y+$arrow.Height/2)/$scale))
            }
            # OCR sometimes recognizes the disclosure arrow as a separate token.
            if ($words.Count -gt 1 -and $words[0].Text -in @('>','<','›','⌄','∨','▸','▾')) {
                $name = ($words[1..($words.Count-1)] | ForEach-Object {$_.Text}) -join ' '
                $words = @($words[1..($words.Count-1)])
            }
            if ($Playlist) { $name = $name -replace '^[>›⌄∨▸▾]\s*','' }
            $left = ($words | ForEach-Object {$_.BoundingRect.X} | Measure-Object -Minimum).Minimum
            $right = ($words | ForEach-Object {$_.BoundingRect.X+$_.BoundingRect.Width} | Measure-Object -Maximum).Maximum
            $top = ($words | ForEach-Object {$_.BoundingRect.Y} | Measure-Object -Minimum).Minimum
            $bottom = ($words | ForEach-Object {$_.BoundingRect.Y+$_.BoundingRect.Height} | Measure-Object -Maximum).Maximum
            $point = [Drawing.Point]::new([int]($region.X+($left+$right)/(2*$scale)),[int]($region.Y+($top+$bottom)/(2*$scale)))
            if ($region.Contains($point) -and [SssAutoDrop]::OwnsPoint($enginePid,$point)) {
                $rows += [pscustomobject]@{Name=$name; Raw=$line.Text.Trim(); X=[int]($region.X+$left/$scale); Y=$point.Y; Point=$point; Disclosure=$disclosure}
            }
        }
        if (!$Playlist) { return $rows }
        $raw.Save((Join-Path $project 'playlist-ocr.png'),[Drawing.Imaging.ImageFormat]::Png)
        Set-Content (Join-Path $project 'playlist-ocr.txt') -Value ($lines -join [Environment]::NewLine) -Encoding UTF8
        Resolve-OcrSpacing $rows $script:OcrNavigation
        return ($rows | Sort-Object Y)
    } finally {
        if ($bitmap) { $bitmap.Dispose() }; if ($stream) { $stream.Dispose() }
        $raw.Dispose(); $large.Dispose(); Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
    }
}

function Find-OcrTarget([int]$enginePid,[string]$playlist) {
    $matches = @(Read-OcrRows $enginePid | Where-Object { $_.Name -ceq $playlist -or $_.Raw -ceq $playlist })
    if ($matches.Count -ne 1) { throw "OCR expected one exact visible playlist '$playlist'; found $($matches.Count)." }
    return $matches[0].Point
}
function Same-TreeRow($a,$b) {
    return ($a.Name -ceq $b.Name -and [Math]::Abs($a.X-$b.X) -le 3)
}
function Same-TreeView($before,$after) {
    if ($before.Count -ne $after.Count) { return $false }
    for ($i=0; $i -lt $before.Count; $i++) {
        if (-not (Same-TreeRow $before[$i] $after[$i]) -or [Math]::Abs($before[$i].Y-$after[$i].Y) -gt 3) { return $false }
    }
    return $true
}
function Find-ScrollOverlap($before,$after) {
    # Match exact text and indentation with pixel tolerance. Confirm a common
    # vertical translation using at least two unambiguous rows. Resume at the
    # latest confirmed row and re-read the remaining suffix; never jump a gap.
    $pairs = @()
    foreach ($old in $before) {
        $hits = @($after | Where-Object { Same-TreeRow $old $_ })
        $oldHits = @($before | Where-Object { Same-TreeRow $old $_ })
        if ($hits.Count -eq 1 -and $oldHits.Count -eq 1) {
            $dy = $old.Y-$hits[0].Y
            if ($dy -gt 3) { $pairs += [pscustomobject]@{Old=$old; New=$hits[0]; Delta=$dy} }
        }
    }
    $best = @()
    foreach ($pair in $pairs) {
        $cluster = @($pairs | Where-Object { [Math]::Abs($_.Delta-$pair.Delta) -le 3 })
        if ($cluster.Count -gt $best.Count) { $best = $cluster }
    }
    if ($best.Count -lt 2) { return $null }
    # Competing translations or inversions are not a proven continuous view.
    if (@($pairs | Where-Object { [Math]::Abs($_.Delta-$best[0].Delta) -gt 6 }).Count -gt 0) { return $null }
    $ordered = @($best | Sort-Object {$_.Old.Y})
    for ($i=1; $i -lt $ordered.Count; $i++) {
        if ($ordered[$i].New.Y -le $ordered[$i-1].New.Y) { return $null }
    }
    return [pscustomobject]@{First=$ordered[0].New; Last=$ordered[-1].New; Delta=$best[0].Delta}
}
function Scroll-Tree([int]$enginePid,$rows,[int]$delta) {
    Confirm-NavigationMode
    if (@($rows).Count -eq 0) { throw 'No readable playlist rows for scrolling.' }
    [SssAutoDrop]::ScrollTree($enginePid,$rows[[int][Math]::Floor($rows.Count/2)].Point,$delta)
    return @(Read-OcrRows $enginePid)
}
# Learn the real wheel displacement (including Qt/Windows scroll settings).
# Aim for a page with several overlapping rows, not an arbitrary number of lines.
function Get-PageNotches($rows,$overlap,[int]$used,[int]$maximum=4) {
    if ($null -eq $overlap -or $rows.Count -lt 6 -or $overlap.Delta -le 3) { return 1 }
    $span = $rows[-1].Y-$rows[0].Y
    $pitch = $span/[double]($rows.Count-1)
    $distance = $span-[Math]::Max(4*$pitch,$span*0.25)
    return [int][Math]::Max(1,[Math]::Min($maximum,[Math]::Floor($distance*$used/$overlap.Delta)))
}
# A single exact, globally unique database child identifies the same row
# across captures. Other OCR captions need not repeat or agree. Conflicting
# displacement of known children is still not evidence of continuity.
function Find-BranchScrollOverlap($before,$after,$parentNode,[int]$depthX) {
    $pairs = @()
    foreach ($old in $before) {
        if ([Math]::Abs($old.X-$depthX) -gt 3 -or $parentNode.unique_children -cnotcontains $old.Name) { continue }
        $oldHits = @($before | Where-Object { $_.Name -ceq $old.Name })
        $newHits = @($after | Where-Object { $_.Name -ceq $old.Name })
        if ($oldHits.Count -ne 1 -or $newHits.Count -ne 1 -or [Math]::Abs($newHits[0].X-$depthX) -gt 3) { continue }
        $pairs += [pscustomobject]@{Old=$old; New=$newHits[0]; Delta=($old.Y-$newHits[0].Y)}
    }
    if (!$pairs.Count -or @($pairs | Where-Object { $_.Delta -le 3 }).Count) { return $null }
    $ordered = @($pairs | Sort-Object {$_.Old.Y})
    if (@($ordered | Where-Object { [Math]::Abs($_.Delta-$ordered[0].Delta) -gt 6 }).Count) { return $null }
    return [pscustomobject]@{First=$ordered[0].New; Last=$ordered[-1].New; Delta=$ordered[0].Delta}
}
function Get-PageOverlap($before,$after,[int]$direction,$state=$null) {
    if ($direction -gt 0) { $swap=$before; $before=$after; $after=$swap }
    $overlap = Find-ScrollOverlap $before $after
    if ($null -eq $overlap -and $state -and $state.ParentNode) {
        $overlap = Find-BranchScrollOverlap $before $after $state.ParentNode $state.DepthX
    }
    return $overlap
}
function Scroll-TreePage([int]$enginePid,$rows,[int]$direction,$state) {
    $used = [int]$state.Notches
    $next = @(Scroll-Tree $enginePid $rows ($direction*$used))
    if (Same-TreeView $rows $next) {
        # A first capture may still contain the previous frame during a redraw.
        Start-Sleep -Milliseconds 300
        $next = @(Read-OcrRows $enginePid)
        if (Same-TreeView $rows $next) {
            # Retry a single physical wheel step before declaring an endpoint.
            $next = @(Scroll-Tree $enginePid $next $direction)
            if (Same-TreeView $rows $next) {
                Start-Sleep -Milliseconds 300
                $next = @(Read-OcrRows $enginePid)
            }
            $used = 1
        }
    }
    if (Same-TreeView $rows $next) { $state.Notches=1; return $next }
    $overlap = Get-PageOverlap $rows $next $direction $state
    if ($used -gt 1 -and $null -eq $overlap) {
        # OCR overlap loss alone is not evidence of an oversized physical jump.
        # Before reversing, use the same independent branch proof as the caller,
        # or accept a globally unique target already visible on this page.
        Start-Sleep -Milliseconds 250
        $next = @(Read-OcrRows $enginePid)
        $overlap = Get-PageOverlap $rows $next $direction $state
        if ($null -ne $overlap) {
            $state.Notches = Get-PageNotches $rows $overlap $used $state.Maximum
            return $next
        }
        if ($state.TargetName) {
            $hits = @($next | Where-Object { $_.Name -ceq $state.TargetName -or $_.Raw -ceq $state.TargetName })
            if ($hits.Count -gt 1) { throw "Ambiguous visible playlist: $($state.TargetName)" }
            if ($hits.Count -eq 1) { return $next }
        }
        if ($state.ParentNode -and $null -ne $state.ParentX -and $state.Pitch -gt 0) {
            $start = Get-BranchPageStart $next $state.ParentNode $state.ParentX $state.DepthX $state.Pitch
            if ($null -ne $start) {
                Write-Host "Navigation: recovered current branch '$($state.ParentNode.name)' without reversing."
                $state.Notches = 1
                return $next
            }
        }
        if (Same-TreeView $rows $next) { $state.Notches=1; return $next }
        # Recover an unexpectedly large jump in single wheel steps. Do not
        # infer continuity from an unrelated page. Reduce speed for this pass.
        $state.Maximum = 1
        for ($j=0; $j -lt $used; $j++) {
            $next = @(Scroll-Tree $enginePid $next (-$direction))
            if (Same-TreeView $rows $next) {
                $next = @(Scroll-Tree $enginePid $next $direction)
                break
            }
            $overlap = Get-PageOverlap $rows $next $direction $state
            if ($null -ne $overlap) { break }
        }
        # If OCR cannot establish continuity even at single-step speed, the
        # existing branch validator decides whether this target needs it.
        $state.Notches = 1
        return $next
    }
    $state.Notches = Get-PageNotches $rows $overlap $used $state.Maximum
    return $next
}
function Find-UniqueTreeRow([int]$enginePid,[string]$name,[int]$limit,[int[]]$directions=@(120,-120)) {
    $rows = @(Read-OcrRows $enginePid)
    $hit = @($rows | Where-Object {$_.Name -ceq $name -or $_.Raw -ceq $name})
    if ($hit.Count -eq 1) { return $hit[0] }
    if ($hit.Count -gt 1) { throw "Ambiguous visible playlist: $name" }
    # A title proved unique in the database does not require continuous OCR
    # of unrelated sibling labels. Search exact names, not approximate ones.
    foreach ($direction in $directions) {
        $scrollState = @{Notches=1; Maximum=$rows.Count; TargetName=$name}
        for ($i=0; $i -lt $limit; $i++) {
            $previous = $rows
            $rows = @(Scroll-TreePage $enginePid $rows $direction $scrollState)
            $hit = @($rows | Where-Object {$_.Name -ceq $name -or $_.Raw -ceq $name})
            if ($hit.Count -eq 1) { return $hit[0] }
            if ($hit.Count -gt 1) { throw "Ambiguous visible playlist: $name" }
            if (Same-TreeView $previous $rows) { break }
        }
    }
    throw "Playlist not visible in expanded tree: $name"
}
function Find-ChildInView([int]$enginePid,$parent,$childNode) {
    if (!$childNode.unique) { return }
    $original = $script:PlaylistScale
    $scales = @($original) + @(3,2,1 | Where-Object { $_ -ne $original })
    foreach ($factor in $scales) {
        $script:PlaylistScale = $factor
        $matchesInView = @(Read-OcrRows $enginePid | Where-Object {
            $_.Name -ceq $childNode.name -or $_.Raw -ceq $childNode.name
        })
        if ($matchesInView.Count -gt 1) { throw "Ambiguous visible playlist: $($childNode.name)" }
        if ($matchesInView.Count -eq 1 -and $matchesInView[0].X -gt $parent.X+3) {
            return $matchesInView[0]
        }
    }
    $script:PlaylistScale = $original
}

function Find-DirectChild([int]$enginePid,$parent,$parentNode,$childNode,[int]$limit) {
    if (!$childNode.unique) {
        # Check the currently expanded branch before sending any navigation input.
        $visible = Find-ExpandedChild $enginePid $parent $parentNode $childNode $limit -VisibleOnly
        if ($visible) { return $visible }
    }
    # Never toggle a branch if the child is already readable at another scale.
    $visible = Find-ChildInView $enginePid $parent $childNode
    if ($visible) { return $visible }
    Confirm-NavigationMode
    [SssAutoDrop]::ExpandTreeRow($enginePid,$parent.Point)
    Start-Sleep -Milliseconds 350
    $visible = Find-ChildInView $enginePid $parent $childNode
    if ($visible) { return $visible }
    $rows = @(Read-OcrRows $enginePid)
    $same = @($rows | Where-Object { Same-TreeRow $_ $parent })
    $arrowClicked = $false
    if ($same.Count -eq 1 -and $same[0].Disclosure) {
        $below = @($rows | Where-Object { $_.Y -gt $same[0].Y })
        if (!$below.Count -or $below[0].X -le $same[0].X+3) {
            # Click only a freshly located right-facing disclosure arrow.
            Confirm-NavigationMode
            [SssAutoDrop]::LibraryClick($enginePid,$same[0].Disclosure,$false)
            $arrowClicked = $true
            Start-Sleep -Milliseconds 500
            $visible = Find-ChildInView $enginePid $parent $childNode
            if ($visible) { return $visible }
        }
    }
    try { return Find-ExpandedChild $enginePid $parent $parentNode $childNode $limit }
    catch {
        throw "$($_.Exception.Message) (parent hits=$($same.Count), rows=$($rows.Count), arrow click=$arrowClicked, scale=$script:PlaylistScale)"
    }
}

# A missing OCR line is not evidence that the branch has ended. A globally
# unique, exact database child re-establishes the same contiguous subtree.
# Never carry this proof past a visible outdent or use a duplicate caption.
function Get-BranchAnchors($rows,$after,$parentNode,[int]$parentX,$depthX=$null) {
    foreach ($row in $after) {
        if ($row.X -le $parentX+3) { break }
        if ($null -ne $depthX -and [Math]::Abs($row.X-$depthX) -gt 3) { continue }
        if ($parentNode.unique_children -ccontains $row.Name -and
            @($rows | Where-Object { $_.Name -ceq $row.Name }).Count -eq 1) { $row }
    }
}
# Re-establish the branch from a fresh viewport when OCR cannot match the
# previous page. Walk backwards only through contiguous, indented rows; a
# visible boundary or an unreadable gap must not connect unrelated branches.
function Get-BranchPageStart($rows,$parentNode,[int]$parentX,[int]$depthX,[double]$pitch) {
    for ($i=0; $i -lt $rows.Count; $i++) {
        $row=$rows[$i]
        if ([Math]::Abs($row.X-$depthX) -gt 3 -or $parentNode.unique_children -cnotcontains $row.Name -or
            @($rows | Where-Object { $_.Name -ceq $row.Name }).Count -ne 1) { continue }
        $start=$i
        while ($start -gt 0 -and $rows[$start-1].X -gt $parentX+3 -and
               $rows[$start].Y-$rows[$start-1].Y -le $pitch*1.55) { $start-- }
        return $rows[$start]
    }
    return $null
}
function Find-ExpandedChild([int]$enginePid,$parent,$parentNode,$childNode,[int]$limit,[switch]$VisibleOnly) {
    if ($childNode.unique) {
        # Exact globally unique database title, even if parent OCR changed.
        $found = Find-UniqueTreeRow $enginePid $childNode.name $limit @(-120,120)
        if ($found.X -le $parent.X+3) {
            throw "Unique child has unexpected indentation: $($childNode.name)"
        }
        return $found
    }
    # Ambiguous titles still require the verified parent branch.
    for ($attempt=0; $attempt -lt 4; $attempt++) {
        $rows = @(Read-OcrRows $enginePid)
        $parentHits = @($rows | Where-Object { Same-TreeRow $_ $parent })
        if ($parentHits.Count -eq 1) { break }
        Start-Sleep -Milliseconds 250
    }
    if ($parentHits.Count -ne 1) {
        throw "Parent row changed while expanding: $($parent.Name)"
    }
    $parent = $parentHits[0]
    $after = @($rows | Where-Object {$_.Y -gt $parent.Y})
    if ($VisibleOnly -and (!$after.Count -or $after[0].X -le $parent.X+3)) { return }
    # If the parent is at the viewport bottom, scroll down once and reacquire it.
    if ($after.Count -eq 0) {
        $rows = @(Scroll-Tree $enginePid $rows -120)
        $parentHits = @($rows | Where-Object { Same-TreeRow $_ $parent })
        if ($parentHits.Count -ne 1) { throw 'Parent scrolled out before child depth could be established.' }
        $parent = $parentHits[0]; $after = @($rows | Where-Object {$_.Y -gt $parent.Y})
    }
    if ($after.Count -eq 0) { throw "Expanded parent has no readable children: $($parent.Name)" }
    # Infer direct-child depth from the visible branch, not from the OCR
    # spelling of its first sibling. Stop at the next parent-level row.
    $gaps = @($(for($j=1;$j -lt $rows.Count;$j++){ $rows[$j].Y-$rows[$j-1].Y }) | Where-Object {$_ -gt 0} | Sort-Object)
    if ($gaps.Count -eq 0) { throw 'Cannot determine playlist row spacing.' }
    $pitch = $gaps[[int][Math]::Floor(($gaps.Count-1)/2)]
    $first = $after[0]
    $anchors = @(Get-BranchAnchors $rows $after $parentNode $parent.X)
    if ($anchors.Count) {
        # Unique direct children establish the indentation even when an OCR
        # row immediately below the parent is missing or is a grandchild.
        $depthX = ($anchors | Measure-Object -Property X -Minimum).Minimum
        if (@($anchors | Where-Object { [Math]::Abs($_.X-$depthX) -gt 3 }).Count) {
            throw "Inconsistent direct-child indentation of $($parent.Name)."
        }
    } else {
        if ($first.X -le $parent.X+3 -or $first.Y-$parent.Y -gt $pitch*1.55) {
            if ($VisibleOnly) { return }
            throw "Could not establish direct-child indentation of $($parent.Name)."
        }
        $branch = @()
        $previousRow = $parent
        foreach ($row in $after) {
            if ($row.X -le $parent.X+3 -or $row.Y-$previousRow.Y -gt $pitch*1.55) { break }
            $branch += $row
            $previousRow = $row
        }
        $depthX = ($branch | Measure-Object -Property X -Minimum).Minimum
        $known = @($branch | Where-Object {
            [Math]::Abs($_.X-$depthX) -le 3 -and $parentNode.children -contains $_.Name
        })
        if (!$known.Count -or [Math]::Abs($first.X-$depthX) -gt 3) {
            if ($VisibleOnly) { return }
            throw "Could not establish direct-child indentation of $($parent.Name)."
        }
    }
    $last = $parent
    $scrollState = @{Notches=1; Maximum=$rows.Count; ParentNode=$parentNode; ParentX=$parent.X; DepthX=$depthX; Pitch=$pitch}
    for ($i=0; $i -lt $limit; $i++) {
        $anchors = @(Get-BranchAnchors $rows $after $parentNode $parent.X $depthX)
        $anchorY = if ($anchors.Count) { $anchors[-1].Y } else { $last.Y }
        $gap = $false
        foreach ($row in $after) {
            if ($row.X -le $parent.X+3) {
                if ($VisibleOnly) { return }
                throw "End of parent subtree before $($childNode.name)."
            }
            if ($row.Y-$last.Y -gt $pitch*1.55 -and $row.Y -gt $anchorY) {
                # No direct-child anchor yet. Retain the proven prefix and
                # move a small step so the next capture can reveal the gap.
                $gap = $true
                break
            }
            if ([Math]::Abs($row.X-$depthX) -le 3 -and $row.Name -ceq $childNode.name) { return $row }
            $last = $row
        }
        if ($VisibleOnly) { return }
        if ($gap) { $scrollState.Notches=1 }
        # Only use rows already traversed within the established parent branch.
        $before = @($rows | Where-Object {$_.Y -ge $parent.Y -and $_.Y -le $last.Y})
        # After the parent scrolls out, the entire traversed viewport is in the branch.
        if ($i -gt 0) { $before = @($rows | Where-Object {$_.Y -ge $pageStartY -and $_.Y -le $last.Y}) }
        $previous = $rows
        $rows = @(Scroll-TreePage $enginePid $rows -120 $scrollState)
        if (Same-TreeView $previous $rows) { break }
        $overlap = Get-PageOverlap $before $rows -120 $scrollState
        if ($null -eq $overlap) {
            # The wheel has already moved. Re-read the current viewport once
            # before starting over or sending another wheel event.
            Start-Sleep -Milliseconds 250
            $rows = @(Read-OcrRows $enginePid)
            $overlap = Get-PageOverlap $before $rows -120 $scrollState
        }
        if ($null -ne $overlap) {
            # Revisit the overlapping rows: the requested caption may have
            # been omitted or misread in the previous OCR capture.
            $pageStartY=$overlap.First.Y
            $last=[pscustomobject]@{Y=($pageStartY-$pitch)}
        } else {
            # Exact unique database siblings independently identify this page
            # even if no common OCR caption survived the transition. Search
            # its proven segment, including rows before the first anchor.
            $start = Get-BranchPageStart $rows $parentNode $parent.X $depthX $pitch
            if ($null -eq $start) {
                throw "Cannot establish continuous playlist scrolling under '$($parent.Name)' toward '$($childNode.name)' (previous rows: $($before.Count), current: $($rows.Count))."
            }
            $pageStartY=$start.Y
            $last=[pscustomobject]@{Y=($start.Y-$pitch)}
            $scrollState.Notches=1
        }
        $after=@($rows | Where-Object {$_.Y -gt $last.Y -and $_.Y -ge $pageStartY})
    }
    throw "Child playlist not found: $($childNode.name)"
}
function Find-HierarchyTarget([int]$enginePid,$navigation,[int]$limit) {
    $nodes = @($navigation)
    if ($nodes.Count -eq 0) { throw 'No playlist navigation path.' }
    # Keep one scale throughout each viewport and its final OLE verification.
    $start = -1
    $row = $null
    $unique = @($nodes | Where-Object { $_.unique })
    if (!$unique.Count) { throw 'No globally unique database title in playlist path.' }
    $bestScale = 3
    $bestCount = -1
    foreach ($factor in @(3,2,1)) {
        $script:PlaylistScale = $factor
        $rows = @(Read-OcrRows $enginePid)
        if ($rows.Count -gt $bestCount) { $bestCount=$rows.Count; $bestScale=$factor }
        for ($i=$nodes.Count-1;$i -ge 0;$i--) {
            if (!$nodes[$i].unique) { continue }
            $hits = @($rows | Where-Object { $_.Name -ceq $nodes[$i].name -or $_.Raw -ceq $nodes[$i].name })
            if ($hits.Count -gt 1) { throw "Ambiguous visible playlist: $($nodes[$i].name)" }
            if ($hits.Count -eq 1) { $start=$i; $row=$hits[0]; break }
        }
        if ($start -ge 0) { break }
    }
    if ($start -lt 0) {
        $script:PlaylistScale = $bestScale
        $failures = @()
        for ($i=0;$i -lt $nodes.Count;$i++) {
            if (!$nodes[$i].unique) { continue }
            try {
                $row=Find-UniqueTreeRow $enginePid $nodes[$i].name $limit
                $start=$i
                break
            } catch {
                if ($_.Exception.Message -notlike 'Playlist not visible in expanded tree:*') { throw }
                $failures += $_.Exception.Message
            }
        }
        if ($start -lt 0) {
            throw "Playlist lookup failed ($bestCount visible rows, $($unique.Count) unique levels): $($failures -join ' | ')"
        }
    }
    for ($i=$start+1;$i -lt $nodes.Count;$i++) { $row=Find-DirectChild $enginePid $row $nodes[$i-1] $nodes[$i] $limit }
    return $row
}

# Production hierarchy requests use the shared database/visual controller.
# The older pure helpers above remain available for standalone development probes.
function Send-NavigationReply($process,$value) {
    $json=ConvertTo-Json -InputObject $value -Depth 30 -Compress
    $process.StandardInput.WriteLine([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json)))
    $process.StandardInput.Flush()
}
function Find-ModelHierarchyTarget([int]$enginePid,$navigation,[int]$limit) {
    $script:ResolvedNavigationRows=$null
    $script:ResolvedNavigationRegion=$null
    $nodes=@($navigation)
    if (!$nodes.Count) { throw "Missing navigation path." }
    if (!$nodes[-1].catalog) { return Find-HierarchyTarget $enginePid $navigation $limit }
    $script:PlaylistScale=3
    $python=$env:AUTOSYNC_NAV_PYTHON
    if (!$python -or !(Test-Path -LiteralPath $python)) { throw 'Navigation controller interpreter unavailable.' }
    $bridge=$script:NavigationBridgePath
    $psi=[Diagnostics.ProcessStartInfo]::new()
    $psi.FileName=$python
    $psi.Arguments='"'+$bridge+'"'
    $psi.UseShellExecute=$false; $psi.CreateNoWindow=$true
    $psi.RedirectStandardInput=$true; $psi.RedirectStandardOutput=$true
    $process=[Diagnostics.Process]::Start($psi)
    $snapshot=$null; $snapshotRows=@(); $region=$null; $token=$null
    $snapshotPath=Join-Path ([IO.Path]::GetTempPath()) ('sss-nav-'+[guid]::NewGuid().ToString()+'.png')
    function Assert-NavigationFrame($request) {
        Confirm-NavigationMode
        [SssAutoDrop]::CheckLibrary($enginePid)
        if ($request.token -cne $token -or !$region.Equals([SssAutoDrop]::PlaylistRegion($enginePid))) {
            throw 'Navigation frame or sidebar geometry changed.'
        }
        $now=[SssAutoDrop]::CaptureRegion($region)
        try {
            # The PNG came from the exact OCR capture, not a second screenshot.
            # Compare pixels before issuing input; do not rely on stale OCR.
            if (![SssAutoDrop]::SameNavigationFrame($snapshot,$now)) { throw 'Navigation frame changed before input.' }
        } finally { $now.Dispose() }
    }
    try {
        Send-NavigationReply $process @{navigation=@($navigation)}
        while ($true) {
            $line=$process.StandardOutput.ReadLine()
            if ($null -eq $line) { throw 'Shared navigation controller exited without a result.' }
            $request=$line | ConvertFrom-Json
            if ($request.op -eq 'log') { Write-Host ('Navigation: '+$request.message); continue }
            if ($request.op -eq 'failed') { throw $request.message }
            if ($request.op -eq 'result') {
                Assert-NavigationFrame $request
                $hits=@($snapshotRows | Where-Object { $_.Name -ceq $request.text -and $_.X -eq $request.x -and $_.Y -eq $request.y })
                if ($hits.Count -ne 1) { throw 'Controller result no longer identifies one observed row.' }
                $script:ResolvedNavigationRows=@($snapshotRows)
                $script:ResolvedNavigationRegion=$region
                return $hits[0]
            }
            try {
                switch ($request.op) {
                    'observe' {
                        Confirm-NavigationMode
                        [SssAutoDrop]::CheckLibrary($enginePid)
                        $region=[SssAutoDrop]::PlaylistRegion($enginePid)
                        $snapshotRows=@(Read-OcrRows $enginePid)
                        if (!$region.Equals([SssAutoDrop]::PlaylistRegion($enginePid))) { throw 'Sidebar geometry changed during OCR.' }
                        Copy-Item -LiteralPath (Join-Path $project 'playlist-ocr.png') -Destination $snapshotPath -Force
                        if ($snapshot) { $snapshot.Dispose() }
                        $loaded=[Drawing.Bitmap]::new($snapshotPath)
                        try { $snapshot=[Drawing.Bitmap]::new($loaded) } finally { $loaded.Dispose() }
                        $token=[guid]::NewGuid().ToString()
                        $rows=@($snapshotRows | ForEach-Object { @{text=$_.Name; x=$_.X; y=$_.Y; point=@($_.Point.X,$_.Point.Y)} })
                        Send-NavigationReply $process @{token=$token; image=$snapshotPath; region=@($region.X,$region.Y,$region.Width,$region.Height); rows=$rows}
                    }
                    'verify' { Assert-NavigationFrame $request; Send-NavigationReply $process @{ok=$true} }
                    'scroll' {
                        Assert-NavigationFrame $request
                        $p=[Drawing.Point]::new([int]($region.Left+$region.Width/2),[int]($region.Top+$region.Height/2))
                        [SssAutoDrop]::ScrollTree($enginePid,$p,(-120*[int]$request.direction*[int]$request.notches))
                        Send-NavigationReply $process @{ok=$true}
                    }
                    'resize' {
                        Assert-NavigationFrame $request
                        $changed=[SssAutoDrop]::WidenPlaylistRegion($enginePid,$region,[int]$request.width)
                        Write-Host ('Navigation: Sidebar resize: '+[SssAutoDrop]::LastSidebarResizeDiagnostic)
                        Send-NavigationReply $process @{changed=$changed}
                    }
                    'expand' {
                        Assert-NavigationFrame $request
                        $p=[Drawing.Point]::new([int]$request.point[0],[int]$request.point[1])
                        [SssAutoDrop]::ExpandTreeRow($enginePid,$p)
                        Send-NavigationReply $process @{ok=$true}
                    }
                    'confirm' {
                        Assert-NavigationFrame $request
                        $p=[Drawing.Point]::new([int]$request.point[0],[int]$request.point[1])
                        [SssAutoDrop]::LibraryClick($enginePid,$p,$false)
                        Start-Sleep -Milliseconds 400
                        $bounds=[SssAutoDrop]::ClientArea((Get-Process -Id $enginePid).MainWindowHandle)
                        $footer=[Drawing.Rectangle]::FromLTRB($bounds.Left,$bounds.Bottom-50,$bounds.Right,$bounds.Bottom)
                        $center=[Drawing.Rectangle]::FromLTRB([int]($bounds.Left+$bounds.Width/4),$footer.Top,[int]($bounds.Right-$bounds.Width/4),$footer.Bottom)
                        $reads=@()
                        foreach ($scale in @(3,2,1)) {
                            Confirm-NavigationMode
                            [SssAutoDrop]::CheckLibrary($enginePid)
                            if (!$bounds.Equals([SssAutoDrop]::ClientArea((Get-Process -Id $enginePid).MainWindowHandle))) { throw 'Engine DJ window moved during footer confirmation.' }
                            $readRegion=if ($scale -eq 3) { $footer } else { $center }
                            $labels=@(Read-RegionLabels $enginePid $readRegion -PreferredScale $scale)
                            $reads+=@{lines=@($labels | ForEach-Object {$_.Raw})}
                        }
                        Send-NavigationReply $process @{footer_reads=$reads}
                    }
                    default { throw 'Unknown navigation adapter command.' }
                }
            } catch { Send-NavigationReply $process @{error=$_.Exception.Message} }
        }
    } finally {
        if ($snapshot) { $snapshot.Dispose() }
        $process.StandardInput.Close()
        if (!$process.WaitForExit(2000)) { $process.Kill(); $process.WaitForExit() }
        $process.Dispose()
        Remove-Item -LiteralPath $snapshotPath -Force -ErrorAction SilentlyContinue
    }
}

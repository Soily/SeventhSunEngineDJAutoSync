# Resolve only the expected menu commands. Used for both stages of folder cleanup.
function Get-FolderMenuPoint($labels, [string]$Kind) {
    if ($Kind -eq 'tracks') {
        $from=@($labels | Where-Object {$_.Raw -ieq 'Remove from Playlist'})
        $collection=@($labels | Where-Object {$_.Raw -ieq 'Remove from Collection'})
        if ($from.Count -ne 1 -or $collection.Count -ne 1 -or
            $collection[0].Y -le $from[0].Y -or
            [Math]::Abs($collection[0].X-$from[0].X) -gt $collection[0].Y-$from[0].Y) {
            throw 'Track group menu not verified.'
        }
        return $collection[0].Point
    }
    if ($Kind -ne 'playlist') { throw 'Unknown folder action.' }
    $hits=@($labels | Where-Object {$_.Raw -ieq 'Remove'})
    $rename=@($labels | Where-Object {$_.Raw -ieq 'Rename'})
    $export=@($labels | Where-Object {$_.Raw -ieq 'Export'})
    if ($hits.Count -ne 1 -or $rename.Count -ne 1 -or $export.Count -ne 1 -or
        $rename[0].Y -ge $hits[0].Y -or $export[0].Y -le $hits[0].Y -or
        @($labels | Where-Object {$_.Raw -ieq 'Remove from Collection' -or $_.Raw -ieq 'Remove from Playlist' -or $_.Raw -ieq 'Remove from Drive'}).Count) {
        throw 'Empty playlist menu not verified.'
    }
    return $hits[0].Point
}

# Prefer the newly painted popup. Preserve the existing broader-region fallback
# for themes where the popup cannot be isolated. Each OCR scale is evaluated
# independently; never merge incomplete labels from different observations.
function Find-FolderMenuPoint([string]$Kind,[Drawing.Rectangle]$Menu,[Drawing.Rectangle]$Popup,[scriptblock]$Read) {
    $regions=@($Menu)
    if (!$Popup.IsEmpty) { $regions=@($Popup,$Menu) }
    $details=@()
    $reason='Folder menu not verified.'
    foreach ($region in $regions) {
        foreach ($scale in @(3,2,1)) {
            $labels=@(& $Read $region $scale)
            try {
                return (Get-FolderMenuPoint $labels $Kind)
            } catch {
                $reason=$_.Exception.Message
                $details += "region=$region scale=$scale labels=$($labels.Raw -join ' | ')"
            }
        }
    }
    throw "$reason $($details -join '; ')"
}

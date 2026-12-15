# Verify the selected playlist with the same database-scoped parser for the
# read-only probe and productive removal. The footer cannot itself distinguish
# equal captions in different branches; the native navigator already did so.
$script:FooterVerifierPath = Join-Path (Split-Path -Parent $PSScriptRoot) 'windows_footer.py'
function Confirm-LocalizedPlaylistFooter([int]$EnginePid,[Drawing.Rectangle]$Bounds,
                                         [string]$RequestPath,[int]$FooterHeight=50) {
    $top=[Math]::Max($Bounds.Top,$Bounds.Bottom-$FooterHeight)
    $footer=[Drawing.Rectangle]::FromLTRB($Bounds.Left,$top,$Bounds.Right,$Bounds.Bottom)
    $center=[Drawing.Rectangle]::FromLTRB([int]($Bounds.Left+$Bounds.Width/4),$top,
                                         [int]($Bounds.Right-$Bounds.Width/4),$Bounds.Bottom)
    $readFile=Join-Path (Split-Path -Parent $RequestPath) ('footer-'+[guid]::NewGuid().ToString('N')+'.json')
    function Read-FooterObservation([Drawing.Rectangle]$Region,[int]$Scale) {
        [SssAutoDrop]::CheckLibrary($EnginePid)
        $current=[SssAutoDrop]::ClientArea((Get-Process -Id $EnginePid).MainWindowHandle)
        if (!$current.Equals($Bounds)) { throw 'Engine DJ window moved during footer verification.' }
        $labels=@(Read-RegionLabels $EnginePid $Region -PreferredScale $Scale)
        return [pscustomobject]@{lines=@($labels | ForEach-Object {$_.Raw})}
    }
    function Invoke-FooterVerifier($Reads) {
        [IO.File]::WriteAllText($readFile,(ConvertTo-Json -InputObject @($Reads) -Depth 5), (New-Object System.Text.UTF8Encoding($false)))
        $detail=& $env:AUTOSYNC_NAV_PYTHON $script:FooterVerifierPath $RequestPath $readFile
        return [pscustomobject]@{code=$LASTEXITCODE; detail=($detail -join ' ')}
    }
    try {
        $reads=@((Read-FooterObservation $footer 0))
        $result=Invoke-FooterVerifier $reads
        if ($result.code -ne 0) {
            # Re-read the centered status bar at independent OCR scales.
            # Keep all earlier evidence; a competing title/count cannot be
            # hidden by selecting a different scale that happens to match.
            foreach ($scale in @(3,2,1)) { $reads+= (Read-FooterObservation $center $scale) }
            $result=Invoke-FooterVerifier $reads
        }
        if ($result.code -ne 0) { throw "Selected footer not confirmed: $($result.detail)" }
        return [string]($result.detail | ConvertFrom-Json)
    } finally { Remove-Item -LiteralPath $readFile -Force -ErrorAction SilentlyContinue }
}

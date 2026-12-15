param([Parameter(Mandatory=$true)][string]$RequestPath)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$started = $false
$resolvedPixels = $null
try {
    $item = Get-Content -LiteralPath $RequestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $project = Split-Path -Parent $RequestPath
    $session = [System.Diagnostics.Process]::GetCurrentProcess().SessionId
    $engine = @(Get-Process -Name 'Engine DJ' | Where-Object SessionId -eq $session)
    if ($session -eq 0 -or $engine.Count -ne 1) { throw 'Expected one Engine DJ process in the interactive session.' }
    Add-Type -AssemblyName @('System.Windows.Forms','System.Drawing','UIAutomationClient','UIAutomationTypes','WindowsBase')
    $refs = @('System.Windows.Forms','System.Drawing','System','UIAutomationClient','UIAutomationTypes','WindowsBase') | ForEach-Object { [Reflection.Assembly]::LoadWithPartialName($_).Location }
    Add-Type -Path (Join-Path $PSScriptRoot 'AutoDrop.cs') -ReferencedAssemblies $refs
    [SssAutoDrop]::InitializeDpi()
    . (Join-Path $PSScriptRoot 'Find-PlaylistTarget.ps1')
    $modePath = Join-Path $project 'mode.json'
    if (Test-Path -LiteralPath $modePath) { $script:NavigationModeFile = $modePath }
    $file = Get-Item -LiteralPath $item.music_file
    if ($item.kind -eq 'folder') {
        if (-not $file.PSIsContainer) { throw 'Source folder changed or is invalid.' }
    } else {
        $expectedSize = if ($item.kind -eq 'file') { $item.rows[0].size } else { $item.size }
        if ($file.PSIsContainer -or $file.Length -le 0 -or $file.Length -ne $expectedSize) { throw 'Source file changed or is invalid.' }
    }
    [SssAutoDrop]::ActivateEngineWindow($engine[0].Id)
    Start-Sleep -Milliseconds 500
    if ($item.navigation) {
        $script:OcrNavigation = $item.navigation
        $targetRow = Find-ModelHierarchyTarget $engine[0].Id $item.navigation $item.navigation_limit
        $point = $targetRow.Point
        # Remember adjacent visible rows to detect accidental scrolling or changed branches.
        $verifiedRows = $script:ResolvedNavigationRows
        $verifiedRegion = $script:ResolvedNavigationRegion
        if ($verifiedRows -and $null -ne $verifiedRegion) {
            # Keep the exact pixels that the shared controller verified, not a
            # new OCR spelling. Use the same +/-80px neighborhood as before.
            $loaded=[Drawing.Bitmap]::new((Join-Path $project 'playlist-ocr.png'))
            try {
                $top=[Math]::Max(0,$targetRow.Y-$verifiedRegion.Top-90)
                $bottom=[Math]::Min($verifiedRegion.Height,$targetRow.Y-$verifiedRegion.Top+91)
                $local=[Drawing.Rectangle]::new(0,$top,$verifiedRegion.Width,($bottom-$top))
                $resolvedPixels=$loaded.Clone($local,[Drawing.Imaging.PixelFormat]::Format32bppArgb)
                $resolvedRegion=[Drawing.Rectangle]::new($verifiedRegion.Left,($verifiedRegion.Top+$top),$local.Width,$local.Height)
            } finally { $loaded.Dispose() }
        } else {
            $verifiedRows=@(Read-OcrRows $engine[0].Id)
        }
        $context = @($verifiedRows | Where-Object { [Math]::Abs($_.Y-$targetRow.Y) -le 80 })
        if (@($context | Where-Object { $_.Name -ceq $targetRow.Name -and [Math]::Abs($_.Y-$targetRow.Y) -le 3 }).Count -ne 1) { throw 'Target moved during navigation.' }
        # Never navigate after the OLE source window appears. Reconfirm the same visible row.
        $resolver = [Func[int,string,System.Drawing.Point]] {
            param($pidValue,$nameValue)
            Confirm-NavigationMode
            if ($resolvedPixels -and $verifiedRegion.Equals([SssAutoDrop]::PlaylistRegion($pidValue)) -and [SssAutoDrop]::OwnsPoint($pidValue,$targetRow.Point)) {
                $currentPixels=[SssAutoDrop]::CaptureRegion($resolvedRegion)
                try {
                    if ([SssAutoDrop]::SameNavigationFrame($resolvedPixels,$currentPixels)) {
                        return $targetRow.Point
                    }
                } finally { $currentPixels.Dispose() }
            }
            # If pixels changed (for example focus/hover), retain the original
            # strict native OCR neighborhood check. Never initiate navigation.
            $visible = @(Read-OcrRows $pidValue)
            foreach ($oldRow in $context) {
                $same = @($visible | Where-Object { $_.Name -ceq $oldRow.Name -and [Math]::Abs($_.X-$oldRow.X) -le 3 -and [Math]::Abs($_.Y-$oldRow.Y) -le 3 })
                if ($same.Count -ne 1) { throw 'Playlist viewport changed before delivery.' }
            }
            $found = @($visible | Where-Object { $_.Name -ceq $targetRow.Name -and [Math]::Abs($_.X-$targetRow.X) -le 3 -and [Math]::Abs($_.Y-$targetRow.Y) -le 3 })
            if ($found.Count -ne 1) { throw 'Previously resolved playlist row moved or became unreadable.' }
            return $found[0].Point
        }
    } else {
        $point = Find-OcrTarget $engine[0].Id $item.playlist
        $resolver = [Func[int,string,System.Drawing.Point]] { param($pidValue,$nameValue) Find-OcrTarget $pidValue $nameValue }
    }
    Write-Output "Preflight target: $point"
    $display = [Windows.Forms.Screen]::FromPoint($point)
    Write-Output "Engine DJ monitor: $($display.DeviceName) $($display.Bounds)"
    Confirm-NavigationMode
    $started = $true
    $result = [SssAutoDrop]::Run($file.FullName, $engine[0].Id, $item.playlist, $resolver)
    Write-Output $result
    if ($result -eq 'OLE result: Copy') { exit 0 }
    exit 11
} catch {
    Write-Output ($_ | Out-String)
    if ($started) { exit 11 }
    exit 10
} finally {
    if ($resolvedPixels) { $resolvedPixels.Dispose() }
}

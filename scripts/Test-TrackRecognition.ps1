# Passive Engine DJ diagnostic. No navigation, input or changes to the collection.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $root
$session = (Get-Process -Id $PID).SessionId
if (!$session) {
    $runner = Join-Path $PSScriptRoot 'Invoke-InteractiveDiagnostic.ps1'
    if (!(Test-Path -LiteralPath $runner)) { throw 'Install Invoke-InteractiveDiagnostic.ps1 for SSH diagnostics.' }
    & $runner -ProjectRoot $root -ScriptPath $PSCommandPath -TimeoutSeconds 120
    return
}

$apps = @(Get-Process -Name 'Engine DJ' -ErrorAction SilentlyContinue |
    Where-Object { $_.SessionId -eq $session -and $_.MainWindowHandle -ne 0 })
if ($apps.Count -ne 1) { throw 'Expected one Engine DJ window in this interactive session.' }
$app = $apps[0]
$windows = Join-Path $root 'src\engine_dj_auto_sync\windows'
$refs = @('System.Windows.Forms','System.Drawing','System','UIAutomationClient','UIAutomationTypes','WindowsBase')
Add-Type -AssemblyName $refs
$assemblies = $refs | ForEach-Object { [Reflection.Assembly]::LoadWithPartialName($_).Location }
Add-Type -Path (Join-Path $windows 'AutoDrop.cs') -ReferencedAssemblies $assemblies
[SssAutoDrop]::InitializeDpi()
. (Join-Path $windows 'Find-PlaylistTarget.ps1')
try {
    $sidebar = [SssAutoDrop]::PlaylistRegion($app.Id)
} catch {
    throw "Cannot locate library. Check Engine DJ visibility and elevation. $($_.Exception.Message)"
}
$ui = [Windows.Automation.AutomationElement]::FromHandle($app.MainWindowHandle)
$condition = [Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::AutomationIdProperty,'FilterBoxButton')
$button = $ui.FindFirst([Windows.Automation.TreeScope]::Descendants,$condition)
$bounds = $ui.Current.BoundingRectangle
$top = [int][Math]::Floor($button.Current.BoundingRectangle.Top)
$right = [int][Math]::Floor($bounds.Right) - [System.Windows.Forms.SystemInformation]::FrameBorderSize.Width
$area = [Drawing.Rectangle]::FromLTRB($sidebar.Right,$top,$right,$sidebar.Bottom)
$head = $sidebar.Top - $top
if ($area.Width -le 0 -or $area.Height -le $head -or $head -le 0 -or
    ![Windows.Forms.Screen]::FromRectangle($area).Bounds.Contains($area)) {
    throw 'Track area is outside a single screen or the library view is unavailable.'
}
function Assert-TrackView {
    $app.Refresh()
    if (!$ui.Current.BoundingRectangle.Equals($bounds) -or $app.MainWindowHandle.ToInt64() -ne $ui.Current.NativeWindowHandle) {
        throw 'Engine DJ moved or changed windows during capture.'
    }
    foreach ($x in @(0.05,0.5,0.95)) {
        foreach ($y in @(0.05,0.5,0.95)) {
            $point = [Drawing.Point]::new([int]($area.Left+$area.Width*$x),[int]($area.Top+$area.Height*$y))
            if (![SssAutoDrop]::OwnsPoint($app.Id,$point)) { throw 'Another window covers the track list.' }
        }
    }
}

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (!$engine) { throw 'Windows OCR is unavailable.' }
$max = [Windows.Media.Ocr.OcrEngine]::MaxImageDimension
$scale = [Math]::Min(3.0,[double]$max/[Math]::Max($area.Width,$area.Height))
$width = [int][Math]::Floor($area.Width*$scale)
$height = [int][Math]::Floor($area.Height*$scale)
"Session $session | Table $area | OCR image ${width}x${height}"
$temp = Join-Path ([IO.Path]::GetTempPath()) ('sss-tracks-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($temp)
$png = Join-Path $temp 'table.png'
$json = Join-Path $temp 'words.json'
$stream = $bitmap = $null
try {
    Assert-TrackView
    $result = Join-Path $temp 'capture.json'
    $region = @($area.Left, $area.Top, $area.Width, $area.Height, $width, $height)
    & .\.venv\Scripts\python.exe .\scripts\Capture-Desktop.py $png $result @region
    if ($LASTEXITCODE -or !(Test-Path -LiteralPath $result)) { throw 'Screen capture helper could not run.' }
    $capture = Get-Content -LiteralPath $result -Raw -Encoding UTF8 | ConvertFrom-Json
    if (!$capture.success) { throw "Screen capture failed for $area in session $session. $($capture.error)" }
    Assert-TrackView
    "Screen capture: $($capture.width)x$($capture.height) | $($capture.bytes) bytes"
    $file = Await-Ocr ([Windows.Storage.StorageFile]::GetFileFromPathAsync($png)) ([Windows.Storage.StorageFile])
    $stream = Await-Ocr ($file.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
    $decoder = Await-Ocr ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await-Ocr ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $ocr = Await-Ocr ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $words = [Collections.Generic.List[object]]::new()
    foreach ($line in $ocr.Lines) {
        foreach ($word in $line.Words) {
            $box = $word.BoundingRect
            $words.Add(@($box.X,$box.Y,$box.Height,$word.Text))
        }
    }
    "OCR words: $($words.Count)"
    @{headerHeight=$head*$height/$area.Height;words=$words.ToArray()} |
        ConvertTo-Json -Depth 5 -Compress | Set-Content -LiteralPath $json -Encoding UTF8
    $analysis = & .\.venv\Scripts\python.exe .\scripts\track_ocr.py $json
    if ($LASTEXITCODE) { throw ($analysis -join [Environment]::NewLine) }
    $analysis
} finally {
    foreach ($resource in @($bitmap,$stream)) { if ($resource) { $resource.Dispose() } }
    Remove-Item -LiteralPath $temp -Recurse -Force
}

# Dot-source from Windows PowerShell 5.1 in the interactive desktop.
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
function Find-OcrTarget([int]$enginePid,[string]$playlist) {
    $region = [SssAutoDrop]::PlaylistRegion($enginePid)
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if ($null -eq $engine) { throw 'No Windows OCR language available.' }
    $scale = [Math]::Min(3, [Math]::Floor([Windows.Media.Ocr.OcrEngine]::MaxImageDimension / [Math]::Max($region.Width,$region.Height)))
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
        $matches = New-Object 'System.Collections.Generic.List[System.Drawing.Point]'
        $lines = @()
        foreach ($line in $ocr.Lines) {
            $lines += $line.Text
            # Exact whole line only; never substring/fuzzy match.
            if (($line.Text.Trim() -replace '\s+',' ') -cne $playlist) { continue }
            $words = @($line.Words)
            if ($words.Count -eq 0) { continue }
            $left = ($words | ForEach-Object {$_.BoundingRect.X} | Measure-Object -Minimum).Minimum
            $right = ($words | ForEach-Object {$_.BoundingRect.X+$_.BoundingRect.Width} | Measure-Object -Maximum).Maximum
            $top = ($words | ForEach-Object {$_.BoundingRect.Y} | Measure-Object -Minimum).Minimum
            $bottom = ($words | ForEach-Object {$_.BoundingRect.Y+$_.BoundingRect.Height} | Measure-Object -Maximum).Maximum
            $point = [Drawing.Point]::new([int]($region.X+($left+$right)/(2*$scale)),[int]($region.Y+($top+$bottom)/(2*$scale)))
            if ($region.Contains($point) -and [SssAutoDrop]::OwnsPoint($enginePid,$point)) { $matches.Add($point) }
        }
        $raw.Save((Join-Path $project 'data\playlist-ocr.png'),[Drawing.Imaging.ImageFormat]::Png)
        $lines | Set-Content (Join-Path $project 'data\playlist-ocr.txt') -Encoding UTF8
        if ($matches.Count -ne 1) { throw "OCR expected one exact visible playlist '$playlist'; found $($matches.Count). See data/playlist-ocr.txt and .png." }
        return $matches[0]
    } finally {
        if ($bitmap) { $bitmap.Dispose() }; if ($stream) { $stream.Dispose() }
        $raw.Dispose(); $large.Dispose(); Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
    }
}

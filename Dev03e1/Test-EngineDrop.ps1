param([string]$MusicFile)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
if ([System.Threading.Thread]::CurrentThread.GetApartmentState() -ne 'STA') { throw 'Start with powershell.exe -STA -File Test-EngineDrop.ps1' }
if (-not (Get-Process -Name 'Engine DJ' -ErrorAction SilentlyContinue | Where-Object SessionId -eq ([System.Diagnostics.Process]::GetCurrentProcess().SessionId))) { throw 'Engine DJ must run in this same interactive Windows session.' }
if (-not $MusicFile) {
    $picker = New-Object System.Windows.Forms.OpenFileDialog
    $picker.InitialDirectory = [Environment]::GetFolderPath('MyMusic')
    $picker.Filter = 'Audio files|*.mp3;*.wav;*.flac;*.aiff;*.aif;*.m4a;*.aac;*.ogg;*.opus|All files|*.*'
    if ($picker.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { $picker.Dispose(); return }
    $MusicFile = $picker.FileName
    $picker.Dispose()
}
$file = Get-Item -LiteralPath $MusicFile
if ($file.PSIsContainer -or $file.Length -eq 0) { throw 'Select a nonempty audio file.' }
$form = New-Object System.Windows.Forms.Form
$form.Text = 'Seventh Sun - Engine DJ OLE import probe'
$form.Size = New-Object System.Drawing.Size(560,230)
$form.StartPosition = 'CenterScreen'
$form.TopMost = $true
$label = New-Object System.Windows.Forms.Label
$label.SetBounds(12,12,520,65)
$label.Text = "Drag the button onto the selected Engine DJ test playlist.`r`n$($file.FullName)"
$button = New-Object System.Windows.Forms.Button
$button.SetBounds(12,85,520,48)
$button.Text = 'Hold left mouse button and drag this audio file'
$status = New-Object System.Windows.Forms.Label
$status.SetBounds(12,145,520,35)
$status.Text = 'Ready. No changes until you drop the file.'
$button.Add_MouseDown({
    param($sender,$eventArgs)
    if ($eventArgs.Button -ne [System.Windows.Forms.MouseButtons]::Left) { return }
    $payload = New-Object System.Windows.Forms.DataObject
    $files = New-Object System.Collections.Specialized.StringCollection
    [void]$files.Add($file.FullName)
    $payload.SetFileDropList($files)
    $effect = $sender.DoDragDrop($payload,[System.Windows.Forms.DragDropEffects]::Copy)
    $status.Text = "OLE result: $effect. Verify the track in Engine DJ."
    Write-Host $status.Text
})
$form.Controls.AddRange(@($label,$button,$status))
[void]$form.ShowDialog()
$form.Dispose()

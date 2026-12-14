param([Parameter(Mandatory=$true)][string]$TargetFile,[Parameter(Mandatory=$true)][string]$ModeFile,[Parameter(Mandatory=$true)][string]$Guard)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
$opened=$false
$submitted=$false
$editing=$false
try {
    Add-Type -AssemblyName @('System.Windows.Forms','System.Drawing','UIAutomationClient','UIAutomationTypes','WindowsBase')
    $refs=@('System.Windows.Forms','System.Drawing','System','UIAutomationClient','UIAutomationTypes','WindowsBase') | ForEach-Object { [Reflection.Assembly]::LoadWithPartialName($_).Location }
    Add-Type -Path (Join-Path $PSScriptRoot 'AutoDrop.cs') -ReferencedAssemblies $refs
    [SssAutoDrop]::InitializeDpi()
    $session=(Get-Process -Id $PID).SessionId
    $engine=@(Get-Process -Name 'Engine DJ' | Where-Object SessionId -eq $session)
    if (!$session -or $engine.Count -ne 1) { throw 'Expected one interactive Engine DJ.' }
    $processId=$engine[0].Id
    $item=Get-Content -LiteralPath $TargetFile -Raw -Encoding UTF8 | ConvertFrom-Json
    $project=Split-Path -Parent $ModeFile
    $script:OcrNavigation=@($item.navigation)
    . (Join-Path $PSScriptRoot 'Find-PlaylistTarget.ps1')
    $script:NavigationModeFile = $ModeFile
    function Confirm-Mode {
        if ((Get-Content -LiteralPath $ModeFile -Raw | ConvertFrom-Json).mode -ne 'automatic') { throw 'Mode changed.' }
    }
    function Confirm-Guard([string]$stage) {
        $request=Join-Path $Guard $stage
        [IO.File]::WriteAllText($request,'check')
        $deadline=[DateTime]::UtcNow.AddSeconds(30)
        while (![IO.File]::Exists("$request.reply")) {
            if ([DateTime]::UtcNow -ge $deadline) { throw 'Playlist verification timeout.' }
            Start-Sleep -Milliseconds 50
        }
        if ([IO.File]::ReadAllText("$request.reply") -cne 'ok') { throw 'Playlist verification cancelled.' }
        Confirm-Mode
    }
    function Read-Editor([string]$expected) {
        [SssAutoDrop]::CheckLibrary($processId)
        $field=[Windows.Automation.AutomationElement]::FocusedElement
        if ($field.Current.ProcessId -ne $processId -or $field.Current.ControlType -ne [Windows.Automation.ControlType]::Edit) { throw 'Rename editor not focused.' }
        $value=$field.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern)
        if ($value.Current.IsReadOnly -or $value.Current.Value -cne $expected) { throw 'Rename editor value not verified.' }
        return $value
    }
    Confirm-Mode
    [SssAutoDrop]::ActivateEngineWindow($processId)
    $target=Find-HierarchyTarget $processId $script:OcrNavigation $item.limit
    [SssAutoDrop]::LibraryClick($processId,$target.Point,$true)
    $opened=$true
    Start-Sleep -Milliseconds 400
    $bounds=[SssAutoDrop]::ClientArea($engine[0].MainWindowHandle)
    $point=$target.Point
    $menu=[Drawing.Rectangle]::FromLTRB([Math]::Max($bounds.Left,$point.X-360),[Math]::Max($bounds.Top,$point.Y-420),[Math]::Min($bounds.Right,$point.X+420),[Math]::Min($bounds.Bottom,$point.Y+420))
    function Find-Rename {
        $labels=@(Read-RegionLabels $processId $menu)
        $rename=@($labels | Where-Object {$_.Raw -ieq 'Rename'})
        $remove=@($labels | Where-Object {$_.Raw -ieq 'Remove'})
        $export=@($labels | Where-Object {$_.Raw -ieq 'Export'})
        if ($rename.Count -ne 1 -or $remove.Count -ne 1 -or $export.Count -ne 1 -or $rename[0].Y -ge $remove[0].Y -or $remove[0].Y -ge $export[0].Y) { throw 'Playlist Rename menu not verified.' }
        return $rename[0].Point
    }
    $command=Find-Rename
    Confirm-Guard 'menu'
    if (!$command.Equals((Find-Rename))) { throw 'Rename command moved.' }
    [SssAutoDrop]::LibraryClick($processId,$command,$false)
    $opened=$false
    $editing=$true
    Start-Sleep -Milliseconds 250
    $editor=Read-Editor $item.old
    Confirm-Mode
    $editor=Read-Editor $item.old
    $editor.SetValue([string]$item.new)
    $null=Read-Editor $item.new
    Confirm-Guard 'dialog'
    $null=Read-Editor $item.new
    $submitted=$true
    [Windows.Forms.SendKeys]::SendWait('{ENTER}')
    exit 0
} catch {
    Write-Output $_.Exception.Message
    if ($submitted) { exit 11 }
    exit 10
} finally {
    if ($editing -and !$submitted) {
        try { $null=Read-Editor $item.new; [Windows.Forms.SendKeys]::SendWait('{ESC}') } catch {}
    }
    if ($opened) {
        try { [SssAutoDrop]::CheckLibrary($processId); [Windows.Forms.SendKeys]::SendWait('{ESC}') }
        catch { Write-Warning 'Could not verify menu dismissal.' }
    }
}

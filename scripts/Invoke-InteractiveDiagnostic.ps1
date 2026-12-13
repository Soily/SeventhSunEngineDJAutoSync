# Windows PowerShell 5.1. Run from the checkout via SSH.
# Default: read-only accessibility inventory. Use -ScriptPath for a trusted local diagnostic.
[CmdletBinding()]
param(
    [string]$ScriptPath,
    [switch]$IncludeNames,
    [ValidateRange(1,86400)][int]$TimeoutSeconds = 60,
    [string]$ProjectRoot = (Get-Location).Path,
    [string]$WorkerId
)
$ErrorActionPreference = 'Stop'

function Get-EngineAccessibility {
    Add-Type -AssemblyName @('UIAutomationClient','UIAutomationTypes','WindowsBase')
    $session = (Get-Process -Id $PID).SessionId
    $apps = @(Get-Process -Name 'Engine DJ' -ErrorAction SilentlyContinue |
        Where-Object { $_.SessionId -eq $session -and $_.MainWindowHandle -ne 0 })
    if ($apps.Count -ne 1) { throw "Expected one Engine DJ window in session $session. Found $($apps.Count)." }
    $app = $apps[0]
    $scope = [Windows.Automation.TreeScope]::Descendants
    $condition = [Windows.Automation.Condition]::TrueCondition
    $walker = [Windows.Automation.TreeWalker]::ControlViewWalker
    for ($attempt=1; $attempt -le 3; $attempt++) {
        $app.Refresh()
        $window = [Windows.Automation.AutomationElement]::FromHandle($app.MainWindowHandle)
        $nodes = $window.FindAll($scope,$condition)
        if ($nodes.Count -gt 0) { break }
        Start-Sleep -Milliseconds 500
    }
    "Engine PID: $($app.Id) | HWND: $($app.MainWindowHandle) | Class: $($window.Current.ClassName)"
    "AccessibleElements: $($nodes.Count) | Attempts: $([Math]::Min($attempt,3))"
    if (!$nodes.Count) { 'No descendants returned by UI Automation. Track access remains unknown.'; return }
    $full = $dirs = $files = $selectable = $stale = 0
    $pairs = @{}
    $items = foreach ($node in $nodes) {
        try {
            $info = $node.Current
            $type = $info.ControlType.ProgrammaticName -replace '^ControlType\.', ''
            $name = [string]$info.Name
            $value = ''
            $pattern = $null
            if (!$info.IsPassword -and $node.TryGetCurrentPattern([Windows.Automation.ValuePattern]::Pattern,[ref]$pattern)) {
                $value = $pattern.Current.Value
            }
            $flags = 0
            foreach ($text in @($name,$value)) {
                if (!$text) { continue }
                $audio = $text -match '\.(mp3|wav|flac|aiff?|m4a|aac|ogg|opus)$'
                if ($text -match '^(?:[A-Za-z]:[\\/]|[\\/]{2})') {
                    if ($audio) { $flags = $flags -bor 4 }
                    else { $flags = $flags -bor 1 }
                } elseif ($audio) { $flags = $flags -bor 2 }
            }
            if ($flags -band 1) { $dirs++ }
            if ($flags -band 2) { $files++ }
            if ($flags -band 4) { $full++ }
            if ($flags) {
                $row = $node
                while ($row -and !$row.Equals($window) -and $row.Current.ControlType -notin @(
                    [Windows.Automation.ControlType]::DataItem,[Windows.Automation.ControlType]::ListItem)) {
                    $row = $walker.GetParent($row)
                }
                $sel = $null
                if ($row -and !$row.Equals($window) -and !$row.Current.IsOffscreen -and
                    $row.TryGetCurrentPattern([Windows.Automation.SelectionItemPattern]::Pattern,[ref]$sel)) {
                    $key = $row.GetRuntimeId() -join '.'
                    $pairs[$key] = [int]$pairs[$key] -bor $flags
                }
            }
            [pscustomobject]@{ Type=$type; Class=$info.ClassName; NameLength=$name.Length;
                ValueLength=([string]$value).Length; Name=$(if ($IncludeNames -and !$info.IsPassword) { $name }) }
        } catch [Windows.Automation.ElementNotAvailableException] { $stale++ }
    }
    $joined = 0
    foreach ($bits in $pairs.Values) {
        if ($bits -band 4) { $selectable++ }
        if (($bits -band 3) -eq 3) { $joined++ }
    }
    "FullPaths: $full | DirectoryCandidates: $dirs | AudioFilenames: $files"
    "VisibleSelectablePaths: $selectable | VisibleRowsWithBothParts: $joined | Stale: $stale"
    'CONTROL TYPES'
    $items | Group-Object @('Type','Class') | Sort-Object Count -Descending | Format-Table -Property @('Count','Name') -AutoSize | Out-String -Width 220
    if ($IncludeNames) {
        'ELEMENT NAMES (local data)'
        $items | Format-Table -Property @('Type','Class','Name','ValueLength') -Wrap | Out-String -Width 220
    }
}

$root = (Resolve-Path -LiteralPath $ProjectRoot).ProviderPath
if ($WorkerId) {
    if ($WorkerId -notmatch '^[a-f0-9]{32}$') { throw 'Invalid run ID.' }
    $work = Join-Path $root "data\diagnostic-$WorkerId"
    $request = Get-Content -LiteralPath (Join-Path $work 'request.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $session = (Get-Process -Id $PID).SessionId
    $ok = $false
    try {
        if (!$session) { throw 'No interactive session.' }
        $IncludeNames = [bool]$request.names
        if ($request.script) {
            $LASTEXITCODE = 0
            $output = & $request.script *>&1 | Out-String -Width 240
            if ($LASTEXITCODE) { throw "Diagnostic exited with code $LASTEXITCODE. $output" }
        } else {
            $output = Get-EngineAccessibility | Out-String -Width 240
        }
        $ok = $true
    } catch { $output = "$($_.Exception.Message) $($_.InvocationInfo.PositionMessage)" }
    $temp = Join-Path $work 'writing.json'
    [pscustomobject]@{ ok=$ok; session=$session; text=$output } |
        ConvertTo-Json | Set-Content -LiteralPath $temp -Encoding UTF8
    [IO.File]::Move($temp,(Join-Path $work 'result.json'))
    return
}

$python = Join-Path $root '.venv\Scripts\pythonw.exe'
if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Run this command from the AutoSync project directory.' }
if ($ScriptPath) { $ScriptPath = (Resolve-Path -LiteralPath $ScriptPath).ProviderPath }
$id = [guid]::NewGuid().ToString('N')
$name = "Seventh Sun - Diagnostic $id"
$work = Join-Path $root "data\diagnostic-$id"
$result = Join-Path $work 'result.json'
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
# A GUI launcher plus CREATE_NO_WINDOW prevents even a transient console on the DJ desktop.
$code = 'import subprocess,sys;sys.exit(subprocess.call(sys.argv[1:],creationflags=subprocess.CREATE_NO_WINDOW))'
$ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$arguments = "-I -c `"$code`" `"$ps`" -NoLogo -NoProfile -NonInteractive -STA -ExecutionPolicy Bypass -File `"$PSCommandPath`" -WorkerId $id"
$action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $root
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Seconds ($TimeoutSeconds+10)) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$registered = $false
[void][IO.Directory]::CreateDirectory($work)
try {
    [pscustomobject]@{ script=$ScriptPath; names=[bool]$IncludeNames } |
        ConvertTo-Json | Set-Content -LiteralPath (Join-Path $work 'request.json') -Encoding UTF8
    Register-ScheduledTask -TaskName $name -Action $action -Principal $principal -Settings $settings | Out-Null
    $registered = $true
    Start-ScheduledTask -TaskName $name
    $clock = [Diagnostics.Stopwatch]::StartNew()
    while (!(Test-Path -LiteralPath $result)) {
        if ($clock.Elapsed.TotalSeconds -ge $TimeoutSeconds) {
            $status = (Get-ScheduledTaskInfo -TaskName $name).LastTaskResult
            throw "Diagnostic timed out (task result $status). Check interactive login for the SSH user and Engine DJ."
        }
        Start-Sleep -Milliseconds 250
    }
    $report = Get-Content -LiteralPath $result -Raw -Encoding UTF8 | ConvertFrom-Json
    "Interactive session: $($report.session)"
    if (!$report.ok) { throw $report.text }
    $report.text
} finally {
    if ($registered) {
        Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction Continue
    }
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction Continue
}

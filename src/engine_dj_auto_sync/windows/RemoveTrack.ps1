param([string]$SourceRoot, [string]$Target, [string]$TrackPath, [string]$ModeFile, [string]$Guard, [switch]$Probe)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$submitted = $false
$restore = $false
$stage = 'Engine DJ setup'
try {
    Add-Type -AssemblyName @('System.Windows.Forms','System.Drawing','UIAutomationClient','UIAutomationTypes','WindowsBase')
    $refs = @('System.Windows.Forms','System.Drawing','System','UIAutomationClient','UIAutomationTypes','WindowsBase') | ForEach-Object { [Reflection.Assembly]::LoadWithPartialName($_).Location }
    Add-Type -Path (Join-Path $PSScriptRoot 'AutoDrop.cs') -ReferencedAssemblies $refs
    [SssAutoDrop]::InitializeDpi()
    $session = (Get-Process -Id $PID).SessionId
    $engine = @(Get-Process -Name 'Engine DJ' | Where-Object SessionId -eq $session)
    if (!$session -or $engine.Count -ne 1) { throw 'Expected one interactive Engine DJ.' }
    $processId = $engine[0].Id
    [SssAutoDrop]::ActivateEngineWindow($processId)
    $window = [Windows.Automation.AutomationElement]::FromHandle($engine[0].MainWindowHandle)
    $scope = [Windows.Automation.TreeScope]::Descendants
    function Find-ExactName($parent, $name) {
        $filter = [Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::NameProperty, $name)
        $parent.FindAll($scope, $filter)
    }
    function Confirm-MoveCleanup([string]$stageName) {
        if (!$track.replacement) { return }
        if (!$Guard) { throw 'Cleanup verification unavailable.' }
        $request = Join-Path $Guard $stageName
        [IO.File]::WriteAllText($request, 'check')
        $deadline = [DateTime]::UtcNow.AddSeconds(10)
        while (![IO.File]::Exists("$request.reply")) {
            if ([DateTime]::UtcNow -ge $deadline) { throw 'Cleanup verification timeout.' }
            Start-Sleep -Milliseconds 50
        }
        if ([IO.File]::ReadAllText("$request.reply") -cne 'ok') { throw 'Cleanup cancelled.' }
    }
    function Confirm-SourceMissing {
        if ((Get-Content -LiteralPath $ModeFile -Raw | ConvertFrom-Json).mode -ne 'automatic') { throw 'Mode changed.' }
        if ($track.replacement) {
            $replacement = Get-Item -LiteralPath $track.replacement -ErrorAction Stop
            if ($replacement.PSIsContainer -or $replacement.Length -ne $track.expected_size -or
                $replacement.LastWriteTimeUtc.ToFileTimeUtc() -ne [long]$track.expected_ticks) {
                throw 'Replacement file changed.'
            }
        }
        if (!$SourceRoot -or ![IO.Directory]::Exists($SourceRoot) -or
            !([IO.Directory]::EnumerateFileSystemEntries($SourceRoot) | Select-Object -First 1)) {
            throw 'Source offline or empty.'
        }
        try {
            [void][IO.File]::GetAttributes($TrackPath)
            throw 'Source exists.'
        } catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] {
            # No other filesystem error qualifies.
        }
    }
    $track = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($Target)) | ConvertFrom-Json
    if (!$track.title -or !$track.filename -or !$track.path) { throw 'Incomplete search target.' }
    if (!$Probe) { Confirm-SourceMissing }
    $anchor = $window.FindAll($scope, [Windows.Automation.PropertyCondition]::new(
        [Windows.Automation.AutomationElement]::AutomationIdProperty,'FilterBoxButton'))
    if ($anchor.Count -ne 1) { throw 'Library search anchor unavailable.' }
    $box = $anchor[0].Current.BoundingRectangle
    if ($track.navigation) {
        # Use the verified original playlist as the search scope for Collection removal.
        if (!$track.move_to -or !$track.playlist_id -or !$ModeFile) { throw 'Incomplete move.' }
        $project = Split-Path -Parent $ModeFile
        . (Join-Path $PSScriptRoot 'Find-PlaylistTarget.ps1')
        . (Join-Path $PSScriptRoot 'CollectionSearch.ps1')
        Invoke-CollectionSearch -PlaylistMove
        return
    }
    $edits = @($window.FindAll($scope, [Windows.Automation.PropertyCondition]::new(
        [Windows.Automation.AutomationElement]::ControlTypeProperty,[Windows.Automation.ControlType]::Edit)) |
        Where-Object {
            $r = $_.Current.BoundingRectangle
            !$_.Current.IsOffscreen -and $_.Current.IsEnabled -and $r.Width -gt 0 -and
                $r.Left -lt $box.Left -and $r.Top -lt $box.Bottom -and $r.Bottom -gt $box.Top
        })
    if ($edits.Count -gt 1) { throw 'Ambiguous library search fields.' }
    if ($edits.Count -eq 1) {
        $value = $edits[0].GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern)
        $stage = 'Accessible search field'
    } else {
        $stage = 'Focus via FilterBoxButton'
        $point = [SssAutoDrop]::FocusLibrarySearch($processId)
        $hitPoint = [Windows.Point]::new($point.X,$point.Y)
        $value = $null
        for ($attempt = 0; $attempt -lt 10; $attempt++) {
            Start-Sleep -Milliseconds 100
            $focus = [Windows.Automation.AutomationElement]::FocusedElement
            $hit = [Windows.Automation.AutomationElement]::FromPoint($hitPoint)
            $stage = "Search click $point, focus=$($focus.Current.ControlType.ProgrammaticName), hit=$($hit.Current.ControlType.ProgrammaticName)"
            foreach ($element in @($focus,$hit)) {
                if (!$element) { continue }
                $current = $element.Current
                $rect = $current.BoundingRectangle
                if ($current.ProcessId -ne $processId -or !$current.HasKeyboardFocus -or
                    $current.IsOffscreen -or !$current.IsEnabled -or $current.IsPassword -or
                    !$rect.Contains($hitPoint) -or $rect.Right -gt $box.Left -or
                    $rect.Height -gt 2 * $box.Height) { continue }
                $pattern = $null
                if ($element.TryGetCurrentPattern([Windows.Automation.ValuePattern]::Pattern,[ref]$pattern)) {
                    $value = $pattern
                    break
                }
            }
            if ($value) { break }
        }
        if (!$value) {
            . (Join-Path $PSScriptRoot 'Find-PlaylistTarget.ps1')
            . (Join-Path $PSScriptRoot 'CollectionSearch.ps1')
            Invoke-CollectionSearch
            return
        }
        $stage += ', focused value available'
    }
    if ($value.Current.IsReadOnly -or $value.Current.Value) { throw 'Search field busy or read-only.' }
    function Confirm-Result {
        if ($value.Current.Value -cne $track.title) { throw 'Search value changed.' }
        $rows = @($window.FindAll($scope,[Windows.Automation.Condition]::TrueCondition) |
            Where-Object {
                $_.Current.ControlType -in @([Windows.Automation.ControlType]::DataItem,[Windows.Automation.ControlType]::ListItem) -and
                $_.Current.BoundingRectangle.Left -ge $box.Right -and $_.Current.BoundingRectangle.Top -ge $box.Bottom
            })
        if ($rows.Count -ne 1) { throw "Accessible result rows: $($rows.Count). Expected one." }
        $item = $rows[0]
        if ($item.Current.IsOffscreen -or $item.Current.ProcessId -ne $processId) { throw 'Result unavailable.' }
        $names = @($item.Current.Name) + @($item.FindAll($scope,[Windows.Automation.Condition]::TrueCondition) |
            ForEach-Object { $_.Current.Name })
        $paths = @($names | Where-Object { $_ -match '^(?:[A-Za-z]:[\\/]|[\\/]{2})' } |
            ForEach-Object { $_.Replace('/','\') })
        if ($track.require_path -and !$paths.Count) { throw 'Full path required.' }
        if ($paths.Count) {
            if ($paths -notcontains $track.path -or @($paths | Where-Object { $_ -ine $track.path }).Count) {
                throw 'Result path mismatch.'
            }
        } elseif ($names -cnotcontains $track.title -or $names -cnotcontains $track.filename -or $track.title -ceq $track.filename) {
            throw 'Cannot verify result title and filename.'
        }
        return $item
    }
    $restore = $true
    $value.SetValue($track.title)
    Start-Sleep -Milliseconds 750
    if ($value.Current.Value -cne $track.title) { throw 'Search input not confirmed.' }
    $stage += ', search text verified'
    $row = Confirm-Result
    Start-Sleep -Milliseconds 300
    if (!$row.Equals((Confirm-Result))) { throw 'Result changed.' }
    $stage += ', stable result verified'
    $selection = $row.GetCurrentPattern([Windows.Automation.SelectionItemPattern]::Pattern)
    $container = $selection.Current.SelectionContainer.GetCurrentPattern([Windows.Automation.SelectionPattern]::Pattern)
    if ($Probe) {
        Write-Output "$stage. No selection or removal requested."
        return
    }
    function Confirm-Row {
        $selected = $container.Current.GetSelection()
        if ($selected.Count -ne 1 -or !$selected[0].Equals($row) -or !$row.Equals((Confirm-Result))) {
            throw 'Track selection changed.'
        }
    }
    Confirm-SourceMissing
    $selection.Select()
    $row.SetFocus()
    Confirm-Row
    if (![Windows.Automation.AutomationElement]::FocusedElement.Equals($row)) { throw 'Track row lacks focus.' }
    [Windows.Forms.SendKeys]::SendWait('+{F10}')
    Start-Sleep -Milliseconds 400
    $desktop = [Windows.Automation.AutomationElement]::RootElement
    $owned = [Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::ProcessIdProperty, [int]$processId)
    $windows = $desktop.FindAll([Windows.Automation.TreeScope]::Children, $owned)
    $commands = @($windows | ForEach-Object { Find-ExactName $_ 'Remove from Collection' } |
        Where-Object { $_.Current.ProcessId -eq $processId -and !$_.Current.IsOffscreen -and
            $_.Current.ControlType -eq [Windows.Automation.ControlType]::MenuItem })
    if ($commands.Count -ne 1) { throw 'No unique Remove From Collection menu item.' }
    $invoke = $commands[0].GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern)
    Confirm-MoveCleanup 'menu'
    Confirm-Row
    Confirm-SourceMissing
    $previous = @($windows | ForEach-Object { $_.Current.NativeWindowHandle })
    $submitted = $true
    $invoke.Invoke()
    Start-Sleep -Milliseconds 500
    $dialogs = @($desktop.FindAll([Windows.Automation.TreeScope]::Children, $owned) |
        Where-Object { !$_.Current.IsOffscreen -and $_.Current.Name -ieq 'Remove from Collection' -and
            $_.Current.NativeWindowHandle -notin $previous })
    if ($dialogs.Count -eq 1) {
        $dialog = $dialogs[0]
        $buttons = @(Find-ExactName $dialog 'Remove from Collection' | Where-Object {
            $_.Current.ControlType -eq [Windows.Automation.ControlType]::Button -and
            $_.Current.IsEnabled -and !$_.Current.IsOffscreen
        })
        if ($dialog.GetCurrentPattern([Windows.Automation.WindowPattern]::Pattern).Current.IsModal -and
            $buttons.Count -eq 1 -and @(Find-ExactName $dialog $track.path).Count -eq 1) {
            Confirm-MoveCleanup 'dialog'
            Confirm-SourceMissing
            $buttons[0].GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
        } else { throw 'Review the unverified collection dialog.' }
    }
    exit 0
} catch {
    if ($Probe) { throw "$stage | $($_.Exception.Message)" }
    Write-Output $_.Exception.Message
    if ($submitted) { exit 2 }
    exit 10
} finally {
    if ($restore) {
        try {
            if ($value.Current.Value -ceq $track.title) { $value.SetValue('') }
        } catch { Write-Warning 'Check the Engine DJ search field.' }
    }
}

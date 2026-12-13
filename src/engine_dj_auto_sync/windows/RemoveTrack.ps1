param([string]$TrackPath, [string]$ModeFile)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$submitted = $false
try {
    Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,WindowsBase,System.Windows.Forms
    $session = (Get-Process -Id $PID).SessionId
    $engine = @(Get-Process -Name 'Engine DJ' | Where-Object SessionId -eq $session)
    if (!$session -or $engine.Count -ne 1) { throw 'Expected one interactive Engine DJ.' }
    $processId = $engine[0].Id
    $window = [Windows.Automation.AutomationElement]::FromHandle($engine[0].MainWindowHandle)
    $scope = [Windows.Automation.TreeScope]::Descendants
    function Find-ExactName($parent, $name) {
        $filter = [Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::NameProperty, $name)
        $parent.FindAll($scope, $filter)
    }
    function Confirm-SourceMissing {
        if ((Get-Content -LiteralPath $ModeFile -Raw | ConvertFrom-Json).mode -ne 'automatic') { throw 'Mode changed.' }
        try {
            [void][IO.File]::GetAttributes($TrackPath)
            throw 'Source exists.'
        } catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] {
            # No other filesystem error qualifies.
        }
    }
    Confirm-SourceMissing
    $cells = @(Find-ExactName $window $TrackPath)
    if ($cells.Count -ne 1) { throw 'Expected one accessible full path in the Engine DJ track list.' }
    $row = $cells[0]
    $walker = [Windows.Automation.TreeWalker]::ControlViewWalker
    while ($row -and $row.Current.ControlType -notin @([Windows.Automation.ControlType]::DataItem,[Windows.Automation.ControlType]::ListItem)) {
        $row = $walker.GetParent($row)
    }
    if (!$row -or $row.Current.IsOffscreen -or $row.Current.ProcessId -ne $processId) { throw 'No visible track row.' }
    $selection = $row.GetCurrentPattern([Windows.Automation.SelectionItemPattern]::Pattern)
    $container = $selection.Current.SelectionContainer.GetCurrentPattern([Windows.Automation.SelectionPattern]::Pattern)
    function Confirm-Row {
        $selected = $container.Current.GetSelection()
        if ($selected.Count -ne 1 -or !$selected[0].Equals($row) -or
            ($row.Current.Name -cne $TrackPath -and @(Find-ExactName $row $TrackPath).Count -ne 1)) {
            throw 'Track selection changed.'
        }
    }
    $selection.Select()
    $row.SetFocus()
    Confirm-Row
    if (![Windows.Automation.AutomationElement]::FocusedElement.Equals($row)) { throw 'Track row lacks focus.' }
    [Windows.Forms.SendKeys]::SendWait('+{F10}')
    Start-Sleep -Milliseconds 400
    $desktop = [Windows.Automation.AutomationElement]::RootElement
    $owned = [Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::ProcessIdProperty, [int]$processId)
    $windows = $desktop.FindAll([Windows.Automation.TreeScope]::Children, $owned)
    $commands = @($windows | ForEach-Object { Find-ExactName $_ 'Remove From Collection' } |
        Where-Object { $_.Current.ProcessId -eq $processId -and !$_.Current.IsOffscreen -and
            $_.Current.ControlType -eq [Windows.Automation.ControlType]::MenuItem })
    if ($commands.Count -ne 1) { throw 'No unique Remove From Collection menu item.' }
    $invoke = $commands[0].GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern)
    Confirm-Row
    Confirm-SourceMissing
    $submitted = $true
    $invoke.Invoke()
    exit 0
} catch {
    Write-Output $_.Exception.Message
    if ($submitted) { exit 2 }
    exit 10
}

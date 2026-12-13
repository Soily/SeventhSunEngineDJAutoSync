# Read-only accessibility check. Run inside the Engine DJ desktop session.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,WindowsBase
$session = (Get-Process -Id $PID).SessionId
$engine = @(Get-Process -Name 'Engine DJ' | Where-Object SessionId -eq $session)
if (!$session -or $engine.Count -ne 1) { throw 'Open Engine DJ in this interactive session first.' }
$window = [Windows.Automation.AutomationElement]::FromHandle($engine[0].MainWindowHandle)
$nodes = $window.FindAll([Windows.Automation.TreeScope]::Descendants, [Windows.Automation.Condition]::TrueCondition)
$paths = 0
$selectable = 0
$walker = [Windows.Automation.TreeWalker]::ControlViewWalker
foreach ($node in $nodes) {
    if ($node.Current.Name -notmatch '^(?:[A-Za-z]:\\|\\\\).+\.\w+$') { continue }
    $paths++
    $row = $node
    while ($row -and $row.Current.ControlType -notin @([Windows.Automation.ControlType]::DataItem,[Windows.Automation.ControlType]::ListItem)) {
        $row = $walker.GetParent($row)
    }
    $pattern = $null
    if ($row -and !$row.Current.IsOffscreen -and $row.TryGetCurrentPattern([Windows.Automation.SelectionItemPattern]::Pattern, [ref]$pattern)) {
        $selectable++
    }
}
[pscustomobject]@{
    AccessibleElements = $nodes.Count
    FullPaths = $paths
    VisibleSelectablePaths = $selectable
}

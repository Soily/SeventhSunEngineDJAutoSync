Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes

$engine = Get-Process -Name "Engine DJ" |
    Where-Object { $_.MainWindowHandle -ne 0 } |
    Select-Object -First 1

if (-not $engine) {
    throw "Engine DJ window not found."
}

$root = [System.Windows.Automation.AutomationElement]::FromHandle(
    $engine.MainWindowHandle
)

$walker = [System.Windows.Automation.TreeWalker]::RawViewWalker

$report = New-Object System.Collections.Generic.List[string]

function Read-UIElement {
    param($element, [int]$depth = 0)

    if ($null -eq $element -or $depth -gt 30) {
        return
    }

    try {
        $p = $element.Current
        $indent = " " * ($depth * 2)

        $report.Add(
            "$indent Type=$($p.ControlType.ProgrammaticName) | Name=$($p.Name) | Class=$($p.ClassName) | ID=$($p.AutomationId) | Bounds=$($p.BoundingRectangle)"
        )

        $child = $walker.GetFirstChild($element)

        while ($null -ne $child) {
            Read-UIElement $child ($depth + 1)
            $child = $walker.GetNextSibling($child)
        }
    }
    catch {
        $report.Add("ERROR: $_")
    }
}

Read-UIElement $root

$data = Join-Path (Split-Path $PSScriptRoot -Parent) 'data'
New-Item -ItemType Directory -Path $data -Force | Out-Null
$report | Set-Content -LiteralPath (Join-Path $data 'engine-ui-tree.txt') -Encoding UTF8

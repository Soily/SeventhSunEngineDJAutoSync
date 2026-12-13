$ErrorActionPreference = 'Stop'
$refs = @('System.Windows.Forms','System.Drawing','System','UIAutomationClient','UIAutomationTypes','WindowsBase')
Add-Type -AssemblyName $refs
$assemblies = $refs | ForEach-Object { [Reflection.Assembly]::LoadWithPartialName($_).Location }
Add-Type -Path "$PSScriptRoot\..\src\engine_dj_auto_sync\windows\AutoDrop.cs" -ReferencedAssemblies $assemblies
foreach ($scale in @(1,1.25,2)) {
    foreach ($left in @(-1200,0,350)) {
        $sidebar = [Drawing.Rectangle]::new($left,400,240*$scale,500)
        $filter = [Drawing.Rectangle]::new($sidebar.Right-32*$scale,400-32*$scale,32*$scale,32*$scale)
        $point = [SssAutoDrop]::SearchPoint($sidebar,$filter)
        if ($point.X -le $left -or $point.X -ge $filter.Left -or
            $point.Y -ne 400-16*$scale) { throw 'Click outside search area.' }
    }
}
$rejected = $false
try {
    [SssAutoDrop]::SearchPoint($sidebar,[Drawing.Rectangle]::Empty)
} catch [System.Management.Automation.MethodInvocationException] { $rejected = $true }
if (!$rejected) { throw 'Missing filter accepted.' }

# Native compile and geometry test; does not inject input or require Engine DJ.
$ErrorActionPreference='Stop'
$refs=@('System.Windows.Forms','System.Drawing','System','UIAutomationClient','UIAutomationTypes','WindowsBase')
Add-Type -AssemblyName $refs
$assemblies=$refs | ForEach-Object { [Reflection.Assembly]::LoadWithPartialName($_).Location }
Add-Type -Path "$PSScriptRoot\..\src\engine_dj_auto_sync\windows\AutoDrop.cs" -ReferencedAssemblies $assemblies
if ([SssAutoDrop]::AutoSyncInputTag -ne 0x53534153) { throw 'Input marker mismatch.' }
foreach ($origin in @(-1920,0,350)) {
    foreach ($extent in @(1080,1920,3840,7680)) {
        foreach ($offset in @(0,1,[int]($extent/2),($extent-2),($extent-1))) {
            $normalized=[SssAutoDrop]::AbsoluteCoordinate(($origin+$offset),$origin,$extent)
            if ([Math]::Floor($normalized*$extent/65536.0) -ne $offset) { throw 'Incorrect virtual desktop coordinate.' }
        }
    }
}
Write-Host 'PASS: tagged native Windows input compiled; virtual-desktop coordinate mapping verified.'

# Run from the laptop's Remote SSH workspace. No collection removal is requested.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path $PSScriptRoot -Parent)
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -e '.[dev]'
if ($LASTEXITCODE) { throw 'Installation failed.' }
& $python -m pytest -q
if ($LASTEXITCODE) { throw 'Python tests failed.' }
foreach ($script in @('tests\test_playlist_navigation.ps1','tests\test_search_focus.ps1','scripts\Test-NativeSearch.ps1')) {
    Write-Output "Running $script"
    & powershell.exe -STA -NoProfile -ExecutionPolicy Bypass -File $script
    if ($LASTEXITCODE) { throw "Failed: $script" }
}
Write-Output 'Dev05 checks passed. No removal requested.'

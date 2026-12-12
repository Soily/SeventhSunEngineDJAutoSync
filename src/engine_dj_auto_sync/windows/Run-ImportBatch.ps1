param([string]$Database = 'data/compare-library.db', [int]$Limit = 3)
$ErrorActionPreference = 'Stop'
$project = (Get-Location).Path
$python = Join-Path $project '.venv\Scripts\python.exe'
$log = Join-Path $project 'data\import-batch-result.txt'
Set-Content -LiteralPath $log -Value (Get-Date -Format o) -Encoding UTF8
& $python -m engine_dj_auto_sync engine-import --database $Database --limit $Limit 2>&1 | ForEach-Object { Add-Content -LiteralPath $log -Value "$_" -Encoding UTF8 }
$code = $LASTEXITCODE
Add-Content -LiteralPath $log -Value "Exit code: $code" -Encoding UTF8
exit $code

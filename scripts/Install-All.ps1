# Developer setup. Run as the intended Engine DJ user, not as SYSTEM.
param([switch]$NoStart)
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $project
$taskName = 'Seventh Sun - Engine DJ AutoSync'
$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($task -and $task.State -in @('Running','Queued')) {
    throw 'Choose Exit safely from the AutoSync tray and wait until the task is Ready before updating. Do not terminate an active delivery.'
}
$python = Join-Path $project '.venv\Scripts\python.exe'
$versionCheck = 'import sys; sys.exit(0 if sys.version_info >= (3,12) else 1)'
if (-not (Test-Path -LiteralPath $python)) {
    Write-Host 'Creating Python virtual environment...'
    $created = $false
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($selector in @('-3.13','-3.12','-3')) {
            $supported = $false
            try {
                & py $selector -c $versionCheck 2>$null
                $supported = ($LASTEXITCODE -eq 0)
            } catch {
                # An unavailable interpreter selector is not a setup failure.
            }
            if ($supported) {
                & py $selector -m venv .venv
                if ($LASTEXITCODE -ne 0) { throw 'Virtual environment creation failed.' }
                $created = $true
                break
            }
        }
    }
    if (-not $created) {
        if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw 'Install Python 3.12 or newer from python.org, then rerun Install All.' }
        & python -c $versionCheck
        if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 or newer is required.' }
        & python -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Virtual environment creation failed.' }
    }
}
& $python -c $versionCheck
if ($LASTEXITCODE -ne 0) { throw 'The existing virtual environment is unusable or older than Python 3.12. Repair it before continuing.' }
Write-Host 'Installing project and development dependencies...'
& $python -m pip install -e '.[dev]'
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
& $python -m pip check
if ($LASTEXITCODE -ne 0) { throw 'Dependency check failed.' }
$config = Join-Path $project 'config.json'
$music = [Environment]::GetFolderPath('MyMusic')
if (-not $music) { $music = Join-Path $env:USERPROFILE 'Music' }
& $python (Join-Path $PSScriptRoot 'Initialize-LocalConfig.py') --config $config --music-directory $music
if ($LASTEXITCODE -ne 0) { throw 'Local configuration setup failed.' }
& $python (Join-Path $PSScriptRoot 'Configure-AutoSync.py') $config
if ($LASTEXITCODE -ne 0) { throw 'Edit the local config.json and run Install All again. No startup task was changed.' }
& (Join-Path $PSScriptRoot 'Install-AutoSync.ps1') -Config $config -NoStart:$NoStart
& $python -m engine_dj_auto_sync --version
if ($LASTEXITCODE -ne 0) { throw 'Version check failed.' }
Write-Host 'Installation complete. Existing configuration and inventory preserved.'
Write-Host 'Use Status and Log to verify startup. New configurations default to Performance Mode.'
Write-Host 'Windows sign-in, power settings, network credentials and Engine DJ installation are unchanged.'

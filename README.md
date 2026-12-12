# Seventh Sun Engine DJ Auto Sync

An independent open-source utility designed to automatically
synchronize local and network music folders with Engine DJ.

Developed by Seventh Sun Studio.

## Current Features

- Recursive music folder scanning.
- Local folder, network drive and UNC path support.
- Configurable audio file extensions.
- Duplicate file path prevention.
- File metadata detection.
- JSON configuration.
- Rotating application logs.
- Command-line interface.
- VS Code development tasks.
- Automated tests and GitHub Actions.

- Persistent SQLite music inventory.
- Automatic detection of new and changed files.
- File stability tracking.
- Protection against failed network scans.

## Planned Features

- Automatic Engine DJ playlist synchronization.
- Automatic import verification.
- Graphical user interface.
- Windows system tray integration.
- Windows installer and automatic startup.

## Requirements

- Windows 10 or later.
- Python 3.12 or later.
- Engine DJ Desktop for future import integration.

## Development Setup

Open the repository in Visual Studio Code or PowerShell.

    py -3.13 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -e ".[dev]"

## Configuration

Create a local configuration:

    .\.venv\Scripts\python.exe -m engine_dj_auto_sync init-config --folder "C:\Music"

Edit config.json to customize music folders and scanner settings.

## Scan Music Folders

    .\.venv\Scripts\python.exe -m engine_dj_auto_sync scan

The scanner does not copy, modify or import audio files.

## Music Folder Monitoring

Start continuous monitoring:

    .\.venv\Scripts\python.exe -m engine_dj_auto_sync watch

Perform one monitoring scan:

    .\.venv\Scripts\python.exe -m engine_dj_auto_sync watch --once

Show the persistent inventory:

    .\.venv\Scripts\python.exe -m engine_dj_auto_sync status

The inventory is stored locally in data/library.db.
Ready status indicates observed file stability, not a confirmed
Engine DJ import.

Use one monitoring instance per inventory and keep the configured
source folders unchanged while using that inventory.

## VS Code Tasks

- Setup Development Environment
- Install Dependencies
- Run Application
- Run All Tests
- Check Python Syntax
- Show Project Version
- Git Status
- Create Local Configuration
- Scan Music Folders
- Watch Music Folders
- Run Monitoring Scan
- Show Library Status

## Run Tests

    .\.venv\Scripts\python.exe -m pytest -v

## Development Status

Version 0.3.0 - Engine DJ Integration (in development).

Automatic Engine DJ import is not implemented yet.
Current functionality includes persistent music folder monitoring.

## Privacy

Local configuration files, application logs and databases are excluded
from Git. No telemetry is implemented.

## Disclaimer

This independent project is not affiliated with or endorsed by
Denon DJ, Engine DJ or inMusic.

## License

MIT - see LICENSE.

## Engine DJ inspection (Dev03c)

Run on the computer that contains the Engine DJ database:

```powershell
python -m engine_dj_auto_sync engine-inspect --engine-db "C:\path\Engine Library\Database2\m.db" --playlist "NAS Music"
```

Set `engine_databases` and `path_mappings` in local `config.json` as needed.
The VS Code inspection tasks accept a local database path. For a relocated
snapshot use `--library-directory` to specify its original Engine Library directory.
The reader is read-only; comparison is read-only and automatic import is not implemented yet.

## Library comparison (Dev03d)

Run on the Engine DJ computer with configured `engine_databases` (primary first), `path_mappings` and `target_playlist`. Use a consistent inventory snapshot from the NAS scanner if the scanner runs on another computer.

```powershell
python -m engine_dj_auto_sync engine-compare --database data/compare-library.db --queue data/import-queue.json
```

Compare is a dry run. The report lists candidates, not executable import instructions. Existing tracks are matched by canonical path, not filename; playlist membership includes descendants and uses database UUID plus track ID. The primary database defines the target playlist. Folder hints do not create playlists. Pending and removed files are excluded. Live imports can make results stale; recheck after import finishes.

### Integrated import batch (Dev03e.4)

Configure `music_folders` (one or more Windows paths), `target_playlist` (one existing, uniquely named, visible Engine DJ playlist), `engine_databases` (primary first), and optional `path_mappings` (Engine-visible alias `source` to inventory path `target`) in `config.json`. No alias is required for a directly accessible path. `inventory_database` defaults to `data/library.db`; `import_batch_size` defaults to 10. Existing configurations remain valid. `auto_import: false` disables the integrated batch. CLI options can override the inventory path and batch size for testing. Run from the project directory.

`python -m engine_dj_auto_sync engine-import --scan` refreshes the inventory and imports stable missing tracks, up to the configured batch size. Without `--scan`, the existing inventory is used. It must run in an unlocked interactive Windows desktop with Engine DJ open and the configured target visible. Use an interactive scheduled task when initiating from SSH. Do not run the legacy prototype task concurrently. Continuous scheduling is not implemented in this milestone.

Logs: `logs/engine_dj_auto_sync.log`. The request and OCR diagnostics are stored in the `<inventory filename>.import` directory next to the inventory. Known preflight failures retain a prepared request for the next run. Unconfirmed submissions are rechecked on subsequent runs and not blindly repeated; `--retry-unconfirmed` explicitly permits another attempt if the track is still absent. Existing tracks lacking target membership are reported, not reimported. No Engine DJ database writes or custom playlist hierarchy creation are performed. Native import needs Windows; arbitrary real-world source/target combinations, locked desktop and reboot behavior are not yet validated.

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

- Native Engine DJ import, database verification and continuous AutoSync.
- Windows system tray controls and per-user logon startup.

## Planned Features

- Packaged graphical installer and broader production compatibility validation.

## Requirements

- Windows 10 or later.
- Python 3.12 or later.
- Engine DJ Desktop for native import integration.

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

Start continuous AutoSync (requires the interactive Windows desktop for imports):

    .\.venv\Scripts\python.exe -m engine_dj_auto_sync watch

For scan-only monitoring, use `watch --scan-only`. Perform one monitoring scan:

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
The reader and comparison are read-only; native imports are available through the import worker.

## Library comparison (Dev03d)

Run on the Engine DJ computer with configured `engine_databases` (primary first), `path_mappings` and `target_playlist`. Use a consistent inventory snapshot from the NAS scanner if the scanner runs on another computer.

```powershell
python -m engine_dj_auto_sync engine-compare --database data/compare-library.db --queue data/import-queue.json
```

Compare is a dry run. The report lists candidates, not executable import instructions. Existing tracks are matched by canonical path, not filename; playlist membership includes descendants and uses database UUID plus track ID. The primary database defines the target playlist. Folder hints do not create playlists. Pending and removed files are excluded. Live imports can make results stale; recheck after import finishes.

### Integrated import batch (Dev03e.4)

Configure `music_folders` (one or more Windows paths), `target_playlist` (one existing, uniquely named, visible Engine DJ playlist), `engine_databases` (primary first), and optional `path_mappings` (Engine-visible alias `source` to inventory path `target`) in `config.json`. No alias is required for a directly accessible path. `inventory_database` defaults to `data/library.db`; `import_batch_size` defaults to 10. Existing configurations remain valid. `auto_import: false` disables the integrated batch. CLI options can override the inventory path and batch size for testing. Run from the project directory.

`python -m engine_dj_auto_sync engine-import --scan` refreshes the inventory and imports stable missing tracks, up to the configured batch size. Without `--scan`, the existing inventory is used. It must run in an unlocked interactive Windows desktop with Engine DJ open and the configured target visible. Use an interactive scheduled task when initiating from SSH. Do not run the legacy prototype task concurrently. Continuous scheduling is now provided by v0.4.0 (see below).

Logs: `logs/engine_dj_auto_sync.log`. The request and OCR diagnostics are stored in the `<inventory filename>.import` directory next to the inventory. Known preflight failures retain a prepared request for the next run. Unconfirmed submissions are rechecked on subsequent runs and not blindly repeated; `--retry-unconfirmed` explicitly permits another attempt if the track is still absent. Existing tracks lacking target membership are reported, not reimported. No Engine DJ database writes or custom playlist hierarchy creation are performed. Native import needs Windows; arbitrary real-world source/target combinations, locked desktop and reboot behavior are not yet validated.


## Continuous AutoSync and Windows tray (v0.4.0)

### One-time setup

Install in the existing virtual environment, then edit `config.json` once. All source folders,
path mappings, database paths, target playlist, scan interval, stability interval and batch size
are taken from that file. Multiple source folders can feed one existing uniquely named target
playlist per configuration. No separate settings file is required. Paths relative to the project
are resolved from the working directory. Keep the primary Engine DJ database first.

New optional settings:

- `startup_mode`: `performance` (default), `automatic`, or `paused`. This is the initial mode
  only; the most recently selected mode is persisted separately as operational state next to the inventory.
- `minimum_idle_seconds`: 5 by default. A keyboard/mouse idle check is a convenience, **not**
  a detector of controller activity or live performance. Set to 0 to disable the idle delay.
- `engine_executable`: optional absolute path to Engine DJ.exe. If set, tray startup attempts to
  launch it once if not running in the same session. Leave empty when an existing Engine DJ autostart
  is already configured. Never configure two independent Engine DJ startup mechanisms.

```powershell
.\.venv\Scripts\python.exe -m pip install -e .
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Install-AutoSync.ps1
```

The setup registers a per-user interactive logon task, starts the tray, and does not change Windows
passwords, autologon, network, power or RDP settings. The optional `-InventoryDatabase` parameter
updates only that setting in the existing config (for reuse of a validated inventory); `-Mode automatic`
explicitly selects automatic operation. `-NoStart` registers without launching. Do not start legacy
probe or finite batch tasks concurrently. Use the same user account for Engine DJ and AutoSync.

### Operation

- **Automatic Sync:** scan, stabilize, compare, import and verify in bounded batches. Recheck on
  subsequent cycles, including after a source outage or a known preflight failure. No manual start per batch.
- **Performance Mode:** continue scanning but never begin a new native delivery. Before DJing, select
  it and wait until Show status no longer reports `importing`. A previously started delivery/verification
  finishes rather than being interrupted mid-drag. The scanner can still use CPU/network resources;
  use Paused if you want no AutoSync scanning activity. Engine DJ's own ongoing analysis is not controlled.
- **Paused:** no new scans or imports; finish an existing operation first.
- **Exit safely:** finish the current operation and close the tray. Logon startup remains configured.

Mode and status can also be requested through SSH:

```powershell
.\.venv\Scripts\python.exe -m engine_dj_auto_sync sync-mode performance
.\.venv\Scripts\python.exe -m engine_dj_auto_sync sync-status
.\.venv\Scripts\python.exe -m engine_dj_auto_sync sync-mode automatic
```

`sync-status` shows the requested mode and last published state/timestamp; verify that the startup
task is still running when interpreting an old status. The tray provides the same modes, status,
configuration file and log access. Changes to static `config.json` settings require restarting the tray.
The runtime mode/status and durable request are stored beside the inventory, not in Git.

### Windows desktop and live sets

The native GUI import requires Engine DJ running with the target playlist visible in an active,
unlocked interactive desktop. A logged-off computer cannot perform GUI imports. A locked/disconnected
session or recent keyboard/mouse input defers new deliveries; the monitor can continue while logged on.
A normal RDP disconnect may make the desktop unavailable; the tested console handover (`tscon ... /dest:console`)
is a separate administrative action and leaves the physical desktop unlocked. AutoSync never runs that action.
An optional Windows automatic login can be configured independently by the owner using Microsoft's
[Sysinternals Autologon](https://learn.microsoft.com/en-us/sysinternals/downloads/autologon).
This leaves the desktop accessible locally and the stored credentials recoverable by administrators;
no credentials are accepted or stored by AutoSync. With autologon disabled, the user must log in once.
Keep the laptop awake; operation with lid closed, monitor off, automatic login and after reboot needs
real-world validation. The importer does not run in standby. No automatic detection of Denon controller
playback is claimed; explicitly select Performance Mode or Paused before a set.

### Recovery

Known failures before native delivery are retried on subsequent cycles. An unconfirmed delivery is
rechecked without resending; if it remains absent, the tray offers an explicitly confirmed retry
(or the existing `engine-import --retry-unconfirmed` command when the continuous worker is stopped).
Database writes are never used. The existing target must be visible and uniquely recognizable by OCR;
this release does not create playlist hierarchies. Existing tracks without membership remain reported,
not reimported. Native desktop integration, tray startup and the logon task are pending Windows validation.

Remove autostart after exiting the tray safely:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Uninstall-AutoSync.ps1
```

This removes only the registered AutoSync task, not configuration, music or databases.


### VS Code status-bar controls

Use the DJ laptop workspace via Remote SSH (the same account and project directory as the registered tray task).
The status-bar extension displays Run, Status, Log, Auto, Perf, Pause, DB, Playlist, Compare, Tests and Git.
Run starts the existing interactive logon task only if ready; it preserves the requested mode. Status shows the
scheduled task, runtime snapshot and inventory counts. Log follows the existing log without starting another
scanner; Ctrl+C closes the viewer only. Auto/Perf/Pause request modes; verify Status before starting a DJ set.
DB, Playlist and Compare use config.json and are read-only against Engine DJ. Compare is a live snapshot, not
an import command. Tests runs pytest and the Dev03e2 prototype tests. Git displays the working tree status.
The legacy direct Scan/Watch tasks are deliberately no longer exposed: AutoSync already scans on its configured
interval, and SSH may lack NAS access. The CLI diagnostic commands remain available. Setup, dependency install,
configuration initialization, version/syntax checks, full playlist listing and logon install/removal remain in
Tasks: Run Task. Restart the tray safely after changing static config settings; this task-only update needs no
tray restart. Do not start legacy probe/batch tasks alongside continuous AutoSync.

### Folder hierarchy synchronization (v0.4.0)

AutoSync uses the real directory tree, not artist/album tags. The configured
`target_playlist` is the primary Engine collection anchor; each source folder
can optionally map to an **existing** relative playlist path beneath that anchor.
For example, to keep a preexisting imported wrapper playlist:

```json
{
  "music_folders": ["D:\\Music", "E:\\Music"],
  "target_playlist": "My Library",
  "source_playlist_paths": {
    "D:\\Music": ["First Source"],
    "E:\\Music": ["Second Source"]
  }
}
```

Without a mapping, files and directory playlists are placed relative to the
configured target itself. Existing wrapper playlists must be specified explicitly;
AutoSync does not guess. Configured prefixes must exist. Sources can share a
prefix; identical relative folder paths then share the same playlist. For nested
source roots, the most specific configured root determines each file's destination.
Restart AutoSync after changing configuration.

The Compare task now shows missing folders, missing tracks, missing direct
memberships and conflicts as well as the previous library statistics. For a
read-only detailed plan, run `python -m engine_dj_auto_sync engine-compare --hierarchy`.
The planner sends a complete stable missing directory natively to its existing
parent, and sends individual missing tracks/memberships to an already existing
playlist. The physical folder contents and timestamps are rechecked before delivery.
All planned tracks must be verified in the exact destination playlist; a root
membership alone is not sufficient. The folder is one indivisible native delivery
and may exceed `import_batch_size`. Pending files defer delivery of their containing
new subtree. Existing playlist entries and unrelated playlists are not deleted.
Root membership may remain in addition to the correct child membership.

Native navigation uses the observed Qt sidebar, OCR, exact names and Windows
scroll/expand actions. Identical names require a verifiable ancestor and child
indentation/viewport continuity; an unreadable or ambiguous path is deferred, not
guessed. Native navigation and folder drop need live Windows validation. Keep the
local interactive desktop unlocked, with Engine DJ's playlist tree available;
use Performance or Pause and confirm that the current delivery has finished before
performing. An uncertain native delivery is retained and rechecked, not blindly
repeated. Explicit retry replans from current database state rather than recreating
an already existing folder. No Engine DJ database writes or physical file moves.

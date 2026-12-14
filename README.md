# Seventh Sun Engine DJ AutoSync

A desktop companion with native Windows imports and experimental macOS imports for Engine DJ Desktop that monitors local and network music folders, reconciles the library and imports new audio through Engine DJ's native interface. It mirrors directory structure beneath an existing target playlist without directly writing to Engine DJ databases or moving source files.

[Version 0.6.1 release notes](ReleaseNotes/v0.6.1.md) · Independent software by Seventh Sun Studio.

Read the [User Guide](src/engine_dj_auto_sync/User-Guide.txt) for installation,
setup and a first sync with a test folder. In VS Code, choose **Tasks: Run Task
→ Show User Guide**. In the installed app, **User Guide** is available in setup,
Settings and the tray menu.

**Before enabling Automatic Sync**, back up your Engine DJ library and review
**Settings → Removal**. AutoSync can by default remove missing tracks it has
imported from the Collection after a 60-second grace period. This can affect
all playlists containing those tracks. Windows automation depends on the
Engine DJ version, language and display setup.

## Install on Windows x64

Run the Windows x64 Setup executable. It installs per user and bundles Python
and the application dependencies. Choose **Start AutoSync at Windows sign-in**
if you want the tray to start automatically after setup. Open AutoSync from
Start to run the first-use wizard and select your existing Engine DJ playlist.

The installed app stores its configuration and inventory under
`%LOCALAPPDATA%\SeventhSunStudio\EngineDJAutoSync\profile`. This is a separate
profile from a development checkout. Uninstall from Windows Installed Apps.
The profile stays available for reinstalling or for manual backup.

### Build the installer

Open the Git checkout in VS Code on Windows and use Python 3.12 or newer.
Run **Build Installer** from **Tasks: Run Task** to create the setup
executable in `dist/`. The task uses an installed NSIS compiler if available.
Otherwise it downloads and verifies portable NSIS in `build/windows-installer/`
on the first build and reuses it on subsequent builds.

Run **Test Installer** on the local Windows desktop. It builds from
the current checkout, opens the setup wizard and checks that the installed
version can start Qt and load the bundled runtime. To validate Engine DJ
integration, open the installed version, select a disposable music folder and
playlist, and test a sync cycle. Sign out and back in to check optional
autostart. Uninstall from **Installed apps** to check removal.

The same build entry point is available at the command line.
`python packaging/windows/build.py --makensis <path-to-makensis>`.

### macOS

Open your existing checkout in VS Code locally or via Remote SSH. Run
**Install All** to prepare the workspace's `.venv` and install the development
dependencies. Open **AutoSync Dashboard** from the logged-in Mac desktop to
configure mounted music folders. In Remote SSH, **Run Application** starts
the monitor in the task terminal and **Status**, **Log**, **Perf** and **Pause**
control or inspect that worker. Use one worker per inventory.

The common VS Code entry point is `scripts/autosync_tasks.py`. Use
`python3 scripts/autosync_tasks.py --help` or
`py -3 scripts/autosync_tasks.py --help` to access the same actions from a
terminal. Windows tasks delegate to the existing native scripts.

On macOS, the comparison task checks local paths and playlist membership
read-only. Screen capture requires an interactive desktop and the applicable
macOS permission. The optional autostart task installs a per-user LaunchAgent
for the next login. Removing the login item leaves an already running session
available to exit safely. Running the Windows installer requires Windows.

#### macOS installer

On macOS 14 or newer, install the package for your Mac and open **Seventh Sun
Engine DJ AutoSync** from **Applications**. Set up your library and check the
preview first. When you enable Automatic Sync, the dashboard reports which
permission is needed before affecting Engine DJ. See the User Guide for
Accessibility, Screen Recording, and System Events access. The package includes
Python, Qt, and the compiled Vision helper. The installer displays the user
notice and open-source information. The installed license texts are in
`Contents/Resources/licenses` inside the app bundle.

The installed app stores its configuration, inventory, and logs in
`~/Library/Application Support/Seventh Sun Studio/Engine DJ AutoSync`.
Review the initial library comparison in Performance Mode before enabling
Automatic Sync.

On the Mac, run the same VS Code task **Build Installer** to build a test
package into `dist/`. The task uses a separate build environment and requires
native Python 3.12 or newer and the Xcode command-line tools. **Test Installer**
builds the package, opens macOS Installer, and checks the installed version and
runtime when you close Installer. To test permissions, open the installed app
from Applications and try Automatic Sync with a test library. The equivalent
build commands are:

```sh
python3.13 -m venv .venv-macos-package
./.venv-macos-package/bin/python -m pip install -r packaging/macos/requirements.txt
./.venv-macos-package/bin/python packaging/macos/build.py
```

Both tasks automatically sign the app when the Mac has one distinct
**Developer ID Application** identity. If it has several, select one with
`AUTOSYNC_MAC_APP_IDENTITY` or the builder's `--app-identity` option. Use the
same signing team across upgrades so macOS can recognize the new copy.
If macOS cannot access the signing key, an interactive task terminal prompts
you to unlock the keychain before the build. Enter the password in the macOS
prompt in that terminal.
The **macOS Installer** GitHub Actions workflow builds test packages for both
architectures. For public distribution, use `--installer-identity` and
`--notary-profile` to sign and notarize the package. Packages are written to
`dist/`.

#### Automatic Sync on macOS (development build)

Set Settings → Engine DJ → Application to the installed Engine DJ.app bundle
(use Auto-detect if necessary). AutoSync requests its launch when the desktop
worker starts, including at login through the LaunchAgent. An empty Application
setting keeps manual startup. Launch Services reuses an existing application
instance; no process is terminated. Windows rendering and display options do
not apply to macOS. Expand Collection and leave the destination visible.
From the project root in the local Mac Terminal, run
`./.venv/bin/python -m engine_dj_auto_sync gui`. In System Settings → Privacy
& Security, grant Accessibility and Screen & System Audio Recording to the
actual AutoSync/Python application when needed. A LaunchAgent starts Python
directly, so Terminal permissions alone may not cover it. Allow System Events
automation and access to monitored removable volumes if prompted. Restart
AutoSync if required after granting permissions. No Full Disk Access is
required for ordinary monitored folders. The Vision helper requires the Swift toolchain.
SSH sessions can inspect status or change mode. Run the import worker locally.

Check Preview in Performance Mode, then select Automatic Sync. Keep the
English Collection heading visible in the left sidebar. Both import and
managed move removal can expand visible, verified ancestors to reveal a
unique destination or original playlist, including after a login restart.
The worker re-reads the sidebar after each disclosure click. It does not
scroll an off-screen branch or guess at ambiguous playlist names. It
activates Engine DJ and uses the pointer for a copy-only drag. Leave the
desktop idle during a drop.

The shared planner submits a complete stable missing folder or a single
track to an existing playlist. A separate Qt process checks the sidebar
again before dragging. Engine database membership confirms success even
if Qt reports IgnoreAction. Unconfirmed submissions stay pending across
restarts. Review Preview and Engine DJ before requesting any explicit retry.
Performance Mode monitors only. The standalone mac_drop.py probe remains
available for diagnostics and is not required by Automatic Sync.

#### macOS Collection removal (experimental)

Review Settings → Removal before enabling Automatic Sync. This also applies
to an existing configuration with removal enabled. Removing a missing managed
track from Collection affects every playlist that uses it. No source file
is deleted. Keep move detection enabled. For moves and renames within one source, AutoSync verifies the replacement's
exact direct membership before removing the old managed record from Collection.
This removes all playlist references to that missing record, including links
outside the mirrored playlist tree. The replacement and source audio are retained.
When the original playlist is available, both native backends use its verified
row to invoke Remove from Collection. Previously queued orphan cleanup remains
available. On macOS, the menu is isolated from changes in the captured screen,
including menus opening above or to the left of the clicked row.
No extra path or filename column is required on macOS. A visible title ending
in an ellipsis is accepted only when its prefix identifies exactly one full
caption in the read-only database scope of the selected playlist or Collection,
and all expected rows are visible. Ambiguous abbreviations are deferred rather
than guessed. Widen the Title column if needed.
For duplicate titles, every missing entry must be queued for the same verified
replacement. One matching live entry is allowed only if its ID, path and size
match that replacement. AutoSync distinguishes same-name rows using the context menu.
It closes the current track's menu without invoking a command. For a missing
file it checks the menu layout and selects only Remove from Collection.
If menu verification fails, automatic imports continue. Close the menu and choose Run cycle now to retry removal.
AutoSync checks which ID disappeared after each removal.

Test with a disposable managed track first. Leave the file in place, select
Performance Mode and clear the Engine DJ search. Use the English interface,
with Title followed by Artist and the unique title visible in Collection
(either complete or unambiguously abbreviated).
In the local Mac Terminal, from the checkout, run:

```sh
./.venv/bin/python -m engine_dj_auto_sync.macos.removal "$HOME/Music/Test/Genre/example.aif"
```

This probe selects the row and opens the context menu. It never requests
removal. Press Escape afterwards. The automatic worker uses the same checks
and only invokes the exact Remove from Collection command on a newly visible
menu after verifying identity, source absence, scan and mode again. It cannot
scroll or search for hidden tracks. Review confirmation dialogs manually.
The worker checks the database for absence before retiring ownership and
never repeats an unconfirmed submission automatically.

## Local drives and monitors

On Windows, keep the playlist database first. Setup and the worker also look for
`\Engine Library\Database2\m.db` on each local source drive. The worker checks
again during verification, including after a folder import. Explicitly configure
any additional libraries on network shares. An already submitted import can be
confirmed when a secondary database is added, provided its exact membership,
source and primary target still match. A database discovered after submission
cannot establish that AutoSync created the track from the old request alone.
The subsequent scope check independently registers exact, verified source and
playlist identities.

Use any single monitor for the visible Engine DJ window. Other applications
can run on other monitors. Keep the window stable during native actions.
With multiple displays the worker preserves the Windows resolution layout.

## Desktop dashboard

From the repository root, exit any previous tray version safely and run
`python -m pip install -e ".[dev]"` in your virtual environment. Existing installations keep their
local configuration. With missing configuration or no music sources, the GUI
opens the setup assistant. Use mounted paths on macOS.
Run `python -m engine_dj_auto_sync gui` or the VS Code **AutoSync Dashboard** task.
Keep the same working directory as your previous setup for relative inventory paths.

Open **Settings** to edit sources, playlist prefixes, database priority,
Windows path aliases, scan behavior and startup options. Double-click cells to
edit. Check folders and select an existing playlist from the primary database.
**Save and restart worker** finishes the current operation before reloading.
With the same inventory the last requested operating mode remains in effect.
An explicit CLI `--database` override still takes priority. A running Engine DJ
process must be restarted to change its rendering backend.

For Windows SSH sessions run
`powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Open-Dashboard.ps1`
in the project directory. This uses the existing interactive task and requires
its user to be logged in. It may start the worker in the last requested mode.
Direct GUI and tray starts in session 0 fail before acquiring the desktop lock.
A request acknowledgement means the desktop process received it. View the
dashboard in the corresponding interactive desktop or RDP session.

The dashboard and tray share the requested mode and worker. Opening the dashboard
again requests the existing window. Closing hides it when a tray is available.
Without a tray, closing stops the worker safely. **Run cycle now** uses the
selected mode and may import in Automatic Sync. Check the actual operation
before performing. A mode change does not cancel an in-flight delivery.

Stable files are inventory entries, not verified Engine DJ memberships.
**Managed missing** counts verified source/playlist identities whose paths have
disappeared from a complete scan. With removal enabled, existing stable tracks
that already match their exact destination playlist are also managed. Earlier
missing paths can be recovered from stable inventory history if the exact old
identity, byte count and original direct playlist membership are still present
and the configured source is accessible. The removal grace period starts at
registration for recovered missing paths. Foreign and unobserved tracks are not
adopted. A move, a filter change or an empty mount point can also hide a path.
**Before upgrading a live installation**, select Performance Mode, wait for
the current operation to end and exit safely. Back up the Engine DJ library.

### Collection removal and monitoring

**Settings → Removal** defaults to enabled with a 60-second grace period
and move detection. This also applies to an existing configuration without
these fields. Set `remove_missing` to false to monitor only missing records
while continuing imports. Native removal runs in Automatic Sync with automatic
import enabled, after a complete scan and successful import check. It requires
an idle interactive desktop and the same primary library, root playlist and
managed track identity. It submits at most one removal command per cycle,
which may cover a complete playlist branch.
Collection removal can affect every playlist referencing that track.

For a deleted directory whose entire mirrored playlist branch contains only verified
managed missing tracks, AutoSync groups all track identities independently of their
captions. It selects the complete playlist (including descendants), submits one
Remove from Collection command and verifies every Track and PlaylistEntity identity
across configured libraries. Only then does it remove the verified empty playlist
branch. If the directory still exists, a complete missing group can be removed while
retaining the playlist. Both operations are journaled before submission; unconfirmed
commands are not blindly repeated. Live or unmanaged branch members prevent group
selection. On macOS the target must be visible after expanding its ancestors and
unambiguous; individual deletion uses the original verified playlist scope where
available. Mixed playlists still use individual removal; duplicate captions within
that scope may require review. Native group delivery needs desktop validation.

For individual removal on Windows the worker searches by unique title. For Qt views without an
accessible edit, it uses the library filter as a position reference. It checks
the search text and single-result Collection footer. The database check rejects
other tracks matching the title in their title, filename, artist or path.
A menu command must be stable across two
reads. Windows text recognition reads the footer, navigation and menu labels.
Track text is never inferred from pixels. Accessible rows must match the path when exposed,
or the exact title and filename. Both paths recheck the mode and source.
A submitted command is verified against Track and PlaylistEntity before clearing
the managed record. Unconfirmed attempts require review and are never blindly repeated.

### Windows integration check

Use Performance mode with the English Collection visible, an empty search field
and no active decks. Run `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Test-Dev05.ps1` via VS Code
Remote SSH. It updates the editable installation, runs tests and launches the
probe via the existing local Invoke-InteractiveDiagnostic.ps1 helper. The probe
can change selection and clipboard contents and open the menu. It never requests
removal. The worker and probe require an idle interactive desktop. Keep other
applications away from the foreground. The fallback replaces the current search
and clears its own query when verified. The Windows clipboard may retain the search title.
A single Qt result does not independently prove its track ID. Validate this with a missing disposable file before enabling unattended use.
The PowerShell diagnostic requires Windows.

Review **Library & monitoring → Preview** before testing a disposable track
in an isolated collection. Import it through AutoSync, wait for verification,
then move the source outside the test folder. Keep another file in the folder.
After the delay check Activity, the collection and all affected playlists.
Unconfirmed native actions are rechecked without automatic resubmission.
On Windows, for a move within one source, AutoSync checks for one stable destination with the
same byte count and modification time. A rename also requires an unchanged
extension, a unique old/new pair in one scan, distinct database identities and
an exclusive old filename match in the playlist. After the grace period it
verifies the new direct membership and searches inside the old playlist.
A recovered historical missing path can use a unique, later verified replacement
with matching size and modification time, even if its move was not journalled
in one scan. The worker selects only Remove from Collection after verifying the original
track and replacement again. Success requires the old Track and all PlaylistEntity
references to disappear and the replacement membership to remain correct.
Unconfirmed clicks are never automatically repeated.
Offline libraries cannot be checked. Keep all relevant libraries connected.

For earlier builds that released ownership after playlist cleanup, exit AutoSync
and run the following from the configured project directory with absolute paths
in chronological order. The last argument is the current managed file.

```sh
python -m engine_dj_auto_sync.move_review OLD_PATH INTERMEDIATE_PATH CURRENT_PATH
```

Omit intermediate paths for a single move. Review checks inventory history,
current ownership and playlist references. It never clicks in Engine DJ.
Previous versions only recorded the destination in Activity, so check the
reported former paths and IDs yourself. To schedule those specific paths,
select Performance Mode, exit AutoSync, then repeat with `--queue`. Automatic
Sync processes the queue with the same live safeguards as new moves.
This does not preserve cue points by relocating tracks or remove empty playlists.
No source files or Engine DJ database rows are directly modified by AutoSync.

Library shows inventory state. Preview uses the Windows import planner and
lists managed missing records. The activity page shows the latest 2,000 events.
The log viewer follows the latest 256 KiB. Diagnostic JSON exports aggregate
checks only. Never publish raw logs, local inventories or screenshots.
Selecting a playlist in Settings saves its database UUID and ID. Select again
after switching libraries. A typed name requires a unique match.

The development setup and native import instructions below apply to Windows.


## Track OCR diagnostic (Windows)

Run the diagnostic from the project root on the DJ computer.
The SSH diagnostic uses the locally installed `scripts/Invoke-InteractiveDiagnostic.ps1`
helper and the existing virtual environment. For a direct interactive desktop run,
use `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Test-TrackRecognition.ps1`.
Leave the Engine DJ library visible on one screen with no overlay. The diagnostic
uses the existing Windows UI anchors and OCR language pack. Run Engine DJ at the
same privilege level as the interactive diagnostic. It does not start AutoSync.

The script reads the visible table and configured Engine databases. It groups word
positions under English column headers. Unrecognized headers appear as other.
It reports aggregate counts and row numbers without printing raw OCR or library
paths. Temporary picture and word files are removed on normal completion and
handled errors. A forced termination may leave temporary files.

- full-path and directory+file indicate a unique path match in the configured
  libraries. Only those matches are checked for presence under configured roots.
- candidate means a single metadata or partial match. ambiguous means multiple
  compatible tracks. conflict means cells disagree or OCR failed on some fields.
- missing-at-path means a file lookup failed while the root was reachable. It does
  not prove deletion. DB available is the separately stored Engine DJ flag.
- A row number is an OCR group, not a clickable object. No result triggers any
  worker action. This diagnostic never navigates, imports, selects or removes.

### Reading OCR evidence

Each field shows its own database hit count. Text matches ignore case and spaces.
Clip matches handle visible ellipses. Loose matches ignore punctuation, and prefix
matches allow lost truncation markers. The latter two affect advisory hints only.
A hint requires evidence from at least two fields, including Directory or Filename.
Directory, filename, title and artist have descending weights. Single means one
highest scoring candidate, tie means several and none means insufficient evidence.
Support counts contributing fields. The strict result is reported separately.
A conflict can have a suggestion without a verified match. Nothing is selected.
A near Directory hint tolerates one OCR error in a path prefix of at least 12
alphanumeric characters among filename or title candidates. Any visible suffix
must still match after punctuation removal. Unmatched cells report alphanumeric
length and separator count without displaying private paths.

## Quick start (development installation)

### Prerequisites

- Windows with Engine DJ Desktop installed and launched at least once under the Windows account that will run AutoSync. Create a uniquely named target playlist in the intended primary Engine DJ library.
- Python 3.12 or newer (3.12 and 3.13 are the project's CI targets), Git and an internet connection to install Python packages. Download Python from [python.org](https://www.python.org/downloads/windows/) if needed.
- Access to your music folders and Engine DJ database files under that account. For network shares, configure access in Windows before setup; never place network credentials in the repository or config.
- An active, unlocked interactive Windows desktop for native imports, with a working display and Windows OCR language support. VS Code is optional; the status-bar controls use the [Tasks extension](https://marketplace.visualstudio.com/items?itemName=actboy168.tasks).

### 1. Get the source

Clone this repository using its GitHub Code button, then open the cloned directory in VS Code or a PowerShell terminal. On a dedicated DJ computer, install there, not on the computer from which you control it remotely. The Windows account used to install the task must be the one that runs Engine DJ. No fixed drive or installation directory is required.

### 2. Run Install All

In VS Code, choose **Tasks: Run Task → Install All** (or the **Install All** status-bar task). Alternatively, run this from the repository root:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Install-All.ps1
```

This development setup creates or reuses `.venv`, installs the editable package and development dependencies, checks dependencies, initializes `config.json` if absent, validates required configuration fields, and registers the per-user interactive logon task. It attempts to detect the Engine DJ executable in common installation directories and the primary database in the Windows Music folder. The first run prompts for local source folders, an existing target playlist, and database paths. Enter each source/database separately and press Enter on an empty line to finish. If detection fails, enter the actual path. No credentials are requested.

Existing configuration and inventory are preserved on reruns, as is the previously requested mode. Exit AutoSync safely from its tray first if it is running; the installer will not interrupt an import. Use `-NoStart` to register startup without launching immediately. If setup reports missing configuration, edit `config.json` and rerun. Install All does not install Engine DJ or Python itself or change Windows security, power, network, or sign-in settings.

### 3. Review your local configuration

`config.json` is the only application configuration. `config.example.json` documents defaults and is safe to commit; your actual `config.json` is ignored. Never copy a real configuration, database, log, screenshot, OCR output, credential or library export into Git.

Example (fictional local paths; replace them with your own existing paths and playlist):

```json
{
    "music_folders": ["D:\\ExampleMusic"],
    "target_playlist": "My Music Library",
    "engine_databases": ["C:\\Users\\ExampleUser\\Music\\Engine Library\\Database2\\m.db"],
    "inventory_database": "data/library.db",
    "startup_mode": "performance",
    "engine_executable": "C:\\Program Files\\Engine DJ\\Engine DJ.exe"
}
```

For SMB use UNC paths, such as `\\\\example-server\\share\\Music` in JSON. Confirm that the paths are accessible in the actual Engine DJ desktop session. SSH access can differ from desktop access (Windows credential delegation); do not run a second scanner from SSH to work around this.

| Setting | Purpose |
| --- | --- |
| `music_folders` | One or more actual local or UNC source folders. |
| `target_playlist` | Existing uniquely identifiable root playlist in the primary Engine DJ database. |
| `engine_databases` | Ordered list of `m.db` paths. First is the primary target library; additional databases may provide track references. |
| `path_mappings` | Map aliases recorded by Engine DJ to the equivalent monitored source paths. |
| `source_playlist_paths` | Optional existing playlist prefix per configured source folder (relative to target). |
| `inventory_database` | AutoSync's own persistent SQLite inventory, not Engine DJ's database. Reuse it for updates. |
| `scan_interval_seconds`, `file_stability_seconds` | Scan interval and unchanged-file interval before a nonempty audio file is ready. |
| `recursive`, `audio_extensions` | Directory recursion and supported file extensions. |
| `auto_import`, `import_batch_size` | Enable native import and bound batches; a complete missing subtree can exceed the batch size. |
| `startup_mode`, `minimum_idle_seconds` | Initial mode and keyboard/mouse idle threshold. Previously requested mode persists. |
| `engine_executable` | Optional Windows executable or macOS .app bundle to start Engine DJ; empty means manual/external launch. |
| `engine_render_backend`, `display_resolution` | Optional process-local software rendering and display mode. Defaults preserve existing behavior. |

For example, if Engine DJ uses a local alias for a network share, use the same path mapping consistently:

```json
{
    "music_folders": ["\\\\example-server\\share\\Music"],
    "path_mappings": [
        {"source": "X:\\Music", "target": "\\\\example-server\\share\\Music"}
    ],
    "source_playlist_paths": {
        "\\\\example-server\\share\\Music": ["Existing Source Folder"]
    }
}
```

These are example fragments, not complete replacement configurations. The alias must actually exist and point to the same files. The prefix playlist must already exist beneath the target; omit `source_playlist_paths` to use the target directly. Static configuration changes require a safe tray exit and restart.

### 4. Verify before enabling automatic imports

Start Engine DJ if not configured for integrated startup. Use **Run** if the scheduled task is not already running. New installations start in Performance Mode, which scans without initiating imports. Wait for a successful scan in **Log**, inspect **DB**, **Playlist** and **Compare**, and verify the source paths, database order and target. Correct any configuration problems before proceeding. After allowing the stability interval and another scan, use **Auto** or the tray's Automatic Sync option and test with a small new music folder. Do not interact with Engine DJ during native delivery.

## Operation

The Windows tray and the VS Code tasks control the same continuous worker:

| Control | Function |
| --- | --- |
| Install All | Development setup/update. |
| Run | Start the existing interactive task if not running; preserve mode. |
| Status | Scheduled task status, runtime snapshot and inventory counts. |
| Log | Follow the log; Ctrl+C closes only the viewer. Reopen after log rotation if needed. |
| Screen | Capture the interactive desktop in ignored `data/desktop-screenshot.png`. |
| Auto | Scan, compare, import and verify new stable files and missing assignments. |
| Perf | Continue scanning; do not begin new imports. |
| Pause | Stop new scans/imports; finish current operation first. |
| DB / Playlist / Compare | Read-only Engine DJ inspection and library comparison. |
| Tests / Git | Run automated tests / show working tree status. |

Before DJing, select Performance Mode or Pause and confirm that the current operation has finished. Performance Mode still scans and can consume CPU/network resources; Pause avoids new scans. AutoSync does not detect controller playback or control Engine DJ's own analysis. Tray **Exit safely** finishes current work and exits without removing the logon task.

Native folder delivery creates missing subtrees; individual file delivery repairs missing direct memberships in existing playlists. Every delivery is verified against the read-only Engine DJ database. Imports preserve unrelated playlists, root memberships and source music. Ambiguous OCR/playlist paths, pending files and conflicting database entries are deferred. Failed preflight operations can be retried on later cycles. Unconfirmed delivery is rechecked rather than blindly repeated; use the explicit tray retry only after reviewing the comparison.

## Optional unattended Windows operation

A scheduled task runs in the configured user's interactive session at logon. It cannot perform GUI imports while Windows is logged off, locked or asleep. For a dedicated, physically secured computer only:

1. Configure Windows automatic sign-in separately if unattended startup is required. Microsoft's [Sysinternals Autologon](https://learn.microsoft.com/en-us/sysinternals/downloads/autologon) is one option. Enter credentials only in the official application. Automatic sign-in leaves the desktop accessible locally, and administrators can recover the stored credentials. Do not enable it on an unsecured or shared computer.
2. If using a closed laptop, independently configure supported AC power/lid settings so Windows remains awake, with adequate ventilation. Test on your hardware. AutoSync does not change Windows power or locking policies.
3. Set `engine_executable` to your actual executable. Disable any redundant, separately configured Engine DJ autostart when using integrated startup. The existing Engine DJ process is never killed by AutoSync.
4. If Qt fails to render with the lid closed, try `"engine_render_backend": "software"` and `"display_resolution": [1920, 1080]` in the local config. Only supported display modes are applied; defaults are `"default"` and `null`. Software rendering applies to the next Engine DJ launch and may affect performance and waveforms; test playback separately.
5. Shut down and restart (Wake-on-LAN if supported and configured separately). Without opening RDP or manually starting programs, use Status, Log and Screen to verify automatic sign-in, task startup, rendering, scan and hierarchy comparison.

The closed-lid, Wake-on-LAN cold-start sequence has been validated on one Windows system with Engine DJ 5.4.0, software rendering and a supported 1920 × 1080 desktop. Other hardware/configurations are not guaranteed. Wake-on-LAN is a computer/network feature, not implemented by AutoSync. SSH is suitable for remote status and control; native imports still occur in the local interactive session. RDP disconnect may leave that session locked or unavailable. Where appropriate, an authenticated administrator can hand an RDP session back to the local console using Windows `tscon`; this is not performed automatically by AutoSync.

## CLI and troubleshooting

Run commands from the repository root using the installed virtual environment:

```powershell
.\.venv\Scripts\python.exe -m engine_dj_auto_sync --help
.\.venv\Scripts\python.exe -m engine_dj_auto_sync sync-status
.\.venv\Scripts\python.exe -m engine_dj_auto_sync engine-inspect --list-playlists
.\.venv\Scripts\python.exe -m engine_dj_auto_sync engine-compare --hierarchy
.\.venv\Scripts\python.exe -m engine_dj_auto_sync sync-mode performance
```

The finite `scan`, `watch` and `engine-import` commands remain available for independent diagnostics. Do not run competing scanners or native import workers against the same inventory while continuous AutoSync is running. Native import requires the intended interactive session, not a noninteractive SSH process.

- Task `Ready` after reboot: check `quser`, the task's logon trigger, and whether the intended account has signed in. Old runtime snapshots are not evidence of a current worker.
- Missing network files: confirm permissions and the exact local/UNC path in the interactive account. Failed scans do not mark the library removed.
- Blank screenshot or OCR failure: verify the rendered desktop, Engine DJ foreground window, resolution and Windows OCR language. Keep the desktop unlocked. Use Screen only for local diagnostics; screenshots and OCR may contain private information.
- Incorrect playlist hierarchy: check the exact target and configured source prefixes, primary database order and aliases. Do not delete playlists or reimport a folder blindly.
- Pending files: zero-length files and files still changing are not ready. Compare after the stability window and another successful scan.
- Import uncertain: inspect logs and compare before using explicit retry. The importer does not directly edit Engine DJ database records.

## Updates, removal and development tests

Exit AutoSync safely, update the source using Git, then rerun Install All. Existing `config.json`, mode and inventory data are preserved. To remove the logon task, exit safely and run:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Uninstall-AutoSync.ps1
```

This removes only the AutoSync task; it does not delete music, configuration, libraries, or the virtual environment. If separately enabled, disable Windows Autologon through the official tool when it is no longer needed.

Use the **Tests** task, or:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\test_playlist_navigation.ps1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\test_search_focus.ps1
```

On macOS, the same **Tests** task runs the Python suite using `.venv/bin/python`. Windows task registration, OCR, native OLE and playback require separate integration testing.

## Privacy and contributions

Use fictional examples in source, tests and documentation. Keep `config.json`, `data/`, `logs/`, database files, credentials, private keys, local screenshots and library metadata out of Git. Review staged changes and Git history before publishing; `.gitignore` does not remove tracked or historical files. Consider GitHub's privacy-protecting commit email and secret scanning. If a credential was ever committed, revoke/rotate it and address the historical exposure separately. See [CHANGELOG.md](CHANGELOG.md) and [ReleaseNotes](ReleaseNotes/) for development history.

MIT license. See [LICENSE](LICENSE).

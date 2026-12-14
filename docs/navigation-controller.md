# Shared playlist navigation controller (v0.6.1)

## Design

The primary Engine DJ database supplies playlist IDs, exact full captions and parent IDs. The common Python `Navigator` localizes this model against actual captured sidebar frames. Windows PowerShell/WinRT OCR and macOS Vision/Quartz remain native adapters. Neither adapter chooses the navigation strategy. Old helper paths are retained for independent legacy probes that have no database catalog; normal fresh hierarchy operations include the catalog. Existing import, rename, delete, journal and post-operation database verification remain in place.

Physical scroll displacement is estimated from image scanlines, independently of OCR. Unknown displacement is not an endpoint. Pages use measured overlapping steps, and the controller examines each observation before sending new input. A repeated physical viewport or confirmed stationary view ends a directional pass. A single-step return pass is permitted from an endpoint if a large step had uncertain coverage. A unique database title can be localized directly; duplicate titles require a proven local branch and direct-child geometry. Right-arrow expansion avoids toggling an already-open branch. Approximate captions are used only to propose a non-mutating selection, with independent full-title confirmation before returning that candidate. An unreadable or outdented unrelated OCR row alone never ends a branch search. If identity cannot be localized, native delivery is not authorized.

The native worker's existing focus, mode, frame and database checks still apply. The model is a fresh read-only snapshot, not an instruction to edit the Engine database. Scan intervals do not limit native navigation. The controller does not depend on the alphabetic sort order or database IDs being ordered like the UI.

## Test independently of the installer

Pause AutoSync, leave Engine DJ visible, and run from a **local interactive desktop terminal** (not Windows SSH Session 0 or a remote Mac SSH shell). Use the exact full database playlist path as separate `--path` arguments. The probe only expands, scrolls and selects. It performs no import, rename or removal. It uses the same native desktop lock as the application and checks that AutoSync remains paused. It records local sidebar PNGs, observed captions, database navigation model and all controller actions under the profile's `logs/navigation-probes` directory. No recording is enabled by default for ordinary synchronization. To record a normal operation, explicitly set `AUTOSYNC_NAV_TRACE_DIR` in the launching environment. A recording contains local playlist names; review it before sharing.

Windows (use installed runtime to run the checkout scripts; no installer build):

```powershell
$profile = "$env:LOCALAPPDATA\SeventhSunStudio\EngineDJAutoSync\profile"
$reg = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\SeventhSunEngineDJAutoSync'
$python = Join-Path $reg.InstallLocation "runtime\$($reg.DisplayVersion)\python.exe"
& $python .\scripts\navigation_probe.py --profile $profile --path 'NAS Music' 'NAS-Music' 'Various artists' 'Gladiator; Music From The Motion Picture)'
```

macOS (development environment in local Terminal with the required macOS permissions):

```bash
.venv/bin/python scripts/navigation_probe.py --profile "$HOME/Library/Application Support/Seventh Sun Studio/Engine DJ AutoSync" --path 'AutoSync Test' 'Gladiator; Music From The Motion Picture)'
```

Use the actual existing database name on macOS, including comma if already normalized. The probe requires the path to exist; it does not create missing playlists. It verifies the final selected title in the footer. A zero-track view for an unnormalized semicolon title does not itself mean that navigation failed.

Replay a captured successful or failed operation offline using the same controller and stored observations:

```text
python scripts/navigation_probe.py --replay /path/to/recording
```

A successful replay must consume the same observations and actions. A divergent action is reported at its first differing step. A recorded failure is reproduced as a failure, not silently reported as a successful test. A replay confirms controller decisions against recorded evidence, not the current OS's native input behavior.

## Test scope and limitations

`tests/test_navigation_controller.py` exercises a long 256-playlist branch with missing OCR rows, false indentation, duplicate names, stale frames, pause, independent confirmation and offline replay. The real-image fixture is two overlapping crops of one supplied Windows sidebar screenshot, shifted by 90 pixels; it is not a recorded two-frame native scrolling sequence. The Windows worker protocol and the macOS adapter are exercised with controlled observations. Windows PowerShell/C# and native Engine DJ interaction on both OSs still require actual desktop tests. This is the first integrated implementation; keyboard expansion behavior, image motion across redraws and final rename are not yet proven on the real desktops. Keep the existing installed version until the standalone navigation probe has succeeded.

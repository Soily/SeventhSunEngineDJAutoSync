# Shared playlist navigation controller (v0.6.1)

## Design

The primary Engine DJ database supplies playlist IDs, exact full captions and parent IDs. The common Python `Navigator` localizes this model against actual captured sidebar frames. Windows PowerShell/WinRT OCR and macOS Vision/Quartz remain native adapters. Neither adapter chooses the navigation strategy. Old helper paths are retained for independent legacy probes that have no database catalog; normal fresh hierarchy operations include the catalog. Existing import, rename, delete, journal and post-operation database verification remain in place.

Physical scroll displacement is estimated from image scanlines, independently of OCR. Unknown displacement is not an endpoint. Pages use measured overlapping steps, and the controller examines each observation before sending new input. A confirmed stationary view ends a directional pass. A repeated viewport without confirmed stationary input is rechecked in the same direction, not treated as an endpoint. A single-step return pass is permitted from an endpoint if a large step had uncertain coverage. A unique database title can be localized directly. Duplicate titles can be resolved even with the parent offscreen using proven local subtree anchors: a bracket containing only one possible database identity, an immediately adjacent unique direct child, or direct-child geometry with branch evidence. This avoids returning to the root when the import destination itself has a duplicate title. Right-arrow expansion avoids toggling an already-open branch. Approximate captions are used only to propose a non-mutating selection, with independent full-title confirmation before returning that candidate. An unreadable or outdented unrelated OCR row alone never ends a branch search. If identity cannot be localized, native delivery is not authorized.

The native worker's existing focus, mode, frame and database checks still apply. The model is a fresh read-only snapshot, not an instruction to edit the Engine database. Scan intervals do not limit native navigation. The controller does not assume alphabetic display order or use database IDs as display positions. When at least two observed direct siblings indicate consistent ascending or descending name order, an estimated remaining sibling distance guides pacing and initial search direction, never identity or an endpoint. Far from the goal the controller learns the physical wheel displacement and uses up to 80% of the viewport per step; near the goal it brakes progressively and uses a single notch for a visible candidate. Unknown ordering falls back to measured overlapping scrolling.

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

`tests/test_navigation_controller.py` exercises a long 256-playlist branch with missing OCR rows, false indentation, duplicate names, stale frames, pause, independent confirmation, adaptive pacing, duplicate import destinations with the root offscreen, and offline replay. The real-image fixture is two overlapping crops of one supplied Windows sidebar screenshot, shifted by 90 pixels; it is not a recorded two-frame native scrolling sequence. The Windows worker protocol and the macOS adapter are exercised with controlled observations. Windows PowerShell/C# and native Engine DJ interaction on both OSs still require actual desktop tests. This is the first integrated implementation; keyboard expansion behavior, image motion across redraws and final rename are not yet proven on the real desktops. Keep the existing installed version until the standalone navigation probe has succeeded.

## Adaptive sidebar layout

Before the first search action, the shared controller estimates a useful sidebar width from the full database target path, nesting depth, measured readable caption spans and logical row pitch. It reserves a baseline of ten row heights for usable sibling anchors. It does not need to see the destination or detect an ellipsis to request this preflight expansion, even when OCR returns no rows. A target already localized in the initial view needs no search or resize. If the width is sufficient, navigation starts without a drag. During the search, explicit truncation of visible catalog captions can still trigger further widening. A missing OCR row alone is not proof of truncation. The Windows adapter uses the live FilterBox boundary. The standard horizontal-resize cursor is a positive hint, not a requirement. If unavailable, it confirms a unique narrow vertical seam at the anchored boundary, performs a short horizontal probe, and measures the actual sidebar growth before re-anchoring and completing the resize. It reports the native result and does not probe unrelated rows when the seam is ambiguous. The macOS adapter identifies the narrow divider beside the `#` / Preview columns from the captured pixels, verifies Engine DJ ownership and uses tagged Quartz drag input. Both measure the actual resulting width and acquire a fresh frame; no old coordinates are reused. The drag leaves space for the track table (at most about 60% of the window, with a minimum remaining table width); the controller stops requesting growth if the window did not widen or the native usable-width limit was reached. In that case the existing catalog/selection navigation continues. It does not interpret resize as scrolling. The chosen width remains in Engine DJ; no automatic shrinking occurs. The recorder includes resize requests and fresh observations, and older traces without resize events remain replayable without resize support; traces that used the earlier reactive resize policy can diverge under the new proactive policy, so replay those with their original revision when reproducing historical decisions. The probe may now widen the sidebar in addition to selecting, scrolling and expanding; it still performs no database mutations. Native drag behavior requires real Windows and macOS desktop verification.

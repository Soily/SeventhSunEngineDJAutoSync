# Changelog

## Unreleased

## 0.6.1

- Add a native macOS installer with guided consent in the installed app and a bundled Vision helper.
- Show English warranty and open-source notices in both installers.
- Include an English User Guide in both installers, the app, and VS Code.
- Recognize clipped macOS playlist labels and compact sidebar removal menus.

- Group complete missing mirror playlist branches by verified database IDs, paths and source ownership, independently of track captions. Submit one Collection action per whole branch and remove its verified empty playlist branch separately. Journal both actions and preserve mixed or foreign memberships. On macOS, scope individual deletion to its original playlist rather than requiring globally unique titles. Native desktop validation remains required.

- Recognize a space replacing the final filename extension dot in macOS OCR only against a verified database title scope. Reject collisions, unexpected row counts and low confidence; retain native removal checks.

- Add macOS removal failure diagnostics with exact call site, failed move or submission condition, and changed capture bounds. Keep native removal verification and retry behavior unchanged.

- On macOS, expand collapsed verified playlist ancestors for both import and managed move removal. Rebuild the full original playlist path from the database, verify each disclosure frame, and retain the existing target, title and Collection removal checks.

- Handle isolated leading OCR glyphs in macOS Collection context-menu captions. Require a unique exact normalized command and corroborating missing-file menu layout before removal; preserve track identity and selection checks.

- Launch the configured Engine DJ application bundle at macOS desktop worker startup, including LaunchAgent login startup. Preserve manual startup when no application is configured; document permissions for the standalone Python session.

- Recognize explicitly abbreviated macOS track captions against the complete read-only database title scope. Reject prefix collisions and recheck the selected scope before Collection removal. Include visible OCR titles in failed-match diagnostics.

- Register verified existing source/playlist identities, and recover previously stable missing paths with exact original playlist membership, so earlier imports do not leave unmanaged orphan entries. Preserve the removal grace period and live identity checks.

- Recover interrupted legacy playlist-only moves by transferring verified surviving old identities to the Collection cleanup journal instead of leaving them blocked by stale removal attempts.

- Complete managed move and rename removal using the native Remove from Collection command on Windows and macOS, including additional playlist references. Verify the replacement and complete old identity absence; retain legacy cleanup and unconfirmed-action evidence.
- Detect macOS context-menu panels from changed screen pixels in a larger region, regardless of the menu's opening direction. Add regression coverage for same-name replacement protection, legacy cleanup and popup geometry.

- macOS verifies the dimmed row selection with an open menu and uses Remove from Collection in the original playlist for verified single-link moves.

- On macOS, move the pointer to the target before right-clicking and wait for a stable context menu. Read the command from the verified frame and reject captures showing only the track list.

- Keep automatic imports running while a failed macOS menu check pauses removals.

- On macOS, remove the old Collection record directly after a verified move or rename when only the old playlist references it. Recheck links before clicking and protect shared tracks.

- macOS uses the isolated context menu to distinguish missing files from live replacements. Stop repeated removal attempts after an unsuccessful removal check.

- macOS opens the track menu with a single right click, verifies the visible selection and isolates the menu from the track text. No Length column required.
- Recognize a strong bright majority on a protected macOS title even with mixed red pixels. Keep the missing-row criteria unchanged.

- macOS distinguishes dim neutral titles and isolated colour fringes on the protected row. Log pixel counts and selection stage when ambiguous.

- Fix macOS same-name moves by distinguishing the verified live replacement from missing Collection rows in the default view.

- macOS Collection cleanup uses default Title and Artist columns. Verify every matching old ID and the actual removed ID for duplicates, with no row-order assumptions.

- Windows and macOS now verify and clean up unreferenced Collection records after managed moves and renames. Add explicit historical path review and persistent verification of submitted cleanup actions.

- Verify macOS moves and renames before retiring the old playlist membership. Preserve the Collection record.
- Add experimental managed Collection removal for visible macOS tracks, an inspection-only menu probe and read-only absence verification. Hold ambiguous moves and unconfirmed submissions for review.

- Integrate experimental macOS folder and file delivery into Automatic Sync. Recheck the visible playlist before dragging, verify direct database memberships and retain unconfirmed deliveries. Mark managed removal unavailable on macOS.

- Recognize disclosure markers on expanded macOS playlist labels and reject ambiguous matches.

- Add a one-shot macOS folder import probe with Vision OCR, copy-only Qt drag and read-only membership checks.

- Preview local macOS playlist hierarchy and direct track memberships without modifying Engine DJ.

- Detect Engine DJ.app in system and user Applications folders on macOS and recognize it in diagnostics.

- Route VS Code tasks through one Python entry point and retain the existing Windows scripts. Add macOS handlers for login startup, screen capture and read-only comparison.

- Make common VS Code tasks portable between Windows and macOS and retire the superseded import prototypes.

## 0.6.0 - Windows installer

- Add an offline, per-user Windows x64 Setup executable with the bundled Python runtime, Start menu shortcut, optional sign-in startup and uninstall entry.
- Keep installed application data in a separate per-user profile so setup and uninstall can leave local settings and inventory in place.

## 0.5.4 - Status updates and file renames

- Keep dashboard status in memory and retry transient Windows permission errors when updating the external status file. Report persistent access errors without canceling the scan.
- Handle uniquely paired renames in the same playlist. Verify the destination and search for the full old filename before removing only the old playlist membership.

## 0.5.3 - Playlist path verification

- Resolve repeated playlist names under a verified parent when cleaning up a move. Keep ambiguous siblings on hold.
- Check the expanded branch before navigating and show the reason for a deferred move.

## 0.5.2 - Playlist moves

- Reconcile verified same-name moves within one music source after the removal delay.
- Remove only the old direct playlist membership through Engine DJ. Keep Collection records and unrelated playlists intact.
- Hold ambiguous matches, renames and unconfirmed submissions for review.

## 0.5.1 - Source drives and multiple monitors

- Discover Engine libraries on local Windows source drives and verify pending imports across databases without resubmission.
- Bind new managed tracks to both the track database and the primary playlist library. Require proof of absence from both before clearing ownership.
- Use monitor-specific coordinates for native search, capture and drag-and-drop. Preserve resolution when multiple monitors are active.
- Respect the inventory override in first setup and clarify the optional playlist prefix. New setups start without a preset playlist.

## 0.5.0 - Dev05 desktop application

- Configure music sources, playlist destinations, database priority and sync settings in the desktop setup assistant and dashboard.
- Review library changes, pending imports and managed missing tracks in Preview and Activity.
- On Windows, import folders through Engine DJ and verify the resulting playlist hierarchy. Automatic Sync can also remove a missing, previously managed track from the Collection after the grace period.
- Verify removal against both the track and playlist references. Defer ambiguous searches and incomplete scans.

## 0.5.0rc1 - Dev05 Windows collection workflow

- Return from an imported playlist to Collection using sidebar navigation and verify the footer before searching.
- Resolve child rows independently before and after expansion and retry a visible collapsed disclosure arrow when keyboard expansion fails.
- Retry unreadable playlist navigation at alternate image scales, preserve distinct hyphenated names and report navigation errors.
- Recover foreground focus via a visible, verified Engine DJ title bar when ordinary activation fails. Defer delivery if focus remains unavailable.
- Add native search, database ambiguity checks, single-result checks, and context-menu verification for Qt views. The fallback copies only the search text and changes selection.
- Check source availability again before submission. Wait for delayed database updates and report verified absence or deferral in the dashboard and activity log.
- Add a combined VS Code integration check. Validation with live Engine DJ and missing files remains pending. Native removal is Windows-only.

## 0.5.0.dev10 - Native search focus

- Focus the search area relative to the library filter when the edit is hidden from the accessibility tree.
- Report focus and verification stages over SSH. No blind typing or automatic selection in the probe.

## 0.5.0.dev9 - Native collection search

- Search by title for managed missing tracks and check the accessible selection before requesting collection removal on Windows.
- Add a VS Code search probe without selection or removal. Live Engine DJ compatibility remains unverified.

## 0.5.0.dev8 - Directory OCR diagnostics

- Compare noisy path prefixes against filename or title candidates and report near matches as advisory evidence only.
- Report unmatched directory lengths and separator counts without logging paths. Strict matching and collection removal are unchanged.

## 0.5.0.dev7 - Track OCR evidence

- Report per-field candidate counts and distinguish text, clipping, punctuation and prefix matches without printing music metadata.
- Show a separate weighted suggestion for rows with path or filename evidence and at least one other supporting field. Preserve ties. Inferred aliases alone never establish an exact path.
- Keep OCR separate from production import and removal. Reject exact-path classification when multiple records share a path even if a title narrows the candidates.

## 0.5.0.dev6 - Track OCR capture fix

- Use the existing Screen capture helper for the track table instead of Graphics.CopyFromScreen. Only the table crop is saved temporarily for OCR.
- Account for negative monitor origins and reject blank or out-of-bounds crops. Retain the original Screen task interface.

## 0.5.0.dev5 - Read-only track OCR diagnostic

- Add a VS Code task for Windows table recognition using the existing interactive SSH runner and playlist anchors.
- Compare visible text with configured libraries in read-only mode. Separate complete paths, tentative matches, ambiguity and conflicts. Report source availability only for unique path matches.
- Leave the production scanner, import and removal logic unchanged.

## 0.5.0.dev4 - Playlist OCR spacing

- Allow whitespace variation in hierarchical import navigation when the primary library has one corresponding title. Preserve punctuation and case. Reject multiple visible candidates.
- Keep raw OCR text and row coordinates for verification. Run playlist navigation regressions on Windows CI.

## 0.5.0.dev3 – Dev05c library and monitoring

- Browse playlists by hierarchy with search, direct counts, saved selection and library-bound playlist IDs. Add inventory search, sorting, filters, read-only action preview, activity history, live log and diagnostic export.
- Add a Windows collection removal adapter for verified managed tracks. The default is enabled with a 60-second delay in Automatic Sync. Review Removal settings before running on a live collection.
- Defer possible moves and ambiguous selections. Check exact path, library identity, membership and current mode. Journal attempts and verify absence in both Track and PlaylistEntity before clearing ownership.
- Improve settings labels, source widths, tooltips and Windows display resolution choices.
- Native removal requires an accessible visible path and the English Engine DJ menu command. Test against a disposable library first. This build does not relocate files or delete empty playlists.

## 0.5.0.dev2 – Dev05b configuration and setup

- Add first-run setup and five settings pages covering all 17 configuration fields. Check folders, discover common Windows paths, reorder databases and select existing playlists through read-only queries.
- Validate edits, detect external configuration changes and save atomically. Finish the current operation before restarting the worker with the saved settings.
- Load inventory counts before the first scan finishes and correct singular source labels.
- Reject Windows session 0 before starting Qt, report cross-session ownership and provide an SSH helper using the existing interactive task.
- Keep the existing worker and inventory formats. Managed missing tracks remain informational.

## 0.5.0.dev1 – Dev05a desktop dashboard

- Start the Qt dashboard with `gui`. The existing `tray` command starts in the background where a tray is available. Both share one worker per inventory.
- Show scan counts, worker state, waiting reasons and requested mode. Run a cycle in the selected mode or stop after current work.
- Track newly delivered, verified primary-library tracks separately from existing tracks and playlist repairs. Show missing managed records after a complete scan. This preview does not remove tracks or playlists.
- Support monitoring on Linux and macOS. Native Engine DJ delivery and integrated startup remain Windows features.
- Refresh the editable installation to install PySide6 Essentials. Existing configuration and inventory remain in place.

## 0.4.1

- Add optional `engine_render_backend` and `display_resolution` to the central config. Existing configurations retain default rendering and the current display mode.
- Apply the requested supported display mode in the interactive tray startup, then launch the configured Engine DJ executable if not already running. Qt software rendering is scoped to the launched process. No global graphics, power, login or security settings are changed by the application.
- Add the VS Code Screen task: capture the interactive desktop via an ephemeral scheduled task, report capture size and uniform/black image diagnostics, and open the screenshot in the remote workspace.
- Retain the successful unique-child navigation fix after expanding a playlist; ambiguous children still require verified parent hierarchy. Replace stale OCR text when no rows are read.
- Detect LockApp/LogonUI as foreground processes and defer imports with a specific runtime message. No automatic unlocking.
- Add tests for configuration, display-mode selection, startup ordering, process-scoped rendering and navigation.

- Add the Install All development setup, first-run local configuration discovery and VS Code task; preserve existing configuration, mode and inventory.
- Refresh the README with complete setup, operation, privacy and troubleshooting instructions. Remove machine-specific legacy paths and broaden local-only ignore patterns.
- Dev04e: 163 Windows automated tests passed; unattended Wake-on-LAN startup, supported Full HD mode, process-local software rendering and successful hierarchy comparison verified on one Windows system. Dev04f Windows installation validation pending.

## 0.4.0 - In Development

### Dev04 tray foundation - Continuous AutoSync
- Integrated continuous scan, stabilization, comparison, bounded native import and verification cycles.
- Retained the validated native OCR/OLE worker; added active-session, unlocked-desktop and optional input-idle checks before new deliveries.
- Added persistent Automatic Sync, Performance Mode and Paused modes, graceful stop, runtime status and remote mode commands.
- Performance Mode scans only; Paused stops both new scans and imports. In-flight delivery and verification finish before pausing. Controller playback is not automatically detected.
- Added Windows tray status and controls, config/log access, explicit unconfirmed-import retry and optional Engine DJ launch.
- Added per-user logon setup/removal scripts without changing Windows automatic login or power settings.
- Added per-user native delivery serialization across inventory databases; retained read-only Engine DJ access and durable recovery requests.
- Existing config.json remains compatible; user paths, target playlist and inventory are configurable.
- Windows GUI, native worker launch, tray, restart and logon behavior require target-system validation.

### VS Code operational tasks
- Replaced obsolete direct SSH scan/watch tasks with interactive task startup, runtime status and live log viewing.
- Exposed persistent Automatic, Performance and Paused mode controls without launching a second worker.
- Database, playlist and comparison tasks use the central config without repeated path prompts; comparison no longer writes an advisory queue by default.
- Tests task runs both the core and prototype suites. Windows status-bar execution remains to be verified.

### Dev03e.5 - Production validation
- Verified idempotent no-op import, eight verified previously missing tracks, and detection/stabilization/import of eleven newly copied NAS tracks across two batches without RDP.
- Confirmed zero missing stable tracks and zero missing memberships in the final production comparison.
- Other source/target configurations, locked desktop and reboot were not production-validated.

### Hierarchy-aware native import and reconciliation
- Plan exact source-relative playlist paths and optional per-source existing playlist prefixes from the central config.
- Prefer native folder delivery for missing stable subtrees; use existing destination playlists for individual missing tracks and membership repairs.
- Compare exact direct memberships in the primary Engine database and retain existing unrelated/root memberships; never delete playlists or write Engine database records.
- Recheck folder contents and timestamps, retain uncertain requests, and replan against current playlist IDs instead of repeating an existing folder import.
- Added anchored OCR tree navigation, scrolling, direct-child checks and viewport revalidation before OLE delivery; native Windows validation pending.
- Production v0.4.0: all eleven visible VS Code tasks exercised, 73 new tracks imported across mode changes, zero missing ready tracks and duplicate matches. Manual folder-drop test confirmed native hierarchy creation and duplicate playlist naming on repeated folder drops; native automated hierarchical delivery remains to be validated.

### Hierarchy navigation reliability
- Verified native automated folder creation and 12 direct memberships in production without RDP; a deeper destination exposed fragile single-row scroll continuity.
- Search exact database-unique child titles directly after expanding the parent; tolerate small OCR coordinate changes, without fuzzy title matching.
- For non-unique titles, resume scrolling only at a consistent multi-row overlap within the verified branch; reject ambiguous translations and retain unconfirmed requests.
- Added six Windows PowerShell navigation regression checks to the Tests task; native Windows execution remains to be validated.

## 0.3.0 - In Development

### Dev03d - Automatic Library Comparison
- Read-only inventory and multi-database Engine DJ comparison.
- Canonical path matching and UUID-aware hierarchical playlist membership.
- Counts for missing tracks, missing playlist memberships, analysis and availability.
- Advisory JSON import and playlist candidates, including source-relative folder hints.
- Compact Compare VS Code task; no automatic import or Engine DJ database writes.
- Dev03c validated: 65 tests passed on both Windows computers; live database and playlist inspection passed.
- Dev03d automated and live validation on Windows pending.


### Added
- Read-only Engine DJ database reader and schema discovery.
- Track metadata, analysis status and recursive playlist membership.
- Configurable Windows path mappings and inspection CLI / VS Code tasks.
- Twenty new automated tests.

### Dev03a-d Validation (2026-12-12)

- Dev03c: 65 automated tests passed on both Windows systems.
- Dev03d: 80 automated tests passed on the DJ laptop.
- Python 3.13 deployment successfully validated.
- Live read-only access to both Engine DJ databases verified.
- Engine DJ database schema 3.0.3 verified.
- Windows-to-UNC path mapping successfully validated.
- Recursive playlist membership verified.
- Production comparison of a large stable NAS library completed.
- Existing tracks and missing-track advisory candidates correctly identified.
- Zero missing playlist memberships.
- Zero unavailable tracks.
- Zero file size mismatches.
- Zero duplicate matches.
- Zero unresolved playlist members.
- Advisory JSON import queue successfully generated.
- Compact VS Code status bar validated.
- Dev03a-d completed.

Automatic import remains pending for Dev03e.

### Dev03e.1 - Native Import Probe

- Validated native Windows OLE FileDrop integration with Engine DJ.
- Verified interactive task execution initiated through SSH.
- Verified scheduled task execution on battery power.
- Successfully imported a previously missing NAS audio file.
- Verified target playlist membership and automatic audio analysis.
- Repeated import did not create an additional track.
- No direct modifications to the Engine DJ database.
- Validated a consistent project-relative Windows development layout.

Manual native import validation completed.
Fully automated file delivery remains pending for Dev03e.2.

### Dev03e.2 - Automated Import with Anchored OCR

- Added automatic import candidate selection and request preparation.
- Added interactive Windows UI Automation diagnostics for Engine DJ.
- Implemented dynamic playlist region detection using Qt UI anchors.
- Added native Windows OCR with exact playlist name matching.
- Implemented automated OLE file delivery without manual mouse positioning.
- Added exact track and root playlist membership verification.
- Retained import requests until database verification succeeds.
- Passed 80 core tests and 8 import prototype tests.
- Successfully validated automated import against the production Engine DJ library.
- Operation without an active RDP connection remains to be validated.

### Dev03e.3 - RDP-independent Import

- Added automatic Engine DJ window restoration and foreground activation.
- Added explicit foreground window verification before OCR and import.
- Validated Windows console session operation after RDP handover.
- Successfully validated OCR and dynamic playlist target detection without RDP.
- Successfully validated automated OLE import without an active RDP connection.
- Confirmed exact track and root playlist membership through database verification.
- Reboot, locked desktop and closed-lid operation remain to be validated.

### Dev03e.4 - Integrated Native Import Batch

- Integrated the validated Windows OCR/OLE worker into the installable Python package.
- Added `engine-import` for serial, bounded batches, using the existing central configuration and optional inventory refresh.
- Removed prototype-specific source-path assumptions from the integrated import path; supports multiple configured roots, mapped aliases and direct Windows paths.
- Added persistent request state, exclusive batch locking, fresh read-only comparison and exact recursive target membership verification.
- Retains uncertain submissions for verification; known preflight failures can be retried on the next invocation. Explicit retry of unconfirmed delivery requires a fresh missing-track check.
- Leaves playlist organization and analysis to Engine DJ; no direct Engine database writes.
- 92 core tests and 8 legacy prototype tests passed in the development environment. Native Windows integration and alternate real-world paths/targets remain to be validated.

## 0.2.0 - Dev02 Completed

### Added
- Persistent SQLite music inventory.
- Automatic file change detection.
- File stability tracking.
- Periodic music folder monitoring.
- Library recovery after restart.
- Failed scan protection.
- Monitoring and status CLI commands.
- Three additional VS Code tasks.
- Sixteen additional automated tests.

### Validation
- All 45 automated tests passed.
- Real-world NAS monitoring successfully validated.
- Automatic detection and stabilization of new tracks verified.
- Persistent inventory recovery after restart verified.



## 0.1.0 - Dev01 Completed

### Added
- Initial Python project foundation.
- Python 3.12+ support.
- JSON-based application configuration.
- Configuration validation and persistence.
- Rotating file and console logging.
- Recursive music folder scanner.
- Local folder and network path support.
- Configurable audio extension filtering.
- Duplicate file path prevention.
- File size and modification timestamp detection.
- Scan error reporting and partial failure handling.
- VS Code tasks and debugger configuration.
- 18 passing automated tests.

### CLI and Community Foundation
- Command-line configuration creation.
- Manual music scanning with summary and error reporting.
- Protection against overwriting existing configuration.
- VS Code configuration and music scan tasks.
- MIT license.
- GitHub Actions for Python 3.12 and 3.13.
- Extended installation and usage documentation.
- Nine additional CLI tests.

### Fixed
- Logging reconfiguration when changing the log directory.
- Prevention of duplicate logging handlers.
- Added two logging regression tests.

### Validation
- All 29 automated tests passed on Windows with Python 3.13.
- Successful real-world SMB music library scan.
- Large real-world music library scanned recursively.
- Zero scan errors.
- No audio files copied or modified.
- Dev01 completed.

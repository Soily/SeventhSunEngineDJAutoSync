# Seventh Sun Engine DJ AutoSync

**Automatically keep your music folders and Engine DJ playlists in sync.**

AutoSync is an independent desktop companion by Seventh Sun Studio. It monitors your local music folders or accessible network shares, mirrors their folder structure beneath an existing Engine DJ playlist and verifies the results against your Engine DJ library. It uses Engine DJ Desktop's own interface rather than writing directly to its database. Your source audio files are never deleted or moved by AutoSync.

[Downloads and releases](https://github.com/Soily/SeventhSunEngineDJAutoSync/releases) · [v1.0.1 release notes](ReleaseNotes/v1.0.1.md) · [User Guide](src/engine_dj_auto_sync/User-Guide.txt)

## What AutoSync does

- Monitors music folders and imports stable new tracks automatically.
- Recreates folder hierarchies as playlists and verifies track memberships.
- Normalizes supported playlist-name differences without changing memberships.
- Optionally removes missing managed tracks and empty managed playlist branches, with a grace period and verification.
- Navigates the Engine DJ sidebar and adjusts its width when needed.
- Supports automatic application startup and distinguishes its own simulated input from external keyboard and mouse activity.
- Offers a built-in Quick Start, configuration, library preview, activity history and live log.

## System requirements

| Platform | Release support |
| --- | --- |
| Windows x64 | Native installer; Windows lifecycle tested |
| macOS 14 or later | Apple Silicon lifecycle tested on an M1 Mac mini; Intel has not been natively validated for this release |

Install Engine DJ Desktop separately and launch it at least once. Use its English interface, an unlocked interactive desktop with a visible library window, and accessible music folders and databases. On Windows, working English OCR support is required for native automation. Linux is not supported because Engine DJ Desktop is not available for Linux.

## Install

**Windows:** download the Windows x64 Setup executable from [Releases](https://github.com/Soily/SeventhSunEngineDJAutoSync/releases), run it under the account that uses Engine DJ and open AutoSync from Start. Optional sign-in startup is offered by the installer.

**macOS:** download the package for your Mac, install it, and open **Seventh Sun Engine DJ AutoSync** from Applications. Follow the in-app instructions for Accessibility, Screen & System Audio Recording and, if requested, Input Monitoring, System Events automation or folder access. Use **Quit & Reopen** if the permission dialog requests it.

The installers bundle the required runtime; users do not need to install Python or VS Code.

## Quick Start

The first setup page contains a step-by-step guide. Open **Settings → Quick Start** or **User Guide** later to revisit it.

1. Back up your Engine DJ library and music. Create a dedicated test playlist in Engine DJ and put copies of a few songs in a separate test folder.
2. In **Music sources**, browse to that folder. In **Engine DJ**, detect the application and primary database, then select your test playlist. Use path mappings only if Engine DJ uses another path for the same files.
3. In **Synchronization**, enable automatic import and Include subfolders. Choose **Performance Mode** as the initial mode. In **Removal**, turn off Remove missing managed tracks for the first import. Save and start.
4. Open **Library and monitoring → Preview**. Check the planned tracks and playlist paths. Allow files to stabilize and the next scan to finish.
5. Select **Automatic Sync** and leave the desktop idle during the operation. Verify the results in Engine DJ and AutoSync's Activity or Live log.

For an optional removal test, enable removal in Settings, then move only the copied test subfolder outside the monitored sources while keeping the source root accessible with another track in it. Check the verified Collection and playlist removal after the configured delay.

## Operating modes

| Mode | Behavior |
| --- | --- |
| Automatic Sync | Scans, imports and verifies; removes missing managed entries when removal is enabled. |
| Performance Mode | Scans and compares without initiating native library changes. |
| Paused | Stops new scans and operations; lets the current operation finish. |

Before DJing, choose Performance Mode or Paused and confirm any native operation has finished. Performance Mode still uses CPU and network resources. AutoSync does not detect deck playback. Use Paused to avoid new scans during a performance.

## Important: automatic removal

**Removal is enabled by default**, with a 60-second grace period and move detection. Review **Settings → Removal** before enabling Automatic Sync. You can disable removal and continue importing.

AutoSync manages verified source and playlist matches, including qualifying existing tracks. Removing a missing managed track from the Engine DJ Collection can remove its references in other playlists, not only the mirrored branch. After verified removal of a wholly missing managed folder, AutoSync can remove its empty playlist branch. Live or unmanaged branch members are protected by verification checks. Source audio is never deleted. Moves and renames may create a replacement Collection entry rather than preserve all old cue/analysis metadata. Keep backups and all configured source drives and libraries accessible.

## Troubleshooting and updates

- No new tracks yet: check source access, the mode, file stability and the scan interval.
- Incorrect target or pending action: review Preview and Live log; check the selected primary library, target playlist, source prefixes and path aliases before requesting a retry.
- Desktop automation deferred: unlock the desktop, keep Engine DJ visible, clear obstructing overlays and leave the keyboard/mouse idle. Check required macOS permissions or Windows OCR support.
- Remote operation: SSH can inspect logs and status, but native automation needs the local interactive desktop. RDP disconnects can change the Windows desktop state. AutoSync does not configure automatic sign-in, Wake-on-LAN, sleep or lid policies.
- To update, back up your library, pause AutoSync, finish current work and exit safely before running the new installer. Retain the existing profile.

Installed profiles (configuration, inventory and logs):

- Windows: `%LOCALAPPDATA%\SeventhSunStudio\EngineDJAutoSync\profile`
- macOS: `~/Library/Application Support/Seventh Sun Studio/Engine DJ AutoSync`

The included [User Guide](src/engine_dj_auto_sync/User-Guide.txt) has more setup details. Report reproducible problems via [GitHub Issues](https://github.com/Soily/SeventhSunEngineDJAutoSync/issues); do not publish private music paths, database files, raw logs, screenshots or credentials.

## Build from source

For developers: use Python 3.12 or newer and the repository's VS Code tasks. **Install All** prepares the development environment. **Build Installer** builds the native installer into `dist/`; **Test Installer** tests the existing installer on the corresponding platform. Do not run development and production controllers concurrently. The installed profile is separate from the development checkout.

On Windows, the build uses NSIS. On macOS, use native Python and Xcode command-line tools. For public macOS distribution, the existing `packaging/macos/build.py` supports `--app-identity`, `--installer-identity` and `--notary-profile` for signing and notarization. Build locally on the target platform. Use the **Tests** task for regression checks and the interactive desktop for native lifecycle testing.

For a public release, run **Build Release Installer**. On Windows this uses the existing setup build. On macOS it uses the native build environment, Developer ID Application and Installer identities, and the existing `SeventhSunStudio-Local-Notary` profile. The task signs, notarizes, staples and verifies the installer and writes its SHA-256 checksum. Set `AUTOSYNC_MAC_APP_IDENTITY`, `AUTOSYNC_MAC_INSTALLER_IDENTITY`, `AUTOSYNC_MAC_NOTARY_PROFILE` or `AUTOSYNC_MAC_NOTARY_KEYCHAIN` in the build environment to select other credentials. No Apple passwords are stored in the repository. The task does not publish to GitHub.

The shared navigation implementation is documented in [Navigation controller](docs/navigation-controller.md). See the [Changelog](CHANGELOG.md) for public version history. Earlier internal development history is retained in Git.

## License and independence

MIT license. See [LICENSE](LICENSE). Bundled third-party components have their own licenses and notices. AutoSync is independent software by Seventh Sun Studio; it is not affiliated with or endorsed by Engine DJ or its publisher.

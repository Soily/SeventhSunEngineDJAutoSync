# Changelog

Public releases of Seventh Sun Engine DJ AutoSync.

## [1.0.4] - 2026-12-15

- Recover Latin diacritic and merged `ee`/`æ` OCR glyphs in playlist names.
- Share footer count parsing, including `I` misread as `1`, across selection and count verification.
- Replay the reported Windows sidebar and three footer OCR captures in regression tests.
- Preserve competing catalog identity and destructive path/count checks.

## [1.0.3] - 2026-12-15

- Prioritize visible OCR candidates and retry selection locally before scrolling.
- Share catalog-aware footer verification across native import adapters.
- Keep current frame tokens after selection and check recovered captions before wheel retries.
- Reuse verified Windows viewport pixels during OLE import preflight.
- Search the other direction only when the parent was offscreen or physical coverage was uncertain.

## [1.0.2] - 2026-12-15

- Added fault-tolerant OCR playlist name matching.
- Improved recognition of existing playlist targets.
- Added ambiguity detection and regression tests.

## [1.0.1](ReleaseNotes/v1.0.1.md) - Navigation hotfix

- Improved navigation within expanded playlist hierarchies.
- Corrected direction-aware adaptive scroll pacing.
- Added regression coverage for offscreen playlist targets.

## [1.0.0](ReleaseNotes/v1.0.0.md) — First public release

- Automatic music-folder synchronization and mirrored playlist hierarchies for Engine DJ Desktop.
- Native import, playlist-name normalization, managed Collection and playlist removal, and read-only database verification.
- Shared navigation, adaptive sidebar, external-input detection and controller coordination.
- Windows x64 and macOS Apple Silicon lifecycle validation.
- Integrated first-run Quick Start and updated public documentation.
- Local release-installer task with macOS signing and notarization using existing Keychain credentials.

See the [complete v1.0.0 release notes](ReleaseNotes/v1.0.0.md). Internal pre-release changes remain available in the Git history.

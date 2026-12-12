# Changelog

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
- 11,848 audio files across 1,226 directories.
- 109.46 GiB of music scanned in approximately 10.55 seconds.
- Zero scan errors.
- No audio files copied or modified.
- Dev01 completed.

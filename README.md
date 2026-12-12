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

## Planned Features

- Automatic detection of new music files.
- Detection of incomplete file transfers.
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

## Run Tests

    .\.venv\Scripts\python.exe -m pytest -v

## Development Status

Version 0.1.0 - Project Foundation.

Automatic Engine DJ import is not implemented yet.
Current functionality is limited to configuration and music scanning.

## Privacy

Local configuration files, application logs and databases are excluded
from Git. No telemetry is implemented.

## Disclaimer

This independent project is not affiliated with or endorsed by
Denon DJ, Engine DJ or inMusic.

## License

MIT - see LICENSE.

"""New platform handlers. The Windows scripts remain separate entry points."""
import argparse
import json
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile


LAUNCH_LABEL = "com.seventhsunstudio.enginedj.autosync"


def capture_screen(project):
    if sys.platform != "darwin":
        raise ValueError("Desktop capture is available on Windows and macOS.")
    output_dir = project / "data"
    output_dir.mkdir(exist_ok=True)
    output = output_dir / "desktop-screenshot.png"
    with tempfile.TemporaryDirectory(dir=output_dir) as temp:
        image = Path(temp) / output.name
        capture = subprocess.run(["/usr/sbin/screencapture", "-x", str(image)])
        if capture.returncode or not image.is_file():
            raise ValueError("macOS screen capture failed. Check the logged-in desktop and Screen Recording permission.")
        image.replace(output)
    print("Screenshot: {}".format(output))
    return 0


def autostart(project, interpreter, remove):
    if sys.platform != "darwin":
        raise ValueError("Login startup is available on Windows and macOS.")
    agents = Path.home() / "Library" / "LaunchAgents"
    path = agents / (LAUNCH_LABEL + ".plist")
    if path.exists():
        existing = plistlib.loads(path.read_bytes())
        if existing.get("WorkingDirectory") != str(project):
            raise ValueError("An AutoSync login item points to a different checkout.")
    if remove:
        path.unlink(missing_ok=True)
        print("AutoSync login item removed. A running AutoSync session can be closed from its tray.")
        return
    if not interpreter.is_file() or not (project / "config.json").is_file():
        raise ValueError("Run Install All and configure AutoSync before enabling login startup.")
    config = json.loads((project / "config.json").read_text(encoding="utf-8-sig"))
    if not config.get("music_folders"):
        raise ValueError("Configure music folders before enabling login startup.")
    agents.mkdir(parents=True, exist_ok=True)
    payload = {
        "Label": LAUNCH_LABEL,
        "ProgramArguments": [str(interpreter), "-m", "engine_dj_auto_sync", "tray"],
        "WorkingDirectory": str(project),
        "LimitLoadToSessionType": "Aqua",
        "RunAtLoad": True,
    }
    with tempfile.TemporaryDirectory(dir=agents) as temp:
        staged = Path(temp) / path.name
        staged.write_bytes(plistlib.dumps(payload))
        staged.replace(path)
    print("AutoSync will start in the tray at the next macOS login.")


def compare_macos(project):
    """Compare local paths and recorded playlist identities without writing to Engine DJ."""
    from engine_dj_auto_sync.core.config import AppConfig
    from engine_dj_auto_sync.core.engine_library import EngineLibraryReader
    from engine_dj_auto_sync.core.library_compare import read_inventory
    import sqlite3

    try:
        config = AppConfig.load(project / "config.json")
        if not config.engine_databases:
            raise ValueError("Configure the local Engine DJ databases first.")
        readers = [EngineLibraryReader(project / path) for path in config.engine_databases]
        primary = readers[0]
        if config.target_playlist_id is not None:
            current_uuid = primary.information().uuid.lower()
            if current_uuid != config.target_database_uuid.lower():
                raise ValueError("The configured playlist belongs to a different library.")
        candidates = [
            playlist for playlist in primary.playlists()
            if playlist.title.casefold() == config.target_playlist.casefold()
            and (config.target_playlist_id is None or playlist.id == config.target_playlist_id)
        ]
        if len(candidates) != 1:
            raise ValueError("Select exactly one target playlist in the primary library.")
        members = {(uuid.lower(), track_id) for uuid, track_id
                   in primary.playlist_members(candidates[0].id) if uuid is not None}
        by_path = {}
        for reader in readers:
            for track in reader.tracks():
                if "\\" in track.stored_path or ":" in track.stored_path:
                    continue
                path = (Path(reader.library_directory) / track.stored_path).resolve()
                by_path.setdefault(path, []).append(track)
        rows = read_inventory(project / config.inventory_database)
        verified = missing = unassigned = ambiguous = 0
        for path, size, state in rows:
            if state != "ready":
                continue
            tracks = by_path.get((project / path).resolve(), [])
            if len(tracks) > 1:
                ambiguous += 1
            elif not tracks:
                missing += 1
            elif (tracks[0].database_uuid.lower(), tracks[0].id) not in members:
                unassigned += 1
            elif tracks[0].available and tracks[0].size in (0, size):
                verified += 1
            else:
                ambiguous += 1
        print("Read-only comparison for {}".format(candidates[0].title))
        print("Matched: {} | Missing: {} | Not in playlist: {} | Needs review: {}".format(
            verified, missing, unassigned, ambiguous))
        return 0
    except (OSError, ValueError, sqlite3.Error) as error:
        print("Comparison failed: {}".format(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("compare",))
    parser.add_argument("project", type=Path)
    sys.exit(compare_macos(parser.parse_args().project))

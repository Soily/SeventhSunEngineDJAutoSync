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
    """Use the same hierarchy planner as the installed macOS sync service."""
    from dataclasses import replace
    from engine_dj_auto_sync.core.config import AppConfig
    from engine_dj_auto_sync.local_preview import local_hierarchy
    import sqlite3

    try:
        config = AppConfig.load(project / "config.json")
        config = replace(config, engine_databases=[str(project / path) for path in config.engine_databases])
        hierarchy = local_hierarchy(config, project / config.inventory_database)
        counts, actions = hierarchy.plan()
        print("Read-only hierarchy comparison for {}".format(config.target_playlist))
        print(json.dumps(counts, indent=2, ensure_ascii=False))
        print("Actionable imports: {}".format(len(actions)))
        return 0
    except (OSError, ValueError, sqlite3.Error) as error:
        print("Comparison failed: {}".format(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("compare",))
    parser.add_argument("project", type=Path)
    sys.exit(compare_macos(parser.parse_args().project))

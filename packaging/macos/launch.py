"""Launch the installed app with a writable per-user profile."""
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QApplication, QMessageBox

from engine_dj_auto_sync.__main__ import main
from engine_dj_auto_sync.gui import app_icon
from engine_dj_auto_sync.macos.backend import DRAG_WORKER
from engine_dj_auto_sync.macos.drag import main as drag_worker
from engine_dj_auto_sync.macos.permissions import authorize
from engine_dj_auto_sync.macos.vision import recognize


def reopen_app():
    bundle = Path(sys.executable).resolve().parents[2]
    if bundle.suffix != ".app":
        raise RuntimeError("The installed AutoSync application bundle could not be found.")
    # Launch Services should start the new copy after this process has quit.
    subprocess.Popen(
        ["/bin/sh", "-c", '''
attempts=50
while kill -0 "$1" 2>/dev/null; do
    [ "$attempts" -gt 0 ] || exit 1
    attempts=$((attempts - 1))
    /bin/sleep 0.2
done
exec /usr/bin/open -n "$2"
''', "autosync-relaunch", str(os.getpid()), str(bundle)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def self_test():
    print("Self-test: checking the app icon and Vision helper", flush=True)
    if app_icon().pixmap(32, 32).isNull():
        raise RuntimeError("Packaged app icon is missing.")
    with TemporaryDirectory() as directory:
        image = QImage(800, 200, QImage.Format_RGB32)
        image.fill(QColor("white"))
        painter = QPainter(image)
        painter.setFont(QFont("Helvetica", 48))
        painter.drawText(50, 125, "AutoSync Vision")
        painter.end()
        path = Path(directory) / "vision.png"
        if not image.save(str(path)):
            raise RuntimeError("Qt could not save the packaged OCR test image.")
        if not any("autosync vision" in row["text"].casefold() for row in recognize(path)):
            raise RuntimeError("Packaged Vision helper could not read the test image.")
    print("Self-test: checking documentation and SQLite", flush=True)
    if not (Path(sys._MEIPASS) / "licenses/Third-party-notices.txt").is_file():
        raise RuntimeError("Packaged notices are missing.")
    if not (Path(sys._MEIPASS) / "engine_dj_auto_sync/User-Guide.txt").is_file():
        raise RuntimeError("Packaged user guide is missing.")
    with sqlite3.connect(":memory:") as database:
        database.execute("SELECT 1").fetchone()
    print("Self-test: checking the drag-worker entry point", flush=True)
    result = subprocess.run(
        [sys.executable, *DRAG_WORKER, "--help"],
        check=True, capture_output=True, text=True, timeout=10,
    )
    if "usage: AutoSync drag worker" not in result.stdout:
        raise RuntimeError("The installed application did not start its drag worker.")
    print("Self-test: passed", flush=True)
    return 0


def launch():
    # In a bundle, sys.executable launches this entry point even with -m.
    # Dispatch the worker before creating the dashboard QApplication.
    arguments = sys.argv[1:]
    if tuple(arguments[:len(DRAG_WORKER)]) == DRAG_WORKER:
        return drag_worker(arguments[len(DRAG_WORKER):])
    testing = arguments == ["--self-test"]
    if testing:
        print("Self-test: starting Qt", flush=True)
    app = QApplication(sys.argv)
    app.setApplicationName("Seventh Sun Engine DJ AutoSync")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(app_icon())
    if testing:
        return self_test()
    try:
        profile = Path.home() / "Library/Application Support/Seventh Sun Studio/Engine DJ AutoSync"
        profile.mkdir(parents=True, exist_ok=True)
        os.chdir(profile)
        if not authorize(reopen_app):
            return 0
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        QMessageBox.critical(None, "AutoSync could not start", str(error))
        return 1
    return main(["gui"])


if __name__ == "__main__":
    raise SystemExit(launch())

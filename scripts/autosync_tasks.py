"""Shared entry point for the AutoSync VS Code tasks."""
import argparse
from collections import deque
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import task_platform


SCRIPTS = Path(__file__).resolve().parent
PROJECT = SCRIPTS.parent
VENV = PROJECT / ".venv"
WINDOWS = sys.platform == "win32"
VENV_PYTHON = VENV / ("Scripts/python.exe" if WINDOWS else "bin/python")
LOG = PROJECT / "logs/engine_dj_auto_sync.log"


def run(*arguments):
    return subprocess.call(arguments, cwd=PROJECT)


def python(*arguments):
    if not VENV_PYTHON.is_file():
        raise ValueError("Run Install All to create the project environment.")
    return run(str(VENV_PYTHON), *arguments)


def app(*arguments):
    return python("-m", "engine_dj_auto_sync", *arguments)


def windows_script(script, *arguments):
    return powershell(SCRIPTS / script, *arguments)


def powershell(script, *arguments):
    return run("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
               "-File", str(script), *arguments)


def windows_control(action):
    return windows_script("VSCode-AutoSync.ps1", "-Action", action)


def create_venv(directory=VENV):
    executable = directory / VENV_PYTHON.relative_to(VENV)
    candidates = ([str(executable)] if executable.is_file() else
                  [str(VENV_PYTHON), sys.executable, shutil.which("python3.13"), shutil.which("python3.12"),
                   "/opt/homebrew/bin/python3.13", "/opt/homebrew/bin/python3.12",
                   "/usr/local/bin/python3.13", "/usr/local/bin/python3.12"])
    for interpreter in dict.fromkeys(candidates):
        if not interpreter or not Path(interpreter).is_file():
            continue
        compatible = subprocess.run(
            [interpreter, "-c", "import ensurepip,sys; sys.exit(sys.version_info < (3,12))"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ).returncode == 0
        if compatible:
            return 0 if executable.is_file() else run(interpreter, "-m", "venv", str(directory))
    raise ValueError(f"Python 3.12 or newer with venv support is required. Check {directory.name}.")


def dependencies():
    return python("-m", "pip", "install", "-e", ".[dev]")


def setup(args):
    if WINDOWS and not args.venv_only:
        return windows_script("Install-All.ps1", *(("-NoStart",) if args.no_start else ()))
    result = create_venv()
    return result if result or args.venv_only else dependencies()


def dashboard():
    if WINDOWS:
        import ctypes
        session = ctypes.c_uint()
        user_session = ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session))
        if not user_session:
            raise OSError("Could not identify the Windows login session.")
        if session.value == 0:
            return windows_script("Open-Dashboard.ps1")
        gui_python = VENV_PYTHON.with_name("pythonw.exe")
        if gui_python.is_file():
            return run(str(gui_python), "-m", "engine_dj_auto_sync", "gui")
    return app("gui")


def tests():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return windows_control("Tests") if WINDOWS else python("-m", "pytest", "-q")


def log():
    return windows_control("Log") if WINDOWS else follow_log()


def follow_log():
    print("Following {}. Ctrl+C stops the viewer.".format(LOG), flush=True)
    identity = None
    position = 0
    initial = True
    while True:
        try:
            with LOG.open("rb") as stream:
                info = os.fstat(stream.fileno())
                file_id = (info.st_dev, info.st_ino)
                if file_id != identity or info.st_size < position:
                    position = 0
                    identity = file_id
                stream.seek(position)
                lines = deque(stream, maxlen=30) if initial else stream
                for line in lines:
                    print(line.decode("utf-8", errors="replace"), end="", flush=True)
                position = stream.tell()
                initial = False
        except FileNotFoundError:
            identity = None
            position = 0
        time.sleep(0.5)


def capture_screen():
    if WINDOWS:
        return windows_script("Show-DesktopScreenshot.ps1")
    return task_platform.capture_screen(PROJECT)


def autostart(remove):
    if WINDOWS:
        return windows_script("Uninstall-AutoSync.ps1" if remove else "Install-AutoSync.ps1")
    task_platform.autostart(PROJECT, VENV_PYTHON, remove)
    return 0


def start():
    return windows_control("Start") if WINDOWS else app("watch")


def status():
    return windows_control("Status") if WINDOWS else app("sync-status")


def compare():
    if sys.platform == "darwin":
        return python(str(Path(task_platform.__file__)), "compare", str(PROJECT))
    return app("engine-compare")


def set_mode(mode):
    if mode == "automatic" and not WINDOWS:
        print("Monitoring continues. Native Engine DJ synchronization is not available on this platform.", flush=True)
    return app("sync-mode", mode)


def package(test):
    if sys.platform == "darwin":
        return package_macos(test)
    compiler = PROJECT / "packaging/windows/build.py"
    if test and not WINDOWS:
        raise ValueError("The Windows setup executable must be tested on a Windows desktop.")
    arguments = [str(compiler), *(("--test",) if test else ())]
    if VENV_PYTHON.is_file() and not WINDOWS:
        return python(*arguments)
    if sys.version_info < (3, 12):
        raise ValueError("Installer builds require Python 3.12 or newer. Run Install All first.")
    return run(sys.executable, *arguments)


def package_macos(test):
    environment = PROJECT / ".venv-macos-package"
    builder = PROJECT / "packaging/macos"
    executable = environment / "bin/python"

    if test:
        if not executable.is_file():
            executable = VENV_PYTHON
        if not executable.is_file():
            executable = Path(sys.executable)

        return run(str(executable), str(builder / "build.py"), "--test")

    result = create_venv(environment)
    if result:
        return result
    builder = PROJECT / "packaging/macos"
    executable = str(environment / "bin/python")
    result = run(executable, "-m", "pip", "install", "-r", str(builder / "requirements.txt"))
    return result or run(executable, str(builder / "build.py"))


def show_user_guide():
    guide = PROJECT / "src/engine_dj_auto_sync/User-Guide.txt"
    print(guide.read_text(encoding="utf-8"), end="")


def main(argv=None):
    handlers = {
        "setup": setup,
        "dashboard": lambda _: dashboard(),
        "start": lambda _: start(),
        "status": lambda _: status(),
        "log": lambda _: log(),
        "screen": lambda _: capture_screen(),
        "mode": lambda args: set_mode(args.mode),
        "inspect": lambda _: app("engine-inspect"),
        "target-playlist": lambda _: app("engine-inspect", "--target-playlist"),
        "compare": lambda _: compare(),
        "tests": lambda _: tests(),
        "git-status": lambda _: run("git", "status", "--short", "--branch"),
        "dependencies": lambda _: dependencies(),
        "syntax": lambda _: python("-m", "compileall", "-q", "src", "tests"),
        "version": lambda _: app("--version"),
        "init-config": lambda args: app("init-config", "--folder", args.folder),
        "playlists": lambda _: app("engine-inspect", "--list-playlists"),
        "autostart": lambda args: autostart(args.remove),
        "package": lambda args: package(args.test),
        "user-guide": lambda _: show_user_guide(),
    }
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in handlers:
        commands.add_parser(name)
    commands.choices["setup"].add_argument("--venv-only", action="store_true")
    commands.choices["setup"].add_argument("--no-start", action="store_true")
    commands.choices["mode"].add_argument("mode", choices=("automatic", "performance", "paused"))
    commands.choices["init-config"].add_argument("folder")
    commands.choices["autostart"].add_argument("--remove", action="store_true")
    commands.choices["package"].add_argument("--test", action="store_true")
    args = parser.parse_args(argv)
    try:
        return handlers[args.action](args) or 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print("AutoSync: {}".format(error), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())

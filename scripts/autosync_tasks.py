"""Shared entry point for the AutoSync VS Code tasks."""
import argparse
from collections import deque
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import sys
import time

import task_platform


SCRIPTS = Path(__file__).resolve().parent
PROJECT = SCRIPTS.parent
VENV = PROJECT / ".venv"
WINDOWS = sys.platform == "win32"
VENV_PYTHON = VENV / ("Scripts/python.exe" if WINDOWS else "bin/python")


def run(*arguments):
    return subprocess.call(arguments, cwd=PROJECT)


def python(*arguments):
    if not VENV_PYTHON.is_file():
        raise ValueError("Run Install All to create the project environment.")
    return run(str(VENV_PYTHON), *arguments)


def app(*arguments):
    return python("-m", "engine_dj_auto_sync", *arguments)


def mac_profile():
    return Path.home() / "Library/Application Support/Seventh Sun Studio/Engine DJ AutoSync"


def windows_profile():
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        raise ValueError("LOCALAPPDATA is unavailable for the current Windows user.")
    return Path(local) / "SeventhSunStudio" / "EngineDJAutoSync" / "profile"


def windows_runtime():
    import winreg
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\SeventhSunEngineDJAutoSync"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            location = winreg.QueryValueEx(key, "InstallLocation")[0]
            version = winreg.QueryValueEx(key, "DisplayVersion")[0]
    except OSError as error:
        raise ValueError("Install AutoSync for the current Windows user first.") from error
    runtime = Path(location) / "runtime" / version
    if not (runtime / "python.exe").is_file():
        raise ValueError(f"Installed AutoSync runtime not found: {runtime}")
    return runtime


def runtime_profile(environment):
    if environment == "production":
        if WINDOWS:
            return windows_profile()
        if sys.platform == "darwin":
            return mac_profile()
    return PROJECT


def runtime_app(environment, *arguments):
    profile = runtime_profile(environment)
    if profile == PROJECT:
        return app(*arguments)
    if not (profile / "config.json").is_file():
        raise ValueError(f"Installed AutoSync is not configured: {profile}")
    interpreter = windows_runtime() / "python.exe" if WINDOWS else VENV_PYTHON
    if not interpreter.is_file():
        raise ValueError("Run Install All to create the project environment.")
    return subprocess.call([str(interpreter), "-m", "engine_dj_auto_sync", *arguments], cwd=profile)


def open_macos_app(*, reveal=False):
    bundle = Path("/Applications/Seventh Sun Engine DJ AutoSync.app")
    if not bundle.is_dir():
        raise ValueError(f"Install AutoSync first: {bundle}")
    # The existing dashboard request protocol also works over SSH.
    if reveal:
        import json
        profile = mac_profile()
        config = profile / "config.json"
        if config.is_file():
            value = json.loads(config.read_text(encoding="utf-8-sig"))
            database = (profile / value.get("inventory_database", "data/library.db")).resolve()
            state = database.parent / (database.name + ".import")
            if state.is_dir():
                (state / "show-dashboard").touch()
    return run("/usr/bin/open", str(bundle))


def open_macos_development():
    if not VENV_PYTHON.is_file():
        raise ValueError("Run Install All to create the project environment.")
    # Terminal starts the development GUI in the local desktop, not the SSH session.
    directory = PROJECT / "data"
    directory.mkdir(exist_ok=True)
    launcher = directory / "open-development.command"
    launcher.write_text(
        "#!/bin/sh\ncd " + shlex.quote(str(PROJECT)) + " || exit 1\n"
        + "exec " + shlex.quote(str(VENV_PYTHON)) + " -m engine_dj_auto_sync gui\n",
        encoding="utf-8",
    )
    launcher.chmod(0o700)
    return run("/usr/bin/open", "-a", "Terminal", str(launcher))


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


def windows_session():
    import ctypes
    session = ctypes.c_uint()
    if not ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session)):
        raise OSError("Could not identify the Windows login session.")
    return session.value


def open_windows_production():
    profile = windows_profile()
    interpreter = windows_runtime() / "pythonw.exe"
    if not interpreter.is_file() or not profile.is_dir():
        raise ValueError(f"Installed AutoSync is incomplete: {profile}")
    if windows_session() == 0:
        return windows_script("Open-Production.ps1", "-Interpreter", str(interpreter), "-Profile", str(profile))
    # The installed GUI already handles duplicate launches and dashboard requests.
    subprocess.Popen([str(interpreter), "-m", "engine_dj_auto_sync", "gui"], cwd=profile)
    return 0


def dashboard(environment):
    if sys.platform == "darwin":
        return open_macos_app(reveal=True) if environment == "production" else open_macos_development()
    if WINDOWS:
        if environment == "production":
            return open_windows_production()
        if windows_session() == 0:
            return windows_script("Open-Dashboard.ps1")
        gui_python = VENV_PYTHON.with_name("pythonw.exe")
        if gui_python.is_file():
            return run(str(gui_python), "-m", "engine_dj_auto_sync", "gui")
    return app("gui")


def tests():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return windows_control("Tests") if WINDOWS else python("-m", "pytest", "-q")


def log(environment):
    profile = runtime_profile(environment)
    if environment == "production" and not profile.is_dir():
        raise ValueError(f"Installed AutoSync profile not found: {profile}")
    return follow_log(profile / "logs/engine_dj_auto_sync.log")


def follow_log(path):
    print("Following {}. Ctrl+C stops the viewer.".format(path), flush=True)
    if not path.is_file():
        print("Waiting for the log file to be created.", flush=True)
    identity = None
    position = 0
    initial = True
    while True:
        try:
            with path.open("rb") as stream:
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


def capture_screen(environment):
    if WINDOWS:
        interpreter = windows_runtime() / "pythonw.exe" if environment == "production" else VENV_PYTHON.with_name("pythonw.exe")
        return windows_script("Show-DesktopScreenshot.ps1", "-Interpreter", str(interpreter))
    return task_platform.capture_screen(PROJECT)


def autostart(remove):
    if WINDOWS:
        return windows_script("Uninstall-AutoSync.ps1" if remove else "Install-AutoSync.ps1")
    task_platform.autostart(PROJECT, VENV_PYTHON, remove)
    return 0


def start(environment):
    if sys.platform == "darwin":
        return open_macos_app() if environment == "production" else open_macos_development()
    if WINDOWS:
        return open_windows_production() if environment == "production" else windows_control("Start")
    return app("watch")


def status(environment):
    return windows_control("Status") if WINDOWS and environment == "dev" else runtime_app(environment, "sync-status")


def compare(environment):
    if sys.platform == "darwin":
        return python(str(Path(task_platform.__file__)), "compare", str(runtime_profile(environment)))
    return runtime_app(environment, "engine-compare")


def set_mode(environment, mode):
    if mode == "automatic" and not WINDOWS and sys.platform != "darwin":
        print("Monitoring continues. Native Engine DJ synchronization is not available on this platform.", flush=True)
    return runtime_app(environment, "sync-mode", mode)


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
    if test and WINDOWS and windows_session() == 0:
        return windows_script("Test-Installer.ps1", "-Interpreter", sys.executable,
                              "-Builder", str(compiler))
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
        "dashboard": lambda args: dashboard(args.environment),
        "start": lambda args: start(args.environment),
        "status": lambda args: status(args.environment),
        "log": lambda args: log(args.environment),
        "screen": lambda args: capture_screen(args.environment),
        "mode": lambda args: set_mode(args.environment, args.mode),
        "inspect": lambda args: runtime_app(args.environment, "engine-inspect"),
        "target-playlist": lambda args: runtime_app(args.environment, "engine-inspect", "--target-playlist"),
        "compare": lambda args: compare(args.environment),
        "tests": lambda _: tests(),
        "git-status": lambda _: run("git", "status", "--short", "--branch"),
        "dependencies": lambda _: dependencies(),
        "syntax": lambda _: python("-m", "compileall", "-q", "src", "tests"),
        "version": lambda _: app("--version"),
        "init-config": lambda args: app("init-config", "--folder", args.folder),
        "playlists": lambda args: runtime_app(args.environment, "engine-inspect", "--list-playlists"),
        "autostart": lambda args: autostart(args.remove),
        "package": lambda args: package(args.test),
        "user-guide": lambda _: show_user_guide(),
    }
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", choices=("dev", "production"), default="production",
                        help="Runtime profile on Windows and macOS; independent of build and test tasks")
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
        if (WINDOWS or sys.platform == "darwin") and args.action in {
            "dashboard", "start", "status", "log", "mode", "inspect", "target-playlist", "playlists", "compare", "screen"
        }:
            print(f"AutoSync environment: {args.environment} | {runtime_profile(args.environment)}", flush=True)
        return handlers[args.action](args) or 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print("AutoSync: {}".format(error), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())

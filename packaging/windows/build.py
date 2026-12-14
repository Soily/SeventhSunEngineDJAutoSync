"""Build the offline Windows x64 AutoSync installer with NSIS."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
from urllib.request import urlopen, urlretrieve
import zipfile


ROOT = Path(__file__).resolve().parents[2]
PYTHON = "3.13.17"
PYTHON_HASH = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"
DEPENDENCIES = ("PySide6-Essentials==6.12.1", "shiboken6==6.12.1", "Pillow==13.0.0")
NSIS_PACKAGE = "nsis-3.13"
NSIS_HASH = "ba63dffc4410ee89193e1cb5a41989991bd77c61068da17e3156d136b7b0b3d8"
NSIS_URLS = (
    f"https://downloads.sourceforge.net/project/nsis/NSIS%203/3.13/{NSIS_PACKAGE}.zip",
    f"https://fossies.org/windows/misc/{NSIS_PACKAGE}.zip",
)


def stage_runtime(build, runtime):
    archive = build / f"python-{PYTHON}-embed-amd64.zip"
    if not archive.is_file():
        urlretrieve(f"https://www.python.org/ftp/python/{PYTHON}/{archive.name}", archive)
    with archive.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    if checksum != PYTHON_HASH:
        raise ValueError(f"Unexpected Python archive checksum. Remove {archive} and retry.")
    with zipfile.ZipFile(archive) as embedded:
        embedded.extractall(runtime)
    (runtime / "python313._pth").write_text("python313.zip\n.\n", encoding="ascii")
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "--no-compile", "--only-binary=:all:",
         "--platform", "win_amd64", "--python-version", "3.13",
         "--target", str(runtime), *DEPENDENCIES],
        check=True,
    )
    shutil.copytree(ROOT / "src/engine_dj_auto_sync", runtime / "engine_dj_auto_sync",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copyfile(ROOT / "LICENSE", runtime / "AutoSync-license.txt")
    shutil.copyfile(Path(__file__).with_name("AutoSync.ico"), runtime / "AutoSync.ico")
    shutil.copytree(Path(__file__).with_name("licenses"), runtime / "licenses")
    terms = (ROOT / "packaging/User-notice.txt").read_text(encoding="utf-8")
    third_party = (runtime / "licenses/Third-party-notices.txt").read_text(encoding="utf-8")
    (runtime / "Installer-notice.txt").write_text(terms + "\n\n" + third_party, encoding="utf-8-sig")


def portable_makensis(build):
    directory = build / NSIS_PACKAGE
    compiler = directory / "makensis.exe"
    if compiler.is_file():
        return str(compiler)

    print("Setting up the portable NSIS compiler in the build directory.", flush=True)
    curl = shutil.which("curl")
    with TemporaryDirectory(dir=build) as temp:
        archive = Path(temp) / f"{NSIS_PACKAGE}.zip"
        failures = []
        for url in NSIS_URLS:
            try:
                if curl:
                    result = subprocess.run(
                        [curl, "--fail", "--silent", "--show-error", "--location",
                         "--max-time", "12", "--output", str(archive), url],
                        capture_output=True, text=True,
                    )
                    if result.returncode:
                        raise OSError(result.stderr.strip())
                else:
                    with urlopen(url, timeout=10) as response, archive.open("wb") as stream:
                        shutil.copyfileobj(response, stream)
                with archive.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != NSIS_HASH:
                        raise ValueError("download checksum did not match")
            except (OSError, ValueError) as error:
                failures.append(f"{url}: {error}")
                continue
            break
        else:
            details = "\n".join(failures)
            raise SystemExit(f"Could not download the verified NSIS compiler.\n{details}")

        with zipfile.ZipFile(archive) as package:
            package.extractall(temp)
        extracted = Path(temp) / NSIS_PACKAGE
        if not (extracted / "makensis.exe").is_file():
            raise SystemExit("The NSIS archive does not contain makensis.exe.")
        extracted.rename(directory)
    return str(compiler)


def find_makensis(explicit, build):
    if explicit:
        return explicit
    on_path = shutil.which("makensis")
    if on_path:
        return on_path
    if sys.platform == "win32":
        for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            directory = os.environ.get(key)
            if directory:
                candidate = Path(directory) / "NSIS" / "makensis.exe"
                if candidate.is_file():
                    return str(candidate)
        return portable_makensis(build)
    raise SystemExit("Install NSIS 3.11+ or pass --makensis with the compiler path.")


def test_installation(output, version):
    if sys.platform != "win32":
        raise SystemExit("Run Test Windows Installer from a local Windows desktop.")
    if not output.is_file():
        raise SystemExit(f"Build Windows Installer first. Missing {output}")

    import winreg

    print(f"Opening {output.name}. Complete Setup to verify the installed runtime.", flush=True)
    subprocess.run([str(output)], check=True)
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\SeventhSunEngineDJAutoSync"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
        installed_version = winreg.QueryValueEx(key, "DisplayVersion")[0]
        location = winreg.QueryValueEx(key, "InstallLocation")[0]
    if installed_version != version:
        raise SystemExit(f"Expected version {version}, found {installed_version}.")
    runtime = Path(location) / "runtime" / version
    probe = (
        "import sqlite3; from pathlib import Path; import engine_dj_auto_sync as app; "
        "from PySide6.QtWidgets import QApplication; from PIL import Image; "
        f"assert app.__version__ == {version!r}; "
        "qt = QApplication([]); assert qt.platformName() == 'windows'; "
        "assert (Path(app.__file__).parent / 'windows' / 'ImportTrack.ps1').is_file(); "
        "assert (Path(app.__file__).parent / 'User-Guide.txt').is_file(); "
        "from engine_dj_auto_sync.gui import app_icon; assert not app_icon().pixmap(32, 32).isNull(); "
        "assert Image.new('RGB', (1, 1)).size == (1, 1); "
        "assert sqlite3.connect(':memory:').execute('SELECT 1').fetchone() == (1,)"
    )
    subprocess.run([str(runtime / "python.exe"), "-c", probe],
                   cwd=runtime, check=True, timeout=30)
    print(f"Installed AutoSync {version} launched with Qt, Pillow and SQLite.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--makensis", help="Path to the NSIS compiler")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--test", action="store_true", help="Run the built setup and verify the installed runtime")
    mode.add_argument("--build-and-test", action="store_true", help="Build and test the installer on Windows")
    args = parser.parse_args()
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    build = ROOT / "build/windows-installer"
    output = ROOT / "dist" / f"SeventhSunEngineDJAutoSync-{version}-Windows-x64-Setup.exe"
    if args.test:
        test_installation(output, version)
        return
    if args.build_and_test and sys.platform != "win32":
        raise SystemExit("Run Test Windows Installer from a local Windows desktop.")
    build.mkdir(parents=True, exist_ok=True)
    makensis = find_makensis(args.makensis, build)
    output.parent.mkdir(exist_ok=True)
    runtime = build / "runtime"
    if runtime.exists():
        shutil.rmtree(runtime)
    runtime.mkdir()
    stage_runtime(build, runtime)
    flag = "/" if sys.platform == "win32" else "-"
    subprocess.run(
        [makensis, f"{flag}DVERSION={version}", f"{flag}DPAYLOAD={runtime}",
         f"{flag}DOUTPUT={output}", str(Path(__file__).with_name("setup.nsi"))],
        check=True,
    )
    print(output)
    if args.build_and_test:
        test_installation(output, version)


if __name__ == "__main__":
    main()

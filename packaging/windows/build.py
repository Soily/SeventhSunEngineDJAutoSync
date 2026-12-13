"""Build the offline Windows x64 AutoSync installer with NSIS."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib
from urllib.request import urlretrieve
import zipfile


ROOT = Path(__file__).resolve().parents[2]
PYTHON = "3.13.17"
PYTHON_HASH = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"
DEPENDENCIES = ("PySide6-Essentials==6.12.1", "shiboken6==6.12.1", "Pillow==13.0.0")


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
    shutil.copytree(Path(__file__).with_name("licenses"), runtime / "licenses")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--makensis", default="makensis")
    args = parser.parse_args()
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    build = ROOT / "build/windows-installer"
    output = ROOT / "dist" / f"SeventhSunEngineDJAutoSync-{version}-Windows-x64-Setup.exe"
    build.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(exist_ok=True)
    runtime = build / "runtime"
    if runtime.exists():
        shutil.rmtree(runtime)
    runtime.mkdir()
    stage_runtime(build, runtime)
    flag = "/" if sys.platform == "win32" else "-"
    subprocess.run(
        [args.makensis, f"{flag}DVERSION={version}", f"{flag}DPAYLOAD={runtime}",
         f"{flag}DOUTPUT={output}", str(Path(__file__).with_name("setup.nsi"))],
        check=True,
    )
    print(output)


if __name__ == "__main__":
    main()

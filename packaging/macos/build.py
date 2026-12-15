"""Build an offline native macOS installer for the current architecture."""
import argparse
import hashlib
import html
from importlib.metadata import distribution
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory
import tomllib
from urllib.request import urlopen
from xml.etree import ElementTree as ET


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NAME = "Seventh Sun Engine DJ AutoSync"
PACKAGE_ID = "com.seventhsunstudio.enginedj.autosync.pkg"


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def app_signing_identity(configured=None):
    if configured:
        return configured
    result = subprocess.run(
        ["/usr/bin/security", "find-identity", "-v", "-p", "codesigning"],
        check=True, capture_output=True, text=True, timeout=15,
    )
    identities = dict(re.findall(
        r'^\s*\d+\)\s+([0-9A-F]{40})\s+"(Developer ID Application: [^"]+)"',
        result.stdout, re.MULTILINE,
    ))
    if len(identities) > 1:
        choices = ", ".join(f"{name} [{fingerprint}]" for fingerprint, name in identities.items())
        raise ValueError(f"Multiple Developer ID Application identities: {choices}. "
                         "Select one with --app-identity or AUTOSYNC_MAC_APP_IDENTITY.")
    return next(iter(identities), None)


def check_signing_access(identity, keychain=None):
    with TemporaryDirectory(prefix="autosync-signing-") as directory:
        probe = Path(directory) / "signing-check"
        shutil.copy("/usr/bin/true", probe)
        command = ["/usr/bin/codesign", "--force", "--sign", identity, "--timestamp=none"]
        if keychain:
            command.extend(["--keychain", keychain])
        command.append(str(probe))
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode == 0:
            return
        if "errSecInternalComponent" in result.stderr:
            if not sys.stdin.isatty():
                if keychain:
                    raise ValueError(f"codesign cannot use {identity!r} in {keychain}: "
                                     f"{result.stderr.strip()}")
                raise ValueError("macOS cannot access the signing key. Run the task in an interactive "
                                 "terminal so security can prompt to unlock the keychain.")
            print("Unlock the macOS keychain to use the Developer ID signing key.", flush=True)
            run("/usr/bin/security", "unlock-keychain", *([keychain] if keychain else []))
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode == 0:
                return
            if "errSecInternalComponent" in result.stderr:
                raise ValueError("codesign still cannot use the Developer ID key after unlocking. "
                                 "Try signing in Terminal.app on the Mac and allow codesign access.")
        detail = result.stderr.strip() or result.stdout.strip()
        raise ValueError(f"Developer ID signing check failed: {detail}")


def refresh_signing_keychain(keychain, password):
    if keychain and password is not None:
        result = subprocess.run(["/usr/bin/security", "unlock-keychain", "-p", password, keychain],
                                capture_output=True, text=True)
        if result.returncode:
            raise ValueError(f"Cannot unlock configured signing keychain: {keychain}")


def build_product(command, keychain=None):
    """Retry the actual installer signing operation after a Keychain unlock."""
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode and any(marker in result.stderr for marker in (
        "-25308", "CSSMERR_CSP_NO_USER_INTERACTION", "errSecInteractionNotAllowed",
        "errKCInteractionNotAllowed",
    )):
        if sys.stdin.isatty():
            print("Unlock the macOS keychain to use the Developer ID Installer key.", flush=True)
            run("/usr/bin/security", "unlock-keychain", *([keychain] if keychain else []))
            result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            print("Installer key access failed. In Terminal.app on the Mac, allow "
                  "the installer signing tool to access the private Developer ID Installer key. "
                  "Then run Build Release Installer again.", file=sys.stderr, flush=True)
    if result.stdout:
        print(result.stdout, end="", flush=True)
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr, flush=True)
    result.check_returncode()


def notices(directory):
    shutil.copytree(ROOT / "packaging/windows/licenses", directory, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("Third-party-notices.txt"))
    shutil.copyfile(ROOT / "LICENSE", directory / "AutoSync-license.txt")
    shutil.copyfile(HERE.parent / "User-notice.txt", directory / "User-notice.txt")

    dependencies = {}
    for package in ("PySide6-Essentials", "shiboken6", "PyInstaller"):
        dist = distribution(package)
        dependencies[package] = dist.version
        for item in dist.files or []:
            if any(part.endswith(".dist-info") for part in item.parts) and (
                "licenses" in item.parts or item.name.upper().startswith(("LICENSE", "COPYING", "NOTICE"))
            ):
                destination = directory / package / Path(*item.parts[1:])
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(dist.locate_file(item), destination)

    python = platform.python_version()
    python_license = next((path for path in (
        Path(sysconfig.get_path("stdlib")) / "LICENSE.txt",
        Path(sys.base_prefix) / "LICENSE",
        Path(sys.base_prefix) / "LICENSE.txt",
    ) if path.is_file()), None)
    if python_license is not None:
        shutil.copyfile(python_license, directory / "Python-license.txt")
    else:
        with urlopen(f"https://raw.githubusercontent.com/python/cpython/v{python}/LICENSE", timeout=30) as source:
            (directory / "Python-license.txt").write_bytes(source.read())
    qt = dependencies["PySide6-Essentials"]
    pyinstaller = dependencies["PyInstaller"]
    qt_series = ".".join(qt.split(".")[:2])
    (directory / "Third-party-notices.txt").write_text(f"""+Bundled open-source software

• Python {python}, licensed under the Python Software Foundation License and
  other licenses in Python-license.txt. Source: https://www.python.org/ftp/python/{python}/
  Upstream dependency inventory: https://github.com/python/cpython/blob/v{python}/Misc/sbom.spdx.json
• SQLite, included with Python, is in the public domain.
  https://www.sqlite.org/copyright.html
• PySide6 Essentials {qt}, Shiboken6 {dependencies["shiboken6"]}, and Qt {qt}
  shared libraries. AutoSync uses the LGPL v3 option for LGPL-covered
  components. See LGPL-3.0.txt, GPL-3.0.txt, and the upstream copyright and
  third-party notices shipped with those libraries.
  Qt source: https://download.qt.io/official_releases/qt/{qt_series}/{qt}/single/
  Qt for Python source: https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-{qt}-src/
  Qt third-party notices: https://doc.qt.io/qt-{qt_series}/licenses-used-in-qt.html
• PyInstaller {pyinstaller} bootloader, GPL with the PyInstaller distribution
  exception. See the included PyInstaller license.
  Source: https://github.com/pyinstaller/pyinstaller/tree/v{pyinstaller}

The Qt and Qt for Python libraries are dynamically linked and can be
replaced with compatible builds. Reverse engineering to debug modifications
to LGPL components is permitted under the LGPL. macOS may require local
re-signing of a modified application bundle. The full license texts and
available upstream notices are inside the application's Contents/Resources/licenses.
""", encoding="utf-8")


def distribution_xml(path, version, architecture):
    root = ET.Element("installer-gui-script", {"minSpecVersion": "2"})
    ET.SubElement(root, "title").text = NAME
    ET.SubElement(root, "background", {"file": "InstallerLogo.png", "mime-type": "image/png",
                                      "alignment": "bottomleft", "scaling": "none"})
    ET.SubElement(root, "options", {"customize": "never", "hostArchitectures": architecture})
    ET.SubElement(root, "domains", {"enable_localSystem": "true", "enable_currentUserHome": "false",
                                      "enable_anywhere": "false"})
    volume = ET.SubElement(root, "volume-check", {"script": "true"})
    ET.SubElement(ET.SubElement(volume, "allowed-os-versions"), "os-version", {"min": "14.0"})
    ET.SubElement(root, "readme", {"file": "User-Guide.txt", "mime-type": "text/plain"})
    ET.SubElement(root, "license", {"file": "License.html", "mime-type": "text/html"})
    ET.SubElement(root, "conclusion", {"file": "Conclusion.html", "mime-type": "text/html"})
    ET.SubElement(ET.SubElement(root, "choices-outline"), "line", {"choice": "app"})
    choice = ET.SubElement(root, "choice", {"id": "app", "visible": "false"})
    ET.SubElement(choice, "pkg-ref", {"id": PACKAGE_ID})
    ET.SubElement(root, "pkg-ref", {"id": PACKAGE_ID, "version": version}).text = "AutoSync.pkg"
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def check_runtime(app, version):
    with (app / "Contents/Info.plist").open("rb") as stream:
        actual = plistlib.load(stream)["CFBundleShortVersionString"]
    if actual != version:
        raise SystemExit(f"Expected AutoSync {version}, found {actual}.")
    print(f"Checking packaged runtime: {app}", flush=True)
    try:
        run(app / "Contents/MacOS/AutoSync", "--self-test",
            env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), timeout=90)
    except subprocess.TimeoutExpired as error:
        raise SystemExit(f"The packaged runtime check timed out after {error.timeout} seconds. "
                         "The last Self-test line shows which check was running.") from None


def receipt():
    result = subprocess.run(["/usr/sbin/pkgutil", "--pkg-info-plist", PACKAGE_ID],
                            capture_output=True)
    return plistlib.loads(result.stdout) if result.returncode == 0 else {}


def test_installation(output, version):
    previous = receipt().get("install-time")
    print(f"Opening {output.name}. Complete Setup and close Installer to verify the app.",
          flush=True)
    run("/usr/bin/open", "-W", "-n", "-a", "Installer", output)
    installed = receipt()
    if installed.get("pkg-version") != version or installed.get("install-time") in (None, previous):
        raise SystemExit("No new installation of the expected package was recorded.")
    check_runtime(Path("/Applications") / f"{NAME}.app", version)
    print(f"Installed AutoSync {version} passed the Qt, Vision, and SQLite checks.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-identity",
                        help="Developer ID Application signing identity (default: detect from Keychain)")
    parser.add_argument("--installer-identity", help="Developer ID Installer signing identity")
    parser.add_argument("--notary-profile", help="Keychain profile for xcrun notarytool")
    parser.add_argument("--notary-keychain", help="Optional keychain containing the notary profile")
    parser.add_argument("--test", action="store_true",
                        help="Test an existing installer without rebuilding")
    args = parser.parse_args()
    if sys.platform != "darwin" or platform.machine() not in ("arm64", "x86_64"):
        parser.error("Use native Python on an Apple Silicon or Intel Mac.")
    with (ROOT / "pyproject.toml").open("rb") as project:
        version = tomllib.load(project)["project"]["version"]

    arch = platform.machine()

    if args.test:
        output = ROOT / "dist" / (
            f"SeventhSunEngineDJAutoSync-{version}-macOS-{arch}-test.pkg"
        )

        if not output.is_file():
            output = ROOT / "dist" / (
                f"SeventhSunEngineDJAutoSync-{version}-macOS-{arch}.pkg"
            )

        if not output.is_file():
            raise SystemExit(
                f"No existing installer for AutoSync {version} ({arch}). "
                "Run Build Installer first."
            )

        print(f"Testing existing installer: {output}", flush=True)
        test_installation(output, version)
        return

    try:
        identity = app_signing_identity(args.app_identity or os.getenv("AUTOSYNC_MAC_APP_IDENTITY"))
    except (ValueError, subprocess.SubprocessError) as error:
        parser.error(str(error))
    if args.installer_identity and not identity:
        parser.error("Installer signing requires a Developer ID-signed application.")
    if args.notary_profile and not args.installer_identity:
        parser.error("Notarization requires both Developer ID signing identities.")
    signing_keychain = os.getenv("AUTOSYNC_MAC_SIGNING_KEYCHAIN") or os.getenv("SSS_SIGNING_KEYCHAIN")
    signing_password = os.environ.pop("KEYCHAIN_PASSWORD", None)
    if identity:
        try:
            refresh_signing_keychain(signing_keychain, signing_password)
            check_signing_access(identity, signing_keychain)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            parser.error(str(error))

    stage = ROOT / "build" / "macos-installer" / arch
    stage.mkdir(parents=True, exist_ok=True)
    licenses = stage / "notices"
    notices(licenses)
    env = dict(os.environ, AUTOSYNC_MAC_STAGE=str(stage), AUTOSYNC_MAC_VERSION=version,
               AUTOSYNC_MAC_ARCH=arch,
               MACOSX_DEPLOYMENT_TARGET="14.0")
    if identity:
        env["AUTOSYNC_MAC_APP_IDENTITY"] = identity
        if signing_keychain:
            env["AUTOSYNC_MAC_SIGNING_KEYCHAIN"] = signing_keychain
            env["PYINSTALLER_STRICT_BUNDLE_CODESIGN_ERROR"] = "1"
        print(f"Signing AutoSync with Developer ID Application identity: {identity}", flush=True)
    else:
        env.pop("AUTOSYNC_MAC_APP_IDENTITY", None)
        print("No Developer ID Application identity found. Building an ad-hoc test app. "
              "macOS may request permissions after reinstalling it.", flush=True)
    run("/usr/bin/xcrun", "swiftc", "-O", "-target", f"{arch}-apple-macosx14.0",
        ROOT / "src/engine_dj_auto_sync/macos/mac_playlist.swift",
        "-o", stage / "autosync-vision", env=env)
    refresh_signing_keychain(signing_keychain, signing_password)
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--workpath", stage / "work", "--distpath", stage / "app", HERE / "AutoSync.spec", env=env)
    app = stage / "app" / f"{NAME}.app"
    run("/usr/bin/codesign", "--verify", "--deep", "--strict", app)
    run("/usr/bin/pkgbuild", "--component", app, "--install-location", "/Applications",
        "--identifier", PACKAGE_ID, "--version", version, stage / "AutoSync.pkg")
    resources = stage / "resources"
    resources.mkdir(exist_ok=True)
    shutil.copyfile(ROOT / "src/engine_dj_auto_sync/User-Guide.txt", resources / "User-Guide.txt")
    run("/usr/bin/sips", "-Z", "112", ROOT / "src/engine_dj_auto_sync/assets/seventh-sun.png",
        "--out", resources / "InstallerLogo.png")
    terms = [html.escape((licenses / filename).read_text(encoding="utf-8"))
             for filename in ("User-notice.txt", "Third-party-notices.txt")]
    (resources / "License.html").write_text(
        '<html><meta charset="utf-8"><body><pre>' + "\n\n".join(terms) + "</pre></body></html>",
        encoding="utf-8",
    )
    (resources / "Conclusion.html").write_text(
        "<html><body><p>Open <b>Seventh Sun Engine DJ AutoSync</b> from Applications. "
        "You can set up your library immediately. AutoSync reports any missing permissions "
        "in the dashboard when you enable Automatic Sync."
        "</p></body></html>", encoding="utf-8",
    )
    distribution = stage / "Distribution.xml"
    distribution_xml(distribution, version, arch)
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    suffix = "" if args.notary_profile else "-test"
    output = dist / f"SeventhSunEngineDJAutoSync-{version}-macOS-{arch}{suffix}.pkg"
    signing = ["--sign", args.installer_identity] if args.installer_identity else []
    command = ["/usr/bin/productbuild", "--distribution", distribution, "--resources", resources,
               "--package-path", stage, *signing, output]
    if args.installer_identity and signing_keychain:
        # Match the existing VST release flow: build unsigned, then sign explicitly.
        with TemporaryDirectory(prefix="autosync-productsign-") as temporary:
            unsigned = Path(temporary) / "unsigned.pkg"
            run("/usr/bin/productbuild", "--distribution", distribution, "--resources", resources,
                "--package-path", stage, unsigned)
            refresh_signing_keychain(signing_keychain, signing_password)
            build_product(["/usr/bin/productsign", "--sign", args.installer_identity,
                           "--keychain", signing_keychain, unsigned, output], signing_keychain)
    elif args.installer_identity:
        build_product(command)
    else:
        run(*command)
    if args.notary_profile:
        if not args.notary_keychain or args.notary_keychain == signing_keychain:
            refresh_signing_keychain(signing_keychain, signing_password)
        keychain = ["--keychain", args.notary_keychain] if args.notary_keychain else []
        run("/usr/bin/xcrun", "notarytool", "submit", output,
            "--keychain-profile", args.notary_profile, *keychain, "--wait")
        run("/usr/bin/xcrun", "stapler", "staple", output)
        run("/usr/bin/xcrun", "stapler", "validate", output)
        run("/usr/sbin/pkgutil", "--check-signature", output)
        run("/usr/sbin/spctl", "--assess", "--type", "install", output)
    with output.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    output.with_suffix(".pkg.sha256").write_text(f"{checksum}  {output.name}\n", encoding="ascii")
    print(output)


if __name__ == "__main__":
    main()

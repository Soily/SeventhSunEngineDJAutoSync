"""Build the native macOS release package using existing signing credentials."""
import os
import re
import shlex
import subprocess
import sys

import autosync_tasks as tasks

DEFAULT_PROFILE = "SeventhSunStudio-Local-Notary"


def identity(kind, configured, listing):
    if configured:
        return configured
    matches = dict(re.findall(
        rf'^\s*\d+\)\s+([0-9A-Fa-f]{{40}})\s+"(Developer ID {kind}: [^"]+)"',
        listing, re.MULTILINE,
    ))
    if len(matches) != 1:
        raise ValueError(f"Select a Developer ID {kind} identity with "
                         f"AUTOSYNC_MAC_{'APP' if kind == 'Application' else 'INSTALLER'}_IDENTITY.")
    return next(iter(matches.values()))


def notary_keychain(profile):
    configured = os.getenv("AUTOSYNC_MAC_NOTARY_KEYCHAIN") or os.getenv("SSS_SIGNING_KEYCHAIN")
    command = ["/usr/bin/xcrun", "notarytool", "history", "--keychain-profile", profile]
    candidates = [configured] if configured else [None]
    if not configured:
        result = subprocess.run(["/usr/bin/security", "list-keychains", "-d", "user"],
                                check=True, capture_output=True, text=True)
        candidates.extend(shlex.split(result.stdout))
    for keychain in dict.fromkeys(candidates):
        extra = ["--keychain", keychain] if keychain else []
        result = subprocess.run(command + extra, capture_output=True, text=True)
        if result.returncode == 0:
            return keychain
    raise ValueError(f"Cannot access notarization profile {profile!r}. Check the existing "
                     "Keychain or set AUTOSYNC_MAC_NOTARY_KEYCHAIN to its path. "
                     f"Apple's response: {result.stderr.strip()}")


def build():
    if sys.platform != "darwin":
        raise ValueError("Run the macOS release task on a Mac.")
    signing_keychain = os.getenv("AUTOSYNC_MAC_SIGNING_KEYCHAIN") or os.getenv("SSS_SIGNING_KEYCHAIN")
    password = os.environ.pop("KEYCHAIN_PASSWORD", None)
    if signing_keychain and password is not None:
        result = subprocess.run(["/usr/bin/security", "unlock-keychain", "-p", password, signing_keychain],
                                capture_output=True, text=True)
        if result.returncode:
            raise ValueError(f"Cannot unlock configured signing keychain: {signing_keychain}")
    command = ["/usr/bin/security", "find-identity", "-v"]
    if signing_keychain:
        command.append(signing_keychain)
    listing = subprocess.run(command, check=True, capture_output=True, text=True).stdout
    app = identity("Application", os.getenv("AUTOSYNC_MAC_APP_IDENTITY"), listing)
    installer = identity("Installer", os.getenv("AUTOSYNC_MAC_INSTALLER_IDENTITY"), listing)
    profile = os.getenv("AUTOSYNC_MAC_NOTARY_PROFILE") or os.getenv("SSS_NOTARY_PROFILE") or DEFAULT_PROFILE
    keychain = notary_keychain(profile)
    environment = tasks.PROJECT / ".venv-macos-package"
    builder = tasks.PROJECT / "packaging/macos"
    result = tasks.create_venv(environment)
    if result:
        return result
    executable = str(environment / "bin/python")
    result = tasks.run(executable, "-m", "pip", "install", "-r", str(builder / "requirements.txt"))
    if result:
        return result
    print(f"Building signed and notarized release using profile {profile}.", flush=True)
    extra = ["--notary-keychain", keychain] if keychain else []
    if password is not None:
        os.environ["KEYCHAIN_PASSWORD"] = password
    try:
        return tasks.run(executable, str(builder / "build.py"),
                         "--app-identity", app, "--installer-identity", installer,
                         "--notary-profile", profile, *extra)
    finally:
        if password is not None:
            os.environ.pop("KEYCHAIN_PASSWORD", None)


if __name__ == "__main__":
    try:
        sys.exit(build())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"AutoSync release: {error}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)

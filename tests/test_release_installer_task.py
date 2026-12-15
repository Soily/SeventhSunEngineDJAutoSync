import importlib
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import Mock

import pytest


@pytest.fixture
def release(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    module = importlib.import_module("build_release_installer")
    for name in ("AUTOSYNC_MAC_APP_IDENTITY", "AUTOSYNC_MAC_INSTALLER_IDENTITY",
                 "AUTOSYNC_MAC_NOTARY_PROFILE", "AUTOSYNC_MAC_NOTARY_KEYCHAIN",
                 "SSS_NOTARY_PROFILE", "SSS_SIGNING_KEYCHAIN"):
        monkeypatch.delenv(name, raising=False)
    return module


def listing():
    return (f'  1) {"A" * 40} "Developer ID Application: Example (TEAM)"\n'
            f'  2) {"B" * 40} "Developer ID Installer: Example (TEAM)"\n'
            f'  3) {"B" * 40} "Developer ID Installer: Example (TEAM)"\n')


def test_duplicate_identities(release):
    assert release.identity("Installer", None, listing()) == "Developer ID Installer: Example (TEAM)"
    assert release.identity("Application", "explicit", "") == "explicit"


def test_profile_in_separate_keychain(release, monkeypatch):
    keychain = "/example/Signing Keychain.keychain-db"
    def run(command, **kwargs):
        if command[0].endswith("security"):
            return CompletedProcess(command, 0, stdout=f'"{keychain}"\n')
        return CompletedProcess(command, 0 if command[-1] == keychain else 1, stderr="missing")
    monkeypatch.setattr(release.subprocess, "run", run)
    assert release.notary_keychain("existing-profile") == keychain


def test_build_passes_credentials_and_uses_existing_builder(release, monkeypatch):
    monkeypatch.setattr(release.sys, "platform", "darwin")
    monkeypatch.setattr(release.subprocess, "run", lambda *a, **k: CompletedProcess(a, 0, stdout=listing()))
    monkeypatch.setattr(release, "notary_keychain", lambda profile: "/example/signing.keychain-db")
    monkeypatch.setattr(release.tasks, "create_venv", Mock(return_value=0))
    run = Mock(return_value=0)
    monkeypatch.setattr(release.tasks, "run", run)
    assert release.build() == 0
    assert run.call_count == 2
    args = run.call_args.args
    assert args[1].endswith("packaging/macos/build.py")
    assert args[2:] == ("--app-identity", "Developer ID Application: Example (TEAM)",
                        "--installer-identity", "Developer ID Installer: Example (TEAM)",
                        "--notary-profile", "SeventhSunStudio-Local-Notary",
                        "--notary-keychain", "/example/signing.keychain-db")

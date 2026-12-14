from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from subprocess import CompletedProcess

import pytest


@pytest.fixture
def builder():
    source = Path(__file__).resolve().parents[1] / "packaging/macos/build.py"
    spec = spec_from_file_location("mac_installer_build", source)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def keychain_output(monkeypatch, builder, output):
    def find_identity(command, **kwargs):
        assert command == ["/usr/bin/security", "find-identity", "-v", "-p", "codesigning"]
        return CompletedProcess(command, 0, stdout=output)
    monkeypatch.setattr(builder.subprocess, "run", find_identity)


def test_repeated_fingerprint_is_one_signing_identity(monkeypatch, builder):
    fingerprint = "A" * 40
    app = f'{fingerprint} "Developer ID Application: Example (SAMPLETEAM)"'
    keychain_output(monkeypatch, builder, f"""
  1) {app}
  2) {app}
  3) {'B' * 40} "Apple Development: Example (SAMPLETEAM)"
  4) {app}
  5) {app}
     5 valid identities found
""")
    assert builder.app_signing_identity() == fingerprint


def test_multiple_developer_ids_require_a_selection(monkeypatch, builder):
    keychain_output(monkeypatch, builder, f"""
  1) {'A' * 40} "Developer ID Application: First (FIRSTTEAM)"
  2) {'B' * 40} "Developer ID Application: Second (SECONDTEAM)"
""")
    with pytest.raises(ValueError, match="Multiple Developer ID Application identities"):
        builder.app_signing_identity()
    assert builder.app_signing_identity("B" * 40) == "B" * 40


def test_build_host_without_developer_id_can_build_test_app(monkeypatch, builder):
    keychain_output(monkeypatch, builder, "     0 valid identities found\n")
    assert builder.app_signing_identity() is None

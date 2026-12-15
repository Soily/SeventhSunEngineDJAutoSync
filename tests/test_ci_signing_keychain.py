from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = spec_from_file_location(name, ROOT / path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_pyinstaller_uses_explicit_keychain_and_preserves_flags(monkeypatch):
    signing = load('ci_signing', 'packaging/macos/keychain_signing.py')
    original = Mock()
    native = SimpleNamespace(sign_binary=original)
    runner = Mock(return_value=CompletedProcess([], 0, stdout='', stderr=''))
    monkeypatch.setattr(signing.subprocess, 'run', runner)
    signing.configure(native, '/a signing.keychain-db')
    native.sign_binary('App.app', 'Developer ID', 'Entitlements.plist', deep=True)
    args = runner.call_args.args[0]
    assert args == ['/usr/bin/codesign', '--force', '--all-architectures',
                    '--sign', 'Developer ID', '--keychain', '/a signing.keychain-db',
                    '--timestamp', '--options=runtime', '--entitlements',
                    'Entitlements.plist', '--deep', 'App.app']
    native.sign_binary('adhoc', None)
    original.assert_called_once_with('adhoc', None, None, False)
    runner.assert_called_once()
    runner.return_value = CompletedProcess([], 1, stdout='', stderr='denied')
    with pytest.raises(RuntimeError, match='denied'):
        native.sign_binary('App.app', 'Developer ID')


def test_native_probe_does_not_fall_back_to_login_keychain(monkeypatch):
    builder = load('ci_builder', 'packaging/macos/build.py')
    monkeypatch.setattr(builder.shutil, 'copy', lambda src, dst: dst.write_bytes(b'probe'))
    runner = Mock(return_value=CompletedProcess([], 1, stdout='', stderr='errSecInternalComponent'))
    monkeypatch.setattr(builder.subprocess, 'run', runner)
    monkeypatch.setattr(builder.sys, 'stdin', SimpleNamespace(isatty=lambda: False))
    with pytest.raises(ValueError, match='jenkins-signing.keychain-db.*errSecInternalComponent'):
        builder.check_signing_access('Developer ID', '/jenkins-signing.keychain-db')
    assert runner.call_args.args[0][-3:-1] == ['--keychain', '/jenkins-signing.keychain-db']
    runner.assert_called_once()


def test_unlock_failure_does_not_leak_password(monkeypatch):
    builder = load('ci_builder', 'packaging/macos/build.py')
    runner = Mock(return_value=CompletedProcess([], 1, stdout='', stderr='secret'))
    monkeypatch.setattr(builder.subprocess, 'run', runner)
    with pytest.raises(ValueError) as error:
        builder.refresh_signing_keychain('/jenkins-signing.keychain-db', 'secret')
    assert 'secret' not in str(error.value)

from unittest.mock import Mock
import subprocess

from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.macos import startup
from engine_dj_auto_sync import platform_backend


def test_mac_startup_dispatch(monkeypatch):
    launch = Mock()
    monkeypatch.setattr(startup, 'prepare_engine', launch)
    monkeypatch.setattr(platform_backend.sys, 'platform', 'darwin')
    config, log = AppConfig(), Mock()
    platform_backend.prepare_engine(config, log)
    launch.assert_called_once_with(config, log)


def test_mac_startup_configured_bundle(tmp_path, monkeypatch):
    app = tmp_path / 'Custom Engine DJ.app'
    (app / 'Contents' / 'MacOS').mkdir(parents=True)
    run = Mock()
    monkeypatch.setattr(startup.subprocess, 'run', run)
    log = Mock()
    startup.prepare_engine(AppConfig(engine_executable=str(app)), log)
    run.assert_called_once_with(['/usr/bin/open', '-g', '-a', str(app.resolve())],
                                check=True, capture_output=True, text=True, timeout=30)
    log.info.assert_called_once()
    log.warning.assert_not_called()


def test_mac_startup_empty_is_manual(monkeypatch):
    run = Mock()
    monkeypatch.setattr(startup.subprocess, 'run', run)
    startup.prepare_engine(AppConfig(), Mock())
    run.assert_not_called()


def test_mac_startup_missing_bundle(tmp_path, monkeypatch):
    run = Mock()
    monkeypatch.setattr(startup.subprocess, 'run', run)
    log = Mock()
    startup.prepare_engine(AppConfig(engine_executable=str(tmp_path / 'Missing.app')), log)
    run.assert_not_called()
    log.warning.assert_called_once()


def test_mac_startup_failure_does_not_stop_monitoring(tmp_path, monkeypatch):
    app = tmp_path / 'Engine DJ.app'
    (app / 'Contents' / 'MacOS').mkdir(parents=True)
    run = Mock(side_effect=subprocess.CalledProcessError(1, 'open', stderr='Cannot open application'))
    monkeypatch.setattr(startup.subprocess, 'run', run)
    log = Mock()
    startup.prepare_engine(AppConfig(engine_executable=str(app)), log)
    log.warning.assert_called_once_with('Optional Engine DJ startup failed: %s', 'Cannot open application')


def test_installed_mac_starts_detected_engine_before_first_setup(tmp_path, monkeypatch, qtbot):
    from engine_dj_auto_sync.gui import tray
    from engine_dj_auto_sync import controller
    monkeypatch.setattr(controller, 'controller_path', lambda: tmp_path / 'controller.lock')

    calls = []
    monkeypatch.setattr(tray.sys, 'platform', 'darwin')
    monkeypatch.setattr(tray.sys, 'frozen', True, raising=False)
    engine = '/Applications/Engine DJ.app'
    monkeypatch.setattr(tray, 'discover_executable', lambda _: engine)
    monkeypatch.setattr(tray, 'prepare_engine', lambda config, _: calls.append(config.engine_executable))

    def wizard(config, path, *, wizard):
        assert wizard and config.engine_executable == engine
        calls.append('setup')
        return Mock(exec=Mock(return_value=0))

    monkeypatch.setattr(tray, 'Settings', wizard)
    assert tray.run_desktop(tmp_path / 'config.json', None, Mock(), False) == 0
    assert calls == [engine, 'setup']

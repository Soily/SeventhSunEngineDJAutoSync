"""Exercise the shared lease with actual separate interpreter processes."""
import logging
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest

from engine_dj_auto_sync import controller


@pytest.fixture
def shared_path(tmp_path, monkeypatch):
    path = tmp_path / 'controller.lock'
    monkeypatch.setattr(controller, 'controller_path', lambda: path)
    return path


def child(path, body):
    env = os.environ.copy()
    env['PYTHONPATH'] = str(Path(__file__).resolve().parents[1] / 'src')
    code = '''import os, sys
from pathlib import Path
from engine_dj_auto_sync import controller
controller.controller_path = lambda: Path(sys.argv[1])
''' + body
    return subprocess.run([sys.executable, '-c', code, str(path)], env=env,
                          capture_output=True, text=True, timeout=15)


def test_other_process_cannot_control_while_lease_held(shared_path):
    attempt = '''try:
    with controller.controller_lease():
        pass
except controller.ControllerUnavailable:
    sys.exit(23)
'''
    with controller.controller_lease():
        result = child(shared_path, attempt)
        assert result.returncode == 23, result.stderr
    result = child(shared_path, attempt)
    assert result.returncode == 0, result.stderr
    assert shared_path.exists()  # never unlink a live lock file


def test_process_crash_releases_lease(shared_path):
    result = child(shared_path, 'with controller.controller_lease():\n    os._exit(17)\n')
    assert result.returncode == 17, result.stderr
    with controller.controller_lease():
        assert shared_path.exists()


def test_body_error_is_not_mislabeled_as_lock_conflict(shared_path):
    with pytest.raises(PermissionError, match='worker error'):
        with controller.controller_lease():
            raise PermissionError('worker error')
    with controller.controller_lease():
        pass


def test_windows_path_independent_of_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(controller.sys, 'platform', 'win32')
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    assert controller.controller_path() == tmp_path / 'SeventhSunStudio' / 'EngineDJAutoSync' / 'controller.lock'


def test_mac_path_independent_of_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(controller.sys, 'platform', 'darwin')
    monkeypatch.setattr(controller.Path, 'home', lambda: tmp_path)
    assert controller.controller_path() == tmp_path / 'Library' / 'Caches' / 'SeventhSunAutoSync-controller.lock'


def test_other_profile_never_constructs_controller(shared_path, tmp_path, monkeypatch):
    pytest.importorskip('PySide6')
    from engine_dj_auto_sync.gui import tray
    from engine_dj_auto_sync.core.config import AppConfig
    start = Mock(return_value=(0, False))
    monkeypatch.setattr(tray, 'run_owned_instance', start)
    log = logging.getLogger(__name__)
    with controller.controller_lease():
        assert tray.run_instance(None, AppConfig(), tmp_path/'other.db', log, None, True) == (1, False)
        start.assert_not_called()
    assert tray.run_instance(None, AppConfig(), tmp_path/'other.db', log, None, True) == (0, False)
    start.assert_called_once()


def test_watch_does_not_start_worker_when_gui_owns_controller(shared_path, tmp_path, monkeypatch):
    from engine_dj_auto_sync import __main__, sync_service
    from engine_dj_auto_sync.core.config import AppConfig
    monkeypatch.chdir(tmp_path)
    AppConfig(music_folders=[str(tmp_path)], inventory_database=str(tmp_path/'other.db')).save(tmp_path/'config.json')
    run = Mock()
    monkeypatch.setattr(sync_service.SyncService, 'run', run)
    with controller.controller_lease():
        assert __main__.main(['watch']) == 1
    run.assert_not_called()
    assert __main__.main(['watch']) == 0
    run.assert_called_once()


@pytest.mark.skipif(sys.platform != 'win32', reason='Native PowerShell migration test')
@pytest.mark.parametrize('case,code,disabled', [
    ('missing', 0, False),
    ('logon', 0, True),
    ('disabled', 0, False),
    ('running', 2, True),
    ('manual', 0, False),
    ('manual-running', 2, False),
    ('error', 1, False),
])
def test_legacy_task_migration(case, code, disabled, tmp_path):
    # Mock the scheduler cmdlets in a separate native PowerShell process.
    # No real tasks are read, stopped, disabled or registered by this test.
    script = Path(__file__).resolve().parents[1] / 'packaging/windows/Disable-LegacyDevAutostart.ps1'
    driver = tmp_path / 'mock-scheduler.ps1'
    driver.write_text(r'''
param([string]$Migration, [string]$Case)
function Get-ScheduledTask {
    param($TaskPath)
    if ($Case -eq 'error') { throw 'Mock scheduler access denied' }
    if ($Case -eq 'missing') { return }
    $trigger = [pscustomobject]@{
        CimClass = [pscustomobject]@{CimClassName = 'MSFT_TaskLogonTrigger'}
        Enabled = $true
    }
    $state = if ($Case -eq 'disabled') { 'Disabled' } elseif ($Case -like '*running') { 'Running' } else { 'Ready' }
    [pscustomobject]@{
        TaskName = 'Unrelated Task'; State = 'Ready'; Triggers = @($trigger)
    }
    [pscustomobject]@{
        TaskName = 'Seventh Sun - Engine DJ AutoSync'; State = $state
        Triggers = $(if ($Case -notlike 'manual*') { @($trigger) } else { @() })
    }
}
function Disable-ScheduledTask {
    param($InputObject)
    if ($InputObject.TaskName -ne 'Seventh Sun - Engine DJ AutoSync') { throw 'Wrong task' }
    [Console]::WriteLine('MOCK_DISABLE')
}
function Stop-ScheduledTask { throw 'A running delivery must not be stopped' }
& $Migration
exit $LASTEXITCODE
''', encoding='utf-8')
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive',
                             '-ExecutionPolicy', 'Bypass', '-File', str(driver), str(script), case],
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == code, result.stdout + result.stderr
    assert ('MOCK_DISABLE' in result.stdout) == disabled, result.stdout

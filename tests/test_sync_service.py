import json
import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.core.library_store import LibraryStore
from engine_dj_auto_sync.sync_service import RuntimeState, SyncService
from engine_dj_auto_sync.__main__ import main


@pytest.fixture
def scenario(tmp_path):
    config = AppConfig(startup_mode='automatic', music_folders=[str(tmp_path)])
    monitor = Mock()
    monitor.scan_once.return_value = SimpleNamespace(skipped=False)
    monitor.store.status.return_value = {'ready': 2, 'pending': 1}
    batch = Mock()
    batch.run.return_value = 0
    ready = Mock(return_value=True)
    service = SyncService(config, tmp_path/'lib.db', logging.getLogger('test-sync'), monitor=monitor,
                          batch_factory=lambda: batch, ready=ready)
    return service, monitor, batch, ready


def test_automatic_cycle(scenario):
    s,m,b,_ = scenario
    s.cycle()
    m.scan_once.assert_called_once()
    b.run.assert_called_once_with(10, retry_unconfirmed=False)
    assert s.runtime.status()['state'] == 'idle'


def test_performance_scans_but_never_imports(scenario):
    s,m,b,_ = scenario
    s.set_mode('performance')
    s.cycle()
    m.scan_once.assert_called_once()
    b.run.assert_not_called()
    assert not s.can_submit()
    assert s.runtime.status()['state'] == 'monitoring'


def test_paused_scans_nothing(scenario):
    s,m,b,_ = scenario
    s.set_mode('paused')
    s.cycle()
    m.scan_once.assert_not_called()
    b.run.assert_not_called()
    assert s.runtime.status()['state'] == 'paused'


def test_mode_changed_during_scan(scenario):
    s,m,b,_ = scenario
    def scan():
        s.set_mode('performance')
        return SimpleNamespace(skipped=False)
    m.scan_once.side_effect = scan
    s.cycle()
    b.run.assert_not_called()


def test_source_failure_then_recovery(scenario):
    s,m,b,_ = scenario
    m.scan_once.return_value = SimpleNamespace(skipped=True)
    s.cycle()
    b.run.assert_not_called()
    assert s.runtime.status()['state'] == 'waiting'
    m.scan_once.return_value = SimpleNamespace(skipped=False)
    s.cycle()
    b.run.assert_called_once()


def test_desktop_unavailable_then_recovery(scenario):
    s,m,b,ready = scenario
    ready.return_value = False
    s.cycle()
    b.run.assert_not_called()
    assert not s.can_submit()
    ready.return_value = True
    s.cycle()
    b.run.assert_called_once()


def test_disabled_config(scenario):
    s,m,b,_ = scenario
    s.config.auto_import = False
    s.cycle()
    m.scan_once.assert_called_once()
    b.run.assert_not_called()


def test_unconfirmed_rechecks_without_retry(scenario):
    s,m,b,_ = scenario
    b.run.return_value = 2
    s.cycle(); s.cycle()
    assert b.run.call_count == 2
    assert all(c.kwargs['retry_unconfirmed'] is False for c in b.run.call_args_list)
    assert s.runtime.status()['state'] == 'waiting'


def test_explicit_retry_consumed_once(scenario):
    s,m,b,_ = scenario
    s.retry_unconfirmed(); s.cycle(); s.cycle()
    assert [c.kwargs['retry_unconfirmed'] for c in b.run.call_args_list] == [True,False]


def test_retry_cancelled_when_paused(scenario):
    s,m,b,_ = scenario
    s.retry_unconfirmed(); s.set_mode('performance'); s.set_mode('automatic'); s.cycle()
    b.run.assert_called_once_with(10,retry_unconfirmed=False)


def test_stop_prevents_new_operation(scenario):
    s,m,b,_ = scenario
    s.stop(); s.cycle()
    assert not s.can_submit()
    m.scan_once.assert_not_called()
    b.run.assert_not_called()


def test_mode_persistence_and_corrupt_state(tmp_path):
    database = tmp_path/'lib.db'
    state = RuntimeState(database, 'performance')
    assert state.mode() == 'performance'
    state.set_mode('automatic')
    assert RuntimeState(database, 'paused').mode() == 'automatic'
    state.mode_path.write_text('{')
    assert state.mode() == 'paused'


def test_cli_modes_use_configured_inventory(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    cfg = AppConfig(inventory_database='data/custom.db')
    cfg.save(tmp_path/'config.json')
    assert main(['sync-mode','automatic']) == 0
    assert RuntimeState(tmp_path/'data/custom.db', 'performance').mode() == 'automatic'
    capsys.readouterr()
    assert main(['sync-status']) == 0
    assert json.loads(capsys.readouterr().out)['requested_mode'] == 'automatic'


def test_real_scan_stability_in_continuous_cycles(tmp_path):
    source = tmp_path/'music'; source.mkdir()
    (source/'new.mp3').write_bytes(b'audio')
    cfg = AppConfig(music_folders=[str(source)], startup_mode='automatic', file_stability_seconds=0)
    database = tmp_path/'inventory.db'
    batch = Mock(); batch.run.return_value = 0
    s = SyncService(cfg,database,logging.getLogger('test-real'),batch_factory=lambda:batch,ready=lambda:True)
    s.cycle(); assert LibraryStore(database).status()['pending'] == 1
    s.cycle(); assert LibraryStore(database).status()['ready'] == 1


def test_run_stops_cleanly_and_persists_mode(scenario):
    s,m,b,_ = scenario
    m.scan_once.side_effect = lambda: (s.stop(), SimpleNamespace(skipped=False))[1]
    s.run()
    assert s.runtime.status()['state'] == 'stopped'
    assert s.runtime.mode_path.exists()
    b.run.assert_not_called()


@pytest.mark.parametrize('bad', [{'startup_mode':'invalid'},{'minimum_idle_seconds':-1},{'engine_executable':None}])
def test_new_config_validation(tmp_path,bad):
    p = tmp_path/'config.json'; p.write_text(json.dumps(bad))
    with pytest.raises(ValueError): AppConfig.load(p)


def test_status_locked_then_recovered(scenario, monkeypatch):
    s,monitor,batch,_ = scenario
    import engine_dj_auto_sync.sync_service as sync
    original = sync.atomic_json
    attempts = []
    def write(path, data):
        attempts.append(path)
        if len(attempts) <= 2:
            raise PermissionError('Access denied')
        original(path, data)
    monkeypatch.setattr(sync, 'atomic_json', write)
    s.cycle()
    batch.run.assert_called_once()
    assert len(attempts) == 5
    assert json.loads(s.runtime.status_path.read_text())['state'] == 'idle'


def test_status_locked_does_not_stop_import_or_hide_mode_failure(scenario, monkeypatch):
    s,monitor,batch,_ = scenario
    import engine_dj_auto_sync.sync_service as sync
    monkeypatch.setattr(sync.time, 'sleep', lambda delay: None)
    monkeypatch.setattr(sync, 'atomic_json', Mock(side_effect=PermissionError('locked')))
    s.cycle()
    batch.run.assert_called_once()
    assert s.runtime.status()['state'] == 'idle'
    assert 'Status file unavailable' in s.runtime.status()['detail']
    with pytest.raises(PermissionError):
        s.runtime.set_mode('paused')


@pytest.mark.parametrize('interval', [2, 60])
def test_full_interval_after_long_native_navigation(scenario, monkeypatch, interval):
    s, monitor, batch, _ = scenario
    import engine_dj_auto_sync.sync_service as sync
    s.config.scan_interval_seconds = interval
    clock = [0.0]
    scans = []
    def scan():
        scans.append(clock[0])
        if len(scans) == 2:
            s.stop()
        return SimpleNamespace(skipped=False)
    def navigate(*args, **kwargs):
        # A long synchronous native navigation is not an interval overrun
        # that needs catching up. Even a 2s interval waits for the full cycle.
        clock[0] += 90
        assert monitor.scan_once.call_count == 1
        return 0
    def wait(seconds):
        clock[0] += seconds
        return s.wake_event.is_set()
    monitor.scan_once.side_effect = scan
    batch.run.side_effect = navigate
    monkeypatch.setattr(sync.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(s.wake_event, 'wait', wait)
    s.run()
    assert scans == [0, 90 + interval]
    batch.run.assert_called_once()


def test_manual_wake_during_native_cycle_runs_only_after_completion(scenario, monkeypatch):
    s, monitor, batch, _ = scenario
    order = []
    def scan():
        order.append('scan')
        if monitor.scan_once.call_count == 2:
            s.stop()
        return SimpleNamespace(skipped=False)
    def navigate(*args, **kwargs):
        order.append('navigation start')
        s.run_now()
        assert monitor.scan_once.call_count == 1
        order.append('navigation end')
        return 0
    monitor.scan_once.side_effect = scan
    batch.run.side_effect = navigate
    s.run()
    assert order == ['scan', 'navigation start', 'navigation end', 'scan']

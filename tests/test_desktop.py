import logging
from types import SimpleNamespace

from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.core.library_store import LibraryStore
from engine_dj_auto_sync.core.nas_scanner import MusicFile, ScanResult
from engine_dj_auto_sync.gui.tray import Dashboard
from engine_dj_auto_sync.hierarchy_import import HierarchyBatch
from engine_dj_auto_sync.sync_service import SyncService


def test_desktop_monitor(qtbot, tmp_path):
    cfg = AppConfig(music_folders=[str(tmp_path)])
    (tmp_path/'song.wav').write_bytes(b'audio')
    service = SyncService(cfg, tmp_path/'lib.db', logging.getLogger('test'))
    window = Dashboard(service, tmp_path/'config.json')
    qtbot.addWidget(window)
    window.start(False)
    try:
        qtbot.waitUntil(lambda: window.counts['active'].text() == '1')
        window.buttons['paused'].click()
        qtbot.waitUntil(lambda: window.state.text() == 'Paused')
        assert not window.run_now.isEnabled()
        assert window.actions['paused'].isChecked()
        window.actions['performance'].trigger()
        qtbot.waitUntil(lambda: window.state.text() == 'Monitoring')
        assert window.buttons['performance'].isChecked()
    finally:
        window.timer.stop()
        window.tray.hide()
        service.stop()
        window.thread.join(3)
    assert not window.thread.is_alive()


def test_only_new_verified_imports_tracked(tmp_path):
    path = tmp_path/'lib.db'
    store = LibraryStore(path)
    files = [MusicFile(tmp_path/name, 12, 123) for name in ('new.wav', 'manual.wav')]
    store.apply_scan(ScanResult(files), now=1)
    item = dict(rows=[dict(key=i, path=f.path, root=str(tmp_path)) for i, f in enumerate(files)],
                new_keys=[0])
    hierarchy = SimpleNamespace(primary=SimpleNamespace(uuid='ABC'), root=1,
                                index={0: [SimpleNamespace(identity=('abc', 42))]})
    HierarchyBatch.remember_verified(SimpleNamespace(inventory=path), item, hierarchy)
    store.apply_scan(ScanResult(errors=['offline']), now=2)
    assert store.status()['managed_missing'] == 0
    store.apply_scan(ScanResult(), now=3)
    assert store.status()['removed'] == 2
    assert LibraryStore(path).status()['managed_missing'] == 1
    store.apply_scan(ScanResult(files[:1]), now=4)
    assert store.status()['managed_missing'] == 0

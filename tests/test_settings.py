from dataclasses import asdict
import sqlite3

import pytest

from engine_dj_auto_sync import platform_backend
from engine_dj_auto_sync.gui.settings import Settings
from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.core.setup import validate, save_settings


def test_settings_roundtrip(qtbot, tmp_path):
    path = tmp_path/'config.json'
    cfg = AppConfig(music_folders=['Music'], source_playlist_paths={'Music':['House','Vinyl']},
                    inventory_database=str(tmp_path/'inventory.db'),
                    engine_databases=['primary.db', 'extra.db'],
                    display_resolution=[1920,1080], engine_render_backend='software',
                    path_mappings=[dict(source=r'X:\Music', target=r'Z:\Music')])
    cfg.save(path)
    dlg = Settings(cfg, path)
    qtbot.addWidget(dlg)
    assert dlg.collect() == cfg
    dlg.databases.move(-1)
    dlg.submit()
    cfg.engine_databases.reverse()
    assert AppConfig.load(path) == cfg


def test_setup(qtbot, tmp_path):
    path = tmp_path/'config.json'
    dlg = Settings(AppConfig(), path, wizard=True)
    qtbot.addWidget(dlg)
    dlg.sources.add([str(tmp_path)])
    for i in range(dlg.pages.count()-1):
        dlg.save.click()
        assert not path.exists()
    dlg.save.click()
    assert AppConfig.load(path).music_folders == [str(tmp_path)]


def test_quick_start_is_first_wizard_page_and_does_not_save(qtbot, tmp_path):
    path = tmp_path/'config.json'
    dlg = Settings(AppConfig(), path, wizard=True)
    qtbot.addWidget(dlg)
    assert dlg.nav.currentItem().text() == 'Quick Start'
    assert dlg.pages.currentWidget() is dlg.quick_start
    guide = dlg.quick_start.toPlainText()
    for term in ('Performance Mode', 'Automatic Sync', 'Paused', 'Collection',
                 'never deletes your source audio', 'Back up'):
        assert term in guide
    assert not dlg.back.isEnabled()
    dlg.save.click()
    assert dlg.nav.currentItem().text() == 'Music sources'
    assert not path.exists()
    dlg.back.click()
    assert dlg.pages.currentWidget() is dlg.quick_start
    assert not path.exists()


def test_quick_start_is_available_in_existing_settings(qtbot, tmp_path):
    path = tmp_path/'config.json'
    cfg = AppConfig(music_folders=['Music'])
    cfg.save(path)
    before = path.read_bytes()
    dlg = Settings(cfg, path)
    qtbot.addWidget(dlg)
    assert dlg.nav.currentItem().text() == 'Music sources'
    dlg.nav.setCurrentRow(0)
    assert dlg.pages.currentWidget() is dlg.quick_start
    assert dlg.collect() == cfg
    assert path.read_bytes() == before


def test_config_conflict(tmp_path):
    path = tmp_path/'config.json'
    path.write_text('{}')
    cfg = AppConfig(inventory_database=str(tmp_path/'test.db'))
    with pytest.raises(ValueError, match='changed'):
        save_settings(path, None, cfg)
    assert path.read_text() == '{}'


def test_reject_collection_as_inventory(tmp_path):
    db = tmp_path/'m.db'
    with sqlite3.connect(db) as conn:
        conn.execute('CREATE TABLE Track(id INT)')
    conn.close()
    with pytest.raises(ValueError, match='inventory'):
        save_settings(tmp_path/'config.json', None, AppConfig(inventory_database=str(db)))


@pytest.mark.parametrize('folders', [[], ['Music', 'Music']])
def test_bad_sources(folders):
    with pytest.raises(ValueError):
        validate(asdict(AppConfig(music_folders=folders)))


def test_session_zero(monkeypatch):
    monkeypatch.setattr(platform_backend, 'session_id', lambda pid: 0)
    with pytest.raises(RuntimeError, match='session 0'):
        platform_backend.require_desktop()


def test_other_desktop(monkeypatch):
    monkeypatch.setattr(platform_backend, 'session_id', lambda pid: 0 if pid == -1 else 1)
    with pytest.raises(RuntimeError, match='session 0'):
        platform_backend.check_owner(-1)


def test_second_gui_only_requests_window(qtbot, tmp_path):
    from PySide6.QtCore import QLockFile
    from engine_dj_auto_sync.gui.tray import run_instance
    state = tmp_path/'lib.db.import'
    state.mkdir()
    lock = QLockFile(str(state/'desktop.lock'))
    assert lock.tryLock(0)
    try:
        assert run_instance(None, AppConfig(), tmp_path/'lib.db', None, None, False) == (0, False)
        assert (state/'show-dashboard').exists()
    finally:
        lock.unlock()

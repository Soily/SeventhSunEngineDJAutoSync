import os
from contextlib import closing
from dataclasses import asdict
import logging
import sqlite3

import pytest

from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.core.library_store import LibraryStore
from engine_dj_auto_sync.core.nas_scanner import MusicFile, ScanResult
from engine_dj_auto_sync.hierarchy_import import HierarchyBatch
from engine_dj_auto_sync.removal import candidates, reconcile
from engine_dj_auto_sync.sync_service import SyncService


@pytest.fixture
def library(tmp_path):
    path = tmp_path/'m.db'
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(r"""
            CREATE TABLE Information(uuid,schemaVersionMajor,schemaVersionMinor,schemaVersionPatch);
            INSERT INTO Information VALUES ('library',3,0,1);
            CREATE TABLE Playlist(id,title,parentListId);
            INSERT INTO Playlist VALUES (1,'Music',0),(2,'House',1),(3,'Other',0),(4,'House',3);
            CREATE TABLE PlaylistEntity(listId,trackId,databaseUuid);
            INSERT INTO PlaylistEntity VALUES (2,7,'library');
            CREATE TABLE Track(id,path,isAnalyzed,isAvailable,fileBytes);
            INSERT INTO Track VALUES (7,'D:\Source\old.wav',1,0,45);
        """)
    cfg = AppConfig(music_folders=[r'D:\Source'], engine_databases=[str(path)],
                    target_playlist='House', target_playlist_id=2, target_database_uuid='library')
    store = LibraryStore(tmp_path/'inventory.db')
    track = MusicFile(r'D:\Source\old.wav',45,99)
    store.apply_scan(ScanResult([track]), now=1)
    store.record_imports([(store.path_key(track.path),'library',7,2,r'd:\source')])
    store.apply_scan(ScanResult(),now=20)
    batch = HierarchyBatch(cfg,store.path,tmp_path/'state',logging.getLogger('test'),None)
    return cfg, store, batch


def test_playlist_path_and_search(qtbot, library):
    from engine_dj_auto_sync.gui.browser import Playlists
    cfg, store, batch = library
    dlg = Playlists(cfg.engine_databases[0], 'House', ('library',2))
    qtbot.addWidget(dlg)
    assert dlg.tree.currentItem().parent().text(0) == 'Music'
    assert dlg.tree.currentItem().text(1) == '1'
    dlg.filter('Other')
    assert dlg.nodes[2].isHidden()
    assert not dlg.nodes[3].isHidden()
    assert batch.hierarchy().root == 2
    cfg.target_database_uuid='different'
    with pytest.raises(ValueError, match='changed'):
        batch.hierarchy()


def test_delay_and_move(library):
    cfg,store,batch = library
    assert next(candidates(store,cfg,79))[1]=='Grace period'
    assert not next(candidates(store,cfg,80))[1]
    store.apply_scan(ScanResult([MusicFile(r'D:\Source\new.wav',45,99)]))
    assert next(candidates(store,cfg))[1].startswith('Possible move')
    assert 'Possible move' in reconcile(batch,store,lambda *_: pytest.fail())


def test_no_blind_replay(library,monkeypatch):
    cfg,store,batch=library
    monkeypatch.setattr('engine_dj_auto_sync.removal.check_source', lambda *_:'')
    calls=[]
    def submit(*args):
        calls.append(1)
        return 'submitted'
    assert 'unconfirmed' in reconcile(batch,store,submit)
    assert 'unconfirmed' in reconcile(batch,store,submit)
    assert len(calls)==1
    with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
        db.execute('DELETE FROM Track')
    assert 'unconfirmed' in reconcile(batch,store,submit)
    with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
        db.execute('DELETE FROM PlaylistEntity')
    assert not reconcile(batch,store,submit)
    assert store.status()['managed_missing']==0


def test_unmanaged_and_wrong_identity(library):
    cfg,store,batch=library
    with closing(store._connect()) as db,db:
        db.execute('UPDATE managed_tracks SET track_id=8')
    reconcile(batch,store,lambda *_: pytest.fail())
    assert store.status()['managed_missing']==0
    assert next(iter(batch.hierarchy().primary.tracks)).identity==('library',7)


@pytest.mark.parametrize('mode',['paused','performance'])
def test_nonautomatic_never_removes(library,mode,monkeypatch):
    cfg,store,batch=library
    cfg.startup_mode=mode
    s=SyncService(cfg,store.path,logging.getLogger('test'),ready=lambda:True)
    monkeypatch.setattr(s.monitor,'scan_once',lambda:store.apply_scan(ScanResult()))
    monkeypatch.setattr('engine_dj_auto_sync.removal.reconcile',lambda *_:pytest.fail())
    s.cycle()


def test_browser_and_report(library,qtbot):
    from engine_dj_auto_sync.gui.browser import Browser, preview, report
    cfg,store,batch=library
    service=SyncService(cfg,store.path,logging.getLogger('test'))
    dlg=Browser(service,None)
    qtbot.addWidget(dlg)
    qtbot.waitUntil(lambda: dlg.data_set is not None)
    assert dlg.model.rowCount()==1
    dlg.search.setText('unrelated')
    assert dlg.model.rowCount()==0
    assert preview(service)[1][0][0]=='Managed missing'
    assert 'old.wav' not in str(report(service))
    assert cfg.engine_databases[0] not in str(report(service))
    dlg.timer.stop()
    dlg.follow.stop()


def test_invalid_delay():
    with pytest.raises(ValueError):
        AppConfig.from_dict(dict(asdict(AppConfig()),removal_delay_seconds=-1))


def test_incomplete_scan_blocks_removal(library,monkeypatch):
    cfg,store,batch=library
    cfg.startup_mode='automatic'
    service=SyncService(cfg,store.path,logging.getLogger('test'),ready=lambda:True)
    monkeypatch.setattr(service.monitor,'scan_once',lambda:store.apply_scan(ScanResult(errors=['offline'])))
    monkeypatch.setattr('engine_dj_auto_sync.removal.reconcile',lambda *_:pytest.fail())
    service.cycle()
    assert service.runtime.status()['state']=='waiting'


def test_candidate_reappears(library):
    cfg,store,batch=library
    store.apply_scan(ScanResult([MusicFile(r'D:\Source\old.wav',45,99)]))
    assert not list(candidates(store,cfg))
    assert not reconcile(batch,store,lambda *_:pytest.fail())


def test_disabled_and_changed_scope(library):
    cfg,store,batch=library
    cfg.remove_missing=False
    assert not reconcile(batch,store,lambda *_:pytest.fail())
    cfg.remove_missing=True
    cfg.audio_extensions=['.mp3']
    assert reconcile(batch,store,lambda *_:pytest.fail())=='Source scope changed'


def test_preflight_deferred_is_retryable(library,monkeypatch):
    cfg,store,batch=library
    monkeypatch.setattr('engine_dj_auto_sync.removal.check_source', lambda *_:'')
    assert 'deferred' in reconcile(batch,store,lambda *_:'deferred')
    assert next(candidates(store,cfg))[0]['submitted'] is None


def test_native_search_identity_and_duplicates(library):
    from engine_dj_auto_sync.removal import search_target, search_payload
    import base64
    import json
    cfg, store, batch = library
    row, _ = next(candidates(store, cfg))
    with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
        db.execute('ALTER TABLE Track ADD COLUMN title TEXT')
        db.execute('ALTER TABLE Track ADD COLUMN filename TEXT')
        db.execute('ALTER TABLE Track ADD COLUMN artist TEXT')
        db.execute("UPDATE Track SET title='Über + {Test}', filename='old.wav'")
        db.commit()
        target = search_target(cfg, batch.mapper, row)
        assert json.loads(base64.b64decode(search_payload(target))) == {
            'title': 'Über + {Test}', 'filename': 'old.wav', 'path': r'D:\Source\old.wav'}
        assert search_target(cfg, batch.mapper) is None  # unavailable sample
        for changes in (dict(track_id=9), dict(database_uuid='other'), dict(size=1),
                        dict(path=r'D:\Source\new.wav')):
            assert search_target(cfg, batch.mapper, dict(row, **changes)) is None
        db.execute("INSERT INTO Track VALUES (8,'D:/new.wav',1,1,77,'über + {Test}','new.wav','DJ')")
        db.commit()
        assert search_target(cfg, batch.mapper, row) is None
        db.execute("UPDATE Track SET title='Über  + {Test} remix' WHERE id=8")
        db.commit()
        assert search_target(cfg, batch.mapper, row) is None
        db.execute("UPDATE Track SET title='Other' WHERE id=8")
        db.commit()
        assert search_target(cfg, batch.mapper)['title'] == 'Other'


def test_delayed_collection_commit(library, monkeypatch):
    cfg, store, batch = library
    monkeypatch.setattr('engine_dj_auto_sync.removal.check_source', lambda *_: '')
    def commit(_):
        with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
            db.execute("DELETE FROM Track WHERE id=7")
            db.execute("DELETE FROM PlaylistEntity WHERE trackId=7")
    monkeypatch.setattr('engine_dj_auto_sync.removal.time.sleep', commit)
    assert reconcile(batch, store, lambda *_: 'submitted') == ''
    assert store.status()['managed_missing'] == 0
    assert not reconcile(batch, store, lambda *_: pytest.fail('duplicate removal'))


def test_preflight_reason_and_retry(library, monkeypatch):
    _, store, batch = library
    monkeypatch.setattr('engine_dj_auto_sync.removal.check_source', lambda *_: '')
    message = reconcile(batch, store, lambda *_: 'deferred: Selection unverified')
    assert message == 'Removal deferred: Selection unverified'
    assert next(candidates(store, batch.cfg))[0]['submitted'] is None


def test_external_removal_dashboard(library, monkeypatch):
    cfg, store, batch = library
    cfg.startup_mode = 'automatic'
    cfg.auto_import = True
    service = SyncService(cfg, store.path, logging.getLogger('test'), ready=lambda: True)
    monkeypatch.setattr(service.monitor, 'scan_once', lambda: store.apply_scan(ScanResult()))
    service.batch_factory = lambda: batch
    monkeypatch.setattr(batch, 'run', lambda *args, **kwargs: 0)
    with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
        db.execute('DELETE FROM Track')
        db.execute('DELETE FROM PlaylistEntity')
    service.cycle()
    assert 'absence verified' in service.runtime.status()['detail']
    assert service.runtime.status()['inventory']['managed_missing'] == 0


def test_local_playlist_preview(library, monkeypatch):
    from types import SimpleNamespace
    import engine_dj_auto_sync.gui.browser as browser

    cfg, store, _ = library
    root = '/Users/test/Music/DJ-Music-Test'
    cfg.music_folders = [root + '/']
    cfg.target_playlist = 'AutoSync Test'
    with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
        db.execute("UPDATE Playlist SET title='AutoSync Test' WHERE id=2")
    folders = ['House', 'Techno', 'Trance/Progressive', 'Trance/Uplifting']
    files = [MusicFile(f'{root}/{folder}/song.wav', 45, 99) for folder in folders]
    for now in (100, 102):
        store.apply_scan(ScanResult(files), stability_seconds=1, now=now)
    service = SimpleNamespace(config=cfg, database=store.path, monitor=SimpleNamespace(store=store))
    monkeypatch.setattr(browser, 'os', SimpleNamespace(name='posix'))
    _, rows, summary = browser.preview(service)
    assert '4 missing tracks' in summary
    assert {row for row in rows if row[0]=='Folder'} == {
        ('Folder', 'AutoSync Test', root + '/' + name) for name in ('House','Techno','Trance')}
    with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
        db.execute("INSERT INTO Playlist VALUES (5,'House',2)")
        db.execute("UPDATE Track SET path=?, isAvailable=1 WHERE id=7", (files[0].path,))
        db.execute("INSERT INTO PlaylistEntity VALUES (5,7,'library')")
    _, rows, summary = browser.preview(service)
    assert '1 correct' in summary and '3 missing tracks' in summary
    assert len([r for r in rows if r[0]=='Folder']) == 2


@pytest.mark.skipif(os.name == 'nt', reason='Local POSIX folder paths')
def test_trance_probe(library, tmp_path, monkeypatch):
    from pathlib import Path
    from engine_dj_auto_sync.local_preview import local_hierarchy
    from engine_dj_auto_sync.hierarchy_import import validate_source
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'scripts'))
    from mac_drop import select

    cfg, store, _ = library
    cfg.music_folders = [str(tmp_path)]
    cfg.target_playlist = 'Music'
    cfg.target_playlist_id = 1
    folder = tmp_path / 'Trance'
    files = []
    for sub in ('Progressive', 'Uplifting'):
        track = folder / sub / 'song.wav'
        track.parent.mkdir(parents=True)
        track.write_bytes(b'123')
        files.append(MusicFile(str(track), 3, track.stat().st_mtime_ns))
    for now in (100, 102):
        store.apply_scan(ScanResult(files), stability_seconds=1, now=now)
    h = local_hierarchy(cfg, store.path)
    action = select(h, folder)
    assert len(action['rows']) == 2
    assert validate_source(action, h.mapper, store.path, cfg) == str(folder)
    track.write_bytes(b'changed')
    with pytest.raises(OSError):
        validate_source(action, h.mapper, store.path, cfg)


@pytest.mark.skipif(os.name == 'nt', reason='Local POSIX folder paths')
@pytest.mark.parametrize('folder', [True, False])
def test_mac_automatic_delivery(library, tmp_path, monkeypatch, folder):
    import sys
    from engine_dj_auto_sync.macos import backend
    cfg, store, _ = library
    root = tmp_path / 'Music'
    # Isolate this import from the shared fixture's unrelated missing Windows track.
    store = LibraryStore(tmp_path/'mac-inventory.db')
    # The shared fixture intentionally contains two House playlists.
    with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
        db.execute("UPDATE Playlist SET title='Other House' WHERE id=4")
    sub = 'Trance' if folder else 'House'
    track = root / sub / 'song.wav'
    track.parent.mkdir(parents=True)
    track.write_bytes(b'123')
    cfg.music_folders = [str(root)]
    cfg.target_playlist = 'Music'
    cfg.target_playlist_id = 1
    cfg.file_stability_seconds = 0
    service = SyncService(cfg, store.path, logging.getLogger('test'), ready=lambda: True)
    monkeypatch.setattr(sys, 'platform', 'darwin')
    calls = []

    def simulate(path, pid, point, region, digest, log):
        calls.append(path)
        with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
            if folder:
                db.execute("INSERT INTO Playlist VALUES (5,'Trance',1)")
            db.execute("INSERT INTO Track VALUES (8,?,1,1,3)", (str(track),))
            db.execute("INSERT INTO PlaylistEntity VALUES (?,8,'library')", (5 if folder else 2,))
        return 1  # Even an ambiguous native result requires a database check.

    monkeypatch.setattr(backend, 'target', lambda title, navigation, **kwargs: (42, (130, 435), (0, 300, 265, 580), "digest"))
    monkeypatch.setattr(backend, 'drop', simulate)
    service.set_mode('performance')
    service.cycle()
    service.cycle()
    assert not calls
    service.set_mode('automatic')
    service.cycle()
    service.cycle()
    assert calls == [str(track.parent if folder else track)]
    assert service.runtime.status()['state'] == 'idle'
    assert not service.native_batch().request.exists()
    with closing(store._connect()) as db:
        assert db.execute('SELECT track_id FROM managed_tracks WHERE track_id=8').fetchone()


@pytest.mark.skipif(os.name == 'nt', reason='Local POSIX folder paths')
def test_mac_automatic_replans_and_reconciles_ownership(library, tmp_path, monkeypatch):
    from engine_dj_auto_sync.macos import backend
    cfg, store, _ = library
    track = tmp_path / 'new.wav'
    track.write_bytes(b'123')
    cfg.music_folders = [str(tmp_path)]
    cfg.target_playlist = 'Music'
    cfg.target_playlist_id = 1
    scan = ScanResult([MusicFile(str(track), 3, track.stat().st_mtime_ns)])
    for now in (100, 102):
        store.apply_scan(scan, stability_seconds=1, now=now)
    calls = []
    batch = backend.MacHierarchyBatch(cfg, store.path, tmp_path/'state', logging.getLogger(), lambda: True)
    batch.sleep = lambda seconds: None
    monkeypatch.setattr(backend, 'drop', lambda *args: calls.append(args) or 0)
    def pause(name, navigation, **kwargs):
        batch.can_submit = lambda: False
        return 42, (10, 10), (), "digest"
    monkeypatch.setattr(backend, 'target', pause)
    assert batch.run(1) == 2 and not calls
    batch.can_submit = lambda: True
    monkeypatch.setattr(backend, 'target', lambda title, navigation, **kwargs: (42, (10, 10), (), "digest"))
    assert batch.run(1) == 2
    assert batch.run(1) == 2
    assert batch.request.exists() and len(calls) == 2

    # Replan while the database contains no delivery evidence.
    # Reconcile ownership if a track appears without membership.
    with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
        db.execute("INSERT INTO Track VALUES (8,?,1,1,3)", (str(track),))

    assert batch.run(1) == 2
    assert batch.request.exists() and len(calls) == 2

    with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
        db.execute("INSERT INTO PlaylistEntity VALUES (1,8,'library')")

    assert batch.run(1) == 0
    assert not batch.request.exists() and len(calls) == 2


@pytest.mark.skipif(os.name == 'nt', reason='Local POSIX folder paths')
@pytest.mark.parametrize('outcome', ['confirmed', 'uncertain', 'returned', 'moved', 'paused'])
def test_mac_collection_removal(library, tmp_path, monkeypatch, outcome):
    from pathlib import Path
    from engine_dj_auto_sync.macos import removal as mac
    from engine_dj_auto_sync.macos.backend import MacHierarchyBatch
    cfg, _, _ = library
    root = tmp_path / 'Music'
    root.mkdir()
    track = root / 'Perc2 04.aif'
    track.write_bytes(b'123')
    other = root / 'other.wav'
    other.write_bytes(b'keep')
    cfg.music_folders = [str(root)]
    cfg.removal_delay_seconds = 3
    store = LibraryStore(tmp_path/'test.db')
    stamp = track.stat().st_mtime_ns
    store.apply_scan(ScanResult([MusicFile(str(track),3,stamp)]), now=1)
    store.record_imports([(store.path_key(track),'library',7,2,str(root))], 'library')
    track.unlink()
    store.apply_scan(ScanResult(), now=10)
    assert next(candidates(store, cfg, now=11))[1] == 'Grace period'
    with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
        for column in ('title','artist','filename'):
            db.execute(f'ALTER TABLE Track ADD COLUMN {column} TEXT')
        db.execute('UPDATE Track SET path=?,title=?,filename=?,fileBytes=3',
                   (str(track),None if outcome == "confirmed" else track.name,track.name))
    batch = MacHierarchyBatch(cfg,store.path,tmp_path/'state',logging.getLogger(),lambda: True)
    calls = []
    class Screen:
        pid = 123
        def verify(self, view):
            assert view == 'menu'
    def menu(screen, title, *, scope):
        assert title == track.name
        assert scope == ((('library', 7), track.name),)
        if outcome == 'returned':
            track.write_bytes(b'123')
        elif outcome == 'moved':
            new = root / 'renamed.aif'
            new.write_bytes(b'123')
            os.utime(new, ns=(stamp,stamp))
        elif outcome == 'paused':
            batch.can_submit = lambda: False
        return (500,300), 'menu'
    def click(pid, point):
        calls.append(point)
        if outcome == 'uncertain':
            raise RuntimeError('Lost connection')
        with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
            db.execute('DELETE FROM PlaylistEntity WHERE trackId=7')
            db.execute('DELETE FROM Track WHERE id=7')
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    monkeypatch.setattr(mac, 'Screen', Screen)
    monkeypatch.setattr(mac, 'open_menu', menu)
    monkeypatch.setattr(mac, 'click', click)
    result = reconcile(batch, store)
    if outcome == 'confirmed':
        assert not result and store.status()['managed_missing'] == 0
        assert calls == [(500,300)]
    elif outcome == 'uncertain':
        assert 'unconfirmed' in result and 'unconfirmed' in reconcile(batch,store)
        assert calls == [(500,300)]
    else:
        assert 'deferred' in result and not calls
        assert next(candidates(store,cfg))[0]['submitted'] is None
    assert other.read_bytes() == b'keep'


@pytest.mark.skipif(os.name == 'nt', reason='Local POSIX folder paths')
@pytest.mark.parametrize('case', ['move', 'rename', 'changed', 'uncertain', 'missing', 'paused', 'protected', 'late', 'legacy', 'legacy_attempt', 'scope_changed'])
def test_mac_playlist_move(library, tmp_path, monkeypatch, case):
    from pathlib import Path
    from engine_dj_auto_sync.macos import removal as mac
    from engine_dj_auto_sync.macos.backend import MacHierarchyBatch
    cfg, _, _ = library
    root = tmp_path/'Music'
    old = root/'Techno'/'Perc2 02.aif'
    old.parent.mkdir(parents=True)
    (root/'House').mkdir()
    old.write_bytes(b'123')
    stamp = old.stat().st_mtime_ns
    cfg.music_folders = [str(root)]
    cfg.target_playlist, cfg.target_playlist_id = 'Music', 1
    store = LibraryStore(tmp_path/'move.db')
    store.apply_scan(ScanResult([MusicFile(str(old),3,stamp)]), now=1)
    store.record_imports([(store.path_key(old),'library',7,1,str(root))], 'library')
    new = old.with_name('new.aif') if case == 'rename' else root/'House'/old.name
    old.rename(new)
    for now in (10,12):
        store.apply_scan(ScanResult([MusicFile(str(new),3,stamp)]), stability_seconds=1, now=now)
    with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
        db.execute("INSERT INTO Playlist VALUES (5,'Techno',1)")
        db.execute('UPDATE PlaylistEntity SET listId=5')
        for column in ('title','artist','filename'):
            db.execute(f'ALTER TABLE Track ADD COLUMN {column} TEXT')
        db.execute('UPDATE Track SET path=?,title=?,filename=?,fileBytes=3',
                   (str(old),old.name,old.name))
        db.execute('INSERT INTO Track VALUES (8,?,1,1,3,?,NULL,?)',(str(new),new.name,new.name))
        if case == 'protected':
            db.execute("INSERT INTO PlaylistEntity VALUES (3,7,'library')")
        if case != 'missing':
            db.execute("INSERT INTO PlaylistEntity VALUES (?,8,'library')",(5 if case=='rename' else 2,))
    batch = MacHierarchyBatch(cfg,store.path,tmp_path/'state',logging.getLogger(),lambda: True)
    calls = []

    class Screen:
        pid = 123
        def verify(self, view):
            assert view == 'menu'

    def menu(screen, title, *, playlist=None, direct=False, cleanup_count=0, live=False, scope, navigation=None, guard=lambda: None):
        guard()
        assert title == old.name
        if case in ('legacy', 'legacy_attempt'):
            assert playlist is None and not direct and cleanup_count == 1 and live
        else:
            assert playlist == 'Techno' and direct is True
            assert [node['name'] for node in navigation] == ['Music', 'Techno']
        if case == 'late':
            with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
                db.execute("INSERT INTO PlaylistEntity VALUES (3,7,'library')")
        if case == 'scope_changed':
            # A different caption added after the visual check invalidates the
            # abbreviated-title evidence, even though the old ID still matches.
            with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
                db.execute('INSERT INTO Track VALUES (9,?,1,1,3,?,NULL,?)',
                           (str(root/'Techno'/'Perc2 other.aif'), 'Perc2 other.aif', 'Perc2 other.aif'))
                db.execute("INSERT INTO PlaylistEntity VALUES (5,9,'library')")
        if case == 'changed':
            new.unlink()
        if case == 'paused':
            batch.can_submit = lambda: False
        return (500,300), 'menu'

    def click(pid, point):
        calls.append(point)
        if case != 'uncertain':
            with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
                db.execute('DELETE FROM PlaylistEntity WHERE trackId=7')
                db.execute('DELETE FROM Track WHERE id=7')

    monkeypatch.setattr(mac.time, 'sleep', lambda *_: None)
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    monkeypatch.setattr(mac, 'Screen', Screen)
    monkeypatch.setattr(mac, 'open_menu', menu)
    monkeypatch.setattr(mac, 'click', click)
    if case in ('legacy', 'legacy_attempt'):
        # An older build unlinked the old row and persisted cleanup evidence.
        with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
            db.execute('DELETE FROM PlaylistEntity WHERE trackId=7')
        if case == 'legacy_attempt':
            with closing(store._connect()) as db, db:
                db.execute("INSERT INTO removal_attempt VALUES ('library',7)")
        assert not reconcile(batch, store, lambda *_: pytest.fail())
        assert store.cleanup_pending()
        import json
        with closing(store._connect()) as db, db:
            evidence = json.loads(db.execute('SELECT evidence FROM move_cleanup').fetchone()[0])
            evidence.pop('all_references', None)
            db.execute('UPDATE move_cleanup SET evidence=?', (json.dumps(evidence),))
    result = reconcile(batch, store)
    if case in ('move','rename','protected','late','legacy','legacy_attempt'):
        assert not result and store.status()['managed_missing'] == 0
        assert calls == [(500,300)] and not store.cleanup_pending()
        with closing(sqlite3.connect(cfg.engine_databases[0])) as db:
            assert db.execute('SELECT count(*) FROM Track WHERE id=7').fetchone()[0] == 0
            assert db.execute('SELECT count(*) FROM PlaylistEntity WHERE trackId=7').fetchone()[0] == 0
        assert new.read_bytes() == b'123'
        assert batch.hierarchy().plan()[0]['correct'] == 1
    elif case == 'uncertain':
        assert 'unconfirmed' in result and 'unconfirmed' in reconcile(batch, store)
        assert calls == [(500,300)]
    else:
        assert ('unverified' if case == 'missing' else 'deferred') in result and not calls


@pytest.mark.skipif(os.name == 'nt', reason='Local POSIX folder paths')
@pytest.mark.parametrize('first', [7, 8, None])
def test_review_two_old_paths_preserves_other_playlists(library, tmp_path, monkeypatch, first):
    from engine_dj_auto_sync.macos import removal as mac
    from pathlib import Path
    from engine_dj_auto_sync.move_review import review
    from engine_dj_auto_sync.macos.backend import MacHierarchyBatch
    cfg, _, _ = library
    root = tmp_path/'Music'
    paths = [root/'Techno'/'Perc2 02.aif', root/'House'/'Perc2 02.aif',
             root/'House'/'Perc2 02_Furz.aif']
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
    paths[-1].write_bytes(b'123')
    stamp = paths[-1].stat().st_mtime_ns
    cfg.music_folders = [str(root)]
    cfg.target_playlist, cfg.target_playlist_id = 'Music', 1
    store = LibraryStore(tmp_path/'legacy.db')
    for n, path in enumerate(paths):
        for now in (10*n+1, 10*n+3):
            store.apply_scan(ScanResult([MusicFile(str(path),3,stamp)]), stability_seconds=1, now=now)
        if n:
            store.activity('Verified playlist move', str(path))
    store.record_imports([(store.path_key(paths[-1]),'library',9,1,str(root))], 'library')
    with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
        db.execute("INSERT INTO Playlist VALUES (5,'Techno',1)")
        db.execute('UPDATE PlaylistEntity SET trackId=9')
        db.execute("INSERT INTO PlaylistEntity VALUES (3,8,'library')")
        db.execute('DELETE FROM Track')
        db.executemany('INSERT INTO Track VALUES (?,?,1,?,3)',
                       [(i,str(p),int(i==9)) for i,p in enumerate(paths,7)])
    batch = MacHierarchyBatch(cfg,store.path,tmp_path/'state',logging.getLogger(),lambda: True)
    with pytest.raises(ValueError, match='Protected'):
        review(batch, store, paths, queue=True)
    assert not store.cleanup_pending()
    with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
        db.execute('DELETE FROM PlaylistEntity WHERE listId=3')
    review(batch, store, paths)
    assert not store.cleanup_pending()
    review(batch, store, paths, queue=True)
    with closing(store._connect()) as db:
        assert [r[0] for r in db.execute('SELECT track FROM move_cleanup ORDER BY track')] == [7,8]
    with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
        for column in ('title','artist','filename'):
            db.execute(f'ALTER TABLE Track ADD COLUMN {column} TEXT')
        db.executemany('UPDATE Track SET filename=? WHERE id=?',
                       [(p.name,i) for i,p in enumerate(paths,7)])
    clicks = []

    class Screen:
        pid = 123
        def verify(self, view):
            assert view == 'menu'

    def menu(screen, title, *, cleanup_count, live, scope):
        assert not live
        assert title == paths[0].name and cleanup_count == 2-len(clicks)
        return (500,300), 'menu'

    def click(pid, point):
        clicks.append(point)
        if first:
            with closing(sqlite3.connect(cfg.engine_databases[0])) as db, db:
                db.execute('DELETE FROM Track WHERE id=?',(first if len(clicks)==1 else 15-first,))

    monkeypatch.setattr(mac.time, 'sleep', lambda *_: None)
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    monkeypatch.setattr(mac, 'Screen', Screen)
    monkeypatch.setattr(mac, 'open_menu', menu)
    monkeypatch.setattr(mac, 'click', click)
    if first is None:
        assert 'unconfirmed' in reconcile(batch, store)
        assert 'unconfirmed' in reconcile(batch, store)
        assert len(clicks) == 1
        return
    assert not reconcile(batch, store)
    with closing(store._connect()) as db:
        assert [r[0] for r in db.execute('SELECT track FROM move_cleanup')] == [15-first]
    assert not reconcile(batch, store)
    assert len(clicks) == 2 and not store.cleanup_pending()
    assert batch.hierarchy().plan()[0]['correct'] == 1


def test_failed_menu_check_does_not_repeat_desktop_actions(library, monkeypatch):
    cfg, store, batch = library
    cfg.startup_mode = 'automatic'
    cfg.auto_import = True
    service = SyncService(cfg,store.path,logging.getLogger(),ready=lambda:True)
    service.batch_factory = lambda: batch
    calls = []
    def fail_menu(batch, store):
        calls.append(1)
        batch.removal_hold = 'Menu not verified'
        return 'deferred'
    scans = iter([100, 102, 104, 106])
    files = []
    imports = []
    def scan():
        return store.apply_scan(ScanResult(files), stability_seconds=1, now=next(scans))
    def run(*args, **kwargs):
        imports.append([str(path) for path in store.ready_paths()])
        return 0
    monkeypatch.setattr(service.monitor, 'scan_once', scan)
    monkeypatch.setattr(batch, 'run', run)
    monkeypatch.setattr('engine_dj_auto_sync.removal.reconcile',fail_menu)
    service.cycle()
    files.append(MusicFile(r'D:\Source\fresh.wav', 123, 1234))
    service.cycle()
    service.cycle()
    assert imports[-1] == [files[0].path]
    assert calls == [1]
    assert 'Run cycle now' in service.runtime.status()['detail']
    service.run_now()
    service.cycle()
    assert calls == [1,1]

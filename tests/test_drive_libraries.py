from contextlib import closing
import json
import logging
import sqlite3
from unittest.mock import Mock, patch

import pytest

from engine_dj_auto_sync.core.config import AppConfig, append_drive_databases
from engine_dj_auto_sync.core.library_store import LibraryStore
from engine_dj_auto_sync.core.nas_scanner import MusicFile, ScanResult
from engine_dj_auto_sync.hierarchy_import import HierarchyBatch
from engine_dj_auto_sync.removal import reconcile
from engine_dj_auto_sync.windows_startup import set_resolution


def test_discovery_preserves_primary_and_skips_aliases_and_unc():
    paths = [r'C:\Music\Engine Library\Database2\m.db', 'd:/engine library/database2/m.db']
    roots = [r'D:\Music', r'E:\Audio', r'e:\More', r'\\server\share', 'F:relative']
    checked = []
    result = append_drive_databases(paths, roots, lambda p: checked.append(p) or True)
    assert checked == [r'E:\Engine Library\Database2\m.db']
    assert result == paths + checked


def test_multi_monitor_resolution_is_preserved():
    user = Mock()
    user.GetSystemMetrics.return_value = 3
    with patch('ctypes.WinDLL', create=True, return_value=user):
        with pytest.raises(OSError, match='Multiple monitors'):
            set_resolution([1920, 1080])
    user.ChangeDisplaySettingsW.assert_not_called()


def execute(path, sql):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(sql)


@pytest.fixture
def drives(tmp_path, monkeypatch):
    primary, secondary = [str(tmp_path / name) for name in ('primary.db', 'secondary.db')]
    for path, uuid in [(primary, 'primary'), (secondary, 'drive')]:
        execute(path, f"""
            CREATE TABLE Information(uuid,schemaVersionMajor,schemaVersionMinor,schemaVersionPatch);
            INSERT INTO Information VALUES ('{uuid}',3,0,1);
            CREATE TABLE Playlist(id,title,parentListId);
            CREATE TABLE PlaylistEntity(listId,trackId,databaseUuid);
            CREATE TABLE Track(id,path,isAnalyzed,isAvailable,fileBytes);
        """)
    execute(primary, "INSERT INTO Playlist VALUES (1,'Test',0),(2,'House',1);")
    cfg = AppConfig(music_folders=[r'D:\Music'], engine_databases=[primary], target_playlist='Test')
    store = LibraryStore(tmp_path/'inventory.db')
    for now in (1, 50):
        store.apply_scan(ScanResult([MusicFile(r'D:\Music\House\Song.wav',45,99)]), now=now)
    batch = HierarchyBatch(cfg,store.path,tmp_path/'state',logging.getLogger('test'),
                           lambda _:pytest.fail('Unexpected replay'),sleep=lambda _:None)
    monkeypatch.setattr('engine_dj_auto_sync.engine_import.source_databases', lambda *_:[primary, secondary])
    monkeypatch.setattr('engine_dj_auto_sync.removal.source_databases', lambda *_:[primary, secondary])
    h = batch.hierarchy()
    item = dict(binding=batch.binding, database_uuid='primary', root_id=1, phase='submitted',
                rows=list(h.rows.values()), new_keys=list(h.rows))
    batch.state.mkdir()
    batch.request.write_text(json.dumps(item))
    execute(primary, "INSERT INTO PlaylistEntity VALUES (2,7,'drive');")
    execute(secondary, r"INSERT INTO Track VALUES (7,'D:\Music\House\Song.wav',1,1,45);")
    return batch, store, primary, secondary


def test_old_pending_delivery_verified_without_ownership_or_replay(drives):
    batch,store,_,_ = drives
    assert batch.run(10) == 0
    assert not batch.request.exists()
    store.apply_scan(ScanResult(),now=80)
    assert store.status()['managed_missing'] == 0


def test_added_database_requires_verified_membership(drives):
    batch,_,primary,secondary = drives
    batch.cfg.engine_databases.append(secondary)
    batch = HierarchyBatch(batch.cfg,batch.inventory,batch.state,batch.log,batch.deliver)
    execute(primary,'DELETE FROM PlaylistEntity')
    with pytest.raises(ValueError,match='another configuration'):
        batch.run(10,retry_unconfirmed=True)
    assert batch.request.exists()
    execute(primary,"INSERT INTO PlaylistEntity VALUES (2,7,'drive');")
    assert batch.run(10) == 0
    assert not batch.request.exists()


def test_secondary_removal_checks_both_databases(drives,monkeypatch):
    batch,store,primary,secondary = drives
    item = json.loads(batch.request.read_text())
    item['checked_libraries'] = ['primary','drive']
    batch.request.write_text(json.dumps(item))
    assert batch.run(10) == 0
    store.apply_scan(ScanResult(), now=80)
    assert store.status()['managed_missing'] == 1
    monkeypatch.setattr('engine_dj_auto_sync.removal.check_source', lambda *_:'')
    def submit(*args):
        execute(primary,'DELETE FROM PlaylistEntity')
        return 'unconfirmed'
    assert 'unconfirmed' in reconcile(batch, store, submit)
    execute(secondary,'DELETE FROM Track')
    assert reconcile(batch,store,lambda *_:pytest.fail()) == ''
    assert store.status()['managed_missing'] == 0


@pytest.fixture
def moved(drives,monkeypatch):
    from types import SimpleNamespace
    batch,store,primary,secondary = drives
    item = json.loads(batch.request.read_text())
    item['checked_libraries'] = ['primary','drive']
    batch.request.write_text(json.dumps(item))
    assert batch.run(10) == 0
    new = r'D:\Music\Techno\Song.wav'
    for now in (100, 150):
        store.apply_scan(ScanResult([MusicFile(new,45,99)]), now=now)
    execute(primary, """INSERT INTO Playlist VALUES (3,'Techno',1),(4,'Other',0);
                       INSERT INTO PlaylistEntity VALUES (3,8,'drive'),(4,7,'drive');""")
    for path in (primary, secondary):
        execute(path, """ALTER TABLE Track ADD COLUMN filename;
                         ALTER TABLE Track ADD COLUMN title;
                         ALTER TABLE Track ADD COLUMN artist;""")
    execute(secondary,r"""UPDATE Track SET isAvailable=0,filename='Song.wav',title='Song';
                          INSERT INTO Track VALUES (8,'D:\Music\Techno\Song.wav',1,1,45,'Song.wav','Song','');""")
    monkeypatch.setattr('engine_dj_auto_sync.removal.check_source', lambda *_:'')
    monkeypatch.setattr('engine_dj_auto_sync.removal.os',SimpleNamespace(
        stat=lambda path: SimpleNamespace(st_size=45,st_mtime_ns=99)))
    return drives


def test_move_removes_collection_and_all_memberships(moved):
    batch,store,primary,secondary = moved
    def deliver(_,row):
        assert row['move_target']['navigation'][-1]['name']=='House'
        assert row['move_target']['playlist_id']==2 and row['direct_collection']
        execute(primary, 'DELETE FROM PlaylistEntity WHERE trackId=7')
        execute(secondary, 'DELETE FROM Track WHERE id=7')
        return 'submitted'
    assert reconcile(batch, store, deliver)==''
    assert store.status()['managed_missing']==0
    with closing(sqlite3.connect(primary)) as db:
        assert db.execute('SELECT listId,trackId FROM PlaylistEntity ORDER BY listId').fetchall()==[(3,8)]
    assert batch.hierarchy().plan()[0]['correct']==1


def test_move_unconfirmed_never_replayed(moved):
    batch,store,primary,secondary = moved
    assert 'unconfirmed' in reconcile(batch,store,lambda *_:'submitted')
    assert 'unconfirmed' in reconcile(batch,store,lambda *_:pytest.fail())
    execute(primary, 'DELETE FROM PlaylistEntity WHERE listId=2')
    # Verified phase transition: queue cleanup rather than replay the old action.
    assert reconcile(batch,store,lambda *_:pytest.fail()) == ''
    assert store.cleanup_pending()
    execute(primary, 'DELETE FROM PlaylistEntity WHERE trackId=7')
    execute(secondary, 'DELETE FROM Track WHERE id=7')
    assert reconcile(batch,store,lambda *_:pytest.fail())==''
    assert store.status()['managed_missing']==0


@pytest.mark.parametrize('sql',[
    'DELETE FROM PlaylistEntity WHERE listId=3',
    "INSERT INTO PlaylistEntity VALUES (2,8,'drive')",
    "INSERT INTO Playlist VALUES (9,'H ouse',1)",
])
def test_move_ambiguous_or_incomplete(moved,sql):
    batch,store,primary,secondary = moved
    execute(primary,sql)
    assert 'Possible move' in reconcile(batch,store,lambda *_:pytest.fail())
    assert store.status()['managed_missing']==1

@pytest.mark.parametrize('other', ['House', 'Hou se'])
def test_move_resolves_same_caption_in_different_branch(moved, other):
    batch,store,primary,secondary = moved
    execute(primary, f"""
        INSERT INTO Playlist VALUES (9,'{other}',4);
        INSERT INTO PlaylistEntity VALUES (9,7,'drive');
    """)
    def submit(_,candidate):
        plan = candidate['move_target']
        assert plan['playlist_id'] == 2
        assert [node['id'] for node in plan['navigation']] == [1,2]
        assert [node['unique'] for node in plan['navigation']] == [True,False]
        assert candidate['direct_collection']
        execute(primary, "DELETE FROM PlaylistEntity WHERE trackId=7")
        execute(secondary, "DELETE FROM Track WHERE id=7")
        return 'submitted'
    assert reconcile(batch,store,submit) == ''
    with closing(sqlite3.connect(primary)) as db:
        assert db.execute('SELECT listId FROM PlaylistEntity ORDER BY listId').fetchall()==[(3,)]


@pytest.mark.parametrize('case', ['rename','preexisting','unverified','ambiguous'])
def test_rename_in_same_playlist(moved,case):
    batch,store,primary,secondary = moved
    new = r'D:\Music\House\Song_renamed.wav'
    with closing(store._connect()) as db,db:
        db.execute("UPDATE music_files SET path=?,path_key=?,stable_since=? WHERE status='ready'",
                   (new,store.path_key(new),1 if case=='preexisting' else 100))
    execute(secondary,r"""UPDATE Track SET path='D:\Music\House\Song_renamed.wav',
                    filename='Song_renamed.wav',title='Song' WHERE id=8;""")
    if case!='unverified':
        execute(primary, "UPDATE PlaylistEntity SET listId=2 WHERE trackId=8")
    if case=='ambiguous':
        execute(secondary,"UPDATE Track SET title='Song.wav' WHERE id=8")
    calls = []
    def deliver(_,candidate):
        assert case=='rename'
        plan = candidate['move_target']
        assert plan['title']=='Song.wav' and plan['playlist_id']==2
        calls.append(plan)
        assert candidate['direct_collection']
        execute(primary,'DELETE FROM PlaylistEntity WHERE trackId=7')
        execute(secondary,'DELETE FROM Track WHERE id=7')
        return 'submitted'
    result = reconcile(batch,store,deliver)
    if case=='rename':
        assert not result and len(calls)==1 and store.status()['managed_missing']==0
        assert batch.hierarchy().plan()[0]['correct']==1
        with closing(sqlite3.connect(primary)) as db:
            assert db.execute('SELECT listId,trackId FROM PlaylistEntity ORDER BY listId').fetchall()==[(2,8)]
    else:
        assert 'Possible move' in result and not calls and store.status()['managed_missing']==1


@pytest.mark.parametrize('case', ['protected', 'secondary', 'clean', 'late', 'uncertain', 'changed', 'partial', 'replacement_lost'])
def test_windows_move_collection_removal(moved, case, monkeypatch):
    from engine_dj_auto_sync.removal import validate_direct_move
    batch, store, primary, secondary = moved
    monkeypatch.setattr('engine_dj_auto_sync.removal.time.sleep', lambda _: None)
    if case != 'protected':
        execute(primary, 'DELETE FROM PlaylistEntity WHERE listId=4')
    if case == 'secondary':
        execute(secondary, "INSERT INTO PlaylistEntity VALUES (99,7,'drive')")
    calls = []

    def collection(_, row):
        assert row['direct_collection'] and row['track_id'] == 7
        assert row['move_target']['playlist_id'] == 2
        if case == 'late':
            execute(primary, "INSERT INTO PlaylistEntity VALUES (4,7,'drive')")
        if case == 'changed':
            execute(secondary, "UPDATE Track SET path='different.wav' WHERE id=7")
            with pytest.raises(ValueError):
                validate_direct_move(batch, row)
            return 'deferred'
        validate_direct_move(batch, row)
        calls.append(row['path'])
        if case == 'partial':
            execute(primary, 'DELETE FROM PlaylistEntity WHERE trackId=7')
        elif case != 'uncertain':
            execute(primary, 'DELETE FROM PlaylistEntity WHERE trackId=7')
            execute(secondary, 'DELETE FROM PlaylistEntity WHERE trackId=7; DELETE FROM Track WHERE id=7')
            if case == 'replacement_lost':
                execute(primary, 'DELETE FROM PlaylistEntity WHERE trackId=8')
        return 'submitted'

    result = reconcile(batch, store, collection)
    if case in ('protected', 'secondary', 'clean', 'late'):
        assert not result and not store.cleanup_pending() and len(calls) == 1
        assert store.status()['managed_missing'] == 0
        for path in (primary, secondary):
            with closing(sqlite3.connect(path)) as db:
                assert not db.execute('SELECT 1 FROM Track WHERE id=7').fetchone()
                assert not db.execute('SELECT 1 FROM PlaylistEntity WHERE trackId=7').fetchone()
    elif case in ('uncertain', 'partial', 'replacement_lost'):
        assert 'unconfirmed' in result and len(calls) == 1
        retry_result = reconcile(batch, store, lambda *_: pytest.fail())
        if case == 'partial':
            assert not retry_result and store.cleanup_pending()
        else:
            assert retry_result and store.status()['managed_missing'] == 1
    else:
        assert 'deferred' in result and not calls
    if case != 'replacement_lost':
        assert batch.hierarchy().plan()[0]['correct'] == 1


def test_previously_unlinked_move_is_queued_and_cleaned(moved, monkeypatch):
    batch, store, primary, secondary = moved
    monkeypatch.setattr('engine_dj_auto_sync.removal.time.sleep', lambda _: None)
    execute(primary, 'DELETE FROM PlaylistEntity WHERE trackId=7')
    assert not reconcile(batch, store, lambda *_: pytest.fail())
    assert store.cleanup_pending()

    def collection(_, row):
        assert row['cleanup'] and row['track_id'] == 7
        execute(secondary, 'DELETE FROM Track WHERE id=7')
        return 'submitted'

    assert not reconcile(batch, store, collection)
    assert not store.cleanup_pending()
    assert batch.hierarchy().plan()[0]['correct'] == 1


def test_recover_unconfirmed_legacy_move(moved, monkeypatch):
    batch, store, primary, secondary = moved
    monkeypatch.setattr('engine_dj_auto_sync.removal.time.sleep', lambda _: None)
    with closing(store._connect()) as db, db:
        db.execute("INSERT INTO removal_attempt VALUES ('drive',7)")
    execute(primary, 'DELETE FROM PlaylistEntity WHERE listId=2')
    assert reconcile(batch, store, lambda *_: pytest.fail('must not replay old action')) == ''
    assert store.cleanup_pending()
    with closing(store._connect()) as db:
        assert db.execute('SELECT count(*) FROM removal_attempt').fetchone()[0] == 0
        assert db.execute('SELECT submitted FROM move_cleanup').fetchone()[0] == 0

    def collection(_, row):
        assert row['cleanup'] and row['all_references'] and row['track_id'] == 7
        assert row['replacement'] == ['drive', 8]
        execute(primary, 'DELETE FROM PlaylistEntity WHERE trackId=7')
        execute(secondary, 'DELETE FROM Track WHERE id=7')
        return 'submitted'

    assert reconcile(batch, store, collection) == ''
    assert not store.cleanup_pending()
    assert store.status()['managed_missing'] == 0
    assert batch.hierarchy().plan()[0]['correct'] == 1
    assert reconcile(batch, store, lambda *_: pytest.fail('already complete')) == ''


@pytest.mark.parametrize('allow', [True, False])
def test_windows_cleanup_rechecks_menu_and_dialog(monkeypatch, allow):
    import sys
    import logging
    from types import SimpleNamespace
    from engine_dj_auto_sync import removal
    checks = []

    def validate(batch, row, **kwargs):
        checks.append(row)
        if not allow:
            raise ValueError('Playlist changed')

    monkeypatch.setattr(removal, 'validate_cleanup', validate)
    stub = """
import sys, time
from pathlib import Path
for stage in ('menu','dialog'):
    request = Path(sys.argv[-1])/stage
    request.touch()
    approved = request.with_suffix('.ok')
    denied = request.with_suffix('.stop')
    while not (approved.is_dir() or denied.is_dir()):
        time.sleep(.01)
    if denied.is_dir() or not approved.is_dir():
        sys.exit(10)
    assert not request.with_suffix('.reply').exists()
"""
    result = removal.guarded_cleanup([sys.executable,'-c',stub],
                                     SimpleNamespace(log=logging.getLogger()), 7, 0)
    assert result.returncode == (0 if allow else 10)
    assert checks == ([7,7] if allow else [7])

def test_existing_windows_track_registered_after_verified_import_check(drives):
    from engine_dj_auto_sync.removal import refresh_managed_scope
    batch,store,_,_ = drives
    assert batch.run(10) == 0  # Old request alone did not establish ownership.
    assert refresh_managed_scope(batch,store,now=50) == 1
    assert refresh_managed_scope(batch,store,now=50) == 0
    store.apply_scan(ScanResult(),now=80)
    assert store.status()['managed_missing'] == 1


def test_windows_historical_missing_requires_exact_membership(drives,monkeypatch):
    from engine_dj_auto_sync.removal import refresh_managed_scope
    batch,store,primary,_ = drives
    assert batch.run(10) == 0
    store.apply_scan(ScanResult(),now=80)
    monkeypatch.setattr('engine_dj_auto_sync.removal.check_source', lambda *_:'')
    execute(primary,'UPDATE PlaylistEntity SET listId=1')
    assert refresh_managed_scope(batch,store,now=80) == 0
    execute(primary,'UPDATE PlaylistEntity SET listId=2')
    assert refresh_managed_scope(batch,store,now=80) == 1
    assert store.status()['managed_missing'] == 1



def test_group_navigation_no_global_timeout_and_no_output_pipe_deadlock(monkeypatch):
    import sys
    from types import SimpleNamespace
    from engine_dj_auto_sync import removal
    clock = [0]
    def monotonic():
        clock[0] += 90
        return clock[0]
    monkeypatch.setattr(removal.time, 'monotonic', monotonic)
    checked = []
    stub = """
import sys, time
from pathlib import Path
# More than a typical pipe buffer, before the native menu guard.
print('x' * 131072, flush=True)
request = Path(sys.argv[-1])/'menu'
request.touch()
approved = request.with_suffix('.ok')
denied = request.with_suffix('.stop')
# Bound the synthetic worker only; production navigation retains timeout=None.
deadline = time.monotonic() + 10
while not (approved.is_dir() or denied.is_dir()):
    if time.monotonic() >= deadline:
        sys.exit('Test worker did not receive a guard decision')
    time.sleep(.01)
assert approved.is_dir() and not denied.is_dir()
"""
    result = removal.guarded_cleanup([sys.executable, '-c', stub],
        SimpleNamespace(log=logging.getLogger()), {}, 0,
        group_validator=lambda: checked.append(True), timeout=None)
    assert result.returncode == 0
    assert len(result.stdout) >= 131072
    assert checked == [True]

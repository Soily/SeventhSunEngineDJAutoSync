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


def test_move_removes_old_membership_only(moved):
    batch,store,primary,secondary = moved
    def deliver(_,row):
        assert row['move_target']['navigation'][-1]['name']=='House'
        assert row['move_target']['playlist_id']==2
        execute(primary, 'DELETE FROM PlaylistEntity WHERE listId=2 AND trackId=7')
        return 'submitted'
    assert reconcile(batch, store, deliver)==''
    assert store.status()['managed_missing']==0
    with closing(sqlite3.connect(primary)) as db:
        assert db.execute('SELECT listId,trackId FROM PlaylistEntity ORDER BY listId').fetchall()==[(3,8),(4,7)]
    assert batch.hierarchy().plan()[0]['correct']==1


def test_move_unconfirmed_never_replayed(moved):
    batch,store,primary,secondary = moved
    assert 'unconfirmed' in reconcile(batch,store,lambda *_:'submitted')
    assert 'unconfirmed' in reconcile(batch,store,lambda *_:pytest.fail())
    execute(primary, 'DELETE FROM PlaylistEntity WHERE listId=2')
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
    batch,store,primary,_ = moved
    execute(primary, f"""
        INSERT INTO Playlist VALUES (9,'{other}',4);
        INSERT INTO PlaylistEntity VALUES (9,7,'drive');
    """)
    def submit(_,candidate):
        plan = candidate['move_target']
        assert plan['playlist_id'] == 2
        assert [node['id'] for node in plan['navigation']] == [1,2]
        assert [node['unique'] for node in plan['navigation']] == [True,False]
        execute(primary, "DELETE FROM PlaylistEntity WHERE listId=2 AND trackId=7")
        return 'submitted'
    assert reconcile(batch,store,submit) == ''
    with closing(sqlite3.connect(primary)) as db:
        assert db.execute('SELECT listId FROM PlaylistEntity ORDER BY listId').fetchall()==[(3,),(4,),(9,)]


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
        execute(primary,'DELETE FROM PlaylistEntity WHERE listId=2 AND trackId=7')
        return 'submitted'
    result = reconcile(batch,store,deliver)
    if case=='rename':
        assert not result and len(calls)==1 and store.status()['managed_missing']==0
        assert batch.hierarchy().plan()[0]['correct']==1
        with closing(sqlite3.connect(primary)) as db:
            assert db.execute('SELECT listId,trackId FROM PlaylistEntity ORDER BY listId').fetchall()==[(2,8),(4,7)]
    else:
        assert 'Possible move' in result and not calls and store.status()['managed_missing']==1

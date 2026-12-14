"""Identity-based removal regression tests against real temporary SQLite fixtures.

Only mock native delivery mutates the Engine fixture; production reads are RO.
"""
from contextlib import closing
import logging
import os
import shutil
import sqlite3
from pathlib import Path

import pytest

from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.core.library_store import LibraryStore
from engine_dj_auto_sync.core.nas_scanner import MusicScanner
from engine_dj_auto_sync.macos.backend import MacHierarchyBatch
from engine_dj_auto_sync.removal import candidates, reconcile, refresh_managed_scope
from engine_dj_auto_sync.folder_removal import plan_folders, validate_action

pytestmark = pytest.mark.skipif(os.name == 'nt', reason='Local POSIX fixture; planner is shared by native backends')


def execute(path, sql, args=()):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(sql,args)


@pytest.fixture
def library(tmp_path):
    def make(nested=False, number=26, same_title=True):
        root=tmp_path/'Music'; root.mkdir()
        folder=root/'Deleted Album'; folder.mkdir()
        keep=root/'Protected'; keep.mkdir()
        if nested:
            (folder/'Disc One').mkdir(); (folder/'Disc Two').mkdir()
        path=tmp_path/'engine.db'
        with closing(sqlite3.connect(path)) as db,db:
            db.executescript('''
                CREATE TABLE Information(uuid,schemaVersionMajor,schemaVersionMinor,schemaVersionPatch);
                INSERT INTO Information VALUES ('library',3,0,1);
                CREATE TABLE Playlist(id,title,parentListId);
                INSERT INTO Playlist VALUES (1,'Mirror',0),(2,'Deleted Album',1),(3,'Protected',1),(4,'Other',0);
                CREATE TABLE PlaylistEntity(listId,trackId,databaseUuid);
                CREATE TABLE Track(id,path,isAnalyzed,isAvailable,fileBytes,filename,title,artist);
            ''')
            if nested:
                db.execute("INSERT INTO Playlist VALUES (5,'Disc One',2),(6,'Disc Two',2)")
            for i in range(1,number+1):
                pid=2 if not nested else 5+i%2
                parent=folder if not nested else folder/('Disc One' if pid==5 else 'Disc Two')
                f=parent/f'Track {i}.wav'; f.write_bytes(b'a'*(i+100))
                db.execute('INSERT INTO Track VALUES (?,?,1,1,?,?,?,?)', (i,str(f),i+100,f.name,'Same title' if same_title else f'Track {i}','Example'))
                db.execute('INSERT INTO PlaylistEntity VALUES (?,?,?)',(pid,i,'library'))
            # Same title elsewhere, and cross-playlist reference to a deleted track.
            f=keep/'Protected.wav'; f.write_bytes(b'protected')
            db.execute('INSERT INTO Track VALUES (10001,?,1,1,?,?,?,?)',(str(f),9,f.name,'Same title','Example'))
            db.execute("INSERT INTO PlaylistEntity VALUES (3,10001,'library'),(4,1,'library')")
        cfg=AppConfig(music_folders=[str(root)],engine_databases=[str(path)],target_playlist='Mirror',
                      file_stability_seconds=1,removal_delay_seconds=0,startup_mode='automatic')
        store=LibraryStore(tmp_path/'inventory.db')
        batch=MacHierarchyBatch(cfg,store.path,tmp_path/'state',logging.getLogger('folder-test'),lambda:True)
        batch.sleep=lambda _:None
        def scan(now):
            store.apply_scan(MusicScanner(cfg).scan(),stability_seconds=1,now=now)
        scan(1); scan(3)
        assert refresh_managed_scope(batch,store,now=3)==number+1
        return cfg,store,batch,folder,path,scan
    return make


def simulate(path, calls):
    def deliver(batch, plan, action):
        validate_action(batch,plan,action)
        calls.append((action['kind'],action['playlist_id'],action['count']))
        with closing(sqlite3.connect(path)) as db,db:
            if action['kind']=='tracks':
                for uuid,track in action['identities']:
                    assert uuid=='library'
                    db.execute('DELETE FROM PlaylistEntity WHERE trackId=? AND databaseUuid=?',(track,uuid))
                    db.execute('DELETE FROM Track WHERE id=?',(track,))
            else:
                db.executemany('DELETE FROM Playlist WHERE id=?',[(r[0],) for r in plan['tree']])
        return 'submitted'
    return deliver


def test_26_tracks_one_group_and_one_playlist(library):
    cfg,store,batch,folder,path,scan=library()
    shutil.rmtree(folder); scan(5)
    calls=[]; deliver=simulate(path,calls)
    assert reconcile(batch,store,group_deliver=deliver)==''
    assert calls==[('tracks',2,26)]
    assert store.status()['managed_missing']==0 and store.cleanup_pending()
    # Journal survives restarting the service and reopening its inventory.
    store=LibraryStore(store.path)
    assert reconcile(batch,store,group_deliver=deliver)==''
    assert calls==[('tracks',2,26),('playlist',2,0)]
    assert not store.cleanup_pending()
    assert reconcile(batch,store,group_deliver=deliver)==''
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT id FROM Track').fetchall()==[(10001,)]
        assert db.execute('SELECT listId,trackId FROM PlaylistEntity').fetchall()==[(3,10001)]
        assert db.execute('SELECT id FROM Playlist ORDER BY id').fetchall()==[(1,),(3,),(4,)]
    assert (folder.parent/'Protected'/'Protected.wav').read_bytes()==b'protected'


def test_nested_folder_groups_by_playlist_not_track(library):
    cfg,store,batch,folder,path,scan=library(nested=True,number=30)
    shutil.rmtree(folder); scan(5)
    calls=[]; deliver=simulate(path,calls)
    for _ in range(4):
        assert reconcile(batch,store,group_deliver=deliver)==''
    assert calls==[('tracks',2,30),('playlist',2,0)]
    assert not store.cleanup_pending() and store.status()['managed_missing']==0


def test_existing_folder_retains_playlist(library):
    cfg,store,batch,folder,path,scan=library(number=4)
    for f in folder.iterdir(): f.unlink()
    scan(5)
    calls=[]
    assert reconcile(batch,store,group_deliver=simulate(path,calls))==''
    assert calls==[('tracks',2,4)]
    assert not store.cleanup_pending() and folder.exists()
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT 1 FROM Playlist WHERE id=2').fetchone()


@pytest.mark.parametrize('case',['foreign','identity','size','move','unmanaged','delay','active','duplicate_membership','null_uuid','root_offline','root_empty','target_changed'])
def test_unsafe_group_is_not_planned(library,case):
    cfg,store,batch,folder,path,scan=library(number=3)
    if case=='move':
        (folder/'Track 1.wav').rename(folder.parent/'Moved.wav')
    shutil.rmtree(folder); scan(5)
    if case=='foreign':
        execute(path,"INSERT INTO PlaylistEntity VALUES (2,10001,'library')")
    elif case=='identity':
        execute(path,'UPDATE Track SET id=900 WHERE id=1')
    elif case=='size':
        execute(path,'UPDATE Track SET fileBytes=999 WHERE id=1')
    elif case=='unmanaged':
        execute(store.path,'DELETE FROM managed_tracks WHERE track_id=1')
    elif case=='delay':
        cfg.removal_delay_seconds=60
    elif case=='active':
        folder.mkdir(); (folder/'New.wav').write_bytes(b'new'); scan(6)
        execute(path,"INSERT INTO Track VALUES (99,?,1,1,3,'New.wav','New','')",(str(folder/'New.wav'),))
        execute(path,"INSERT INTO PlaylistEntity VALUES (2,99,'library')")
    elif case=='duplicate_membership':
        execute(path,"INSERT INTO PlaylistEntity VALUES (2,1,'library')")
    elif case=='null_uuid':
        execute(path,'INSERT INTO PlaylistEntity VALUES (2,99,NULL)')
    elif case=='root_offline':
        shutil.rmtree(folder.parent)
    elif case=='root_empty':
        shutil.rmtree(folder.parent/'Protected')
    elif case=='target_changed':
        execute(store.path,'UPDATE managed_tracks SET root_id=99 WHERE track_id=1')
    assert plan_folders(batch,store,batch.hierarchy(),list(candidates(store,cfg,now=7)))==[]


def test_late_live_membership_cancels_native_action(library):
    cfg,store,batch,folder,path,scan=library(number=3)
    shutil.rmtree(folder); scan(5)
    def deliver(batch,plan,action):
        execute(path,"INSERT INTO PlaylistEntity VALUES (2,10001,'library')")
        with pytest.raises(ValueError,match='foreign'):
            validate_action(batch,plan,action)
        return 'deferred: foreign membership'
    assert 'foreign' in reconcile(batch,store,group_deliver=deliver)
    assert store.status()['managed_missing']==3


def test_no_replay_without_db_progress(library):
    cfg,store,batch,folder,path,scan=library(number=3)
    shutil.rmtree(folder); scan(5)
    calls=[]
    def deliver(*args): calls.append(1); return 'unconfirmed'
    assert 'unconfirmed' in reconcile(batch,store,group_deliver=deliver)
    assert 'unconfirmed' in reconcile(batch,LibraryStore(store.path),group_deliver=deliver)
    assert calls==[1] and store.status()['managed_missing']==3


def test_partial_db_progress_replans_remaining_ids(library):
    cfg,store,batch,folder,path,scan=library(number=5)
    shutil.rmtree(folder); scan(5)
    def partial(batch,plan,action):
        execute(path,'DELETE FROM Track WHERE id=1')
        execute(path,'DELETE FROM PlaylistEntity WHERE trackId=1')
        return 'submitted'
    assert 'unconfirmed' in reconcile(batch,store,group_deliver=partial)
    assert store.status()['managed_missing']==4
    calls=[]
    assert reconcile(batch,store,group_deliver=simulate(path,calls))==''
    assert calls==[('tracks',2,4)]
    assert reconcile(batch,store,group_deliver=simulate(path,calls))==''
    assert not store.cleanup_pending()


def test_folder_returned_before_playlist_removal(library):
    cfg,store,batch,folder,path,scan=library(number=3)
    shutil.rmtree(folder); scan(5)
    calls=[]; deliver=simulate(path,calls)
    assert reconcile(batch,store,group_deliver=deliver)==''
    folder.mkdir(); scan(7)
    assert 'restored' in reconcile(batch,store,group_deliver=deliver)
    assert calls==[('tracks',2,3)] and not store.cleanup_pending()
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT 1 FROM Playlist WHERE id=2').fetchone()


def test_large_nested_folder_is_two_actions(library):
    cfg,store,batch,folder,path,scan=library(nested=True,number=1200)
    shutil.rmtree(folder); scan(5)
    calls=[]; deliver=simulate(path,calls)
    assert reconcile(batch,store,group_deliver=deliver)==''
    assert reconcile(batch,store,group_deliver=deliver)==''
    assert calls==[('tracks',2,1200),('playlist',2,0)]
    assert not store.cleanup_pending()


def test_single_mac_identity_does_not_require_global_unique_title(library):
    from engine_dj_auto_sync.macos.removal import ensure_identity, deletion_playlist
    cfg,store,batch,folder,path,scan=library(number=3)
    (folder/'Track 1.wav').unlink(); scan(5)
    row=next(r for r,reason in candidates(store,cfg,now=7) if r['track_id']==1)
    assert ensure_identity(batch,row)=='Same title'
    assert deletion_playlist(batch,row)[0]==2

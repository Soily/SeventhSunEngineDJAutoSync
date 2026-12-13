"""Existing scoped imports must participate in move and deletion reconciliation."""
from contextlib import closing
import logging
import os
import os
import sqlite3

import pytest

from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.core.library_store import LibraryStore
from engine_dj_auto_sync.core.nas_scanner import MusicScanner
from engine_dj_auto_sync.macos.backend import MacHierarchyBatch
from engine_dj_auto_sync.hierarchy_import import HierarchyBatch
from engine_dj_auto_sync.removal import candidates, reconcile, refresh_managed_scope
from engine_dj_auto_sync.sync_service import SyncService


def execute(path, sql, args=()):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(sql, args)


pytestmark = pytest.mark.skipif(os.name == "nt", reason="Real POSIX filesystem and macOS path mapping")


@pytest.fixture
def scope(tmp_path):
    root = tmp_path.resolve()/'Music'
    old = root/'House'/'Song.wav'
    new = root/'Techno'/old.name
    for p in (old.parent, new.parent):
        p.mkdir(parents=True)
    old.write_bytes(b'audio')
    path = tmp_path/'engine.db'
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript('''
            CREATE TABLE Information(uuid,schemaVersionMajor,schemaVersionMinor,schemaVersionPatch);
            INSERT INTO Information VALUES ('library',3,0,1);
            CREATE TABLE Playlist(id,title,parentListId);
            INSERT INTO Playlist VALUES (1,'Mirror',0),(2,'House',1),(3,'Techno',1),(4,'Other',0);
            CREATE TABLE PlaylistEntity(listId,trackId,databaseUuid);
            INSERT INTO PlaylistEntity VALUES (2,7,'library'),(4,7,'library');
            CREATE TABLE Track(id,path,isAnalyzed,isAvailable,fileBytes,filename,title,artist);
        ''')
        db.execute("INSERT INTO Track VALUES (7,?,1,1,5,'Song.wav','Song','')", (str(old),))
    cfg = AppConfig(music_folders=[str(root)], engine_databases=[str(path)],
                    target_playlist='Mirror', file_stability_seconds=1,
                    removal_delay_seconds=0, startup_mode='automatic')
    store = LibraryStore(tmp_path/'inventory.db')
    if os.name == 'nt':
        batch = HierarchyBatch(cfg, store.path, tmp_path/'state', logging.getLogger('test'),
                               lambda _: pytest.fail('Unexpected native import'), can_submit=lambda: True)
    else:
        batch = MacHierarchyBatch(cfg,store.path,tmp_path/'state',logging.getLogger('test'),lambda:True)
    def scan(now):
        store.apply_scan(MusicScanner(cfg).scan(),stability_seconds=1,now=now)
    scan(1); scan(3)
    return cfg,store,batch,old,new,path,scan


@pytest.mark.parametrize('historical',[False,True])
def test_existing_track_move(scope,historical):
    cfg,store,batch,old,new,path,scan = scope
    if not historical:
        assert refresh_managed_scope(batch,store,now=3)==1
        assert refresh_managed_scope(batch,store,now=3)==0
    old.rename(new)
    execute(path,'UPDATE Track SET isAvailable=0 WHERE id=7')
    execute(path,"INSERT INTO Track VALUES (8,?,1,1,5,'Song.wav','Song','')",(str(new),))
    execute(path,"INSERT INTO PlaylistEntity VALUES (3,8,'library')")
    scan(5); scan(7)
    assert refresh_managed_scope(batch,store,now=7)==(2 if historical else 1)
    row,reason=next(candidates(store,cfg,now=7))
    assert row['track_id']==7 and row['move_to']==str(new)
    assert row['paired_scan'] or row['reviewed_history']
    def deliver(_,row):
        assert row['direct_collection'] and row['replacement']==['library',8]
        execute(path,'DELETE FROM PlaylistEntity WHERE trackId=7')
        execute(path,'DELETE FROM Track WHERE id=7')
        return 'submitted'
    assert reconcile(batch,store,deliver)==''
    assert store.status()['managed_missing']==0
    assert batch.hierarchy().plan()[0]['correct']==1
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT listId,trackId FROM PlaylistEntity').fetchall()==[(3,8)]


def test_existing_missing_delete_after_grace(scope):
    cfg,store,batch,old,new,path,scan=scope
    cfg.removal_delay_seconds=10
    old.unlink(); scan(5)
    assert refresh_managed_scope(batch,store,now=5)==1
    assert next(candidates(store,cfg,now=14))[1]=='Grace period'
    assert next(candidates(store,cfg,now=15))[1]==''
    def deliver(_,row):
        assert row['track_id']==7 and 'move_to' not in row.keys()
        execute(path,'DELETE FROM PlaylistEntity WHERE trackId=7')
        execute(path,'DELETE FROM Track WHERE id=7')
        return 'submitted'
    assert reconcile(batch,store,deliver)==''
    assert store.status()['managed_missing']==0


@pytest.mark.parametrize('case',['foreign','wrong_size','duplicate','unobserved','not_stable','source_returned','disabled','wrong_branch','source_offline'])
def test_scope_does_not_infer_ownership(scope,case):
    cfg,store,batch,old,new,path,scan=scope
    old.unlink(); scan(5)
    if case=='foreign':
        execute(path,'DELETE FROM PlaylistEntity WHERE listId=2')
    elif case=='wrong_size':
        execute(path,'UPDATE Track SET fileBytes=6')
    elif case=='duplicate':
        execute(path,'INSERT INTO Track SELECT 8,path,isAnalyzed,isAvailable,fileBytes,filename,title,artist FROM Track')
    elif case=='unobserved':
        with closing(store._connect()) as db,db:
            db.execute('DELETE FROM music_files')
    elif case=='not_stable':
        with closing(store._connect()) as db,db:
            db.execute('UPDATE music_files SET last_seen=stable_since')
    elif case=='source_returned':
        old.write_bytes(b'audio')
    elif case=='source_offline':
        old.parent.rmdir()
        new.parent.rmdir()
        old.parent.parent.rmdir()
    elif case=='disabled':
        cfg.remove_missing=False
    elif case=='wrong_branch':
        execute(path,'UPDATE PlaylistEntity SET listId=3 WHERE listId=2')
    assert refresh_managed_scope(batch,store,now=7)==0
    assert store.status()['managed_missing']==0


def test_cycle_discovers_previously_unmanaged_missing(scope,monkeypatch):
    cfg,store,batch,old,new,path,scan=scope
    old.unlink(); scan(5)
    service=SyncService(cfg,store.path,logging.getLogger('test'),ready=lambda:True,
                        batch_factory=lambda:batch)
    # The scan succeeds and the import planner has nothing to add. The old
    # version skipped reconcile entirely because managed_missing was zero.
    calls=[]
    def deliver(_,row):
        calls.append(row['track_id'])
        execute(path,'DELETE FROM PlaylistEntity WHERE trackId=7')
        execute(path,'DELETE FROM Track WHERE id=7')
        return 'submitted'
    monkeypatch.setattr('engine_dj_auto_sync.removal.reconcile',lambda b,s:reconcile(b,s,deliver))
    service.cycle()
    assert calls==[7]
    assert store.status()['managed_missing']==0

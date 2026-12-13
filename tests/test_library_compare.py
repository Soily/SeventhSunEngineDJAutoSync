import json
import sqlite3
import pytest
from engine_dj_auto_sync.core.library_compare import TrackReference, EngineSnapshot, compare, read_engine, read_inventory, local_path
from engine_dj_auto_sync.core.path_mapper import PathMapper, PathMapping
from engine_dj_auto_sync.engine_compare import main

ROOT=r'\\server\share\Music'
M=PathMapper([PathMapping(r'C:\AudioAlias',ROOT)])
def path(name): return ROOT+'\\'+name

def track(name,id=1,uuid='a',analyzed=True,available=True,size=100):
    return TrackReference((uuid,id),M.comparison_key(path(name)),analyzed,available,size)

def snap(tracks=(),members=(),direct=(),uuid='a',ids=(10,)):
    return EngineSnapshot(uuid,list(tracks),list(ids),set(members),set(direct))

def run(rows, snapshots): return compare(rows,snapshots,M,[ROOT])

def test_missing():
    c,q=run([(path('Artist\\song.mp3'),100,'ready')],[snap()])
    assert c['not_imported']==1 and q[0]['action']=='IMPORT_CANDIDATE' and q[0]['relative_folder']=='Artist'

def test_imported():
    c,q=run([(path('x.mp3'),100,'ready')],[snap([track('x.mp3')],[('a',1)])])
    assert c['imported']==c['in_playlist']==c['analyzed']==1 and not q

def test_missing_playlist():
    c,q=run([(path('x.mp3'),100,'ready')],[snap([track('x.mp3')])])
    assert c['not_in_playlist']==1 and q[0]['action']=='PLAYLIST_CANDIDATE'

def test_pending_removed():
    c,q=run([(path('p'),0,'pending'),(path('r'),1,'removed')],[snap()])
    assert c['pending']==c['removed']==1 and c['ready']==0 and not q

def test_cross_database():
    c,q=run([(path('x'),100,'ready')],[snap(members=[('b',1)]),snap([track('x',uuid='b')],uuid='b',ids=())])
    assert c['in_playlist']==1 and not q

def test_same_id_other_database():
    c,q=run([(path('x'),100,'ready')],[snap(members=[('a',1)]),snap([track('x',uuid='b')],uuid='b',ids=())])
    assert c['not_in_playlist']==1 and c['unresolved_playlist_members']==1

def test_flags():
    c,q=run([(path('x'),200,'ready')],[snap([track('x',analyzed=False,available=False)],[('a',1)])])
    assert c['unavailable']==c['size_mismatch']==1 and c['analyzed']==0 and not q

def test_duplicate_matches():
    c,q=run([(path('x'),100,'ready')],[snap([track('x'),track('x',2)],[('a',2)])])
    assert c['duplicate_matches']==1 and c['in_playlist']==1 and not q

def test_missing_target():
    with pytest.raises(ValueError): run([], [snap(ids=())])

def test_duplicate_uuid():
    with pytest.raises(ValueError): run([], [snap(),snap()])

def test_alias_and_case():
    c,q=run([(r'C:\AudioAlias\X.MP3',100,'ready')],[snap([track('x.mp3')],[('a',1)])])
    assert c['imported']==1 and not q

def test_stream_uri():
    assert local_path('https://host/track','C:\\Music',M) is None

def test_direct_vs_recursive():
    c,q=run([(path('x'),100,'ready')],[snap([track('x')],[('a',1)],[])])
    assert c['in_playlist']==1 and c['in_root_playlist']==0

def test_missing_inventory(tmp_path):
    p=tmp_path/'missing.db'
    with pytest.raises(sqlite3.Error): read_inventory(p)
    assert not p.exists()

def test_cli_integration(tmp_path):
    eng=tmp_path/'m.db'; inv=tmp_path/'library.db'; cfg=tmp_path/'config.json'; queue=tmp_path/'queue.json'
    with sqlite3.connect(eng) as db:
        db.executescript('''CREATE TABLE Information(uuid,schemaVersionMajor,schemaVersionMinor,schemaVersionPatch); INSERT INTO Information VALUES('a',3,0,3); CREATE TABLE Track(id,path,isAnalyzed,isAvailable,fileBytes,streamingSource); CREATE TABLE Playlist(id,title,parentListId); INSERT INTO Playlist VALUES(10,'NAS Music',0),(11,'Artist',10); CREATE TABLE PlaylistEntity(databaseUuid,trackId,listId); INSERT INTO PlaylistEntity VALUES('a',1,11);''')
        db.execute('INSERT INTO Track VALUES(1,?,1,1,100,NULL)',(path('x'),))
        db.execute('INSERT INTO Track VALUES(2,?,1,1,100,?)',(path('y'),'stream'))
    with sqlite3.connect(inv) as db:
        db.execute('CREATE TABLE music_files(path,size,status)')
        db.executemany('INSERT INTO music_files VALUES(?,?,?)',[(path('x'),100,'ready'),(path('y'),100,'ready')])
    cfg.write_text(json.dumps({'engine_databases':[str(eng)],'music_folders':[ROOT],'target_playlist':'NAS Music'}))
    before=eng.read_bytes(),inv.read_bytes()
    assert main(['--config',str(cfg),'--database',str(inv),'--queue',str(queue)])==0
    result=json.loads(queue.read_text()); assert result['counts']['in_playlist']==1 and result['counts']['not_imported']==1
    assert result['candidates'][0]['path']==path('y')
    assert before==(eng.read_bytes(),inv.read_bytes())
    assert main(['--config',str(cfg),'--database',str(inv),'--queue',str(eng)])==1

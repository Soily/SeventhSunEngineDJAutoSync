import json
import sqlite3
import pytest
from engine_dj_auto_sync.core.engine_library import EngineLibraryReader
from engine_dj_auto_sync.core.path_mapper import PathMapper, PathMapping

@pytest.fixture
def database(tmp_path):
    path=tmp_path/'Engine Library'/'Database2'/'m.db'
    path.parent.mkdir(parents=True)
    db=sqlite3.connect(path)
    try:
        db.executescript('''
        CREATE TABLE Information(uuid TEXT,schemaVersionMajor INTEGER,schemaVersionMinor INTEGER,schemaVersionPatch INTEGER);
        INSERT INTO Information VALUES('database-a',3,0,3);
        CREATE TABLE Track(id INTEGER PRIMARY KEY,path TEXT,filename TEXT,title TEXT,artist TEXT,fileBytes INTEGER,isAnalyzed INTEGER,isAvailable INTEGER);
        INSERT INTO Track VALUES(1,'../Music/Artist/track1.mp3','track1.mp3','Track One','Artist',100,1,1),(2,'../Music/Artist/track2.mp3','track2.mp3','Track Two','Artist',200,0,1);
        CREATE TABLE Playlist(id INTEGER PRIMARY KEY,title TEXT,parentListId INTEGER);
        INSERT INTO Playlist VALUES(10,'Music',0),(11,'Artist',10),(12,'Other',0);
        CREATE TABLE PlaylistEntity(id INTEGER PRIMARY KEY,listId INTEGER,trackId INTEGER,databaseUuid TEXT);
        INSERT INTO PlaylistEntity VALUES(1,10,1,'database-a'),(2,11,1,'database-a'),(3,11,2,'database-a'),(4,11,1,'database-b'),(5,12,3,'database-a');
        ''')
        db.commit()
    finally:
        db.close()
    return path

def test_info(database):
    info=EngineLibraryReader(database).information()
    assert (info.uuid,info.schema_version)==('database-a','3.0.3')

def test_tracks(database):
    t=EngineLibraryReader(database,library_directory=r'C:\Engine Library').tracks()
    assert len(t)==2 and t[0].identity==('database-a',1) and t[0].size==100 and t[0].title=='Track One'
    assert t[0].analyzed and t[0].available and not t[1].analyzed

def test_mapped(database):
    m=PathMapper([PathMapping(r'C:\Music',r'\\Server\Music')])
    assert EngineLibraryReader(database,m,r'C:\Engine Library').tracks()[0].resolved_path==r'\\Server\Music\Artist\track1.mp3'

def test_playlists(database):
    p=EngineLibraryReader(database).playlists()
    assert len(p)==3 and next(x for x in p if x.id==11).parent_id==10

def test_direct(database):
    assert EngineLibraryReader(database).playlist_members(10,False)=={('database-a',1)}

def test_recursive(database):
    assert EngineLibraryReader(database).playlist_members(10)=={('database-a',1),('database-a',2),('database-b',1)}

def test_statistics(database):
    assert EngineLibraryReader(database).statistics()==dict(total=2,analyzed=1,available=2)

def test_readonly(database):
    before=database.read_bytes()
    with EngineLibraryReader(database).connection() as db:
        with pytest.raises(sqlite3.OperationalError):
            db.execute('DELETE FROM Track')
    assert database.read_bytes()==before

def test_missing(tmp_path):
    p=tmp_path/'missing.db'
    with pytest.raises(sqlite3.OperationalError):
        EngineLibraryReader(p).information()
    assert not p.exists()

def test_cli(database,capsys,tmp_path):
    from engine_dj_auto_sync.engine_inspect import main
    assert main(['--config',str(tmp_path/'missing.json'),'--engine-db',str(database),'--playlist','Music','--library-directory',r'C:\Engine Library'])==0
    assert 'Unique members: 3' in capsys.readouterr().out


def test_configured_playlist_inspection_preserves_macos_path(database, capsys, tmp_path, monkeypatch):
    from engine_dj_auto_sync import engine_inspect

    config = tmp_path / 'config.json'
    config.write_text(json.dumps({'engine_databases': [str(database)], 'target_playlist': 'Artist'}))
    monkeypatch.setattr(engine_inspect.sys, 'platform', 'darwin')
    assert engine_inspect.main(['--config', str(config), '--target-playlist']) == 0
    output = capsys.readouterr().out
    assert '11 | Artist | Parent: 10' in output
    assert '10 | Music | Parent: 0' not in output
    assert '../Music/Artist/track1.mp3' in output

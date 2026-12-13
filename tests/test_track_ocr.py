from contextlib import closing
from dataclasses import replace
from pathlib import Path
import importlib.util
import sqlite3

import pytest

from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.core.engine_library import EngineTrack
from engine_dj_auto_sync.core.path_mapper import PathMapper

spec = importlib.util.spec_from_file_location('track_ocr', Path(__file__).parents[1]/'scripts'/'track_ocr.py')
ocr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ocr)


def track(i, path):
    return EngineTrack(i, 'db', path, path, 'Example Song.wav', 'Example', 'DJ', 42, False, False)


@pytest.fixture
def index():
    rows = [track(1, r'D:\A\Example Song.wav'), track(2, r'D:\B\Example Song.wav')]
    return ocr.TrackIndex({t.identity: t for t in rows}, PathMapper())


def test_reordered_headers_and_unknown_column():
    headers,rows = ocr.table([(250,4,10,'File'),(280,5,10,'name'),(120,5,10,'Unknown'),
        (0,5,10,'Directory'),(290,35,10,'Song.wav'),(12,35,10,'D:/A'),(250,35,10,'Example'),
        (124,35,10,'Noise')], 22)
    assert headers == ['directory', 'other','filename']
    assert rows == [{'directory':'D:/A','filename':'Example Song.wav'}]


def test_two_sources_and_conflicting_metadata(index):
    assert index.match({'filename':'Example Song.wav'})[0]=='ambiguous'
    assert index.match({'directory':'D:/A/Example Song.wav','title':'Other'})[0]=='conflict'
    assert index.match({'artist':'DJ','title':'Example'})[0]=='ambiguous'


def test_full_path_and_split(index):
    assert index.match({'directory':'D:/A/Example Song.wav'}) == ('full-path',{('db',1)})
    assert index.match({'directory':'D:/B','filename':'Example Song.wav'}) == ('directory+file',{('db',2)})


def test_partial_is_never_exact(index):
    for text in ['D:/A/Exa...', 'D:/A/Ex…wav','D:/A/ExampleSong.wav']:
        assert index.match({'directory':text}) == ('candidate',{('db',1)})
    assert index.match({'filename':'Example...'})[0]=='ambiguous'
    assert index.match({'directory':'D:/C/Example Song.wav'})[0]=='no-match'


def test_same_path_multiple_libraries():
    t = track(1, r'D:\A\Example Song.wav')
    other = replace(t,database_uuid='different')
    idx = ocr.TrackIndex({t.identity:t,other.identity:other},PathMapper())
    assert idx.match({'directory':t.stored_path})[0]=='ambiguous'


def test_no_guess_without_headers():
    with pytest.raises(ValueError):
        ocr.table([(2,3,7,'noise'),(5,50,12,'Title')],21)


def test_source_access(monkeypatch):
    t = track(1, r'D:\A\Example Song.wav')
    roots = [r'D:\A']
    assert ocr.source_status(t, PathMapper(), []) == 'outside-sources'
    with monkeypatch.context() as m:
        def missing(*args, **kwargs):
            raise FileNotFoundError()
        m.setattr(Path,'stat',missing)
        m.setattr(Path,'is_dir',lambda _: False)
        assert ocr.source_status(t, PathMapper(), roots) == 'unknown'
        m.setattr(Path,'is_dir',lambda _: True)
        assert ocr.source_status(t, PathMapper(), roots) == 'missing-at-path'


def test_read_only(tmp_path):
    p = tmp_path/'m.db'
    with closing(sqlite3.connect(p)) as db,db:
        db.executescript("""
            CREATE TABLE Information(uuid,schemaVersionMajor,schemaVersionMinor,schemaVersionPatch);
            INSERT INTO Information VALUES('test',1,0,0);
            CREATE TABLE Track(id,path,filename,title,artist,fileBytes,isAnalyzed,isAvailable);
            INSERT INTO Track VALUES(1,'D:/music/song.wav','song.wav','Song','Artist',42,1,1);
        """)
    before = p.read_bytes()
    tracks,mapper = ocr.databases(AppConfig(engine_databases=[str(p)]))
    assert ocr.TrackIndex(tracks,mapper).match({'directory':'D:/music/song.wav'})[0]=='full-path'
    assert p.read_bytes()==before


def test_unreadable_title_is_not_ignored_for_exact_path(index):
    row = {'directory': 'D:/A/Example Song.wav', 'filename': 'Example Song.wav', 'title': 'wrong'}
    assert index.match(row)[0] == 'conflict'
    counts, leaders, support = index.evidence(row)
    assert 'title:0(none)' in counts
    assert leaders == {('db', 1)} and support == 2


def test_three_copies_do_not_become_a_single_hint():
    copies = [track(i, f'D:/{i}/Example Song.wav') for i in range(3)]
    index = ocr.TrackIndex({t.identity: t for t in copies}, PathMapper())
    row = {'filename':'Example Song.wav','title':'Example','artist':'DJ'}
    assert len(index.evidence(row)[1]) == 3
    assert index.match(row)[0] == 'ambiguous'


def test_reverse_alias_is_only_a_candidate():
    from engine_dj_auto_sync.core.path_mapper import PathMapping
    mapper = PathMapper([PathMapping(r'D:\Alias', r'\\server\share')])
    t = track(1, r'\\server\share\Example Song.wav')
    index = ocr.TrackIndex({t.identity: t}, mapper)
    row = {'directory':'D:/Alias/Example Song.wav','filename':'Example Song.wav'}
    assert index.match(row)[0] == 'candidate'
    assert index.evidence(row)[1] == {t.identity}
    assert index.match({'directory': t.resolved_path})[0] == 'full-path'


def test_lost_punctuation_and_truncation(index):
    row = {'directory':'D:/A/Example So', 'filename':'Example-Song.wav'}
    counts, leaders, support = index.evidence(row)
    assert leaders == {('db',1)} and support == 2
    assert 'filename:2(loose)' in counts and 'directory:1(prefix)' in counts
    assert index.match(row)[0] == 'no-match'


def test_metadata_only_does_not_identify_a_track(index):
    assert not index.evidence({'title':'Example','artist':'DJ'})[1]
    assert not index.evidence({'directory':'D:/A/Example Song.wav'})[1]


def test_shared_path_with_different_metadata_is_not_exact():
    a = track(1, r'D:\A\Example Song.wav')
    b = replace(a, id=2, title='Different')
    index = ocr.TrackIndex({t.identity:t for t in (a,b)},PathMapper())
    assert index.match({'directory':a.resolved_path,'title':a.title})[0] == 'candidate'


@pytest.mark.parametrize('folder', ['Examp1e', 'Exmple', 'Exaample'])
def test_directory_ocr_error_is_advisory_only(folder):
    copies = [track(i, f'D:/{root}/Example/Example Song.wav')
              for i, root in enumerate(('Local', 'Network', 'Archive'))]
    index = ocr.TrackIndex({t.identity: t for t in copies}, PathMapper())
    row = {'directory': f'D:/Network/{folder}/Exa...', 'filename': 'Example Song.wav'}
    counts, leaders, support = index.evidence(row)
    assert 'directory:1(near)' in counts
    assert leaders == {copies[1].identity} and support == 2
    assert index.match(row)[0] == 'conflict'


def test_near_directory_keeps_duplicate_paths_and_checks_suffix():
    copies = [track(i, 'D:/Network/Example/Example Song.wav') for i in range(2)]
    index = ocr.TrackIndex({t.identity: t for t in copies}, PathMapper())
    row = {'directory': 'D:/Network/Examp1e…wav', 'filename': 'Example Song.wav'}
    counts, leaders, _ = index.evidence(row)
    assert 'directory:2(near)' in counts and len(leaders) == 2
    row['directory'] = 'D:/Network/Examp1e…mp3'
    counts, leaders, _ = index.evidence(row)
    assert not leaders and 'Network' not in str(counts)
    assert 'separators=2' in str(counts)

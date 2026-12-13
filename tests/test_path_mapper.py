import pytest
from engine_dj_auto_sync.core.path_mapper import PathMapper, PathMapping

@pytest.mark.parametrize('stored,base,expected', [
 ('../../../../AudioAlias/Artist/track.mp3', r'C:\Users\User\Music\Engine Library', r'C:\AudioAlias\Artist\track.mp3'),
 ('../Music/Artist/track.mp3', r'D:\Engine Library', r'D:\Music\Artist\track.mp3'),
])
def test_relative(stored,base,expected):
    assert PathMapper().resolve_engine_path(stored,base) == expected

@pytest.mark.parametrize('source,target,path,expected', [
 (r'C:\Music',r'\\Server\Music',r'C:\Music\Artist\track.mp3',r'\\Server\Music\Artist\track.mp3'),
 (r'C:\Music',r'\\Server\Music',r'c:\music\Artist\track.mp3',r'\\Server\Music\Artist\track.mp3'),
 (r'C:\Music',r'\\Server\Music',r'C:\MusicBackup\track.mp3',r'C:\MusicBackup\track.mp3'),
 ('M:\\',r'\\Server\Music',r'M:\Artist\track.mp3',r'\\Server\Music\Artist\track.mp3'),
 (r'C:\Music',r'\\Server\Music','C:\\Music\\Künstler\\track.mp3','\\\\Server\\Music\\Künstler\\track.mp3'),
 (r'C:\Music',r'\\Server\Music',r'D:\Music\track.mp3',r'D:\Music\track.mp3'),
])
def test_mapping(source,target,path,expected):
    assert PathMapper([PathMapping(source,target)]).map_path(path) == expected

def test_longest():
    mapper=PathMapper([PathMapping(r'C:\Music',r'\\Server\Music'),PathMapping(r'C:\Music\EDM',r'\\Server\EDM')])
    assert mapper.map_path(r'C:\Music\EDM\track.mp3') == r'\\Server\EDM\track.mp3'

def test_keys():
    mapper=PathMapper([PathMapping(r'C:\Music',r'\\Server\Music')])
    assert mapper.comparison_key(r'C:\Music\Track.mp3') == mapper.comparison_key(r'\\server\music\track.mp3')

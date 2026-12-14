"""Shared source-name normalization, durable aliases, and native rename guards."""
import logging
import sqlite3
from unittest.mock import patch

import pytest
from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.core.hierarchy import Hierarchy
from engine_dj_auto_sync.core.library_compare import EngineSnapshot, TrackReference
from engine_dj_auto_sync.core.path_mapper import PathMapper, PosixPathMapper
from engine_dj_auto_sync.core.playlist_names import normalize_playlist_name, collision_name, read_bindings, remember_bindings
from engine_dj_auto_sync.playlist_rename import rename_verified
from engine_dj_auto_sync.hierarchy_import import HierarchyBatch


@pytest.mark.parametrize('name', ['House & Trance','Science Fiction (CD1)', 'Björk [Live] #1', 'A, B', 'A: B', 'A! B'])
def test_legal_names_are_not_modified(name):
    assert normalize_playlist_name(name) == name


def test_only_confirmed_engine_character_is_replaced():
    assert normalize_playlist_name('Music; Live; (2026)') == 'Music, Live, (2026)'


def scenario(mapper, paths, tree, memberships, bindings=None):
    root = '/Music' if isinstance(mapper, PosixPathMapper) else r'D:\Music'
    cfg = AppConfig(music_folders=[root], target_playlist='Target', engine_databases=['m.db'])
    rows = [(mapper.paths.join(root, *p.split('/')), 10, status) for p,status in paths]
    tracks = [TrackReference(('u',i+10),mapper.comparison_key(p),True,True,10)
              for i,(p,_,_) in enumerate(rows) if any(i+10 in ids for ids in memberships.values())]
    snap = EngineSnapshot('u',tracks,[1],set(),set(),tree,
                          {pid:{('u',i) for i in ids} for pid,ids in memberships.items()})
    return Hierarchy(cfg,mapper,rows,[snap],bindings)


@pytest.fixture(params=[PathMapper(), PosixPathMapper()],ids=['windows','macos'])
def mapper(request):
    return request.param


def test_native_folder_keeps_real_source_path_then_rename(mapper):
    paths=[('A; B/one.mp3','ready')]
    tree={1:('Target',0)}
    h=scenario(mapper,paths,tree,{})
    action,=h.plan()[1]
    assert action['kind']=='folder' and action['path'].endswith('A; B')
    raw={**tree,2:('A; B',1)}
    h=scenario(mapper,paths,raw,{2:{10}})
    rename,=h.rename_actions
    assert rename['old']=='A; B' and rename['new']=='A, B'
    assert h.verified(next(iter(h.rows.values())))
    updated={**tree,2:('A, B',1)}
    h=scenario(mapper,paths,updated,{2:{10}})
    assert rename_verified(h,rename)
    assert not h.rename_actions and not h.plan()[1]
    assert h.resolve(['A; B'])==2
    assert h.navigation(['A; B'])[-1]['name']=='A, B'
    assert h.rows[next(iter(h.rows))]['path'].endswith(mapper.paths.join('A; B','one.mp3'))
    assert not rename_verified(scenario(mapper,paths,updated,{}),rename)


def test_nested_names_are_resolved_by_original_components(mapper):
    paths=[('A; B/C; D/one.mp3','ready')]
    tree={1:('Target',0),2:('A; B',1),3:('C; D',2)}
    h=scenario(mapper,paths,tree,{2:{10},3:{10}})
    assert [r['id'] for r in h.rename_actions]==[2,3]
    tree={1:('Target',0),2:('A, B',1),3:('C, D',2)}
    h=scenario(mapper,paths,tree,{2:{10},3:{10}})
    assert h.resolve(['A; B','C; D'])==3
    assert [n['name'] for n in h.navigation(['A; B','C; D'])]==['Target','A, B','C, D']
    assert h.plan()[0]['correct']==1 and not h.rename_actions


def test_collision_separate_playlist_ids_and_tracks(mapper):
    paths=[('A; B/one.mp3','ready'),('A, B/two.mp3','ready')]
    tree={1:('Target',0),2:('A; B',1),3:('A, B',1)}
    h=scenario(mapper,paths,tree,{2:{10},3:{11}})
    rename,=h.rename_actions
    assert rename['new']==collision_name('A; B')
    tree[2]=(rename['new'],1)
    h=scenario(mapper,paths,tree,{2:{10},3:{11}})
    assert rename_verified(h,rename)
    assert h.resolve(['A; B'])==2 and h.resolve(['A, B'])==3
    assert h.plan()[0]['correct']==2


def test_later_literal_comma_folder_never_absorbs_existing_alias(mapper):
    paths=[('A; B/one.mp3','ready'),('A, B/two.mp3','ready')]
    tree={1:('Target',0),2:('A, B',1)}
    h=scenario(mapper,paths,tree,{2:{10}})
    assert h.resolve(['A, B']) is None and h.name_blocked(['A, B'])
    assert not h.plan()[1]
    rename,=h.rename_actions
    assert rename['new']==collision_name('A; B')
    tree[2]=(rename['new'],1)
    h=scenario(mapper,paths,tree,{2:{10}})
    action,=h.plan()[1]
    assert action['path'].endswith('A, B') and action['kind']=='folder'


def test_foreign_membership_does_not_authorize_rename(mapper):
    paths=[('A; B/one.mp3','ready'),('Other/two.mp3','ready')]
    tree={1:('Target',0),2:('A; B',1),3:('Other',1)}
    h=scenario(mapper,paths,tree,{2:{10,11},3:{11}})
    assert not h.rename_actions and h.name_blocked(['A; B'])
    assert h.plan()[0]['conflicts']==1


def test_historical_source_retains_alias_after_last_track_removed(mapper,tmp_path):
    paths=[('A; B/one.mp3','ready'),('A, B/two.mp3','ready')]
    alias=collision_name('A; B')
    tree={1:('Target',0),2:(alias,1),3:('A, B',1)}
    h=scenario(mapper,paths,tree,{2:{10},3:{11}})
    inventory=tmp_path/'inventory.db'
    with sqlite3.connect(inventory): pass
    remember_bindings(inventory,h)
    bindings=read_bindings(inventory,'u',1)
    h=scenario(mapper,[('A; B/one.mp3','removed'),paths[1]],tree,{3:{11}},bindings)
    assert h.resolve(['A; B'])==2
    assert h.resolve(['A, B'])==3
    assert not h.plan()[1] and not h.rename_actions
    assert read_bindings(inventory,'other-library',1)=={}


def test_mac_editor_guards_and_tagged_input():
    from engine_dj_auto_sync.macos.playlist_rename import edit_name
    with patch('engine_dj_auto_sync.macos.playlist_rename.editor_value',side_effect=['A; B','A, B','A, B']), \
         patch('engine_dj_auto_sync.macos.playlist_rename.keypress') as keys, \
         patch('engine_dj_auto_sync.macos.playlist_rename.type_text') as text:
        calls=[]
        edit_name(123,'A; B','A, B',lambda:calls.append('checked'))
        assert len(calls)==2
        text.assert_called_once_with('A, B')
        assert keys.call_args_list[-1].args==(36,)
    with patch('engine_dj_auto_sync.macos.playlist_rename.editor_value',return_value='Other'), \
         patch('engine_dj_auto_sync.macos.playlist_rename.keypress') as keys:
        with pytest.raises(ValueError,match='original title'):
            edit_name(123,'A; B','A, B',lambda:None)
        keys.assert_not_called()


def test_failed_rename_does_not_block_unrelated_import(tmp_path):
    mapper=PathMapper()
    paths=[('A; B/one.mp3','ready'),('Other/two.mp3','ready')]
    h=scenario(mapper,paths,{1:('Target',0),2:('A; B',1)},{2:{10}})
    batch=HierarchyBatch(h.cfg,tmp_path/'lib.db',tmp_path/'state',logging.getLogger('rename'),lambda _:10,sleep=lambda _:None)
    batch.hierarchy=lambda:h
    with patch.object(batch,'rename_playlist',return_value=False) as rename, \
         patch('engine_dj_auto_sync.hierarchy_import.validate_source',side_effect=lambda a,*_:a['path']):
        assert batch.run(100)==2
    rename.assert_called_once()
    import json
    request=json.loads(batch.request.read_text())
    assert request['path'].endswith('Other')


def test_two_invalid_names_with_same_normalized_spelling(mapper):
    paths=[('A;,B/one.mp3','ready'),('A,;B/two.mp3','ready')]
    tree={1:('Target',0),2:('A;,B',1),3:('A,;B',1)}
    members={2:{10},3:{11}}
    h=scenario(mapper,paths,tree,members)
    assert len({r['new'].casefold() for r in h.rename_actions})==2
    for _ in range(2):
        rename=h.rename_actions[0]
        tree[rename['id']]=(rename['new'],1)
        h=scenario(mapper,paths,tree,members)
    assert not h.rename_actions and h.plan()[0]['correct']==2
    assert h.resolve(['A;,B'])==2 and h.resolve(['A,;B'])==3


def test_existing_foreign_comma_title_gets_its_own_alias(mapper):
    paths=[('A; B/one.mp3','ready'),('Other/two.mp3','ready')]
    tree={1:('Target',0),2:('A; B',1),3:('A, B',1)}
    h=scenario(mapper,paths,tree,{2:{10},3:{11}})
    rename,=h.rename_actions
    assert rename['new']==collision_name('A; B')
    assert h.resolve(['A; B'])==2


def test_cleanup_accepts_only_known_normalized_title(mapper):
    paths=[('A; B/one.mp3','removed')]
    tree={1:('Target',0),2:('A, B',1)}
    h=scenario(mapper,paths,tree,{2:{10}})
    assert h.branch_titles_match([[2,'A; B',1]])
    assert not h.branch_titles_match([[2,'Unrelated',1]])
    assert not h.branch_titles_match([[2,'A; B',5]])


def test_mixed_alias_does_not_absorb_either_source(mapper):
    paths=[('A; B/one.mp3','ready'),('A, B/two.mp3','ready')]
    tree={1:('Target',0),2:('A, B',1)}
    h=scenario(mapper,paths,tree,{2:{10,11}})
    assert h.name_blocked(['A; B']) and h.name_blocked(['A, B'])
    assert not h.rename_actions and not h.plan()[1]

import json
import logging
from unittest.mock import patch
import pytest
from engine_dj_auto_sync.core.hierarchy import Hierarchy
from engine_dj_auto_sync.core.library_compare import EngineSnapshot, TrackReference, compare
from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.core.path_mapper import PathMapper, PathMapping
from engine_dj_auto_sync.hierarchy_import import HierarchyBatch

ROOT=r'D:\Music'
BASE={1:('Target',0),2:('Original Folder',1),3:('Artist',2),4:('Existing',3)}

def scenario(rows, tree=None, tracks=(), members=None, roots=None, prefixes=None, mapper=None):
    cfg=AppConfig(music_folders=roots or [ROOT], target_playlist='Target', engine_databases=[r'C:\Library\Database2\m.db'],source_playlist_paths=prefixes if prefixes is not None else {ROOT:['Original Folder']})
    mapper=mapper or PathMapper()
    snap=EngineSnapshot('u',list(tracks),[1],set(),set(),BASE.copy() if tree is None else tree, members or {})
    return Hierarchy(cfg,mapper,rows,[snap])

def row(rel,status='ready'):
    return (ROOT+'\\'+rel,10,status)

def track(rel,i=1):
    return TrackReference(('u',i),(ROOT+'\\'+rel).lower(),True,True,10)

def test_native_folder_for_first_missing_component():
    h=scenario([row(r'Artist\New\a.mp3'),row(r'Artist\New\Disc 2\b.mp3')])
    counts, actions=h.plan()
    assert counts['missing_folders']==1 and counts['missing_tracks']==2
    a,=actions
    assert a['kind']=='folder' and a['path']==ROOT+r'\Artist\New'
    assert a['target']==['Original Folder','Artist']
    assert len(a['rows'])==2
    assert [n['name'] for n in a['navigation']]==['Target','Original Folder','Artist']

def test_existing_folder_file_only():
    h=scenario([row(r'Artist\Existing\a.mp3')]); _,a=h.plan()
    assert a[0]['kind']=='file' and a[0]['target']==['Original Folder','Artist','Existing']

def test_wrong_root_membership_repair():
    rel=r'Artist\Existing\a.mp3'; t=track(rel)
    h=scenario([row(rel)],tracks=[t],members={1:{t.identity}})
    c,a=h.plan(); assert c['missing_memberships']==1 and a[0]['kind']=='file'
    h=scenario([row(rel)],tracks=[t],members={4:{t.identity}})
    c,a=h.plan(); assert c['correct']==1 and not a

def test_repair_existing_tracks_using_folder():
    rel=r'Artist\New\a.mp3';t=track(rel)
    h=scenario([row(rel)],tracks=[t],members={1:{t.identity}})
    c,a=h.plan(); assert c['missing_memberships']==1 and a[0]['kind']=='folder'

def test_pending_descendant_defers_folder():
    h=scenario([row(r'Artist\New\a.mp3'),row(r'Artist\New\b.mp3','pending')]);c,a=h.plan()
    assert c['pending_folders']==1 and not a

def test_pending_only_no_action():
    h=scenario([row(r'Artist\New\a.mp3','pending')]); assert h.plan()[1]==[]

def test_same_title_different_parent():
    tree={**BASE,5:('Other',2),6:('Existing',5)}
    h=scenario([row(r'Other\Existing\a.mp3')],tree=tree);_,a=h.plan()
    assert a[0]['navigation'][-1]['id']==6 and not a[0]['navigation'][-1]['unique']

def test_ambiguous_siblings_are_not_guessed():
    h=scenario([row(r'Artist\Existing\a.mp3')],tree={**BASE,5:('Existing',3)})
    with pytest.raises(ValueError,match='Ambiguous'): h.plan()

def test_multiple_source_prefixes_and_no_hardcoded_paths():
    other=r'\\server\Share\Other'; h=scenario([(other+r'\New\x.flac',10,'ready'),row('a.mp3')],roots=[ROOT,other],prefixes={ROOT:['Original Folder'],other:['Original Folder','Artist']})
    _,a=h.plan(); assert {tuple(i['target']) for i in a}=={('Original Folder','Artist'),('Original Folder',)}

def test_longest_root_and_mapping():
    mapper=PathMapper([PathMapping(r'Z:\Alias',ROOT)])
    h=scenario([(r'Z:\Alias\Artist\Existing\a.mp3',10,'ready')],mapper=mapper)
    assert h.plan()[1][0]['target']==['Original Folder','Artist','Existing']

def test_no_duplicate_native_folder_when_playlist_already_exists():
    h=scenario([row(r'Artist\New\a.mp3')],tree={**BASE,5:('New',3),6:('New 2',3)})
    assert h.plan()[1][0]['kind']=='file'

def test_conflicting_track_not_delivered():
    rel=r'Artist\Existing\a.mp3'; h=scenario([row(rel)],tracks=[track(rel,1),track(rel,2)])
    c,a=h.plan(); assert c['conflicts']==1 and not a

def test_old_inventory_state_does_not_verify():
    rel=r'Artist\Existing\a.mp3';t=track(rel)
    h=scenario([row(rel,'pending')],tracks=[t],members={4:{t.identity}})
    old=dict(h.rows[t.path],status='ready')
    assert not h.verified(old)

def test_missing_configured_base_fails_instead_of_parallel_tree():
    with pytest.raises(ValueError,match='does not exist'): scenario([row('a.mp3')],prefixes={ROOT:['Wrong']})

@pytest.fixture
def batch_case(tmp_path):
    rows=[row(r'Artist\New\a.mp3'),row(r'Artist\New\b.mp3')]
    h=scenario(rows); tree=BASE.copy(); tracks=[]; members={}; calls=[]
    b=HierarchyBatch(h.cfg,tmp_path/'lib.db',tmp_path/'state',logging.getLogger('hierarchy'),lambda p:0,sleep=lambda _:None)
    b.hierarchy=lambda: scenario(rows,tree=tree,tracks=tracks,members=members)
    def deliver(p):
        item=json.loads(p.read_text());calls.append(item)
        tree[5]=('New',3)
        for i,r in enumerate(rows,1):
            tracks.append(TrackReference(('u',i),r[0].lower(),True,True,r[1]))
        members[5]={t.identity for t in tracks}
        return 0
    b.deliver=deliver
    return b,tree,tracks,members,calls

def test_folder_batch_verifies_each_member_and_idempotent(batch_case):
    b,_,_,_,calls=batch_case
    with patch('engine_dj_auto_sync.hierarchy_import.validate_source',side_effect=lambda a,*_:a['path']):
        assert b.run(1)==0 and b.run(10)==0
    assert len(calls)==1 and calls[0]['kind']=='folder' and len(calls[0]['rows'])==2 and not b.request.exists()

def test_uncertain_folder_automatically_replanned(batch_case):
    b,tree,_,_,calls=batch_case
    b.deliver=lambda p: (calls.append(json.loads(p.read_text())),11)[1]
    with patch('engine_dj_auto_sync.hierarchy_import.validate_source',side_effect=lambda a,*_:a['path']):
        assert b.run(10)==2
        assert b.run(10)==2
        assert len(calls)==2
        tree[5]=('New',3)
        assert b.run(10)==2
    assert len(calls)==3
    assert calls[0]['kind']=='folder'
    assert calls[1]['kind']=='folder'
    assert calls[2]['kind']=='file'


def test_recovery_preserves_verified_partial_import(batch_case):
    b,tree,tracks,members,calls=batch_case
    b.deliver=lambda p: (calls.append(json.loads(p.read_text())),11)[1]

    with patch('engine_dj_auto_sync.hierarchy_import.validate_source',side_effect=lambda a,*_:a['path']):
        assert b.run(10)==2

        tree[5]=('New',3)
        imported=track(r'Artist\New\a.mp3')
        tracks.append(imported)
        members[5]={imported.identity}

        with patch.object(b, 'remember_verified') as remember:
            assert b.run(10)==2
            remember.assert_called_once()
            assert len(remember.call_args.args[0]['rows'])==1

    assert len(calls)==2
    assert calls[1]['kind']=='file'
    assert calls[1]['path'].endswith('b.mp3')


def test_recovery_discards_removed_unimported_source(batch_case):
    b,_,_,_,calls=batch_case
    b.deliver=lambda p: (calls.append(json.loads(p.read_text())),11)[1]

    with patch('engine_dj_auto_sync.hierarchy_import.validate_source',side_effect=lambda a,*_:a['path']):
        assert b.run(10)==2
        b.hierarchy=lambda: scenario([])
        assert b.run(10)==0

    assert len(calls)==1
    assert not b.request.exists()

def test_preflight_safe_retry(batch_case):
    b,_,_,_,calls=batch_case; good=b.deliver; b.deliver=lambda _:10
    with patch('engine_dj_auto_sync.hierarchy_import.validate_source',side_effect=lambda a,*_:a['path']):
        assert b.run(10)==2
        assert json.loads(b.request.read_text())['phase']=='prepared'
        b.deliver=good; assert b.run(10)==0
    assert len(calls)==1

def test_pause_prevents_delivery(batch_case):
    b,_,_,_,calls=batch_case; b.can_submit=lambda:False
    assert b.run(10)==0 and not calls


def test_ocr_spacing_requires_unique_database_title():
    tree = {1: ('NAS Music', 0), 2: ('NAS-Music', 1)}
    h = scenario([], tree=tree, prefixes={})
    assert h.navigation(())[0]['space_unique']
    tree[3] = ('NASMusic', 0)
    h = scenario([], tree=tree, prefixes={})
    assert not h.navigation(())[0]['space_unique']
    assert h.navigation(('NAS-Music',))[1]['space_unique']


def test_navigation_exposes_only_globally_unique_direct_child_anchors():
    tree={**BASE,5:('Other',2),6:('Existing',5),7:('Unique sibling',3)}
    h=scenario([row(r'Artist\Existing\a.mp3')],tree=tree)
    artist=h.navigation(['Original Folder','Artist'])[-1]
    assert set(artist['children'])=={'Existing','Unique sibling'}
    assert artist['unique_children']==['Unique sibling']

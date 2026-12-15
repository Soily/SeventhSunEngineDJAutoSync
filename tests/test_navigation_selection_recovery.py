"""Regression scenarios for the reported selected-folder/scroll-away failure."""
from dataclasses import replace
from pathlib import Path
import base64
import json
import subprocess
import sys

import pytest
from engine_dj_auto_sync.navigation import Navigator, TreeModel, Row, Frame, reacquire_confirmed_row
from engine_dj_auto_sync.ocr_name_matcher import OCRNameMatcher, footer_matches
from test_navigation_controller import Desktop, make_path

NAME = '_Artist_Freethinkers-Inc'
OCR = '-Artist-Freethinkers-lnc'
LIVE_SIDEBAR = '-Artist_Freethinkers-lnc'
LIVE_READS = [
    ['_Årtist_Freethinkers-lnc (1 Track - 4m38s)', 'No jobs running'],
    ['-Artists-reethinkers-lnc (1 Track - 4m38s)'],
    ['_Artist_Fræthinkers-Inc (I Track- 4m3Bs)'],
]


def test_actual_v103_footer_capture():
    matcher = OCRNameMatcher([(1, NAME), (2, 'Freethinkers Incorporated'), (3, 'Whitechapel')])
    assert matcher.candidate(LIVE_SIDEBAR) == 1
    assert footer_matches(matcher, 1, LIVE_READS)
    assert footer_matches(matcher, 1, LIVE_READS[:1])
    assert footer_matches(matcher, 1, LIVE_READS[2:])
    assert not footer_matches(matcher, 1, LIVE_READS[1:2])
    assert not footer_matches(matcher, 1, LIVE_READS + [['Whitechapel (1 Track)']])


@pytest.mark.parametrize('competing', ['_Årtist_Freethinkers-Inc', '_Artist_Fræthinkers-Inc'])
def test_new_glyph_confusions_do_not_override_catalog_collisions(competing):
    matcher = OCRNameMatcher([(1, NAME), (2, competing)])
    assert matcher.candidate(LIVE_SIDEBAR) is None
    assert not footer_matches(matcher, 1, LIVE_READS)
    assert footer_matches(matcher, 2, [[competing+' (1 Track)']])


def test_live_footer_count_and_path_remain_verified():
    from engine_dj_auto_sync.windows_footer import recover_footer
    path = make_path([(1,'Root',None),(2,NAME,1)],[1,2])
    request = dict(navigation=path, playlist_id=2, count=1)
    reads = [dict(lines=lines) for lines in LIVE_READS]
    assert recover_footer(request, reads) == LIVE_READS[0][0]
    assert recover_footer(request, reads[2:]) == LIVE_READS[2][0]
    with pytest.raises(ValueError, match='track count'):
        recover_footer(dict(request, count=2), reads)
    with pytest.raises(ValueError, match='track count'):
        recover_footer(request, reads + [dict(lines=[NAME+' (2 Tracks)'])])
    with pytest.raises(ValueError, match='playlist ID'):
        recover_footer(dict(request, playlist_id=1), reads)



def test_actual_sidebar_and_split_footer_with_competing_names():
    matcher = OCRNameMatcher([(1,NAME),(2,'Freethinkers Incorporated'),(3,'Whitechapel')])
    assert matcher.candidate(OCR) == 1
    assert footer_matches(matcher,1,[[OCR+' (1 2 Tracks - 5m)'],[],[NAME+' (12 Tracks)']])
    assert not footer_matches(matcher,1,[[OCR+' (12 Tracks)'],['Whitechapel (12 Tracks)']])
    assert not footer_matches(matcher,1,[['No jobs running']])
    assert not footer_matches(OCRNameMatcher([(1,NAME),(2,OCR)]),1,[[OCR+' (12 Tracks)']])


def test_appended_target_visible_with_parent_offscreen_and_bad_sort_hint():
    catalog=[(1,'NAS Music',None),(2,'NAS-Music',1)]+[(i,f'Artist {i:03d}',2) for i in range(3,60)]+[(60,NAME,2)]
    desktop=Desktop(catalog,(1,2),offset=40*30,errors={60:(OCR,60)})
    model=TreeModel(make_path(catalog,[1,2,60]))
    nav=Navigator(model,desktop)
    assert nav.locate()[1].raw==60
    assert desktop.actions==[('confirm',60)]


def test_transient_confirmation_failure_retries_without_scroll_or_resize():
    catalog=[(1,'Root',None),(2,NAME,1)]
    desktop=Desktop(catalog,(1,),errors={2:(OCR,45)})
    desktop.width=200
    desktop.resize=lambda *_:pytest.fail('Visible candidate must not resize')
    original=desktop.confirm
    def confirm(frame,row,name):
        fresh,hit=original(frame,row,name)
        return fresh,hit if len(desktop.actions)>1 else None
    desktop.confirm=confirm
    assert Navigator(TreeModel(make_path(catalog,[1,2])),desktop).locate()[1].raw==2
    assert desktop.actions==[('confirm',2),('confirm',2)]


def test_unresolved_visible_candidate_preserves_position():
    catalog=[(1,'Root',None),(2,NAME,1)]
    desktop=Desktop(catalog,(1,),errors={2:(OCR,45)})
    original=desktop.confirm
    desktop.confirm=lambda *args:(original(*args)[0],None)
    with pytest.raises(ValueError,match='no scroll issued'):
        Navigator(TreeModel(make_path(catalog,[1,2])),desktop).locate()
    assert desktop.actions==[('confirm',2)]*3


def test_after_expansion_target_is_checked_before_first_scroll():
    catalog=[(1,'Root',None),(2,NAME,1)]
    desktop=Desktop(catalog,errors={2:(OCR,45)})
    assert Navigator(TreeModel(make_path(catalog,[1,2])),desktop).locate()[1].raw==2
    assert desktop.actions==[('expand',1),('confirm',2)]


def test_selected_row_temporarily_missing_then_recovered_with_fresh_token():
    row=Row(OCR,60,90,(100,90))
    before=Frame((row,), (b'abc',), (0,0,500,400), 'old')
    frames=iter([replace(before,rows=(),token='missing'),replace(before,token='new')])
    class Adapter:
        def observe(self): return next(frames)
    fresh,hit=reacquire_confirmed_row(Adapter(),before,row,NAME,True,4)
    assert fresh.token=='new' and hit==row


def test_reacquire_rejects_moved_viewport():
    row=Row(OCR,60,90,(100,90))
    before=Frame((row,), (b'abc',), (0,0,500,400), 'old')
    class Adapter:
        def observe(self): return replace(before,region=(0,0,600,400),token='moved')
    assert reacquire_confirmed_row(Adapter(),before,row,NAME,True,4)[1] is None


def test_windows_native_bridge_uses_footer_and_fresh_row_without_wheel():
    pytest.importorskip('PIL')
    root=Path(__file__).resolve().parents[1]
    path=make_path([(1,'Root',None),(2,NAME,1)],[1,2])
    image=Path(__file__).parent/'fixtures'/'navigation'/'real-sidebar-0.png'
    command=[sys.executable,str(root/'src'/'engine_dj_auto_sync'/'windows_navigation.py')]
    with subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as worker:
        def reply(data):
            worker.stdin.write(base64.b64encode(json.dumps(data).encode()).decode()+'\n')
            worker.stdin.flush()
        reply({'navigation':path})
        events=[]; captures=0
        for line in worker.stdout:
            req=json.loads(line); op=req['op']; events.append(op)
            if op=='observe':
                captures+=1
                rows=[dict(text='Root',x=20,y=40,point=[40,40])]
                if captures!=2: rows.append(dict(text=LIVE_SIDEBAR,x=35,y=70,point=[80,70]))
                reply(dict(region=[0,0,188,390],image=str(image),token=str(captures),rows=rows))
            elif op=='confirm':
                assert req['name']==NAME and req['token']=='1'
                reply(dict(footer_reads=[dict(lines=lines) for lines in LIVE_READS]))
            elif op=='verify':
                assert req['token']=='3'; reply(dict(ok=True))
            elif op=='result':
                assert req['token']=='3' and req['point']==[80,70] and req['text']==LIVE_SIDEBAR
                break
            elif op!='log': pytest.fail(str(req))
        assert worker.wait(timeout=5)==0
    assert events.count('confirm')==1 and 'scroll' not in events


def test_macos_native_adapter_recovers_missing_selected_caption(monkeypatch):
    from engine_dj_auto_sync.macos import navigation_adapter
    row=Row(OCR,60,90,(100,90))
    before=Frame((row,), (b'abc',), (0,0,500,400), 'old')
    frames=iter([replace(before,rows=(),token='missing'),replace(before,token='new')])
    adapter=navigation_adapter.MacAdapter(None,None,lambda _:None,None,before.region,lambda:None,None,lambda:True)
    adapter.verify=lambda _:None
    adapter.observe=lambda:next(frames)
    monkeypatch.setattr(navigation_adapter.time,'sleep',lambda _:None)
    fresh,hit=adapter.confirm(before,row,NAME)
    assert fresh.token=='new' and hit==row


def test_ambiguous_footer_capture_cannot_be_hidden_by_later_exact_read():
    matcher=OCRNameMatcher([(1,NAME),(2,'-Artist_Freethinkers-Inc')])
    assert not footer_matches(matcher,1,[[OCR+' (12 Tracks)'],[NAME+' (12 Tracks)']])


def test_endpoint_reobservation_recovers_target_before_second_wheel():
    catalog=[(1,'Root',None),(2,NAME,1)]
    desktop=Desktop(catalog,(1,),errors={2:(OCR,45)},blank_pages=(1,2))
    # Both rows are in the initial viewport, which is stationary at the end.
    # The first wheel's screenshot is blank; the reobservation recovers OCR.
    frame=desktop.observe()
    nav=Navigator(TreeModel(make_path(catalog,[1,2])),desktop)
    fresh,ended=nav._step(frame,1)
    assert not ended and nav._ocr_leaf(fresh).raw==2
    assert desktop.actions==[('scroll',1,1)]


def test_page_checks_target_before_returning_ancestor_anchor():
    catalog=[(1,'Root',None),(2,NAME,1)]+[(i,f'Other {i}',1) for i in range(3,30)]
    desktop=Desktop(catalog,(1,),offset=3*30,errors={2:(OCR,45)})
    nav=Navigator(TreeModel(make_path(catalog,[1,2])),desktop)
    assert nav.locate()[1].raw==2
    assert desktop.actions==[('scroll',-1,1),('confirm',2)]


def test_macos_destructive_footer_keeps_expected_count_and_path():
    from types import SimpleNamespace
    from engine_dj_auto_sync.macos.folder_removal import verify_footer, ActivePlaylistMismatch
    catalog=[(1,'Root',None),(2,NAME,1)]
    path=make_path(catalog,[1,2])
    screen=SimpleNamespace(x=0,y=0,width=1600,height=1200,
                           read=lambda _:([dict(text=OCR+' (1 2 Tracks)',confidence=1)],'footer'),
                           verify=lambda _:None)
    assert verify_footer(screen,NAME,12,path)=='footer'
    with pytest.raises(ActivePlaylistMismatch):
        verify_footer(screen,NAME,13,path)

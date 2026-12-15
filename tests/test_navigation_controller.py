"""Exercise the shared state machine without Engine DJ, OCR or native input."""
from collections import Counter
from pathlib import Path
import random

import pytest
from engine_dj_auto_sync.navigation import Frame, Navigator, Row, StaleFrame, TreeModel, displacement, pillow_profile


def make_path(catalog, ids, force_scoped=()):
    tree={i:(name,parent) for i,name,parent in catalog}
    counts=Counter(name.casefold() for name,_ in tree.values())
    path=[dict(id=i,name=tree[i][0],unique=counts[tree[i][0].casefold()]==1 and i not in force_scoped) for i in ids]
    path[-1]['catalog']=catalog
    return path


class Desktop:
    pitch=30
    height=600
    width=450

    def __init__(self,catalog,expanded=(),*,offset=0,hidden=(),errors=None,blank_pages=(),stale=False):
        self.catalog=catalog
        self.expanded=set(expanded)
        self.offset=offset
        self.hidden=set(hidden)
        self.errors=errors or {}
        self.blank_pages=set(blank_pages)
        self.actions=[]
        self.capture=0
        self.stale=stale
        self.last=None
        # Independent pixel sensor: unique nonuniform scanlines for each row.
        self.pixels={i:tuple(bytes(random.Random(i*1000+y).sample(range(256),96)) if 7<=y<=20 else bytes(96) for y in range(self.pitch)) for i,_,_ in catalog}
        self.pixels[-1]=tuple(bytes(random.Random(800000+y).sample(range(256),96)) for y in range(self.pitch))

    def flatten(self):
        result=[]
        def visit(parent,depth):
            for i,name,p in self.catalog:
                if p==parent:
                    result.append((i,name,depth))
                    if i in self.expanded:
                        visit(i,depth+1)
        visit(None,0)
        return result

    def observe(self):
        self.capture+=1
        flat=self.flatten()
        pixels=[]; rows=[]
        for index,(i,name,depth) in enumerate(flat):
            y=index*self.pitch-self.offset+self.pitch//2
            if 0<=y<self.height and i not in self.hidden and self.capture not in self.blank_pages:
                text,x=self.errors.get(i,(name,30+depth*15))
                rows.append(Row(text,x,y,(x+30,y),raw=i))
            pixels.extend(self.pixels[i])
        pixels=tuple((pixels+[bytes(96)]*self.height)[self.offset:self.offset+self.height])
        self.last=Frame(tuple(rows),pixels,(0,0,self.width,self.height),self.capture)
        return self.last

    def verify(self,frame):
        if self.stale:
            self.stale=False
            raise StaleFrame('simulated hover repaint')
        if frame.token!=self.last.token:
            raise StaleFrame('stale observation')

    def scroll(self,frame,direction,notches):
        self.verify(frame)
        self.actions.append(('scroll',direction,notches))
        self.offset=max(0,min(max(0,len(self.flatten())*self.pitch-self.height),self.offset+direction*notches*3*self.pitch))

    def expand(self,frame,row):
        self.verify(frame)
        self.actions.append(('expand',row.raw))
        self.expanded.add(row.raw)

    def confirm(self,frame,row,name):
        self.verify(frame)
        self.actions.append(('confirm',row.raw))
        fresh=self.observe()
        hit=[r for r in fresh.rows if r.raw==row.raw]
        expected=dict((i,n) for i,n,_ in self.catalog)[row.raw]
        return fresh,hit[0] if expected==name and len(hit)==1 else None


def large_tree():
    catalog=[(1,'NAS Music',None),(2,'NAS-Music',1)]
    catalog += [(i,f'Artist {i:03d}',2) for i in range(3,255)]
    catalog += [(255,'Various artists',2),(256,'Gladiator; Music From The Motion Picture)',255),
                (257,'Whitechapel',2),(258,'Other',None),(259,'Various artists',258),
                (260,'Unrelated album',259)]
    return catalog,make_path(catalog,[1,2,255,256])


def test_256_playlists_no_reversal_despite_ocr_gaps_and_false_outdent():
    catalog,path=large_tree()
    desktop=Desktop(catalog,expanded=(1,2,258),hidden=range(5,250,6),
                    errors={7:('Artist 007',12),33:('Unreadable',9),254:('Artist 254',8)},blank_pages=(4,))
    frame,row=Navigator(TreeModel(path),desktop).locate()
    assert row.raw==256
    assert ('expand',255) in desktop.actions
    assert all(a[1]==1 for a in desktop.actions if a[0]=='scroll')
    assert len([a for a in desktop.actions if a[0]=='scroll'])<85
    assert any(a[2]>1 for a in desktop.actions if a[0]=='scroll')


def test_target_visible_does_not_restart_search_at_root():
    catalog,path=large_tree()
    desktop=Desktop(catalog,expanded=(1,2,255),offset=245*30)
    assert Navigator(TreeModel(path),desktop).locate()[1].raw==256
    assert desktop.actions==[]


def test_duplicate_child_in_other_branch_is_never_authorized():
    catalog=[(1,'Root',None),(2,'First',1),(3,'Target',1),(4,'Other',None),(5,'Target',4),(6,'Other child',4)]
    path=make_path(catalog,[1,3]); desktop=Desktop(catalog,(1,4),hidden=(3,))
    with pytest.raises(ValueError,match='without localizing'):
        Navigator(TreeModel(path),desktop).locate()
    assert not any(a[0]=='expand' and a[1]==5 for a in desktop.actions)


def test_duplicate_child_is_found_under_correct_parent():
    catalog=[(1,'Root',None),(2,'First',1),(3,'Target',1),(4,'Other',None),(5,'Target',4),(6,'Other child',4)]
    desktop=Desktop(catalog,(1,4))
    assert Navigator(TreeModel(make_path(catalog,[1,3])),desktop).locate()[1].raw==3


def test_clipped_leaf_confirmed_by_independent_selection():
    catalog=[(1,'Root',None),(2,'An exceptionally long album name',1),(3,'Other',1)]
    desktop=Desktop(catalog,(1,),errors={2:('An except...album name',45)})
    assert Navigator(TreeModel(make_path(catalog,[1,2])),desktop).locate()[1].raw==2
    assert desktop.actions==[('confirm',2)]


def test_ambiguous_clipped_title_is_not_accepted_without_confirmation():
    catalog=[(1,'Root',None),(2,'An exceptionally long album name',1),(3,'An exceptional other album name',1)]
    desktop=Desktop(catalog,(1,),hidden=(2,),errors={3:('An except...album name',45)})
    with pytest.raises(ValueError):
        Navigator(TreeModel(make_path(catalog,[1,2])),desktop).locate()


def test_stale_frame_reobserved_before_action():
    catalog=[(1,'Root',None),(2,'Child',1)]
    desktop=Desktop(catalog,stale=True)
    assert Navigator(TreeModel(make_path(catalog,[1,2])),desktop).locate()[1].raw==2
    assert desktop.actions==[('expand',1)]


def test_pause_propagates_without_further_input():
    catalog,path=large_tree()
    desktop=Desktop(catalog,(1,2))
    original=desktop.scroll
    def scroll(*args):
        if len(desktop.actions)==2:
            raise ValueError('Mode changed during navigation.')
        original(*args)
    desktop.scroll=scroll
    with pytest.raises(ValueError,match='Mode changed'):
        Navigator(TreeModel(path),desktop).locate()
    assert len(desktop.actions)==2


def test_physical_motion_from_real_sidebar_crops():
    pytest.importorskip('PIL')
    folder=Path(__file__).parent/'fixtures'/'navigation'
    a=pillow_profile(folder/'real-sidebar-0.png',390)
    b=pillow_profile(folder/'real-sidebar-1.png',390)
    assert displacement(a,b)==-90
    assert displacement(b,a)==90
    assert displacement(a,a)==0


def test_recorded_controller_session_can_replay_offline(tmp_path):
    from engine_dj_auto_sync.navigation_trace import RecordingAdapter,replay
    catalog,path=large_tree()
    desktop=Desktop(catalog,(1,2),hidden=range(5,250,6))
    recording=RecordingAdapter(desktop,path,tmp_path)
    assert Navigator(TreeModel(path),recording).locate()[1].raw==256
    frame,row=replay(recording.directory,lambda message:None)
    assert row.text==path[-1]['name']


def test_windows_worker_line_protocol_uses_real_common_controller(tmp_path):
    import base64
    import json
    import subprocess
    import sys
    pytest.importorskip('PIL')
    root=Path(__file__).resolve().parents[1]
    path=make_path([(1,'Root',None),(2,'Album',1)],[1,2])
    image=Path(__file__).parent/'fixtures'/'navigation'/'real-sidebar-0.png'
    command=[sys.executable,str(root/'src'/'engine_dj_auto_sync'/'windows_navigation.py')]
    with subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as worker:
        def reply(data):
            worker.stdin.write(base64.b64encode(json.dumps(data).encode()).decode()+'\n')
            worker.stdin.flush()
        reply({'navigation':path})
        events=[]
        for line in worker.stdout:
            request=json.loads(line); events.append(request['op'])
            if request['op']=='observe':
                reply(dict(region=[0,0,188,390],image=str(image),token='frame-1',rows=[dict(text='Root',x=20,y=40,point=[40,40]),dict(text='Album',x=35,y=70,point=[80,70])]))
            elif request['op']=='verify':
                assert request['token']=='frame-1'; reply(dict(ok=True))
            elif request['op']=='result':
                assert request['point']==[80,70] and request['text']=='Album'
                break
            elif request['op']!='log':
                pytest.fail(str(request))
        assert worker.wait(timeout=5)==0
    assert events==['observe','verify','log','result']


def test_macos_adapter_uses_common_controller_when_database_model_available(monkeypatch):
    from engine_dj_auto_sync.macos import vision,navigation_adapter
    catalog=[(1,'Root',None),(2,'Child',1)]
    desktop=Desktop(catalog,(1,))
    frame=desktop.observe()
    region=frame.region
    raw=[dict(text=r.text,point=r.point,width=(r.point[0]-r.x)*2/region[2],confidence=1) for r in frame.rows]
    monkeypatch.setattr(navigation_adapter,'qt_profile',lambda *_:frame.profile)
    calls=[]
    row,token=vision.expand_to(lambda _: (raw,'snapshot'),lambda v:calls.append(v),
                              lambda p:pytest.fail('Already visible; no click needed'),region,
                              make_path(catalog,[1,2]),scroll=lambda *_:pytest.fail('Already visible; no scroll needed'),
                              image=lambda _:b'fake capture')
    assert row['text']=='Child' and token=='snapshot' and calls==['snapshot']


def test_duplicate_destination_visible_between_known_siblings_does_not_scroll_up():
    catalog,path=large_tree()
    desktop=Desktop(catalog,expanded=(1,2),offset=245*30,
                    errors={255:('Various artists',10)})
    # The import destination is the artist folder, not the not-yet-created
    # album. Its duplicate global caption and bad OCR x must not force a
    # return to the root when both neighbouring anchors prove its identity.
    destination=make_path(catalog,[1,2,255])
    assert Navigator(TreeModel(destination),desktop).locate()[1].raw==255
    assert desktop.actions==[]


def test_duplicate_destination_localized_by_unique_direct_child():
    catalog=[(1,'Root',None),(2,'Artists',1),(3,'Various artists',2),
             (4,'Unique Album',3),(5,'Other',None),(6,'Various artists',5)]
    desktop=Desktop(catalog,(1,2,3,5),hidden=(1,2))
    assert Navigator(TreeModel(make_path(catalog,[1,2,3])),desktop).locate()[1].raw==3
    assert desktop.actions==[]


def test_duplicate_inside_same_subtree_still_needs_direct_child_evidence():
    catalog=[(1,'Root',None),(2,'A',1),(3,'Target',2),(4,'B',1),
             (5,'Target',1),(6,'C',1),(7,'Other',None)]
    desktop=Desktop(catalog,(1,2),hidden=(5,))
    with pytest.raises(ValueError):
        Navigator(TreeModel(make_path(catalog,[1,5])),desktop).locate()


def test_accelerates_far_away_and_brakes_before_target_without_reversal():
    catalog=[(1,'Root',None)]+[(i,f'Artist {i:03d}',1) for i in range(2,257)]
    path=make_path(catalog,[1,250]); desktop=Desktop(catalog,(1,))
    observed=[]; original=desktop.scroll
    def scroll(frame,direction,notches):
        observed.append((desktop.offset,direction,notches))
        return original(frame,direction,notches)
    desktop.scroll=scroll
    assert Navigator(TreeModel(path),desktop).locate()[1].raw==250
    assert all(direction==1 for _,direction,_ in observed)
    far=[steps for offset,_,steps in observed if 600<offset<4500]
    near=[steps for offset,_,steps in observed if offset>6300]
    assert max(far)>=5
    assert near and min(near)<max(far)
    assert len(observed)<25


def test_initial_direction_toward_target_when_only_sibling_anchors_visible():
    catalog=[(1,'Root',None)]+[(i,f'Artist {i:03d}',1) for i in range(2,257)]
    desktop=Desktop(catalog,(1,),offset=100*30)
    assert Navigator(TreeModel(make_path(catalog,[1,250])),desktop).locate()[1].raw==250
    assert all(a[1]==1 for a in desktop.actions if a[0]=='scroll')


def test_unordered_siblings_do_not_supply_a_distance_hint():
    catalog=[(1,'Root',None),(2,'C',1),(3,'A',1),(4,'B',1),(5,'Target',1)]
    desktop=Desktop(catalog,(1,),hidden=(5,))
    model=TreeModel(make_path(catalog,[1,5]))
    assert model.distance_hint(desktop.observe(),*model.path) is None


def test_stale_scroll_view_does_not_trigger_reverse_search():
    catalog=[(1,'Root',None)]+[(i,f'Artist {i:03d}',1) for i in range(2,81)]
    desktop=Desktop(catalog,(1,),stale=True)
    assert Navigator(TreeModel(make_path(catalog,[1,80])),desktop).locate()[1].raw==80
    assert all(a[1]==1 for a in desktop.actions if a[0]=='scroll')


def test_descending_order_supplies_correct_initial_direction():
    catalog=[(1,'Root',None)]+[(i,f'Artist {i:03d}',1) for i in reversed(range(2,100))]
    desktop=Desktop(catalog,(1,),offset=40*30)
    assert Navigator(TreeModel(make_path(catalog,[1,8])),desktop).locate()[1].raw==8
    assert all(a[1]==1 for a in desktop.actions if a[0]=='scroll')


def test_sidebar_widens_before_using_clipped_title_and_replays(tmp_path):
    from engine_dj_auto_sync.navigation_trace import RecordingAdapter,replay
    catalog=[(1,'Root',None),(2,'An exceptionally long album name',1),(3,'Other',1)]
    path=make_path(catalog,[1,2])
    desktop=Desktop(catalog,(1,),errors={2:('An except...album name',45)})
    desktop.width=200
    def resize(frame,width):
        desktop.verify(frame)
        desktop.actions.append(('resize',width))
        desktop.width=width
        desktop.errors.clear()
    desktop.resize=resize
    recording=RecordingAdapter(desktop,path,tmp_path)
    frame,row=Navigator(TreeModel(path),recording).locate()
    assert row.raw==2 and frame.region[2]>200
    assert len(desktop.actions)==1 and desktop.actions[0][0]=='resize'
    assert replay(recording.directory,lambda _:None)[1].text==catalog[1][1]


def test_sidebar_limit_falls_back_to_existing_confirmation():
    catalog=[(1,'Root',None),(2,'An exceptionally long album name',1)]
    desktop=Desktop(catalog,(1,),errors={2:('An except...album name',45)})
    desktop.resize=lambda frame,width:desktop.actions.append(('resize',width))
    assert Navigator(TreeModel(make_path(catalog,[1,2])),desktop).locate()[1].raw==2
    assert [a[0] for a in desktop.actions]==['resize','confirm']


def test_sidebar_no_resize_if_target_is_already_localized():
    catalog=[(1,'Root',None),(2,'Target',1),(3,'Long playlist for other tracks',1)]
    desktop=Desktop(catalog,(1,),errors={3:('Long play...tracks',45)})
    desktop.resize=lambda *_:pytest.fail('Unnecessary resize')
    assert Navigator(TreeModel(make_path(catalog,[1,2])),desktop).locate()[1].raw==2


def test_sidebar_widens_before_forward_navigation_without_reversal():
    catalog=[(1,'Root',None)]+[(i,f'Artist {i:03d}',1) for i in range(2,80)]+[(80,'An exceptionally long album name',1)]
    desktop=Desktop(catalog,(1,),errors={80:('An except...album name',45)})
    desktop.width=200
    def resize(frame,width):
        desktop.verify(frame); desktop.actions.append(('resize',width))
        desktop.width=width; desktop.errors.clear()
    desktop.resize=resize
    assert Navigator(TreeModel(make_path(catalog,[1,80])),desktop).locate()[1].raw==80
    assert desktop.actions[0][0]=='resize'
    assert sum(a[0]=='resize' for a in desktop.actions)==1
    assert all(a[1]==1 for a in desktop.actions if a[0]=='scroll')


@pytest.mark.parametrize('name',['mac','windows-narrow','windows-wide'])
def test_sidebar_divider_from_actual_engine_dj_screenshot(name):
    from engine_dj_auto_sync.sidebar_layout import divider_column
    Image=pytest.importorskip('PIL.Image')
    fixture=Path(__file__).parent/'fixtures'/'navigation'/f'divider-{name}.png'
    with Image.open(fixture) as image:
        raw=image.tobytes(); w,h=image.size
        rows=[raw[y*w:(y+1)*w] for y in range(h)]
    assert abs(divider_column(rows,8,w-8)-24)<=2


def test_sidebar_refuses_multiple_plausible_dividers():
    from engine_dj_auto_sync.sidebar_layout import divider_column
    row=bytearray([20]*60); row[20]=row[40]=10
    assert divider_column([bytes(row)]*100,10,50) is None
    assert divider_column([bytes([20]*60)]*100,10,50) is None


def test_sidebar_literal_ellipsis_and_unmatched_ocr_not_layout_evidence():
    from engine_dj_auto_sync.sidebar_layout import requested_width
    catalog=[(1,'Root',None),(2,'Not visible',1),(3,'Literal ... dots',1), (4,'Other',1)]
    desktop=Desktop(catalog,(1,),hidden=(2,),errors={4:('Unknow...text',40)})
    assert requested_width(TreeModel(make_path(catalog,[1,2])),desktop.observe()) is None


def test_mac_adapter_updates_region_after_resize(monkeypatch):
    from engine_dj_auto_sync.macos import navigation_adapter
    catalog=[(1,'Root',None),(2,'An exceptionally long album name',1)]
    desktop=Desktop(catalog,(1,),errors={2:('An except...album name',45)})
    desktop.width=200
    def read(region):
        assert region[2]==desktop.width
        frame=desktop.observe()
        rows=[dict(text=r.text,point=r.point,width=2*(r.point[0]-r.x)/region[2],confidence=1) for r in frame.rows]
        return rows,frame.token
    def resize(frame,width,guard):
        guard(); desktop.width=width; desktop.errors.clear()
        return (0,0,width,desktop.height)
    monkeypatch.setattr(navigation_adapter,'qt_profile',lambda *_:desktop.last.profile)
    adapter=navigation_adapter.MacAdapter(read,lambda t:None,lambda _:pytest.fail('Unexpected click'),
        lambda *_:pytest.fail('Unexpected scroll'),(0,0,200,600),lambda:None,lambda _:b'capture',resize=resize)
    frame,row=Navigator(TreeModel(make_path(catalog,[1,2])),adapter).locate()
    assert frame.region[2]>200 and row.raw["text"]==catalog[1][1]


@pytest.mark.parametrize('clipped_visible',[False,True])
def test_windows_worker_requests_resize_and_reobserves_new_geometry(tmp_path,clipped_visible):
    import base64,json,subprocess,sys
    pytest.importorskip('PIL')
    root=Path(__file__).resolve().parents[1]
    path=make_path([(1,'Root',None),(2,'An exceptionally long album name',1)],[1,2])
    image=Path(__file__).parent/'fixtures'/'navigation'/'real-sidebar-0.png'
    command=[sys.executable,str(root/'src'/'engine_dj_auto_sync'/'windows_navigation.py')]
    width=188; changed=False; events=[]
    with subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as worker:
        def reply(data):
            worker.stdin.write(base64.b64encode(json.dumps(data).encode()).decode()+'\n'); worker.stdin.flush()
        reply({'navigation':path})
        for line in worker.stdout:
            request=json.loads(line); op=request['op']; events.append(op)
            if op=='observe':
                reply(dict(region=[0,0,width,390],image=str(image),token=str(width),rows=[
                    dict(text='Root',x=20,y=40,point=[40,40])] + ([
                    dict(text=path[-1]['name'] if changed else 'An except...album name',x=35,y=70,point=[100 if changed else 80,70])] if changed or clipped_visible else [])))
            elif op=='verify':
                assert request['token']==str(width); reply(dict(ok=True))
            elif op=='resize':
                assert not changed and request['token']==str(width) and request['width']>width
                width=request['width']; changed=True; reply(dict(changed=True))
            elif op=='result':
                assert changed and request['token']==str(width) and request['point']==[100,70]; break
            elif op!='log': pytest.fail(str(request))
        assert worker.wait(timeout=5)==0
    assert events.count('resize')==1 and events.count('observe')==2


@pytest.mark.parametrize('blank',[False,True])
def test_sidebar_preflight_uses_offscreen_target_before_any_scroll(blank):
    catalog=[(1,'Root',None)]+[(i,f'Artist {i:03d}',1) for i in range(2,80)]+[
        (80,'A very long album title with no visible abbreviation anywhere',1)]
    desktop=Desktop(catalog,(1,),blank_pages=(1,) if blank else ())
    desktop.width=200
    def resize(frame,width):
        desktop.verify(frame); desktop.actions.append(('resize',width)); desktop.width=width
    desktop.resize=resize
    reports=[]
    assert Navigator(TreeModel(make_path(catalog,[1,80])),desktop,reports.append).locate()[1].raw==80
    assert desktop.actions[0][0]=='resize'
    assert desktop.actions[0][1]>450
    assert sum(a[0]=='resize' for a in desktop.actions)==1
    assert reports[0].startswith('Sidebar preflight for full target path')


def test_sidebar_preflight_also_improves_short_offscreen_destination():
    catalog=[(1,'Root',None)]+[(i,f'Artist {i:03d}',1) for i in range(2,80)]
    desktop=Desktop(catalog,(1,)); desktop.width=150
    def resize(frame,width):
        desktop.actions.append(('resize',width)); desktop.width=width
    desktop.resize=resize
    assert Navigator(TreeModel(make_path(catalog,[1,79])),desktop).locate()[1].raw==79
    assert desktop.actions[0][0]=='resize' and desktop.actions[0][1]>=300


def test_sidebar_preflight_retains_sufficient_width_without_drag():
    catalog=[(1,'Root',None)]+[(i,f'Artist {i:03d}',1) for i in range(2,80)]
    desktop=Desktop(catalog,(1,)); desktop.width=750
    desktop.resize=lambda *_:pytest.fail('Already sufficiently wide')
    assert Navigator(TreeModel(make_path(catalog,[1,79])),desktop).locate()[1].raw==79


def test_sidebar_preflight_at_native_limit_continues_without_repeated_drags():
    catalog=[(1,'Root',None)]+[(i,f'Artist {i:03d}',1) for i in range(2,80)]+[
        (80,'A very long album title with no visible abbreviation anywhere',1)]
    desktop=Desktop(catalog,(1,)); desktop.width=150
    def resize(frame,width):
        desktop.actions.append(('resize',width)); desktop.width=260
    desktop.resize=resize
    assert Navigator(TreeModel(make_path(catalog,[1,80])),desktop).locate()[1].raw==80
    assert desktop.actions[0][0]=='resize'
    assert sum(a[0]=='resize' for a in desktop.actions)==1


def test_sidebar_preflight_no_movement_still_searches():
    catalog=[(1,'Root',None)]+[(i,f'Artist {i:03d}',1) for i in range(2,80)]
    desktop=Desktop(catalog,(1,)); desktop.width=150
    desktop.resize=lambda frame,width:desktop.actions.append(('resize',width))
    assert Navigator(TreeModel(make_path(catalog,[1,79])),desktop).locate()[1].raw==79
    assert desktop.actions[0][0]=='resize'
    assert sum(a[0]=='resize' for a in desktop.actions)==1



def test_sidebar_can_still_react_to_later_clipped_caption():
    catalog=[(1,'Root',None)]+[(i,f'Artist {i:03d}',1) for i in range(2,80)]+[
        (80,'An exceptionally long album name',1)]
    desktop=Desktop(catalog,(1,),errors={80:('An except...album name',45)})
    desktop.width=450
    def resize(frame,width):
        desktop.verify(frame); desktop.actions.append(('resize',width))
        desktop.width=width; desktop.errors.clear()
    desktop.resize=resize
    assert Navigator(TreeModel(make_path(catalog,[1,80])),desktop).locate()[1].raw==80
    assert desktop.actions[0][0]=='scroll'
    assert desktop.actions[-1][0]=='resize'


def test_duplicate_at_top_of_view_can_use_following_direct_siblings():
    catalog=[(1,'Root',None),(2,'Target',1),(3,'Next',1),(4,'Later',1),
             (5,'Other',None),(6,'Target',5)]
    desktop=Desktop(catalog,(1,),offset=30)
    model=TreeModel(make_path(catalog,[1,2]))
    frame=desktop.observe()
    assert Navigator(model,desktop).locate()[1].raw==2
    assert not desktop.actions


def test_partial_wheel_movement_does_not_inflate_next_scroll_step(monkeypatch):
    import engine_dj_auto_sync.navigation as navigation
    catalog=[(1,'Root',None)]+[(i,f'Artist {i:03d}',1) for i in range(2,80)]
    desktop=Desktop(catalog,(1,))
    nav=Navigator(TreeModel(make_path(catalog,[1,79])),desktop)
    nav.notches=2; nav.pixels_per_notch=90
    monkeypatch.setattr(navigation,'displacement',lambda *_:-10)
    nav._step(desktop.observe(),1)
    assert nav.pixels_per_notch==90
    assert nav.notches<=5


def _expanded_sibling_tree():
    catalog=[(1,'Root',None)]
    for i,name in enumerate(('Alpha','Bravo','Charlie','Delta','Echo','Foxtrot'),2):
        catalog.append((i,name,1))
        catalog.extend((i*100+j,f'{name} album {j:02d}',i) for j in range(1,13))
    return catalog


@pytest.mark.parametrize('target,offset,direction',[(7,19*30,1),(2,46*30,-1)])
def test_direction_uses_visible_descendants_when_sibling_headings_are_unreadable(target,offset,direction):
    catalog=_expanded_sibling_tree()
    desktop=Desktop(catalog,expanded=range(1,8),offset=offset,
                    hidden=tuple(i for i in range(2,8) if i!=target))
    model=TreeModel(make_path(catalog,[1,target]))
    # Only album rows from at least two sibling branches are readable.
    frame=desktop.observe()
    assert not Navigator(model,desktop)._visible(frame)
    assert Navigator(model,desktop)._direction_hint(frame)==direction
    assert Navigator(model,desktop).locate()[1].raw==target
    assert all(a[1]==direction for a in desktop.actions if a[0]=='scroll')


def test_unscoped_duplicate_caption_does_not_override_direction_from_known_branches():
    catalog=_expanded_sibling_tree()+[(1000,'Other',None),(1001,'Foxtrot',1000)]
    model=TreeModel(make_path(catalog,[1,7]))
    rows=(Row('Alpha album 02',60,15,(90,15)),Row('Bravo album 02',60,45,(90,45)),
          Row('Foxtrot',30,75,(60,75)))
    frame=Frame(rows,(),(0,0,500,600))
    assert model.distance_hint(frame,*model.path)==0  # brake on possible target
    assert Navigator(model,None)._direction_hint(frame)==1


def test_known_down_direction_survives_repaint_with_no_recognizable_anchors():
    catalog=_expanded_sibling_tree()
    desktop=Desktop(catalog,expanded=range(1,8),offset=19*30,
                    hidden=(2,3,4,5,6))
    model=TreeModel(make_path(catalog,[1,7]))
    nav=Navigator(model,desktop)
    assert nav._direction_hint(desktop.observe())==1
    nav.anchor_direction=1
    # Simulate the first capture after a repaint, before OCR can recover.
    desktop.blank_pages={desktop.capture+1}
    assert nav.locate()[1].raw==7
    assert all(a[1]==1 for a in desktop.actions if a[0]=='scroll')


def test_nonmonotonic_projected_sibling_order_does_not_guess_direction():
    catalog=_expanded_sibling_tree()
    model=TreeModel(make_path(catalog,[1,7]))
    rows=tuple(Row(name,60,15+i*30,(90,15+i*30)) for i,name in enumerate(
        ('Charlie album 01','Alpha album 01','Bravo album 01')))
    frame=Frame(rows,(),(0,0,500,600))
    assert Navigator(model,None)._direction_hint(frame) is None


def test_forward_branch_search_survives_viewport_repaint_without_return_to_parent():
    catalog=[(1,'Root',None)]+[(i,f'Artist {i:03d}',1) for i in range(2,100)]
    desktop=Desktop(catalog,(1,))
    original=desktop.scroll
    def scroll(frame,direction,notches):
        original(frame,direction,notches)
        if len(desktop.actions)==1:
            # Layout changes while the child search is already underway.
            # The next localization has no readable rows or visible parent.
            desktop.width+=100
            desktop.blank_pages.update((desktop.capture+1,desktop.capture+2))
    desktop.scroll=scroll
    assert Navigator(TreeModel(make_path(catalog,[1,99])),desktop).locate()[1].raw==99
    assert all(a[1]==1 for a in desktop.actions if a[0]=='scroll')


def test_unknown_initial_direction_is_corrected_as_soon_as_sibling_evidence_returns():
    catalog=_expanded_sibling_tree()
    desktop=Desktop(catalog,expanded=range(1,8),offset=19*30,
                    hidden=(2,3,4,5,6),blank_pages=(1,))
    assert Navigator(TreeModel(make_path(catalog,[1,7])),desktop).locate()[1].raw==7
    scrolls=[a[1] for a in desktop.actions if a[0]=='scroll']
    assert scrolls[0]==-1 and scrolls[1:]==[1]*(len(scrolls)-1)


def test_initial_direction_redirect_does_not_count_as_completed_physical_pass():
    # Local alphabetical sibling evidence can be misleading in a manually
    # ordered tree. The first (unknown) viewport sends an exploratory wheel
    # step up, then the newly visible sibling names suggest going down.
    # The target is actually above the starting viewport. A short exploratory
    # step is not a completed pass; search the unvisited side after the end.
    catalog=[(1,'Root',None),(2,'Zulu',1)]+[(i,f'Artist {i:03d}',1) for i in range(3,90)]
    desktop=Desktop(catalog,(1,),offset=40*30,blank_pages=(1,))
    messages=[]
    nav=Navigator(TreeModel(make_path(catalog,[1,2])),desktop,messages.append)
    assert nav.locate()[1].raw==2
    scrolls=[a[1] for a in desktop.actions if a[0]=='scroll']
    assert scrolls[0]==-1 and scrolls[1]==1 and scrolls[-1]==-1
    assert sum(a!=b for a,b in zip(scrolls,scrolls[1:]))==2
    assert messages.count('Physical scroll endpoint confirmed.')==1
    assert 'Opposite endpoint has not been searched; continue from current viewport.' in messages


def test_missing_anchor_after_direction_redirect_ends_after_both_physical_endpoints():
    catalog=[(1,'Root',None),(2,'Zulu',1)]+[(i,f'Artist {i:03d}',1) for i in range(3,90)]
    desktop=Desktop(catalog,(1,),offset=40*30,blank_pages=(1,),hidden=(1,2))
    messages=[]
    nav=Navigator(TreeModel(make_path(catalog,[1,2])),desktop,messages.append)
    with pytest.raises(ValueError,match='No database path anchor localized'):
        nav.locate()
    assert messages.count('Physical scroll endpoint confirmed.')==2
    scrolls=[a[1] for a in desktop.actions if a[0]=='scroll']
    assert sum(a!=b for a,b in zip(scrolls,scrolls[1:]))==2

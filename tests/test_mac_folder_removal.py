"""Exercise native group command sequencing without a real desktop."""
from contextlib import nullcontext
import logging
from types import SimpleNamespace
import pytest
from engine_dj_auto_sync.macos import folder_removal as ui


def label(text,point):
    return dict(text=text,point=point,confidence=1)


@pytest.mark.parametrize('kind,count', [('tracks',26),('playlist',0)])
@pytest.mark.parametrize('changed',[False,True])
def test_native_delivery_validates_before_exact_command(monkeypatch,kind,count,changed):
    events=[]
    screen=SimpleNamespace(x=0,y=30,width=1920,height=960,pid=1,bounds=(1,0,30,1920,960),verify=lambda view:None,read=lambda _:None)
    batch=SimpleNamespace(log=logging.getLogger('native-folder-test'))
    def validate(*args,**kwargs):
        events.append('validate')
        if changed and kwargs.get('scan',True): raise ValueError('Membership changed')
    monkeypatch.setattr(ui,'batch_lock',lambda _:nullcontext())
    monkeypatch.setattr(ui,'validate_action',validate)
    monkeypatch.setattr(ui.ui,'Screen',lambda:screen)
    sidebar_rows = iter([(120,435), (121,438)])
    monkeypatch.setattr(ui,'expand_to',lambda *args, **kwargs:(dict(point=next(sidebar_rows)),'sidebar'))
    monkeypatch.setattr(ui.ui,'click',lambda pid,point,**kw:events.append(point))
    monkeypatch.setattr(ui,'verify_footer',lambda *args:'footer')
    monkeypatch.setattr(ui,'table_rows',lambda *args:((300,250),[(320,280),(320,310)],'table'))
    monkeypatch.setattr(ui,'select_all',lambda *args:events.append('select_all'))
    monkeypatch.setattr(ui,'verify_selected',lambda *args:events.append('selection'))
    monkeypatch.setattr(ui.time,'sleep',lambda _:None)
    menu=([label('Remove from Playlist',(600,300)),label('Remove from Collection',(600,325))] if kind=='tracks' else [label('Rename',(600,300)),label('Remove',(600,325)),label('Export',(600,350))])
    def open_popup(screen, point, view, *, sidebar=False):
        assert sidebar == (kind == 'playlist')
        if sidebar:
            assert point == (121,438)
        return menu, 'popup'
    monkeypatch.setattr(ui,'open_popup',open_popup)
    result=ui.deliver(batch,{},dict(kind=kind,count=count,navigation=[dict(name='Album')]))
    if changed:
        assert result.startswith('deferred') and (600,325) not in events
    else:
        assert result=='submitted' and events[-2:]==['validate',(600,325)]
        assert events.count((600,325))==1
        assert events.count('select_all')==(kind=='tracks')


def test_footer_requires_exact_count():
    screen=SimpleNamespace(x=0,y=30,width=1920,height=960,read=lambda _:([label('Album (1,200 Tracks)',(800,970))],'footer'),verify=lambda _:None)
    assert ui.verify_footer(screen,'Album',1200)=='footer'
    with pytest.raises(ValueError): ui.verify_footer(screen,'Album',1199)
    with pytest.raises(ValueError): ui.verify_footer(screen,'Other',1200)


def test_clipped_sidebar_candidate_needs_full_footer_before_removal(monkeypatch):
    name = 'Bibi & Tina - Voll Verhext'
    navigation = [
        dict(name='AutoSync Test', unique=True, children=['House', name]),
        dict(name=name, unique=True, children=[]),
    ]
    sidebar = [
        dict(label('• Collection', (95, 366)), width=84/265),
        dict(label('• AutoSync Test', (121, 435)), width=112/265),
        dict(label('House', (122, 468)), width=42/265),
        dict(label('Bibi & Tin...II Verhext', (161, 571)), width=120/265),
    ]
    frames = iter([(sidebar, 'sidebar'), ([label('Other (26 Tracks)', (800, 970))], 'footer'),
                   (sidebar, 'sidebar2'), ([label('House (26 Tracks)', (800, 970))], 'footer2'),
                   (sidebar, 'sidebar3')] + [(sidebar, 'end of tree')]*5)
    screen = SimpleNamespace(x=0, y=30, width=1920, height=960, pid=1,
                             read=lambda _: next(frames), verify=lambda _: None)
    clicks = []
    monkeypatch.setattr(ui, 'batch_lock', lambda _: nullcontext())
    monkeypatch.setattr(ui, 'validate_action', lambda *args, **kwargs: None)
    monkeypatch.setattr(ui.ui, 'Screen', lambda: screen)
    monkeypatch.setattr(ui.ui, 'click', lambda pid, point, **kwargs: clicks.append(point))
    monkeypatch.setattr(ui.ui, 'scroll_sidebar', lambda *_: None)
    monkeypatch.setattr(ui.time, 'sleep', lambda _: None)
    batch = SimpleNamespace(log=logging.getLogger('native-folder-test'))
    result = ui.deliver(batch, {}, dict(kind='tracks', count=26, navigation=navigation))
    assert result.startswith(f'deferred: Playlist not visible in expanded branch: {name}')
    assert clicks == [(161, 571), (122, 468)]


def test_collection_command_not_playlist_command():
    assert ui.track_command([label('Remove from Playlist',(600,300)),label('Remove from Collection',(600,325))])==(600,325)
    with pytest.raises(ValueError): ui.track_command([label('Remove from Playlist',(600,300))])


@pytest.mark.parametrize('kind,count', [('tracks',14), ('playlist',0)])
def test_misread_normalized_title_reaches_group_command(monkeypatch, kind, count):
    name = 'Example, A Long Playlist Name)'
    navigation = [dict(name='Mirror', unique=True, children=['House', name]),
                  dict(name=name, unique=True, children=[])]
    sidebar = [dict(label('Collection',(95,366)),width=84/265),
               dict(label('Mirror',(121,435)),width=82/265),
               dict(label('House',(122,468)),width=42/265),
               dict(label('Examp1e ... Narne)',(161,571)),width=120/265, confidence=.6)]
    selected = None
    events = []
    def click(pid, point, **kw):
        nonlocal selected
        events.append(point)
        if point == (161,571):
            selected = name
        elif point == (122,468):
            selected = 'House'
    def read(region):
        if region == (0,300,265,580):
            return sidebar, 'sidebar'
        return [label(f'{selected} ({count} Tracks)',(800,970))], 'footer'
    screen = SimpleNamespace(x=0,y=30,width=1920,height=960,pid=1,
                             read=read,verify=lambda _:None)
    batch = SimpleNamespace(log=logging.getLogger('native-folder-test'))
    monkeypatch.setattr(ui,'batch_lock',lambda _:nullcontext())
    monkeypatch.setattr(ui,'validate_action',lambda *args,**kw:events.append('validate'))
    monkeypatch.setattr(ui.ui,'Screen',lambda:screen)
    monkeypatch.setattr(ui.ui,'click',click)
    monkeypatch.setattr(ui,'table_rows',lambda *args:((300,250),[(320,280),(320,310)],'table'))
    monkeypatch.setattr(ui,'select_all',lambda *args:events.append('select_all'))
    monkeypatch.setattr(ui,'verify_selected',lambda *args:None)
    monkeypatch.setattr(ui.time,'sleep',lambda _:None)
    menu = ([label('Remove from Playlist',(600,300)),label('Remove from Collection',(600,325))]
            if kind=='tracks' else [label('Rename',(600,300)),label('Remove',(600,325)),label('Export',(600,350))])
    monkeypatch.setattr(ui,'open_popup',lambda *args,**kw:(menu,'popup'))
    assert ui.deliver(batch,{},dict(kind=kind,count=count,navigation=navigation)) == 'submitted'
    assert events[-2:] == ['validate',(600,325)]
    assert events.count((600,325)) == 1
    assert events.count('select_all') == (kind=='tracks')

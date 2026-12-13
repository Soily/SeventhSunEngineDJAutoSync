from types import SimpleNamespace
import pytest
from engine_dj_auto_sync.macos import backend, vision


def test_mac_desktop_checks(monkeypatch):
    for name in ('SSH_CONNECTION', 'SSH_TTY'):
        monkeypatch.delenv(name, raising=False)
    api = SimpleNamespace(AXIsProcessTrusted=lambda: True, CGPreflightScreenCaptureAccess=lambda: True,
                          CGEventSourceSecondsSinceLastEventType=lambda *_: 2)
    monkeypatch.setattr(backend, '_desktop', lambda: api)
    assert backend.desktop_block_reason(1) is None
    assert 'Recent' in backend.desktop_block_reason(5)
    api.AXIsProcessTrusted = lambda: False
    assert 'Accessibility' in backend.desktop_block_reason(1)
    monkeypatch.setenv('SSH_TTY', 'remote')
    assert 'Terminal' in backend.desktop_block_reason(1)


def test_mac_worker_rechecks_sidebar(monkeypatch):
    monkeypatch.setattr(vision, 'window', lambda: (42, 0, 30, 1920, 960))
    monkeypatch.setattr(vision, 'capture', lambda *_: 'new')
    region = (0, 300, 265, 580)
    vision.check_target(42, region, 'new')
    for pid, digest in [(41, 'new'), (42, 'old')]:
        with pytest.raises(ValueError):
            vision.check_target(pid, region, digest)


def test_mac_vision_capture(tmp_path, monkeypatch):
    from PySide6.QtGui import QImage
    def screenshot(cmd, **kwargs):
        image = QImage(265, 580, QImage.Format.Format_RGB32)
        image.fill(0xff123456)
        assert image.save(str(cmd[-1]))
    monkeypatch.setattr(vision.subprocess, 'run', screenshot)
    region = (0, 300, 265, 580)
    assert vision.capture(region, tmp_path/'a.png') == vision.capture(region, tmp_path/'b.png')
    rows = [dict(text='• Collection', y=.11),
            dict(text='• AutoSync Test', x=.45, y=.233, confidence=1)]
    assert vision.locate(rows, 'AutoSync Test', region) == (119, 435)
    with pytest.raises(ValueError):
        vision.locate(rows + [rows[-1]], 'AutoSync Test', region)


def test_mac_menu_probe_never_clicks_command(monkeypatch):
    from engine_dj_auto_sync.macos import removal

    def entry(text, x, y):
        return dict(text=text, point=(x, y), confidence=1)

    title = 'Perc2 04.aif'
    track = entry(title, 620, 355)
    column = [entry('Title', 590, 285), entry('Artist', 800, 285), entry('Length',1070,285), track]
    command = entry('Remove from Collection', 1140, 503)
    clicks = []
    monkeypatch.setattr(removal.time, 'sleep', lambda *_: None)
    monkeypatch.setattr(removal, 'click', lambda pid, pos, right=False: clicks.append((pos,right)))

    def screen(menu):
        views = iter([([entry('• Collection', 99,365)],1),(column,2),(column,3),([],4),(menu,5)])
        return SimpleNamespace(x=0,y=30,width=1920,height=960,pid=42,
                               read=lambda _: next(views), verify=lambda _: None)
    assert removal.open_menu(screen([command]), title, probe=True) == ((1140,503),5)
    assert clicks == [((99,365),False),((1070,355),False),((1070,355),True)]
    for menu in ([command,command], [entry('Remove from Playlist',1140,503)],
                 [entry('Delete from Disk',1140,503)], [dict(command,confidence=.5)]):
        with pytest.raises(ValueError):
            removal.open_menu(screen(menu),title)
    assert not any(pos == command['point'] for pos, _ in clicks)


def test_mac_playlist_menu_requires_footer_and_exact_command(monkeypatch):
    from engine_dj_auto_sync.macos import removal

    def entry(text, x, y):
        return dict(text=text, point=(x, y), confidence=1)

    sidebar = [entry('Collection', 99,365), entry('Techno',120,535)]
    title = 'Perc2 02.aif'
    column = [entry('Title', 590,285), entry('Artist',800,285), entry('Length',1070,285), entry(title,620,355)]
    command = entry('Remove from Playlist',1140,503)
    collection = entry('Remove from Collection',1140,530)
    monkeypatch.setattr(removal.time, 'sleep', lambda *_: None)
    monkeypatch.setattr(removal, 'click', lambda *args, **kwargs: None)

    def run(name, menu):
        footer = [entry(name + ' (1 Track - 0s)',960,970)]
        views = iter([(sidebar,1),(footer,2),(column,3),(column,4),([],5),(menu,6)])
        screen = SimpleNamespace(x=0,y=30,width=1920,height=960,pid=42,
                                 read=lambda _: next(views), verify=lambda _: None)
        return removal.open_menu(screen,title,playlist='Techno')

    assert run('Techno',[command,collection]) == ((1140,503),6)
    for name, menu in [('House',[command]), ('Techno',[collection]), ('Techno',[command,command])]:
        with pytest.raises(ValueError):
            run(name,menu)


def test_cleanup_duplicate_titles_with_default_columns(monkeypatch):
    from engine_dj_auto_sync.macos import removal

    def entry(text, x, y):
        return dict(text=text, point=(x, y), confidence=1)

    title = 'Perc2 02.aif'
    calls = []
    monkeypatch.setattr(removal.time, 'sleep', lambda *_: None)
    monkeypatch.setattr(removal, 'click', lambda pid, pos, right=False: calls.append((pos,right)))

    def run(second):
        column = [entry('Title', 540,285), entry('Artist',795,285), entry('Length',1070,285),
                  entry(title,590,355), second, entry('Perc2 02_Furz.aif',615,425)]
        views = iter([([entry('Collection',99,365)],1),
                      ([entry('Collection (7 Tracks - 22m36s)',960,970)],2),
                      (column,3),(column,4),([],5),([entry('Remove from Collection',1140,450)],6)])
        screen = SimpleNamespace(x=0,y=30,width=1920,height=960,pid=42,
                                 read=lambda _: next(views), verify=lambda _: None)
        return removal.open_menu(screen, title, cleanup_count=2)

    for second in [entry('Perc2 ...',590,390), entry(title,590,356),
                   dict(entry(title,590,390),confidence=.5)]:
        with pytest.raises(ValueError):
            run(second)
    assert all(pos == (99,365) for pos, _ in calls)
    assert run(entry(title,590,390)) == ((1140,450),6)
    assert calls[-1] == ((1070,355),True)


@pytest.mark.parametrize('inks', [('red','white'), ('white','red'), ('red','red'),
                                 ('white','unknown'), ('white','white')])
def test_same_title_move_selects_only_missing_row(monkeypatch, inks):
    from engine_dj_auto_sync.macos import removal
    title = 'Perc2 02_Furz.aif'
    def row(text, x, y):
        return dict(text=text, point=(x,y), confidence=1)
    columns = [row('Title',540,285), row('Artist',795,285), row('Length',1070,285)]
    columns.extend(dict(row(title,590,y),ink=ink) for y,ink in zip((456,490),inks))
    views = iter([([row('Collection',99,365)],1),
                  ([row('Collection (6 Tracks - 22m36s)',960,970)],2),
                  (columns,3),(columns,4),([],5),([row('Remove from Collection',1140,545),row('Remove stems from Collection',1156,571),row('Relocate Missing File',1136,597)],6)])
    screen = SimpleNamespace(x=0,y=30,width=1920,height=960,pid=42,
                             read=lambda _, **kw: next(views), verify=lambda _: None)
    calls = []
    monkeypatch.setattr(removal.time, 'sleep', lambda *_: None)
    monkeypatch.setattr(removal, 'click', lambda pid,pos,right=False: calls.append((pos,right)))
    if sorted(inks) == ['red','white']:
        removal.open_menu(screen,title,cleanup_count=1,live=True)
        assert calls[-1] == ((1070,(456,490)[inks.index('red')]),True)
    else:
        with pytest.raises(ValueError):
            removal.open_menu(screen,title,cleanup_count=1,live=True)
        assert calls == [((99,365),False)]


def test_title_colour_original_pixels():
    from PySide6.QtGui import QImage, QColor
    from engine_dj_auto_sync.macos.removal import title_colour
    image = QImage(680,680,QImage.Format.Format_RGB32)
    row = dict(x=.5,y=.5,width=.14,height=.02)
    for colour, expected in [('#ea4141','red'),('#eeeeee','white'),('#272727','unknown')]:
        image.fill(QColor(colour))
        assert title_colour(image,row) == expected
    assert title_colour(image,dict(x=.5,y=.5)) == 'unknown'


def test_mac_live_title_tolerates_fringe_only_on_protected_row():
    from PySide6.QtGui import QImage, QColor
    from engine_dj_auto_sync.macos.removal import title_colour
    image = QImage(680,682,QImage.Format.Format_RGB32)
    image.fill(QColor('#171717'))
    row = dict(x=.47886297368946196,y=.35465116277940845,
               width=.153061227237477,height=.02325581385592912)
    for x in range(300,350):
        image.setPixelColor(x,242,QColor('#909090'))
    image.setPixelColor(302,241,QColor('#e44242'))
    assert title_colour(image,row) == 'white'
    assert row['pixels']['red'] == 1 and row['pixels']['neutral'] == 50
    for x in range(300,350):
        image.setPixelColor(x,241,QColor('#e44242'))
    assert title_colour(image,row) == 'unknown'


@pytest.mark.parametrize('red,white,height,expected', [
    (165, 0, 0.0218023261, 'red'),
    (42, 63, 0.0232558139, 'white'),
    (63, 63, 0.0232558139, 'unknown'),
    (10, 30, 0.0232558139, 'unknown'),
    (165, 1, 0.0218023261, 'unknown'),
])
def test_mac_same_name_pixel_counts(red, white, height, expected):
    from PySide6.QtGui import QImage, QColor
    from engine_dj_auto_sync.macos.removal import title_colour
    image = QImage(680,682,QImage.Format.Format_RGB32)
    image.fill(QColor('#171717'))
    row = dict(x=.4788629737,y=.3546511628,width=.1530612272,height=height)
    for i in range(red + white):
        image.setPixelColor(300+i%50, 240+i//50, QColor('#e44242' if i < red else '#eeeeee'))
    assert title_colour(image,row) == expected
    assert row['pixels']['red'] == red and row['pixels']['white'] == white


def test_mac_no_track_click_without_duration_header(monkeypatch):
    from engine_dj_auto_sync.macos import removal
    def entry(text,x,y):
        return dict(text=text,point=(x,y),confidence=1)
    views = iter([([entry('Collection',99,365)],1),
                  ([entry('Title',540,285),entry('Artist',795,285),entry('Song',590,355)],2)])
    screen = SimpleNamespace(x=0,y=30,width=1920,height=960,pid=42,
                             read=lambda _: next(views), verify=lambda _: None)
    calls = []
    monkeypatch.setattr(removal.time,'sleep',lambda *_: None)
    monkeypatch.setattr(removal,'click',lambda pid,pos,right=False: calls.append(pos))
    with pytest.raises(ValueError,match='Length'):
        removal.open_menu(screen,'Song')
    assert calls == [(99,365)]

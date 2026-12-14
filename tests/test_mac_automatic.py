import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.macos import backend, vision


def test_mac_desktop_checks(monkeypatch):
    for name in ('SSH_CONNECTION', 'SSH_TTY'):
        monkeypatch.delenv(name, raising=False)
    api = SimpleNamespace(AXIsProcessTrusted=lambda: True, CGPreflightScreenCaptureAccess=lambda: True,
                          CGPreflightListenEventAccess=lambda: True)
    monkeypatch.setattr(backend, '_desktop', lambda: api)
    monkeypatch.setattr(backend, 'activity_idle_seconds', lambda: 2)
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


def test_automation_denial_defers_import_instead_of_stopping_worker(tmp_path, monkeypatch):
    request = tmp_path / 'request.json'
    request.write_text(json.dumps({'playlist': 'Test', 'navigation': [{'unique': True}]}),
                       encoding='utf-8')
    monkeypatch.setattr(backend, 'target', lambda *_, **kwargs: vision.window())
    response = SimpleNamespace(returncode=1, stderr='Not authorized to send Apple events. (-1743)', stdout='')
    monkeypatch.setattr(vision.subprocess, 'run', lambda *args, **kwargs: response)
    drop = Mock()
    monkeypatch.setattr(backend, 'drop', drop)
    batch = backend.MacHierarchyBatch(AppConfig(), tmp_path / 'inventory.db', tmp_path, Mock(), Mock())
    assert batch.deliver(request) == 10
    assert 'Allow AutoSync to control System Events' in batch.detail
    drop.assert_not_called()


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
    column = [entry('Title', 590, 285), entry('Artist', 800, 285), track]
    command = entry('Remove from Collection', 1140, 503)
    clicks = []
    monkeypatch.setattr(removal.time, 'sleep', lambda *_: None)
    monkeypatch.setattr(removal, 'click', lambda pid, pos, right=False: clicks.append((pos,right)))

    def screen(menu):
        views = iter([([entry('• Collection', 99,365)],1),(column,2),(column,3),([],4),(menu,5)])
        return SimpleNamespace(x=0,y=30,width=1920,height=960,pid=42,
                               read=lambda _: next(views), read_popup=lambda *_: next(views), verify_selection=lambda *_: None, verify=lambda _: None)
    assert removal.open_menu(screen([command]), title, probe=True) == ((1140,503),5)
    assert clicks == [((99,365),False),((620,355),True)]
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
    column = [entry('Title', 590,285), entry('Artist',800,285), entry(title,620,355)]
    command = entry('Remove from Playlist',1140,503)
    collection = entry('Remove from Collection',1140,530)
    monkeypatch.setattr(removal.time, 'sleep', lambda *_: None)
    monkeypatch.setattr(removal, 'click', lambda *args, **kwargs: None)

    def run(name, menu, direct=False):
        footer = [entry(name + ' (1 Track - 0s)',960,970)]
        views = iter([(sidebar,1),(footer,2),(column,3),(column,4),([],5),(menu,6)])
        screen = SimpleNamespace(x=0,y=30,width=1920,height=960,pid=42,
                                 read=lambda _: next(views), read_popup=lambda *_: next(views), verify_selection=lambda *_: None, verify=lambda _: None)
        return removal.open_menu(screen,title,playlist='Techno',direct=direct)

    popup = [entry('Remove from Playlist',677,393), entry('Remove from Collection',685,419),
             entry('Remove stems from Collection',703,445), entry('Relocate Missing File',680,471)]
    assert run('Techno', popup, True) == ((685,419),6)
    for invalid in [popup[1:], popup[:-1], popup + [entry('Show in Finder',688,497)],
                    popup[:1]+popup[2:]]:
        with pytest.raises(ValueError):
            run('Techno', invalid, True)
    assert run('Techno', popup) == ((685,419),6)
    for name, menu in [('House',popup), ('Techno',[command]), ('Techno',[command,collection]), ('Techno',[command,command])]:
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
        column = [entry('Title', 540,285), entry('Artist',795,285),
                  entry(title,590,355), second, entry('Perc2 02_Furz.aif',615,425)]
        views = iter([([entry('Collection',99,365)],1),
                      ([entry('Collection (7 Tracks - 22m36s)',960,970)],2),
                      (column,3),(column,4),([],5),([entry('Remove from Collection',1140,450)],6)])
        screen = SimpleNamespace(x=0,y=30,width=1920,height=960,pid=42,
                                 read=lambda _: next(views), read_popup=lambda *_: next(views), verify_selection=lambda *_: None, verify=lambda _: None)
        return removal.open_menu(screen, title, cleanup_count=2)

    for second in [entry('Perc2 ...',590,390), entry(title,590,356),
                   dict(entry(title,590,390),confidence=.5)]:
        with pytest.raises(ValueError):
            run(second)
    assert all(pos == (99,365) for pos, _ in calls)
    assert run(entry(title,590,390)) == ((1140,450),6)
    assert calls[-1] == ((590,355),True)


@pytest.mark.parametrize('first', ['missing','live','ambiguous','stems','both','weak','shifted','duplicate'])
def test_same_title_collection_menu(monkeypatch, first):
    from engine_dj_auto_sync.macos import removal
    title = 'Perc2 02_Furz.aif'
    def row(text, x, y):
        return dict(text=text, point=(x,y), confidence=1)
    columns = [row('Title',552,285), row('Artist',795,285),
               row(title,591,458), row(title,591,492)]
    missing = [row('Create stems',640,470), row('Remove from Collection',661,496),
               row('Remove stems from Collection',679,522),
               row('Relocate Missing File',654,548), row('Auto Relocate All',645,574)]
    live = missing[:3] + [row('Show in Finder',644,548)]
    options = dict(missing=missing, live=live, ambiguous=missing[:3], stems=missing[2:],
                   both=missing+live[-1:], weak=[dict(missing[1],confidence=.5)]+missing[2:],
                   shifted=missing[:3]+[row('Relocate Missing File',654,700)],
                   duplicate=missing+missing[1:2])
    views = iter([([row('Collection',99,365)],1),
                  ([row('Collection (6 Tracks - 22m36s)',960,970)],2),
                  (columns,3),(columns,4),([],5),(options[first],6),
                  (columns,7),([],8),([dict(r,point=(r['point'][0],r['point'][1]+34))
                                        for r in missing],9)])
    closed, calls = [], []
    screen = SimpleNamespace(x=0,y=30,width=1920,height=960,pid=42,
                             read=lambda _: next(views), read_popup=lambda *_: next(views),
                             close_menu=closed.append, verify_selection=lambda *_: None,
                             verify=lambda _: None)
    monkeypatch.setattr(removal.time, 'sleep', lambda *_: None)
    monkeypatch.setattr(removal, 'click', lambda pid,pos,right=False: calls.append((pos,right)))
    if first in ('missing','live'):
        result = removal.open_menu(screen,title,cleanup_count=1,live=True)
        assert result == (((661,530),9) if first=='live' else ((661,496),6))
        assert closed == ([6] if first=='live' else [])
    else:
        with pytest.raises(ValueError):
            removal.open_menu(screen,title,cleanup_count=1,live=True)
    assert all(right for _,right in calls[1:])


@pytest.mark.parametrize('scale',[1,2])
def test_isolate_popup_from_surrounding_title(scale):
    from PySide6.QtGui import QImage, QColor, QPainter
    from engine_dj_auto_sync.macos.removal import popup_bounds
    image = QImage(330*scale,260*scale,QImage.Format.Format_RGB32)
    image.fill(QColor('#151515'))
    region = (591,458,330,260)
    assert popup_bounds(image,region) == region
    painter = QPainter(image)
    painter.scale(scale,scale)
    painter.fillRect(0,0,176,130,QColor('#444444'))
    painter.end()
    assert popup_bounds(image,region) == (591,458,176,130)


@pytest.mark.parametrize('colour', ['#3d4a7c', '#282f49'])
def test_single_visible_selection(colour):
    from engine_dj_auto_sync.macos.removal import check_selection
    from PySide6.QtGui import QColor, QImage
    image = QImage(5,200,QImage.Format.Format_RGB32)
    image.fill(QColor('#151515'))
    with pytest.raises(ValueError):
        check_selection(image,200,100)
    for y in range(84,116):
        for x in range(5):
            image.setPixelColor(x,y,QColor(colour))
    check_selection(image,200,100)
    with pytest.raises(ValueError):
        check_selection(image,200,134)
    for y in range(118,150):
        for x in range(5):
            image.setPixelColor(x,y,QColor(colour))
    with pytest.raises(ValueError):
        check_selection(image,200,100)


@pytest.mark.parametrize('scale', [1, 2])
def test_popup_ocr_waits_for_panel_and_uses_same_frame(monkeypatch, scale):
    from PySide6.QtGui import QImage, QColor, QPainter
    from engine_dj_auto_sync.macos import removal
    region = (575, 490, 330, 260)
    frames = iter(['before', 'title', 'title', 'moving', 'menu', 'menu'])
    def capture(area, path):
        assert area == region
        frame = next(frames)
        image = QImage(330*scale, 260*scale, QImage.Format.Format_RGB32)
        image.fill(QColor('#151515'))
        painter = QPainter(image)
        painter.scale(scale, scale)
        if frame in ('menu', 'moving'):
            painter.fillRect(0, 0, 176, 130, QColor('#444444'))
        elif frame == 'title':
            painter.fillRect(0, 0, 330, 16, QColor('#414c78'))
        painter.end()
        assert image.save(str(path))
        return frame
    def recognize(path, bounds):
        assert bounds == (575, 490, 176, 130)
        assert QImage(str(path)).width() == 176*scale
        return ['Remove from Collection']
    screen = removal.Screen.__new__(removal.Screen)
    monkeypatch.setattr(removal, 'capture', capture)
    monkeypatch.setattr(removal.time, 'sleep', lambda _: None)
    monkeypatch.setattr(screen, 'recognize', recognize)
    assert screen.read_popup(region, (region, 'before')) == (['Remove from Collection'], (region, 'menu'))
    frames = iter(['title']*10)
    with pytest.raises(ValueError, match='No stable'):
        screen.read_popup(region, (region, 'before'))

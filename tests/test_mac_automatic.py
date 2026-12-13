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
    column = [entry('Title', 590, 285), entry('Artist', 800, 285), track]
    command = entry('Remove from Collection', 728, 503)
    clicks = []
    monkeypatch.setattr(removal.time, 'sleep', lambda *_: None)
    monkeypatch.setattr(removal, 'click', lambda pid, pos, right=False: clicks.append((pos,right)))

    def screen(menu):
        views = iter([([entry('• Collection', 99,365)],1),(column,2),(column,3),([],4),(menu,5)])
        return SimpleNamespace(x=0,y=30,width=1920,height=960,pid=42,
                               read=lambda _: next(views), verify=lambda _: None)
    assert removal.open_menu(screen([command]), title, probe=True) == ((728,503),5)
    assert clicks == [((99,365),False),((620,355),False),((620,355),True)]
    for menu in ([command,command], [entry('Remove from Playlist',728,503)],
                 [entry('Delete from Disk',728,503)], [dict(command,confidence=.5)]):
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
    command = entry('Remove from Playlist',728,503)
    collection = entry('Remove from Collection',728,530)
    monkeypatch.setattr(removal.time, 'sleep', lambda *_: None)
    monkeypatch.setattr(removal, 'click', lambda *args, **kwargs: None)

    def run(name, menu):
        footer = [entry(name + ' (1 Track - 0s)',960,970)]
        views = iter([(sidebar,1),(footer,2),(column,3),(column,4),([],5),(menu,6)])
        screen = SimpleNamespace(x=0,y=30,width=1920,height=960,pid=42,
                                 read=lambda _: next(views), verify=lambda _: None)
        return removal.open_menu(screen,title,playlist='Techno')

    assert run('Techno',[command,collection]) == ((728,503),6)
    for name, menu in [('House',[command]), ('Techno',[collection]), ('Techno',[command,command])]:
        with pytest.raises(ValueError):
            run(name,menu)


def test_cleanup_duplicate_titles_require_visible_full_path(monkeypatch):
    from engine_dj_auto_sync.macos import removal

    def entry(text, x, y):
        return dict(text=text, point=(x, y), confidence=1)

    path = '/Music/Techno/Perc2 02.aif'
    calls = []
    monkeypatch.setattr(removal.time, 'sleep', lambda *_: None)
    monkeypatch.setattr(removal, 'click', lambda pid, pos, right=False: calls.append((pos,right)))

    def run(label, displayed):
        column = [entry(label, 600,285), entry('Perc2 02.aif',350,355),
                  entry('Perc2 02.aif',350,390), entry(displayed,720,355),
                  entry('/Music/House/Perc2 02.aif',720,390)]
        views = iter([([entry('Collection',99,365)],1),
                      ([entry('Collection (7 Tracks - 22m36s)',960,970)],2),
                      (column,3),(column,4),([],5),([entry('Remove from Collection',790,450)],6)])
        screen = SimpleNamespace(x=0,y=30,width=1920,height=960,pid=42,
                                 read=lambda _: next(views), verify=lambda _: None)
        return removal.open_menu(screen, None, cleanup_path=path)

    for label, displayed in [('Title',path), ('Path','.../Perc2 02.aif'), ('Path',path.lower())]:
        with pytest.raises(ValueError):
            run(label,displayed)
    assert all(pos == (99,365) for pos, _ in calls)
    assert run('File Path',path) == ((790,450),6)
    assert calls[-1] == ((720,355),True)

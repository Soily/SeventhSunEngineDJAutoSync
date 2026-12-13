"""Regression: Vision returned '0 Remove from Collection' in a real missing-file menu."""
from types import SimpleNamespace
import pytest
from engine_dj_auto_sync.macos import removal


def row(text, x, y, confidence=1):
    return dict(text=text, point=(x, y), confidence=confidence)


def menu(caption):
    return [row('Create stems', 640, 470),
            row('Remove from Playlist', 670, 496),
            row(caption, 675, 522),
            row('Remove stems from Collection', 690, 548),
            row('Relocate Missing File', 660, 574),
            row('Auto Relocate All', 645, 600)]


def inspect(monkeypatch, popup, direct=False, before=()):
    actions = []
    screen = SimpleNamespace(x=0, y=30, width=1920, height=960, pid=42,
                             read=lambda _: (before, 1), read_popup=lambda *_: (popup, 2),
                             verify=lambda view: actions.append(('verify', view)),
                             verify_selection=lambda *args: actions.append(('selection', args)))
    monkeypatch.setattr(removal.time, 'sleep', lambda *_: None)
    monkeypatch.setattr(removal, 'click', lambda pid, pos, right=False: actions.append(('click', pos, right)))
    result = removal.inspect_row(screen, (590, 450), 0, (550, 285), removal.COMMAND,
                                 False, False, direct=direct)
    assert ('selection', ((550, 285), (590, 450))) in actions
    assert [a for a in actions if a[0] == 'click'] == [('click', (590, 450), True)]
    return result


@pytest.mark.parametrize('caption', ['Remove from Collection', '0 Remove from Collection', 'O Remove from Collection'])
@pytest.mark.parametrize('direct', [True, False])
def test_isolated_menu_glyph(monkeypatch, caption, direct):
    assert inspect(monkeypatch, menu(caption), direct) == ((675, 522), 2)


@pytest.mark.parametrize('caption', ['Remove from Playlist', '0 Remove stems from Collection',
                                    '00 Remove from Collection', 'Not Remove from Collection',
                                    '0 Remove from Collection and Drive'])
def test_no_fuzzy_command(monkeypatch, caption):
    with pytest.raises(ValueError):
        inspect(monkeypatch, menu(caption))


@pytest.mark.parametrize('problem', ['duplicate', 'weak', 'missing', 'shifted', 'live', 'already_open'])
def test_repaired_caption_requires_unambiguous_missing_menu(monkeypatch, problem):
    popup = menu('0 Remove from Collection')
    before = []
    if problem == 'duplicate':
        popup.append(row('Remove from Collection', 675, 625))
    elif problem == 'weak':
        popup[2]['confidence'] = .5
    elif problem == 'missing':
        popup.pop(4)
    elif problem == 'shifted':
        popup[4]['point'] = (660, 700)
    elif problem == 'live':
        popup.append(row('Show in Finder', 675, 625))
    else:
        before = popup
    with pytest.raises(ValueError):
        inspect(monkeypatch, popup, before=before)


def test_track_captions_remain_exact():
    with pytest.raises(ValueError):
        removal.exact([row('0 Track.aif', 100, 100)], 'Track.aif')

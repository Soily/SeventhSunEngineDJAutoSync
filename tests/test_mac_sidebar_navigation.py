"""Collapsed sidebar branches must not prevent verified imports or removals."""
from types import SimpleNamespace
import pytest
from engine_dj_auto_sync.macos import vision, removal

REGION = (0, 300, 265, 580)


def row(name, left, y, width=80, **kwargs):
    return dict(text=name, point=(left + width / 2, y), width=width / REGION[2],
                confidence=1, **kwargs)


def node(name, children=(), unique=True):
    return dict(name=name, unique=unique, space_unique=unique, children=list(children))


COLLECTION = row('Collection', 64, 315, 55)
STEMS = row('Stems', 77, 345, 30)
ROOT = row('Mirror', 80, 373, 72)
HOUSE = row('House', 89, 402, 36)
TECHNO = row('Techno', 89, 430, 42)
SUB = row('Subfolder', 102, 458, 60)
NAV = [node('Mirror', ('House', 'Techno')), node('Techno', ('Subfolder',))]


def run(monkeypatch, frames, nav=NAV, verify=None, **options):
    monkeypatch.setattr(vision.time, 'sleep', lambda *_: None)
    frames = iter(enumerate(frames, 1))
    calls = []
    def read(_):
        i, rows = next(frames)
        return rows, i
    result = vision.expand_to(read, verify or (lambda _: None), calls.append, REGION, nav, **options)
    return result, calls


def test_collapsed_root_is_revealed(monkeypatch):
    assert run(monkeypatch, [[COLLECTION, STEMS, ROOT], [COLLECTION, STEMS, ROOT, HOUSE, TECHNO]]) == ((TECHNO, 2), [(68, 373)])


def test_already_visible_does_not_toggle(monkeypatch):
    assert run(monkeypatch, [[COLLECTION, STEMS, ROOT, HOUSE, TECHNO]]) == ((TECHNO, 1), [])


ALBUM = 'Bibi & Tina - Voll Verhext'
CLIPPED = row('Bibi & Tin...II Verhext', 89, 458, 144)
ALBUM_NAV = [node('Mirror', ('House', 'Techno', ALBUM)), node(ALBUM)]


@pytest.mark.parametrize('caption', ['Bibi & Tin...II Verhext', 'Bibi & Tin…ll Verhext'])
def test_clipped_leaf_in_verified_branch(monkeypatch, caption):
    clipped = dict(CLIPPED, text=caption)
    frames = [[COLLECTION, STEMS, ROOT, HOUSE, TECHNO, clipped]]
    assert run(monkeypatch, frames, ALBUM_NAV, allow_truncated_leaf=True) == ((clipped, 1), [])
    with pytest.raises(ValueError, match='already open'):
        run(monkeypatch, frames, ALBUM_NAV)


@pytest.mark.parametrize('extra,nav,message', [
    ([row('Other branch', 80, 445), CLIPPED], ALBUM_NAV, 'already open'),
    ([CLIPPED, dict(CLIPPED, point=(161, 485))], ALBUM_NAV, 'Ambiguous clipped'),
    ([dict(CLIPPED, confidence=.89)], ALBUM_NAV, 'Ambiguous clipped'),
    ([CLIPPED], [node('Mirror', ('House', ALBUM, 'Bibi & Tina II - Voll Verhext')), node(ALBUM)],
     'Ambiguous clipped'),
])
def test_clipped_leaf_must_be_unambiguous_and_in_branch(monkeypatch, extra, nav, message):
    with pytest.raises(ValueError, match=message):
        run(monkeypatch, [[COLLECTION, STEMS, ROOT, HOUSE, TECHNO, *extra]], nav,
            allow_truncated_leaf=True)


def test_multiple_levels_and_collection_collapsed(monkeypatch):
    frames = [[COLLECTION], [COLLECTION, STEMS, ROOT], [COLLECTION, STEMS, ROOT, HOUSE, TECHNO],
              [COLLECTION, STEMS, ROOT, HOUSE, TECHNO, SUB]]
    result, calls = run(monkeypatch, frames, NAV + [node('Subfolder')])
    assert result == (SUB, 4)
    assert calls == [(52, 315), (68, 373), (77, 430)]


def test_ocr_disclosure_glyph_in_bbox(monkeypatch):
    glyph = row('› Mirror', 65, 373, 87)
    result, calls = run(monkeypatch, [[COLLECTION, STEMS, glyph], [COLLECTION, STEMS, ROOT, HOUSE, TECHNO]])
    assert result == (TECHNO, 2)
    assert calls == [(70, 373)]


@pytest.mark.parametrize('frames,match', [
    ([[COLLECTION, STEMS, ROOT, HOUSE]], 'already open'),
    ([[COLLECTION, STEMS, ROOT, TECHNO, TECHNO]], 'Ambiguous visible'),
    ([[COLLECTION, STEMS, ROOT], [COLLECTION, STEMS, ROOT]], 'not revealed'),
    ([[COLLECTION, STEMS, ROOT], [COLLECTION, STEMS, ROOT, row('Techno', 79, 430)]], 'Unexpected child'),
    ([[COLLECTION, STEMS, dict(ROOT, width=0)]], 'geometry'),
])
def test_incomplete_or_ambiguous_navigation_stops(monkeypatch, frames, match):
    with pytest.raises(ValueError, match=match):
        run(monkeypatch, frames)


def test_changed_frame_never_clicks(monkeypatch):
    def changed(_):
        raise ValueError('frame changed')
    with pytest.raises(ValueError, match='frame changed'):
        run(monkeypatch, [[COLLECTION, STEMS, ROOT]], verify=changed)


def test_removal_reveals_old_playlist_before_opening_menu(monkeypatch):
    def item(text, x, y):
        return dict(text=text, point=(x, y), confidence=1)
    title = 'Example.wav'
    footer = [item('Techno (1 Track - 0s)', 960, 970)]
    column = [item('Title', 590, 285), item('Artist', 800, 285), item(title, 620, 355)]
    menu = [item('Remove from Playlist', 677, 393), item('Remove from Collection', 685, 419),
            item('Remove stems from Collection', 703, 445), item('Relocate Missing File', 680, 471)]
    frames = iter([( [COLLECTION, STEMS, ROOT], 1), ([COLLECTION, STEMS, ROOT, HOUSE, TECHNO], 2),
                   (footer, 3), (column, 4), (column, 5), ([], 6), (menu, 7)])
    screen = SimpleNamespace(x=0, y=30, width=1920, height=960, pid=42,
                             read=lambda _: next(frames), read_popup=lambda *_: next(frames),
                             verify=lambda _: None, verify_selection=lambda *_: None)
    calls = []
    monkeypatch.setattr(removal.time, 'sleep', lambda *_: None)
    monkeypatch.setattr(removal, 'click', lambda pid, pos, right=False: calls.append((pos,right)))
    assert removal.open_menu(screen, title, playlist='Techno', navigation=NAV) == ((685,419),7)
    assert calls == [((68,373),False), (TECHNO['point'],False), ((620,355),True)]

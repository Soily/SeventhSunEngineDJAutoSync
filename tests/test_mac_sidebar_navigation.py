"""Collapsed sidebar branches must not prevent verified imports or removals."""
from types import SimpleNamespace
import pytest
from engine_dj_auto_sync.macos import vision, removal

REGION = (0, 300, 265, 580)


def row(name, left, y, width=80, **kwargs):
    return dict(dict(text=name, point=(left + width / 2, y), width=width / REGION[2],
                     confidence=1), **kwargs)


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


@pytest.mark.parametrize('caption', ['Bibi & Tin...II Verhext', 'Bibi & Tin…ll Verhext',
                                     'Bibi & Tln... Verhext', 'Bibi & Tin Voll Verhex'])
def test_clipped_leaf_in_verified_branch(monkeypatch, caption):
    clipped = dict(CLIPPED, text=caption, confidence=.7)
    frames = [[COLLECTION, STEMS, ROOT, HOUSE, TECHNO, clipped]]
    assert run(monkeypatch, frames*2, ALBUM_NAV, confirm_selection=lambda: True) == ((clipped, 2), [clipped['point']])
    with pytest.raises(ValueError, match='already open'):
        run(monkeypatch, frames, ALBUM_NAV)


@pytest.mark.parametrize('caption', ['Gladiator,...n Picture)', 'Gladiator, ... n Picture)',
                                     'Gladiator;…n Plcture)', 'Gladiator n Picture)'])
def test_normalized_long_title_with_arbitrary_ocr(monkeypatch, caption):
    name = 'Gladiator, Music From The Motion Picture)'
    nav = [node('Mirror', ('House', 'Techno', name)), node(name)]
    clipped = row(caption, 89, 458, 144, confidence=.6)
    frame = [COLLECTION, STEMS, ROOT, HOUSE, TECHNO, clipped]
    result, calls = run(monkeypatch, [frame, frame], nav, confirm_selection=lambda: True)
    assert result == (clipped, 2) and calls == [clipped['point']]


def test_similar_siblings_require_independent_confirmation(monkeypatch):
    first = row('Bibi & Tin…ll Verhext', 89, 458, 144)
    second = dict(first, point=(161, 485))
    nav = [node('Mirror', (ALBUM, 'Bibi & Tina II - Voll Verhext')), node(ALBUM)]
    frame = [COLLECTION, STEMS, ROOT, first, second]
    answers = iter([False, True])
    result, calls = run(monkeypatch, [frame]*3, nav, confirm_selection=lambda: next(answers))
    assert result == (second, 3) and calls == [first['point'], second['point']]


def test_wrong_branch_never_probed(monkeypatch):
    frame = [COLLECTION, STEMS, ROOT, HOUSE, TECHNO, row('Other branch', 80, 445), CLIPPED]
    confirmations = []
    with pytest.raises(ValueError, match='Cannot confirm active playlist'):
        run(monkeypatch, [frame]*3, ALBUM_NAV,
            confirm_selection=lambda: confirmations.append(True) and False)
    assert len(confirmations) == 2


def test_low_confidence_exact_candidate_uses_active_title(monkeypatch):
    candidate = dict(TECHNO, confidence=.4)
    frame = [COLLECTION, STEMS, ROOT, HOUSE, candidate]
    assert run(monkeypatch, [frame]*2, NAV, confirm_selection=lambda: True) == ((candidate, 2), [candidate['point']])


def test_navigation_recaptures_changed_frame(monkeypatch):
    seen = []
    def verify(view):
        seen.append(view)
        if view == 1:
            raise vision.SidebarFrameChanged('repaint')
    frame = [COLLECTION, STEMS, ROOT, HOUSE, TECHNO]
    assert run(monkeypatch, [frame, frame], verify=verify) == ((TECHNO, 2), [])
    assert seen == [1, 2]


def test_navigation_guard_stops_before_probe(monkeypatch):
    def guard():
        raise ValueError('external input')
    frame = [COLLECTION, STEMS, ROOT, HOUSE, TECHNO, CLIPPED]
    with pytest.raises(ValueError, match='external input'):
        run(monkeypatch, [frame], ALBUM_NAV, confirm_selection=lambda: True, guard=guard)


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



@pytest.mark.parametrize('rows_per_step', [1, 3])
def test_scroll_long_expanded_branch_without_restarting(monkeypatch, rows_per_step):
    monkeypatch.setattr(vision.time, 'sleep', lambda *_: None)
    names = [f'Artist {i:03d}' for i in range(256)]
    entries = [('Collection', 64), ('Mirror', 80)] + [(n, 98) for n in names]
    position = 0
    steps = []
    def read(_):
        rows = [row(name, left, 315 + 30*i)
                for i, (name,left) in enumerate(entries[position:position+17])]
        return rows, position
    def scroll(point, count):
        nonlocal position
        steps.append(count)
        position = max(0, min(len(entries)-17, position-rows_per_step*count))
    def click(point):
        pytest.fail(f'Already expanded branch must not toggle: {point}')
    target, _ = vision.expand_to(read, lambda _: None, click, REGION,
        [node('Mirror', names), node(names[250])], scroll=scroll)
    assert target['text'] == names[250]
    assert all(n < 0 for n in steps)
    assert any(abs(n)>1 for n in steps)
    assert len(steps)<35
    if rows_per_step == 1:
        assert any(abs(n)>4 for n in steps)


def test_scroll_rejects_outside_branch(monkeypatch):
    monkeypatch.setattr(vision.time, 'sleep', lambda *_: None)
    sibling = row('Sibling branch', 80, 460)
    target = row('Target', 98, 490)
    # First page only contains a known child, but scrolling reaches another
    # branch. The matching caption there must not authorize a delivery.
    frames = iter([([COLLECTION, ROOT, HOUSE, TECHNO],1),
                   ([dict(HOUSE,point=(HOUSE['point'][0],342)),
                     dict(TECHNO,point=(TECHNO['point'][0],370)),sibling,target],2)])
    with pytest.raises(ValueError, match='End of parent subtree'):
        vision.expand_to(lambda _:next(frames), lambda _:None, lambda _:None,
                         REGION, [node('Mirror', ('House','Techno','Target')),node('Target')],
                         scroll=lambda *_:None)

"""Verify visually abbreviated titles against the full selected DB scope."""
from contextlib import closing
import sqlite3
from types import SimpleNamespace

import pytest
from engine_dj_auto_sync.macos import removal
from engine_dj_auto_sync.core.path_mapper import PosixPathMapper


TITLE = 'Example Artist - Long Song Title - Extended Master 24Bit.wav'
PREFIX = 'Example Artist - Long Song Title'
OTHER = 'Example Artist - Different Song - Extended Master 24Bit.wav'


def captions(*titles):
    return tuple((('library', i), title) for i, title in enumerate(titles, 1))


def row(text, x=540, y=355, confidence=1, width=None):
    result = dict(text=text, point=(x, y), confidence=confidence)
    if width is not None:
        result['width'] = width / 680
    return result


@pytest.mark.parametrize('suffix', ['...', '…', ' …'])
def test_unique_abbreviation(suffix):
    clipped = row(PREFIX + suffix)
    assert removal.title_rows([clipped, row(OTHER)], TITLE, 1, captions(TITLE, OTHER)) == [clipped]


@pytest.mark.parametrize('text,scope,count', [
    (PREFIX + '...', captions(TITLE, PREFIX + ' - Different Mix.wav'), 1),
    (PREFIX + '...', captions(TITLE, PREFIX + '...'), 1),
    (PREFIX, captions(TITLE), 1),
    (PREFIX + '...', None, 1),
    (PREFIX + '...', captions(TITLE, TITLE), 1),
    (PREFIX + '...', captions(TITLE, TITLE), 2),
])
def test_ambiguous_or_incomplete_visible_rows_are_rejected(text, scope, count):
    with pytest.raises(ValueError):
        removal.title_rows([row(text)], TITLE, count, scope)


def test_same_title_group_and_confidence():
    first = row(PREFIX + '...', y=355)
    second = row(PREFIX + '…', y=390)
    scope = captions(TITLE, TITLE, OTHER)
    assert removal.title_rows([first, second], TITLE, 2, scope) == [first, second]
    with pytest.raises(ValueError):
        removal.title_rows([first, dict(second, confidence=.6)], TITLE, 2, scope)
    with pytest.raises(ValueError):
        removal.title_rows([first, second, row(TITLE, y=425)], TITLE, 2, scope)


def test_literal_ellipsis_title_must_not_collide():
    caption = PREFIX + '...'
    with pytest.raises(ValueError):
        removal.title_rows([row(caption)], caption, 1, captions(caption, TITLE))
    assert removal.title_rows([row(caption)], caption, 1, captions(caption))


def test_scope_reads_all_playlist_members_and_collection_captions(tmp_path):
    path = tmp_path / 'engine.db'
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript('''
            CREATE TABLE Information(uuid,schemaVersionMajor,schemaVersionMinor,schemaVersionPatch);
            INSERT INTO Information VALUES ('library',3,0,1);
            CREATE TABLE Track(id, title, filename, path);
        ''')
        db.executemany('INSERT INTO Track VALUES (?,?,?,?)', [
            (1, TITLE, 'old.wav', 'missing.wav'),
            (2, TITLE, 'new.wav', 'present.wav'),
            (3, '', OTHER, 'other.wav'),
            (4, PREFIX + ' - Foreign Mix.wav', '', None),
        ])
    h = SimpleNamespace(tree={10: ('House', 1), 11: ('Child', 10)},
                        children={10: {'child': [11]}, 11: {}},
                        primary=SimpleNamespace(memberships={10: {('library', 1)}, 11: {('library', 3)}}))
    batch = SimpleNamespace(cfg=SimpleNamespace(engine_databases=[str(path)], music_folders=[]),
                            mapper=PosixPathMapper(), hierarchy=lambda: h)
    assert removal.track_title_scope(batch, 10) == ((('library', 1), TITLE), (('library', 3), OTHER))
    assert removal.track_title_scope(batch) == captions(TITLE, TITLE, OTHER, PREFIX + ' - Foreign Mix.wav')
    h.primary.memberships[11].add(('library', 99))
    with pytest.raises(ValueError, match='Incomplete'):
        removal.track_title_scope(batch, 10)


@pytest.mark.parametrize('case', ['unique', 'collision', 'wrong_menu', 'changed_row', 'other_column', 'extension_space', 'extension_collision'])
def test_native_menu_with_clipped_playlist_title(monkeypatch, case):
    sidebar = [row('Collection', 99, 365), row('House', 120, 420)]
    footer = [row('House (1 Track - 0s)', 960, 970)]
    # Header and row bounding boxes model the default narrow Title column.
    headers = [row('Title', 480, 285, width=30), row('Artist', 655, 285, width=40)]
    target = row(PREFIX + '...', 545, 355, width=160)
    if case == 'other_column':
        target = row(PREFIX + '...', 605, 355, width=80)
    title = TITLE
    if case in ('extension_space', 'extension_collision'):
        title = 'Example Track.aif'
        target = row('Example Track aif', 545, 355, width=160)
    column = headers + [target]
    second = headers + [dict(target, point=(545, 385))] if case == 'changed_row' else column
    menu = [row('Remove from Playlist', 670, 393), row('Remove from Collection', 685, 419),
            row('Remove stems from Collection', 703, 445), row('Relocate Missing File', 680, 471)]
    if case == 'wrong_menu':
        menu[-1] = row('Show in Finder', 680, 471)
    views = iter([(sidebar, 1), (footer, 2), (column, 3), (second, 4), ([], 5), (menu, 6)])
    scope = captions(title, PREFIX+' - Alternate.wav') if case == 'collision' else captions(title)
    if case == 'extension_collision':
        scope = captions(title, 'Example Track aif')
    calls = []
    screen = SimpleNamespace(x=0, y=30, width=1920, height=960, pid=42,
                             read=lambda _: next(views), read_popup=lambda *_: next(views),
                             verify=lambda _: None, verify_selection=lambda *_: None)
    monkeypatch.setattr(removal.time, 'sleep', lambda *_: None)
    monkeypatch.setattr(removal, 'click', lambda pid, pos, right=False: calls.append((pos, right)))
    if case in ('unique', 'extension_space'):
        assert removal.open_menu(screen, title, playlist='House', scope=scope) == ((685, 419), 6)
        assert calls == [((120, 420), False), ((545, 355), True)]
    else:
        with pytest.raises(ValueError):
            removal.open_menu(screen, title, playlist='House', scope=scope)
        if case != 'wrong_menu':
            assert calls == [((120, 420), False)]
    assert not any(pos == (685, 419) for pos, _ in calls)


@pytest.mark.parametrize('footer_name', ['Collection', 'Other playlist'])
def test_scoped_collection_removal_verifies_active_view(monkeypatch, footer_name):
    header = [row('Title', 480, 285, width=30), row('Artist', 655, 285, width=40)]
    columns = header + [row(PREFIX + '...', 545, 355, width=160)]
    menu = [row('Remove from Collection', 685, 419)]
    views = iter([([row('Collection', 99, 365)], 1),
                  ([row(footer_name + ' (1 Track - 0s)', 960, 970)], 2),
                  (columns, 3), (columns, 4), ([], 5), (menu, 6)])
    calls = []
    screen = SimpleNamespace(x=0, y=30, width=1920, height=960, pid=42,
                             read=lambda _: next(views), read_popup=lambda *_: next(views),
                             verify=lambda _: None, verify_selection=lambda *_: None)
    monkeypatch.setattr(removal.time, 'sleep', lambda *_: None)
    monkeypatch.setattr(removal, 'click', lambda pid, pos, right=False: calls.append((pos, right)))
    if footer_name == 'Collection':
        assert removal.open_menu(screen, TITLE, scope=captions(TITLE)) == ((685, 419), 6)
    else:
        with pytest.raises(ValueError, match='active view'):
            removal.open_menu(screen, TITLE, scope=captions(TITLE))
        assert calls == [((99, 365), False)]


@pytest.mark.parametrize('extension', ['aif', 'wav', 'flac', 'mp3'])
def test_ocr_space_replaces_extension_dot(extension):
    title = f'Example Track.{extension}'
    visible = row(f'Example Track {extension}')
    assert removal.title_rows([visible, row(OTHER)], title, 1, captions(title, OTHER)) == [visible]


@pytest.mark.parametrize('target,visible,scope,count', [
    ('Example Track.aif', 'Example Track aif', None, 1),
    ('Example Track.aif', 'Example Track aif', captions('Example Track.aif', 'Example Track aif'), 1),
    ('Example Track aif', 'Example Track aif', captions('Example Track.aif', 'Example Track aif'), 1),
    ('Example.Track.aif', 'Example Track aif', captions('Example.Track.aif'), 1),
    ('Example Track.aif', 'Example Trackaif', captions('Example Track.aif'), 1),
    ('Example Track.aif', 'Example Track wav', captions('Example Track.aif'), 1),
    ('Example Track.aif', 'Example Track aif', captions('Example Track.aif', 'Example Track.aif'), 1),
])
def test_extension_ocr_requires_unambiguous_database_scope(target, visible, scope, count):
    with pytest.raises(ValueError):
        removal.title_rows([row(visible)], target, count, scope)


def test_extension_ocr_retains_count_and_confidence_checks():
    title = 'Example Track.aif'
    visible = row('Example Track aif')
    with pytest.raises(ValueError):
        removal.title_rows([dict(visible, confidence=.89)], title, 1, captions(title))
    with pytest.raises(ValueError):
        removal.title_rows([visible, row(title, y=390)], title, 1, captions(title))
    assert removal.title_rows([visible, row(title, y=390)], title, 2, captions(title, title)) == [visible, row(title, y=390)]

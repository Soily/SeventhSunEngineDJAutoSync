import json
import logging
import stat
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.core.path_mapper import PathMapper, PathMapping
from engine_dj_auto_sync.core.library_compare import EngineSnapshot, TrackReference, compare
from engine_dj_auto_sync.engine_import import ImportBatch, source_candidates, select_source, batch_lock


def test_multiple_aliases_and_boundary():
    mapper = PathMapper([PathMapping(r'Z:\Audio', r'\\host\share\Music'),
                         PathMapping(r'Q:\Other', r'\\host\share\Other')])
    assert list(source_candidates(r'\\host\share\Music\Album\x.mp3', mapper)) == [r'Z:\Audio\Album\x.mp3', r'\\host\share\Music\Album\x.mp3']
    assert list(source_candidates(r'\\host\share\Music2\x.mp3', mapper)) == [r'\\host\share\Music2\x.mp3']
    assert list(source_candidates(r'\\host\share\Other\x.mp3', mapper))[0] == r'Q:\Other\x.mp3'


def test_direct_local_path():
    assert list(source_candidates(r'D:\Tracks\x.mp3', PathMapper())) == [r'D:\Tracks\x.mp3']


def test_alias_fallback():
    mapper = PathMapper([PathMapping(r'X:\Music', r'\\server\media')])
    item = {'path': r'\\server\media\é.mp3', 'size': 42}
    def fake_stat(path):
        if path.startswith('X:'): raise FileNotFoundError(path)
        return SimpleNamespace(st_mode=stat.S_IFREG, st_size=42)
    assert select_source(item, mapper, fake_stat) == item['path']


def test_changed_file_rejected():
    with pytest.raises(OSError):
        select_source({'path': r'D:\a.mp3', 'size': 12}, PathMapper(), lambda p: SimpleNamespace(st_mode=stat.S_IFREG, st_size=13))


@pytest.fixture
def scenario(tmp_path):
    cfg = AppConfig(music_folders=[r'D:\Music', r'\\server\other'], target_playlist='My Set', engine_databases=[r'C:\Library\Database2\m.db'])
    inventory = [(r'D:\Music\a.mp3', 10, 'ready'), (r'\\server\other\b.mp3', 20, 'ready')]
    tracks, members, calls = [], set(), []
    batch = ImportBatch(cfg, tmp_path/'inventory.db', tmp_path/'state', logging.getLogger('test'), lambda p: 0, sleep=lambda _: None)
    def snapshot():
        snaps = [EngineSnapshot('uuid', list(tracks), [7], set(members), set())]
        counts, queue = compare(inventory, snaps, batch.mapper, cfg.music_folders)
        return inventory, snaps, counts, queue
    def deliver(path):
        item = json.loads(path.read_text()); calls.append(item)
        identity = ('uuid', len(tracks)+1)
        tracks.append(TrackReference(identity, batch.mapper.comparison_key(item['path']), False, True, item['size']))
        members.add(identity)
        return 0
    batch.snapshot = snapshot; batch.deliver = deliver
    return batch, inventory, tracks, members, calls


def test_batch_multiple_roots_and_recursive_membership(scenario):
    batch, _, tracks, _, calls = scenario
    with patch('engine_dj_auto_sync.engine_import.select_source', side_effect=lambda i,m: i['path']):
        assert batch.run(10) == 0
        assert batch.run(10) == 0
    assert len(tracks) == len(calls) == 2
    assert all(c['playlist'] == 'My Set' for c in calls)
    assert not batch.request.exists()


def test_preflight_retry(scenario):
    batch, _, _, _, calls = scenario
    good = batch.deliver
    batch.deliver = lambda p: 10
    with patch('engine_dj_auto_sync.engine_import.select_source', side_effect=lambda i,m: i['path']):
        assert batch.run(1) == 2
        assert json.loads(batch.request.read_text())['phase'] == 'prepared'
        batch.deliver = good
        assert batch.run(1) == 0
    assert len(calls) == 1


def test_uncertain_not_replayed(scenario):
    batch, _, _, _, calls = scenario
    def uncertain(p): calls.append(p); return 11
    batch.deliver = uncertain
    with patch('engine_dj_auto_sync.engine_import.select_source', side_effect=lambda i,m: i['path']):
        assert batch.run(1) == 2
        assert batch.run(1) == 2
    assert len(calls) == 1
    assert json.loads(batch.request.read_text())['phase'] == 'submitted'


def test_delayed_confirmation_without_resubmit(scenario):
    batch, _, tracks, members, calls = scenario
    batch.deliver = lambda p: 11
    with patch('engine_dj_auto_sync.engine_import.select_source', side_effect=lambda i,m: i['path']):
        assert batch.run(1) == 2
        item = json.loads(batch.request.read_text())
        identity = ('uuid', 1)
        tracks.append(TrackReference(identity, batch.mapper.comparison_key(item['path']), False, True, item['size']))
        members.add(identity)
        batch.deliver = lambda p: pytest.fail('must not resubmit')
        assert batch.run(1) == 0
    assert not batch.request.exists()


def test_disabled(scenario):
    batch, _, _, _, calls = scenario
    batch.cfg.auto_import = False
    assert batch.run(1) == 0
    assert not calls


def test_existing_without_membership_not_reimported(scenario):
    batch, inventory, tracks, _, calls = scenario
    for i, (path, size, _) in enumerate(inventory):
        tracks.append(TrackReference(('uuid', i+1), batch.mapper.comparison_key(path), False, True, size))
    assert batch.run(10) == 0
    assert not calls


def test_lock_rejects_overlapping_batch(tmp_path):
    lock = tmp_path/'lock'
    with batch_lock(lock):
        with pytest.raises(OSError):
            with batch_lock(lock): pass


def test_configuration_new_settings_and_legacy(tmp_path):
    p = tmp_path / 'config.json'
    p.write_text('{}')
    assert AppConfig.load(p).inventory_database == 'data/library.db'
    assert AppConfig.load(p).import_batch_size == 10
    p.write_text(json.dumps({'inventory_database':'data/custom.db','import_batch_size':25}))
    assert AppConfig.load(p).inventory_database == 'data/custom.db'
    assert AppConfig.load(p).import_batch_size == 25
    p.write_text('{"import_batch_size":0}')
    with pytest.raises(ValueError): AppConfig.load(p)


def test_pause_between_tracks_finishes_current_verification(scenario):
    batch, _, tracks, _, calls = scenario
    batch.can_submit = lambda: not calls
    with patch('engine_dj_auto_sync.engine_import.select_source', side_effect=lambda i,m: i['path']):
        assert batch.run(10) == 0
        assert len(calls) == len(tracks) == 1
        assert not batch.request.exists()
        batch.can_submit = lambda: True
        assert batch.run(10) == 0
    assert len(calls) == len(tracks) == 2


def test_pause_after_source_selection_retains_prepared_request(scenario):
    batch, _, _, _, calls = scenario
    allowed = iter([True,False])
    batch.can_submit = lambda: next(allowed)
    with patch('engine_dj_auto_sync.engine_import.select_source', side_effect=lambda i,m: i['path']):
        assert batch.run(10) == 0
        assert not calls
        assert json.loads(batch.request.read_text())['phase'] == 'prepared'

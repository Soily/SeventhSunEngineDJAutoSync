"""Regression of the actual console footer OCR and bounded probe recovery."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('navigation_footer', Path(__file__).resolve().parents[1] / 'scripts' / 'navigation_footer.py')
footer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(footer)

NAME = 'Fast & Furious 6 (Explicit Version) [+digital booklet]'
OBSERVED = 'Fast & Furious 6 (Explicit Version) [+digital bookletl (1 2 Tracks - 50m14s)'


def request(extra=(), counts=(12,)):
    return {'navigation': [{'id': 16182, 'name': 'Various artists'},
                           {'id': 16185, 'name': NAME,
                            'catalog': [[16182, 'Various artists', 0],
                                        [16185, NAME, 16182], *extra]}],
            'footer_counts': counts}


def test_actual_console_footer():
    assert footer.recover_footer(request(), [{'lines': [OBSERVED, 'No jobs running']}]) == OBSERVED


def test_exact_title_with_split_track_count():
    raw = NAME + ' (1 2 Tracks - 50m14s)'
    assert footer.recover_footer(request(), [{'lines': [raw]}]) == raw


@pytest.mark.parametrize('bad', [OBSERVED.replace('1 2 Tracks', '13 Tracks'),
                                OBSERVED.replace('Furious', 'Curious'),
                                OBSERVED.replace('bookletl', 'bookletx'),
                                OBSERVED.replace('bookletl', 'booklet')])
def test_wrong_count_or_unrelated_caption_is_not_confirmed(bad):
    with pytest.raises(ValueError):
        footer.recover_footer(request(), [{'lines': [bad]}])


def test_real_competing_catalog_title_is_rejected():
    with pytest.raises(ValueError, match='Ambiguous'):
        footer.recover_footer(request([[42, NAME[:-1] + 'l', 2]]), [{'lines': [OBSERVED]}])


def test_same_named_playlist_elsewhere_uses_verified_path():
    assert footer.recover_footer(request([[42, NAME, 2]]), [{'lines': [OBSERVED]}]) == OBSERVED


def test_duplicate_at_same_path_is_ambiguous():
    with pytest.raises(ValueError, match='Ambiguous database target path'):
        footer.recover_footer(request([[42, NAME, 16182]]), [{'lines': [OBSERVED]}])


def test_wrong_path_is_rejected():
    req = request()
    req['navigation'][0]['name'] = 'Soundtracks'
    with pytest.raises(ValueError, match='target path differs'):
        footer.recover_footer(req, [{'lines': [OBSERVED]}])


def test_actual_three_equal_titles_in_separate_branches():
    # Relevant database entries from Navigation-NoRDP-03, plus the four
    # exact OCR reads in the subsequent native probe log.
    catalog = [[12489, 'Reference_Tracks', 0], [12619, 'Soundtracks', 12489],
               [12632, NAME, 12619], [15025, 'NAS Music', 0],
               [15026, 'NAS-Music', 15025], [15716, 'Reference_Tracks', 15026],
               [15835, 'Soundtracks', 15716], [15836, NAME, 15835],
               [16182, 'Various artists', 15026], [16185, NAME, 16182]]
    req = {'navigation': [{'id': i, 'name': name} for i, name in
                           [(15025, 'NAS Music'), (15026, 'NAS-Music'),
                            (16182, 'Various artists'), (16185, NAME)]],
           'footer_counts': [12]}
    req['navigation'][-1]['catalog'] = catalog
    reads = [{'lines': [OBSERVED, 'No jobs running']}, {'lines': [OBSERVED]},
             {'lines': [OBSERVED]}, {'lines': [OBSERVED.replace('50m14s', '5Dm 1 4s')]}]
    assert footer.recover_footer(req, reads) == OBSERVED
    with pytest.raises(ValueError, match='track count'):
        footer.recover_footer(req, [{'lines': [OBSERVED.replace('1 2 Tracks', '13 Tracks')]}])


def test_conflicting_second_capture_is_rejected():
    with pytest.raises(ValueError, match='Ambiguous'):
        footer.recover_footer(request([[42, 'Other', 2]]), [{'lines': [OBSERVED]}, {'lines': ['Other (12 Tracks - 20m)']}])


def test_multiple_footer_lines_not_confirmed():
    with pytest.raises(ValueError, match='Multiple'):
        footer.recover_footer(request(), [{'lines': [OBSERVED, OBSERVED]}])


def folder_action(count=17, extra=()):
    title = 'Gladiator, Music From The Motion Picture)'
    return {'playlist_id': 16219, 'count': count,
            'navigation': [{'id': 16182, 'name': 'Various artists'},
                           {'id': 16219, 'name': title,
                            'catalog': [[16182, 'Various artists', 0],
                                        [16219, title, 16182], *extra]}]}


def test_production_folder_action_uses_same_actual_footer_as_probe():
    raw = 'Gladiator, Music From The Motion Picture) (1 7 Tracks - 1 hrl m36s)'
    assert footer.recover_footer(folder_action(), [{'lines': [raw]}]) == raw
    # The second removal stage must confirm an actually empty branch.
    empty = raw.replace('1 7 Tracks - 1 hrl m36s', '0 Tracks')
    assert footer.recover_footer(folder_action(0), [{'lines': [empty]}]) == empty
    with pytest.raises(ValueError, match='track count'):
        footer.recover_footer(folder_action(0), [{'lines': [raw]}])
    with pytest.raises(ValueError, match='track count'):
        footer.recover_footer(folder_action(17), [{'lines': [empty]}])


def test_production_cannot_override_exact_count_with_probe_counts():
    req = folder_action(17)
    req['footer_counts'] = [0, 17]
    with pytest.raises(ValueError, match='track count'):
        footer.recover_footer(req, [{'lines': ['Gladiator, Music From The Motion Picture) (0 Tracks)']}])
    req['playlist_id'] = 1
    with pytest.raises(ValueError, match='playlist ID'):
        footer.recover_footer(req, [])


def test_comma_glyph_recovery_does_not_override_real_competing_title():
    raw = 'GladiatorI Music From The Motion Picture) (17 Tracks)'
    assert footer.recover_footer(folder_action(), [{'lines': [raw]}]) == raw
    with pytest.raises(ValueError, match='Ambiguous'):
        footer.recover_footer(folder_action(extra=[[42, 'GladiatorI Music From The Motion Picture)', 0]]), [{'lines': [raw]}])


def test_production_and_probe_call_packaged_shared_footer():
    root = Path(__file__).resolve().parents[1]
    native = root / 'src/engine_dj_auto_sync/windows'
    for path in (native/'RemoveFolder.ps1', root/'scripts/Navigation-Probe.ps1'):
        source = path.read_text()
        assert 'PlaylistFooter.ps1' in source
        assert 'Confirm-LocalizedPlaylistFooter' in source
        assert 'Expected exact playlist view.' not in source
    source = (native/'PlaylistFooter.ps1').read_text()
    assert 'windows_footer.py' in source

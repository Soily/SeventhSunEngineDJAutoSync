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
    return {'navigation': [{'id': 16185, 'name': NAME,
                            'catalog': [[16185, NAME, 16182], *extra]}],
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


def test_same_named_playlist_elsewhere_is_ambiguous_for_recovery():
    with pytest.raises(ValueError, match='Ambiguous'):
        footer.recover_footer(request([[42, NAME, 2]]), [{'lines': [OBSERVED]}])


def test_conflicting_second_capture_is_rejected():
    with pytest.raises(ValueError, match='Ambiguous'):
        footer.recover_footer(request([[42, 'Other', 2]]), [{'lines': [OBSERVED]}, {'lines': ['Other (12 Tracks - 20m)']}])


def test_multiple_footer_lines_not_confirmed():
    with pytest.raises(ValueError, match='Multiple'):
        footer.recover_footer(request(), [{'lines': [OBSERVED, OBSERVED]}])

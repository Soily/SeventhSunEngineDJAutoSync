"""Local-console removal navigation, using recorded pixels and OCR rows."""
import json
from pathlib import Path

import pytest
from engine_dj_auto_sync.navigation import Frame, Navigator, TreeModel, pillow_profile
from engine_dj_auto_sync.windows_navigation import observed_rows

FIXTURES = Path(__file__).parent / 'fixtures' / 'navigation'


def recorded(index, extra=()):
    record = json.loads((FIXTURES / 'console-removal-observations.json').read_text())
    path = record['navigation']
    path[-1]['catalog'].extend(extra)
    model = TreeModel(path)
    data = record['frames'][index]
    data['image'] = str(FIXTURES / data['image'])
    return model, data


@pytest.mark.parametrize('index', [0, 1, 4, 5])
def test_removal_target_visible_with_misread_separator(index):
    model, data = recorded(index)
    class Adapter:
        def observe(self):
            return Frame(observed_rows(data, model), pillow_profile(data['image'], 341), tuple(data['region']), data['token'])
        def verify(self, frame): pass
        def scroll(self, *args): pytest.fail('Already visible target must not scroll')
        def resize(self, *args): pytest.fail('Already sufficiently wide sidebar')
        def expand(self, *args): pytest.fail('Already visible target must not expand')
    _, row = Navigator(model, Adapter()).locate()
    assert model.ids(row) == {16219}
    assert row.raw['text'] == 'GladiatorI Music From The Motion Picture)'
    assert row.point == tuple(row.raw['point'])


@pytest.mark.parametrize('index', [2, 3])
def test_missing_second_independent_sibling_does_not_authorize_target(index):
    model, data = recorded(index)
    assert all(16219 not in model.ids(row) for row in observed_rows(data, model))


def test_exact_competing_caption_is_not_rewritten():
    model, data = recorded(0, [[20000, 'GladiatorI Music From The Motion Picture)', 16182]])
    rows = observed_rows(data, model)
    assert any(model.ids(row) == {20000} for row in rows)
    assert all(16219 not in model.ids(row) for row in rows)


def test_different_depth_breaks_independent_sibling_run():
    model, data = recorded(1)
    for row in data['rows']:
        if row['text'] == 'Techno Club Vol. 45 (CDI)':
            row['x'] -= 18
    assert all(16219 not in model.ids(row) for row in observed_rows(data, model))

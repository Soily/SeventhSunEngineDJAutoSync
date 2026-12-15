"""Regression from an actual local-console recording after automatic logon."""
from pathlib import Path
import base64
import json
import subprocess
import sys

import pytest
from PIL import Image, ImageDraw

from engine_dj_auto_sync.navigation import Frame, Navigator, TreeModel, pillow_profile
from engine_dj_auto_sync.windows_navigation import observed_rows

FIXTURES = Path(__file__).parent / 'fixtures' / 'navigation'


def path_for(root_only=False, competing=False):
    catalog = [[1, 'NAS Music', None], [2, 'NAS-Music', 1], [3, 'Various artists', 2],
               [4, 'Fast & Furious 6 (Explicit Version) [+digital booklet]', 3]]
    if competing:
        catalog.append([5, 'Y NAS Music', None])
    path = [dict(id=i, name=n, unique=True) for i, n, _ in catalog[:1 if root_only else 4]]
    path[-1]['catalog'] = catalog
    return path


def observation(width):
    # The original OCR coordinates and text, before and after the real resize.
    return dict(image=str(FIXTURES / ('console-root-narrow.png' if width == 270 else 'console-root-wide.png')),
                region=[57, 556, width, 341], token=str(width), rows=[
                    dict(text='Engine Library', x=72, y=587, point=[130, 587]),
                    dict(text='...z Collection', x=72, y=636, point=[117, 636]),
                    dict(text='O Steme', x=89, y=678, point=[122, 678]),
                    dict(text='Y Reference_Tracke USB', x=91, y=721, point=[182, 721]),
                    dict(text='Y Own-Songe', x=91, y=764, point=[143, 764]),
                    dict(text='Y Reference_Tracke', x=91, y=806, point=[165, 806]),
                    dict(text='Y NAS Music', x=91, y=848, point=[140, 848]),
                ])


@pytest.mark.parametrize('width', [270, 833])
def test_recorded_console_disclosure_is_not_part_of_playlist_name(width):
    model = TreeModel(path_for())
    data = observation(width)
    rows = observed_rows(data, model)
    root = rows[-1]
    assert root.text == 'NAS Music' and root.x == 112
    assert root.raw['text'] == 'Y NAS Music' and root.raw['x'] == 91
    assert model.ids(root) == {1}
    assert rows[1].text == 'Collection'


def test_exact_database_name_takes_precedence():
    model = TreeModel(path_for(competing=True))
    row = observed_rows(observation(833), model)[-1]
    assert row.text == 'Y NAS Music' and model.ids(row) == {5}


def test_real_letter_y_is_not_disclosure(tmp_path):
    image = Image.new('L', (200, 40), 20)
    d = ImageDraw.Draw(image)
    d.line([(10, 10), (15, 17), (20, 10)], fill=220, width=2)
    d.line([(15, 17), (15, 24)], fill=220, width=2)
    d.text((35, 10), 'NAS Music', fill=220)
    file = tmp_path / 'letter.png'; image.save(file)
    row = observed_rows(dict(image=str(file), region=[0,0,200,40], rows=[dict(text='Y NAS Music',x=10,y=17,point=[65,17])]), TreeModel(path_for()))[0]
    assert row.text == 'Y NAS Music'


def test_recorded_collapsed_root_is_expanded_after_resize_not_scrolled():
    model = TreeModel(path_for())
    class ExpansionReached(Exception): pass
    class Adapter:
        width = 270
        actions = []
        def observe(self):
            data = observation(self.width)
            return Frame(observed_rows(data,model),pillow_profile(data['image'],341),tuple(data['region']),data['token'])
        def verify(self, frame): pass
        def resize(self,frame,width):
            self.actions.append('resize'); self.width=833
        def scroll(self,*args): pytest.fail('Collapsed visible root must be expanded, not scrolled')
        def expand(self,frame,row):
            assert row.text == 'NAS Music' and row.point[1] == 848
            self.actions.append('expand'); raise ExpansionReached
    adapter=Adapter()
    with pytest.raises(ExpansionReached): Navigator(model,adapter).locate()
    assert adapter.actions == ['resize','expand']


def test_native_result_keeps_original_ocr_identity():
    # The PowerShell bridge verifies exact original text and coordinates.
    # The corrected semantic label must not break that verification.
    worker_path=Path(__file__).resolve().parents[1]/'src/engine_dj_auto_sync/windows_navigation.py'
    with subprocess.Popen([sys.executable,str(worker_path)], stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as worker:
        def reply(data):
            worker.stdin.write(base64.b64encode(json.dumps(data).encode()).decode()+'\n'); worker.stdin.flush()
        reply({'navigation':path_for(root_only=True)})
        for line in worker.stdout:
            request=json.loads(line)
            if request['op']=='observe': reply(observation(833))
            elif request['op']=='verify': reply({'ok':True})
            elif request['op']=='result':
                assert request['text']=='Y NAS Music' and request['x']==91 and request['y']==848
                break
            elif request['op']!='log': pytest.fail(str(request))
        assert worker.wait(timeout=5)==0


def child_observations():
    frames=json.loads((FIXTURES/'console-child-observations.json').read_text())
    for i, frame in enumerate(frames):
        frame['image']=str(FIXTURES/frame['image'])
        frame['token']=str(i)
    return frames


@pytest.mark.parametrize('index', [3, 4])
def test_console_child_recovers_ocr_typo_with_visible_parent(index):
    model=TreeModel(path_for())
    rows=observed_rows(child_observations()[index],model)
    child=rows[-1]
    assert child.text=='NAS-Music' and child.x==129
    assert child.raw['text']=='Y NAS-Mueic' and child.raw['x']==108
    assert model.ids(child)=={2}


def test_misspelled_final_target_is_not_promoted():
    path=path_for(); catalog=path[-1]['catalog']; path=path[:2]; path[-1]['catalog']=catalog
    model=TreeModel(path)
    rows=observed_rows(child_observations()[3],model)
    assert not model.ids(rows[-1])


def test_no_recovery_when_parent_is_not_visible():
    model=TreeModel(path_for())
    rows=observed_rows(child_observations()[2],model)
    assert rows[-1].text=='NAS-Mueic' and not model.ids(rows[-1])


@pytest.mark.parametrize('extra', [(5,'NAS-Mueic',None), (5,'NAS-Mueix',None), (5,'Other child',1)])
def test_no_recovery_if_competing_name_or_sibling(extra):
    path=path_for();path[-1]['catalog'].append(extra)
    model=TreeModel(path)
    rows=observed_rows(child_observations()[3],model)
    assert model.ids(rows[-1])!={2}


def test_recorded_sequence_expands_child_instead_of_scrolling_back():
    from engine_dj_auto_sync.navigation import StaleFrame
    model=TreeModel(path_for())
    class ChildExpansionReached(Exception): pass
    class Adapter:
        actions=[]
        frames=iter(child_observations())
        def observe(self):
            data=next(self.frames)
            self.frame=Frame(observed_rows(data,model),pillow_profile(data['image'],341),tuple(data['region']),data['token'])
            return self.frame
        def verify(self, frame):
            assert frame.token==self.frame.token
            if frame.token=='2':
                raise StaleFrame('Navigation frame changed before input.')
        def scroll(self,frame,direction,notches):
            assert direction==1
            self.actions.append(('scroll',direction,notches))
        def expand(self,frame,row):
            self.actions.append(('expand',row.text))
            if row.text=='NAS-Music':
                assert row.raw['text']=='Y NAS-Mueic'
                raise ChildExpansionReached
    adapter=Adapter()
    with pytest.raises(ChildExpansionReached):
        Navigator(model,adapter).locate()
    assert adapter.actions==[('expand','NAS Music'),('scroll',1,1),('expand','NAS-Music')]

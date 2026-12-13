import importlib.util
import json
from pathlib import Path
import pytest

Image = pytest.importorskip('PIL.Image')
spec = importlib.util.spec_from_file_location('capture', Path(__file__).parents[1]/'scripts'/'Capture-Desktop.py')
capture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(capture)


def test_crop_negative_origin():
    desktop = Image.new('RGB', (100, 40), 'red')
    desktop.paste('black', (10, 4, 30, 14))
    desktop.putpixel((11, 5), (0, 255, 0))
    table = capture.crop_table(desktop, (-50, -10), (-40, -6, 20, 10, 60, 30))
    assert table.size == (60, 30)
    assert table.getextrema()[0] == (0, 0)
    assert table.getextrema()[1][1] > 0


@pytest.mark.parametrize('x,message', [(0,'blank'), (-1,'outside'), (9,'outside')])
def test_bad_capture(x,message):
    with pytest.raises(ValueError,match=message):
        capture.crop_table(Image.new('RGB',(10,10)),(0,0),(x,0,5,5,10,10))


def test_original_screen_command(tmp_path, monkeypatch):
    monkeypatch.setattr(capture,'capture',lambda region: Image.new('RGB',(20,10)) if region is None else None)
    png, result = tmp_path/'desktop.png', tmp_path/'result.json'
    capture.main([str(png), str(result)])
    data = json.loads(result.read_text())
    assert png.exists() and data['success'] and data['black_screen'] and data['uniform_screen']

import pytest
from engine_dj_auto_sync.macos.removal import changed_popup_bounds


class PixelFrame:
    """Minimal RGB frame with the same pixel interface as QImage."""
    def __init__(self, width, height, scale, rectangles=()):
        self.w, self.h, self.scale = width, height, scale
        self.rectangles = rectangles

    def width(self):
        return self.w * self.scale

    def height(self):
        return self.h * self.scale

    def pixelColor(self, x, y):
        x, y = x / self.scale, y / self.scale
        rgb = (21, 21, 21)
        for left, top, width, height, colour in self.rectangles:
            if left <= x < left + width and top <= y < top + height:
                rgb = colour
        return Colour(rgb)


class Colour:
    def __init__(self, rgb):
        self.rgb = rgb

    def getRgb(self):
        return (*self.rgb, 255)


@pytest.mark.parametrize('scale', [1, 2])
@pytest.mark.parametrize('left,top', [(15, 25), (300, 30), (20, 260), (280, 250)])
def test_popup_can_open_in_any_direction(scale, left, top):
    w, h = 620, 480
    region = (100, 100, w, h)
    before = PixelFrame(w, h, scale)
    rectangles = [(left, top, 210, 135, (68, 68, 68))]
    rectangles += [(left+20, y, 120, 5, (221, 221, 221))
                   for y in range(top+12, top+128, 24)]
    after = PixelFrame(w, h, scale, rectangles)
    x, y, width, height = changed_popup_bounds(after, before, region)
    assert x <= region[0]+left and y <= region[1]+top
    assert x+width >= region[0]+left+210 and y+height >= region[1]+top+135
    assert width < 235 and height < 160
    assert changed_popup_bounds(before, before, region) == region


def test_selection_change_is_not_popup():
    before = PixelFrame(600, 400, 1)
    after = PixelFrame(600, 400, 1, [(0, 60, 600, 30, (61, 74, 124))])
    assert changed_popup_bounds(after, before, (0, 0, 600, 400)) == (0, 0, 600, 400)


@pytest.mark.parametrize('scale', [1, 2])
def test_narrow_playlist_menu_is_recognized_at_sidebar_click(scale):
    region = (0, 150, 582, 836)
    background = [(48, 403, 214, 33, (41, 47, 70))]
    rectangles = background + [(162, 420, 98, 130, (68, 68, 68)),
                               (300, 180, 160, 110, (68, 68, 68))]
    rectangles += [(170, y, 78, 5, (221, 221, 221)) for y in range(430, 541, 26)]
    before = PixelFrame(582, 836, scale, background)
    after = PixelFrame(582, 836, scale, rectangles)
    left, top, width, height = changed_popup_bounds(after, before, region, sidebar_anchor=(162, 570))
    assert left <= 162 < 260 <= left + width
    assert top <= 570 < 700 <= top + height
    assert width < 130
    assert changed_popup_bounds(after, before, region, sidebar_anchor=(162, 604)) == region


def test_two_changed_panels_are_not_a_unique_menu():
    before = PixelFrame(620, 480, 1)
    after = PixelFrame(620, 480, 1, [(10, 10, 200, 150, (68, 68, 68)),
                                    (300, 200, 200, 150, (68, 68, 68))])
    region = (0, 0, 620, 480)
    assert changed_popup_bounds(after, before, region) == region

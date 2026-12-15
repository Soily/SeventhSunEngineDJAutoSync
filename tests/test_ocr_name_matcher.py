from engine_dj_auto_sync.ocr_name_matcher import OCRNameMatcher, weighted_distance
from engine_dj_auto_sync.navigation import TreeModel, Navigator, Frame, Row

NAME = '_Artist_Freethinkers-Inc'
OCR = '-Artist-Freethinkers-lnc'


def test_real_ocr_error():
    assert OCRNameMatcher([(1, NAME)]).candidate(OCR) == 1
    assert weighted_distance(NAME, OCR) < 1


def test_collision_and_exact_priority():
    assert OCRNameMatcher([(1, NAME), (2, OCR)]).candidate(OCR) is None
    assert OCRNameMatcher([(1, NAME), (2, '-Artist_Freethinkers-Inc')]).candidate(OCR) is None


def test_unrelated_and_short():
    assert OCRNameMatcher([(1, NAME)]).candidate('Freethinkers Incorporated') is None
    assert OCRNameMatcher([(1, 'IO')]).candidate('l0') is None


def test_visible_ocr_candidate_confirmed_without_scrolling():
    catalog = [(1, 'NAS Music', 0), (2, 'NAS-Music', 1), (3, NAME, 2)]
    path = [dict(id=i, name=n, unique=True, catalog=catalog) for i,n,_ in catalog]
    row = Row(OCR, 70, 50, (100,50))
    frame = Frame((row,), (), (0,0,500,400))
    class Adapter:
        def observe(self): return frame
        def verify(self, f): assert f is frame
        def confirm(self, f, r, name):
            assert (f,r,name) == (frame,row,NAME)
            return f,r
        def scroll(self,*args): raise AssertionError('Visible target must not scroll')
    assert Navigator(TreeModel(path), Adapter())._locate(frame) == (frame,row)


def test_candidate_not_used_as_database_anchor():
    model = TreeModel([dict(id=3,name=NAME,unique=True,catalog=[(3,NAME,0)])])
    assert model.ids(Row(OCR,70,50,(100,50))) == set()

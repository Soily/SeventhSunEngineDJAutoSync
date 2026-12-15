"""macOS capture/input adapter for the common playlist controller."""
import logging
import time

from ..navigation import Frame, Navigator, Row, StaleFrame, TreeModel, qt_profile, reacquire_confirmed_row
from ..navigation_trace import record_if_requested


class MacAdapter:
    def __init__(self, read, verify, click, scroll, region, guard, image,
                 confirm_selection=None, resize=None):
        self.read,self.check,self.click,self.wheel=read,verify,click,scroll
        self.region,self.guard,self.image=region,guard,image
        self.confirm_selection=confirm_selection
        self.resize_layout=resize
        self.can_resize=resize is not None
    def image_bytes(self,frame):
        return self.image(frame.token)

    def observe(self):
        from .vision import sidebar_key, _left
        self.guard()
        rows,token=self.read(self.region)
        data=self.image(token)
        observed=tuple(sorted((Row(sidebar_key(r['text']), _left(r,self.region),
                                   r['point'][1],tuple(r['point']),r.get('confidence',0),r)
                               for r in rows),key=lambda r:r.y))
        return Frame(observed,qt_profile(data,self.region[3]),self.region,token)

    def verify(self, frame):
        from .vision import SidebarFrameChanged
        self.guard()
        try:
            self.check(frame.token)
        except SidebarFrameChanged as exc:
            raise StaleFrame(str(exc)) from exc
        except ValueError as exc:
            if str(exc) == 'Engine DJ sidebar changed during recognition.':
                raise StaleFrame(str(exc)) from exc
            raise

    def scroll(self,frame,direction,notches):
        x,y,w,h=frame.region
        self.guard()
        self.wheel((x+w//2,y+h//2),-direction*notches)
        time.sleep(.28)

    def resize(self,frame,width):
        self.region=self.resize_layout(frame,width,self.guard)

    def expand(self,frame,row):
        from .native_input import keypress
        self.guard()
        self.click(row.point)
        time.sleep(.15)
        self.guard()
        # Right expands a collapsed row; unlike a disclosure click it does
        # not collapse an already expanded branch.
        keypress(124)
        time.sleep(.4)

    def confirm(self,frame,row,name):
        if self.confirm_selection is None:
            return frame,None
        self.verify(frame)
        self.click(row.point)
        time.sleep(.25)
        self.guard()
        matched=self.confirm_selection()
        logging.getLogger(__name__).info('Navigation: Footer confirmation: %s',matched)
        return reacquire_confirmed_row(self,frame,row,name,matched,5)


def navigate(read,verify,click,scroll,region,navigation,guard,image,confirm_selection=None,resize=None):
    adapter=MacAdapter(read,verify,click,scroll,region,guard,image,confirm_selection,resize)
    log=logging.getLogger(__name__)
    report=lambda message:log.info('Navigation: %s',message)
    adapter=record_if_requested(adapter,navigation,report)
    frame,row=Navigator(TreeModel(navigation),adapter,report).locate()
    return row.raw,frame.token

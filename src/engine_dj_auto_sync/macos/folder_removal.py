"""Native whole-playlist removal. No track caption is used as identity."""
from pathlib import Path
import re
import subprocess
import tempfile
import time
import sqlite3

from ..engine_import import batch_lock
from ..folder_removal import validate_action
from . import removal as ui
from .native_input import keypress
from .vision import capture, expand_to, window


def footer_region(screen):
    return (screen.x + screen.width//2-300, screen.y+screen.height-48, 600, 48)


class ActivePlaylistMismatch(ValueError):
    """The active full playlist title or count does not match the candidate."""


def verify_footer(screen, name, count=None, navigation=None):
    rows, view = screen.read(footer_region(screen))
    if navigation and navigation[-1].get('catalog') and count is not None:
        from ..windows_footer import recover_footer
        try:
            recover_footer({'navigation':navigation,'count':count},
                           [{'lines':[r['text'] for r in rows if r.get('confidence',0)>=.9]}])
        except ValueError as exc:
            raise ActivePlaylistMismatch(f'Playlist {name!r}: {exc}; footer: {[r["text"] for r in rows]}') from exc
        screen.verify(view)
        return view
    pattern = re.compile(re.escape(name) + r'\s*\(\s*([\d,]+)\s+Tracks?\b', re.I)
    hits = [(r, pattern.match(r['text'].strip())) for r in rows]
    hits = [(r,m) for r,m in hits if m]
    if len(hits) != 1 or hits[0][0]['confidence'] < .9 or (count is not None and int(hits[0][1][1].replace(',','')) != count):
        expected = f'{count} tracks' if count is not None else 'the full title'
        raise ActivePlaylistMismatch(f'Playlist {name!r}: expected {expected} in active view; footer: {[r["text"] for r in rows]}')
    screen.verify(view)
    return view


def table_rows(screen):
    x,y,w,h = screen.bounds[1:]
    sidebar=getattr(screen,"_sidebar_region",(x,y+270,265,h-380))
    left=sidebar[0]+sidebar[2]; remaining=x+w-left
    region = (left,y+220,min(680,remaining),h-278)
    rows, view = screen.read(region)
    if not any(r['text'].strip().casefold()=='artist' for r in rows):
        region = (left,y+220,remaining,h-278)
        rows,view = screen.read(region)
    title,artist = ui.exact(rows,'Title'),ui.exact(rows,'Artist')
    left,top = title['point']; right,second = artist['point']
    if right <= left or abs(top-second)>8:
        raise ValueError('Track table header not verified.')
    # Only use a row in the Title column for focusing the table. Captions are
    # deliberately NOT compared to database titles (duplicates are normal).
    points = []
    for r in rows:
        px,py = r['point']
        if r['confidence'] < .9 or py <= top+14 or not left-18 <= px < right-10:
            continue
        if 'width' in title and 'width' in artist:
            if 'width' not in r:
                continue
            edge = left-title['width']*region[2]/2
            if abs(px-r['width']*region[2]/2-edge)>16 or px+r['width']*region[2]/2 >= right-artist['width']*region[2]/2+4:
                continue
        points.append((px,py))
    points.sort(key=lambda p:p[1])
    if not points or any(b[1]-a[1]<15 for a,b in zip(points,points[1:])):
        raise ValueError('No verified track row geometry.')
    screen.verify(view)
    return title['point'],points,view


def select_all(screen):
    if window()!=screen.bounds:
        raise ValueError('Engine DJ window changed before selection.')
    subprocess.run(['osascript','-e', '''tell application "System Events" to tell process "Engine DJ"
        if not frontmost then error "Engine DJ lost focus"
    end tell'''],check=True,capture_output=True,text=True,timeout=8)

    if window()!=screen.bounds:
        raise ValueError('Engine DJ window changed before selection.')

    keypress(0, command=True)
    time.sleep(.25)


def verify_selected(screen, header, points):
    """Check every recognized visible row has the existing blue selection band."""
    from PySide6.QtGui import QImage
    left,top = header
    region = (left-18,top+17,5,screen.y+screen.height-58-(top+17))
    if region[3] <= 0:
        raise ValueError('Invalid selection region.')
    with tempfile.TemporaryDirectory() as tmp:
        raw=Path(tmp)/'selected.png'
        capture(region,raw)
        image=QImage(str(raw))
        if image.isNull():
            raise ValueError('Selection image unavailable.')
        scale=image.height()/region[3]
        for _,y in points:
            j=round((y-region[1])*scale)
            if not 0<=j<image.height():
                raise ValueError('Selected row outside table.')
            blue=0
            for i in range(image.width()):
                r,g,b,_=image.pixelColor(i,j).getRgb()
                blue+=b>=64 and b-r>=24 and b-g>=16
            if blue*2<=image.width():
                raise ValueError('Select All did not select every visible track row.')


def open_popup(screen, point, view, *, sidebar=False):
    x,y,w,h=screen.bounds[1:]
    left,top=max(x,point[0]-360),max(y,point[1]-420)
    right,bottom=min(x+w,point[0]+420),min(y+h-4,point[1]+420)
    region=(left,top,right-left,bottom-top)
    before,previous=screen.read(region)
    if any(ui.menu_label_key(r['text']) in ('remove','remove from collection','remove from playlist') for r in before):
        raise ValueError('Existing removal menu open.')
    screen.verify(view)
    screen.menu_active=True
    ui.click(screen.pid,point,right=True)
    time.sleep(.4)
    if sidebar:
        menu, view = screen.read_popup(region, previous, sidebar_anchor=point)
    else:
        menu, view = screen.read_popup(region, previous)
    screen.menu_view = view
    return menu, view


def track_command(menu):
    unlink=ui.exact(menu,ui.PLAYLIST_COMMAND,key=ui.menu_label_key)['point']
    command=ui.exact(menu,ui.COMMAND,key=ui.menu_label_key)['point']
    if not 12<=command[1]-unlink[1]<=45 or abs(unlink[0]-command[0])>45:
        raise ValueError('Unexpected group Collection menu layout.')
    return command


def deliver(batch, plan, action):
    submitted=False
    screen=None
    menu_view=None
    try:
        with batch_lock(Path.home()/'Library'/'Caches'/'SeventhSunAutoSync-desktop.lock'):
            validate_action(batch,plan,action,scan=False)
            screen=ui.Screen()
            navigation=action['navigation']
            name=navigation[-1]['name']
            region=screen.navigation_region() if hasattr(screen, "navigation_region") else (screen.x,screen.y+270,265,screen.height-380)
            def guard():
                validate_action(batch,plan,action,scan=False)

            def confirm_selection():
                # The full title and expected count, not the sidebar OCR,
                # identify the selected playlist. Failed probes never delete.
                try:
                    verify_footer(screen,name,action['count'],navigation)
                except ActivePlaylistMismatch:
                    return False
                return True

            target,view=expand_to(screen.read,screen.verify,
                                  lambda point:ui.click(screen.pid,point),region,navigation,
                                  confirm_selection=confirm_selection, guard=guard,
                                  scroll=lambda point,steps: ui.scroll_sidebar(screen.pid,point,steps))
            region=getattr(screen,"_sidebar_region",region)
            screen.verify(view)
            ui.click(screen.pid,target['point'])
            time.sleep(.5)
            footer=verify_footer(screen,name,action['count'],navigation)
            if action['kind']=='tracks':
                header,points,view=table_rows(screen)
                screen.verify(footer)
                screen.verify(view)
                ui.click(screen.pid,points[0])
                select_all(screen)
                verify_footer(screen,name,action['count'],navigation)
                header,points,view=table_rows(screen)
                verify_selected(screen,header,points)
                menu,menu_view=open_popup(screen,points[0],view)
                command=track_command(menu)
                verify_selected(screen,header,points)
            else:
                # The verified empty branch is selected in the sidebar. The
                # playlist menu has its own exact Remove command, never Remove
                # from Drive or Remove from Collection.
                current,view=expand_to(screen.read,screen.verify,
                    lambda point:ui.click(screen.pid,point),region,navigation,
                    confirm_selection=confirm_selection, guard=guard,
                                  scroll=lambda point,steps: ui.scroll_sidebar(screen.pid,point,steps))
                # Selection can shift the OCR center within the same row.
                if abs(current['point'][1] - target['point'][1]) > 5:
                    raise ValueError('Selected playlist moved in the sidebar.')
                screen.verify(footer)
                menu,menu_view=open_popup(screen,current['point'],view,sidebar=True)
                command=ui.exact(menu,'Remove',key=ui.menu_label_key)['point']
                rename=ui.exact(menu,'Rename',key=ui.menu_label_key)['point']
                export=ui.exact(menu,'Export',key=ui.menu_label_key)['point']
                if not (rename[1]<command[1]<export[1]):
                    raise ValueError('Unexpected playlist menu layout.')
                if any(ui.menu_label_key(r['text']) in ('remove from collection','remove from playlist','remove from drive') for r in menu):
                    raise ValueError('Unexpected track menu for empty playlist.')
            verify_footer(screen,name,action['count'],navigation)
            validate_action(batch,plan,action)
            screen.verify(menu_view)
            submitted=True
            ui.click(screen.pid,command)
            return 'submitted'
    except (OSError,ValueError,RuntimeError,sqlite3.Error,subprocess.SubprocessError) as exc:
        batch.log.warning('Mac folder removal: %s',exc,exc_info=True)
        if not submitted and screen is not None and getattr(screen, "menu_active", False):
            try:
                view = getattr(screen, "menu_view", None)
                if view is None:
                    raise ValueError("Popup not verified.")
                screen.close_menu(view)
            except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
                batch.removal_hold = str(exc)
                batch.log.warning("Could not verify menu dismissal. No deletion submitted.")
        return 'unconfirmed' if submitted else 'deferred: '+str(exc)

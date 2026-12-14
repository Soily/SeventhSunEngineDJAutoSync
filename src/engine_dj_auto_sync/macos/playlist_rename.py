"""Native Rename via the verified playlist menu, including custom editors."""
from pathlib import Path
import subprocess
import tempfile
import time

from ..engine_import import batch_lock
from ..playlist_rename import validate_rename
from . import removal as ui
from .folder_removal import ActivePlaylistMismatch, open_popup, verify_footer
from .native_input import keypress, type_text
from .vision import capture, expand_to, window


def caption_region(target, region):
    """Use the recognized row's text geometry, not an absolute editor position."""
    x, y, width, height = region
    px, py = target['point']
    # Include the caption and its immediate background so selection/editor
    # transitions are visible even when the displayed text itself is unchanged.
    half = max(8, round(target.get('height', .02) * height))
    top, bottom = max(y, py-half), min(y+height, py+half)
    if not top < bottom or not x <= px < x+width:
        raise ValueError('Rename caption outside playlist sidebar.')
    return (x, top, width, bottom-top)


def caption_frame(region):
    with tempfile.TemporaryDirectory() as tmp:
        return capture(region, Path(tmp)/'caption.png')


def edit_name(new, guard, editor_open):
    # Engine DJ renders its inline editor itself and does not expose
    # AXFocusedUIElement (-1728). The verified menu action and a change of
    # the selected caption establish the edit session; no AX role/value or
    # exact OCR text is required. The caller verifies the committed DB ID.
    guard()
    if not editor_open():
        raise ValueError('Rename did not visibly change the selected playlist row.')
    guard()
    keypress(0, command=True)
    type_text(new)
    guard()
    keypress(36)  # Return, tagged as AutoSync input


def deliver(batch, action):
    with batch_lock(Path.home()/'Library'/'Caches'/'SeventhSunAutoSync-desktop.lock'):
        h = validate_rename(batch, action)
        screen = ui.Screen()
        # Locate the track table's first named column to accommodate a resized
        # sidebar rather than assuming a fixed width for a long playlist name.
        header, _ = screen.read((screen.x,screen.y+170,screen.width,110))
        preview = [r for r in header if r['text'].strip().casefold() == 'preview' and r['confidence'] >= .9]
        width = preview[0]['point'][0]-screen.x if len(preview) == 1 else 265
        region = (screen.x,screen.y+270,max(265,min(width,screen.width-200)),screen.height-380)
        def guard():
            validate_rename(batch,action)

        def confirm_selection():
            # Invalid names can show zero tracks until renamed. Confirm the
            # full title here; the native editor need not expose AX attributes.
            try:
                verify_footer(screen,action['old'])
            except ActivePlaylistMismatch:
                return False
            return True

        target,view = expand_to(screen.read,screen.verify,
                                lambda p:ui.click(screen.pid,p),region,h.navigation(action['source']),
                                confirm_selection=confirm_selection, guard=guard,
                                  scroll=lambda point,steps: ui.scroll_sidebar(screen.pid,point,steps))
        # expand_to may return an exact caption without selecting it. Always
        # confirm the actual selection before invoking the Rename menu.
        guard()
        screen.verify(view)
        ui.click(screen.pid,target['point'])
        time.sleep(.25)
        verify_footer(screen,action['old'])
        rows,view = screen.read(region)
        current = [r for r in rows if abs(r['point'][1]-target['point'][1]) <= 5]
        if len(current) != 1:
            raise ValueError('Selected playlist moved during rename.')
        target = current[0]
        guard()
        screen.verify(view)
        row_region = caption_region(target,region)
        before = caption_frame(row_region)
        try:
            menu,view = open_popup(screen,target['point'],view,sidebar=True)
            rename = ui.exact(menu,'Rename',key=ui.menu_label_key)['point']
            remove = ui.exact(menu,'Remove',key=ui.menu_label_key)['point']
            export = ui.exact(menu,'Export',key=ui.menu_label_key)['point']
            if not rename[1] < remove[1] < export[1]:
                raise ValueError('Playlist Rename menu not verified.')
            validate_rename(batch,action)
            screen.verify(view)
            ui.click(screen.pid,rename)
            screen.menu_active = False
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            if getattr(screen,'menu_active',False):
                try:
                    if batch.can_submit() and getattr(screen,'menu_view',None):
                        screen.close_menu(screen.menu_view)
                except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
                    pass
            raise
        time.sleep(.25)
        def guard():
            if window() != screen.bounds:
                raise ValueError('Engine DJ window changed during rename.')
            validate_rename(batch,action)
        def editor_open():
            # A custom inline editor may scroll its text horizontally. Do not
            # compare OCR fragments or require a particular highlight color.
            verify_footer(screen,action['old'])
            return caption_frame(row_region) != before

        try:
            edit_name(action['new'],guard,editor_open)
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
            # Cancel only in the same verified window/session. The shared
            # reconciler will re-read the database before another attempt.
            try:
                guard()
                if editor_open():
                    keypress(53)
            except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
                pass
            raise

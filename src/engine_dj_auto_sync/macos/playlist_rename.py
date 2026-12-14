"""Native Rename command, with the old and new editable value verified."""
from pathlib import Path
import subprocess
import time

from ..engine_import import batch_lock
from ..playlist_rename import validate_rename
from . import removal as ui
from .folder_removal import ActivePlaylistMismatch, open_popup, verify_footer
from .native_input import keypress, type_text
from .vision import expand_to, window


_EDITOR = '''on run argv
    set expectedPid to (item 1 of argv) as integer
    tell application "System Events" to tell process "Engine DJ"
        if not frontmost or unix id is not expectedPid then error "Engine DJ lost focus"
        set editor to value of attribute "AXFocusedUIElement"
        set editorRole to value of attribute "AXRole" of editor
        if editorRole is not "AXTextField" and editorRole is not "AXTextArea" then error "Rename editor not focused"
        return (value of attribute "AXValue" of editor) as text
    end tell
end run'''


def editor_value(pid):
    return subprocess.check_output(['osascript','-e',_EDITOR,str(pid)],
                                   text=True, timeout=8).removesuffix('\n')


def edit_name(pid, old, new, guard):
    if editor_value(pid) != old:
        raise ValueError('Rename editor does not contain the expected original title.')
    guard()
    keypress(0, command=True)
    type_text(new)
    if editor_value(pid) != new:
        raise ValueError('Rename editor rejected the normalized title.')
    guard()
    if editor_value(pid) != new:
        raise ValueError('Rename editor changed before commit.')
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
            # full title here, then verify the exact editable value before typing.
            try:
                verify_footer(screen,action['old'])
            except ActivePlaylistMismatch:
                return False
            return True

        target,view = expand_to(screen.read,screen.verify,
                                lambda p:ui.click(screen.pid,p),region,h.navigation(action['source']),
                                confirm_selection=confirm_selection, guard=guard)
        screen.verify(view)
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
            if window()[0] != screen.pid:
                raise ValueError('Engine DJ lost focus during rename.')
            validate_rename(batch,action)
        try:
            edit_name(screen.pid,action['old'],action['new'],guard)
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
            # Never send more keys while the user is active or focus is unknown.
            try:
                if batch.can_submit() and editor_value(screen.pid) == action['new']:
                    keypress(53)
            except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
                pass
            raise

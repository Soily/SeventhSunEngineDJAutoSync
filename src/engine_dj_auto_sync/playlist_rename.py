"""Reconcile source playlist titles through Engine DJ's own Rename editor."""
import os
from pathlib import Path
import json
import sqlite3
import subprocess
import tempfile

from .core.path_mapper import PosixPathMapper
from .core.playlist_names import remember_bindings
from .engine_import import batch_lock
from .folder_removal import branch_members


def validate_rename(batch, action, *, check_idle=True):
    h = batch.hierarchy()
    if action not in h.rename_actions:
        raise ValueError('Playlist rename plan changed.')
    # Include even malformed or unresolved native membership references in
    # the preflight; a rename never authorizes a track or branch deletion.
    branch_members(batch, h, {r[0] for r in action['branch']})
    if check_idle and not batch.can_submit():
        raise ValueError('Automatic session not idle.')
    return h


def rename_verified(h, action):
    if h.primary.uuid != action['uuid'] or h.root != action['root']:
        return False
    pid = action['id']
    if h.tree.get(pid) != (action['new'], action['parent']):
        return False
    if h.child(action['parent'], action['new']) != pid:
        return False
    expected = [[r[0], action['new'] if r[0] == pid else r[1], r[2], r[3]]
                for r in action['branch']]
    return h.branch_signature(pid) == expected


def windows_rename(batch, action):
    from .removal import guarded_cleanup
    local = os.environ.get('LOCALAPPDATA')
    if not local:
        raise ValueError('Interactive Windows desktop unavailable.')
    script = Path(__file__).parent/'windows'/'RenamePlaylist.ps1'
    with batch_lock(Path(local)/'SeventhSunStudio'/'EngineDJAutoSync'/'native-desktop.lock'):
        h = validate_rename(batch, action)
        with tempfile.TemporaryDirectory() as tmp:
            request = Path(tmp)/'rename.json'
            request.write_text(json.dumps(dict(action, navigation=h.navigation(action['source']),
                                                limit=len(h.tree)*2+50)), encoding='utf-8')
            command = ['powershell.exe','-NoProfile','-STA','-NonInteractive','-ExecutionPolicy','Bypass',
                       '-File',str(script),'-TargetFile',str(request),'-ModeFile',str(batch.state/'mode.json')]
            result = guarded_cleanup(command, batch, {}, getattr(subprocess,'CREATE_NO_WINDOW',0),
                                     group_validator=lambda:validate_rename(batch,action,check_idle=False),
                                     timeout=None)
            detail = (result.stdout+result.stderr).decode('utf-8', 'replace').strip()
            if detail:
                batch.log.info('Windows playlist rename: %s', detail)
            if result.returncode:
                raise RuntimeError(f'Native rename exit {result.returncode}.')


def reconcile_rename(batch, action):
    """No blind replay: each attempt and each verification uses a fresh plan."""
    batch.log.info('Normalizing playlist title: %r -> %r', action['old'], action['new'])
    try:
        if isinstance(batch.mapper, PosixPathMapper):
            from .macos.playlist_rename import deliver
        else:
            deliver = windows_rename
        deliver(batch, action)
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        batch.log.warning('Playlist rename deferred: %s', exc)
    # Even an ambiguous native result may have committed the rename.
    for i in range(6):
        h = batch.hierarchy()
        if rename_verified(h, action):
            # Persist the verified ID even for an empty branch, where no
            # membership remains to infer the source name on the next scan.
            key = tuple(n.casefold() for n in action['source'])
            h.alias_records[key] = (action['id'],action['new'])
            remember_bindings(batch.inventory, h)
            batch.log.info('Verified playlist rename: %r -> %r (ID %s; memberships unchanged)',
                           action['old'], action['new'], action['id'])
            return True
        if i < 5:
            batch.sleep(.5)
    batch.log.warning('Playlist rename not yet confirmed: %r; will recheck.', action['old'])
    return False

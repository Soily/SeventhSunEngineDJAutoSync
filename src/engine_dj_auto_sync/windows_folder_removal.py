"""Windows delivery of the common identity-based folder removal action."""
import os
import json
import tempfile
from pathlib import Path
import subprocess

from .engine_import import batch_lock
from .folder_removal import validate_action
from .removal import guarded_cleanup


def deliver(batch, plan, action):
    local=os.environ.get('LOCALAPPDATA')
    if not local:
        return 'deferred: Interactive Windows desktop unavailable'
    script=Path(__file__).parent/'windows'/'RemoveFolder.ps1'
    payload=dict(action,folder=plan['folder'],source_root=batch.cfg.music_folders[batch.roots.index(plan['source_root'])],
                 limit=len(batch.hierarchy().tree)*2+50, remove_playlist=plan['remove_playlist'],
                 paths=[r['path'] for r in plan['rows']])
    lock_path=Path(local)/'SeventhSunStudio'/'EngineDJAutoSync'/'native-desktop.lock'
    stage=f'acquire native desktop lock ({lock_path})'
    try:
        with batch_lock(lock_path):
            stage='validate folder action'
            validate_action(batch,plan,action,scan=False)
            stage='prepare temporary folder action'
            with tempfile.TemporaryDirectory() as tmp:
                file=Path(tmp)/'folder-action.json'
                file.write_text(json.dumps(payload),encoding='utf-8')
                command=['powershell.exe','-NoProfile','-STA','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(script),
                         '-TargetFile',str(file),'-ModeFile',str(batch.state/'mode.json')]
                stage='execute guarded native folder worker'
                result=guarded_cleanup(command,batch,{},getattr(subprocess,'CREATE_NO_WINDOW',0),
                                      group_validator=lambda:validate_action(batch,plan,action),
                                      timeout=None)
                stage='dispose folder action temporary directory'
            stage='release native desktop lock'
    except subprocess.TimeoutExpired:
        return 'unconfirmed'
    except OSError as exc:
        batch.log.exception('Windows folder removal OS error during %s: errno=%s winerror=%s filename=%r',
                            stage, exc.errno, getattr(exc,'winerror',None), exc.filename)
        return 'deferred: '+str(exc)
    except ValueError as exc:
        return 'deferred: '+str(exc)
    detail=(result.stdout+result.stderr).decode('utf-8','replace').strip()
    if detail:
        batch.log.info('Windows folder removal: %s',detail)
    if "Could not verify menu dismissal" in detail:
        batch.removal_hold = detail
    return 'submitted' if result.returncode==0 else 'deferred: '+detail if result.returncode==10 else 'unconfirmed'

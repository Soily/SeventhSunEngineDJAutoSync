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
    try:
        with batch_lock(Path(local)/'SeventhSunStudio'/'EngineDJAutoSync'/'native-desktop.lock'):
            validate_action(batch,plan,action,scan=False)
            with tempfile.TemporaryDirectory() as tmp:
                file=Path(tmp)/'folder-action.json'
                file.write_text(json.dumps(payload),encoding='utf-8')
                command=['powershell.exe','-NoProfile','-STA','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(script),
                         '-TargetFile',str(file),'-ModeFile',str(batch.state/'mode.json')]
                result=guarded_cleanup(command,batch,{},getattr(subprocess,'CREATE_NO_WINDOW',0),
                                      group_validator=lambda:validate_action(batch,plan,action,check_idle=False),
                                      timeout=None)
    except subprocess.TimeoutExpired:
        return 'unconfirmed'
    except (ValueError,OSError) as exc:
        return 'deferred: '+str(exc)
    detail=(result.stdout+result.stderr).decode('utf-8','replace').strip()
    if detail:
        batch.log.info('Windows folder removal: %s',detail)
    if "Could not verify menu dismissal" in detail:
        batch.removal_hold = detail
    return 'submitted' if result.returncode==0 else 'deferred: '+detail if result.returncode==10 else 'unconfirmed'

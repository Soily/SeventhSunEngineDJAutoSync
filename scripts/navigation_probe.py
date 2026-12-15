"""Read-only navigation probe from the checkout, without building an installer.

Use a local interactive terminal. Pause AutoSync before invoking the probe.
"""
import argparse
from collections import Counter
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.core.engine_library import EngineLibraryReader
from engine_dj_auto_sync.engine_import import batch_lock, native_worker_environment
from engine_dj_auto_sync.navigation_trace import replay


def path_for(playlists, names):
    tree={p.id:(p.title,p.parent_id) for p in playlists}
    counts=Counter(name.casefold() for name,_ in tree.values())
    compact=Counter(''.join(name.split()).casefold() for name,_ in tree.values())
    def full_path(i):
        chain=[]; seen=set()
        while i in tree:
            if i in seen: raise ValueError('Database playlist cycle.')
            seen.add(i); chain.append(i); i=tree[i][1]
        return list(reversed(chain))
    matches=[full_path(i) for i in tree if tree[i][0]==names[-1]]
    matches=[chain for chain in matches if [tree[i][0] for i in chain]==names]
    if len(matches)!=1:
        raise ValueError(f'Expected one exact complete database path, found {len(matches)}: {names!r}')
    path=[]
    for i in matches[0]:
        name=tree[i][0]
        children=[(j,n) for j,(n,parent) in tree.items() if parent==i]
        path.append(dict(id=i,name=name,unique=counts[name.casefold()]==1,
                         space_unique=compact[''.join(name.split()).casefold()]==1,
                         children=[n for _,n in children],unique_children=[n for _,n in children if counts[n.casefold()]==1]))
    path[-1]['catalog']=[[i,n,p] for i,(n,p) in sorted(tree.items())]
    return path



def run_native_probe(command, env, trace_dir, *, creationflags=0):
    """Keep the native worker's console output even with CREATE_NO_WINDOW."""
    trace_dir = Path(trace_dir)
    trace_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=trace_dir,
                                     prefix='probe-', suffix='.log', delete=False) as log:
        print('Native probe log: ' + log.name, flush=True)

        def report(message):
            log.write(message + '\n')
            log.flush()
            print(message, flush=True)

        try:
            with subprocess.Popen(command, env=env, creationflags=creationflags,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as worker:
                for line in worker.stdout:
                    report(line.decode('utf-8', errors='replace').rstrip('\r\n'))
                result = worker.wait()
        except OSError as error:
            report('Native probe launch failed: ' + str(error))
            raise
        report(f'Native probe exit code: {result}')
        return result


def probe(args):
    profile=args.profile.resolve()
    cfg=AppConfig.load(profile/'config.json')
    reader=EngineLibraryReader(cfg.engine_databases[0])
    if cfg.target_database_uuid and reader.information().uuid.lower()!=cfg.target_database_uuid.lower():
        raise ValueError('Primary Engine database UUID differs from configured target.')
    navigation=path_for(reader.playlists(),args.path)
    if cfg.target_playlist_id and cfg.target_playlist_id not in {n['id'] for n in navigation}:
        raise ValueError('Requested path is outside the configured synchronization root.')
    inventory=profile/cfg.inventory_database
    mode_file=inventory.parent/(inventory.name+'.import')/'mode.json'
    def guard():
        if mode_file.exists() and json.loads(mode_file.read_text(encoding='utf-8-sig')).get('mode')!='paused':
            raise ValueError('Pause AutoSync before running the standalone navigation probe.')
    guard()
    os.environ['AUTOSYNC_NAV_TRACE_DIR']=str(profile/'logs'/'navigation-probes')
    print('Navigation only (no import, rename or removal): '+' / '.join(args.path),flush=True)
    print('Recordings: '+os.environ['AUTOSYNC_NAV_TRACE_DIR'],flush=True)
    if sys.platform=='win32':
        # Same runtime and native desktop lock as normal delivery, but source
        # scripts are taken directly from this checkout.
        local=Path(os.environ['LOCALAPPDATA'])/'SeventhSunStudio'/'EngineDJAutoSync'
        with batch_lock(local/'native-desktop.lock'), tempfile.TemporaryDirectory() as tmp:
            request=Path(tmp)/'probe.json'
            target_id = navigation[-1]['id']
            counts = sorted({len(reader.playlist_members(target_id, recursive=recursive))
                             for recursive in (False, True)})
            request.write_text(json.dumps(dict(navigation=navigation,mode_file=str(mode_file) if mode_file.exists() else '',limit=len(navigation[-1]['catalog'])*2+50,footer_counts=counts)),encoding='utf-8')
            # Probe explicitly requires paused mode, unlike a real delivery.
            command = ['powershell.exe','-NoProfile','-STA','-ExecutionPolicy','Bypass',
                       '-File',str(ROOT/'scripts'/'Navigation-Probe.ps1'),'-RequestPath',str(request)]
            return run_native_probe(command, native_worker_environment(),
                                    os.environ['AUTOSYNC_NAV_TRACE_DIR'],
                                    creationflags=subprocess.CREATE_NO_WINDOW)
    if sys.platform=='darwin':
        from engine_dj_auto_sync.macos import removal as ui
        from engine_dj_auto_sync.macos.folder_removal import verify_footer, ActivePlaylistMismatch
        from engine_dj_auto_sync.macos.vision import expand_to
        logging.basicConfig(level=logging.INFO,format='%(message)s')
        with batch_lock(Path.home()/'Library'/'Caches'/'SeventhSunAutoSync-desktop.lock'):
            screen=ui.Screen()
            region=screen.navigation_region()
            name=navigation[-1]['name']
            def confirm():
                try: verify_footer(screen,name)
                except ActivePlaylistMismatch: return False
                return True
            row,view=expand_to(screen.read,screen.verify,lambda p:ui.click(screen.pid,p),region,navigation,
                              confirm_selection=confirm,guard=guard,scroll=lambda p,n:ui.scroll_sidebar(screen.pid,p,n))
            guard(); screen.verify(view); ui.click(screen.pid,row['point']); verify_footer(screen,name)
            print('NAVIGATION PASS: '+name,flush=True)
        return 0
    raise ValueError('Native probe requires Windows or macOS.')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--profile',type=Path)
    p.add_argument('--path',nargs='+')
    p.add_argument('--replay',type=Path)
    args=p.parse_args()
    if args.replay:
        _,row=replay(args.replay)
        print('REPLAY PASS: '+row.text)
        return 0
    if not args.profile or not args.path: p.error('Specify --profile and --path, or --replay.')
    return probe(args)


if __name__=='__main__':
    raise SystemExit(main())

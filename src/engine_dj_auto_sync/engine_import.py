"""Finite, serial native import batch. Engine DJ databases are strictly read-only."""
import argparse
from contextlib import contextmanager
import json
import logging
import ntpath
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time

from .core.config import AppConfig, source_databases
from .core.library_compare import compare, read_engine, read_inventory
from .core.path_mapper import PathMapper, PathMapping
from .core.library_store import LibraryStore
from .core.music_monitor import MusicMonitor


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()


@contextmanager
def batch_lock(path):
    """OS releases the lock on process exit; never unlink the lock file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as f:
        if f.tell() == 0:
            f.write(b'0'); f.flush()
        f.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            f.seek(0)
            if os.name == 'nt':
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_UN)


def inside(path, root):
    return path == root or path.startswith(root.rstrip('\\') + '\\')


def source_candidates(path, mapper):
    """Prefer configured Engine-visible aliases, then the inventory path itself."""
    canonical = mapper.comparison_key(path)
    seen = set()
    for mapping in mapper.mappings:
        target = ntpath.normpath(mapping.target)
        if inside(canonical, ntpath.normcase(target)):
            relative = ntpath.relpath(mapper.map_path(path), target)
            candidate = ntpath.normpath(ntpath.join(mapping.source, relative))
            if mapper.comparison_key(candidate) == canonical and ntpath.normcase(candidate) not in seen:
                seen.add(ntpath.normcase(candidate))
                yield candidate
    if ntpath.normcase(ntpath.normpath(path)) not in seen:
        yield path


def select_source(item, mapper, stat=os.stat):
    for candidate in source_candidates(item['path'], mapper):
        try:
            info = stat(candidate)
            import stat as statmod
            if statmod.S_ISREG(info.st_mode) and info.st_size == item['size'] and info.st_size > 0:
                return candidate
        except OSError:
            continue
    raise OSError(f'No accessible unchanged source file: {item["path"]}')


def check_target(cfg, primary):
    if cfg.target_playlist_id is not None and (
        primary.uuid.lower() != cfg.target_database_uuid.lower()
        or primary.playlist_ids != [cfg.target_playlist_id]
        or primary.tree[cfg.target_playlist_id][0] != cfg.target_playlist
    ):
        raise ValueError('Target playlist or library changed. Select the playlist again.')


class ImportBatch:
    def __init__(self, cfg, inventory, state, logger, deliver, *, sleep=time.sleep, can_submit=lambda: True):
        self.cfg, self.inventory, self.state = cfg, Path(inventory), Path(state)
        self.log, self.deliver, self.sleep = logger, deliver, sleep
        self.can_submit = can_submit
        self.mapper = PathMapper([PathMapping(**m) for m in cfg.path_mappings])
        self.roots = [self.mapper.comparison_key(r) for r in cfg.music_folders]
        if not self.roots or not cfg.engine_databases or not cfg.target_playlist.strip():
            raise ValueError('Configure music_folders, engine_databases and target_playlist.')
        if any(not ntpath.isabs(r) or not ntpath.splitdrive(r)[0] for r in cfg.music_folders):
            raise ValueError('Music folders must be absolute Windows paths.')
        self.request = self.state / 'request.json'
        self.binding = dict(playlist=cfg.target_playlist, engine_databases=[ntpath.normcase(ntpath.normpath(p)) for p in cfg.engine_databases], inventory=str(self.inventory.resolve()), roots=self.roots,
                            mappings=cfg.path_mappings)

    def snapshot(self):
        inventory = read_inventory(self.inventory)
        inventory = [r for r in inventory if any(inside(self.mapper.comparison_key(r[0]), root) for root in self.roots)]
        paths = source_databases(self.cfg.engine_databases, self.cfg.music_folders)
        if paths != getattr(self, '_paths', self.cfg.engine_databases):
            self.log.info('Engine database search order: %s', paths)
        self._paths = paths
        snaps = [read_engine(p, self.mapper, self.cfg.target_playlist if i == 0 else '', self.cfg.target_playlist_id if i == 0 else -1)
                 for i,p in enumerate(paths)]
        check_target(self.cfg, snaps[0])
        counts, queue = compare(inventory, snaps, self.mapper, self.cfg.music_folders)
        return inventory, snaps, counts, queue

    def verified(self, item, inventory, snaps):
        key = self.mapper.comparison_key(item['path'])
        rows = [r for r in inventory if self.mapper.comparison_key(r[0]) == key]
        tracks = [t for s in snaps for t in s.tracks if t.path == key]
        return (len(rows) == 1 and rows[0][1:] == (item['size'], 'ready') and len(tracks) == 1
                and tracks[0].available and tracks[0].size == item['size']
                and tracks[0].identity in snaps[0].members)

    def run(self, limit, retry_unconfirmed=False):
        if not self.cfg.auto_import:
            self.log.info('Automatic import disabled in configuration.'); return 0
        completed = 0
        with batch_lock(self.state / 'batch.lock'):
            while completed < limit:
                inventory, snaps, counts, queue = self.snapshot()
                candidates = [i for i in queue if i['action'] == 'IMPORT_CANDIDATE']
                self.log.info('Comparison: %d missing tracks, %d missing memberships', counts['not_imported'], counts['not_in_playlist'])
                if self.request.exists():
                    item = json.loads(self.request.read_text(encoding='utf-8'))
                    if item['binding'] != self.binding or item['database_uuid'] != snaps[0].uuid or item['playlist_id'] != snaps[0].playlist_ids[0]:
                        raise ValueError('Pending request belongs to a different configuration or target; retained.')
                    if self.verified(item, inventory, snaps):
                        self.log.info('Verified pending import: %s', item['path']); self.request.unlink(); completed += 1; continue
                    match = [c for c in candidates if self.mapper.comparison_key(c['path']) == self.mapper.comparison_key(item['path']) and c['size'] == item['size']]
                    if len(match) != 1:
                        raise ValueError('Pending track changed or exists without confirmed membership; retained.')
                    if item['phase'] == 'submitted' and not retry_unconfirmed:
                        self.log.warning('Unconfirmed delivery retained; recheck later. Explicit --retry-unconfirmed permits a new attempt only if still missing.'); return 2
                    retry_unconfirmed = False
                else:
                    if not candidates:
                        self.log.info('No missing tracks. Existing tracks without membership: %d (not modified).', counts['not_in_playlist']); return 0
                    item = dict(candidates[0], binding=self.binding, database_uuid=snaps[0].uuid, playlist_id=snaps[0].playlist_ids[0], playlist=self.cfg.target_playlist, phase='prepared')
                if not self.can_submit():
                    self.log.info('Import deferred before submission.')
                    return 0
                if item['phase'] != 'submitted':
                    item['phase'] = 'prepared'
                    atomic_json(self.request, item)
                item['music_file'] = select_source(item, self.mapper)
                if not self.can_submit():
                    self.log.info('Import deferred; request retained.')
                    return 0
                item['phase'] = 'submitted'
                atomic_json(self.request, item)
                self.log.info('Submitting %s to %s', item['music_file'], item['playlist'])
                code = self.deliver(self.request)
                if code == 10:  # worker explicitly failed before entering native drag/drop
                    item['phase'] = 'prepared'; atomic_json(self.request, item)
                    self.log.warning('Preflight failed; request retained for retry.'); return 2
                # Even a failed/ambiguous native delivery may have reached Engine DJ.
                for attempt in range(7):
                    inv, ss, _, _ = self.snapshot()
                    if ss[0].uuid != item['database_uuid'] or ss[0].playlist_ids[0] != item['playlist_id']:
                        raise ValueError('Engine target changed during delivery; request retained.')
                    if self.verified(item, inv, ss):
                        self.request.unlink(); completed += 1
                        self.log.info('SUCCESS: database verified: %s', item['path']); break
                    if attempt < 6: self.sleep(5)
                else:
                    self.log.warning('Delivery not confirmed (worker exit %s); request retained.', code); return 2
            self.log.info('Batch complete: %d verified imports.', completed)
            return 0


def native_worker_environment():
    import sys
    exe = Path(sys.executable)
    if exe.name.lower() == 'pythonw.exe':
        exe = exe.with_name('python.exe')
    return dict(os.environ, AUTOSYNC_NAV_PYTHON=str(exe))


def native_delivery(logger):
    def deliver(request):
        script = Path(__file__).parent / 'windows' / 'ImportTrack.ps1'
        # Mouse and foreground state are shared even when inventories differ.
        local = os.environ.get('LOCALAPPDATA')
        if not local:
            logger.warning('Local Windows application data directory unavailable.')
            return 10
        entered = False
        try:
            with batch_lock(Path(local) / 'SeventhSunStudio' / 'EngineDJAutoSync' / 'native-desktop.lock'):
                entered = True
                result = subprocess.run(['powershell.exe','-NoProfile','-STA','-ExecutionPolicy','Bypass','-File',str(script),'-RequestPath',str(request)],
                                        capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), env=native_worker_environment())
        except OSError as error:
            logger.warning('Native worker could not start or desktop is busy: %s', error)
            return 11 if entered else 10
        for line in (result.stdout + result.stderr).decode('utf-8', errors='replace').splitlines():
            logger.info('Native worker: %s', line)
        return result.returncode
    return deliver


def main(argv=None):
    p = argparse.ArgumentParser(description='Native Engine DJ import batch (interactive Windows desktop required)')
    p.add_argument('--config', type=Path, default=Path('config.json'))
    p.add_argument('--database', type=Path, help='Override configured inventory_database')
    p.add_argument('--limit', type=int, help='Override configured import_batch_size')
    p.add_argument('--scan', action='store_true', help='Refresh inventory before importing')
    p.add_argument('--retry-unconfirmed', action='store_true', help='Retry a still-missing unconfirmed delivery after database recheck')
    args = p.parse_args(argv)
    if args.limit is not None and args.limit < 1: p.error('--limit must be positive')
    if os.name != 'nt': p.error('Native import requires Windows.')
    from .core.logging_setup import setup_logging
    logger = setup_logging(Path('logs'))
    try:
        cfg = AppConfig.load(args.config)
        args.database = args.database or Path(cfg.inventory_database)
        args.limit = args.limit if args.limit is not None else cfg.import_batch_size
        if not cfg.auto_import:
            logger.info('Automatic import disabled in configuration.'); return 0
        state = args.database.resolve().parent / (args.database.name + '.import')
        if args.scan:
            if MusicMonitor(cfg, LibraryStore(args.database), logger).scan_once().skipped:
                raise OSError('Inventory scan failed; no imports submitted.')
        from .sync_service import RuntimeState
        from .windows_desktop import desktop_ready
        runtime = RuntimeState(args.database, cfg.startup_mode)
        def permitted():
            # Explicit finite import remains available for legacy configurations.
            return (not runtime.mode_path.exists() or runtime.mode() == 'automatic') and desktop_ready()
        from .hierarchy_import import HierarchyBatch
        return HierarchyBatch(cfg, args.database, state, logger, native_delivery(logger),
                           can_submit=permitted).run(args.limit, args.retry_unconfirmed)
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError) as e:
        logger.error('Import stopped: %s', e); return 1


if __name__ == '__main__':
    raise SystemExit(main())

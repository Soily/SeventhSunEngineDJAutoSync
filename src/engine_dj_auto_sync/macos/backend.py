"""Local macOS delivery using the common hierarchy transaction and verifier."""
import ctypes
from functools import lru_cache
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from ..core.path_mapper import PosixPathMapper
from ..hierarchy_import import HierarchyBatch, validate_source
from ..local_preview import local_hierarchy
from .vision import label_key, target
from .activity import activity_idle_seconds


DRAG_WORKER = ('-m', 'engine_dj_auto_sync.macos.drag')


@lru_cache(maxsize=1)
def _desktop():
    api = ctypes.CDLL('/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices')
    api.AXIsProcessTrusted.restype = ctypes.c_bool
    api.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
    api.CGPreflightListenEventAccess.argtypes = []
    api.CGPreflightListenEventAccess.restype = ctypes.c_bool
    return api


def desktop_block_reason(idle_seconds):
    if os.getenv('SSH_CONNECTION') or os.getenv('SSH_TTY'):
        return 'Start AutoSync from Terminal on the Mac desktop for automatic imports.'
    try:
        api = _desktop()
        if not api.AXIsProcessTrusted():
            return 'Accessibility permission required for the local AutoSync session.'
        if not api.CGPreflightScreenCaptureAccess():
            return 'Screen Recording permission required for the local AutoSync session.'
        if not api.CGPreflightListenEventAccess():
            return 'Input Monitoring permission required for AutoSync in macOS Privacy & Security. Quit & Reopen after granting it.'
        elapsed = activity_idle_seconds()
        if elapsed < idle_seconds:
            return (f'Recent keyboard or mouse input; import deferred. '
                    f'Idle {elapsed:.3f}s, required {idle_seconds}s.')
    except (AttributeError, OSError, RuntimeError) as exc:
        return f'Cannot check Mac desktop: {exc}'
    return None


def drop(path, pid, point, region, digest, log):
    # A separate process owns the short-lived QApplication on its main thread.
    result = subprocess.run(
        [sys.executable, *DRAG_WORKER, path, str(pid),
         str(point[0]), str(point[1]), *map(str, region), digest], capture_output=True, text=True, timeout=30)
    log.info('Mac drag worker (%s): %s', result.returncode,
             (result.stdout + result.stderr).strip())
    return result.returncode


class MacHierarchyBatch(HierarchyBatch):
    verification_interval = .5
    supports_removal = True

    def __init__(self, cfg, inventory, state, logger, can_submit):
        self.cfg, self.inventory, self.state = cfg, Path(inventory), Path(state)
        self.log, self.can_submit, self.sleep = logger, can_submit, time.sleep
        self.mapper = PosixPathMapper()
        self.roots = [self.mapper.comparison_key(r) for r in cfg.music_folders]
        self.legacy_request = self.state / 'request.json'
        self.request = self.state / 'hierarchy-request.json'
        self.binding = dict(playlist=cfg.target_playlist,
                            engine_databases=[str(Path(p).absolute()) for p in cfg.engine_databases],
                            inventory=str(self.inventory.resolve()),
                            roots=self.roots,
                            mappings=cfg.path_mappings, source_playlist_paths=cfg.source_playlist_paths)
        self.detail = ''

    def snapshot(self):
        raise ValueError('Legacy flat import pending. Review the inventory before macOS delivery.')

    def hierarchy(self):
        return local_hierarchy(self.cfg, self.inventory)

    def defer(self, reason):
        self.detail = str(reason)
        self.log.warning('Mac preflight: %s', self.detail)
        return 10

    def deliver(self, request):
        item = json.loads(request.read_text(encoding='utf-8'))
        name = item['playlist']
        try:
            if not item['navigation'][-1]['unique']:
                return self.defer(f'Ambiguous playlist: {name}')
            def guard():
                if not self.can_submit():
                    raise ValueError('Mode changed or recent input during navigation.')
            pid, point, region, digest = target(name, item['navigation'], guard=guard)
            h = self.hierarchy()
            if (h.library_ids != item['checked_libraries'] or h.root != item['root_id']
                    or h.resolve(item['target']) != item['target_id']
                    or h.navigation(item['target']) != item['navigation']
                    or sum(count for title, count in h.title_counts.items()
                           if label_key(title) == label_key(name)) != 1):
                return self.defer('Playlist identity changed or ambiguous.')
            if not any(all(action[k] == item[k] for k in ('kind', 'path', 'rows', 'target'))
                       for action in h.plan()[1]):
                return self.defer('Import plan changed during recognition.')
            if item['new_keys'] != [r['key'] for r in item['rows'] if not h.index.get(r['key'])]:
                return self.defer('Track inventory changed during recognition.')
            path = validate_source(item, self.mapper, self.inventory, self.cfg)
            if not self.can_submit():
                return self.defer('Mode changed or recent input before drag.')
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            return self.defer(exc)
        self.log.info('Mac target %s at %s', name, point)
        try:
            code = drop(path, pid, point, region, digest, self.log)
            if code == 10:
                return self.defer('Engine DJ sidebar changed before drag.')
            return code
        except (OSError, subprocess.SubprocessError) as exc:
            # Delivery may already have reached Engine. Never classify as preflight.
            self.log.warning('Mac worker interrupted: %s', exc)
            return 1

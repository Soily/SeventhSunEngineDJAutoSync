"""Continuous orchestration of the validated scanner and native import batch."""
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sqlite3
import sys
from threading import Event
import time

from .core.library_store import LibraryStore
from .core.music_monitor import MusicMonitor
from .engine_import import atomic_json, batch_lock, native_delivery
from .hierarchy_import import HierarchyBatch
from .platform_backend import desktop_block_reason

MODES = ('automatic', 'performance', 'paused')


class RuntimeState:
    def __init__(self, database, startup_mode):
        database = Path(database).resolve()
        self.directory = database.parent / (database.name + '.import')
        self.mode_path = self.directory / 'mode.json'
        self.status_path = self.directory / 'sync-status.json'
        self.startup_mode = startup_mode
        self._latest = None
        self._write_failed = False

    def mode(self):
        try:
            value = json.loads(self.mode_path.read_text(encoding='utf-8'))['mode']
            return value if value in MODES else 'paused'
        except FileNotFoundError:
            return self.startup_mode
        except (OSError, ValueError, KeyError, TypeError):
            return 'paused'  # fail safe if operational state is unreadable

    def set_mode(self, mode):
        if mode not in MODES:
            raise ValueError('Invalid mode')
        atomic_json(self.mode_path, {'mode': mode})

    def status(self):
        # The dashboard shares the worker object. Avoid opening its status file
        # while Windows is replacing it. Separate CLI readers still use disk.
        if self._latest is not None:
            return self._latest.copy()
        try:
            value = json.loads(self.status_path.read_text(encoding='utf-8'))
            return value if isinstance(value, dict) else {'state': 'unknown'}
        except (OSError, ValueError):
            return {'state': 'not started'}

    def publish(self, state, detail='', counts=None):
        snapshot = dict(state=state, detail=detail, mode=self.mode(),
                        updated_utc=datetime.now(timezone.utc).isoformat(),
                        inventory=dict(counts or {}))
        self._latest = snapshot
        # Only the informational snapshot is best effort. Commands, mode and
        # pending import records must still fail closed if persistence fails.
        for delay in (0, .025, .075, .15):
            if delay:
                time.sleep(delay)
            try:
                atomic_json(self.status_path, snapshot)
            except PermissionError as exc:
                failure = str(exc)
                continue
            if self._write_failed:
                logging.getLogger('engine_dj_auto_sync').info('Status file available again.')
            self._write_failed = False
            return
        if not self._write_failed:
            logging.getLogger('engine_dj_auto_sync').warning('Status file unavailable: %s', failure)
        self._write_failed = True
        self._latest = dict(snapshot, detail='Status file unavailable. ' + detail)



class SyncService:
    def __init__(self, config, database, logger, *, monitor=None, batch_factory=None, ready=None):
        self.config, self.database, self.log = config, Path(database), logger
        self.runtime = RuntimeState(database, config.startup_mode)
        self.monitor = monitor or MusicMonitor(config, LibraryStore(self.database), logger)
        self.stop_event, self.wake_event, self.retry_event = Event(), Event(), Event()
        self.on_change = lambda: None
        self.removal_hold = None
        self._last_removal_reason = None
        self.block_reason = (lambda: None if ready() else 'Interactive desktop unavailable or recent input.') if ready is not None else (lambda: desktop_block_reason(config.minimum_idle_seconds))
        self.ready = lambda: self.block_reason() is None
        self.batch_factory = batch_factory or self.native_batch

    def native_batch(self):
        if sys.platform == 'darwin':
            from .macos.backend import MacHierarchyBatch
            return MacHierarchyBatch(self.config, self.database, self.runtime.directory,
                                     self.log, self.can_submit)
        return HierarchyBatch(self.config, self.database, self.runtime.directory,
                              self.log, native_delivery(self.log), can_submit=self.can_submit)

    def can_submit(self):
        # Keep the existing submission conditions and their short-circuit order,
        # but record the actual condition that rejected this operation.
        if self.stop_event.is_set():
            reason = 'Service stopping.'
        elif not self.config.auto_import:
            reason = 'Automatic import disabled.'
        else:
            mode = self.runtime.mode()
            reason = f'Current mode: {mode}.' if mode != 'automatic' else self.block_reason()
        if reason is not None:
            self.log.info('Submission deferred: %s', reason)
            return False
        return True

    def cycle(self):
        if self.stop_event.is_set():
            return
        if self.runtime.mode() == 'paused':
            self.runtime.publish('paused', 'Monitoring and import paused.')
            return
        self.runtime.publish('scanning')
        changes = self.monitor.scan_once()
        counts = self.monitor.store.status()
        if changes.skipped:
            self.runtime.publish('waiting', 'Incomplete source scan; inventory preserved.', counts)
            return
        if self.stop_event.is_set() or self.runtime.mode() == 'paused':
            self.runtime.publish('paused', 'No new import started.', counts)
            return
        if self.runtime.mode() == 'performance' or not self.config.auto_import:
            self.runtime.publish('monitoring', 'Import disabled; inventory monitored.', counts)
            return
        reason = self.block_reason()
        if reason:
            self.log.info('Import deferred: %s', reason)
            self.runtime.publish('waiting', reason, counts)
            return
        self.runtime.publish('importing', 'Import/check in progress; wait for completion before DJ performance.', counts)
        retry = self.retry_event.is_set()
        self.retry_event.clear()
        batch = self.batch_factory()
        started = time.monotonic()
        code = batch.run(self.config.import_batch_size, retry_unconfirmed=retry)
        store = self.monitor.store
        if isinstance(store, LibraryStore):
            store.activity('Reconcile', 'Deferred' if code else 'Check complete', time.monotonic()-started)
        if (not code and isinstance(store, LibraryStore) and isinstance(batch, HierarchyBatch)
                and getattr(batch, 'supports_removal', True) and self.config.remove_missing
                and self.runtime.mode() == 'automatic'):
            from .removal import refresh_managed_scope
            refresh_managed_scope(batch, store)
            # Registration can discover missing records during this very cycle.
            counts = store.status()
        verified = 0
        if (not code and getattr(batch, 'supports_removal', True) and self.config.remove_missing
                and (counts.get('managed_missing') or (isinstance(store, LibraryStore) and store.cleanup_pending()))
                and self.can_submit()):
            if self.removal_hold:
                self.runtime.publish('waiting', self.removal_hold, counts)
                return
            from .removal import reconcile
            self.runtime.publish('removing', 'Checking managed missing tracks.', counts)
            before = counts['managed_missing']
            reason = reconcile(batch, store)
            if getattr(batch, 'removal_hold', None):
                self.removal_hold = 'Removal paused. Imports remain enabled. Close menu, then Run cycle now. ' + batch.removal_hold
                reason = self.removal_hold
            counts = store.status()
            verified = before - counts['managed_missing']
            if reason:
                if reason != self._last_removal_reason:
                    self.log.info('Removal pending: %s', reason)
                self._last_removal_reason = reason
                self.runtime.publish('waiting', reason, counts)
                return
            self._last_removal_reason = None
        if verified > 0:
            self.runtime.publish('idle', f'Removal or playlist absence verified for {verified} managed track(s).', counts)
            return
        if code:
            detail = getattr(batch, 'detail', None)
            if not isinstance(detail, str) or not detail:
                detail = 'Import deferred or unconfirmed; will recheck.'
            self.runtime.publish('waiting', detail, counts)
        else:
            self.runtime.publish('idle', 'Cycle complete; no native import running.', counts)

    def run(self, prepare=None):
        # One continuous worker per inventory. Finite imports also share the batch lock.
        with batch_lock(self.runtime.directory / 'watch.lock'):
            if prepare:
                prepare(self.config, self.log)
            if not self.runtime.mode_path.exists():
                self.runtime.set_mode(self.config.startup_mode)
            self.log.info('Continuous AutoSync started (%s).', self.runtime.mode())
            try:
                while not self.stop_event.is_set():
                    self.wake_event.clear()
                    mode = self.runtime.mode()
                    try:
                        self.cycle()
                    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError) as error:
                        self.log.warning('Sync cycle deferred: %s', error)
                        try:
                            self.runtime.publish('waiting', str(error))
                        except OSError as status_error:
                            self.log.warning('Status unavailable: %s', status_error)
                    self.on_change()
                    # Fixed delay AFTER the complete synchronous cycle, including
                    # native navigation, delivery and database verification.
                    # No missed ticks to catch up after a long operation.
                    deadline = time.monotonic() + self.config.scan_interval_seconds
                    while not self.stop_event.is_set() and time.monotonic() < deadline:
                        if self.wake_event.wait(min(1, max(0, deadline - time.monotonic()))) or self.runtime.mode() != mode:
                            break
            except KeyboardInterrupt:
                self.stop()
            finally:
                self.runtime.publish('stopped', 'No continuous import running.')
                self.log.info('Continuous AutoSync stopped.')

    def stop(self):
        self.stop_event.set()
        self.wake_event.set()

    def run_now(self):
        self.removal_hold = None
        self.wake_event.set()

    def set_mode(self, mode):
        self.removal_hold = None
        if mode != 'automatic':
            self.retry_event.clear()
        self.runtime.set_mode(mode)
        self.wake_event.set()

    def retry_unconfirmed(self):
        if self.runtime.mode() != 'automatic':
            raise ValueError('Select Automatic Sync first.')
        self.retry_event.set()
        self.wake_event.set()

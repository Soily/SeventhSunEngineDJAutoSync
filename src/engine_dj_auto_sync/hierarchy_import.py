"""Hierarchy-aware native delivery and durable reconciliation."""
import json
import ntpath
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from .core.hierarchy import Hierarchy
from .core.library_store import LibraryStore
from .core.playlist_names import read_bindings, remember_bindings
from .engine_import import ImportBatch, atomic_json, batch_lock, select_source, source_candidates


def validate_source(action, mapper, inventory, cfg):
    """Check actual files against stable inventory, not merely the folder name."""
    with closing(sqlite3.connect(Path(inventory).absolute().as_uri()+'?mode=ro', uri=True, timeout=5)) as db:
        stable = {mapper.comparison_key(p):(size,mtime) for p,size,mtime in db.execute("SELECT path,size,modified_ns FROM music_files WHERE status='ready'")}
    expected={r['key']:stable.get(r['key']) for r in action['rows']}
    if any(v is None or v[0] != r['size'] for r,v in ((r,expected[r['key']]) for r in action['rows'])):
        raise OSError('Source inventory changed; rescan before import.')
    if action['kind']=='file':
        path=select_source(action['rows'][0],mapper)
        info=os.stat(path)
        if (info.st_size,info.st_mtime_ns)!=next(iter(expected.values())): raise OSError('Source modified since stability scan.')
        return path
    # Native folder imports are recursive. Only deliver a complete stable subtree.
    if not cfg.recursive: raise ValueError('Folder delivery requires recursive inventory.')
    audio={e.lower() for e in cfg.audio_extensions}
    # Detect common Engine-supported audio formats even when excluded by configuration.
    audio.update(('.mp3','.flac','.wav','.aiff','.aif','.m4a','.aac','.ogg','.opus','.alac','.mp4','.wma','.m4p'))
    for path in source_candidates(action['path'],mapper):
        try:
            if not os.path.isdir(path): continue
            actual={}
            def failed(error): raise error
            for directory,dirs,files in os.walk(path, onerror=failed, followlinks=False):
                for name in dirs+files:
                    p=os.path.join(directory,name)
                    if os.path.islink(p) or getattr(os.lstat(p),'st_file_attributes',0)&0x400:
                        raise OSError(f'Linked subtree entry cannot be validated: {p}')
                for name in files:
                    p=os.path.join(directory,name)
                    if ntpath.splitext(name)[1].lower() in audio:
                        info=os.stat(p); actual[mapper.comparison_key(p)]=(info.st_size,info.st_mtime_ns)
            if actual==expected: return path
        except OSError:
            continue
    raise OSError(f'Folder contents do not match stable inventory: {action["path"]}')


class HierarchyBatch(ImportBatch):
    verification_interval = 5

    def remember_verified(self, item, hierarchy):
        # Older requests and pre-existing tracks confer no ownership.
        new_keys = set(item.get('new_keys', ()))
        records = []
        for row in item['rows']:
            if row['key'] in new_keys:
                uuid, track_id = hierarchy.index[row['key']][0].identity
                # Never infer ownership from a database first seen after delivery.
                if uuid in item.get('checked_libraries', [hierarchy.primary.uuid.lower()]):
                    records.append((LibraryStore.path_key(row['path']), uuid, track_id,
                                    hierarchy.root, row['root']))
        if records:
            LibraryStore(self.inventory).record_imports(records, hierarchy.primary.uuid.lower())
        LibraryStore(self.inventory).activity('Verified import', f"{len(item['rows'])} memberships • {len(records)} new managed tracks")


    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.legacy_request=self.request
        self.request=self.state/'hierarchy-request.json'
        self.binding['source_playlist_paths']=self.cfg.source_playlist_paths

    def hierarchy(self):
        inv,snaps,_,_=self.snapshot()
        return Hierarchy(self.cfg,self.mapper,inv,snaps,
                         read_bindings(self.inventory, snaps[0].uuid, snaps[0].playlist_ids[0]))

    def rename_playlist(self, action):
        from .playlist_rename import reconcile_rename
        return reconcile_rename(self, action)

    def run(self,limit,retry_unconfirmed=False):
        if not self.cfg.auto_import: return 0
        completed=0
        attempted_names = set()
        with batch_lock(self.state/'batch.lock'):
            if self.legacy_request.exists():
                inv,ss,_,_=self.snapshot()
                old=json.loads(self.legacy_request.read_text(encoding='utf-8'))
                if old.get('database_uuid')!=ss[0].uuid or old.get('playlist_id')!=ss[0].playlist_ids[0] or not self.verified(old,inv,ss):
                    raise ValueError('Previous flat-import request is unconfirmed; retained for review.')
                self.legacy_request.unlink()
            while completed<limit:
                h=self.hierarchy(); counts,actions=h.plan()
                self.log.info('Hierarchy: %s',counts)
                if self.request.exists():
                    item=json.loads(self.request.read_text(encoding='utf-8'))
                    prior = item['binding']
                    old_paths = prior['engine_databases']
                    # Extra read-only libraries may confirm a delivery, never authorize replay.
                    confirmed_rows = [r for r in item['rows'] if h.verified(r)]
                    verified = bool(item['rows']) and len(confirmed_rows) == len(item['rows'])
                    compatible = (old_paths and self.binding['engine_databases'][:len(old_paths)] == old_paths
                                  and prior == dict(self.binding, engine_databases=old_paths))
                    if (item['database_uuid'] != h.primary.uuid or item['root_id'] != h.root
                            or (prior != self.binding and not (compatible and verified))):
                        raise ValueError('Pending hierarchy request belongs to another configuration; retained.')
                    if verified:
                        self.remember_verified(item, h)
                        self.request.unlink(); completed+=len(item['rows']); self.log.info('SUCCESS: pending hierarchy delivery verified.'); continue
                    if item['phase'] == 'submitted':
                        confirmed_keys = {r['key'] for r in confirmed_rows}
                        new_keys = set(item.get(
                            'new_keys', [r['key'] for r in item['rows']]
                        ))

                        unresolved = [
                            key for key in new_keys
                            if key not in confirmed_keys and h.index.get(key)
                        ]

                        if unresolved and not retry_unconfirmed:
                            self.log.warning(
                                'Import recovery requires ownership reconciliation: '
                                '%d newly observed tracks without verified membership.',
                                len(unresolved)
                            )
                            return 2

                        if confirmed_rows:
                            self.remember_verified(
                                dict(item, rows=confirmed_rows), h
                            )

                        self.log.info(
                            'Recovering unconfirmed hierarchy delivery: '
                            '%d/%d memberships verified; replanning.',
                            len(confirmed_rows), len(item['rows'])
                        )

                    # Replan from the current inventory and Engine database.
                    # Never replay the original folder request blindly.
                    retry_unconfirmed = False
                    self.request.unlink()
                remember_bindings(self.inventory, h)
                # Name reconciliation is independent of import ownership. A
                # failed rename is retried in a later cycle, not used to block
                # unrelated source folders or replay a folder import.
                rename = next((r for r in h.rename_actions if r['id'] not in attempted_names), None)
                if rename is not None and self.can_submit():
                    attempted_names.add(rename['id'])
                    self.rename_playlist(rename)
                    # Even an uncertain native result may have changed the DB.
                    continue
                if not actions:
                    self.log.info('No actionable hierarchy imports.'); return 0
                if not self.can_submit(): return 0
                item=actions[0]
                item.update(binding=self.binding,database_uuid=h.primary.uuid,root_id=h.root,
                            playlist=item['navigation'][-1]['name'],target_id=h.resolve(item['target']),phase='prepared',navigation_limit=len(h.tree)*2+50)
                item['music_file']=validate_source(item,self.mapper,self.inventory,self.cfg)
                # Check that the selected action is still needed and the target has not changed.
                fresh=self.hierarchy(); _,new_actions=fresh.plan()
                matches=[a for a in new_actions if a['kind']==item['kind'] and self.mapper.comparison_key(a['path'])==self.mapper.comparison_key(item['path']) and a['target']==item['target'] and a['rows']==item['rows']]
                if fresh.primary.uuid!=item['database_uuid'] or fresh.resolve(item['target'])!=item['target_id'] or len(matches)!=1:
                    self.log.info('Hierarchy changed before submission; replanning.'); return 0
                if not self.can_submit(): return 0
                item['navigation']=matches[0]['navigation']
                item['checked_libraries'] = fresh.library_ids
                item['new_keys'] = [r['key'] for r in item['rows'] if not fresh.index.get(r['key'])]
                item['phase']='submitted'; atomic_json(self.request,item)
                self.log.info('Submitting %s %s to %s',item['kind'],item['music_file'],' / '.join(n['name'] for n in item['navigation']))
                code=self.deliver(self.request)
                if code==10:
                    item['phase']='prepared'; atomic_json(self.request,item)
                    self.log.warning('Hierarchy preflight failed; request retained for retry.'); return 2
                # Folder import can take longer. A confirmed directory can contain more than a batch limit.
                for attempt in range(25 if item['kind']=='folder' else 7):
                    fresh=self.hierarchy()
                    if fresh.primary.uuid!=item['database_uuid'] or fresh.root!=item['root_id'] or fresh.resolve(item['target'])!=item['target_id']:
                        raise ValueError('Target changed during delivery; request retained.')
                    if all(fresh.verified(r) for r in item['rows']):
                        self.remember_verified(item, fresh)
                        self.request.unlink(); completed+=len(item['rows']); self.log.info('SUCCESS: hierarchy and %d direct memberships verified: %s',len(item['rows']),item['path']); break
                    if attempt < (24 if item['kind']=='folder' else 6): self.sleep(self.verification_interval)
                else:
                    self.log.warning('Hierarchy delivery unconfirmed (exit %s); request retained.',code); return 2
            self.log.info('Hierarchy batch complete: %d verified tracks/assignments.',completed)
            return 0

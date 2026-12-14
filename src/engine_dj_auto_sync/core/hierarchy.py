"""Plan native imports from the physical tree; never write to Engine DJ."""
from collections import defaultdict, Counter
from .playlist_names import normalize_playlist_name, collision_name, is_normalized_alias


def within(key, root, sep='\\'):
    return key == root or key.startswith(root.rstrip(sep) + sep)


class Hierarchy:
    def __init__(self, cfg, mapper, inventory, snapshots, bindings=None):
        self.cfg, self.mapper = cfg, mapper
        self.primary = snapshots[0]
        self.library_ids = [s.uuid.lower() for s in snapshots]
        if len(self.primary.playlist_ids) != 1:
            raise ValueError('Expected one configured target playlist.')
        self.root = self.primary.playlist_ids[0]
        self.tree = self.primary.tree
        self.children = defaultdict(dict)
        for pid, (name, parent) in self.tree.items():
            self.children[parent].setdefault(name.casefold(), []).append(pid)
        self.title_counts = Counter(name.casefold() for name,_ in self.tree.values())
        self.ocr_counts = Counter(''.join(name.split()).casefold() for name, _ in self.tree.values())
        self.navigation_cache = {}
        self.index = defaultdict(list)
        for snap in snapshots:
            for t in snap.tracks:
                self.index[t.path].append(t)
        self.roots = sorted({mapper.comparison_key(r): r for r in cfg.music_folders}.items(), key=lambda p: -len(p[0]))
        prefixes = {mapper.comparison_key(k): v for k,v in cfg.source_playlist_paths.items()}
        if set(prefixes) - {k for k,_ in self.roots}:
            raise ValueError('source_playlist_paths contains a folder not configured in music_folders.')
        self.base = {}
        self.source_nodes = {}
        self.source_aliases = {}
        self.blocked_names = set()
        self.rename_actions = []
        self.alias_records = {}
        self.bindings = bindings or {}
        for key, _ in self.roots:
            prefix = tuple(prefixes.get(key, []))
            if self.resolve(prefix) is None:
                raise ValueError(f'Configured source playlist path does not exist: {prefix}')
            self.base[key] = prefix
        # Normal libraries need no additional per-directory path index.
        inventory = list(inventory)
        needs_names = any(normalize_playlist_name(mapper.paths.dirname(p)) != mapper.paths.dirname(p)
                          for p,_,_ in inventory)
        self.rows = {}
        self.groups = defaultdict(list)
        for path,size,status in inventory:
            key = mapper.comparison_key(path)
            if key in self.rows: raise ValueError(f'Duplicate canonical inventory path: {path}')
            for root,_ in self.roots:
                if key != root and within(key,root,mapper.paths.sep):
                    # Use original case in display labels and physical paths.
                    rel = mapper.paths.relpath(mapper.map_path(path),root)
                    folders = tuple(mapper.paths.dirname(rel).split(mapper.paths.sep)) if mapper.paths.dirname(rel) else ()
                    dest = self.base[root] + folders
                    row = dict(path=path,size=size,status=status,destination=list(dest),key=key,root=root)
                    for i in range(len(self.base[root])+1, len(dest)+1) if needs_names else ():
                        node = tuple(n.casefold() for n in dest[:i])
                        entry = self.source_nodes.setdefault(node, dict(path=dest[:i], keys=set()))
                        entry['keys'].add(key)
                    # Removed inventory is retained as name-allocation history,
                    # but must never become an import candidate.
                    if status == 'removed': break
                    self.rows[key] = row
                    for i in range(len(self.base[root])+1,len(dest)+1):
                        folder = path
                        for _ in range(len(dest)-i+1): folder = mapper.paths.dirname(folder)
                        self.groups[(root,tuple(n.casefold() for n in dest[:i]), mapper.comparison_key(folder))].append(row)
                    break
        if self.source_nodes:
            self._allocate_source_names()

    def child(self, parent, name):
        ids = self.children[parent].get(name.casefold(),[])
        if len(ids)>1: raise ValueError(f'Ambiguous sibling playlist: {name} under ID {parent}')
        return ids[0] if ids else None

    def _branch_keys(self, pid):
        """All membership identities under a branch, resolved to source paths.

        Unknown references are represented by None; they cannot authorize a
        rename or adoption of a normalized title.
        """
        if pid is None:
            return set()
        identities = self._identity_paths
        keys, seen, todo = set(), set(), [pid]
        while todo:
            child = todo.pop()
            if child in seen:
                raise ValueError('Cycle in Engine playlist tree.')
            seen.add(child)
            keys.update(identities.get(i) for i in self.primary.memberships.get(child, ()))
            todo.extend(i for ids in self.children[child].values() for i in ids)
        return keys

    def _allocate_source_names(self):
        """Allocate names per sibling group, including historical source paths.

        Match existing aliases by branch membership before claiming a name.
        A normalized alias is never allowed to absorb a different source folder.
        Keep raw paths in rows/journals so removal and move handling use the
        same mapping and file paths are not rewritten.
        """
        self._identity_paths = {}
        for tracks in self.index.values():
            for track in tracks:
                previous = self._identity_paths.get(track.identity, track.path)
                self._identity_paths[track.identity] = track.path if previous == track.path else None
        siblings = defaultdict(list)
        for key in self.source_nodes:
            siblings[key[:-1]].append(key)
        # Explicit source playlist prefixes are literal user-selected names.
        explicit = {tuple(n.casefold() for n in base[:i])
                    for base in self.base.values() for i in range(1,len(base)+1)}
        explicit_ids = {self.resolve(k) for k in explicit}
        bound_ids = {pid: key for key,(pid,title) in self.bindings.items()
                     if pid in self.tree and self.tree[pid][0] == title}
        for parent_key, nodes in sorted(siblings.items(), key=lambda pair: (len(pair[0]), pair[0])):
            if not any(normalize_playlist_name(self.source_nodes[k]['path'][-1]) != self.source_nodes[k]['path'][-1]
                       and k not in explicit for k in nodes):
                continue
            parent_path = self.source_nodes[nodes[0]]['path'][:-1]
            parent = self.resolve(parent_path)
            if parent is None:
                continue
            reserved = {k[-1] for k in nodes if normalize_playlist_name(self.source_nodes[k]['path'][-1]) == self.source_nodes[k]['path'][-1] or k in explicit}
            reserved.update(k[-1] for k in explicit if k[:-1] == parent_key)
            claimed = set()
            # Invalid names first: identify any existing comma aliases before a
            # newly added literal comma folder can claim the same playlist.
            for key in sorted(nodes):
                entry = self.source_nodes[key]
                raw = entry['path'][-1]
                clean = normalize_playlist_name(raw)
                if raw == clean or key in explicit:
                    continue
                raw_id = self.child(parent, raw)
                owned = []
                candidates = [i for ids in self.children[parent].values() for i in ids
                              if i not in explicit_ids and bound_ids.get(i,key) == key and
                              is_normalized_alias(self.tree[i][0], raw)]
                mixed = []
                for pid in candidates:
                    keys = self._branch_keys(pid)
                    if keys & entry['keys'] and not keys <= entry['keys']:
                        mixed.append(pid)
                    elif (keys or bound_ids.get(pid) == key) and keys <= entry['keys'] and pid not in claimed:
                        owned.append(pid)
                if mixed:
                    self.blocked_names.add(key)
                    claimed.update(mixed)
                    continue
                if raw_id in explicit_ids or len(owned) > 1 or (raw_id is not None and owned):
                    self.blocked_names.add(key)
                    # Do not let a valid-name folder claim a duplicate alias.
                    claimed.update(owned)
                    continue
                actual = raw_id if raw_id is not None else (owned[0] if owned else None)
                if actual is None:
                    empty = [pid for pid in candidates if pid not in claimed
                             and self.tree[pid][0].casefold() not in reserved
                             and not self._branch_keys(pid)]
                    if len(empty) == 1:
                        actual = empty[0]
                    elif len(empty) > 1:
                        self.blocked_names.add(key)
                        continue
                # Preserve an already allocated collision suffix even when the
                # original competing playlist has subsequently disappeared.
                if actual is not None and actual != raw_id and self.tree[actual][0].casefold() != clean.casefold():
                    desired = self.tree[actual][0]
                else:
                    desired = clean
                attempt = 0
                while (desired.casefold() in reserved or
                       (self.child(parent, desired) not in (None, actual))):
                    desired = collision_name(raw, attempt)
                    attempt += 1
                reserved.add(desired.casefold())
                if actual is not None:
                    self.source_aliases[key] = actual
                    claimed.add(actual)
                    name = self.tree[actual][0]
                    keys = self._branch_keys(actual)
                    if normalize_playlist_name(name) == name and keys <= entry['keys'] and (keys or bound_ids.get(actual) == key):
                        self.alias_records[key] = (actual,name)
                    if name != desired and keys <= entry['keys']:
                        self.rename_actions.append(dict(id=actual, parent=parent,
                            source=list(entry['path']), old=name, new=desired,
                            uuid=self.primary.uuid, root=self.root,
                            branch=self.branch_signature(actual)))
                    elif name != desired and keys and not keys <= entry['keys']:
                        self.blocked_names.add(key)
            for key in nodes:
                if not claimed or key in explicit or normalize_playlist_name(self.source_nodes[key]['path'][-1]) != self.source_nodes[key]['path'][-1]:
                    continue
                pid = self.child(parent, self.source_nodes[key]['path'][-1])
                if pid in claimed:
                    self.blocked_names.add(key)

    def branch_signature(self, pid):
        result, seen, todo = [], set(), [pid]
        while todo:
            child = todo.pop()
            if child in seen:
                raise ValueError('Cycle in Engine playlist tree.')
            seen.add(child)
            result.append([child, *self.tree[child],
                           sorted([list(i) for i in self.primary.memberships.get(child, ())])])
            todo.extend(i for ids in self.children[child].values() for i in ids)
        return sorted(result)

    def branch_titles_match(self, recorded):
        """Allow only proven normalization of the same ID in a cleanup journal."""
        aliases = {pid:(self.source_nodes[key]['path'][-1], title)
                   for key,(pid,title) in self.alias_records.items()}
        for pid,old,parent in recorded:
            if self.tree.get(pid) == (old,parent):
                continue
            if pid not in aliases or pid not in self.tree:
                return False
            raw,title = aliases[pid]
            if self.tree[pid] != (title,parent) or not (old.casefold() == raw.casefold() or is_normalized_alias(old,raw)):
                return False
        return True

    def name_blocked(self, destination):
        key = tuple(n.casefold() for n in destination)
        return any(key[:i] in self.blocked_names for i in range(1,len(key)+1))

    def resolve(self, destination):
        pid = self.root
        names = []
        for name in destination:
            names.append(name.casefold())
            key = tuple(names)
            if key in self.blocked_names:
                return None
            pid = self.source_aliases[key] if key in self.source_aliases else self.child(pid,name)
            if pid is None: return None
        return pid

    def verified(self, row):
        current = self.rows.get(row['key'])
        if current is None or current['status'] != 'ready' or current['size'] != row['size'] or current['destination'] != row['destination']:
            return False
        pid = self.resolve(row['destination'])
        matches = self.index.get(row['key'],[])
        return (pid is not None and len(matches)==1 and matches[0].available and matches[0].size==row['size']
                and matches[0].identity in self.primary.memberships.get(pid,set()))

    def navigation(self, destination):
        key = tuple(destination)
        if key in self.navigation_cache: return self.navigation_cache[key]
        pid = self.resolve(destination)
        chain, seen = [], set()
        while pid in self.tree:
            if pid in seen: raise ValueError('Cycle in Engine playlist tree.')
            seen.add(pid)
            name,parent = self.tree[pid]
            compact = ''.join(name.split()).casefold()
            chain.append({'space_unique': bool(compact) and self.ocr_counts[compact] == 1,
                          'name':name,'id':pid,'unique':self.title_counts[name.casefold()]==1,
                          'children':[self.tree[i][0] for ids in self.children[pid].values() for i in ids],
                          'unique_children':[self.tree[i][0] for ids in self.children[pid].values() for i in ids
                                             if self.title_counts[self.tree[i][0].casefold()]==1]})
            pid=parent
        result = list(reversed(chain))
        if result:
            # Immutable database observations shared by both native navigators.
            if not hasattr(self, "navigation_catalog"):
                self.navigation_catalog = [[i, name, parent] for i,(name,parent) in sorted(self.tree.items())]
            result[-1]["catalog"] = self.navigation_catalog
        self.navigation_cache[key] = result
        return result

    def plan(self):
        counts = Counter(ready=0, correct=0, missing_folders=0, missing_memberships=0, missing_tracks=0, conflicts=0, pending_folders=0)
        actions, seen, pending = [], set(), set()
        for row in self.rows.values():
            if row['status'] != 'ready': continue
            counts['ready'] += 1
            dest = row['destination']; matches = self.index.get(row['key'],[])
            if self.name_blocked(dest):
                counts['conflicts'] += 1; continue
            if self.verified(row): counts['correct'] += 1; continue
            if len(matches)>1 or (matches and (not matches[0].available or matches[0].size!=row['size'])):
                counts['conflicts'] += 1; continue
            counts['missing_tracks' if not matches else 'missing_memberships'] += 1
            pid = self.root
            missing = None
            for i,name in enumerate(dest):
                child = self.resolve(dest[:i+1])
                if child is None: missing=i; break
                pid=child
            if missing is None:
                actions.append(dict(kind='file',path=row['path'],target=dest,rows=[row],navigation=self.navigation(dest)))
                continue
            prefix=tuple(n.casefold() for n in dest[:missing+1])
            folder = row['path']
            for _ in range(len(dest)-missing): folder=self.mapper.paths.dirname(folder)
            group=(row['root'],prefix,self.mapper.comparison_key(folder))
            if group in seen: continue
            seen.add(group); counts['missing_folders'] += 1
            rows=self.groups[group]
            if any(self.name_blocked(r['destination']) for r in rows):
                continue
            if any(r['status']!='ready' or r['size']<=0 for r in rows):
                pending.add(group); continue
            if any(len(self.index.get(r['key'],[]))>1 or any(not t.available or t.size!=r['size'] for t in self.index.get(r['key'],[])) for r in rows):
                continue
            actions.append(dict(kind='folder',path=folder,target=dest[:missing],rows=rows,navigation=self.navigation(dest[:missing])))
        counts['pending_folders']=len(pending)
        if self.rename_actions:
            counts['pending_playlist_names'] = len(self.rename_actions)
        return dict(counts),actions

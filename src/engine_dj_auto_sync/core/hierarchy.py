"""Plan native imports from the physical tree; never write to Engine DJ."""
from collections import defaultdict, Counter


def within(key, root, sep='\\'):
    return key == root or key.startswith(root.rstrip(sep) + sep)


class Hierarchy:
    def __init__(self, cfg, mapper, inventory, snapshots):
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
        for key, _ in self.roots:
            prefix = tuple(prefixes.get(key, []))
            if self.resolve(prefix) is None:
                raise ValueError(f'Configured source playlist path does not exist: {prefix}')
            self.base[key] = prefix
        self.rows = {}
        self.groups = defaultdict(list)
        for path,size,status in inventory:
            if status == 'removed': continue
            key = mapper.comparison_key(path)
            if key in self.rows: raise ValueError(f'Duplicate canonical inventory path: {path}')
            for root,_ in self.roots:
                if key != root and within(key,root,mapper.paths.sep):
                    # Use original case in display labels and physical paths.
                    rel = mapper.paths.relpath(mapper.map_path(path),root)
                    folders = tuple(mapper.paths.dirname(rel).split(mapper.paths.sep)) if mapper.paths.dirname(rel) else ()
                    dest = self.base[root] + folders
                    row = dict(path=path,size=size,status=status,destination=list(dest),key=key,root=root)
                    self.rows[key] = row
                    for i in range(len(self.base[root])+1,len(dest)+1):
                        folder = path
                        for _ in range(len(dest)-i+1): folder = mapper.paths.dirname(folder)
                        self.groups[(root,tuple(n.casefold() for n in dest[:i]), mapper.comparison_key(folder))].append(row)
                    break

    def child(self, parent, name):
        ids = self.children[parent].get(name.casefold(),[])
        if len(ids)>1: raise ValueError(f'Ambiguous sibling playlist: {name} under ID {parent}')
        return ids[0] if ids else None

    def resolve(self, destination):
        pid = self.root
        for name in destination:
            pid = self.child(pid,name)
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
                          'children':[self.tree[i][0] for ids in self.children[pid].values() for i in ids]})
            pid=parent
        result = list(reversed(chain))
        self.navigation_cache[key] = result
        return result

    def plan(self):
        counts = Counter(ready=0, correct=0, missing_folders=0, missing_memberships=0, missing_tracks=0, conflicts=0, pending_folders=0)
        actions, seen, pending = [], set(), set()
        for row in self.rows.values():
            if row['status'] != 'ready': continue
            counts['ready'] += 1
            dest = row['destination']; matches = self.index.get(row['key'],[])
            if self.verified(row): counts['correct'] += 1; continue
            if len(matches)>1 or (matches and (not matches[0].available or matches[0].size!=row['size'])):
                counts['conflicts'] += 1; continue
            counts['missing_tracks' if not matches else 'missing_memberships'] += 1
            pid = self.root
            missing = None
            for i,name in enumerate(dest):
                child = self.child(pid,name)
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
            if any(r['status']!='ready' or r['size']<=0 for r in rows):
                pending.add(group); continue
            if any(len(self.index.get(r['key'],[]))>1 or any(not t.available or t.size!=r['size'] for t in self.index.get(r['key'],[])) for r in rows):
                continue
            actions.append(dict(kind='folder',path=folder,target=dest[:missing],rows=rows,navigation=self.navigation(dest[:missing])))
        counts['pending_folders']=len(pending)
        return dict(counts),actions

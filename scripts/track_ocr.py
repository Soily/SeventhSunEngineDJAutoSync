"""Read-only Engine DJ screen diagnostics. No native input or import routines."""
from bisect import bisect_left, bisect_right
from collections import Counter
import json
import ntpath
from pathlib import Path
import re
import sqlite3
import statistics
import sys
import unicodedata

from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.core.engine_library import EngineLibraryReader
from engine_dj_auto_sync.core.path_mapper import PathMapper, PathMapping

FIELDS = ('directory', 'filename', 'title', 'artist')
HEADERS = set(FIELDS) | set('preview art stems album length bpm key rating grid packed genre drive year comment label composer'.split())


def compact(text):
    return ''.join(unicodedata.normalize('NFC', text).casefold().split()).replace('/', '\\')


def lines(words):
    """Group by vertical text centres, independent of OCR line segmentation."""
    ordered = sorted((y + h / 2, x, h, text) for x, y, h, text in words if text.strip() and h > 0)
    if not ordered:
        return
    tolerance = statistics.median(w[2] for w in ordered) * .8
    groups = []
    for y, x, h, text in ordered:
        if not groups or y - groups[-1][0] > tolerance:
            groups.append((y, []))
        groups[-1][1].append((x, text))
    for y, group in groups:
        yield y, sorted(group)


def columns(group):
    result = []
    for x, text in group:
        key = compact(text)
        if result and result[-1][1] == 'file' and key in ('name', 'type', 'size'):
            result[-1] = (result[-1][0], 'file' + key)
        elif key in HEADERS or key in ('file','filetype','filesize','#'):
            result.append((x, key))
        else:
            # Even an unreadable heading separates columns. Do not mix text across it.
            result.append((x, 'other'))
    return result


def table(words, header_height):
    groups = list(lines(words))
    options = [(len(cols), -y, cols) for y, group in groups if y < header_height
               for cols in [columns(group)] if any(k in FIELDS for _, k in cols)]
    if not options or max(options)[0] < 2:
        raise ValueError('Track headers unreadable. Show the library with at least two column labels.')
    _, _, cols = max(options)
    names = [name for _, name in cols]
    if any(names.count(field) > 1 for field in FIELDS):
        raise ValueError('Duplicate column heading. Check the visible table.')
    margin = statistics.median(h for _, _, h, t in words if t.strip() and h > 0) * .65
    starts = [x - margin for x, _ in cols]
    rows = []
    for y, group in groups:
        if y < header_height:
            continue
        cells = {}
        for x, text in group:
            i = bisect_right(starts, x) - 1
            if i >= 0 and names[i] in FIELDS:
                cells.setdefault(names[i], []).append(text)
        if cells:
            rows.append({key: ' '.join(tokens) for key, tokens in cells.items()})
    return names, rows


def databases(cfg):
    """Keep distinct identities, including the same path in different libraries."""
    if not cfg.engine_databases:
        raise ValueError('No primary Engine DJ database configured.')
    mapper = PathMapper([PathMapping(**m) for m in cfg.path_mappings])
    tracks = {}
    seen = set()
    for path in cfg.engine_databases:
        # Keep the unmapped display path. The index adds its mapped equivalent.
        reader = EngineLibraryReader(path)
        uuid = reader.information().uuid.lower()
        if uuid in seen:
            raise ValueError('Duplicate database UUID.')
        seen.add(uuid)
        for t in reader.tracks():
            if t.database_uuid.lower() != uuid:
                raise ValueError('Database changed during inspection.')
            tracks[(uuid, t.id)] = t
    return tracks, mapper


def path_variants(raw, mapper):
    mapped = mapper.map_path(raw)
    paths = {raw, mapped}
    for mapping in mapper.mappings:
        target = ntpath.normpath(mapping.target).rstrip('\\') + '\\'
        if ntpath.normcase(mapped).startswith(ntpath.normcase(target)):
            alias = ntpath.join(mapping.source, mapped[len(target):])
            if ntpath.normcase(mapper.map_path(alias)) == ntpath.normcase(mapped):
                paths.add(alias)
    return paths


def relaxed_key(text):
    return ''.join(c for c in compact(text) if c.isalnum())


def alternatives(values, keys, prefix, suffix):
    if not prefix and not suffix:
        return set()
    found = set()
    for i in range(bisect_left(keys, prefix), len(keys)):
        key = keys[i]
        if not key.startswith(prefix):
            break
        if key.endswith(suffix):
            found.update(values[key])
    return found


def near_prefix(observed, expected):
    """Allow one OCR insertion, deletion or substitution before a clipped tail."""
    if len(observed) < 12:
        return False
    i = 0
    while i < min(len(observed), len(expected)) and observed[i] == expected[i]:
        i += 1
    return (expected[i:].startswith(observed[i+1:]) or
            expected[i+1:].startswith(observed[i:]) or
            expected[i+1:].startswith(observed[i+1:]))


class TrackIndex:
    def __init__(self, tracks, mapper):
        self.tracks = tracks
        self.mapper = mapper
        self.values = {k: {} for k in FIELDS}
        self.paths = {}
        self.relaxed = {k: {} for k in FIELDS}
        for identity, t in tracks.items():
            paths = path_variants(t.resolved_path, mapper)
            # Inferred aliases can suggest an identity but cannot prove a displayed path.
            self.paths[identity] = {ntpath.normcase(t.resolved_path), ntpath.normcase(mapper.map_path(t.resolved_path))}
            for path in paths:
                self.add('directory', path, identity)
                self.add('directory', ntpath.dirname(path), identity)
            self.add('filename', ntpath.basename(t.resolved_path), identity)
            self.add('filename', t.filename, identity)
            self.add('title', t.title, identity)
            self.add('artist', t.artist, identity)
        self.keys = {k: sorted(index) for k, index in self.values.items()}

        self.relaxed_keys = {k: sorted(index) for k, index in self.relaxed.items()}

    def add(self, field, value, identity):
        key = compact(value)
        if key:
            self.values[field].setdefault(key, set()).add(identity)
            loose = relaxed_key(key)
            if loose:
                self.relaxed[field].setdefault(loose, set()).add(identity)

    def lookup(self, field, text):
        key = compact(text).replace('…', '...')
        values = self.values[field]
        if '...' not in key:
            return values.get(key, set())
        prefix, suffix = key.split('...', 1)
        return alternatives(values, self.keys[field], prefix, suffix)

    def directory_evidence(self, text, candidates):
        # Recheck only identities supported by a filename or title.
        parts = re.split(r'\.{2,}|…', compact(text), maxsplit=1)
        prefix = relaxed_key(parts[0])
        suffix = relaxed_key(parts[1]) if len(parts) == 2 else ''
        matches = set()
        for identity in candidates:
            for path in path_variants(self.tracks[identity].resolved_path, self.mapper):
                expected = relaxed_key(path)
                if suffix and not expected.endswith(suffix):
                    continue
                if near_prefix(prefix, expected[:len(expected)-len(suffix)]):
                    matches.add(identity)
                    break
        return matches

    def evidence(self, row):
        # Advisory only. Keep strict intersections and exact path checks separate.
        scores = Counter()
        support = Counter()
        counts = []
        path_hits = set()
        candidates = set()
        for field in ('filename', 'title', 'artist', 'directory'):
            text = row.get(field, '')
            if not text:
                continue
            hits = self.lookup(field, text)
            clipped = re.split(r'\.{2,}|…', compact(text), maxsplit=1)
            method = 'clip' if len(clipped) == 2 else 'text'
            strength = 2 if method == 'clip' else 3
            if not hits:
                prefix = relaxed_key(clipped[0])
                suffix = relaxed_key(clipped[1]) if len(clipped) > 1 else ''
                strength = 1
                method = 'none'
                if len(prefix) + len(suffix) >= 4:
                    if len(clipped) == 2:
                        hits = alternatives(self.relaxed[field], self.relaxed_keys[field], prefix, suffix)
                    else:
                        hits = self.relaxed[field].get(prefix, set())
                    if hits:
                        method = 'loose'
                    elif len(prefix) >= 8 and not suffix:
                        hits = alternatives(self.relaxed[field], self.relaxed_keys[field], prefix, '')
                        if hits:
                            method = 'prefix'
            if field in ('filename', 'title'):
                candidates.update(hits)
            if field == 'directory' and not hits:
                hits = self.directory_evidence(text, candidates)
                if hits:
                    method = 'near'
                else:
                    method = f'none,chars={len(relaxed_key(text))},separators={compact(text).count(chr(92))}'
            counts.append(f'{field}:{len(hits)}({method})')
            if field in ('directory', 'filename'):
                path_hits.update(hits)
            weight = {'directory': 4, 'filename': 3, 'title': 2, 'artist': 1}[field]
            for identity in hits:
                scores[identity] += weight * strength
                support[identity] += 1
        eligible = {i for i in path_hits if support[i] >= 2}
        best = max((scores[i] for i in eligible), default=0)
        leaders = {i for i in eligible if scores[i] == best}
        return counts, leaders, max((support[i] for i in leaders), default=0)

    def match(self, row):
        groups = [self.lookup(k, text) for k, text in row.items() if k in FIELDS and text]
        if not groups:
            return 'unreadable', set()
        hits = set.intersection(*groups)
        if not hits:
            return ('conflict' if any(groups) else 'no-match'), hits
        if len(hits) > 1:
            return 'ambiguous', hits
        identity = next(iter(hits))
        directory = ntpath.normcase(row.get('directory', ''))
        filename = ntpath.normcase(row.get('filename', ''))
        # Never treat a shortened or whitespace-normalized suggestion as an exact path.
        if directory and '...' not in directory and '…' not in directory:
            paths = self.paths[identity]
            if (ntpath.splitdrive(directory)[0] and ntpath.isabs(directory) and directory in paths
                    and len(self.lookup('directory', directory)) == 1):
                return 'full-path', hits
            if (ntpath.splitdrive(directory)[0] and ntpath.isabs(directory) and filename and '...' not in filename and '…' not in filename
                    and ntpath.basename(filename) == filename and ntpath.join(directory, filename) in paths
                    and len(self.lookup('directory', ntpath.join(directory, filename))) == 1):
                return 'directory+file', hits
        return 'candidate', hits


def source_status(track, mapper, roots):
    path = mapper.map_path(track.resolved_path)
    root = next((p for p in roots if ntpath.normcase(path).startswith(ntpath.normcase(p).rstrip('\\')+'\\')), None)
    if not root:
        return 'outside-sources'
    try:
        Path(path).stat()
        return 'present'
    except FileNotFoundError:
        try:
            if Path(root).is_dir():
                return 'missing-at-path'
        except OSError:
            pass
    except OSError:
        pass
    return 'unknown'


def main():
    frame = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8-sig'))
    headers, rows = table(frame['words'], frame['headerHeight'])
    print('Columns:', ' | '.join(headers))
    if 'directory' not in headers:
        print('Directory unavailable: metadata candidates only.')
    if not rows:
        raise ValueError('No track text below the column headers.')
    cfg = AppConfig.load(Path('config.json'))
    tracks, mapper = databases(cfg)
    index = TrackIndex(tracks, mapper)
    print(f'Databases: {len(cfg.engine_databases)} | Indexed tracks: {len(tracks)} | OCR rows: {len(rows)}')
    totals = Counter()
    hints = Counter()
    for n, row in enumerate(rows, 1):
        category, hits = index.match(row)
        totals[category] += 1
        counts, leaders, support = index.evidence(row)
        hint = 'single' if len(leaders) == 1 else ('tie' if leaders else 'none')
        hints[hint] += 1
        detail = ''
        if len(hits) == 1:
            track = tracks[next(iter(hits))]
            detail = f' | DB available={track.available}'
            if category in ('full-path','directory+file'):
                detail += ' | source=' + source_status(track, mapper, cfg.music_folders)
        print(f'{n:02d} {category} | hits={len(hits)} | {" ".join(counts)}{detail} | hint={hint}({len(leaders)}) support={support}')
    print('Strict summary:', dict(totals))
    print('Advisory hints:', dict(hints))
    print('Read only. A candidate is not a verified track selection.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, sqlite3.Error) as exc:
        print(f'Track OCR failed: {type(exc).__name__}. Check database and file access.')
        sys.exit(1)
    except Exception as exc:
        print(f'Track OCR failed: {type(exc).__name__}: {exc}')
        sys.exit(1)

"""Shared, database-scoped verification of a selected Engine DJ playlist footer."""
import json
from pathlib import Path
import re
import sys

# Also executed as a standalone script by the native PowerShell worker.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine_dj_auto_sync.ocr_name_matcher import signature, weighted_distance


_FOOTER = re.compile(r'^(.+?)\s*\(\s*([0-9][0-9,\s]*)\s+Tracks?\b', re.IGNORECASE)


def _caption(text):
    return ' '.join(text.split())


def _matches(observed, expected):
    observed, expected = _caption(observed), _caption(expected)
    if observed.casefold() == expected.casefold():
        return True
    sig = signature(expected)
    if len(sig) >= 5 and signature(observed) == sig and weighted_distance(observed, expected) <= min(1.2, len(sig)*.12):
        return True
    if len(observed) != len(expected):
        return False
    errors = 0
    for a, b in zip(observed, expected):
        if a.casefold() == b.casefold():
            continue
        # Observed WinRT glyph confusions; never use arbitrary edit distance.
        # A recovered title still competes with every actual catalog title.
        if b not in '[],' or a not in 'lI|':
            return False
        errors += 1
    return errors == 1


def _verify_path(navigation):
    """The native probe already localized and selected the requested path.

    Confirm that the catalog identifies exactly one node at that complete
    path. The footer has no parent information and cannot distinguish equal
    captions in unrelated branches.
    """
    target = navigation[-1]
    catalog = target['catalog']
    tree = {i: (name, parent) for i, name, parent in catalog}

    def chain(identity):
        seen = set()
        result = []
        while identity in tree:
            if identity in seen:
                raise ValueError('Database playlist cycle.')
            seen.add(identity)
            name, parent = tree[identity]
            result.append((identity, name))
            identity = parent
        return list(reversed(result))

    expected = [(node['id'], node['name']) for node in navigation]
    if chain(target['id']) != expected:
        raise ValueError('Database target path differs from the localized path.')
    names = [name for _, name in expected]
    matches = {identity for identity, name, _ in catalog
               if name == target['name']
               and [caption for _, caption in chain(identity)] == names}
    if matches != {target['id']}:
        raise ValueError('Ambiguous database target path.')


def recover_footer(request, reads):
    navigation = request['navigation']
    _verify_path(navigation)
    target = navigation[-1]
    catalog = target['catalog']
    # Equal canonical titles elsewhere are indistinguishable in a footer.
    # Different titles that match the same recovered glyph remain competing
    # evidence, as does a different recognized title in another OCR read.
    expected_titles = {i for i, name, _ in catalog if name == target['name']}
    if 'playlist_id' in request and request['playlist_id'] != target['id']:
        raise ValueError('Folder action playlist ID differs from localized path.')
    # A production folder action has exactly one expected count, including
    # zero for the empty-branch stage. Only a read-only probe may supply
    # both the direct and recursive counts.
    expected_counts = ({request['count']} if 'count' in request
                       else set(request['footer_counts']))
    if not expected_counts or any(type(n) is not int or n < 0 for n in expected_counts):
        raise ValueError('Invalid database footer count.')
    candidates = []
    for read in reads:
        parsed = []
        for raw in read['lines']:
            match = _FOOTER.match(raw.strip())
            if match is None:
                continue
            observed, digits = match.groups()
            count = int(re.sub(r'[,\s]', '', digits))
            identities = {entry[0] for entry in catalog if _matches(observed, entry[1])}
            if identities:
                parsed.append((raw, identities, count))
        # A competing catalog identity is evidence against confirmation,
        # even if another OCR scale produced a plausible target.
        if any(target['id'] not in ids or not ids <= expected_titles
               for _, ids, _ in parsed):
            raise ValueError('Ambiguous or competing footer identity.')
        if len(parsed) == 1:
            raw, _, count = parsed[0]
            if count in expected_counts:
                candidates.append(raw)
            else:
                raise ValueError('Footer track count differs from the database.')
        elif len(parsed) > 1:
            raise ValueError('Multiple footer titles recognized.')
    if not candidates:
        raise ValueError('No unambiguous footer with matching database track count.')
    return candidates[0]


def main():
    request, reads = (json.loads(Path(p).read_text(encoding='utf-8-sig')) for p in sys.argv[1:])
    try:
        result = recover_footer(request, reads)
    except ValueError as exc:
        print(str(exc) + ' OCR: ' + json.dumps(reads, ensure_ascii=True))
        return 1
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

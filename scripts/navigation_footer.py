"""Conservative footer recovery for the read-only Windows navigation probe."""
import json
from pathlib import Path
import re
import sys


_FOOTER = re.compile(r'^(.+?)\s*\(\s*([0-9][0-9,\s]*)\s+Tracks?\b', re.IGNORECASE)


def _caption(text):
    return ' '.join(text.split())


def _matches(observed, expected):
    observed, expected = _caption(observed), _caption(expected)
    if observed.casefold() == expected.casefold():
        return True
    if len(observed) != len(expected):
        return False
    errors = 0
    for a, b in zip(observed, expected):
        if a.casefold() == b.casefold():
            continue
        # A thin closing bracket can look like l, I, or a vertical bar.
        # Do not equate any other letters or delete punctuation.
        if b != ']' or a not in 'lI|':
            return False
        errors += 1
    return errors == 1


def recover_footer(request, reads):
    target = request['navigation'][-1]
    catalog = target['catalog']
    expected_counts = set(request['footer_counts'])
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
        if any(ids != {target['id']} for _, ids, _ in parsed):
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

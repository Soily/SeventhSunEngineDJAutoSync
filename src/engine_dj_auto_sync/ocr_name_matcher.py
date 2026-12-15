"""Conservative OCR candidate resolution; never authorizes UI input."""
from collections import defaultdict
import re
import unicodedata


def normalized(text):
    return ' '.join(unicodedata.normalize('NFC', text).strip().casefold().split())


# Casefold makes uppercase I and lowercase i equivalent. Keep this index
# separate from exact identities: collisions must never resolve by rank.
_CONFUSIONS = str.maketrans({'_': '-', '–': '-', '—': '-', 'i': 'l',
                            '1': 'l', '0': 'o'})


def signature(text):
    return ''.join(normalized(text).split()).translate(_CONFUSIONS)


def weighted_distance(a, b):
    """Edit costs: ordinary edits 1, OCR substitutions .2, spaces .15."""
    a, b = normalized(a), normalized(b)
    prev = [0.0]
    for c in b:
        prev.append(prev[-1] + (.15 if c == ' ' else 1))
    for x in a:
        cur = [prev[0] + (.15 if x == ' ' else 1)]
        for j, y in enumerate(b, 1):
            cost = 0 if x == y else (.2 if x.translate(_CONFUSIONS) == y.translate(_CONFUSIONS) else 1)
            cur.append(min(prev[j] + (.15 if x == ' ' else 1),
                           cur[-1] + (.15 if y == ' ' else 1), prev[j-1] + cost))
        prev = cur
    return prev[-1]


class OCRNameMatcher:
    def __init__(self, names):
        self.names = dict(names)
        self.exact = defaultdict(set)
        self.compact = defaultdict(set)
        self.index = defaultdict(set)
        for identity, name in self.names.items():
            self.exact[normalized(name)].add(identity)
            self.compact[''.join(normalized(name).split())].add(identity)
            self.index[signature(name)].add(identity)

    def candidate(self, text):
        """Return one plausible ID or None; exact/compact collisions win.

        Only known glyph confusions and whitespace qualify for this global
        candidate path. Arbitrary typos are not silently promoted to identities.
        The caller must independently confirm the selection.
        """
        key = normalized(text)
        if key in self.exact or ''.join(key.split()) in self.compact:
            return None
        sig = signature(text)
        if len(sig) < 5:
            return None
        ids = self.index.get(sig, set())
        if len(ids) != 1:
            return None
        identity = next(iter(ids))
        cost = weighted_distance(text, self.names[identity])
        return identity if cost <= min(1.2, len(sig)*.12) else None


# The footer is an independent observation of the selected playlist. Use the
# same catalog-wide name resolution as the sidebar; accept split track counts.
_FOOTER = re.compile(r'^(.+?)\s*\(\s*[0-9][0-9,\s]*\s+Tracks?\b', re.I)


def footer_matches(matcher, identity, reads):
    """Require at least one target footer and reject competing recognized titles.

    This is selection confirmation, not the count/path validation used for
    destructive operations. Each read is a separate OCR capture/scale.
    """
    confirmed = False
    for lines in reads:
        parsed = []
        for line in lines:
            match = _FOOTER.match(line.strip())
            if not match:
                continue
            title = match.group(1)
            key = normalized(title)
            ids = matcher.exact.get(key) or matcher.compact.get(''.join(key.split()))
            if not ids:
                # Preserve ambiguous glyph signatures as conflicting evidence
                # instead of silently ignoring them if a later read matches.
                sig = signature(title)
                ids = {i for i in matcher.index.get(sig, ())
                       if len(sig) >= 5 and weighted_distance(title, matcher.names[i]) <= min(1.2, len(sig)*.12)}
            if ids:
                parsed.append(ids)
        if any(ids != {identity} for ids in parsed) or len(parsed) > 1:
            return False
        confirmed |= bool(parsed)
    return confirmed

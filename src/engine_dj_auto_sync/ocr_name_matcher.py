"""Conservative OCR candidate resolution; never authorizes UI input."""
from collections import defaultdict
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

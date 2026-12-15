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


def glyph(text):
    # OCR may invent a diacritic on a Latin glyph or merge adjacent e's
    # into an ae ligature. Keep exact titles separate and check collisions.
    chars = []
    for char in text:
        parts = unicodedata.normalize('NFD', char)
        if unicodedata.name(parts[0], '').startswith('LATIN '):
            char = ''.join(c for c in parts if not unicodedata.combining(c))
        chars.append(char)
    return ''.join(chars).replace('æ', 'ee').translate(_CONFUSIONS)


def signature(text):
    return glyph(''.join(normalized(text).split()))


def weighted_distance(a, b):
    """Edit costs: ordinary edits 1, OCR substitutions/ligatures .2, spaces .15."""
    a, b = normalized(a), normalized(b)
    ga, gb = tuple(map(glyph, a)), tuple(map(glyph, b))
    prev = [0.0]
    for c in b:
        prev.append(prev[-1] + (.15 if c == ' ' else 1))
    older = None
    for i, x in enumerate(a, 1):
        cur = [prev[0] + (.15 if x == ' ' else 1)]
        for j, y in enumerate(b, 1):
            cost = 0 if x == y else (.2 if ga[i-1] == gb[j-1] else 1)
            best = min(prev[j] + (.15 if x == ' ' else 1),
                       cur[-1] + (.15 if y == ' ' else 1), prev[j-1] + cost)
            if j >= 2 and x == 'æ' and b[j-2:j] == 'ee':
                best = min(best, prev[j-2] + .2)
            if i >= 2 and y == 'æ' and a[i-2:i] == 'ee':
                best = min(best, older[j-1] + .2)
            cur.append(best)
        older, prev = prev, cur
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
_FOOTER = re.compile(r'^(.+?)\s*\(\s*([0-9Il|][0-9Il|,\s]*)\s+Tracks?\b', re.I | re.ASCII)


def parse_footer(line):
    """Recover count glyphs only in the numeric field, never in the title."""
    match = _FOOTER.match(line.strip())
    if match is None:
        return None
    title, digits = match.groups()
    count = re.sub(r'[,\s]', '', digits).translate(str.maketrans('IilL|', '11111'))
    return title, int(count)


def footer_matches(matcher, identity, reads):
    """Require at least one target footer and reject competing recognized titles.

    This is selection confirmation, not the count/path validation used for
    destructive operations. Each read is a separate OCR capture/scale.
    """
    confirmed = False
    for lines in reads:
        parsed = []
        for line in lines:
            entry = parse_footer(line)
            if entry is None:
                continue
            title, _ = entry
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

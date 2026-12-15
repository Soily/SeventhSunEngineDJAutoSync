"""Shared, closed-loop navigation of Engine DJ's known playlist tree.

OCR is a localization observation, not the scroll sensor or the database.
Only the platform adapter may issue input. All positions are frame-relative
observations and must be revalidated by that adapter before use.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from hashlib import sha256
from statistics import median
import re
import unicodedata
from .ocr_name_matcher import OCRNameMatcher, signature


class StaleFrame(ValueError):
    """The native adapter observed a repaint before input; re-localize."""


def label(text):
    return ' '.join(unicodedata.normalize('NFC', text).strip().casefold().split())


def compact(text):
    return ''.join(label(text).split())


@dataclass(frozen=True)
class Row:
    text: str
    x: float  # left edge, not the center of the caption
    y: float
    point: tuple
    confidence: float = 1.0
    raw: object = None


@dataclass(frozen=True)
class Frame:
    rows: tuple
    profile: tuple  # one horizontal grayscale signature per logical pixel row
    region: tuple
    token: object = None

    @property
    def fingerprint(self):
        return sha256(b''.join(self.profile)).digest()


def pillow_profile(path, height):
    """The Windows adapter already captures a lossless PNG for OCR."""
    from PIL import Image
    with Image.open(path) as image:
        image = image.convert('L').resize((96, height), Image.Resampling.BOX)
        raw = image.tobytes()
    return tuple(raw[i:i+96] for i in range(0, len(raw), 96))


def qt_profile(data, height):
    """Retina captures are converted to the same logical pixel coordinates."""
    from PySide6.QtGui import QImage
    image = QImage.fromData(data)
    if image.isNull():
        raise ValueError('Navigation capture unavailable.')
    image = image.scaled(96, height).convertToFormat(QImage.Format.Format_Grayscale8)
    raw = bytes(image.constBits())
    stride = image.bytesPerLine()
    return tuple(raw[i*stride:i*stride+96] for i in range(height))


def displacement(before, after):
    """Signed physical image translation, independent of all OCR captions.

    Unique, informative scanlines vote for a translation. Repeated background
    and fixed headers cannot supply a moving anchor. Unknown is not stationary.
    """
    if len(before) != len(after) or not before:
        return None
    if before == after:
        return 0
    # Ignore uniform backgrounds, separators and repeated patterns.
    a = Counter(before); b = Counter(after)
    positions = {line: i for i, line in enumerate(after) if b[line] == 1}
    votes = Counter(positions[line] - i for i, line in enumerate(before)
                    if a[line] == 1 and line in positions and max(line)-min(line) >= 18)
    if not votes:
        return None
    moving = [(delta, count) for delta, count in votes.items() if abs(delta) > 2]
    if moving:
        moving.sort(key=lambda pair: pair[1], reverse=True)
        delta, count = moving[0]
        if count >= 5 and (len(moving) == 1 or count >= 2*moving[1][1]):
            return delta
    # Small changes to selection/hover are not a physical scroll.
    changed = sum(a != b for a, b in zip(before, after))
    if changed <= max(2, len(before)//100) and votes.get(0, 0) >= 5:
        return 0
    return None


def reacquire_confirmed_row(adapter, before, row, name, matched, tolerance):
    """After selection, use fresh native coordinates, never the old token.

    OCR may temporarily omit the selected row. Reobserve locally without
    clicking or scrolling. Reject measured physical movement or geometry change.
    """
    for _ in range(3 if matched else 1):
        fresh=adapter.observe()
        shift=displacement(before.profile,fresh.profile)
        if fresh.region != before.region or (shift is not None and abs(shift)>2):
            return fresh,None
        hits=[r for r in fresh.rows if abs(r.y-row.y)<=tolerance]
        if matched and len(hits)==1:
            hit=hits[0]
            # Footer proves selection, not that any new row at that ordinate
            # is the selected one. Require stable pixels or caption evidence.
            if shift == 0 or signature(hit.text) in (signature(row.text),signature(name)):
                return fresh,hit
    return fresh,None


class TreeModel:
    def __init__(self, path):
        self.path = tuple(path)
        if not self.path or not self.path[-1].get('catalog'):
            raise ValueError('Missing database playlist model.')
        self.tree = {i: (name, parent) for i, name, parent in self.path[-1]['catalog']}
        self.ocr_matcher = OCRNameMatcher((i, name) for i, (name, _) in self.tree.items())
        self.names = defaultdict(set)
        self.compact_names = defaultdict(set)
        self.children = defaultdict(set)
        for i, (name, parent) in self.tree.items():
            self.names[label(name)].add(i)
            self.compact_names[compact(name)].add(i)
            self.children[parent].add(i)
        for n in self.path:
            if self.tree.get(n['id'], (None,))[0] != n['name']:
                raise ValueError('Database navigation path changed.')
        for a,b in zip(self.path, self.path[1:]):
            if self.tree[b['id']][1] != a['id']:
                raise ValueError('Invalid database navigation chain.')

    def ids(self, row):
        if row.confidence < .9:
            return set()
        exact = self.names.get(label(row.text), set())
        if exact:
            return exact
        candidates = self.compact_names.get(compact(row.text), set())
        return candidates if len(candidates) == 1 else set()

    def descendants(self, parent):
        seen, todo = set(), [parent]
        while todo:
            i = todo.pop()
            if i in seen:
                raise ValueError('Cycle in database playlist model.')
            seen.add(i); todo.extend(self.children[i])
        return seen

    def unique(self, frame, node):
        if not node.get('unique'):
            return None
        hits = [r for r in frame.rows if self.ids(r) == {node['id']}]
        if len(hits) > 1:
            raise ValueError(f'Ambiguous visible playlist: {node["name"]}')
        return hits[0] if hits else None

    def anchors(self, frame, parent_id, parent_row=None):
        possible = [(row, next(iter(ids))) for row in frame.rows
                    if len(ids := self.ids(row)) == 1]
        counts = Counter(i for _,i in possible)
        result = [(row,i) for row,i in possible if counts[i] == 1]
        if parent_row is not None:
            result = [(r,i) for r,i in result if r != parent_row]
            result.append((parent_row,parent_id))
        return sorted(result, key=lambda a:a[0].y)

    def scoped(self, frame, parent, child, parent_row, depth):
        """Localize a nonunique caption with database ancestry and visual depth.

        Unrecognized/outdented OCR lines do not terminate the search. Only
        actual DB anchors supply branch membership. For a duplicate caption,
        demand local scope evidence before authorizing a click.
        """
        pid, cid = parent['id'], child['id']
        inside = self.descendants(pid)
        anchors = self.anchors(frame,pid,parent_row)
        direct = [r.x for r,i in anchors if i in self.children[pid]
                  and (parent_row is None or r.x > parent_row.x+4)]
        if direct:
            middle=median(direct)
            coherent=[x for x in direct if abs(x-middle)<=4]
            if len(coherent)*2>=len(direct) and (depth is None or abs(middle-depth)<=8):
                depth=median(coherent)
        gaps = [b.y-a.y for a,b in zip(frame.rows,frame.rows[1:]) if b.y>a.y]
        pitch = median(gaps) if gaps else 0
        hits = []
        for row in frame.rows:
            if cid not in self.ids(row):
                continue
            if parent_row is not None and row.y <= parent_row.y:
                continue
            # A globally unique title is a direct DB identity, not a guessed
            # row indentation. Still respect an explicitly scoped request.
            if child.get('unique') and self.ids(row) == {cid}:
                hits.append(row); continue
            before = [(r,i) for r,i in anchors if r.y < row.y]
            after = [(r,i) for r,i in anchors if r.y > row.y]
            prev = before[-1] if before else None
            nxt = after[0] if after else None
            if not ((prev and prev[1] in inside) or (nxt and nxt[1] in inside)):
                continue
            # A unique direct child immediately below this candidate also
            # proves its parent, even if the earlier ancestor is offscreen.
            if (pitch and nxt and nxt[1] in self.children[cid]
                    and nxt[0].y-row.y <= pitch*1.35 and nxt[0].x>row.x+4):
                hits.append(row); continue
            # A caption between two proven subtree anchors belongs to that
            # contiguous subtree. If the catalog admits only one identity there,
            # OCR indentation cannot overturn this stronger identity evidence.
            bracketed = prev and nxt and prev[1] in inside and nxt[1] in inside
            if bracketed and self.ids(row) & inside == {cid}:
                hits.append(row); continue
            siblings = self.children[pid] | {pid}
            adjacent = (pitch and prev and prev[1] in inside
                        and (prev[1] in siblings or depth is not None)
                        and row.y-prev[0].y <= pitch*1.35)
            # A directly adjacent, recognized following sibling also proves
            # the branch when the first row is at the top of the viewport.
            # Require the established direct-child depth, not just a label.
            next_adjacent = (pitch and nxt and nxt[1] in self.children[pid]
                             and depth is not None and abs(nxt[0].x-depth)<=5
                             and nxt[0].y-row.y <= pitch*1.35)
            if not (bracketed or adjacent or next_adjacent):
                continue
            if depth is None:
                if parent_row is None or not pitch or row.y-parent_row.y > pitch*1.45 or row.x <= parent_row.x+4:
                    continue
            elif abs(row.x-depth)>5:
                continue
            # A possible competing database identity at this same parent is
            # not a legitimate target (the planner normally rejects it too).
            if self.ids(row) & self.children[pid] != {cid}:
                continue
            hits.append(row)
        if len(hits)>1:
            raise ValueError(f'Ambiguous visible child: {child["name"]}')
        return (hits[0] if hits else None),depth

    def distance_hint(self, frame, parent, child, *, candidate_brake=True):
        """Signed remaining sibling rows, only a pacing/direction hint.

        Infer ascending or descending display order from distinct, uniquely
        identified sibling branches on screen. An expanded sibling's visible
        descendants also identify its branch, even if its own row is offscreen.
        Catalog IDs and storage order are not display positions. Never use this
        estimate to authorize input on a playlist or declare a branch endpoint.
        """
        pid,cid=parent['id'],child['id']
        if candidate_brake and any(cid in self.ids(row) or
                (row.confidence >= .9 and self.ocr_matcher.candidate(row.text) == cid)
                for row in frame.rows):
            return 0
        siblings=sorted(self.children[pid],key=lambda i:(label(self.tree[i][0]),i))
        if cid not in siblings:
            return None
        ranks={i:n for n,i in enumerate(siblings)}
        seen=[]
        for _,identity in self.anchors(frame,pid):
            # Project a verified descendant onto the sibling branch directly
            # under pid. Never use a duplicate or guessed row as an anchor.
            branch=identity
            visited=set()
            while branch in self.tree and branch not in ranks and branch!=pid:
                if branch in visited:
                    raise ValueError('Cycle in database playlist model.')
                visited.add(branch)
                branch=self.tree[branch][1]
            if branch in ranks:
                rank=ranks[branch]
                if not seen or seen[-1]!=rank:
                    seen.append(rank)
        # A visible descendant of the target identifies its
        # expanded branch even when the target row is offscreen.
        descendants = self.descendants(cid) - {cid}
        identities = [i for _, i in self.anchors(frame, pid)]

        if identities and all(i in descendants for i in identities):
            return -1

        if len(seen)<2:
            return None
        if all(a<b for a,b in zip(seen,seen[1:])):
            sign=1
        elif all(a>b for a,b in zip(seen,seen[1:])):
            sign=-1
        else:
            return None
        target=ranks[cid]*sign
        first,last=seen[0]*sign,seen[-1]*sign
        if target<first:
            return target-first
        if target>last:
            return target-last
        return 0

    def abbreviated(self, frame, node):
        """Only a unique catalog match is a candidate; require independent selection proof."""
        if not node.get('unique'):
            return None
        hits=[]
        for row in frame.rows:
            if compact(row.text)==compact(node['name']) and self.compact_names[compact(row.text)]=={node['id']}:
                hits.append(row); continue
            parts=re.split(r'…|\.{3,}',compact(row.text))
            if len(parts)!=2 or not all(parts):
                continue
            prefix,suffix=parts
            possible={i for i,(name,_) in self.tree.items()
                      if compact(name).startswith(prefix) and compact(name).endswith(suffix)}
            if possible=={node['id']}:
                hits.append(row)
        return hits[0] if len(hits)==1 else None


class Navigator:
    """One state machine, one native adapter per OS.

    adapter.observe() -> Frame; adapter.scroll(frame, direction, notches);
    adapter.expand(frame,row); adapter.verify(frame). Optional confirm() for
    a clipped leaf. No timer-based restarts and no OCR-based end-of-branch.
    """
    def __init__(self, model, adapter, report=lambda message: None):
        self.model, self.adapter, self.report = model, adapter, report
        self.notches=1
        self.pixels_per_notch=None
        self.probed=set()
        self.coverage_uncertain=False
        self.stale=set()
        self.resize_unavailable=False
        self.anchor_direction=None

    def _prepare_layout(self, frame, before_search=False):
        from .sidebar_layout import preflight_width, requested_width
        resize=getattr(self.adapter,"resize",None)
        if self.resize_unavailable or resize is None or not getattr(self.adapter,"can_resize",True):
            return frame
        initial=preflight_width(self.model,frame) if before_search else None
        while True:
            visible=self._visible(frame)
            if (visible is not None and visible[0]==len(self.model.path)-1) or self._ocr_leaf(frame) is not None:
                return frame
            clipped=requested_width(self.model,frame)
            wanted=max(initial or 0,clipped or 0)
            if not wanted:
                return frame
            self.adapter.verify(frame)
            reason="Sidebar preflight for full target path" if initial is not None else "Sidebar clipping detected"
            self.report(f"{reason}; requesting width {wanted} (was {frame.region[2]}).")
            resize(frame,wanted)
            fresh=self.adapter.observe()
            if fresh.region[2] <= frame.region[2]+3:
                self.resize_unavailable=True
                self.report("Sidebar width unchanged; continuing with database navigation.")
                return fresh
            self.report(f"Sidebar widened: {frame.region[2]} -> {fresh.region[2]}.")
            self.notches=1; self.pixels_per_notch=None
            frame=fresh
            initial=None
            if fresh.region[2] < wanted-3:
                # Both native adapters request the final width in one drag,
                # bounded by the usable window. Do not retry at that limit.
                self.resize_unavailable=True
                self.report("Sidebar reached available width; continuing with database navigation.")
                return fresh

    def _visible(self, frame):
        for index in range(len(self.model.path)-1,-1,-1):
            row=self.model.unique(frame,self.model.path[index])
            if row is None and index and not self.model.path[index].get('unique'):
                parent=self.model.path[index-1]
                # Localize a duplicate even if the root is offscreen. The
                # same scope proof is required as during normal descent.
                parent_row=self.model.unique(frame,parent)
                row,_=self.model.scoped(frame,parent,self.model.path[index],parent_row,None)
            if row is not None:
                return index,row
        return None

    def _hint(self,frame,target=None):
        pairs=[target] if target is not None else list(zip(self.model.path,self.model.path[1:]))[::-1]
        for parent,child in pairs:
            hint=self.model.distance_hint(frame,parent,child)
            if hint is not None:
                return hint
        return None

    def _direction_hint(self,frame):
        # A visible but unscoped duplicate caption may justify braking, not
        # discarding stronger positional evidence from known sibling branches.
        # Prefer the deepest useful level of the requested path.
        for parent,child in reversed(list(zip(self.model.path,self.model.path[1:]))):
            hint=self.model.distance_hint(frame,parent,child,candidate_brake=False)
            if hint:
                return 1 if hint>0 else -1
        return None

    def _paced_notches(self,frame,target,single,direction=None):
        if single:
            return 1
        hint=self._hint(frame,target)
        if hint is None:
            return self.notches
        if direction is not None and hint != 0 and hint*direction < 0:
            return self.notches
        gaps=[b.y-a.y for a,b in zip(frame.rows,frame.rows[1:]) if b.y>a.y]
        if hint==0 or not gaps or self.pixels_per_notch is None:
            return 1 if hint==0 else self.notches
        pitch=median(gaps)
        # Approach in progressively shorter steps. The hint is approximate;
        # actual image displacement still bounds the overlapping page size.
        distance=abs(hint)*pitch
        if distance<frame.region[3]:
            return min(self.notches,max(1,int(distance*.65/self.pixels_per_notch)))
        return self.notches

    def _ocr_leaf(self, frame):
        leaf = self.model.path[-1]
        if not leaf.get('unique'):
            return None
        hits = [r for r in frame.rows if r.confidence >= .9
                and self.model.ocr_matcher.candidate(r.text) == leaf['id']]
        return hits[0] if len(hits) == 1 else None

    def _leaf_visible(self, frame):
        found = self._visible(frame)
        return found is not None and found[0] == len(self.model.path)-1

    def _try_clipped_leaf(self,frame,parent_row=None):
        leaf=self.model.path[-1]
        confirm=getattr(self.adapter,'confirm',None)
        if confirm is None or not leaf.get('unique'):
            return frame,None
        candidate=self.model.abbreviated(frame,leaf)
        ocr = self._ocr_leaf(frame)
        if candidate is None and ocr is not None:
            candidate = ocr
        strong = candidate is not None
        if ocr is not None:
            self.report(f'OCR candidate {ocr.text!r} for {leaf["name"]!r}; confirming selection.')
        if candidate is None and parent_row is not None:
            # For a badly read clipped name, rank non-destructive selection
            # candidates only in the proven branch. The footer, never the
            # similarity score, is what can authorize a leaf result.
            parent=self.model.path[-2]
            anchors=self.model.anchors(frame,parent['id'],parent_row)
            inside=self.model.descendants(parent['id'])
            stop=next((r.y for r,i in anchors if r.y>parent_row.y and i not in inside),float('inf'))
            candidates=[r for r in frame.rows if parent_row.y<r.y<stop and r.x>parent_row.x+4
                        and not self.model.ids(r)]
            ranked=[(SequenceMatcher(None,compact(r.text),compact(leaf['name'])).ratio(),r) for r in candidates]
            ranked.sort(key=lambda item:item[0],reverse=True)
            if ranked and ranked[0][0]>=.5:
                candidate=ranked[0][1]
        if candidate is None:
            return frame,None
        key=(frame.fingerprint,candidate.text,candidate.y)
        if not strong and key in self.probed:
            return frame,None
        self.probed.add(key)
        # A unique OCR/abbreviation hypothesis is resolved locally, not by
        # scrolling away after one failed footer read or selection repaint.
        for attempt in range(3 if strong else 1):
            fresh,hit=confirm(frame,candidate,leaf['name'])
            if hit is not None:
                self.report('Selection independently confirmed.')
                return fresh,hit
            self.report(f'Selection confirmation did not succeed (attempt {attempt+1}).')
            if not strong:
                return fresh,None
            if self._leaf_visible(fresh):
                return fresh,self._visible(fresh)[1]
            candidate = self.model.abbreviated(fresh,leaf) or self._ocr_leaf(fresh)
            if candidate is None:
                # Selection color can obscure a caption for one OCR capture.
                fresh=self.adapter.observe()
                if self._leaf_visible(fresh):
                    return fresh,self._visible(fresh)[1]
                candidate=self.model.abbreviated(fresh,leaf) or self._ocr_leaf(fresh)
            if candidate is None:
                raise ValueError(f'Visible candidate for {leaf["name"]!r} disappeared during selection confirmation; no scroll issued.')
            frame=fresh
        raise ValueError(f'Visible candidate for {leaf["name"]!r} could not be independently confirmed; no scroll issued.')

    def _step(self, frame, direction, single=False, target=None):
        used=self._paced_notches(frame,target,single,direction)
        try:
            self.adapter.verify(frame)
            self.adapter.scroll(frame,direction,used)
        except StaleFrame:
            self.report('Reobserve changed frame before scrolling; direction unchanged.')
            return self.adapter.observe(),False
        new=self.adapter.observe()
        if frame.region!=new.region:
            raise StaleFrame('Playlist viewport resized during navigation.')
        shift=displacement(frame.profile,new.profile)
        if shift==0:
            if (self._leaf_visible(new) or self._ocr_leaf(new) is not None
                    or self.model.abbreviated(new,self.model.path[-1]) is not None):
                return new,False
            # The first capture can be a stale paint. Reobserve, then send one
            # physical step. Only a second stationary view establishes an end.
            new=self.adapter.observe()
            shift=displacement(frame.profile,new.profile)
            if shift==0:
                # Reobservation can recover a caption missed in the first OCR.
                # Return it to the controller before issuing another wheel step.
                if (self._leaf_visible(new) or self._ocr_leaf(new) is not None
                        or self.model.abbreviated(new,self.model.path[-1]) is not None):
                    return new,False
                try:
                    self.adapter.verify(new)
                    self.adapter.scroll(new,direction,1)
                except StaleFrame:
                    return self.adapter.observe(),False
                new=self.adapter.observe(); shift=displacement(frame.profile,new.profile)
                if shift==0:
                    new=self.adapter.observe(); shift=displacement(frame.profile,new.profile)
                used=1
        if frame.region!=new.region:
            raise StaleFrame('Playlist viewport resized during navigation.')
        if shift==0:
            self.notches=1
            self.report('Physical scroll endpoint confirmed.')
            return new,True
        # Unknown displacement is not an endpoint or a reason to reverse.
        # Learn speed only from measured movement in the intended direction.
        self.notches=1
        if shift is not None and shift*direction<0:
            height=frame.region[3]
            # Ramp only from measured displacement to preserve overlap and
            # avoid a large jump after a short partial wheel movement.
            sample=abs(shift)/used
            # A partial movement at a boundary (or a small ambiguous image
            # translation) is not evidence that the wheel has become slower.
            if self.pixels_per_notch is None or sample >= self.pixels_per_notch*.5:
                self.pixels_per_notch=sample
            # The captured region includes a fixed header and partial rows.
            # Keep two complete row anchors plus one row of header/edge
            # allowance, rather than consuming 80% of the whole rectangle.
            gaps=[b.y-a.y for a,b in zip(new.rows,new.rows[1:]) if b.y>a.y]
            pitch=median(gaps) if gaps else 0
            budget=min(height*.8,height-3*pitch) if pitch else height*.65
            self.notches=max(1,min(used*2,int(budget/self.pixels_per_notch)))
        elif used>1:
            self.coverage_uncertain=True
        self.report(f'Scroll direction={direction:+d}, steps={used}, pixels={shift}, next={self.notches}.')
        return new,False

    def _pages(self,frame,direction,single=False,target=None):
        self.notches=1
        seen={frame.fingerprint}
        repeated=set()
        while True:
            frame,ended=self._step(frame,direction,single,target)
            old_region=frame.region
            frame=self._prepare_layout(frame)
            if frame.region != old_region:
                seen.clear(); repeated.clear()
            # Confirm before considering any ancestor or direction hint. Keep
            # the refreshed native token inside this generator as well.
            hit=None
            if not self._leaf_visible(frame):
                parent_row=self.model.unique(frame,target[0]) if target and target[1]==self.model.path[-1] else None
                frame,hit=self._try_clipped_leaf(frame,parent_row)
            # Check even a repeated/last view before deciding there is no progress.
            yield frame,hit
            if hit is not None:
                return
            if ended:
                return
            if frame.fingerprint in seen:
                # A stale/repainted frame is not an endpoint. Retry once in
                # the same direction with a physical step; never reverse on
                # this evidence alone.
                if frame.fingerprint in repeated:
                    raise ValueError('Repeated viewport without verified scroll progress; direction unchanged.')
                repeated.add(frame.fingerprint)
                self.notches=1
                self.report('Repeated viewport; recheck in the same direction.')
            seen.add(frame.fingerprint)

    def _finish(self,frame,row):
        self.adapter.verify(frame)
        self.report(f'Localized database playlist ID {self.model.path[-1]["id"]}.')
        return frame,row

    def _parent_row(self,frame,parent,previous_frame=None,previous_row=None):
        row=self.model.unique(frame,parent)
        if row is not None or previous_row is None or previous_frame is None:
            return row
        shift=displacement(previous_frame.profile,frame.profile)
        y=previous_row.y+(shift if shift is not None else 0)
        matches=[r for r in frame.rows if parent['id'] in self.model.ids(r)
                 and abs(r.y-y)<=4 and abs(r.x-previous_row.x)<=5]
        # The previous verified parent may remain on screen after expansion.
        # For a duplicate name never reacquire it from an unknown scroll jump.
        return matches[0] if len(matches)==1 and shift is not None else None

    def _collection(self,frame):
        rows=[r for r in frame.rows if re.fullmatch(r'(?:v )?collection(?:\s*\+)?',label(r.text)) and r.confidence>=.9]
        if len(rows)==1:
            return rows[0]
        return None

    def locate(self):
        # A repaint is not a permanent failure. Restart localization from the
        # current viewport, not from the top of the tree or a new NAS scan.
        while True:
            frame=self.adapter.observe()
            try:
                return self._locate(self._prepare_layout(frame, before_search=True))
            except StaleFrame as error:
                if frame.fingerprint in self.stale:
                    raise ValueError(f'Navigation view repeatedly changes before input: {error}') from error
                self.stale.add(frame.fingerprint)
                self.report('Re-localizing current viewport after repaint.')

    def _locate(self,frame):
        path=self.model.path
        found=self._visible(frame)
        if found is None or found[0] < len(path)-1:
            frame,hit=self._try_clipped_leaf(frame)
            if hit is not None:
                return self._finish(frame,hit)
            found=self._visible(frame)
        if found is None:
            # Seek an existing path anchor, not every ancestor separately.
            # Collection itself may be collapsed; expand it with Right once.
            collection=self._collection(frame)
            if collection is not None and not any(self.model.ids(r) for r in frame.rows):
                self.adapter.verify(frame); self.adapter.expand(frame,collection)
                frame=self._prepare_layout(self.adapter.observe()); found=self._visible(frame)
                if not self._leaf_visible(frame):
                    frame,hit=self._try_clipped_leaf(frame)
                    if hit is not None:
                        return self._finish(frame,hit)
                    found=self._visible(frame)
        if found is None:
            expanded_collection=False
            hint=self._direction_hint(frame)
            if hint is not None:
                self.anchor_direction=hint
            # A repaint or blank OCR page must not reset a known direction
            # to the historical default of seeking the root upwards.
            established=self.anchor_direction is not None
            first=self.anchor_direction if established else -1
            if established:
                self.report('Database sibling position indicates target '+('down' if first>0 else 'up')+'.')
            # A direction hint is a preference, not proof of coverage. An
            # exploratory pass interrupted by a better hint has not reached
            # its endpoint. Track completed physical passes independently.
            direction=first
            endpoints=set()
            while direction not in endpoints:
                if established or direction!=first:
                    self.anchor_direction=direction
                redirect=None
                self.report('Seek database path anchor '+('up' if direction<0 else 'down')+'.')
                for frame,hit in self._pages(frame,direction):
                    if hit is not None:
                        return self._finish(frame,hit)
                    found=self._visible(frame)
                    if found is not None:
                        break
                    collection=self._collection(frame)
                    if collection is not None and not expanded_collection and not any(self.model.ids(r) for r in frame.rows):
                        self.adapter.verify(frame); self.adapter.expand(frame,collection)
                        frame=self._prepare_layout(self.adapter.observe()); found=self._visible(frame)
                        expanded_collection=True
                        if not self._leaf_visible(frame):
                            frame,hit=self._try_clipped_leaf(frame)
                            if hit is not None:
                                return self._finish(frame,hit)
                            found=self._visible(frame)
                        if found is not None:
                            break
                        # Expanding Collection replaced the generator's frame.
                        # Restart the same pass with the new token/geometry.
                        redirect=direction
                        break
                    if not established:
                        hint=self._direction_hint(frame)
                        if hint is not None:
                            self.anchor_direction=hint
                            established=True
                            if hint!=direction:
                                self.report('Database sibling position resolves initial search direction; seek '+('down' if hint>0 else 'up')+'.')
                                redirect=hint
                                break
                else:
                    # _pages returns only after a physically confirmed end.
                    endpoints.add(direction)
                if found is not None:
                    break
                if redirect is not None:
                    direction=redirect
                else:
                    direction=-direction
                    if direction not in endpoints:
                        self.report('Opposite endpoint has not been searched; continue from current viewport.')
        if found is None:
            raise ValueError('No database path anchor localized in the visible playlist tree.')
        index,row=found
        while index<len(path)-1:
            parent,child=path[index:index+2]
            self.report(f'Seek child {child["name"]!r} of database playlist ID {parent["id"]}.')
            hit,depth=self.model.scoped(frame,parent,child,row,None)
            deepest=self._visible(frame)
            if deepest is not None and deepest[0]>index:
                index,row=deepest; continue
            if hit is None and index==len(path)-2:
                previous=frame
                frame,hit=self._try_clipped_leaf(frame,row)
                if hit is not None:
                    return self._finish(frame,hit)
                if frame.token != previous.token:
                    row=self._parent_row(frame,parent,previous,row)
                deepest=self._visible(frame)
                if deepest is not None and deepest[0]>index:
                    index,row=deepest; continue
            if hit is None and row is not None:
                # Right-arrow is idempotent expansion (not a disclosure toggle).
                # Do not expand an already observed subtree merely because the
                # particular child is not visible yet.
                anchors=self.model.anchors(frame,parent['id'],row)
                inside=self.model.descendants(parent['id'])-{parent['id']}
                if not any(i in inside and r.y>row.y for r,i in anchors):
                    self.adapter.verify(frame)
                    self.adapter.expand(frame,row)
                    previous,previous_row=frame,row
                    frame=self.adapter.observe()
                    row=self._parent_row(frame,parent,previous,previous_row)
                    hit,depth=self.model.scoped(frame,parent,child,row,depth)
                    if hit is None and not self._leaf_visible(frame):
                        previous=frame
                        frame,confirmed=self._try_clipped_leaf(frame,row if index==len(path)-2 else None)
                        if confirmed is not None:
                            return self._finish(frame,confirmed)
                        if frame.token != previous.token:
                            row=self._parent_row(frame,parent,previous,row)
                    deepest=self._visible(frame)
                    if deepest is not None and deepest[0]>index:
                        index,row=deepest; continue
            if hit is not None:
                index+=1; row=hit; continue
            self.coverage_uncertain=False
            # A full forward pass is not interrupted by an unknown OCR row.
            # Only if physical coverage was uncertain after a larger wheel
            # step, make one single-step pass back from the actual endpoint.
            hint=self.model.distance_hint(frame,parent,child,candidate_brake=False)
            # After expansion the parent is normally above the desired child.
            # If it has moved out of view, observed sibling positions may
            # provide a more accurate direction than blindly going down.
            first=-1 if row is None and hint is not None and hint<0 else 1
            directions=[(first,False)]
            # A local alphabetic hint is not proof of global order. When the
            # parent is offscreen the other side may contain an appended row.
            opposite_needed = row is None
            while directions:
                direction,single=directions.pop(0)
                self.anchor_direction=direction
                for frame,confirmed in self._pages(frame,direction,single,target=(parent,child)):
                    if confirmed is not None:
                        return self._finish(frame,confirmed)
                    deepest=self._visible(frame)
                    if deepest is not None and deepest[0]>index:
                        index,row=deepest; hit=row; break
                    parent_row=self.model.unique(frame,parent)
                    hit,depth=self.model.scoped(frame,parent,child,parent_row,depth)
                    if hit is not None:
                        index+=1; row=hit; break
                if hit is not None:
                    break
                if opposite_needed:
                    opposite_needed=False
                    self.report('Parent was offscreen; search the unvisited direction from the physical endpoint.')
                    directions.append((-direction,self.coverage_uncertain))
                elif self.coverage_uncertain and not single and not directions:
                    self.report('Coverage uncertain after measured pages; one single-step return pass from endpoint.')
                    directions.append((-direction,True))
            if hit is None:
                raise ValueError(f'Physical scroll pass completed without localizing {child["name"]!r}.')
        return self._finish(frame,row)

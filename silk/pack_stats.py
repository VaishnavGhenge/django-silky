"""Totals over packed queries, read from each pack's groups instead of single queries.

A group holds the count, total and maximum time of the queries with one SQL
template, stack and plan, so a request with hundreds of queries costs a handful
of additions here. The callers add the figures for queries stored as rows.
"""
from silk import packing
from silk.packing import G_COUNT, G_FIRST, G_MAX, G_SQL, G_STACK, G_TOTAL
from silk.utils.prefs import N1_MIN

CHUNK = 500


def _packs():
    from silk.models import QueryPack
    return QueryPack.objects.all()


def labels():
    """{text id: pattern hash or code location}."""
    from silk.models import SharedText
    return dict(SharedText.objects.values_list('id', 'label'))


def _label(group, column, known):
    ref = group[column]
    if ref not in known:
        kind = packing.SQL if column == G_SQL else packing.STACK
        known[ref] = packing.label_of(kind, packing.missing_text(kind, ref))
    return known[ref] or ''


class Total:
    """Figures for one pattern or one line of code."""
    __slots__ = ('calls', 'us', 'max_us', 'requests', 'sample', 'repeats')

    def __init__(self, sample):
        self.calls = self.us = self.max_us = self.requests = self.repeats = 0
        self.sample = sample


def totals(column, repeat_min=N1_MIN, packs=None):
    """{pattern_hash or code_location: Total} over *packs*, a QueryPack queryset. column: G_SQL or G_STACK."""
    known, out = labels(), {}
    packs = (_packs() if packs is None else packs).order_by('pk').values_list('pk', 'group_data')
    for pack_id, blob in packs.iterator(chunk_size=CHUNK):
        counts = {}
        for g in packing.read(blob):
            label = _label(g, column, known)
            total = out.get(label)
            if total is None:
                total = out[label] = Total(packing.packed_id(pack_id, g[G_FIRST]))
            total.calls += g[G_COUNT]
            total.us += g[G_TOTAL]
            if g[G_MAX] > total.max_us:
                total.max_us = g[G_MAX]
            counts[label] = counts.get(label, 0) + g[G_COUNT]
        for label, n in counts.items():
            out[label].requests += 1
            if n >= repeat_min:
                out[label].repeats += 1
    return out


def add_totals(rows, name, found):
    """Add the Totals in *found* to *rows*, dicts from a GROUP BY *name* over silk_sqlquery, slowest first."""
    rows = {r[name] or '': r for r in rows}
    for label, t in found.items():
        r = rows.setdefault(label, {name: label, 'calls': 0, 'total': 0, 'requests': 0, 'sample': t.sample})
        r['calls'] += t.calls
        r['total'] = (r['total'] or 0) + t.us / 1000
        r['requests'] += t.requests
        if name == 'pattern_hash':
            r['max'] = max(r.get('max') or 0, t.max_us / 1000)
            r['avg'] = r['total'] / r['calls']
    return sorted(rows.values(), key=lambda r: -(r['total'] or 0))


class Matches:
    """The packed queries of one pattern (column G_SQL) or one line of code (G_STACK)."""

    def __init__(self, column, label, pattern_hash=None):
        self.packs = []   # (pack id, request id, matching groups)
        known = labels()
        for pack_id, request_id, blob in _packs().order_by('pk').values_list('pk', 'request_id', 'group_data').iterator(chunk_size=CHUNK):
            groups = [g for g in packing.read(blob) if _label(g, column, known) == label
                      and (pattern_hash is None or _label(g, G_SQL, known) == pattern_hash)]
            if groups:
                self.packs.append((pack_id, request_id, groups))
        self.total = self.sum(g for _, _, groups in self.packs for g in groups)

    def sum(self, groups):
        total = Total(None)
        for g in groups:
            total.calls += g[G_COUNT]
            total.us += g[G_TOTAL]
            total.max_us = max(total.max_us, g[G_MAX])
        total.requests = len(self.packs)
        if self.packs:
            pack_id, _, groups = self.packs[0]
            total.sample = packing.packed_id(pack_id, min(g[G_FIRST] for g in groups))
        return total

    def per_request(self):
        return {request_id: sum(g[G_COUNT] for g in groups) for _, request_id, groups in self.packs}

    def by(self, column):
        """{label: Total} of these queries by the other column."""
        known, out = labels(), {}
        for pack_id, _, groups in self.packs:
            for g in groups:
                label = _label(g, column, known)
                total = out.setdefault(label, Total(packing.packed_id(pack_id, g[G_FIRST])))
                total.calls += g[G_COUNT]
                total.us += g[G_TOTAL]
        return out

    def times(self, limit):
        """Durations in ms of the first *limit* queries."""
        out, ids = [], [p[0] for p in self.packs]
        for start in range(0, len(ids), CHUNK):
            wanted = {p[0]: p[2] for p in self.packs[start:start + CHUNK]}
            for pack_id, groups, rows in _packs().filter(pk__in=list(wanted)).order_by('pk').values_list('pk', 'group_data', 'query_data'):
                groups, rows = packing.read(groups), packing.read(rows)
                hit = {i for i, g in enumerate(groups) if g in wanted[pack_id]}
                out += [d / 1000 for g, d in zip(rows['g'], rows['d']) if g in hit]
                if len(out) >= limit:
                    return out[:limit]
        return out


def newest_times(limit):
    """[(pattern_hash, ms)] of the newest packed queries, at least *limit* of them when there are that many."""
    known, out = labels(), []
    for groups, rows in _packs().order_by('-pk').values_list('group_data', 'query_data').iterator(chunk_size=CHUNK):
        shapes = [_label(g, G_SQL, known) for g in packing.read(groups)]
        rows = packing.read(rows)
        out += [(shapes[g], d / 1000) for g, d in zip(rows['g'], rows['d'])]
        if len(out) >= limit:
            break
    return out


def locations():
    """Every code location a packed query ran from."""
    known = labels()
    return {_label(g, G_STACK, known) for blob in _packs().values_list('group_data', flat=True).iterator(chunk_size=CHUNK)
            for g in packing.read(blob)} - {''}

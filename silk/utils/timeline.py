"""Profiled blocks and SQL queries on one time axis, for the timeline chart."""
from collections import Counter

from silk.utils.sql_patterns import sql_table, sql_type

MAX_BLOCKS = 300
MAX_QUERIES = 600
TOUCHING = 0.001   # ms; positions are floats, so a block can seem to start before the previous one ended


def ticks(total):
    """Round axis values from 0 up to `total` ms, about five of them, as [{'ms', 'x'}]."""
    if not total or total <= 0:
        return []
    step = 10 ** -3
    while total / step > 6:
        for factor in (2, 2.5, 2):
            step *= factor
            if total / step <= 6:
                break
    out, i = [], 0
    while i * step <= total:
        out.append({'ms': i * step, 'x': i * step / total * 100})
        i += 1
    return out


def _place(item, start, total):
    """Add 'x' and 'w' in percent, clipped to the axis; None when the item lies outside it."""
    lo = (item['start_time'] - start).total_seconds() * 1000
    hi = lo + (item['time_taken'] or 0)
    if hi < 0 or lo > total - TOUCHING:
        return None
    lo, hi = max(0, lo), min(total, hi)
    return {**item, 'lo': lo, 'hi': hi, 'x': lo / total * 100, 'w': (hi - lo) / total * 100}


def _lanes(blocks):
    """Give each block a 'lane': one below the block it ran in, further down when that spot is taken."""
    ends, open_blocks = [], []
    for b in sorted(blocks, key=lambda b: (b['lo'], -b['hi'])):
        open_blocks = [o for o in open_blocks if o['hi'] > b['lo'] + TOUCHING]
        lane = max((o['lane'] + 1 for o in open_blocks if o['hi'] >= b['hi']), default=0)
        while lane < len(ends) and ends[lane] > b['lo'] + TOUCHING:
            lane += 1
        ends.extend([0] * (lane + 1 - len(ends)))
        ends[lane] = b['hi']
        b['lane'] = lane
        open_blocks.append(b)
    return len(ends)


def timeline(start, total, profiles, queries, repeat_min):
    """Chart data for `total` ms from `start`, or None when nothing was recorded in it.

    The longest blocks and queries are kept when there are more than can be told apart.
    """
    if not total or total <= 0:
        return None
    rows = profiles.order_by('-time_taken').values(
        'pk', 'name', 'func_name', 'file_path', 'line_num', 'start_time', 'time_taken', 'exception_raised')[:MAX_BLOCKS]
    blocks = [b for b in (_place(r, start, total) for r in rows) if b]
    lanes = _lanes(blocks)
    repeats = Counter(queries.order_by().values_list('pattern_hash', flat=True))
    rows = queries.order_by('-time_taken').values('pk', 'query', 'pattern_hash', 'start_time', 'time_taken')[:MAX_QUERIES]
    ran = []
    for r in rows:
        q = _place(r, start, total)
        if q:
            n = repeats[q['pattern_hash']] if q['pattern_hash'] else 1
            q.update(type=sql_type(q['query']), table=sql_table(q.pop('query')), repeats=n if n >= repeat_min else 0)
            ran.append(q)
    if not blocks and not ran:
        return None
    return {'blocks': blocks, 'lanes': lanes, 'queries': sorted(ran, key=lambda q: q['x']), 'ticks': ticks(total),
            'repeated': any(q['repeats'] for q in ran), 'left_out': sum(repeats.values()) - len(rows)}

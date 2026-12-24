"""Data for the Profiling page: silk_profile runs grouped into code blocks, and cProfile output.

A code block is every run sharing a name, function, file and line. Run stats
and SQL stats are read in two grouped queries, because joining the queries
table would multiply each run's time by its query count.
"""
import math
import re

from django.db.models import Count, F, Max, Q, Sum, Window
from django.db.models.functions import RowNumber

from silk.utils.flame import flame, load_stats, own_time_split, stats_rows

BLOCK_FIELDS = ('name', 'func_name', 'file_path', 'line_num')
BLOCK_SORTS = {'total': 'total', 'avg': 'avg', 'count': 'runs', 'max': 'max'}
RUNS_SHOWN = 5
STRIP_RUNS = 40     # newest runs drawn per block in the list
WRAPPER_SHARE = 0.95   # a block that passes on this much of its time to another one only wraps it
CHART_RUNS = 200    # newest runs drawn in the panel
CPROFILE_MAX = 200

_CPROFILE_HEAD = re.compile(r'([\d,]+) function calls.*? in ([\d.]+) seconds')
_CPROFILE_ROW = re.compile(r'^\s*([\d/]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+(.+)$')
_CPROFILE_FN = re.compile(r'^(.*):(\d+)\((.*)\)$')


def _key(row):
    return tuple(row[f] for f in BLOCK_FIELDS)


def blocks(qs, sort='total'):
    """One row per code block, sorted by `sort` (total, avg, count or max)."""
    runs = list(qs.order_by().values(*BLOCK_FIELDS).annotate(
        runs=Count('id'), total=Sum('time_taken'), max=Max('time_taken'),
        newest=Max('id'), raised=Count('id', filter=Q(exception_raised=True))))
    sql = {_key(r): r for r in qs.order_by().values(*BLOCK_FIELDS).annotate(
        sql_n=Count('queries'), sql_ms=Sum('queries__time_taken'))}
    top = max((r['total'] or 0 for r in runs), default=0) or 1
    rows = []
    for r in runs:
        s = sql.get(_key(r), {})
        total = r['total'] or 0
        rows.append({
            **r, 'id': r['newest'], 'total': total, 'max': r['max'] or 0, 'avg': total / r['runs'],
            'raised': r['raised'] or 0,
            'avg_q': (s.get('sql_n') or 0) / r['runs'],
            'sql_share': min(100, (s.get('sql_ms') or 0) / total * 100) if total else 0,
            'bar': max(2, total / top * 100),
        })
    key = BLOCK_SORTS.get(sort, 'total')
    rows.sort(key=lambda b: -b[key])
    return rows


def run_strips(qs, rows):
    """Put each block's newest runs in row['dots'], placed on one logarithmic axis shared by `rows`.

    Returns the axis ticks as [{'ms', 'x'}]. The axis covers whole powers of ten, so a
    10 ms run and a 10 s run of different blocks can both be read off it.
    """
    from silk.models import Profile
    by_key = {_key(r): r for r in rows}
    # A subquery keeps annotations of saved filters away from the window.
    runs = (Profile.objects.filter(pk__in=qs.order_by().values('pk'), time_taken__isnull=False)
            .annotate(nth=Window(RowNumber(), partition_by=[F(f) for f in BLOCK_FIELDS], order_by=F('id').desc()))
            .filter(nth__lte=STRIP_RUNS).order_by('id').values(*BLOCK_FIELDS, 'time_taken', 'exception_raised'))
    found = [(by_key[_key(r)], max(r['time_taken'], .01), r['exception_raised']) for r in runs if _key(r) in by_key]
    if not found:
        return []
    lo = math.floor(math.log10(min(ms for _, ms, _ in found)))
    hi = max(lo + 1, math.ceil(math.log10(max(ms for _, ms, _ in found))))
    for row, ms, raised in found:
        row.setdefault('dots', []).append({'ms': ms, 'raised': raised, 'x': (math.log10(ms) - lo) / (hi - lo) * 100})
    return [{'ms': 10.0 ** e, 'x': (e - lo) / (hi - lo) * 100} for e in range(lo, hi + 1)]


def runs_over_time(qs):
    """The newest runs of one block as dots: 'x' by time, 'y' by duration, both in percent."""
    runs = list(qs.filter(time_taken__isnull=False).order_by('-start_time')
                .values('pk', 'request_id', 'request__path', 'start_time', 'time_taken', 'exception_raised')[:CHART_RUNS])
    if len(runs) < 2:
        return None
    first, last = runs[-1]['start_time'], runs[0]['start_time']
    span = (last - first).total_seconds() or 1
    top = max(r['time_taken'] for r in runs) or 1
    for r in runs:
        r['x'] = (r['start_time'] - first).total_seconds() / span * 100
        r['y'] = r['time_taken'] / top * 100
    return {'runs': runs, 'first': first, 'last': last, 'top': top}


def slow_blocks(silk_request, share, limit=3):
    """blocks() of one request that spend at least `share` of its time outside SQL, slowest first.

    A block that does little more than call another listed block is left out, since the inner one says where the time went.
    """
    total = silk_request.time_taken or 0
    if not total:
        return []
    qs = silk_request.profile_set.all()
    found = [b for b in blocks(qs) if b['total'] * (100 - b['sql_share']) / 100 >= total * share]
    if len(found) > 1:
        spans = {pk: (start, end) for pk, start, end in
                 qs.filter(pk__in=[b['id'] for b in found]).values_list('pk', 'start_time', 'end_time')}

        def wraps(outer, inner):
            (a, b), (c, d) = spans[outer['id']], spans[inner['id']]
            return (outer['runs'] == inner['runs'] and inner['total'] >= outer['total'] * WRAPPER_SHARE
                    and None not in (a, b, c, d) and a <= c and d <= b and (a, b) != (c, d))

        found = [b for b in found if not any(wraps(b, other) for other in found if other is not b)]
    return [{**b, 'pct': min(100, b['total'] / total * 100)} for b in found[:limit]]


def block_detail(qs, profile_id):
    """The block that profile `profile_id` belongs to, with its slowest runs."""
    sample = qs.filter(pk=profile_id).values(*BLOCK_FIELDS).first()
    if not sample:
        return None
    runs_qs = qs.filter(**sample)
    stats = blocks(runs_qs)[0]
    chart = runs_over_time(runs_qs)
    if chart:
        chart['avg_y'] = min(100, stats['avg'] / chart['top'] * 100)
    runs = list(runs_qs.select_related('request').annotate(nq=Count('queries')).order_by('-time_taken')[:RUNS_SHOWN])
    return {
        **sample, 'stats': stats,
        'chart': chart,
        'runs': runs,
    }


def cprofile_requests(qs):
    """Requests that carry cProfile output, slowest first. The output itself is not loaded."""
    return list(qs.exclude(pyprofile='').select_related('response')
                .only('id', 'method', 'path', 'view_name', 'time_taken', 'start_time', 'num_sql_queries',
                      'response__status_code')
                .order_by('-time_taken')[:CPROFILE_MAX])


def parse_cprofile(text, sort='cumtime'):
    """Function rows from pstats text output, with bars scaled to the largest value of `sort`."""
    head = _CPROFILE_HEAD.search(text or '')
    rows = []
    for line in (text or '').splitlines():
        m = _CPROFILE_ROW.match(line)
        if not m:
            continue
        fn = _CPROFILE_FN.match(m.group(6))
        rows.append({
            'ncalls': m.group(1), 'tottime': float(m.group(2)) * 1000, 'cumtime': float(m.group(4)) * 1000,
            'name': fn.group(3) if fn else m.group(6), 'file': fn.group(1) if fn else '',
            'line': fn.group(2) if fn else '',
        })
    if sort not in ('cumtime', 'tottime'):
        sort = 'cumtime'
    return {
        'calls': head.group(1) if head else '',
        'ms': float(head.group(2)) * 1000 if head else 0,
        'rows': _ranked(rows, sort), 'sort': sort,
    }


def _ranked(rows, sort):
    rows.sort(key=lambda r: -r[sort])
    top = rows[0][sort] if rows and rows[0][sort] else 1
    for r in rows:
        r['bar'] = r[sort] / top * 100
        r['value'] = r[sort]
    return rows


def cprofile_page(silk_request, sort='cumtime', with_flame=True):
    """parse_cprofile() of a request with its own-time split, and a flame graph when its .prof file can be read.

    The stored text stops at 256 lines and rounds to milliseconds, so the file is used for the rows too.
    """
    data = parse_cprofile(silk_request.pyprofile, sort)
    stats = load_stats(silk_request.prof_file)
    if stats:
        data['rows'] = _ranked(stats_rows(stats), data['sort'])
        data['flame'] = flame(stats) if with_flame else None
        data['ms'] = sum(r['tottime'] for r in data['rows'])
    data['split'] = own_time_split(data['rows'], data['ms'])
    return data

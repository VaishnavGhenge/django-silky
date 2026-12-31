"""Aggregate recorded SQL by query shape (pattern) and by calling line (hotspot).

Grouping uses SQLQuery.pattern_hash and SQLQuery.code_location, which are
filled when a query is saved, so everything here is a GROUP BY in the database.
No aggregate touches the SQL text column itself: it is a LOB on Oracle, which
cannot be grouped or compared.
"""
import re
from collections import Counter

import sqlparse
from django.db import connections
from django.db.models import Avg, Count, Max, Min, Sum

from silk import pack_stats
from silk.utils import aggregate_cache
from silk.utils.insights import app_frame, repeat_kind, suggest_fix
from silk.utils.prefs import N1_MIN
from silk.utils.sql_params import display_sql

# A pattern that runs this many times inside one request is flagged as repeating.
# This is the default; each viewer can change it in Settings.
REPEAT_MIN = N1_MIN
P95_SAMPLE = 20000      # newest queries read to estimate each pattern's p95
SLOW_PATTERN_MS = 100   # the "p95 ≥" chip on the SQL page
_TABLE = re.compile(r'\bEXTRACT\s*\(\s*\w+\s+FROM\b|\b(?:FROM|INTO|UPDATE)\s+[`"\[]?([\w.]+)', re.I)
_TYPE = re.compile(r'^\s*(SELECT|INSERT|UPDATE|DELETE)\b', re.I)


def sql_type(sql):
    m = _TYPE.match(sql or '')
    return m.group(1).upper() if m else 'OTHER'


def sql_table(sql):
    return next((m.group(1) for m in _TABLE.finditer(sql or '') if m.group(1)), '?')


_LITERAL = re.compile(r"""'(?:[^']|'')*'|%s|(?<![\w."`\[])\d+(?:\.\d+)?\b""")
_SELECT_PART = re.compile(r'[(),]|\bFROM\b', re.I)
_CLAUSE = re.compile(r'[()]|\b(?:WHERE|GROUP BY|HAVING|ORDER BY|LIMIT|OFFSET|FETCH|FOR UPDATE|UNION|INTERSECT|EXCEPT)\b', re.I)
_EXPRESSION = re.compile(r'\(|^DISTINCT\b|\bCASE\b', re.I)
BRIEF_READ = 20000   # characters of a query that brief_sql() looks at


def _top_level(pattern, text):
    """Matches of `pattern` outside parentheses. The pattern has to match the parentheses too."""
    depth = 0
    for m in pattern.finditer(text):
        if m.group() == '(':
            depth += 1
        elif m.group() == ')':
            depth -= 1
        elif not depth:
            yield m


def _unwrap_where(text):
    """'WHERE (a AND b) ORDER BY c' without the parentheses Django puts around the whole condition."""
    if not text.upper().startswith('WHERE ('):
        return text
    depth = 0
    for i in range(6, len(text)):
        depth += (text[i] == '(') - (text[i] == ')')
        if not depth:
            rest = text[i + 1:].strip()
            return f'WHERE {text[7:i]} {rest}'.strip() if not rest or _CLAUSE.match(rest) else text
    return text


def _brief_select(sql):
    start, items, rest = len('SELECT'), [], None
    for m in _top_level(_SELECT_PART, sql):
        items.append(sql[start:m.start()].strip())
        start = m.end()
        if m.group() != ',':
            rest = sql[start:].strip()
            break
    if rest is None:
        return sql
    shown = [re.sub(r'\s+AS\s+\w+$', '', i, flags=re.I) for i in items if _EXPRESSION.search(i)]
    out = [', '.join(shown)] if shown else []
    if rest.startswith('('):
        return ' '.join(out + ['FROM', rest])
    clause = next(_top_level(_CLAUSE, rest), None)
    source, rest = (rest[:clause.start()], rest[clause.start():]) if clause else (rest, '')
    joined = re.findall(r'\bJOIN\s+([\w.]+)', source, re.I)
    if joined:
        out.append('JOIN ' + ', '.join(joined))
    out.append(_unwrap_where(rest))
    return ' '.join(o for o in out if o) or 'all rows'


def brief_sql(sql):
    """The part of a query that tells it from others on the same table, on one line.

    Shown next to its type and table, so those are left out, as are plain selected columns, join conditions,
    quotes and values: 'COUNT(*) WHERE is_active AND category_id = ?'. For reading only, it is not valid SQL.
    """
    text = _LITERAL.sub('?', (sql or '')[:BRIEF_READ])
    text = re.sub(r'\s+', ' ', re.sub(r'["`\[\]]|::\w+', '', text)).strip()
    text = re.sub(r'\(\?(?:, ?\?)+\)', lambda m: f"({m.group().count('?')} values)", text)
    table, kind = sql_table(text), sql_type(text)
    text = re.sub(r' RETURNING .*$', '', text.replace(table + '.', ''), flags=re.I)
    if kind == 'SELECT':
        return _brief_select(text)
    if kind == 'INSERT':
        m = re.match(r'INSERT .*?\(([^()]*)\) (?:VALUES|SELECT)\b', text, re.I)
        return m.group(1) if m else text
    if kind in ('UPDATE', 'DELETE'):
        return _unwrap_where(re.sub(r'^(?:UPDATE|DELETE FROM) \S+ ?', '', text, flags=re.I)) or 'all rows'
    return text


def _queries():
    """Queries stored as rows. Packed ones are added up by silk.pack_stats."""
    from silk.models import SQLQuery
    return SQLQuery.objects.rows().order_by()


def _all_queries():
    from silk.models import SQLQuery
    return SQLQuery.objects.order_by()


def _repeat_counts(column, repeat_min, queries=None):
    """{value of *column*: number of requests in which it ran repeat_min or more times}.

    Two-level GROUP BY so the database returns one row per value; the
    (column, request_id) index makes the inner grouping cheap. The inner query
    is built by the ORM so blank values are excluded in the backend's own
    terms: Oracle stores '' as NULL, where ``<> ''`` is never true.
    """
    inner = (
        (_queries() if queries is None else queries)
        .filter(request__isnull=False)
        .values(column, 'request_id')
        .annotate(repeats=Count('pk'))
        .filter(repeats__gte=repeat_min)
        .values(column)
    )
    connection = connections[inner.db]
    col = connection.ops.quote_name(column)
    # sql_with_params() compiles for the default alias; Silk may live elsewhere.
    sql, params = inner.query.get_compiler(using=inner.db).as_sql()
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT t.{col}, COUNT(*) FROM ({sql}) t GROUP BY t.{col}', params)
        return dict(cursor.fetchall())


def _repeating_rows(repeat_min=REPEAT_MIN, hashes=None):
    """{pattern_hash: number of requests in which it ran repeat_min or more times}.

    Only for queries stored as rows. Pass *hashes* to count only those patterns.
    """
    queries = None if hashes is None else _queries().filter(pattern_hash__in=hashes)
    return _repeat_counts('pattern_hash', repeat_min, queries)


def repeating_patterns(repeat_min=REPEAT_MIN, hashes=None):
    """{pattern_hash: number of requests in which it ran repeat_min or more times}, over all queries."""
    counts = Counter(_repeating_rows(repeat_min, hashes))
    for h, t in pack_stats.totals(pack_stats.G_SQL, repeat_min).items():
        if t.repeats and (hashes is None or h in hashes):
            counts[h] += t.repeats
    return dict(counts)


def looping_locations(repeat_min=REPEAT_MIN):
    """{code_location: number of requests in which that line ran repeat_min or more queries}.

    A line that runs several queries in one request sits in a loop: the usual N+1 shape.
    """
    counts = Counter(_looping_rows(repeat_min))
    for loc, t in pack_stats.totals(pack_stats.G_STACK, repeat_min).items():
        if t.repeats and loc:
            counts[loc] += t.repeats
    return dict(counts)


def _looping_rows(repeat_min):
    return _repeat_counts('code_location', repeat_min, _queries().exclude(code_location=''))


def location_count():
    """How many lines of code ran a recorded query."""
    rows = _queries().exclude(code_location='').values_list('code_location', flat=True).distinct()
    return len(set(rows) | pack_stats.locations())


def _samples(ids):
    """{pk: {'query': SQL for display, 'traceback'}} for the sample queries *ids*."""
    rows = _all_queries().filter(pk__in=ids).values('pk', 'query', 'params', 'traceback')
    return {r['pk']: {'query': display_sql(r['query'], r['params']), 'traceback': r['traceback']} for r in rows}


def patterns(repeat_min=REPEAT_MIN):
    """One dict per query pattern: calls, timings, requests, table, type, repeat count."""
    rows = list(
        _queries().values('pattern_hash').annotate(
            calls=Count('id'), total=Sum('time_taken'), avg=Avg('time_taken'), max=Max('time_taken'),
            requests=Count('request', distinct=True), sample=Min('id'),
        ).order_by('-total')
    )
    packed = pack_stats.totals(pack_stats.G_SQL, repeat_min)
    rows = pack_stats.add_totals(rows, 'pattern_hash', packed)
    samples = _samples([r['sample'] for r in rows])
    repeats = Counter(_repeating_rows(repeat_min))
    repeats.update({h: t.repeats for h, t in packed.items()})
    for r in rows:
        sql = samples.get(r['sample'], {}).get('query', '')
        r.update(sql=sql, table=sql_table(sql), type=sql_type(sql), repeats=repeats.get(r['pattern_hash'], 0),
                 total=r['total'] or 0, avg=r['avg'] or 0, max=r['max'] or 0)
    return rows


def pattern_list(repeat_min=REPEAT_MIN):
    """patterns() with each row's p95, cached per time bucket for the SQL page and its row clicks."""
    def compute():
        rows = patterns(repeat_min)
        p95 = p95_by_pattern()
        for r in rows:
            r['p95'] = p95.get(r['pattern_hash'], r['avg'])
        return rows
    return aggregate_cache.cached('sqlpatterns', (repeat_min,), compute)


def p95_by_pattern():
    """p95 query time per pattern, over the newest P95_SAMPLE queries (bounded cost on big tables)."""
    by = {}
    # Packs first: every row that is not packed was recorded earlier, or with a profile block.
    newest = pack_stats.newest_times(P95_SAMPLE)
    newest += _queries().order_by('-id').values_list('pattern_hash', 'time_taken')[:max(0, P95_SAMPLE - len(newest))]
    for h, t in newest:
        by.setdefault(h, []).append(t or 0)
    out = {}
    for h, vals in by.items():
        vals.sort()
        out[h] = vals[min(len(vals) - 1, int(.95 * len(vals)))]
    return out


def tables(pattern_rows):
    """DB time per table, largest first."""
    by = Counter()
    calls = Counter()
    for p in pattern_rows:
        by[p['table']] += p['total']
        calls[p['table']] += p['calls']
    return [{'table': t, 'total': ms, 'calls': calls[t]} for t, ms in by.most_common()]


def histogram(values, bins=24):
    values = [v for v in values if v is not None]
    if not values:
        return {'bars': [], 'max': 0}
    top = max(values) or 1
    counts = [0] * bins
    for v in values:
        counts[min(bins - 1, int(v / top * bins))] += 1
    peak = max(counts) or 1
    return {'bars': [{'h': max(4, round(c / peak * 100)) if c else 0, 'n': c, 'lo': top * i / bins, 'hi': top * (i + 1) / bins}
                     for i, c in enumerate(counts)], 'max': top}


def _add_stats(stats, packed):
    """Add the figures of packed queries to an aggregate over rows."""
    t = packed.total
    if not t.calls:
        return
    stats['calls'] += t.calls
    stats['total'] = (stats['total'] or 0) + t.us / 1000
    stats['requests'] += t.requests
    if stats['sample'] is None:
        stats['sample'] = t.sample
    if 'avg' in stats:
        stats['avg'] = stats['total'] / stats['calls']
        stats['max'] = max(stats['max'] or 0, t.max_us / 1000)


def pattern_detail(pattern_hash, repeat_min=REPEAT_MIN):
    """Everything the pattern panel shows, or None if the pattern no longer exists."""
    from silk.models import BODY_FIELDS, Request
    qs = _queries().filter(pattern_hash=pattern_hash)
    stats = qs.aggregate(calls=Count('id'), total=Sum('time_taken'), avg=Avg('time_taken'),
                         max=Max('time_taken'), requests=Count('request', distinct=True), sample=Min('id'))
    packed = pack_stats.Matches(pack_stats.G_SQL, pattern_hash)
    _add_stats(stats, packed)
    if not stats['calls']:
        return None
    sample = _samples([stats['sample']])[stats['sample']]
    per_request = list(qs.values('request_id').annotate(n=Count('id')).order_by('-n', '-request_id')[:40])
    per_request += [{'request_id': pk, 'n': n} for pk, n in packed.per_request().items()]
    per_request = sorted(per_request, key=lambda r: (r['n'], str(r['request_id'])), reverse=True)[:40]
    light = Request.objects.select_related('response').defer('pyprofile', *BODY_FIELDS)
    reqs = light.in_bulk([r['request_id'] for r in per_request if r['request_id']])
    occurrences = [{'request': reqs[r['request_id']], 'n': r['n']} for r in per_request if r['request_id'] in reqs]

    located = Counter(dict(qs.exclude(code_location='').values_list('code_location').annotate(n=Count('id'))))
    packed_at = {loc: t for loc, t in packed.by(pack_stats.G_STACK).items() if loc}
    located.update({loc: t.calls for loc, t in packed_at.items()})
    frame = None
    if located:
        top_loc = located.most_common(1)[0][0]
        tb = qs.filter(code_location=top_loc).values_list('traceback', flat=True).first()
        if tb is None:
            tb = _samples([packed_at[top_loc].sample])[packed_at[top_loc].sample]['traceback']
        frame = app_frame(tb)

    fix = None
    if occurrences and occurrences[0]['n'] >= repeat_min:
        group = list(_all_queries().filter(pattern_hash=pattern_hash, request_id=occurrences[0]['request'].pk)[:50])
        fix = suggest_fix(group, app_frame(group[0].traceback))
        fix['kind'] = repeat_kind(group)

    return {
        'pattern_hash': pattern_hash,
        'stats': {k: (v or 0) for k, v in stats.items()},
        'sql': sample['query'],
        'formatted': sqlparse.format(sample['query'], reindent=True, keyword_case='upper'),
        'table': sql_table(sample['query']),
        'type': sql_type(sample['query']),
        'frame': frame,
        'fix': fix,
        'hist': histogram((list(qs.values_list('time_taken', flat=True)[:5000]) + packed.times(5000))[:5000]),
        'occurrences': occurrences,
        'repeat_min': repeat_min,
    }


def hotspots(repeat_min=REPEAT_MIN):
    """One dict per calling line: queries, requests, DB time, and whether it runs repeating patterns."""
    rows = list(
        _queries().exclude(code_location='').values('code_location').annotate(
            calls=Count('id'), total=Sum('time_taken'), requests=Count('request', distinct=True), sample=Min('id'),
        ).order_by('-total')
    )
    packed = pack_stats.totals(pack_stats.G_STACK, repeat_min)
    packed.pop('', None)
    rows = pack_stats.add_totals(rows, 'code_location', packed)
    samples = _samples([r['sample'] for r in rows])
    looping = Counter(_looping_rows(repeat_min))
    looping.update({loc: t.repeats for loc, t in packed.items()})
    total_all = sum(r['total'] or 0 for r in rows) or 1
    for r in rows:
        frame = app_frame(samples.get(r['sample'], {}).get('traceback', '')) or {}
        r.update(
            total=r['total'] or 0,
            share=(r['total'] or 0) / total_all * 100,
            per_request=r['calls'] / r['requests'] if r['requests'] else r['calls'],
            file=frame.get('file', r['code_location'].rsplit(':', 1)[0]),
            line=frame.get('line', 0),
            func=frame.get('func', ''),
            code=frame.get('code', ''),
            repeats=looping.get(r['code_location'], 0),
        )
    return rows


def hotspot_list(repeat_min=REPEAT_MIN):
    """hotspots(), cached per time bucket for the Hotspots page and its row clicks."""
    return aggregate_cache.cached('hotspots', (repeat_min,), lambda: hotspots(repeat_min))


def _endpoints(rows, packed):
    """The endpoints whose requests ran these queries most, as [{'request__view_name', 'request__path', 'n'}]."""
    from silk.models import Request
    counts = Counter({(r['request__view_name'], r['request__path']): r['n'] for r in
                      rows.values('request__view_name', 'request__path').annotate(n=Count('id'))})
    per_request = packed.per_request()
    ids = list(per_request)
    for i in range(0, len(ids), 500):
        for pk, view_name, path in Request.objects.filter(pk__in=ids[i:i + 500]).values_list('pk', 'view_name', 'path'):
            counts[view_name, path] += per_request[str(pk)]
    return [{'request__view_name': v, 'request__path': p, 'n': n} for (v, p), n in counts.most_common(20)]


def hotspot_detail(location, repeat_min=REPEAT_MIN):
    """Queries a calling line runs, the endpoints that reach it, and a likely fix."""
    qs = _queries().filter(code_location=location)
    stats = qs.aggregate(calls=Count('id'), total=Sum('time_taken'), requests=Count('request', distinct=True), sample=Min('id'))
    packed = pack_stats.Matches(pack_stats.G_STACK, location)
    _add_stats(stats, packed)
    if not stats['calls']:
        return None
    frame = app_frame(_samples([stats['sample']])[stats['sample']]['traceback']) or {}
    pats = {p['pattern_hash']: p for p in
            qs.values('pattern_hash').annotate(calls=Count('id'), total=Sum('time_taken'), sample=Min('id'))}
    for h, t in packed.by(pack_stats.G_SQL).items():
        p = pats.setdefault(h, {'pattern_hash': h, 'calls': 0, 'total': 0, 'sample': t.sample})
        p['calls'] += t.calls
        p['total'] = (p['total'] or 0) + t.us / 1000
    pats = sorted(pats.values(), key=lambda p: -(p['total'] or 0))
    samples = _samples([p['sample'] for p in pats])
    repeats = repeating_patterns(repeat_min, [p['pattern_hash'] for p in pats])
    for p in pats:
        sample = samples.get(p['sample'], {})
        sql = sample.get('query', '')
        via = (app_frame(sample.get('traceback', '')) or {}).get('via')
        p.update(sql=sql, table=sql_table(sql), type=sql_type(sql), repeats=repeats.get(p['pattern_hash'], 0), total=p['total'] or 0, via=via)
    endpoints = _endpoints(qs, packed)

    fix = None
    worst = next((p for p in pats if p['repeats']), None)
    if worst:
        both = pack_stats.Matches(pack_stats.G_STACK, location, worst['pattern_hash'])
        per_request = Counter(both.per_request())
        top = (qs.filter(pattern_hash=worst['pattern_hash']).values('request_id')
               .annotate(n=Count('id')).order_by('-n').first())
        if top:
            per_request[top['request_id']] += top['n']
        group = list(_all_queries().filter(code_location=location, pattern_hash=worst['pattern_hash'],
                                           request_id=per_request.most_common(1)[0][0])[:50])
        fix = suggest_fix(group, app_frame(group[0].traceback))
        fix['kind'] = repeat_kind(group)

    # One line can reach the database through several libraries; name one only when all patterns share it.
    vias = {(p['via']['short'], p['via']['line']) if p['via'] else None for p in pats}
    calls = stats['calls']
    return {
        'location': location,
        'stats': {k: (v or 0) for k, v in stats.items()},
        'per_request': calls / stats['requests'] if stats['requests'] else calls,
        'file': frame.get('file', location.rsplit(':', 1)[0]),
        'line': frame.get('line', 0),
        'func': frame.get('func', ''),
        'code': frame.get('code', ''),
        'via': frame.get('via') if len(vias) == 1 else None,
        'patterns': pats,
        'endpoints': endpoints,
        'fix': fix,
    }

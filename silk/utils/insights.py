"""Developer-facing insights for one recorded request.

Turns raw Silk data into answers: which line of the app ran a query, whether
a repeated query is an N+1 or a plain duplicate, the likely fix, what is usual
for the endpoint, and a test that pins the query count.
"""
import os
import re
import statistics
import sys
import sysconfig
from collections import Counter

from django.apps import apps

from silk.utils.bounded_cache import BoundedCache
from silk.utils.n_plus_one import detect_n_plus_one
from silk.utils.prefs import N1_MIN
from silk.utils.sql_params import has_placeholder

_FRAME = re.compile(r'File "(?P<file>[^"]+)", line (?P<line>\d+), in (?P<func>\S+)')
_SILK_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# A request this far above the endpoint's median is flagged as unusual.
SLOW_QUERY_SHARE = 0.05   # a single query is worth listing from this share of the request
SLOWER_FACTOR = 3
SLOWER_MIN_MS = 200
MIN_REQUESTS_FOR_USUAL = 5


def _stdlib_dirs():
    """Where the standard library lives, also resolved, since Homebrew and pyenv reach it through symlinks."""
    paths = sysconfig.get_paths()
    dirs = {os.path.dirname(getattr(os, '__file__', '')), paths.get('stdlib'), paths.get('platstdlib')}
    dirs |= {os.path.realpath(d) for d in dirs if d}
    return tuple(d.rstrip(os.sep) + os.sep for d in dirs if d)


_STDLIB_DIRS = _stdlib_dirs()


def is_app_file(path):
    # Frozen modules and generated code, such as <frozen runpy> under `python -m gunicorn`.
    if path.startswith('<') or 'site-packages' in path or path.startswith(_SILK_DIR) or path.startswith(_STDLIB_DIRS):
        return False
    lib_path = os.environ.get('VIRTUAL_ENV') or sys.prefix
    return not (lib_path and path.startswith(lib_path))


def _is_db_frame(path):
    return path.startswith(_SILK_DIR) or '/django/db/' in path.replace('\\', '/')


def parse_frames(traceback):
    """Frames of a recorded traceback in stored order: file, line, func, code and whether it is app code."""
    lines = (traceback or '').split('\n')
    frames = []
    for i, raw in enumerate(lines):
        m = _FRAME.search(raw)
        if not m:
            continue
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ''
        frames.append({
            'file': m.group('file'),
            'line': int(m.group('line')),
            'func': m.group('func'),
            'code': '' if _FRAME.search(nxt) else nxt,
            'app': is_app_file(m.group('file')),
        })
    return frames


def lib_path(path):
    """A library path from its package directory on ('rest_framework/views.py'), or the last two parts."""
    norm = path.replace('\\', '/')
    for marker in ('site-packages/', 'dist-packages/'):
        if marker in norm:
            return norm.split(marker, 1)[1]
    return '/'.join(norm.split('/')[-2:])


def app_frame(traceback):
    """The app's own frame closest to the database call in a recorded traceback, or None.

    Silk's middleware stores stacks innermost first (silk/sql.py reverses them);
    a standard Python traceback is outermost first. The side the database and
    Silk frames sit on tells the order. Returns a dict with file, line, func and
    code (the source line, if recorded), plus 'via': the library frame nearest
    the database between that line and the query, or None. When the query comes
    from a library the app line only hands control to (a middleware calling
    get_response, a view returning serializer.data), 'via' is the code that ran it.
    'relation' is set when the line is a serializer or schema field; see _relation().
    """
    frames = parse_frames(traceback)
    if not any(f['app'] for f in frames):
        return None
    if not (_is_db_frame(frames[0]['file']) and not _is_db_frame(frames[-1]['file'])):
        frames.reverse()
    i = next(i for i, f in enumerate(frames) if f['app'])
    via = next((f for f in frames[:i] if not _is_db_frame(f['file'])), None)
    return {**frames[i], 'via': {**via, 'short': lib_path(via['file'])} if via else None, 'relation': _relation(frames[i:])}


_SOURCE = re.compile(r'''\bsource=['"]([\w.*]+)['"]''')
_RELATED_FIELD = re.compile(r'(?:Serializer|RelatedField)\(')


def _is_in(frame, path, func):
    return frame['func'] == func and frame['file'].replace('\\', '/').endswith(path)


def _hops(frame, last):
    """The relations a serializer field follows: ['customer'] for CharField(source='customer.name')."""
    source = _SOURCE.search(frame['code'])
    hops = (source.group(1) if source else frame['func'].split('.', 1)[1]).split('.')
    if hops == ['*']:
        return []
    if hops[-1] == 'all':
        return hops[:-1]
    # The end of a dotted path is a plain value, unless the field itself serializes a related object.
    return hops[:-1] if last and len(hops) > 1 and not _RELATED_FIELD.search(frame['code']) else hops


def _relation(frames):
    """What to fetch up front when frames[0] is a serializer field, as {'path', 'many'}, or None.

    'path' is written like Django's lookups, from the outermost serializer
    ('lines__product'). 'many' tells whether a step before the last is a list,
    which select_related() cannot follow. silk/utils/framework_frames.py puts
    the field's entry right before the library frame it was made from.
    """
    if len(frames) < 2 or '.' not in frames[0]['func']:
        return None
    if _is_in(frames[1], 'ninja/schema.py', '__getattr__'):
        # One validator is for the response, one for the schema. With more the schema is nested, and the
        # fields leading to it are no longer on the stack.
        nested = sum(_is_in(f, 'ninja/schema.py', '_run_root_validator') for f in frames) > 2
        hops = _hops(frames[0], last=True)
        return {'path': '__'.join(hops), 'many': False} if hops and not nested else None
    hops, many, in_list = [], False, False
    for frame, caller in zip(frames, frames[1:]):
        if 'self.child.' in frame['code'] and frame['file'].replace('\\', '/').endswith('rest_framework/serializers.py'):
            in_list = True
        elif _is_in(caller, 'rest_framework/serializers.py', 'to_representation') and 'field.' in caller['code']:
            if not frame['app'] or '.' not in frame['func']:
                return None   # a library's serializer: its field is not known, so neither is the path
            many = many or in_list
            in_list = False
            hops = _hops(frame, last=frame is frames[0]) + hops
    return {'path': '__'.join(hops), 'many': many} if hops else None


LOCATION_MAX = 300
_LOCATIONS = BoundedCache(8_000_000)


def code_location(traceback):
    """'path:line' of the app frame that ran a query, sized for SQLQuery.code_location, or ''."""
    location = _LOCATIONS.get(traceback)
    if location is None:
        location = _LOCATIONS.put(traceback, _code_location(traceback), len(traceback or '') + 400)
    return location


def _code_location(traceback):
    frame = app_frame(traceback)
    if not frame:
        return ''
    suffix = ':%d' % frame['line']
    return frame['file'][-(LOCATION_MAX - len(suffix)):] + suffix


def repeat_kind(queries):
    """'dup' when every query in the group ran the same SQL with the same parameters, otherwise 'n1'.

    The same SQL and parameters means the same rows fetched again. The same
    shape with different values is one lookup per row: an N+1. Rows recorded
    before parameters were stored hold the SQL with values filled in, so their
    text alone tells. A template stored without its parameters
    (SILKY_STORE_SQL_PARAMS off) cannot tell, and counts as an N+1.
    """
    keys = set()
    for q in queries:
        params = getattr(q, 'params', None)
        if params is None and has_placeholder(q.query):
            return 'n1'
        keys.add((q.query, params))
    return 'dup' if len(keys) == 1 else 'n1'


# Django names tables <app_label>_<model>. App labels may contain underscores but
# model names never do, so the model is everything after the last underscore.
_FK_LOOKUP = re.compile(r'FROM "(\w+)".*WHERE "\1"\."id" = ', re.S | re.I)
_REVERSE_FK = re.compile(r'FROM "(\w+)".*WHERE "\1"\."(\w+)_id" = ', re.S | re.I)
_WRITE = re.compile(r'^\s*(INSERT|UPDATE|DELETE)\b(?:\s+IGNORE)?(?:\s+(?:INTO|FROM))?\s+[`"\[]?(\w+)', re.I)


def _model_name(table):
    return table.rsplit('_', 1)[-1]


def _suggest_write_fix(verb, table, kind, count):
    """suggest_fix for a repeated INSERT, UPDATE or DELETE: batch it, since there is nothing to fetch up front."""
    cls = _model_name(table).capitalize()
    if verb == 'INSERT':
        return {
            'kind': kind,
            'short': 'Insert the rows together',
            'text': f'{count} rows are inserted one at a time. Build the objects in the loop and insert them together. '
                    'bulk_create() skips save() and its signals.',
            'code': f'{cls}.objects.bulk_create(objs)',
        }
    if kind == 'dup':
        return {
            'kind': kind,
            'short': 'Write it once, outside the loop',
            'text': f'The same {verb} with the same values ran {count} times. If one run is enough, move it out of the '
                    'loop. If each run adds to a counter, add the total once.',
            'code': f'# once, outside the loop\n{cls}.objects.filter(...).{verb.lower()}(...)',
        }
    if verb == 'UPDATE':
        return {
            'kind': kind,
            'short': 'Update the rows together',
            'text': f'{count} rows are updated one at a time. Write them in one query. Both options skip save() and its signals.',
            'code': f"# each row gets its own value\n{cls}.objects.bulk_update(objs, ['field'])\n"
                    f'# every row gets the same value\nrows = {cls}.objects.filter(pk__in=ids)\nrows.update(field=value)',
        }
    return {
        'kind': kind,
        'short': 'Delete the rows together',
        'text': f'{count} rows are deleted one at a time. Delete them through one queryset. It still sends the delete '
                "signals, but skips each object's delete() method.",
        'code': f'{cls}.objects.filter(pk__in=ids).delete()',
    }


def _related_name(table, column):
    """The name to prefetch rows of this table by, from the model's own foreign key, or '<model>_set'."""
    for model in apps.get_models():
        if model._meta.db_table == table:
            for field in model._meta.concrete_fields:
                if field.column == column and field.is_relation:
                    return field.remote_field.get_accessor_name() or f'{_model_name(table)}_set'
    return f'{_model_name(table)}_set'


def _is_known_relation(name):
    """Whether any model has a relation of this name. A serializer field can also read a property."""
    return any(f.is_relation and name in (f.name, getattr(f, 'get_accessor_name', str)())
               for model in apps.get_models() for f in model._meta.get_fields())


def _suggest_relation_fix(relation, frame, sql, kind):
    """suggest_fix for a query a serializer or schema field runs: the relation is known by name."""
    path = relation['path']
    join = _FK_LOOKUP.search(sql) and not relation['many']
    how = 'Join it' if join else 'Load it in one extra query'
    return {
        'kind': kind,
        'short': f'Fetch {path} with the rows',
        'text': f"{frame['func']} loads {path} for every row. {how} where the view builds its queryset.",
        'code': f"queryset = queryset.{'select' if join else 'prefetch'}_related('{path}')",
    }


def suggest_fix(queries, frame=None):
    """A likely fix for a repeated query, as {'kind', 'short', 'text', 'code'}.

    Read from the SQL and, if given, the app_frame() that ran it, so it is a
    starting point rather than a guarantee.
    """
    kind = repeat_kind(queries)
    count = len(queries)
    write = _WRITE.match(queries[0].query)
    if write:
        return _suggest_write_fix(write.group(1).upper(), write.group(2), kind, count)
    if frame and frame.get('relation') and all(map(_is_known_relation, frame['relation']['path'].split('__'))):
        return _suggest_relation_fix(frame['relation'], frame, queries[0].query, kind)
    if kind == 'dup':
        return {
            'kind': kind,
            'short': 'Run it once and reuse the result',
            'text': f'The same query with the same parameters ran {count} times. Run it once and reuse the result, or cache it.',
            'code': '# fetch once, outside the loop\nresult = list(qs)\n'
                    '# or, for values reused across requests\nfrom django.core.cache import cache\n'
                    'result = cache.get_or_set("key", lambda: list(qs), 60)',
        }
    sql = queries[0].query
    fk = _FK_LOOKUP.search(sql)
    if fk:
        model = _model_name(fk.group(1))
        cls = model.capitalize()
        return {
            'kind': kind,
            'short': f'Load every {model} in one query',
            'text': f'Each row loads a {model} by its id, one query per row. If the rows reach it through a '
                    f'relation, join it in the original query; if you have the ids, load them all at once.',
            'code': f"queryset = queryset.select_related('{model}')  # rows reach {model} through a relation\n"
                    f"{cls}.objects.in_bulk(ids)  # or: you already have the ids",
        }
    rev = _REVERSE_FK.search(sql)
    if rev:
        model = _model_name(rev.group(1))
        name = _related_name(rev.group(1), rev.group(2) + '_id')
        return {
            'kind': kind,
            'short': f'Load the {model} rows in one query',
            'text': f'Each {rev.group(2)} loads its {model} rows separately. Load them all in one extra query.',
            'code': f"queryset = queryset.prefetch_related('{name}')",
        }
    return {
        'kind': kind,
        'short': 'Fetch the rows up front',
        'text': f'The same query shape ran {count} times with different values, typically once per row in a loop. Fetch the related rows up front.',
        'code': 'queryset = queryset.select_related(...)  # forward FK / one-to-one\n'
                'queryset = queryset.prefetch_related(...)  # reverse FK / many-to-many',
    }


def usual_for(silk_request):
    """Median time and query count for the request's endpoint, and how this request compares.

    Returns None when the endpoint has fewer than MIN_REQUESTS_FOR_USUAL recordings.
    """
    from silk.models import Request
    key = {'view_name': silk_request.view_name} if silk_request.view_name else {'path': silk_request.path}
    rows = list(Request.objects.filter(**key).values_list('time_taken', 'num_sql_queries'))
    if len(rows) < MIN_REQUESTS_FOR_USUAL:
        return None
    ms = statistics.median([t or 0 for t, _ in rows])
    nq = statistics.median([n or 0 for _, n in rows])
    taken = silk_request.time_taken or 0
    slower = taken / ms if ms else 0
    extra = silk_request.num_sql_queries - nq
    return {
        'endpoint': silk_request.view_name or silk_request.path,
        'ms': ms,
        'queries': nq,
        'n': len(rows),
        'slower_x': slower if slower >= SLOWER_FACTOR and taken - ms >= SLOWER_MIN_MS else 0,
        'extra_queries': extra if extra >= max(10, nq) else 0,
    }


def query_count_test(silk_request, repeated_groups):
    """Django test code that fails if the request's query count goes up."""
    method = silk_request.method.lower()
    class_name = re.sub(r'[^0-9a-zA-Z]+', ' ', silk_request.view_name or 'view').title().replace(' ', '')
    saved = sum(g['count'] - 1 for g in repeated_groups)
    total = silk_request.num_sql_queries
    if saved:
        note = (f'        # Recorded {total} queries; {saved} are repeats. After fixing them, expect about {total - saved}\n'
                '        # and lower the number below so the fix is locked in.\n')
    else:
        note = f'        # Recorded {total} queries. Fails if a change adds queries to this view.\n'
    return (
        'from django.test import TestCase\n\n\n'
        f'class {class_name}Test(TestCase):\n'
        f'    def test_{method}_query_count(self):\n'
        f'{note}'
        f'        with self.assertNumQueries({total}):\n'
        f"            response = self.client.{method}('{silk_request.path}')\n"
        f'        self.assertEqual(response.status_code, {getattr(getattr(silk_request, "response", None), "status_code", 200) or 200})\n'
    )


def _load_tracebacks(queries):
    """Fill in tracebacks the caller deferred, in one query rather than one per query."""
    missing = {}
    for q in queries:
        deferred = getattr(q, 'get_deferred_fields', None)
        if deferred and 'traceback' in deferred():
            missing[q.pk] = q
    if not missing:
        return
    first = next(iter(missing.values()))
    # Only rows can have it deferred: a packed query is always complete.
    rows = type(first)._base_manager.using(first._state.db).filter(pk__in=list(missing)).values_list('pk', 'traceback')
    for pk, traceback in rows:
        missing[pk].traceback = traceback


def _typical(queries):
    """A query from the line that ran most of the group: the login's user lookup can share its shape."""
    counts = Counter(getattr(q, 'code_location', '') for q in queries)
    top = counts.most_common(1)[0][0]
    return next(q for q in queries if getattr(q, 'code_location', '') == top)


def request_insights(silk_request, queries, repeat_min=N1_MIN):
    """Everything the request overview shows, from the request and its queries."""
    result = detect_n_plus_one(queries, repeat_min)
    slowest = sorted(queries, key=lambda q: q.time_taken or 0, reverse=True)[:5]
    typical = [_typical(g.queries) for g in result.groups]
    _load_tracebacks(typical + slowest)
    total_ms = silk_request.time_taken or 0
    groups = []
    for g, query in zip(result.groups, typical):
        frame = app_frame(query.traceback)
        groups.append({
            'count': g.count,
            'total_ms': g.total_time_taken,
            'pct': min(100, g.total_time_taken / total_ms * 100) if total_ms else 0,
            'kind': repeat_kind(g.queries),
            'fix': suggest_fix(g.queries, frame),
            'frame': frame,
            'sql': query.display_query,
            'query': query,
        })
    db_ms = sum(q.time_taken or 0 for q in queries)
    repeat_ms = sum(g['total_ms'] for g in groups)
    top_ms = (slowest[0].time_taken or 0) if slowest else 0
    worth_ms = total_ms * SLOW_QUERY_SHARE
    single = [q for q in slowest if q.pk not in result.flagged_query_ids and (q.time_taken or 0) >= worth_ms]
    return {
        'db_ms': db_ms,
        'other_ms': max(0, total_ms - db_ms),
        'sql_pct': min(100, db_ms / total_ms * 100) if total_ms else 0,
        'repeated': groups,
        'n1_count': sum(1 for g in groups if g['kind'] == 'n1'),
        'dup_count': sum(1 for g in groups if g['kind'] == 'dup'),
        'repeat_queries': sum(g['count'] for g in groups),
        'repeat_ms': repeat_ms,
        'repeat_share': min(100, repeat_ms / db_ms * 100) if db_ms else 0,   # of the SQL time
        'slowest': [{'query': q, 'pct': (q.time_taken or 0) / top_ms * 100 if top_ms else 0, 'frame': app_frame(q.traceback)} for q in slowest],
        'slow_single': [{'query': q, 'pct': min(100, (q.time_taken or 0) / total_ms * 100) if total_ms else 0} for q in single[:3]],
        'usual': usual_for(silk_request),
        'test_code': query_count_test(silk_request, groups),
    }

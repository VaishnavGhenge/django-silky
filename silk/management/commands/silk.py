"""Read recorded profiling data from the shell, as JSON.

Small commands that feed each other, meant for coding agents as much as people:
a list gives ids, hashes and locations, and the detail commands take them.
"""
import argparse
import json
import re
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from silk.models import Request, SQLQuery
from silk.utils import compare, profiling_data, sql_patterns, summary_data
from silk.utils.aggregation import n_plus_one_q
from silk.utils.insights import app_frame, parse_frames, request_insights
from silk.utils.n_plus_one import pattern_hash
from silk.utils.prefs import N1_MIN
from silk.utils.sql_params import has_placeholder

DEFAULT_LIMIT = 20
SQL_MAX = 2000
ID_PREFIX_MIN = 4
WITHHELD = '[recorded with its values inline; pass --show-values to print it]'

EPILOG = """\
Typical use:
  silk overview                     where the time goes, and which endpoints to look at
  silk requests --endpoint NAME     recorded requests of one endpoint, with their ids
  silk request ID                   why that request is slow: repeated queries, likely fixes, calling lines
  silk compare BEFORE_ID AFTER_ID   what changed after a fix (send the request again first)

A request id can be shortened to its first characters (at least 4), as long as only one request matches.

Times are milliseconds. "n1" means one query shape ran many times in one request with different values,
"dup" that the same query ran again with the same values.

SQL is printed without its values. --show-values fills them in, and they can be personal data.
Request paths are always printed. Headers and bodies never are.
"""

_SINCE = re.compile(r'^(\d+)([mhd])$')
_SINCE_UNITS = {'m': 'minutes', 'h': 'hours', 'd': 'days'}


def since(value):
    m = _SINCE.match(value)
    try:
        return timezone.now() - timedelta(**{_SINCE_UNITS[m.group(2)]: int(m.group(1))})
    except (AttributeError, OverflowError):
        raise argparse.ArgumentTypeError(f'invalid time {value!r}: use a number and m, h or d, such as 30m, 2h or 7d')


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError(f'invalid value {value!r}: must be 1 or more')
    return number


def ms(value):
    return round(value or 0, 2)


def location(frame):
    """'file:line' plus the function and source line of an app frame, or None."""
    if not frame:
        return None
    out = {'location': f"{frame['file']}:{frame['line']}", 'function': frame['func'], 'code': frame['code']}
    via = frame.get('via')
    if via:
        out['via'] = f"{via['short']}:{via['line']}"
    return out


def request_row(r):
    response = getattr(r, 'response', None)
    return {
        'id': str(r.pk), 'method': r.method, 'path': r.path, 'endpoint': compare.endpoint_key(r.view_name, r.path),
        'status': response.status_code if response else None, 'start_time': r.start_time,
        'ms': ms(r.time_taken), 'queries': r.num_sql_queries,
    }


class Command(BaseCommand):
    help = 'Reads recorded requests, SQL and profiles as JSON, for coding agents and scripts.'

    def create_parser(self, prog_name, subcommand, **kwargs):
        kwargs.setdefault('epilog', EPILOG)
        kwargs.setdefault('formatter_class', argparse.RawDescriptionHelpFormatter)
        return super().create_parser(prog_name, subcommand, **kwargs)

    def add_arguments(self, parser):
        commands = parser.add_subparsers(dest='action', required=True, metavar='command')

        limit = argparse.ArgumentParser(add_help=False)
        limit.add_argument('--limit', type=positive_int, default=DEFAULT_LIMIT, help='Rows to print (default: %(default)s).')
        repeats = argparse.ArgumentParser(add_help=False)
        repeats.add_argument('--n1-min', type=positive_int, default=N1_MIN,
                             help='Times a query shape must run in one request to count as repeated (default: %(default)s).')
        values = argparse.ArgumentParser(add_help=False)
        values.add_argument('--show-values', action='store_true', help='Print SQL with its values, which can be personal data.')
        recent = argparse.ArgumentParser(add_help=False)
        recent.add_argument('--since', type=since, metavar='AGE', help='Only requests from the last 30m, 2h, 7d, ...')

        commands.add_parser('overview', parents=[recent, limit, repeats],
                            help='Totals, and endpoints by the time they cost.')

        p = commands.add_parser('requests', parents=[recent, limit, repeats], help='Recorded requests, with their ids.')
        p.add_argument('--endpoint', help='View name as printed by overview, or the path of a view without a name.')
        p.add_argument('--path', help='Only paths containing this text.')
        p.add_argument('--method', type=str.upper)
        p.add_argument('--status', choices=['2xx', '3xx', '4xx', '5xx'])
        p.add_argument('--min-ms', type=float, help='Only requests that took at least this long.')
        p.add_argument('--n1', action='store_true', help='Only requests with a repeated query.')
        p.add_argument('--sort', choices=['recent', 'time', 'queries'], default='recent')

        p = commands.add_parser('request', parents=[repeats, values],
                                help='One request: repeated queries, likely fixes, slowest queries, usual time.')
        p.add_argument('id')

        p = commands.add_parser('patterns', parents=[limit, repeats, values], help='Query shapes across all requests.')
        p.add_argument('--table', help='Only queries on this table.')
        p.add_argument('--repeated', action='store_true', help='Only shapes that repeat inside a request.')
        p.add_argument('--sort', choices=['total', 'p95', 'calls'], default='total')

        p = commands.add_parser('pattern', parents=[limit, repeats, values],
                                help='One query shape: calling line, likely fix, requests that run it.')
        p.add_argument('hash')

        p = commands.add_parser('hotspots', parents=[limit, repeats], help='Lines of your code by the database time they cause.')
        p.add_argument('--repeated', action='store_true', help='Only lines that run queries in a loop.')

        p = commands.add_parser('hotspot', parents=[limit, repeats, values],
                                help='One line of code: its queries, endpoints and likely fix.')
        p.add_argument('location', help='file:line as printed by hotspots.')

        p = commands.add_parser('query', parents=[values],
                                help='One query: SQL, stack, and with --show-values its recorded plan.')
        p.add_argument('id', type=int)

        p = commands.add_parser('compare', parents=[limit, repeats, values], help='Two requests, before and after.')
        p.add_argument('before')
        p.add_argument('after')

        p = commands.add_parser('profile', parents=[limit], help='Python time of one request: silk_profile blocks and cProfile.')
        p.add_argument('id')
        p.add_argument('--sort', choices=['cumtime', 'tottime'], default='cumtime')

    def handle(self, *args, **options):
        data = getattr(self, options['action'])(options)
        indent = 2 if getattr(self.stdout, 'isatty', lambda: False)() else None
        self.stdout.write(json.dumps(data, indent=indent, ensure_ascii=False, default=self._default))

    @staticmethod
    def _default(value):
        return value.isoformat() if hasattr(value, 'isoformat') else str(value)

    # ── Lookups ───────────────────────────────────────────────────

    def _request(self, pk):
        """The request with this id, or the only one whose id starts with it."""
        qs = Request.objects.select_related('response').defer('raw_body', 'body', 'pyprofile')
        r = qs.filter(pk=pk).first()
        if r is None and len(pk) >= ID_PREFIX_MIN:
            matches = list(qs.filter(pk__startswith=pk).order_by()[:2])
            if len(matches) > 1:
                raise CommandError(f'{pk} matches more than one request. Use more of the id; list ids with: silk requests')
            r = matches[0] if matches else None
        if r is None:
            raise CommandError(f'No recorded request {pk}. List ids with: silk requests')
        return r

    def _sql(self, query, show_values):
        """A query's SQL for printing: its template, or filled in when values were asked for.

        A row without stored parameters whose SQL has no placeholder may be from
        before they were stored apart, with values inline and strings unquoted,
        so its values cannot be told from the SQL around them.
        """
        if show_values:
            sql = query.display_query
        elif query.params is None and not has_placeholder(query.query):
            table = sql_patterns.sql_table(query.query)
            return f'{sql_patterns.sql_type(query.query)} {table} {WITHHELD}'
        else:
            sql = query.query
        return sql if len(sql) <= SQL_MAX else f'{sql[:SQL_MAX]}... [{len(sql) - SQL_MAX} more characters]'

    def _sample_sql(self, ids, show_values):
        rows = SQLQuery.objects.only('pk', 'query', 'params').filter(pk__in=ids)
        return {q.pk: self._sql(q, show_values) for q in rows}

    def _fix(self, fix):
        return fix and {'kind': fix['kind'], 'text': fix['text'], 'code': fix['code']}

    # ── Commands ──────────────────────────────────────────────────

    def overview(self, o):
        filters = [Q(start_time__gte=o['since'])] if o['since'] else []
        rows = summary_data.load_rows(filters, o['n1_min'])
        if not rows:
            return {'requests': 0, 'endpoints': [],
                    'note': 'No recorded requests. Send some to the app with SilkyMiddleware on, or widen --since.'}
        stats = summary_data.headline(rows)
        eps = summary_data.endpoints(rows)
        return {
            'requests': stats['count'], 'from': rows[-1]['t'], 'to': rows[0]['t'],
            'capped': len(rows) >= summary_data.MAX_ROWS,
            'p50_ms': ms(stats['p50']), 'p95_ms': ms(stats['p95']), 'avg_queries': round(stats['avg_queries'], 1),
            'errors_5xx': stats['errors'], 'n1_requests': stats['n1'],
            'endpoints_total': len(eps),
            'endpoints': [{
                'endpoint': e['key'], 'requests': e['count'], 'p50_ms': ms(e['p50']), 'p95_ms': ms(e['p95']),
                'avg_queries': round(e['avg_q'], 1), 'n1_requests': e['n1'], 'errors_5xx_pct': round(e['err'], 1),
                'share_of_time_pct': round(e['share'], 1),
            } for e in eps[:o['limit']]],
        }

    def requests(self, o):
        qs = Request.objects.select_related('response').filter(time_taken__isnull=False)
        if o['since']:
            qs = qs.filter(start_time__gte=o['since'])
        if o['endpoint']:
            qs = qs.filter(compare.endpoint_q(o['endpoint']))
        if o['path']:
            qs = qs.filter(path__icontains=o['path'])
        if o['method']:
            qs = qs.filter(method=o['method'])
        if o['status']:
            low = int(o['status'][0]) * 100
            qs = qs.filter(response__status_code__gte=low, response__status_code__lt=low + 100)
        if o['min_ms'] is not None:
            qs = qs.filter(time_taken__gte=o['min_ms'])
        if o['n1']:
            qs = qs.filter(n_plus_one_q(o['n1_min']))
        order = {'recent': '-start_time', 'time': '-time_taken', 'queries': '-num_sql_queries'}[o['sort']]
        rows = qs.only('id', 'method', 'path', 'view_name', 'start_time', 'time_taken', 'num_sql_queries',
                       'response__status_code').order_by(order, '-start_time')[:o['limit']]
        n1 = summary_data.repeating_request_ids(o['n1_min'])
        return {'total': qs.count(), 'requests': [{**request_row(r), 'n1': str(r.pk) in n1} for r in rows]}

    def request(self, o):
        r = self._request(o['id'])
        queries = list(SQLQuery.objects.filter(request=r).defer('traceback', 'analysis'))
        data = request_insights(r, queries, o['n1_min'])
        repeated = []
        for g in data['repeated']:
            q = g['query']
            repeated.append({
                'kind': g['kind'], 'count': g['count'], 'total_ms': ms(g['total_ms']),
                'pattern': q.pattern_hash or pattern_hash(q.query), 'query_id': q.pk,
                'sql': self._sql(q, o['show_values']), 'called_from': location(g['frame']), 'fix': self._fix(g['fix']),
            })
        usual = data['usual']
        return {
            **request_row(r), 'db_ms': ms(data['db_ms']), 'python_ms': ms(max(0, (r.time_taken or 0) - data['db_ms'])),
            'usual': usual and {'requests': usual['n'], 'median_ms': ms(usual['ms']), 'median_queries': usual['queries']},
            'repeated': repeated,
            'slowest': [{
                'query_id': s['query'].pk, 'ms': ms(s['query'].time_taken),
                'sql': self._sql(s['query'], o['show_values']), 'called_from': location(s['frame']),
            } for s in data['slowest']],
            'query_count_test': data['test_code'],
            'has_cprofile': Request.objects.filter(pk=r.pk).exclude(pyprofile='').exists(),
        }

    def patterns(self, o):
        rows = [p for p in sql_patterns.pattern_list(o['n1_min'])
                if (not o['table'] or p['table'] == o['table']) and (not o['repeated'] or p['repeats'])]
        rows.sort(key=lambda p: -p[o['sort']])
        shown = rows[:o['limit']]
        sql = self._sample_sql([p['sample'] for p in shown], o['show_values'])
        return {'total': len(rows), 'patterns': [{
            'pattern': p['pattern_hash'], 'type': p['type'], 'table': p['table'], 'calls': p['calls'],
            'requests': p['requests'], 'repeated_in_requests': p['repeats'], 'total_ms': ms(p['total']),
            'avg_ms': ms(p['avg']), 'p95_ms': ms(p['p95']), 'sql': sql.get(p['sample'], ''),
        } for p in shown]}

    def pattern(self, o):
        d = sql_patterns.pattern_detail(o['hash'], o['n1_min'])
        if d is None:
            raise CommandError(f"No recorded query pattern {o['hash']}. List hashes with: silk patterns")
        s = d['stats']
        return {
            'pattern': d['pattern_hash'], 'type': d['type'], 'table': d['table'], 'calls': s['calls'],
            'requests': s['requests'], 'total_ms': ms(s['total']), 'avg_ms': ms(s['avg']), 'max_ms': ms(s['max']),
            'query_id': s['sample'], 'sql': self._sample_sql([s['sample']], o['show_values'])[s['sample']],
            'called_from': location(d['frame']), 'fix': self._fix(d['fix']),
            'run_by': [{**request_row(i['request']), 'times': i['n']} for i in d['occurrences'][:o['limit']]],
        }

    def hotspots(self, o):
        rows = [h for h in sql_patterns.hotspot_list(o['n1_min']) if not o['repeated'] or h['repeats']]
        return {'total': len(rows), 'hotspots': [{
            'location': h['code_location'], 'function': h['func'], 'code': h['code'], 'queries': h['calls'],
            'requests': h['requests'], 'queries_per_request': round(h['per_request'], 1), 'total_ms': ms(h['total']),
            'share_of_db_time_pct': round(h['share'], 1), 'loops_in_requests': h['repeats'],
        } for h in rows[:o['limit']]]}

    def hotspot(self, o):
        d = sql_patterns.hotspot_detail(o['location'], o['n1_min'])
        if d is None:
            raise CommandError(f"No recorded queries from {o['location']}. List locations with: silk hotspots")
        pats = d['patterns'][:o['limit']]
        sql = self._sample_sql([p['sample'] for p in pats], o['show_values'])
        return {
            'location': d['location'], 'function': d['func'], 'code': d['code'], 'queries': d['stats']['calls'],
            'requests': d['stats']['requests'], 'queries_per_request': round(d['per_request'], 1),
            'total_ms': ms(d['stats']['total']), 'fix': self._fix(d['fix']),
            'patterns': [{
                'pattern': p['pattern_hash'], 'calls': p['calls'], 'total_ms': ms(p['total']),
                'repeated_in_requests': p['repeats'], 'sql': sql.get(p['sample'], ''),
            } for p in pats],
            'endpoints': [{
                'endpoint': compare.endpoint_key(e['request__view_name'], e['request__path']), 'queries': e['n'],
            } for e in d['endpoints']],
        }

    def query(self, o):
        q = SQLQuery.objects.filter(pk=o['id']).first()
        if q is None:
            raise CommandError(f"No recorded query {o['id']}. Query ids are in the output of: silk request ID")
        out = {
            'query_id': q.pk, 'request_id': q.request_id and str(q.request_id), 'pattern': q.pattern_hash,
            'ms': ms(q.time_taken), 'sql': self._sql(q, o['show_values']), 'called_from': location(app_frame(q.traceback)),
            'app_stack': [f"{f['file']}:{f['line']} {f['func']}" for f in parse_frames(q.traceback) if f['app']],
        }
        source = q.plan_source()
        if source and source.pk != q.pk:
            out['plan_from_query_id'] = source.pk
        if o['show_values']:
            out['plan'] = source and source.analysis
        elif source:
            out['plan'] = 'Recorded, but it can quote values: pass --show-values to print it.'
        else:
            out['plan'] = None
        return out

    def compare(self, o):
        d = compare.compare_requests(self._request(o['before']), self._request(o['after']), o['n1_min'])
        changed = d['changed'][:o['limit']]
        sql = self._sample_sql([p['sample'] for p in changed], o['show_values'])
        return {
            'before': request_row(d['A']['request']), 'after': request_row(d['B']['request']),
            'same_endpoint': d['A']['request'].method == d['B']['request'].method
            and compare.endpoint_key(d['A']['request'].view_name, d['A']['request'].path)
            == compare.endpoint_key(d['B']['request'].view_name, d['B']['request'].path),
            'metrics': [{'name': m['label'], 'before': ms(m['a']), 'after': ms(m['b'])} for m in d['metrics']],
            'patterns_changed': len(d['changed']),
            'patterns': [{
                'pattern': p['pattern_hash'], 'change': p['kind'], 'before': p['a'], 'after': p['b'],
                'before_ms': ms(p['ams']), 'after_ms': ms(p['bms']), 'sql': sql.get(p['sample'], ''),
            } for p in changed],
        }

    def profile(self, o):
        r = self._request(o['id'])
        parsed = profiling_data.parse_cprofile(r.pyprofile, o['sort'])
        return {
            **request_row(r),
            'blocks': [{
                'name': b['name'] or b['func_name'], 'location': f"{b['file_path']}:{b['line_num']}" if b['file_path'] else None,
                'runs': b['runs'], 'total_ms': ms(b['total']), 'avg_ms': ms(b['avg']),
                'queries_per_run': round(b['avg_q'], 1), 'sql_pct': round(b['sql_share'], 1), 'raised': b['raised'],
            } for b in profiling_data.blocks(r.profile_set.all())[:o['limit']]],
            'cprofile': [{
                'function': f['name'], 'location': f"{f['file']}:{f['line']}" if f['file'] else None,
                'calls': f['ncalls'], 'own_ms': ms(f['tottime']), 'cumulative_ms': ms(f['cumtime']),
            } for f in parsed['rows'][:o['limit']]],
            'cprofile_functions': len(parsed['rows']),
        }

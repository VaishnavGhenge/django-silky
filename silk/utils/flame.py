"""Flame graph and own-time split of a recorded .prof file.

cProfile records how much time each function spent on behalf of each direct
caller, not whole stacks. A function reached from several places gets its
children's time divided in proportion, so deep frames are estimates.
"""
import marshal
import re

from django.core.exceptions import SuspiciousOperation

from silk.utils.insights import is_app_file, lib_path

MIN_SHARE = 0.005     # frames under this share of the total are left out
PASS_ON_SHARE = 0.95  # a library frame that gives this much to one call only passes it on
MAX_FRAMES = 600
MAX_STACK = 200
MAX_STEPS = 20000

_DB_FILE = re.compile(r'/django/db/|/(psycopg\w*|MySQLdb|pymysql|mysql|sqlite3|oracledb|cx_Oracle)/')
_DB_BUILTIN = re.compile(r'psycopg|MySQLdb|pymysql|sqlite3|oracledb|cx_Oracle')
_BUILTIN = re.compile(r'^\{?<?built-in method (?:builtins\.)?(.+?)>?\}?$')
_METHOD = re.compile(r"^\{?<?method '(.+?)' of '(?:.*\.)?(.+?)' objects>?\}?$")

ORIGINS = (('app', 'Your code'), ('db', 'Database and ORM'), ('lib', 'Libraries and built-ins'))


def origin(file, name):
    """'app', 'db' or 'lib' for a profiled function. Built-ins have no file."""
    if not file or file[0] in '~<':
        return 'db' if _DB_BUILTIN.search(name) else 'lib'
    if _DB_FILE.search(file.replace('\\', '/')):
        return 'db'
    return 'app' if is_app_file(file) else 'lib'


def short_name(name):
    """'sleep' for "<built-in method time.sleep>", 'Cursor.execute' for a method of a C type."""
    m = _BUILTIN.match(name)
    if m:
        return m.group(1)
    m = _METHOD.match(name)
    return f'{m.group(2)}.{m.group(1)}' if m else name


def load_stats(prof_file):
    """The pstats dictionary of a request's .prof file, or None when it can't be read on this host."""
    if not prof_file:
        return None
    try:
        with prof_file.open('rb') as f:
            stats = marshal.load(f)
    except (OSError, ValueError, EOFError, TypeError, SuspiciousOperation):
        return None
    return stats if isinstance(stats, dict) else None


def stats_rows(stats):
    """The same function rows profiling_data.parse_cprofile reads from text, without its cut-off or rounding."""
    return [{
        'ncalls': str(nc) if nc == cc else f'{nc}/{cc}', 'tottime': tt * 1000, 'cumtime': ct * 1000,
        'name': name, 'file': '' if file == '~' else file, 'line': str(line) if line else '',
    } for (file, line, name), (cc, nc, tt, ct, _) in stats.items()]


def own_time_split(rows, total_ms):
    """Own time per origin as [{'key', 'label', 'ms', 'pct'}], with what the rows don't cover as 'other'."""
    ms = dict.fromkeys((key for key, _ in ORIGINS), 0)
    for r in rows:
        ms[origin(r['file'], r['name'])] += r['tottime']
    total = max(total_ms, sum(ms.values()))
    if not total:
        return []
    parts = [{'key': key, 'label': label, 'ms': ms[key]} for key, label in ORIGINS]
    parts.append({'key': 'other', 'label': 'Not in the recorded output', 'ms': total - sum(ms.values())})
    return [{**p, 'pct': p['ms'] / total * 100} for p in parts if p['key'] == 'app' or p['ms'] >= total * MIN_SHARE]


def flame(stats):
    """Frames to draw: {'frames', 'rows', 'hidden', 'total'}, positions in percent of the total."""
    children = {}
    for func, (_, _, _, spent, callers) in stats.items():
        others = {caller: edge[3] for caller, edge in callers.items() if caller != func}
        if len(others) == 1:
            # The same number by definition, but another server thread can zero the recorded one.
            others = dict.fromkeys(others, spent)
        for caller, seconds in others.items():
            children.setdefault(caller, []).append((func, seconds))
    roots = sorted(((f, s[3]) for f, s in stats.items() if not set(s[4]) - {f}), key=lambda r: -r[1])
    total = sum(s for _, s in roots)
    if not total:
        return None
    floor, frames, hidden, steps = total * MIN_SHARE, [], 0, 0

    def callees(func, seconds, path):
        """What `func` called during `seconds`, longest first, as [(function, seconds)].

        Django's middleware runs one wrapper inside another, so the wrapper's calls overlap and add
        up to more than its own time. The longest one is then the outermost, and the others turn up
        inside it, because `path` holds the calls already followed.
        """
        scale = seconds / stats[func][3] if stats[func][3] else 0
        out = []
        for callee, s in sorted(children.get(func, ()), key=lambda c: -c[1]):
            s = min(s * scale, seconds)
            if s >= floor and (func, callee) not in path:
                out.append((callee, s))
                seconds -= s
        return out

    def visit(func, seconds, x, depth, path):
        nonlocal hidden, steps
        steps += 1
        if len(frames) >= MAX_FRAMES or steps > MAX_STEPS:
            return
        file, line, name = func
        kids = callees(func, seconds, path)
        kind = origin(file, name)
        if kind != 'app' and len(kids) == 1 and kids[0][1] >= seconds * PASS_ON_SHARE:
            hidden += 1
        else:
            frames.append({
                'name': short_name(name), 'where': '' if file == '~' else f'{file if kind == "app" else lib_path(file)}:{line}',
                'origin': kind, 'ms': seconds * 1000, 'x': x / total * 100, 'w': seconds / total * 100, 'depth': depth,
            })
            depth += 1
        if len(path) < MAX_STACK:
            for callee, s in kids:
                visit(callee, s, x, depth, path | {(func, callee)})
                x += s

    x = 0
    for func, seconds in roots:
        if seconds >= floor:
            visit(func, seconds, x, 0, frozenset())
        x += seconds
    return {'frames': frames, 'rows': max((f['depth'] for f in frames), default=-1) + 1, 'hidden': hidden, 'total': total * 1000}

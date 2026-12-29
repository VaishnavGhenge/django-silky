import hashlib
import re

from silk.utils.bounded_cache import BoundedCache

# Only replace single-quoted string *literals* (values).
# Double-quoted identifiers like "table"."column" are kept intact
# so the fingerprint remains human-readable for grouping.
_RE_STRINGS = re.compile(r"'[^']*'")
# A %s placeholder in a stored template stands for a value, like a literal.
_RE_PLACEHOLDERS = re.compile(r'%s')
_RE_NUMBERS = re.compile(r'\b\d+\b')
_RE_WHITESPACE = re.compile(r'\s+')
_HASHES = BoundedCache(2_000_000)


def fingerprint_query(sql: str) -> str:
    s = _RE_STRINGS.sub('?', sql)
    s = _RE_PLACEHOLDERS.sub('?', s)
    s = _RE_NUMBERS.sub('?', s)
    return _RE_WHITESPACE.sub(' ', s).strip().lower()


def pattern_hash(sql: str) -> str:
    """Stable id for a query's shape: SHA-1 of its fingerprint (values replaced by ?)."""
    sql = sql or ''
    return _HASHES.get(sql) or _HASHES.put(
        sql, hashlib.sha1(fingerprint_query(sql).encode('utf-8')).hexdigest(), len(sql) + 200)


class NPlusOneGroup:
    __slots__ = ('fingerprint', 'queries', 'count', 'representative', 'total_time_taken')

    def __init__(self, fingerprint, queries):
        self.fingerprint = fingerprint
        self.queries = queries
        self.count = len(queries)
        self.representative = queries[0]
        self.total_time_taken = sum(q.time_taken for q in queries)


class NPlusOneResult:
    __slots__ = ('groups', 'flagged_query_ids', 'has_n_plus_one')

    def __init__(self, groups):
        self.groups = groups
        self.flagged_query_ids = {q.pk for g in groups for q in g.queries}
        self.has_n_plus_one = bool(groups)


def detect_n_plus_one(queries, threshold=3) -> NPlusOneResult:
    buckets = {}
    for q in queries:
        buckets.setdefault(fingerprint_query(q.query), []).append(q)
    flagged = [NPlusOneGroup(fp, qs) for fp, qs in buckets.items() if len(qs) >= threshold]
    flagged.sort(key=lambda g: g.count, reverse=True)
    return NPlusOneResult(flagged)


class RepeatedPattern:
    __slots__ = ('count', 'total_time_taken', 'representative')

    def __init__(self, count, total_time_taken, representative):
        self.count = count
        self.total_time_taken = total_time_taken
        self.representative = representative


class RepeatedPatterns:
    __slots__ = ('groups', 'flagged_query_ids', 'has_n_plus_one')

    def __init__(self, groups, flagged_query_ids):
        self.groups = groups
        self.flagged_query_ids = flagged_query_ids
        self.has_n_plus_one = bool(groups)


def detect_n_plus_one_in_db(queries, threshold=3):
    """detect_n_plus_one for a SQLQuery queryset, by the stored pattern_hash.

    Reads three small columns of each query, and only the SQL of one
    representative per repeated shape, never a traceback.
    """
    shapes = {}
    for h, pk, ms in queries.exclude(pattern_hash='').order_by('pk').values_list('pattern_hash', 'pk', 'time_taken'):
        shapes.setdefault(h, []).append((pk, ms or 0))
    repeated = sorted((found for found in shapes.values() if len(found) >= threshold), key=len, reverse=True)
    if not repeated:
        return RepeatedPatterns([], set())
    reps = queries.model.objects.using(queries.db).only('pk', 'query', 'params', 'pattern_hash').in_bulk([found[0][0] for found in repeated])
    groups = [RepeatedPattern(len(found), sum(ms for _, ms in found), reps[found[0][0]]) for found in repeated]
    flagged = {pk for found in repeated for pk, _ in found}
    return RepeatedPatterns(groups, flagged)

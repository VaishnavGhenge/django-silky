"""One row per request for its SQL queries, instead of one row per query.

SQL templates, stacks and plans repeat endlessly, so each distinct text is
stored once in SharedText and referred to by a hash of its content. What is left
of a query (start, duration, parameters) goes into one compressed QueryPack row
for the whole request. QueryPack also holds totals as columns, for filters, and
a list of groups (same SQL, stack and plan), so the SQL, Hotspots and Compare
pages can add up requests without reading single queries.
"""
import json
import re
import time
from datetime import datetime, timedelta, timezone
from hashlib import blake2b

from django.conf import settings
from django.db import IntegrityError, connections, transaction
from django.utils import timezone as django_timezone

from silk.codec import pack, unpack
from silk.utils.insights import code_location
from silk.utils.n_plus_one import pattern_hash

# A packed query's id is FIRST_ID + pack id * SLOTS + its position. Far above any silk_sqlquery id,
# below 2**53 so JavaScript and jq read it exactly.
FIRST_ID = 10 ** 12
SLOTS = 10 ** 5

SQL, STACK, PLAN = 's', 't', 'p'
# A group in QueryPack.group_data.
G_SQL, G_STACK, G_PLAN, G_COUNT, G_TOTAL, G_MAX, G_FIRST = range(7)

# How long this process trusts that a text it saw in the database is still there. Another process may
# have removed it (flush, "Clear all"), so this is how long a text can be missing before it is stored again.
KNOWN = 60
# A text's last_used is refreshed at most once per TOUCH seconds, so it is never more than TOUCH + KNOWN
# older than a pack that refers to it. Removing unused texts relies on that: see prune_texts().
TOUCH = 3600
PRUNE_MARGIN = timedelta(seconds=4 * TOUCH)
MAX_KNOWN = 20000
BATCH = 500

_known = {}
_MISSING = {SQL: '-- SQL text', STACK: 'Stack', PLAN: 'Plan'}
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_NAIVE_EPOCH = datetime(1970, 1, 1)
_US = timedelta(microseconds=1)


def is_packed_id(pk):
    return isinstance(pk, int) and pk >= FIRST_ID


def packed_id(pack_id, position):
    return FIRST_ID + pack_id * SLOTS + position


def split_id(pk):
    return divmod(pk - FIRST_ID, SLOTS)


# ── Shared texts ──────────────────────────────────────────────────

def forget_texts(**_):
    """Make this process look every text up again, because the tables were emptied."""
    _known.clear()


def _scope(using):
    connection = connections[using]
    # Tenants in PostgreSQL schemas share an alias and a database name, but not their tables.
    return using, str(connection.settings_dict.get('NAME')), getattr(connection, 'schema_name', None)


def text_id(kind, text):
    """The id of a text comes from its content, so an id kept anywhere can never lead to another text."""
    raw = blake2b(kind.encode() + text.encode('utf-8', 'surrogatepass'), digest_size=8).digest()
    return int.from_bytes(raw, 'big') >> 1


def missing_text(kind, ref):
    """What is shown for a text that is no longer stored. The id keeps different queries apart."""
    # The x makes the id a word: fingerprint_query() would replace a number.
    return f'{_MISSING[kind]} not stored any more (x{ref:x})'


def label_of(kind, text):
    """What the pages group a text by, so they need not read the text itself."""
    return pattern_hash(text) if kind == SQL else code_location(text) if kind == STACK else ''


def _insert_texts(rows, using):
    from silk.models import SharedText
    manager = SharedText.objects.using(using)
    if connections[using].features.supports_ignore_conflicts:
        manager.bulk_create(rows, ignore_conflicts=True)
        return
    for row in rows:
        try:
            with transaction.atomic(using=using):
                row.save(using=using, force_insert=True)
        except IntegrityError:
            pass   # another process stored it first


def text_refs(texts, using):
    """{(kind, text): (id, label)} for *texts*, storing the ones the database does not have."""
    from silk.models import SharedText
    known = _known.setdefault(_scope(using), {})
    now, moment = time.time(), django_timezone.now()
    out, unsure = {}, {}
    for key in texts:
        ref = text_id(*key)
        label, expires = known.get(ref, ('', 0))
        if expires > now:
            out[key] = ref, label
        else:
            unsure[ref] = key
    if not unsure:
        return out

    # Sorted, so two processes storing the same texts wait for each other instead of deadlocking.
    ids, shared, learned = sorted(unsure), SharedText.objects.using(using), {}
    for i in range(0, len(ids), BATCH):
        for ref, label, last_used in shared.filter(pk__in=ids[i:i + BATCH]).order_by('pk').values_list('pk', 'label', 'last_used'):
            learned[ref] = label or '', now + KNOWN
            if last_used < moment - timedelta(seconds=TOUCH):
                shared.filter(pk=ref).update(last_used=moment)
    absent = [SharedText(id=ref, data=pack(unsure[ref][1].encode('utf-8', 'surrogatepass')), label=label_of(*unsure[ref]), last_used=moment)
              for ref in ids if ref not in learned]
    if absent:
        _insert_texts(absent, using)
        learned.update({row.pk: (row.label, now + KNOWN) for row in absent})
    out.update({unsure[ref]: (ref, label) for ref, (label, _) in learned.items()})

    def remember():
        if len(known) + len(learned) > MAX_KNOWN:
            known.clear()
        known.update(learned)
    # Not before the commit: a rolled back text would be referred to without existing.
    transaction.on_commit(remember, using=using, robust=True)
    return out


def load_texts(refs, using):
    """{id: text} for the ids in *refs*."""
    from silk.models import SharedText
    ids, out = sorted(refs), {}
    for i in range(0, len(ids), BATCH):
        for pk, data in SharedText.objects.using(using).filter(pk__in=ids[i:i + BATCH]).values_list('pk', 'data'):
            out[pk] = unpack(data).decode('utf-8', 'surrogatepass')
    return out


def prune_texts(using=None):
    """Delete the texts no remaining request can refer to.

    Needs no join: a request marks the texts it refers to as used (see TOUCH),
    so everything older than the oldest request, with a margin for clocks that
    differ, is unused.
    """
    from silk.models import Request, SharedText
    using = using or Request.objects.db
    oldest = Request.objects.using(using).order_by('start_time').values_list('start_time', flat=True).first()
    cutoff = (oldest or django_timezone.now()) - PRUNE_MARGIN
    # Not cascaded or collected: nothing has a foreign key to a text.
    SharedText.objects.using(using).filter(last_used__lt=cutoff)._raw_delete(using)


# ── Plans ─────────────────────────────────────────────────────────

_CONDITION = re.compile(r'(?:Cond|Filter): .*')
_VALUE = re.compile(r"'(?:[^']|'')*'|(?<![\w.$])-?\d+(?:\.\d+)?(?![\w.])")
_SLOT = re.compile('\x02(\\d*)(q?)\x03')


def _plan_params(params):
    """{text of a parameter: its position} from the stored JSON list."""
    if not params:
        return {}
    out = {}
    for i, value in enumerate(json.loads(params)):
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            out.setdefault(str(value), i)
    return out


def split_plan(plan, params):
    """(template, literals): *plan* without the values it ran with, so runs with other values share it.

    PostgreSQL prints them in its conditions. A value that is one of the query's
    parameters becomes its position, any other goes into literals.
    """
    if not plan or ('Cond: ' not in plan and 'Filter: ' not in plan) or '\x02' in plan or '\x03' in plan:
        return plan, None
    positions, literals = _plan_params(params), []

    def value(m):
        text = m.group()
        quoted = text[0] == "'"
        i = positions.get(text[1:-1].replace("''", "'") if quoted else text)
        if i is None:
            literals.append(text)
            return '\x02\x03'
        return f'\x02{i}{"q" if quoted else ""}\x03'
    template = _CONDITION.sub(lambda m: _VALUE.sub(value, m.group()), plan)
    return template, literals or None


def join_plan(template, params, literals):
    if not template or '\x02' not in template:
        return template
    values, rest = json.loads(params) if params else [], iter(literals or ())

    def fill(m):
        if not m.group(1):
            return next(rest, '?')
        text = str(values[int(m.group(1))])
        return "'" + text.replace("'", "''") + "'" if m.group(2) else text
    return _SLOT.sub(fill, template)


# ── Packs ─────────────────────────────────────────────────────────

def _micros(moment):
    return (moment - (_EPOCH if moment.tzinfo else _NAIVE_EPOCH)) // _US


def _moment(micros):
    return (_EPOCH if settings.USE_TZ else _NAIVE_EPOCH) + timedelta(microseconds=micros)


def _dumps(value):
    return json.dumps(value, separators=(',', ':'), ensure_ascii=False).encode('utf-8', 'surrogatepass')


def encode(queries, using):
    """Fields of the QueryPack for *queries*, dicts as the collector holds them."""
    texts, parts = {}, []
    for q in queries:
        plan, literals = split_plan(q.get('analysis'), q.get('params'))
        keys = ((SQL, q['query']), (STACK, q['traceback']), (PLAN, plan) if plan else None)
        for key in keys:
            if key:
                texts[key] = None
        parts.append((keys, literals))
    refs = text_refs(texts, using)

    groups, order, repeats = {}, [], {}
    starts, durations, params, extra, identifiers = [], [], [], [], []
    first = previous = _micros(queries[0]['start_time'])
    for i, (q, (keys, literals)) in enumerate(zip(queries, parts)):
        start = _micros(q['start_time'])
        took = max(0, _micros(q['end_time']) - start)
        group = groups.get(keys)
        if group is None:
            sql, stack, plan = keys
            group = groups[keys] = [len(groups), refs[sql][0], refs[stack][0], refs[plan][0] if plan else 0, 0, 0, 0, i]
        group[4] += 1
        group[5] += took
        group[6] = max(group[6], took)
        shape = refs[keys[0]][1]
        repeats[shape] = repeats.get(shape, 0) + 1
        order.append(group[0])
        starts.append(start - previous)
        previous = start
        durations.append(took)
        params.append(q.get('params'))
        extra.append(literals)
        identifiers.append(q.get('identifier', -1))
    rows = {'t': first, 'g': order, 's': starts, 'd': durations}
    if any(p is not None for p in params):
        rows['p'] = params
    if any(extra):
        rows['x'] = extra
    if identifiers != list(range(1, len(queries) + 1)):
        rows['i'] = identifiers
    return {'n': len(queries), 'ms': sum(durations) / 1000, 'repeats': max(repeats.values()),
            'group_data': pack(_dumps([g[1:] for g in groups.values()])), 'query_data': pack(_dumps(rows))}


def store(request, queries, using, again=False):
    from silk.models import QueryPack
    packs, fields = QueryPack.objects.using(using), encode(queries, using)
    if again:
        packs.update_or_create(request=request, defaults=fields)
    else:
        packs.create(request=request, **fields)


def read(blob):
    """group_data or query_data as Python objects."""
    return json.loads(unpack(blob).decode('utf-8', 'surrogatepass'))


def field_rows(packs, using, wanted=None):
    """SQLQuery field values, as dicts, for the queries in *packs*.

    wanted: {pack id: positions} limits what is built.
    """
    decoded = [(p, read(p.group_data), read(p.query_data)) for p in packs]
    needed = set()
    for p, groups, rows in decoded:
        used = groups if wanted is None else [groups[rows['g'][i]] for i in wanted[p.pk] if i < p.n]
        needed.update(ref for g in used for ref in g[:G_COUNT] if ref)
    texts, labels = load_texts(needed, using), {}

    def text(kind, ref):
        return texts[ref] if ref in texts else missing_text(kind, ref)

    def label(kind, ref):
        if ref not in labels:
            labels[ref] = label_of(kind, text(kind, ref))
        return labels[ref]
    for p, groups, rows in decoded:
        starts, moment = [], rows['t']
        for delta in rows['s']:
            moment += delta
            starts.append(moment)
        params, extra, identifiers = rows.get('p'), rows.get('x'), rows.get('i')
        for i in range(p.n) if wanted is None else sorted(j for j in wanted[p.pk] if j < p.n):
            g, took = groups[rows['g'][i]], rows['d'][i]
            values = params[i] if params else None
            yield {
                'id': packed_id(p.pk, i), 'request_id': p.request_id, 'query': text(SQL, g[G_SQL]), 'params': values,
                'start_time': _moment(starts[i]), 'end_time': _moment(starts[i] + took), 'time_taken': took / 10 ** 6 * 1000,
                'identifier': identifiers[i] if identifiers else i + 1, 'traceback': text(STACK, g[G_STACK]),
                'analysis': join_plan(text(PLAN, g[G_PLAN]), values, extra[i] if extra else None) if g[G_PLAN] else None,
                'pattern_hash': label(SQL, g[G_SQL]), 'code_location': label(STACK, g[G_STACK]),
            }


def instances(packs, using, wanted=None):
    """The packed queries as SQLQuery objects that are marked as saved."""
    from silk.models import SQLQuery
    out = []
    for values in field_rows(packs, using, wanted):
        q = SQLQuery(**values)
        q._state.adding, q._state.db = False, using
        out.append(q)
    return out

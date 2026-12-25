"""SQLQuery.objects over both layouts: rows in silk_sqlquery and queries packed per request.

The database answers for the rows. For packs the same query is evaluated in
Python: the filters pick the packs, then the queries in them. That is quick for
one request, which is what code outside Silk usually asks for, and correct but
slow over all requests, so pages that add up everything use silk.pack_stats.
"""
import operator

from django.db import NotSupportedError, models
from django.db.models import Aggregate, Sum
from django.db.models.expressions import Col, Star
from django.db.models.query import (
    FlatValuesListIterable,
    ModelIterable,
    ValuesIterable,
    ValuesListIterable,
)
from django.db.models.sql.query import Query
from django.db.models.sql.where import NothingNode, WhereNode

from silk import packing


def _unsupported(what):
    return NotSupportedError(
        f'{what} is not supported for queries stored per request. Filter by request first and work on the list, '
        'or set SILKY_COMPACT_QUERIES = False to store one row per query.')


def _folded(op):
    return lambda a, b: op(str(a).lower(), str(b).lower())


# None never matches, as in SQL; isnull is handled apart.
_LOOKUPS = {
    'exact': operator.eq, 'in': lambda a, b: a in b, 'range': lambda a, b: b[0] <= a <= b[1],
    'gt': operator.gt, 'gte': operator.ge, 'lt': operator.lt, 'lte': operator.le,
    'contains': lambda a, b: str(b) in str(a), 'startswith': lambda a, b: str(a).startswith(str(b)),
    'endswith': lambda a, b: str(a).endswith(str(b)), 'iexact': _folded(operator.eq),
    'icontains': _folded(operator.contains), 'istartswith': _folded(str.startswith), 'iendswith': _folded(str.endswith),
}
_AGGREGATES = {'Count': len, 'Sum': sum, 'Avg': lambda values: sum(values) / len(values), 'Min': min, 'Max': max}


def _is_request_id(col):
    return isinstance(col, Col) and (col.target.attname == 'request_id'
                                     or (col.target.model._meta.model_name, col.target.name) == ('request', 'id'))


def _read(q, col):
    """The value of a column for the query *q*. Request ids as strings, which a caller may pass as UUIDs."""
    name = col.target.model._meta.model_name if isinstance(col, Col) else ''
    if _is_request_id(col):
        return None if q.request_id is None else str(q.request_id)
    if name not in ('sqlquery', 'request'):
        raise _unsupported('A filter or aggregate over anything but a field of the query or its request')
    return getattr(q if name == 'sqlquery' else q.request, col.target.attname)


class _Where:
    """A queryset's WHERE tree, evaluated on objects."""

    def __init__(self, using):
        self.using, self.values = using, {}

    def value(self, lookup):
        """The right hand side, with a subquery run only once."""
        if id(lookup) not in self.values:
            rhs = lookup.rhs
            if isinstance(rhs, Query):
                rhs = rhs.clone()
                if not rhs.has_select_fields:
                    rhs.clear_select_clause()
                    rhs.add_fields(['pk'])
                rhs = {row[0] for row in rhs.get_compiler(self.using).results_iter()}
            elif hasattr(rhs, 'as_sql'):
                raise _unsupported('A filter that compares with an expression')
            elif lookup.lookup_name == 'in':
                rhs = set(rhs)
            if _is_request_id(lookup.lhs):
                rhs = {str(v) for v in rhs} if isinstance(rhs, set) else str(rhs)
            self.values[id(lookup)] = rhs
        return self.values[id(lookup)]

    def matches(self, node, q):
        if isinstance(node, NothingNode):
            return False
        if isinstance(node, WhereNode) and node.connector in ('AND', 'OR'):
            combine = all if node.connector == 'AND' else any
            return combine(self.matches(child, q) for child in node.children) != node.negated
        name = getattr(node, 'lookup_name', None)
        if name == 'isnull':
            return (_read(q, node.lhs) is None) == bool(node.rhs)
        if name not in _LOOKUPS:
            raise _unsupported(f'The filter {name or type(node).__name__}')
        value = _read(q, node.lhs)
        return value is not None and _LOOKUPS[name](value, self.value(node))


class SQLQueryQuerySet(models.QuerySet):
    _rows_only = False

    def rows(self):
        """Only the queries stored as rows in silk_sqlquery."""
        clone = self._chain()
        clone._rows_only = True
        return clone

    def _clone(self):
        clone = super()._clone()
        clone._rows_only = self._rows_only
        return clone

    # ── Which packs ──

    def _packs(self):
        """(packs that can hold matching queries, positions wanted from each or None for all)."""
        from silk.models import QueryPack
        query, packs, wanted = self.query, QueryPack.objects.using(self.db).order_by('pk'), None
        profile_link = self.model.profiles.through._meta.db_table
        # A query that belongs to a profile block is always stored as a row.
        if self._rows_only or query.is_empty() or profile_link in {getattr(t, 'table_name', None) for t in query.alias_map.values()}:
            return packs.none(), None
        where = _Where(self.db)
        for node in query.where.children if query.where.connector == 'AND' and not query.where.negated else ():
            if getattr(node, 'lookup_name', '') not in ('exact', 'in') or not isinstance(node.lhs, Col):
                continue
            value = where.value(node)
            value = value if isinstance(value, set) else {value}
            if _is_request_id(node.lhs):
                packs = packs.filter(request_id__in=value)
            elif node.lhs.target.primary_key and node.lhs.target.model is self.model:
                positions = {}
                for pk in value:
                    if packing.is_packed_id(pk):
                        pack_id, position = packing.split_id(pk)
                        positions.setdefault(pack_id, set()).add(position)
                wanted = positions if wanted is None else {p: wanted[p] & i for p, i in positions.items() if p in wanted}
                packs = packs.filter(pk__in=list(wanted))
        return packs, wanted

    def _whole_packs(self):
        """Whether the filters choose requests only, so that every query of the chosen packs matches."""
        query, nodes = self.query, self.query.where.children
        if (query.is_sliced or query.distinct or query.combinator or query.group_by is not None or query.where.negated or len(nodes) > 1):
            return False
        return all(getattr(n, 'lookup_name', '') in ('exact', 'in') and _is_request_id(n.lhs) for n in nodes)

    def _packed(self, packs, wanted):
        """The packed queries that match the filters."""
        found, where = packing.instances(packs, self.db, wanted), _Where(self.db)
        for field, known in self._known_related_objects.items():
            known = {str(pk): instance for pk, instance in known.items()}
            for q in found:
                if str(getattr(q, field.attname)) in known:
                    setattr(q, field.name, known[str(getattr(q, field.attname))])
        return [q for q in found if where.matches(self.query.where, q)]

    # ── Reading ──

    @staticmethod
    def _attribute(q, name):
        for part in ('request_id' if name == 'request' else name).split('__'):
            q = getattr(q, part, None)
        return q

    def _merged(self, packs, wanted):
        """The matching queries of both layouts as objects, sorted and sliced as asked."""
        if self.query.annotations or self.query.group_by is not None or self.query.combinator:
            raise _unsupported('annotate() or a union')
        rows = self.rows()
        rows.query.clear_limits()
        rows.query.clear_ordering(force=True)
        rows.query.clear_select_clause()
        rows.query.default_cols = True
        rows.query.distinct = False
        rows._iterable_class, rows._fields = ModelIterable, None
        items = list(rows) + self._packed(packs, wanted)
        for name in reversed(self.query.order_by):
            if not isinstance(name, str) or name == '?':
                raise _unsupported('Ordering by an expression')
            items.sort(key=lambda q, name=name.lstrip('-'): ((v := self._attribute(q, name)) is not None, v),
                       reverse=name.startswith('-') == self.query.standard_ordering)
        names = list(self._fields or [f.attname for f in self.model._meta.concrete_fields])
        if self.query.distinct:
            unique = {}
            for q in items:
                unique.setdefault(tuple(self._attribute(q, n) for n in names), q)
            items = list(unique.values())
        return items[self.query.low_mark:self.query.high_mark], names

    def _results(self, packs, wanted):
        """What iterating a plain queryset, values() or values_list() gives."""
        items, names = self._merged(packs, wanted)
        kind = self._iterable_class
        if kind is ModelIterable:
            return items
        rows = [tuple(self._attribute(q, n) for n in names) for q in items]
        if kind is ValuesIterable:
            return [dict(zip(names, row)) for row in rows]
        if kind is FlatValuesListIterable:
            return [row[0] for row in rows]
        if kind is ValuesListIterable:
            return rows
        raise _unsupported(kind.__name__)

    def _fetch_all(self):
        if self._result_cache is None:
            packs, wanted = self._packs()
            if packs:
                self._result_cache = self._results(packs, wanted)
        super()._fetch_all()

    def iterator(self, *args, **kwargs):
        packs, wanted = self._packs()
        return iter(self._results(packs, wanted)) if packs else super().iterator(*args, **kwargs)

    def count(self):
        if self._result_cache is not None:
            return len(self._result_cache)
        packs, wanted = self._packs()
        if wanted is None and self._whole_packs():
            return super().count() + (packs.aggregate(total=Sum('n'))['total'] or 0)
        return len(self._merged(packs, wanted)[0]) if packs else super().count()

    def exists(self):
        if self._result_cache is not None:
            return bool(self._result_cache)
        return super().exists() or self.count() > 0

    def aggregate(self, *args, **kwargs):
        packs, wanted = self._packs()
        if not packs:
            return super().aggregate(*args, **kwargs)
        items, out = self._merged(packs, wanted)[0], {}
        for name, expression in {**{a.default_alias: a for a in args}, **kwargs}.items():
            compute = _AGGREGATES.get(type(expression).__name__) if isinstance(expression, Aggregate) else None
            if compute is None or expression.filter is not None:
                raise _unsupported('aggregate() with anything but a plain Count, Sum, Avg, Min or Max')
            expression = expression.resolve_expression(self.query.chain(), allow_joins=True, summarize=False)
            source = expression.get_source_expressions()[0]
            values = items if isinstance(source, Star) else [v for v in (_read(q, source) for q in items) if v is not None]
            values = set(values) if expression.distinct else values
            out[name] = compute(values) if values or compute is len else None
        return out

    # ── Writing ──

    def update(self, **kwargs):
        packs, wanted = self._packs()
        if packs and self._packed(packs, wanted):
            raise _unsupported('update()')
        return super().update(**kwargs)
    update.alters_data = True

    def delete(self):
        packs, wanted = self._packs()
        removed = 0
        if wanted is None and self._whole_packs():
            removed = packs.aggregate(total=Sum('n'))['total'] or 0
            packs.delete()
        elif packs and self._packed(packs, wanted):
            raise _unsupported('delete() of some of the queries in a request')
        total, per_model = super().delete()
        if removed:
            per_model[self.model._meta.label] = per_model.get(self.model._meta.label, 0) + removed
        return total + removed, per_model
    delete.alters_data = True
    delete.queryset_only = True

"""Store a query's parameters next to its SQL template, masking values bound to sensitive columns.

The column a parameter binds to is read from the SQL around its placeholder:

- ``col <op> %s`` for =, <>, !=, <, >, <=, >=, LIKE, ILIKE, REGEXP, the
  PostgreSQL regex operators ~, ~*, !~, !~*, IN, BETWEEN and IS [NOT] DISTINCT FROM;
- ``col IN (%s, %s, ...)``, ``col BETWEEN %s AND %s``, ``REGEXP_LIKE(col, %s)``;
- tuples, by position: ``(a, b) IN ((%s, %s))``, ``(a, b) = (%s, %s)``;
- the column or placeholder wrapped in a function or cast: ``UPPER("t"."col"::text) = UPPER(%s)``;
- any expression after ``SET col =`` up to the next top-level comma, including
  bulk_update's ``CASE WHEN ... THEN %s``.

Identifiers may be bare, "double-quoted" or `backticked`. When the column cannot
be read (an expression on the left, a placeholder in a SELECT list, raw SQL in an
unusual shape) the value is stored unmasked. A JSONField key lookup is matched on
the column's name, not the key's.

Django runs INSERTs through SQLInsertCompiler.execute_sql, which Silk does not
wrap, so INSERT statements are never recorded and need no handling here.
"""
import json
import math
import re

from django.utils.crypto import salted_hmac
from django.utils.encoding import force_str

from silk.utils.bounded_cache import BoundedCache
from silk.utils.masking import MASK, sensitive_key_pattern

_TOKEN = re.compile(r"""
    '(?:[^']|'')*'
  | "(?:[^"]|"")*"
  | `(?:[^`]|``)*`
  | %%
  | %s
  | [A-Za-z_][\w$]*
  | \d+(?:\.\d+)?
  | <=|>=|<>|!=|::|\|\||->>|->|\#>>|\#>|!~\*|!~|~\*
  | \S
""", re.X)

_OPERATORS = {
    '=', '<>', '!=', '<', '>', '<=', '>=', '~', '~*', '!~', '!~*',
    'LIKE', 'ILIKE', 'REGEXP', 'RLIKE', 'GLOB', 'IN', 'BETWEEN',
}
# Words that end the right-hand side of a comparison or a SET assignment.
_BOUNDARIES = {
    'AND', 'OR', 'WHERE', 'WHEN', 'THEN', 'ELSE', 'HAVING', 'LIMIT', 'OFFSET', 'ORDER', 'GROUP',
    'FROM', 'RETURNING', 'SELECT', 'ON', 'JOIN', 'SET', 'UNION', 'VALUES', 'USING', 'FOR',
}
_NOT_COLUMNS = _BOUNDARIES | {
    'NOT', 'NULL', 'TRUE', 'FALSE', 'CASE', 'END', 'AS', 'IS', 'DISTINCT', 'BINARY', 'ANY', 'ALL', 'SOME',
    'EXISTS', 'IN', 'LIKE', 'ILIKE', 'REGEXP', 'RLIKE', 'GLOB', 'BETWEEN', 'ESCAPE', 'COLLATE',
}
# Functions that take the column first and the pattern after it.
_COLUMN_FIRST = {'REGEXP_LIKE'}
# ("t"."config" -> %s) keeps "config" as the column the expression stands for.
_JSON_PATH = {'->', '->>', '#>', '#>>'}
_PLACEHOLDER = re.compile(r'%s')
_HMAC_SALT = 'silk.sql_params.masked'
_SENSITIVE_POSITIONS = BoundedCache(2_000_000)
_ENCODER = json.JSONEncoder(ensure_ascii=False)


def _is_identifier(token):
    if token[0] in '"`':
        return True
    return (token[0].isalpha() or token[0] == '_') and token.upper() not in _NOT_COLUMNS


def _name(token):
    if token[0] in '"`':
        quote = token[0]
        return token[1:-1].replace(quote * 2, quote)
    return token


class _Frame:
    """One parenthesised group or CASE block of the statement.

    inherited: the columns the enclosing right-hand side binds to, if any.
    mode: 'list' (an IN list: each element binds to all of inherited),
    'tuple' (element i binds to inherited[i]) or 'pass' (everything binds to inherited).
    op_bind: the columns of an operator seen in this frame, until a boundary.
    """
    __slots__ = ('kind', 'func', 'inherited', 'mode', 'op_bind', 'last_cols', 'elem_cols', 'between')

    def __init__(self, kind='group', func='', inherited=None, mode='pass'):
        self.kind = kind
        self.func = func
        self.inherited = inherited
        self.mode = mode
        self.op_bind = None
        self.last_cols = None
        self.elem_cols = []
        self.between = False

    def binding(self):
        if self.op_bind is not None:
            return self.op_bind
        if self.func in _COLUMN_FIRST and self.elem_cols:
            return [self.elem_cols[0]]
        if self.inherited is None:
            return None
        if self.mode == 'tuple':
            i = len(self.elem_cols)
            return [self.inherited[i]] if i < len(self.inherited) else None
        return self.inherited

    def end_element(self):
        self.elem_cols.append(self.last_cols[-1] if self.last_cols else None)
        self.last_cols = None
        self.op_bind = None
        self.between = False

    def clear(self):
        self.op_bind = None
        self.last_cols = None
        self.between = False


def placeholder_columns(sql):
    """The column each %s placeholder in *sql* binds to, in order; None where it cannot be read.

    One left-to-right pass over the tokens, so the cost is linear in the length of the SQL.
    """
    tokens = _TOKEN.findall(sql)
    frames = [_Frame()]
    out = []
    prev = ''
    prev2 = ''
    for k, t in enumerate(tokens):
        frame = frames[-1]
        up = t.upper()
        nxt = tokens[k + 1] if k + 1 < len(tokens) else ''
        if t == '%s':
            bind = frame.binding()
            out.append(bind[0] if bind and len(bind) == 1 else None)
            if prev not in _JSON_PATH:
                frame.last_cols = None
        elif t == '(':
            bind = frame.binding()
            func = prev.upper() if prev and _is_word(prev) and prev.upper() not in _BOUNDARIES else ''
            if prev.upper() == 'IN':
                mode = 'list'
            elif bind and len(bind) > 1:
                mode = 'tuple'
            else:
                mode = 'pass'
            if prev2 == '::':
                kind = 'type'
            elif func and func != 'IN':
                kind = 'func'
            else:
                kind = 'group'
            frames.append(_Frame(kind, func, bind, mode))
        elif t == ')':
            if len(frames) == 1:
                frame.clear()
            else:
                frames.pop()
                frame.end_element()
                cols = frame.elem_cols
                parent = frames[-1]
                if frame.kind == 'type':
                    pass
                elif frame.kind == 'func':
                    named = [c for c in cols if c]
                    parent.last_cols = [named[-1]] if named else None
                else:
                    parent.last_cols = cols if any(cols) else None
        elif up == 'CASE':
            frames.append(_Frame('case', '', frame.binding(), 'pass'))
        elif up == 'END' and frame.kind == 'case':
            frames.pop()
            frames[-1].last_cols = None
        elif t == ',':
            frame.end_element()
        elif up == 'AND' and frame.between:
            frame.between = False
        elif up == 'FROM' and prev.upper() == 'DISTINCT' and prev2.upper() in ('IS', 'NOT'):
            frame.op_bind = frame.last_cols or [None]
        elif up in _OPERATORS:
            frame.op_bind = frame.last_cols or [None]
            frame.between = up == 'BETWEEN'
        elif up in _BOUNDARIES:
            if up in ('WHEN', 'THEN', 'ELSE') and frame.kind == 'case':
                frame.op_bind = None
                frame.last_cols = None
            else:
                frame.clear()
        elif prev == '::':
            pass
        elif _is_identifier(t) and nxt != '(':
            frame.last_cols = [_name(t)]
        prev2, prev = prev, t
    return out


def _is_word(token):
    return token[0].isalpha() or token[0] == '_'


def _encode(value):
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int) or (isinstance(value, float) and math.isfinite(value)):
        return value
    return force_str(value)


def _masked(value):
    """Stand-in for a sensitive value: equal values get equal tags, so repeats can still be told apart."""
    tag = salted_hmac(_HMAC_SALT, force_str(value), algorithm='sha256').hexdigest()[:8]
    return {'masked': tag}


def _sensitive_positions(sql, pattern):
    """Indexes of the placeholders in *sql* that bind to a column whose name matches *pattern*."""
    key = (sql, pattern.pattern)
    positions = _SENSITIVE_POSITIONS.get(key)
    if positions is None:
        # A column can only match if its name appears somewhere in the SQL, so most queries skip parsing.
        columns = placeholder_columns(sql) if pattern.search(sql) else ()
        positions = tuple(i for i, column in enumerate(columns) if column and pattern.search(column))
        _SENSITIVE_POSITIONS.put(key, positions, len(sql) + 200)
    return positions


def capture_params(sql, params):
    """(JSON list for SQLQuery.params, whether any value was masked) for *params* of *sql*.

    None, booleans and numbers keep their JSON type so the display can tell
    them from strings; everything else is stored as text. A value bound to a
    sensitive column is stored as {"masked": <8 hex chars of an HMAC of it>}.
    """
    if not params:
        return '[]', False
    values = [_encode(p) for p in params]
    masked = False
    pattern = sensitive_key_pattern()
    if pattern:
        for index in _sensitive_positions(sql, pattern):
            if index < len(values) and values[index] is not None:
                values[index] = _masked(values[index])
                masked = True
    return _ENCODER.encode(values), masked


def _literal(value):
    if value is None:
        return 'NULL'
    if isinstance(value, dict):
        return "'%s'" % MASK
    if isinstance(value, (bool, int, float)):
        return str(value)
    return "'%s'" % str(value).replace("'", "''")


def display_sql(query, params):
    """*query* with its stored *params* filled in as SQL literals, or *query* as stored.

    Rows recorded before parameters were stored, or with SILKY_STORE_SQL_PARAMS
    off, have params NULL and are shown unchanged.
    """
    if params is None:
        return query
    try:
        values = json.loads(params)
        if not isinstance(values, list):
            return query
        return query % tuple(_literal(v) for v in values)
    except (ValueError, TypeError):
        return query


def has_placeholder(query):
    return bool(_PLACEHOLDER.search(query.replace('%%', '')))

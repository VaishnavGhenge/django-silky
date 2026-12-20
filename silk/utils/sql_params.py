"""Store a query's parameters next to its SQL template, masking values bound to sensitive columns.

The column a parameter binds to is read from the SQL around its placeholder:

- ``col <op> %s`` for =, <>, !=, <, >, <=, >=, LIKE, ILIKE, REGEXP, IN, BETWEEN
  and IS [NOT] DISTINCT FROM, in WHERE, HAVING, JOIN conditions and UPDATE SET;
- ``col IN (%s, %s, ...)``, ``col BETWEEN %s AND %s``;
- the column or placeholder wrapped in a function or cast: ``UPPER("t"."col"::text) = UPPER(%s)``;
- INSERT column lists, mapped by position to VALUES rows (one or many),
  PostgreSQL's ``SELECT * FROM UNNEST(...)`` and Oracle's ``SELECT ... UNION ALL`` bulk inserts.

Identifiers may be bare, "double-quoted" or `backticked`. When the column cannot
be read (an expression on the left, a placeholder in a SELECT list, raw SQL in an
unusual shape) the value is stored unmasked.
"""
import json
import math
import re

from django.utils.encoding import force_str

from silk.utils.masking import MASK, sensitive_key_pattern

_TOKEN = re.compile(r"""
    '(?:[^']|'')*'
  | "(?:[^"]|"")*"
  | `(?:[^`]|``)*`
  | %%
  | %s
  | [A-Za-z_][\w$]*
  | \d+(?:\.\d+)?
  | <=|>=|<>|!=|::|\|\|
  | \S
""", re.X)

_OPERATORS = {'=', '<>', '!=', '<', '>', '<=', '>=', 'LIKE', 'ILIKE', 'REGEXP', 'RLIKE', 'GLOB', 'IN', 'BETWEEN'}
_NOT_COLUMNS = {
    'AND', 'OR', 'NOT', 'NULL', 'TRUE', 'FALSE', 'SELECT', 'WHERE', 'SET', 'ON', 'HAVING', 'CASE', 'WHEN',
    'THEN', 'ELSE', 'END', 'VALUES', 'FROM', 'AS', 'IS', 'DISTINCT', 'BINARY', 'ANY', 'ALL', 'SOME',
}
_PLACEHOLDER = re.compile(r'%s')


def _is_identifier(token):
    if token[0] in '"`':
        return True
    return (token[0].isalpha() or token[0] == '_') and token.upper() not in _NOT_COLUMNS


def _name(token):
    if token[0] in '"`':
        quote = token[0]
        return token[1:-1].replace(quote * 2, quote)
    return token


def _matching_open(tokens, close):
    depth = 0
    for k in range(close, -1, -1):
        if tokens[k] == ')':
            depth += 1
        elif tokens[k] == '(':
            depth -= 1
            if depth == 0:
                return k
    return -1


def _matching_case(tokens, j):
    depth = 0
    for k in range(j, -1, -1):
        up = tokens[k].upper()
        if up == 'END':
            depth += 1
        elif up == 'CASE':
            if depth == 0:
                return k
            depth -= 1
    return 0


def _column_ending_at(tokens, j):
    """Name of the column whose expression ends at token j, or None."""
    if j >= 1 and tokens[j - 1] == '::':
        j -= 2
    if j < 0:
        return None
    if tokens[j] == ')':
        start = _matching_open(tokens, j)
        found = None
        for k in range(start + 1, j):
            t = tokens[k]
            if _is_identifier(t) and tokens[k - 1] != '::' and tokens[k + 1] != '(':
                found = t
        return _name(found) if found else None
    if _is_identifier(tokens[j]):
        return _name(tokens[j])
    return None


def _column_before(tokens, i):
    """Column compared with the placeholder at token i, read backwards from it, or None."""
    j = i - 1
    while j >= 0:
        t = tokens[j]
        up = t.upper()
        if t in ('(', ',', '%s', '||') or t[0] == "'":
            j -= 1
        elif up == 'BINARY' or (up not in _OPERATORS and _is_identifier(t) and tokens[j + 1] == '('):
            # MySQL's LIKE BINARY %s, or a function around the placeholder: UPPER(%s), ANY(%s)
            j -= 1
        elif up in ('ANY', 'ALL', 'SOME') and tokens[j + 1] == '(':
            j -= 1
        elif up == 'AND' and j >= 2 and tokens[j - 1] == '%s' and tokens[j - 2].upper() == 'BETWEEN':
            j -= 2
        elif up in ('THEN', 'ELSE'):
            # bulk_update: SET "col" = CASE WHEN ... THEN %s ... END, so the column sits before the CASE.
            j = _matching_case(tokens, j) - 1
        else:
            break
    if j < 0:
        return None
    up = tokens[j].upper()
    if up == 'FROM' and j >= 2 and tokens[j - 1].upper() == 'DISTINCT':
        j -= 2
        if j >= 0 and tokens[j].upper() == 'NOT':
            j -= 1
        if j < 0 or tokens[j].upper() != 'IS':
            return None
    elif up not in _OPERATORS:
        return None
    j -= 1
    if j >= 0 and tokens[j].upper() == 'NOT':
        j -= 1
    if j < 0:
        return None
    return _column_ending_at(tokens, j)


def _split_group(tokens, open_idx, stop=None):
    """(elements, end): placeholder indices per comma-separated element of the group opening at open_idx.

    With *stop*, the group starts right at open_idx (no parenthesis) and ends
    before the first top-level token in *stop*.
    """
    elements = [[]]
    depth = 0
    k = open_idx if stop else open_idx + 1
    while k < len(tokens):
        t = tokens[k]
        if t == '(':
            depth += 1
        elif t == ')':
            if depth == 0:
                return elements, k
            depth -= 1
        elif depth == 0 and t == ',':
            elements.append([])
        elif depth == 0 and stop and t.upper() in stop:
            return elements, k
        elif t == '%s':
            elements[-1].append(k)
        k += 1
    return elements, k


def _insert_columns(tokens):
    """{placeholder token index: column} for the inserted values of an INSERT, or {}."""
    if not tokens or tokens[0].upper() not in ('INSERT', 'REPLACE'):
        return {}
    try:
        open_idx = tokens.index('(')
    except ValueError:
        return {}
    close = tokens.index(')', open_idx) if ')' in tokens[open_idx:] else len(tokens)
    names = []
    element = []
    for t in tokens[open_idx + 1:close] + [',']:
        if t == ',':
            idents = [x for x in element if _is_identifier(x)]
            names.append(_name(idents[-1]) if idents else None)
            element = []
        elif t != '.':
            element.append(t)
    out = {}

    def assign(elements):
        for pos, phs in enumerate(elements):
            if pos < len(names):
                for ph in phs:
                    out[ph] = names[pos]

    k = close + 1
    upper = [t.upper() for t in tokens]
    if k < len(tokens) and upper[k] == 'VALUES':
        k += 1
        while k < len(tokens) and tokens[k] == '(':
            elements, end = _split_group(tokens, k)
            assign(elements)
            k = end + 1
            if k < len(tokens) and tokens[k] == ',':
                k += 1
    elif upper[k:k + 4] == ['SELECT', '*', 'FROM', 'UNNEST'] and k + 4 < len(tokens) and tokens[k + 4] == '(':
        elements, _ = _split_group(tokens, k + 4)
        assign(elements)
    else:
        while k < len(tokens) and upper[k] == 'SELECT':
            elements, end = _split_group(tokens, k + 1, stop={'FROM', 'UNION'})
            assign(elements)
            k = end
            while k < len(tokens) and upper[k] not in ('UNION', 'SELECT'):
                k += 1
            if upper[k:k + 2] == ['UNION', 'ALL']:
                k += 2
            elif k < len(tokens) and upper[k] == 'UNION':
                k += 1
    return out


def placeholder_columns(sql):
    """The column each %s placeholder in *sql* binds to, in order; None where it cannot be read."""
    tokens = _TOKEN.findall(sql)
    inserted = _insert_columns(tokens)
    return [inserted[i] if i in inserted else _column_before(tokens, i)
            for i, t in enumerate(tokens) if t == '%s']


def _encode(value):
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int) or (isinstance(value, float) and math.isfinite(value)):
        return value
    return force_str(value)


def capture_params(sql, params):
    """JSON list for SQLQuery.params: one value per parameter of *sql*, sensitive ones masked.

    None, booleans and numbers keep their JSON type so the display can tell
    them from strings; everything else is stored as text.
    """
    values = [_encode(p) for p in params]
    pattern = sensitive_key_pattern()
    # A column can only match if its name appears somewhere in the SQL, so most queries skip parsing.
    if values and pattern and pattern.search(sql):
        for index, column in enumerate(placeholder_columns(sql)):
            if index < len(values) and column and values[index] is not None and pattern.search(column):
                values[index] = MASK
    return json.dumps(values, ensure_ascii=False)


def _literal(value):
    if value is None:
        return 'NULL'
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

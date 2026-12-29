import linecache
import logging
import os
import sys
import traceback
from functools import lru_cache

from django.core.exceptions import EmptyResultSet
from django.db import transaction
from django.utils import timezone
from django.utils.encoding import force_str

from silk.collector import DataCollector
from silk.config import SilkyConfig
from silk.utils.bounded_cache import BoundedCache
from silk.utils.framework_frames import finder_for, framework_entry
from silk.utils.sql_params import capture_params

Logger = logging.getLogger('silk.sql')

_TEMPLATE_BASE = os.path.join('django', 'template', 'base.py')
_TAG = {'VAR': '{{ %s }}', 'BLOCK': '{%% %s %%}'}


# Both hold on to code objects, never to frames, so no local variable outlives its call. The code objects
# are kept because the keys use their id(): hashing a code object hashes all its bytecode.
_FRAME_ENTRIES = BoundedCache(2_000_000)
_STACKS = BoundedCache(8_000_000)
_FRAME_OVERHEAD = 150


@lru_cache(maxsize=2048)
def _template_entry(name, lineno, tag, contents):
    source = _TAG.get(tag, '%s') % contents
    return '  File "%s", line %d, in template\n    %s\n' % (name, lineno, ' '.join(source.split()))


def _template_frame(frame):
    """A traceback entry for the template line a Node.render_annotated frame is rendering, or ''.

    Django's template engine is library code, so without this a query run by
    {{ obj.customer.name }} is blamed on the view's render() call. Every parsed
    node carries its origin (the template file) and token (with its line).
    """
    code = frame.f_code
    if code.co_name != 'render_annotated' or not code.co_filename.endswith(_TEMPLATE_BASE):
        return ''
    node = frame.f_locals.get('self')
    origin, token = getattr(node, 'origin', None), getattr(node, 'token', None)
    name, lineno = getattr(origin, 'name', ''), getattr(token, 'lineno', None)
    if not name or name.startswith('<') or not lineno:
        return ''
    return _template_entry(name, lineno, token.token_type.name, token.contents)


def _jinja2_frame(frame):
    """A traceback entry with the template line for a frame of a compiled Jinja2 template, or ''.

    Jinja2 runs templates as generated Python whose frames carry the template's
    file name but the generated code's line number, so the line and source
    shown would be wrong without mapping them back.
    """
    template = frame.f_globals.get('__jinja_template__')
    filename = getattr(template, 'filename', None)
    if not filename:
        return ''
    lineno = template.get_corresponding_lineno(frame.f_lineno)
    return '  File "%s", line %d, in template\n    %s\n' % (filename, lineno, linecache.getline(filename, lineno).strip())


def _safe(entry_for, frame):
    """entry_for(frame), or '' if it fails: reading template state must never break the query being recorded."""
    try:
        return entry_for(frame)
    except Exception:
        return ''


def _is_live_frame(frame):
    """Whether the frame's entry depends on what it is working on, not only on its code and position."""
    code = frame.f_code
    return '__jinja_template__' in frame.f_globals or finder_for(code) is not None or (
        code.co_name == 'render_annotated' and code.co_filename.endswith(_TEMPLATE_BASE))


def _live_state(frame):
    """(the entry that replaces the frame's own, the entry that goes before it); either can be ''."""
    jinja2 = _safe(_jinja2_frame, frame)
    return (jinja2, '') if jinja2 else ('', _safe(_template_frame, frame) or _safe(framework_entry, frame))


def _frame_entry(frame):
    """The frame formatted like traceback.format_stack() does."""
    code = frame.f_code
    key = (id(code), frame.f_lasti)
    cached = _FRAME_ENTRIES.get(key)
    if cached is None:
        entry = ''.join(traceback.StackSummary.extract([(frame, frame.f_lineno)]).format())
        cached = _FRAME_ENTRIES.put(key, (entry, code), len(entry) + _FRAME_OVERHEAD)
    return cached[0]


class _Stack:
    """A formatted stack. live_frames: positions whose entry depends on live state, in which case text is None."""
    __slots__ = ('text', 'live_frames', 'keep')

    def __init__(self, text, live_frames, keep):
        self.text = text
        self.live_frames = live_frames
        self.keep = keep


def _capture_stack(frame, collector=None):
    """The _Stack from *frame* outwards.

    With *collector*, the part outside Silk's middleware is read once per
    request: those calls cannot move on while the request is being handled.
    """
    stop = collector and collector.middleware_code
    innermost, key = frame, []
    add = key.append
    while frame is not None:
        code = frame.f_code
        add(id(code))
        add(frame.f_lasti)
        if code is stop:
            break
        frame = frame.f_back
    if frame is None:
        outer = None
    else:
        outer = collector.outer_stack
        if outer is None:
            outer = collector.outer_stack = _capture_stack(frame.f_back)
        add(id(outer))
    key = tuple(key)
    stack = _STACKS.get(key)
    if stack is None or stack.live_frames:
        stack = _format_stack(innermost, frame, outer, key, stack)
    return stack


def _format_stack(innermost, last, outer, key, known):
    frames, frame = [], innermost
    while frame is not None:
        frames.append(frame)
        if frame is last:
            break
        frame = frame.f_back
    if known is None:
        live_frames = tuple(i for i, f in enumerate(frames) if _is_live_frame(f))
    else:
        live_frames = known.live_frames
    keep = ([f.f_code for f in frames], outer)
    if live_frames:
        if known is None:
            _STACKS.put(key, _Stack(None, live_frames, keep), len(frames) * _FRAME_OVERHEAD)
        states = {i: _live_state(frames[i]) for i in live_frames}
        key = (key, tuple(states.values()))
        known = _STACKS.get(key)
        if known is not None:
            return known
    else:
        states = {}
    out = []
    for i, frame in enumerate(frames):
        instead, before = states.get(i, ('', ''))
        out.append(instead or before + _frame_entry(frame))
    if outer is not None:
        out.append(outer.text)
    text = ''.join(out)
    return _STACKS.put(key, _Stack(text, (), keep), len(text) + len(frames) * _FRAME_OVERHEAD)


def _stack(collector=None):
    """The caller's stack formatted like traceback.format_stack(), innermost call first, with template and serializer lines."""
    return _capture_stack(sys._getframe(1), collector).text


def _is_ignored(q, params, ignored):
    """Whether the SQL with its values filled in contains one of the SILKY_IGNORE_QUERIES strings."""
    sql_query = q % tuple(force_str(param) for param in params)
    return any(ignore_str in sql_query for ignore_str in ignored)


def _unpack_explanation(result):
    for row in result:
        if not isinstance(row, str):
            yield ' '.join(str(c) for c in row)
        else:
            yield row


def _is_select(q):
    return q.lstrip(' (')[:6].upper() == 'SELECT'


def _explain_query(connection, q, params):
    if connection.features.supports_explaining_query_execution:
        if SilkyConfig().SILKY_ANALYZE_QUERIES:
            # Work around some DB engines not supporting analyze option
            try:
                prefix = connection.ops.explain_query_prefix(
                    analyze=True, **(SilkyConfig().SILKY_EXPLAIN_FLAGS or {})
                )
            except ValueError as error:
                error_str = str(error)
                if error_str.startswith("Unknown options:"):
                    Logger.warning(
                        "Database does not support analyzing queries with provided params. %s."
                        "SILKY_ANALYZE_QUERIES option will be ignored",
                        error_str
                    )
                    prefix = connection.ops.explain_query_prefix()
                else:
                    raise error
        else:
            prefix = connection.ops.explain_query_prefix()

        # currently we cannot use explain() method
        # for queries other than `select`
        if q.upper().startswith(prefix.upper()):
            # to avoid "EXPLAIN EXPLAIN", do not add prefix
            prefixed_query = q
        else:
            prefixed_query = f"{prefix} {q}"
        with connection.cursor() as cur:
            cur.execute(prefixed_query, params)
            result = _unpack_explanation(cur.fetchall())
            return '\n'.join(result)
    return None


def _safe_explain_query(connection, q, params):
    """EXPLAIN output for a SELECT that already ran, or None. Never raises.

    EXPLAIN ANALYZE executes the statement again, so writes are never
    explained. In a transaction the EXPLAIN runs in a savepoint: on PostgreSQL
    a failed statement aborts the whole transaction, which would make the
    host's next query fail.
    """
    if not SilkyConfig().SILKY_EXPLAIN_QUERIES or not _is_select(q):
        return None
    try:
        if connection.needs_rollback:
            return None
        if connection.features.uses_savepoints and not connection.get_autocommit():
            with transaction.atomic(using=connection.alias):
                return _explain_query(connection, q, params)
        return _explain_query(connection, q, params)
    except Exception:
        Logger.debug('Could not explain query %s', q, exc_info=True)
        return None


def _run_compiled(compiler, compiled, args, kwargs):
    """Run Django's execute_sql with the SQL already compiled, instead of compiling it a second time.

    Compiling is not only slow: for some UPDATEs it runs a SELECT.
    """
    def as_sql(*a, **kw):
        return type(compiler).as_sql(compiler, *a, **kw) if a or kw else compiled

    compiler.as_sql = as_sql
    try:
        return compiler._execute_sql(*args, **kwargs)
    finally:
        compiler.__dict__.pop('as_sql', None)


def execute_sql(self, *args, **kwargs):
    """wrapper around real execute_sql in order to extract information"""
    collector = DataCollector()
    request = collector.request
    if request is None:
        return self._execute_sql(*args, **kwargs)

    try:
        compiled = q, params = self.as_sql()
        if not q:
            raise EmptyResultSet
    except EmptyResultSet:
        try:
            result_type = args[0]
        except IndexError:
            result_type = kwargs.get('result_type', 'multi')
        if result_type == 'multi':
            return iter([])
        else:
            return
    config = SilkyConfig()
    try:
        if not request or config.SILKY_IGNORE_QUERIES and _is_ignored(q, params, config.SILKY_IGNORE_QUERIES):
            return _run_compiled(self, compiled, args, kwargs)
        stored_params, masked = capture_params(q, params)
        tb = _stack(collector)
    except Exception:
        # A value without a text form, such as non-UTF-8 bytes, must reach the database as if Silk were absent.
        # Not logged: this runs for every query.
        return _run_compiled(self, compiled, args, kwargs)
    store_params = config.SILKY_STORE_SQL_PARAMS
    query_dict = {
        'query': q,
        'params': stored_params if store_params else None,
        'start_time': timezone.now(),
        'traceback': tb
    }
    succeeded = False
    try:
        result = _run_compiled(self, compiled, args, kwargs)
        succeeded = True
        return result
    finally:
        query_dict['end_time'] = timezone.now()
        request = collector.request
        if request:
            query_dict['request'] = request
        if getattr(self.query.model, '__module__', '') != 'silk.models':
            # A plan can quote the values it ran with, so it is skipped when values must not be kept.
            # Repeats of a query get the same plan, so only the first of each shape costs a round trip.
            if succeeded and store_params and not masked and collector.first_of_shape((self.connection.alias, q)):
                query_dict['analysis'] = _safe_explain_query(self.connection, q, params)
            collector.register_query(query_dict)
        else:
            collector.register_silk_query(query_dict)

"""Traceback entries for what a framework is doing on the app's behalf.

A serializer, a schema or a generic view runs the app's queries from library
code, so no line of the app is on the stack and the query would be blamed on
the server's entry point. The library frame knows which class and field it is
working on; that is turned into an entry for the line that declares it.
"""
import inspect
import linecache
import os
import re
import sys

from silk.utils.bounded_cache import BoundedCache
from silk.utils.insights import is_app_file

MAX_CODE = 300

# Keyed by name, not by class: some projects build serializer classes per request, and those must not pile up.
_ENTRIES = BoundedCache(1_000_000)


def _entry(path, line, label, code):
    return '  File "%s", line %d, in %s\n    %s\n' % (path, line, label, ' '.join(code.split())[:MAX_CODE])


def _statement(lines, start):
    """The source from lines[start] until its brackets close."""
    text = ''
    for line in lines[start:start + 20]:
        text += line
        if text.count('(') + text.count('[') <= text.count(')') + text.count(']'):
            break
    return re.sub(r',?\s*\n\s*(?=[)\]])|(?<=[(\[])\s*\n\s*', '', text)


def _app_sources(cls):
    """(file, first line number, lines) of each class body in the MRO that is app code."""
    for owner in cls.__mro__:
        path = getattr(sys.modules.get(owner.__module__), '__file__', None)
        if path and is_app_file(path):
            try:
                lines, first = inspect.getsourcelines(owner)
            except (OSError, TypeError):   # made with type(): its bases can still have source
                continue
            yield path, first, lines


def _declaration(cls, field):
    """(file, line, source) of where the field is declared, else of the class, or None for library classes."""
    sources = list(_app_sources(cls))
    if field:
        pattern = re.compile(r'\s+%s\s*[:=]' % re.escape(field))
        for path, first, lines in sources:
            for i, line in enumerate(lines):
                if pattern.match(line):
                    return path, first + i, _statement(lines, i)
    for path, first, lines in sources:
        for i, line in enumerate(lines):
            if re.match(r'\s*class\s', line):
                return path, first + i, line
    return None


def _class_entry(cls, member, field=None):
    key = (cls.__module__, cls.__qualname__, member, bool(field))
    entry = _ENTRIES.get(key)
    if entry is None:
        try:
            found = _declaration(cls, field)
        except Exception:   # remembered like any other answer, so a file that cannot be parsed is read once
            found = None
        entry = _entry(found[0], found[1], '%s.%s' % (cls.__name__, member), found[2]) if found else ''
        _ENTRIES.put(key, entry, len(entry) + 300)
    return entry


def _drf_field(frame):
    values = frame.f_locals
    field = values.get('field')
    if field is None:
        return ''
    return _class_entry(type(values['self']), field.field_name, field.field_name)


def _ninja_field(frame):
    values = frame.f_locals
    key = values['key']
    return _class_entry(values['self']._schema_cls, key, key)


def _view_entry(view):
    return _class_entry(type(view), getattr(view, 'action', None) or view.request.method.lower())


def _class_view(frame):
    return _view_entry(frame.f_locals['self'])


def _drf_rendering(frame):
    return _view_entry(frame.f_locals['self'].renderer_context['view'])


def _ninja_view(frame):
    func = inspect.unwrap(frame.f_locals['self'].view_func)
    code = func.__code__
    if not is_app_file(code.co_filename):
        return ''
    line = linecache.getline(code.co_filename, code.co_firstlineno)
    return _entry(code.co_filename, code.co_firstlineno, func.__name__, line)


# {function name: ((end of its file's path, what makes its entry), ...)}
_FINDERS = {
    'to_representation': ((os.path.join('rest_framework', 'serializers.py'), _drf_field),),
    '__getattr__': ((os.path.join('ninja', 'schema.py'), _ninja_field),),
    'dispatch': (
        (os.path.join('rest_framework', 'views.py'), _class_view),
        (os.path.join('django', 'views', 'generic', 'base.py'), _class_view),
    ),
    'rendered_content': ((os.path.join('rest_framework', 'response.py'), _drf_rendering),),
    'run': ((os.path.join('ninja', 'operation.py'), _ninja_view),),
}


def finder_for(code):
    """The function that makes an entry for a frame running this code object, or None."""
    for path, finder in _FINDERS.get(code.co_name, ()):
        if code.co_filename.endswith(path):
            return finder
    return None


def framework_entry(frame):
    """A traceback entry for the app line a framework frame is working for, or ''."""
    finder = finder_for(frame.f_code)
    return finder(frame) if finder else ''

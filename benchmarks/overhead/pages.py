"""Requests each page on its own, in one thread, and prints per page: wait in ms, CPU in ms, KB stored by Silk.

The wait ends when the last byte of the response is out. The CPU time covers
everything the process does for the request, also after the response.
"""

import json
import logging
import statistics
import time
import urllib.request

import tools

WARM_UP = 6
PAGES = {
    'ping': ('/ping/', 100),
    'orders': ('/orders/', 60),
    'varied': ('/varied/{}/', 40),
    'slow': ('/slow/', 25),
    'body': ('/body/', 25),
}

flush = tools.start()
logging.disable(logging.CRITICAL)

from django.core.handlers.wsgi import WSGIHandler  # noqa: E402
from django.db import connection  # noqa: E402
from django.test import RequestFactory  # noqa: E402

tools.seed()
handler, factory = WSGIHandler(), RequestFactory()


def request(url):
    environ, statuses = factory.get(url).environ, []
    start = time.perf_counter()
    response = handler(environ, lambda status, *args: statuses.append(status))
    b''.join(response)
    wait = time.perf_counter() - start
    if hasattr(response, 'close'):  # what the server calls once the response is sent
        response.close()
    assert statuses[0].startswith('200'), (url, statuses)
    return wait * 1000


def silk_size():
    with connection.cursor() as cursor:
        cursor.execute('VACUUM FULL')
        cursor.execute(
            "SELECT COALESCE(SUM(pg_total_relation_size(oid)), 0) FROM pg_class"
            " WHERE relkind = 'r' AND relname LIKE 'silk%'"
        )
        return int(cursor.fetchone()[0])


def bytes_sent():
    return int(urllib.request.urlopen(tools.collector + '/stats').read())


def measure(url, count):
    for i in range(WARM_UP):
        request(url.format(i))
    flush()
    size = silk_size() if tools.is_silk else 0
    cpu = time.process_time()
    waits = [request(url.format(i % 30)) for i in range(count)]
    flush()
    cpu = (time.process_time() - cpu) * 1000 / count
    stored = (silk_size() - size) / 1024 / count if tools.is_silk else 0
    return statistics.median(waits), cpu, stored


def check_recorded():
    """A tool that records nothing would look fast."""
    if tools.is_silk:
        from silk.models import Request
        request('/slow/')
        assert Request.objects.order_by('-start_time').first().num_sql_queries == 241
    elif tools.tool == 'debug-toolbar':
        from debug_toolbar.store import get_store
        request('/slow/')
        latest = list(get_store().request_ids())[-1]
        assert len(get_store().panel(latest, 'SQLPanel')['queries']) == 241
    elif tools.tool != 'none':
        assert bytes_sent() > 0, f'{tools.tool} sent nothing'


results = {name: measure(*page) for name, page in PAGES.items()}
check_recorded()
print(json.dumps(results))

"""Starts one tool the way its own docs say, with every request recorded.

Run as a script, it creates the tables and the demo data.
"""

import json
import os
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SILK_SOURCES = {
    'django-silk': HERE / '.data' / 'django-silk',
    'silky-previous': HERE / '.data' / 'silky-previous',
    'silky': HERE.parent.parent,
}
NAMES = [
    'none', 'opentelemetry', 'datadog', 'newrelic', 'elastic', 'sentry', 'debug-toolbar', *SILK_SOURCES,
]

AGENTS = ['datadog', 'newrelic', 'elastic', 'sentry']   # published as one range, see README.md
LABELS = {                                              # on the website, in this order
    'none': 'No tool', 'silky': 'django-silky 1.10.0', 'opentelemetry': 'OpenTelemetry', 'agents': 'Four commercial agents',
    'debug-toolbar': 'django-debug-toolbar 9.0', 'silky-previous': 'django-silky 1.8.2', 'django-silk': 'django-silk 5.6',
}

APPS = ['django.contrib.contenttypes', 'django.contrib.auth', 'django.contrib.sessions', 'shop']
MIDDLEWARE = [
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
]

tool = os.environ.get('BENCH_TOOL', 'none')
collector = os.environ.get('BENCH_COLLECTOR', '')
is_silk = tool in SILK_SOURCES


def _settings():
    if tool == 'debug-toolbar':
        return {
            'INSTALLED_APPS': [*APPS, 'django.contrib.staticfiles', 'debug_toolbar'],
            'MIDDLEWARE': ['debug_toolbar.middleware.DebugToolbarMiddleware', *MIDDLEWARE],
            'DEBUG_TOOLBAR_CONFIG': {'SHOW_TOOLBAR_CALLBACK': 'config.urls.always', 'IS_RUNNING_TESTS': False},
        }
    if tool == 'elastic':
        return {
            'INSTALLED_APPS': [*APPS, 'elasticapm.contrib.django'],
            'MIDDLEWARE': ['elasticapm.contrib.django.middleware.TracingMiddleware', *MIDDLEWARE],
            'ELASTIC_APM': {
                'SERVICE_NAME': 'benchmark',
                'SERVER_URL': collector,
                'CENTRAL_CONFIG': False,
                'CLOUD_PROVIDER': 'none',
            },
        }
    return {}


def configure():
    if is_silk:
        sys.path.insert(0, str(SILK_SOURCES[tool]))
    sys.path.insert(0, str(HERE / 'app'))
    os.environ['BENCH_SILK'] = '1' if is_silk else '0'
    os.environ['BENCH_SETTINGS'] = json.dumps(_settings())
    os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
    if is_silk:
        import silk
        assert Path(silk.__file__).is_relative_to(SILK_SOURCES[tool]), silk.__file__


def _sentry():
    import sentry_sdk
    sentry_sdk.init(dsn=collector.replace('://', '://key@') + '/1', traces_sample_rate=1.0)
    return sentry_sdk.flush


def _opentelemetry():
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http import Compression
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.django import DjangoInstrumentor
    from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    exporter = OTLPSpanExporter(collector + '/v1/traces', compression=Compression.Gzip)
    provider = TracerProvider()
    # The default queue of 2048 spans overflows here and would drop most of them.
    provider.add_span_processor(BatchSpanProcessor(exporter, max_queue_size=200_000))
    trace.set_tracer_provider(provider)
    DjangoInstrumentor().instrument()
    PsycopgInstrumentor().instrument(skip_dep_check=True)
    return provider.force_flush


def _datadog():
    os.environ |= {
        'DD_SERVICE': 'benchmark',
        'DD_TRACE_AGENT_URL': collector,
        'DD_INSTRUMENTATION_TELEMETRY_ENABLED': 'false',
        'DD_REMOTE_CONFIGURATION_ENABLED': 'false',
    }
    import ddtrace.auto  # noqa: F401
    from ddtrace.trace import tracer
    return tracer.flush


def _newrelic():
    os.environ |= {
        'NEW_RELIC_APP_NAME': 'benchmark',
        'NEW_RELIC_DEVELOPER_MODE': 'true',
        'NEW_RELIC_LICENSE_KEY': '0' * 40,
        'NEW_RELIC_LOG': os.devnull,
    }
    import newrelic.agent
    from newrelic.common import agent_http
    from newrelic.core.agent import agent_instance

    offline_send = agent_http.DeveloperModeClient.send_request

    # Its offline mode encodes the data and drops it. Send it to the collector,
    # so that it pays for the upload like the others.
    def send_request(self, *args, **kwargs):
        payload = kwargs.get('payload') or next((a for a in args if isinstance(a, bytes)), b'')
        urllib.request.urlopen(collector + '/newrelic', data=payload or b'-').read()
        return offline_send(self, *args, **kwargs)

    agent_http.DeveloperModeClient.send_request = send_request
    newrelic.agent.initialize()
    for cloud in ('aws', 'azure', 'gcp', 'pcf'):  # it would ask the network which cloud this is
        setattr(newrelic.agent.global_settings().utilization, f'detect_{cloud}', False)
    newrelic.agent.register_application(timeout=10)
    return lambda: agent_instance().application('benchmark').harvest()


def _elastic_flush():
    import time

    from elasticapm import get_client

    transport = get_client()._transport
    time.sleep(.05)  # the last event reaches its queue from another thread
    transport.flush()


def start():
    """Start the tool and Django, and return a function that sends what the tool still holds."""
    configure()
    starters = {
        'sentry': _sentry, 'opentelemetry': _opentelemetry, 'datadog': _datadog, 'newrelic': _newrelic,
    }
    flush = starters[tool]() if tool in starters else lambda: None
    import django
    django.setup()
    return _elastic_flush if tool == 'elastic' else flush


def seed():
    """40 customers with 4 orders of 3 items each."""
    from django.core.management import call_command
    from django.db import connection

    call_command('migrate', run_syncdb=True, verbosity=0)
    from shop.models import Customer, Order, OrderItem
    for i in range(40):
        customer = Customer.objects.create(name=f'Customer {i}')
        for _ in range(4):
            order = Order.objects.create(customer=customer)
            OrderItem.objects.bulk_create(
                OrderItem(order=order, product='p', quantity=2, unit_price=5) for _ in range(3)
            )
    with connection.cursor() as cursor:
        cursor.execute('ANALYZE')


if __name__ == '__main__':
    configure()
    import django
    django.setup()
    seed()

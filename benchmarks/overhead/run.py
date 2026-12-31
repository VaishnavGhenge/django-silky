"""Compares what profiling and monitoring tools cost a Django app. See README.md in this folder.

    python run.py                             every tool, 3 rounds
    python run.py --rounds 1 --tools none,silky,django-silk
"""

import argparse
import concurrent.futures
import contextlib
import http.client
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import date
from pathlib import Path

import psycopg
import tools

DATA = tools.HERE / '.data'
PG_CONTAINER, PG_PORT = 'silky_overhead_pg', 55439
COLLECTOR_PORT, APP_PORT = 18126, 18127
RELEASES = {'django-silk': 'django-silk==5.6.0', 'silky-previous': 'django-silky==1.8.2'}

CLIENTS, REQUESTS, WARM_UP = 8, 800, 80
MIX = ['/orders/', '/varied/3/', '/ping/', '/orders/', '/varied/7/', '/slow/', '/ping/', '/body/']


def install_releases(names):
    for name in names:
        if name in RELEASES and not tools.SILK_SOURCES[name].exists():
            subprocess.run([
                sys.executable, '-m', 'pip', 'install', '--quiet', '--no-deps',
                '--target', tools.SILK_SOURCES[name], RELEASES[name],
            ], check=True)


def connect():
    return psycopg.connect(host='127.0.0.1', port=PG_PORT, user='postgres', autocommit=True)


def wait_for(attempt, errors):
    for _ in range(120):
        try:
            return attempt()
        except errors:
            time.sleep(.25)
    return attempt()


@contextlib.contextmanager
def postgres():
    subprocess.run([
        'docker', 'run', '--detach', '--rm', '--name', PG_CONTAINER, '--publish', f'127.0.0.1:{PG_PORT}:5432',
        '--env', 'POSTGRES_HOST_AUTH_METHOD=trust', 'postgres:17-alpine',
    ], check=True, stdout=subprocess.DEVNULL)
    try:
        wait_for(lambda: connect().close(), psycopg.OperationalError)
        yield
    finally:
        subprocess.run(['docker', 'stop', PG_CONTAINER], stdout=subprocess.DEVNULL)


@contextlib.contextmanager
def running(command, **kwargs):
    process = subprocess.Popen(command, **kwargs)
    try:
        yield process
    finally:
        process.terminate()
        process.wait()


@contextlib.contextmanager
def fresh_environment(tool):
    """An empty database and a collector, and the environment variables that point to them."""
    database = 'bench_' + tool.replace('-', '_')
    with connect() as connection:
        connection.execute(f'DROP DATABASE IF EXISTS {database} WITH (FORCE)')
        connection.execute(f'CREATE DATABASE {database}')
    url = f'http://127.0.0.1:{COLLECTOR_PORT}'
    with running([sys.executable, tools.HERE / 'collector.py', str(COLLECTOR_PORT)]):
        wait_for(lambda: urllib.request.urlopen(url + '/stats').read(), OSError)
        yield {
            **os.environ,
            'BENCH_TOOL': tool,
            'BENCH_COLLECTOR': url,
            'BENCH_DB': database,
            'BENCH_PG_PORT': str(PG_PORT),
            'OBJC_DISABLE_INITIALIZE_FORK_SAFETY': 'YES',  # macOS kills forked gunicorn workers without it
        }


def get(url):
    start = time.perf_counter()
    connection = http.client.HTTPConnection('127.0.0.1', APP_PORT, timeout=30)
    connection.request('GET', url)
    response = connection.getresponse()
    response.read()
    connection.close()
    assert response.status == 200, (url, response.status)
    return (time.perf_counter() - start) * 1000


def under_load(tool):
    with fresh_environment(tool) as env, tempfile.TemporaryFile() as log:
        subprocess.run([sys.executable, tools.HERE / 'tools.py'], env=env, check=True)
        command = [
            sys.executable, '-m', 'gunicorn', 'wsgi:application', '--workers', '2', '--threads', '4',
            '--bind', f'127.0.0.1:{APP_PORT}', '--log-level', 'error',
        ]
        with running(command, env=env, cwd=tools.HERE, stdout=log, stderr=log):
            wait_for(lambda: get('/ping/'), OSError)
            with concurrent.futures.ThreadPoolExecutor(CLIENTS) as pool:
                list(pool.map(get, (MIX[i % len(MIX)] for i in range(WARM_UP))))
                start = time.perf_counter()
                times = sorted(pool.map(get, (MIX[i % len(MIX)] for i in range(REQUESTS))))
                took = time.perf_counter() - start
            time.sleep(1)  # lets Silk save the last requests
        if tool in tools.SILK_SOURCES:
            with psycopg.connect(host='127.0.0.1', port=PG_PORT, user='postgres', dbname=env['BENCH_DB']) as connection:
                recorded = connection.execute('SELECT COUNT(*) FROM silk_request').fetchone()[0]
            assert recorded >= WARM_UP + REQUESTS, f'{tool} recorded {recorded} requests'
    return {'rps': REQUESTS / took, 'median': statistics.median(times), 'p95': times[int(REQUESTS * .95)]}


def page_by_page(tool):
    # macOS slows down a process that often waits for the database, by up to 7
    # times and at random. A busy process next to it keeps the fast cores awake.
    busy = [sys.executable, '-c', 'while True: pass']
    with fresh_environment(tool) as env, running(busy):
        result = subprocess.run(
            [sys.executable, tools.HERE / 'pages.py'], env=env, check=True, stdout=subprocess.PIPE, text=True,
        )
    return json.loads(result.stdout.splitlines()[-1])


def report(results):
    def median(tool, *keys):
        values = []
        for value in results[tool]:
            for key in keys:
                value = value[key]
            values.append(value)
        return statistics.median(values)

    print('\n| Tool | Requests/s | Lowest to highest round | Median | p95 |\n|---|---:|---:|---:|---:|')
    for tool in results:
        rps = [run['load']['rps'] for run in results[tool]]
        print(
            f"| {tool} | {statistics.median(rps):.0f} | {min(rps):.0f} to {max(rps):.0f}"
            f" | {median(tool, 'load', 'median'):.0f} ms | {median(tool, 'load', 'p95'):.0f} ms |"
        )
    if 'none' not in results:
        return
    pages = list(results['none'][0]['pages'])
    for index, title in enumerate(['Extra wait, ms', 'Extra CPU, ms', 'Stored by Silk, KB']):
        print(f"\n| {title} | {' | '.join(pages)} |\n|---|{'---:|' * len(pages)}")
        for tool in results:
            if tool == 'none' or (index == 2 and tool not in tools.SILK_SOURCES):
                continue
            extra = [median(tool, 'pages', p, index) - median('none', 'pages', p, index) for p in pages]
            print(f"| {tool} | {' | '.join(f'{value:.2f}' for value in extra)} |")


def summary(results):
    """results.json, which the website charts: medians over the rounds, with the commercial agents as one range."""
    def median(tool, *keys):
        values = []
        for value in results[tool]:
            for key in keys:
                value = value[key]
            values.append(value)
        return statistics.median(values)

    pages = list(results['none'][0]['pages'])
    rows = {}
    for tool in results:
        rounds = [run['load']['rps'] for run in results[tool]]
        row = {'rps': median(tool, 'load', 'rps'), 'rps_low': min(rounds), 'rps_high': max(rounds),
               'median': median(tool, 'load', 'median'), 'p95': median(tool, 'load', 'p95')}
        if tool != 'none':
            for index, metric in enumerate(['wait', 'cpu', 'stored']):
                if metric != 'stored' or tool in tools.SILK_SOURCES:
                    row |= {f'{metric}.{p}': median(tool, 'pages', p, index) - median('none', 'pages', p, index) for p in pages}
        rows[tool] = {key: [round(value, 2)] * 2 for key, value in row.items()}
    agents = [rows.pop(tool) for tool in tools.AGENTS if tool in rows]
    if agents:
        rows['agents'] = {key: [min(a[key][0] for a in agents), max(a[key][1] for a in agents)] for key in agents[0]}
    lines = ',\n'.join(f'  {json.dumps(tool)}: {json.dumps(rows[tool])}' for tool in tools.LABELS if tool in rows)
    return (f'{{\n "date": "{date.today()}",\n "rounds": {len(results["none"])},\n "names": {json.dumps(tools.LABELS)},\n'
            f' "tools": {{\n{lines}\n }}\n}}\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--rounds', type=int, default=3)
    parser.add_argument('--tools', type=lambda value: value.split(','), default=tools.NAMES)
    options = parser.parse_args()
    if unknown := set(options.tools) - set(tools.NAMES):
        parser.error(f"unknown tools: {', '.join(sorted(unknown))}. Choose from {', '.join(tools.NAMES)}")

    DATA.mkdir(exist_ok=True)
    install_releases(options.tools)
    results = {tool: [] for tool in options.tools}
    order = list(options.tools)
    with postgres():
        for number in range(options.rounds):
            for tool in order:
                print(f'round {number + 1}: {tool}', file=sys.stderr, flush=True)
                results[tool].append({'load': under_load(tool), 'pages': page_by_page(tool)})
                Path(DATA / 'results.json').write_text(json.dumps(results, indent=1))
            order = order[4:] + order[:4]  # so no tool always runs on a warmer or cooler machine
    report(results)
    if 'none' in results:
        (DATA / 'summary.json').write_text(summary(results))


if __name__ == '__main__':
    main()

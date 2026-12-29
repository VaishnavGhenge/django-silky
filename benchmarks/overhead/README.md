# What recording costs your app

Runs the same small Django app with no tool, with django-silk, with django-silky and with the tools people use next to them, and measures how much each one slows it down.

## Run it

You need Docker (for PostgreSQL) and Python 3.12. I ran it on macOS; nothing in it is specific to macOS, but it is untested on Linux. From this folder:

```bash
python3.12 -m venv .data/venv
.data/venv/bin/pip install -r requirements.txt

.data/venv/bin/python run.py                                             # everything, about 10 minutes
.data/venv/bin/python run.py --rounds 1 --tools none,silky,django-silk   # about a minute
```

It prints the tables below and writes every round to `.data/results.json`. `silky` is the code in this checkout, so you can also measure your own changes. `silky-previous` and `django-silk` are installed from PyPI into `.data/`; delete that folder to clean up.

Close what you can while it runs, and compare the rounds before you trust a number. Tools run one after another, never side by side.

The agents need no account. They send their data to `collector.py`, a stand-in on your own machine that accepts everything and throws it away. The one thing that can leave your machine is Elastic's agent asking your DNS server for this computer's own name.

## What it measures

**Under load:** gunicorn with 2 workers of 4 threads, and 8 clients that send 800 requests spread over the pages.

**Page by page:** one request at a time, without a server.

- *Extra wait* is the time until the response is complete, minus the same without a tool.
- *Extra CPU* also counts what the tool does after the response, such as Silk saving the recording or an agent sending its data.
- *Stored* is how much Silk's tables grow per request.

| Page | What it does |
|---|---|
| `ping` | No queries |
| `orders` | 2 queries |
| `varied` | 40 queries that differ in shape, values and stack |
| `slow` | An N+1 with 241 queries |
| `body` | No queries, a JSON response of about 230 KB |

Every tool records every request, set up as its own docs say. The script stops when Silk or the toolbar misses queries, when Silk misses requests, or when an agent sends nothing.

## Results, 2026-12-29

Apple M4 with 16 GB, macOS 27, Python 3.12, Django 6.1, PostgreSQL 17 in Docker. Versions are in `requirements.txt`. Medians of 3 rounds.

The four commercial agents (Datadog, New Relic, Elastic APM and Sentry) are shown as one range, because the terms of some vendors restrict publishing benchmarks of their products. Run the script to see each of them.

### Under load

| Tool | Requests/s | Lowest to highest round | Median | p95 |
|---|---:|---:|---:|---:|
| No tool | 287 | 279 to 294 | 11 ms | 137 ms |
| Commercial agents | 192 to 239 | 192 to 242 | 13 to 17 ms | 167 to 202 ms |
| **django-silky 1.9.0** | **220** | 190 to 224 | 20 ms | 157 ms |
| OpenTelemetry | 219 | 218 to 220 | 14 ms | 183 ms |
| django-debug-toolbar 9.0 | 146 | 101 to 147 | 23 ms | 255 ms |
| django-silky 1.8.2 | 63 | 59 to 71 | 58 ms | 577 ms |
| django-silk 5.6 | 63 | 61 to 63 | 48 ms | 625 ms |

### Extra wait per request, ms

| Tool | ping | orders | varied | slow | body |
|---|---:|---:|---:|---:|---:|
| Commercial agents | 0.04 to 0.22 | 0.30 to 1.35 | 1.5 to 17.5 | 8.1 to 18.8 | 0.02 to 0.23 |
| **django-silky 1.9.0** | 0.05 | 0.55 | 1.4 | 3.2 | 0.04 |
| OpenTelemetry | 0.06 | 0.19 | 1.5 | 8.7 | 0.04 |
| django-debug-toolbar 9.0 | 2.32 | 3.89 | 20.1 | 22.9 | 2.31 |
| django-silky 1.8.2 | 2.04 | 5.88 | 45.7 | 147.4 | 14.89 |
| django-silk 5.6 | 1.70 | 5.44 | 25.1 | 120.3 | 10.53 |

### Extra CPU per request, ms

| Tool | ping | orders | varied | slow | body |
|---|---:|---:|---:|---:|---:|
| Commercial agents | 0.08 to 0.40 | 0.18 to 0.76 | 1.5 to 3.5 | 7.9 to 15.7 | 0.07 to 0.42 |
| **django-silky 1.9.0** | 0.31 | 0.84 | 1.9 | 4.4 | 3.31 |
| OpenTelemetry | 0.10 | 0.24 | 2.4 | 12.3 | 0.09 |
| django-debug-toolbar 9.0 | 2.34 | 2.74 | 6.1 | 19.3 | 2.33 |
| django-silky 1.8.2 | 0.94 | 2.37 | 14.0 | 64.9 | 8.95 |
| django-silk 5.6 | 0.78 | 2.02 | 15.3 | 76.1 | 5.62 |

### Stored per request, KB

| Tool | ping | orders | varied | slow | body |
|---|---:|---:|---:|---:|---:|
| **django-silky 1.9.0** | 0.24 | 2.5 | 1.6 | 2.9 | 5.4 |
| django-silky 1.8.2 | 0.32 | 8.1 | 84.6 | 435.8 | 39.4 |
| django-silk 5.6 | 0.32 | 7.1 | 83.2 | 394.9 | 41.3 |

## What to keep in mind

- **This is one small app on one laptop.** Pages with slow queries or real business logic hide most of the cost of any tool. Compare the tools with each other rather than copying the milliseconds.
- **The tools don't do the same job.** Agents send data to a server that stores and shows it, and that server's cost isn't counted here. Silk stores everything in your own database. The toolbar keeps the last 25 requests in memory.
- **Agents are often set to record only some requests in production,** which makes them lighter than here. Silk can do that too, with `SILKY_INTERCEPT_PERCENT`.
- **Silk does its saving after the response,** in the same worker. The client doesn't wait for it, but the worker is busy for that long. That is part of the requests per second above, not of the extra wait.
- **The repeated queries on `slow` suit Silk 1.9.0,** which handles each distinct query and stack once. `varied` is there to show the harder case.
- **macOS slows down a process that often waits for the database,** at random and by up to 7 times. The page by page part runs a busy process next to every tool to prevent that.

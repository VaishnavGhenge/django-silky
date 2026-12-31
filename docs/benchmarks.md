---
myst:
  html_meta:
    description: What django-silky, django-silk, Django Debug Toolbar, OpenTelemetry and commercial agents cost a Django app, measured page by page and under load.
---

# Benchmarks

Every tool that records requests slows your app down a little. We ran the same small Django app with no tool and with each tool, and recorded every request.

With recording on, django-silky 1.10.0 handled 209 requests a second, against 270 with no tool and 61 with django-silk 5.6. That is about the same as OpenTelemetry and inside the range of four commercial agents.

It isn't the lightest in everything. The median response under load and the CPU time for a large JSON response are both higher than with the agents.

## Under load

8 clients sent 800 requests, spread over five pages, to gunicorn with 2 workers of 4 threads.

```{benchmark} rps
Requests per second, more is better
```

```{benchmark-table} load
```

Silk's median is higher than that of the agents, because it saves each recording in the worker that handled the request. Its p95 is lower, because it adds less to the pages with many queries.

Look at the slowest rounds too. The laptop stalled now and then: one round of Silk came out at 127 and one of an agent at 82. The other numbers here are medians, which leave such a round out.

## Extra wait

How much longer the client waits for a response, one request at a time.

```{benchmark} wait.slow
Extra wait on slow, 241 queries, in ms, less is better
```

This page suits Silk: it repeats the same few queries for every customer, and Silk handles each distinct query and stack once. A page with 40 different queries is the harder case:

```{benchmark} wait.varied
Extra wait on varied, 40 different queries, in ms, less is better
```

All five pages, in ms:

```{benchmark-table} wait
```

| Page | What it does |
|---|---|
| `ping` | No queries |
| `orders` | 2 queries |
| `varied` | 40 queries that differ in shape, values and stack |
| `slow` | An N+1 with 241 queries |
| `body` | No queries, a JSON response of about 230 KB |

## Extra CPU

This also counts what a tool does after the response, such as Silk saving the recording or an agent sending its data.

```{benchmark} cpu.body
Extra CPU on body, a 230 KB JSON response, in ms, less is better
```

Silk loses here to every tool except the older versions, because it masks and stores the body and the agents don't. If you have many large responses, [set a limit](shared-servers.md#what-it-costs).

All five pages, in ms:

```{benchmark-table} cpu
```

## Space in your database

What Silk's tables grow by for each request, in KB. The other tools store nothing in your database.

```{benchmark-table} stored
```

## How we measured

The numbers are from 31 December 2026: an Apple M4 with 16 GB, macOS 27, Python 3.12, Django 6.1 and PostgreSQL 17 in Docker. Each is the median of 3 rounds. Tools ran one after another, never side by side, and each was set up as its own docs say.

The four commercial agents are Datadog, New Relic, Elastic APM and Sentry. They appear as one range because the terms of some vendors restrict publishing benchmarks of their products. They sent their data to a stand-in on the same laptop, not to the vendor.

## What the numbers don't show

- **This is one small app on one laptop.** Slow queries and real business logic hide most of the cost of any tool. Compare the tools with each other rather than copying the milliseconds.
- **The tools don't do the same job.** Agents send data to a server that stores and shows it, and the cost of that server isn't counted. Silk keeps everything in your own database. The toolbar keeps the last 25 requests in memory.
- **Agents often record only some requests in production,** which makes them lighter than here. Silk can do that too, with [`SILKY_INTERCEPT_PERCENT`](shared-servers.md).

## Run it yourself

You need Docker and Python 3.12. The [benchmark folder](https://github.com/VaishnavGhenge/django-silky/tree/main/benchmarks/overhead) has the script and the steps. It takes about 10 minutes, and it shows each agent separately.

---
myst:
  html_meta:
    description: How django-silky differs from django-silk, Django Debug Toolbar and APM tools, and when to use which.
---

# How it compares

## django-silk

django-silky is a fork of django-silk. Both record the same things, and you can [switch and keep your recordings](migrating.md). What this fork adds:

| | django-silk | django-silky |
|---|---|---|
| Repeated queries | You spot them in a list | Flagged as N+1 or duplicate, with the line and a likely fix |
| SQL across requests | Per request | Grouped by shape over all requests |
| Where queries come from | A stack trace per query | Lines of your code ranked by database time |
| Comparing | No | Two requests, or two time ranges |
| Terminal | Clean-up commands | Findings as JSON |
| Extra wait, page with 241 queries | 120 ms (5.6) | 3 ms (1.9.0) |
| Stored for that page | 395 KB | 3 KB |

Use django-silk if you want the original, maintained by Django Commons. Code that reads Silk's tables with raw SQL also [needs a change here](storage.md#read-recordings-from-your-own-code).

## Django Debug Toolbar

[Django Debug Toolbar](https://django-debug-toolbar.readthedocs.io/) adds a panel to the page you are looking at, with its queries, templates, signals and cache calls. It is quick to read, and it shows things Silk doesn't.

Silk saves every request. That helps when the request isn't a page you can look at (an API call, a webhook), when you want to know what is slow across a whole week, or when you compare before and after a change.

They work side by side, and many projects can use both in development.

## APM tools

Tools such as Datadog, New Relic, Elastic APM and Sentry follow requests across services and send alerts. Silk does neither. It runs inside one Django project and stores its data in that project's database, so there is no account and nothing leaves your server.

## Overhead

Measured with a small app that records every request, on one laptop:

| Tool | Requests per second | Extra wait, page with 241 queries |
|---|---:|---:|
| No tool | 287 | |
| Four commercial agents | 192 to 239 | 8 to 19 ms |
| **django-silky 1.9.0** | **220** | **3 ms** |
| OpenTelemetry | 219 | 9 ms |
| django-debug-toolbar 9.0 | 146 | 23 ms |
| django-silk 5.6 | 63 | 120 ms |

The page with 241 queries suits Silk, because its queries repeat. On a page with 40 different queries Silk added 1.4 ms, against 1.5 ms for OpenTelemetry. The [benchmark](https://github.com/VaishnavGhenge/django-silky/tree/main/benchmarks/overhead) has all results, the method, and what it doesn't show.

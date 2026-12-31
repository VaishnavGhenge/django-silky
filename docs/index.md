---
myst:
  html_meta:
    description: Documentation for django-silky, a profiler for Django and Django REST framework that records requests, SQL queries and code profiles, and finds N+1s.
---

# django-silky

django-silky records the requests your Django app handles, with their SQL queries and timing. Its pages at `/silk/` show which requests are slow, which queries repeat, and which line of your code ran them.

Start here:

- [Quickstart](quickstart.md): install it and record your first request.
- [Fix an N+1](fix-n-plus-one.md): follow one slow API endpoint from the recording to a test that keeps it fixed.
- [Coming from django-silk](migrating.md): switch and keep your recordings.

Running it where other people can reach it? Read [Shared and live servers](shared-servers.md) and [Sensitive data](sensitive-data.md) first.

It works with Django REST framework and Django Ninja without extra setup, and with plain Django views and templates. It needs Django 5.2, 6.0 or 6.1, and Python 3.10 to 3.15.

The logo is the Silky fish: a single silk thread that loops into a fish.

```{toctree}
:hidden:
:caption: Get started

quickstart
fix-n-plus-one
Coming from django-silk <migrating>
```

```{toctree}
:hidden:
:caption: Use it

pages
profiling
command-line
```

```{toctree}
:hidden:
:caption: Run it

shared-servers
sensitive-data
storage
settings
troubleshooting
```

```{toctree}
:hidden:
:caption: About

compare-tools
benchmarks
Changelog <changelog>
```

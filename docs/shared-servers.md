---
myst:
  html_meta:
    description: Run django-silky on a staging or live Django server. Who can open it, how to record fewer requests, and what it costs.
---

# Shared and live servers

Silk is made for development, and it can also record on a server that other people use. Go through this list first:

1. [Who can open Silk](#who-can-open-silk), because recordings show other people's requests.
2. [What is masked, and what isn't](sensitive-data.md).
3. [Record fewer requests](#record-fewer-requests), if the server is busy.
4. [How long recordings are kept](storage.md#how-long-recordings-are-kept).

(who-can-open-silk)=
## Who can open Silk

Only logged-in users with `is_staff`. Everyone else gets a 404, the same page as for a URL that doesn't exist, and is never sent to a login page.

To choose who gets in:

```python
def can_open_silk(user):
    return user.is_superuser

SILKY_PERMISSIONS = can_open_silk
```

To remove the check, for example on your own machine:

```python
SILKY_AUTHENTICATION = False
SILKY_AUTHORISATION = False
```

Then anyone who can reach the URL can read every recorded request. Don't do this on a server that others can reach.

The 404 doesn't hide Silk from someone who looks closely. Its files under `/static/silk/` are public if your static files are, and `/silk` without the slash still redirects to `/silk/`. Block both at your proxy if that matters to you.

(record-fewer-requests)=
## Record fewer requests

A share of all requests:

```python
SILKY_INTERCEPT_PERCENT = 10
```

Only the ones you choose. This function replaces the percentage:

```python
def should_record(request):
    return request.path.startswith('/api/')

SILKY_INTERCEPT_FUNC = should_record
```

Only some responses, such as server errors:

```python
SILKY_INTERCEPT_STATUS_CODES = {500, 502, 503}
```

The status is known only at the end, so Silk still collects data for every request. It saves only the ones that match.

Never these paths. They are matched exactly, without a `SCRIPT_NAME` prefix:

```python
SILKY_IGNORE_PATHS = ['/healthz', '/readyz']
```

## What it costs

In our test app, a page with 241 queries took **3 ms longer** with Silk 1.10.0, and one without queries took 0.05 ms longer. Under load, the app went from 270 to 209 requests a second with every request recorded. [All results](benchmarks.md) are on their own page.

A large body costs more: a JSON response of 230 KB took 3.3 ms of CPU, because Silk masks and stores it. Set a limit if you have many of those:

```python
SILKY_MAX_RESPONSE_BODY_SIZE = 100_000  # bytes, larger bodies are not stored
```

These are medians on one laptop with a small app, so yours will differ. The [benchmark](https://github.com/VaishnavGhenge/django-silky/tree/main/benchmarks/overhead) explains how it was measured and what it doesn't show.

Two settings make Silk do more work. Leave them off on a busy server: `SILKY_PYTHON_PROFILER` and `SILKY_ANALYZE_QUERIES`. You can also turn off query plans with `SILKY_EXPLAIN_QUERIES = False`, which saves one extra query for each query shape in a request.

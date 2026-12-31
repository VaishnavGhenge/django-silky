---
myst:
  html_meta:
    description: When django-silky saves a recording, how long it keeps it, and how to read recordings from your own code.
---

# Storage

Silk keeps its recordings in your default database, in tables that start with `silk_`.

## When a recording is saved

After the response is sent. The visitor doesn't wait for it, but the worker is busy for a moment before it takes the next request. If the process is killed in that moment, the recording is lost.

Two kinds of request are saved before the response is returned: those inside an open transaction, which includes every `TestCase`, and streamed responses.

(how-long-recordings-are-kept)=
## How long recordings are kept

By default Silk keeps the newest 10,000 requests. It checks on 10% of requests, so the number can go over the limit for a while.

```python
SILKY_MAX_RECORDED_REQUESTS = 10_000
SILKY_MAX_RECORDED_REQUESTS_CHECK_PERCENT = 10
```

To keep a number of days instead:

```python
SILKY_GARBAGE_COLLECT_MODE = 'time'
SILKY_MAX_RECORDED_TIME = 60 * 24 * 7  # minutes
```

`'both'` applies both limits. The age limit is checked on every recorded request.

An automatic run deletes about 100 requests at a time, so a lower limit takes a while to have effect. To apply it at once:

```bash
python manage.py silk_request_garbage_collect
```

Old requests are only deleted while new ones are recorded. On a quiet site, run that command from cron.

If you see deadlocks from this clean-up, set `SILKY_MAX_RECORDED_REQUESTS_CHECK_PERCENT = 0` and use only the command.

## How much space it takes

Since 1.9.0, all queries of a request are one compressed row, and each different SQL text, stack and plan is stored once. In our test app, a page with 241 queries takes **3 KB**, against 436 KB in 1.8.2.

(read-recordings-from-your-own-code)=
## Read recordings from your own code

```python
from silk.models import Request

request = Request.objects.order_by('-start_time').first()
for query in request.queries.all():
    print(query.time_taken, query.query)
```

Because queries are stored together, some things don't work on them:

- You can't change or delete a single query: `save()`, `update()` and a partial `delete()` raise `NotSupportedError`.
- `annotate()`, `union()` and regex filters raise `NotSupportedError`. Make a list and work on that.
- `SQLQuery.objects.filter(...)` over all requests reads every request in Python, which is slow. Filter by request when you can.
- `Request.objects.filter(queries__time_taken__gt=100)` and raw SQL on `silk_sqlquery` **don't find them**, and don't raise an error.

If your code needs those, store one row per query. It takes more space, and applies to new recordings:

```python
SILKY_COMPACT_QUERIES = False
```

Requests in which a `silk_profile` block ran queries always get one row per query.

## Go back to an older version

Older versions can't read what 1.9.0 stores. Migrate back **before** you install one. See [the migration guide](migrating.md#rollback).

## Keep `.prof` files somewhere else

`.prof` files go to `SILKY_PYTHON_PROFILER_RESULT_PATH`. To store them through another Django storage, such as S3:

```python
STORAGES = {
    ...
    'SILKY_STORAGE': {
        'BACKEND': 'path.to.StorageClass',
    },
}
```

---
myst:
  html_meta:
    description: Every django-silky setting with its default value and what it does.
---

# Settings

Every setting goes in your Django `settings.py`. All of them are optional.

## Access

| Setting | Default | What it does |
|---|---|---|
| `SILKY_AUTHENTICATION` | `True` | Only logged-in users can open Silk |
| `SILKY_AUTHORISATION` | `True` | Only users that `SILKY_PERMISSIONS` accepts can open Silk |
| `SILKY_PERMISSIONS` | staff users | A function that gets the user and returns `True` or `False` |

See [who can open Silk](shared-servers.md#who-can-open-silk).

## What is recorded

| Setting | Default | What it does |
|---|---|---|
| `SILKY_INTERCEPT_PERCENT` | `100` | Share of requests to record |
| `SILKY_INTERCEPT_FUNC` | `None` | A function that gets the request and returns whether to record it. Replaces the percentage |
| `SILKY_INTERCEPT_STATUS_CODES` | `None` | Save only responses with these status codes, such as `{500, 502}` |
| `SILKY_IGNORE_PATHS` | `[]` | Paths that are never recorded, matched exactly |
| `SILKY_IGNORE_QUERIES` | `[]` | Skip queries whose SQL contains one of these texts |
| `SILKY_MAX_REQUEST_BODY_SIZE` | `-1` | Largest request body to store, in bytes. `-1` is no limit |
| `SILKY_MAX_RESPONSE_BODY_SIZE` | `-1` | Largest response body to store, in bytes. `-1` is no limit |

## Sensitive data

| Setting | Default | What it does |
|---|---|---|
| `SILKY_SENSITIVE_KEYS` | `{'username', 'api', 'token', 'key', 'secret', 'password', 'signature'}` | Mask values whose name contains one of these |
| `SILKY_HIDE_COOKIES` | `True` | Mask the `Cookie` header |
| `SILKY_STORE_SQL_PARAMS` | `True` | Store the values of SQL queries |

See [Sensitive data](sensitive-data.md).

## Storage

| Setting | Default | What it does |
|---|---|---|
| `SILKY_MAX_RECORDED_REQUESTS` | `10000` | Requests to keep |
| `SILKY_MAX_RECORDED_REQUESTS_CHECK_PERCENT` | `10` | Share of requests after which Silk checks that limit |
| `SILKY_GARBAGE_COLLECT_MODE` | `'count'` | `'count'`, `'time'` or `'both'` |
| `SILKY_MAX_RECORDED_TIME` | `None` | Minutes to keep a request, for `'time'` and `'both'` |
| `SILKY_COMPACT_QUERIES` | `True` | Store the queries of a request as one row |

See [How long recordings are kept](storage.md#how-long-recordings-are-kept).

## Query plans

| Setting | Default | What it does |
|---|---|---|
| `SILKY_EXPLAIN_QUERIES` | `True` | Run `EXPLAIN` once for each `SELECT` shape in a request |
| `SILKY_ANALYZE_QUERIES` | `False` | Use `EXPLAIN ANALYZE`, where the database supports it |
| `SILKY_EXPLAIN_FLAGS` | `None` | Extra options for `EXPLAIN ANALYZE`, such as `{'format': 'JSON', 'costs': True}` |

`EXPLAIN ANALYZE` runs the `SELECT` a second time to measure it, so its cost is paid twice. Silk never explains an `INSERT`, `UPDATE` or `DELETE`, or a query that failed.

(profiling)=
## Profiling

| Setting | Default | What it does |
|---|---|---|
| `SILKY_PYTHON_PROFILER` | `False` | Record each request with cProfile |
| `SILKY_PYTHON_PROFILER_FUNC` | `None` | A function that gets the request and returns whether to use cProfile. Replaces the setting above |
| `SILKY_PYTHON_PROFILER_BINARY` | `False` | Save a `.prof` file per request, for the flame graph and call graph |
| `SILKY_PYTHON_PROFILER_RESULT_PATH` | `MEDIA_ROOT` | Folder for `.prof` files |
| `SILKY_PYTHON_PROFILER_EXTENDED_FILE_NAME` | `False` | Put the request path in the file name |
| `SILKY_STORAGE_CLASS` | `'silk.storage.ProfilerResultStorage'` | Storage class for `.prof` files. `STORAGES['SILKY_STORAGE']` comes first |
| `SILKY_DYNAMIC_PROFILING` | `[]` | Functions to time without editing them |
| `SILKY_DELETE_PROFILES` | `False` | Clearing data on the Settings page also empties the `.prof` folder |

```{warning}
`SILKY_DELETE_PROFILES` deletes **everything** in `SILKY_PYTHON_PROFILER_RESULT_PATH`, not only `.prof` files. That folder is your `MEDIA_ROOT` unless you change it, so your users' uploads would be deleted too. Set a folder of its own before you turn this on.
```

See [Profiling](profiling.md).

## Other

| Setting | Default | What it does |
|---|---|---|
| `SILKY_META` | `False` | Record how long Silk itself takes for each request |
| `SILKY_JSON_ENSURE_ASCII` | `True` | Store non-ASCII characters in JSON as `\u` escapes |
| `SILKY_MIDDLEWARE_CLASS` | `'silk.middleware.SilkyMiddleware'` | Set this if you use a subclass of the middleware, or `silk_profile` won't record |

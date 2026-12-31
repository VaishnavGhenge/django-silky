# django-silky

[![PyPI](https://img.shields.io/pypi/v/django-silky.svg)](https://pypi.org/project/django-silky/)
[![PyPI - Python Version](https://img.shields.io/pypi/pyversions/django-silky.svg)](https://pypi.org/project/django-silky/)
[![Supported Django versions](https://img.shields.io/pypi/djversions/django-silky.svg)](https://pypi.org/project/django-silky/)
[![Tests](https://github.com/VaishnavGhenge/django-silky/actions/workflows/test.yml/badge.svg)](https://github.com/VaishnavGhenge/django-silky/actions/workflows/test.yml)
[![Downloads/month](https://img.shields.io/pypi/dm/django-silky.svg?label=downloads%2Fmonth)](https://pypi.org/project/django-silky/)
[![Downloads total](https://static.pepy.tech/badge/django-silky)](https://pepy.tech/project/django-silky)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

**[Website](https://vaishnavghenge.github.io/django-silky/)** and **[documentation](https://vaishnavghenge.github.io/django-silky/docs/)**

**django-silky** is a modernized-UI fork of [django-silk](https://github.com/django-commons/django-silk), a live profiling and inspection tool for the Django framework.

It records the same data as django-silk (requests and responses, SQL queries, code profiles, dynamic profiling) and adds a rebuilt interface aimed at one question: what should I fix first? It groups queries by shape and by the line of your code that ran them, flags N+1 patterns with a likely fix, compares two requests or two time ranges, and filters without reloading the page. JavaScript per page is 20 to 78 KB, against 0.7 to 2.4 MB in django-silk ([benchmarks](benchmarks/README.md)).

<img src="https://raw.githubusercontent.com/VaishnavGhenge/django-silky/main/screenshots/demo.gif" alt="Opening an N+1 suspect: the request panel names the calling line and suggests select_related, then the SQL and Hotspots pages show the same fix" width="840"/>

---

## What's different from django-silk?

| | django-silk | django-silky |
|---|---|---|
| Requests list | Slide-out filter form, full page reload per change | Filter chips with counts, top bar search, updates in place; requests open in a side panel |
| Request detail | Tables of fields | Where the time went, then one list of what to look at first: N+1 and duplicate queries with a likely fix at the calling line, slow queries, slow code blocks; copyable curl and query-count tests |
| SQL across requests | Per request only | **SQL** page: every query grouped by shape, with p95, a filter by table with its share of DB time, and the requests that run it |
| Where queries come from | Stack trace per query | **Hotspots** page: lines of your code ranked by the DB time they cause, loops flagged |
| Summary | Counts and top-N tables | Latency over time, endpoints to fix first with the reason, scatter and heatmap per endpoint |
| Profiling | List of profiles | Grouped into code blocks; cProfile as a flame graph with a sortable function list; call graph loads on demand |
| Comparison | None | **Compare** two requests, or two time ranges such as before and after a deploy |
| Settings | Clear data | Theme and accent, editor links with path mapping, slow and N+1 thresholds, recording config with risk notes |
| Command line | Clear and garbage-collect commands | `manage.py silk` prints requests, SQL, hotspots and comparisons as JSON for coding agents |
| Keyboard | None | Command palette (Ctrl/Cmd+K), `/` to search, `j`/`k` through requests, `g` + letter between pages |
| Assets | jQuery, Font Awesome from a CDN | No jQuery or CDN; htmx and an inline icon sprite; fonts ship with the package |

---

## How much it slows your app down

Silk records every request, so its own cost matters. Since 1.9.0 it handles over 3 times the requests django-silk does with recording on, and is about as light as commercial monitoring agents.

| With recording on | Requests per second | Added wait, page with 241 queries | Stored for that page |
|---|---:|---:|---:|
| No tool | 270 | | |
| Four commercial monitoring agents | 168 to 230 | 6 to 18 ms | |
| **django-silky 1.10.0** | **209** | **3 ms** | **3 KB** |
| OpenTelemetry | 212 | 11 ms | |
| django-debug-toolbar 9.0 | 137 | 21 ms | |
| django-silky 1.8.2 | 60 | 117 ms | 400 KB |
| django-silk 5.6 | 61 | 125 ms | 393 KB |

Two things are still slower than in the monitoring agents. The median response under load is 21 ms, against 14 to 19 ms for them and 12 ms with no tool. A 230 KB JSON response costs 3.3 ms of CPU, against less than 0.5 ms, because Silk masks and stores the body.

Medians of 3 rounds on an Apple M4 with PostgreSQL, a small demo shop, and every request recorded. Your app will give other numbers: see [all results](https://vaishnavghenge.github.io/django-silky/docs/benchmarks.html), or [run it yourself](benchmarks/overhead/README.md).

---

## Screenshots

<table>
<tr>
<td><img src="https://raw.githubusercontent.com/VaishnavGhenge/django-silky/main/screenshots/summary.png" alt="Summary page" width="420"/><br/><sub><b>Summary</b>: latency over time, the endpoints to fix first and why, status codes, and where the time goes</sub></td>
<td><img src="https://raw.githubusercontent.com/VaishnavGhenge/django-silky/main/screenshots/request-panel.png" alt="Requests list with a request open in the side panel" width="420"/><br/><sub><b>Request panel</b>: opens beside the list; an N+1 found with the calling line and a likely fix</sub></td>
</tr>
<tr>
<td><img src="https://raw.githubusercontent.com/VaishnavGhenge/django-silky/main/screenshots/sql-patterns.png" alt="SQL page with a pattern open" width="420"/><br/><sub><b>SQL</b>: every query grouped by shape, one line each, and an N+1 pattern with the line that runs it</sub></td>
<td><img src="https://raw.githubusercontent.com/VaishnavGhenge/django-silky/main/screenshots/hotspots.png" alt="Hotspots page with a code line open" width="420"/><br/><sub><b>Hotspots</b>: lines of app code ranked by the DB time they cause</sub></td>
</tr>
<tr>
<td><img src="https://raw.githubusercontent.com/VaishnavGhenge/django-silky/main/screenshots/requests.png" alt="Requests list" width="420"/><br/><sub><b>Requests</b>: totals in one line, filter chips with counts, N+1 flags per row</sub></td>
<td><img src="https://raw.githubusercontent.com/VaishnavGhenge/django-silky/main/screenshots/profiling.png" alt="Profiling page with a code block open" width="420"/><br/><sub><b>Profiling</b>: profiles grouped into code blocks, with every run over time and the slowest runs</sub></td>
</tr>
<tr>
<td><img src="https://raw.githubusercontent.com/VaishnavGhenge/django-silky/main/screenshots/compare.png" alt="Compare two time ranges" width="420"/><br/><sub><b>Compare</b>: two time ranges, with the verdict and per-endpoint changes</sub></td>
<td><img src="https://raw.githubusercontent.com/VaishnavGhenge/django-silky/main/screenshots/settings.png" alt="Settings page" width="420"/><br/><sub><b>Settings</b>: editor links with path mapping, thresholds, appearance and recording config</sub></td>
</tr>
<tr>
<td><img src="https://raw.githubusercontent.com/VaishnavGhenge/django-silky/main/screenshots/summary-dark.png" alt="Summary page in dark theme" width="420"/><br/><sub><b>Dark theme</b>: system, light or dark, with four accents</sub></td>
<td><img src="https://raw.githubusercontent.com/VaishnavGhenge/django-silky/main/screenshots/command-palette.png" alt="Command palette over the requests list" width="420"/><br/><sub><b>Command palette</b>: Ctrl/Cmd+K to jump anywhere</sub></td>
</tr>
</table>

---

## Migrating from django-silk

`django-silky` is a drop-in replacement: same app label (`silk`), upstream's
migrations unchanged, and your recorded data is kept. It adds four migrations
of its own (0010 to 0013: three columns and two indexes on `silk_sqlquery`, and
two new tables), so run `migrate` once after switching. To switch back, run
`migrate silk 0009` before you uninstall it ([how to roll back](MIGRATING.md#rollback)).

```bash
pip uninstall django-silk
pip install django-silky
python manage.py migrate silk
```

For version compatibility and rollback steps see
**[MIGRATING.md](MIGRATING.md)**.

---

## Requirements

* Django 5.2, 6.0, 6.1
* Python 3.10, 3.11, 3.12, 3.13, 3.14, 3.15

---

## Installation

```bash
pip install django-silky
```

With optional request body formatting:

```bash
pip install django-silky[formatting]
```

### settings.py

```python
MIDDLEWARE = [
    ...
    'silk.middleware.SilkyMiddleware',
    ...
]

TEMPLATES = [{
    ...
    'OPTIONS': {
        'context_processors': [
            ...
            'django.template.context_processors.request',
        ],
    },
}]

INSTALLED_APPS = [
    ...
    'silk',
]
```

> **Middleware order:** Any middleware placed *before* `SilkyMiddleware` that returns a response without calling `get_response` will prevent Silk from running. If you use `django.middleware.gzip.GZipMiddleware`, place it **before** `SilkyMiddleware`.

### urls.py

```python
from django.urls import include, path

urlpatterns += [
    path('silk/', include('silk.urls', namespace='silk')),
]
```

### Migrate and open the UI

```bash
python manage.py migrate
python manage.py createsuperuser  # if you have no staff user yet
```

Log in to your site as a staff user, for example at `/admin/`, then open `/silk/`. Without a login it returns a 404 (see [Authentication](#authentication)). `manage.py silk` needs no login.

Where static files are not served by `runserver`, run `python manage.py collectstatic` too.

---

## Features

### Request Inspection

Silk's middleware records every HTTP request and response: method, status code, path, timing, SQL query count, headers and bodies. The Requests page filters them with chips (method, status class, slow, N+1, time range, query count) and a search box, and opens each request in a side panel beside the list. Each request shows how its time splits between SQL and Python, how it compares with the endpoint's usual time and query count, and any repeated queries, with whether they are an N+1 or a plain duplicate and the likely fix. A query run from a template, a Django REST framework serializer or a Django Ninja schema is traced to the template line or the field that caused it.

### SQL Inspection

Every SQL query is captured with its execution time and a stack trace, so you can see where in your code it ran. Beyond the per-request view:

- **SQL** groups every recorded query by shape (values replaced), with calls, total, average and p95 time, a filter by table with its share of DB time, and the requests that run each pattern.
- **Hotspots** ranks the lines of your application code by the database time they cause, and flags lines that run queries inside a loop.

Source locations link to your editor (VS Code, Cursor, Zed, Windsurf, PyCharm or Sublime Text). In local development Silk finds the installed ones and picks one; otherwise the first click asks. The arrow on the button switches editor. There is a path mapping for code that runs in Docker or a VM.

### Compare

Compare two requests to the same endpoint (time, queries and a pattern-by-pattern diff), or two time ranges such as before and after a deploy, with the change per endpoint and per query pattern.

### Code Profiling

#### Decorator / context manager

```python
from silk.profiling.profiler import silk_profile

@silk_profile(name='View Blog Post')
def post(request, post_id):
    p = Post.objects.get(pk=post_id)
    return render(request, 'post.html', {'post': p})
```

```python
def post(request, post_id):
    with silk_profile(name='View Blog Post #%d' % post_id):
        p = Post.objects.get(pk=post_id)
        return render(request, 'post.html', {'post': p})
```

#### cProfile integration

```python
SILKY_PYTHON_PROFILER = True
SILKY_PYTHON_PROFILER_BINARY = True  # also save .prof files
```

When enabled, each request's cProfile output is shown as a sortable function list, and a call graph coloured by time loads on request.

#### Dynamic profiling

Profile third-party code without touching its source:

```python
SILKY_DYNAMIC_PROFILING = [{
    'module': 'path.to.module',
    'function': 'MyClass.bar',
}]
```

### Command Line and Coding Agents

`python manage.py silk <command>` prints the recorded data as JSON, so Claude Code, Codex or a script can read it without the UI. Each list prints ids that the detail commands take, and the agent decides which to call. A request id can be shortened to its first characters (at least 4), as long as only one request matches: `silk request 9994eb9a`.

| Command | Prints |
|---|---|
| `overview` | Totals, and endpoints by the time they cost |
| `requests` | Recorded requests; filter with `--endpoint`, `--path`, `--status`, `--min-ms`, `--n1`, `--since 2h` |
| `request ID` | Repeated queries with a likely fix and the calling line, slowest queries, the endpoint's usual time |
| `patterns`, `pattern HASH` | Queries grouped by shape |
| `hotspots`, `hotspot FILE:LINE` | Lines of your code by the database time they cause |
| `query ID` | One query with its app stack |
| `compare BEFORE_ID AFTER_ID` | What changed between two requests |
| `profile ID` | `silk_profile` blocks and cProfile functions |

To point an agent at it, add this to your `CLAUDE.md` or `AGENTS.md`:

```markdown
To investigate a slow endpoint or an N+1, read Silk's recordings: `python manage.py silk --help`.
After a fix, send the request again and check it with `python manage.py silk compare BEFORE_ID AFTER_ID`.
```

SQL is printed without its values, because the output usually goes to an AI provider. `--show-values` fills them in and adds the `EXPLAIN` plan. Queries recorded before the upgrade that stores parameters separately show only their type and table. Request paths and the source lines in stack traces are always printed, and so are values your own code writes into raw SQL. Headers, bodies and query strings never are.

### Code Generation

Silk generates a `curl` command and a Django test-client snippet for every request, making it easy to replay a captured request from the terminal or a unit test.

---

## Configuration

### Authentication

**Silk is locked down by default.** Unauthenticated or non-staff requests to `/silk/` return **404 Not Found**, with the same page as a URL that does not exist. They are never redirected to a login page, because that would tell an anonymous visitor where to log in. With `DEBUG = True`, Django's 404 page says why.

```python
# To expose the UI publicly (internal dev-only, not recommended):
SILKY_AUTHENTICATION = False
SILKY_AUTHORISATION = False

# To change who is allowed in (default: user.is_staff):
SILKY_PERMISSIONS = lambda user: user.is_superuser
```

### Request / response body limits

```python
SILKY_MAX_REQUEST_BODY_SIZE = -1    # -1 = no limit
SILKY_MAX_RESPONSE_BODY_SIZE = 1024 # bytes; larger bodies are discarded
```

### Sampling (high-traffic sites)

```python
SILKY_INTERCEPT_PERCENT = 50  # record only 50 % of requests
# or
SILKY_INTERCEPT_FUNC = lambda request: 'profile' in request.session
```

To keep only requests whose response matched given status codes (for example, server errors only):

```python
SILKY_INTERCEPT_STATUS_CODES = {500, 501}  # default None records every status
```

The status code is only known once the response is ready, so Silk still collects data for each request,
but writes nothing to the database if the status code is not in the set.

To stop recording particular paths entirely:

```python
SILKY_IGNORE_PATHS = ['/healthz', '/readyz']
```

Entries are matched exactly against `request.path_info`, i.e. without any `SCRIPT_NAME` prefix.
Silk's own views are always ignored.

### When recordings are saved

The same worker saves a recording once the server has sent the response, in a few `INSERT`s. The client does not wait for it, but the worker is busy for that long before it takes the next request. A recording that is not saved yet is lost when the process is killed.

Requests handled inside an open transaction, which includes every `TestCase`, and streamed responses are saved before the response is returned.

Silk no longer writes a row when a request starts. During the request `DataCollector().request.pk` is valid, but the row does not exist yet.

### Garbage collection

```python
SILKY_MAX_RECORDED_REQUESTS = 10_000
SILKY_MAX_RECORDED_REQUESTS_CHECK_PERCENT = 10  # GC runs on 10 % of requests
```

Each automatic run deletes at most 100 requests, or twice what arrives between two runs if that is more, so lowering the cap on a large table takes effect gradually. `silk_request_garbage_collect` deletes everything over the cap at once.

Garbage collection also deletes the `.prof` files of the requests it removes, through the configured profiler storage, while `SILKY_PYTHON_PROFILER_BINARY` is on. Files written before you turned it off are left in place.

#### Retention mode

By default Silk keeps the newest `SILKY_MAX_RECORDED_REQUESTS` rows (count-based).
To keep a rolling time window instead — useful for spotting patterns across days —
switch the mode and set a maximum age in minutes:

```python
SILKY_GARBAGE_COLLECT_MODE = 'time'      # 'count' (default) | 'time' | 'both'
SILKY_MAX_RECORDED_TIME = 60 * 24 * 7    # minutes; keep the last 7 days
```

`'both'` applies the count cap and the age window together (whichever trims more).
The count default is unchanged, so existing setups keep their current behaviour.

Trigger manually (e.g. from a cron job):

```bash
python manage.py silk_request_garbage_collect
# override per run:
python manage.py silk_request_garbage_collect --mode time --max-time 10080
```

Clear all data immediately:

```bash
python manage.py silk_clear_request_log
```

### Query analysis

Silk runs `EXPLAIN` after the first `SELECT` of each shape (the same SQL, whatever its values) in a request and stores the plan with that query; its repeats show the same plan, marked as such. Writes are never explained, failed queries are not explained, and inside a transaction the `EXPLAIN` runs in a savepoint so an error cannot abort your transaction. Each plan is one extra statement, or three inside a transaction (SAVEPOINT, EXPLAIN, RELEASE); turn it off if you don't need plans:

```python
SILKY_EXPLAIN_QUERIES = False  # default True
```

To capture actual run times instead of estimates:

```python
SILKY_ANALYZE_QUERIES = True
SILKY_EXPLAIN_FLAGS = {'format': 'JSON', 'costs': True}
```

> **Warning:** `EXPLAIN ANALYZE` on PostgreSQL actually executes the query a second time, so the query's cost is paid twice. Use with caution.

### Meta-profiling

```python
SILKY_META = True  # shows how long Silk itself takes per request
```

### Sensitive data masking

```python
# Default set — case insensitive
SILKY_SENSITIVE_KEYS = {'username', 'api', 'token', 'key', 'secret', 'password', 'signature'}
```

Silk replaces a value with `********************` before storing it when its name contains any of these keys (case-insensitive substring match). This applies to request body fields (form and JSON), request and response header names, query-string parameter names, query parameters inside URL-valued headers such as `Referer` and `Location`, and response body fields (JSON and form-encoded). So `X-Api-Key`, `X-CSRFToken`, `?access_token=` and `Referer: https://example.com/?token=...` are all masked. The `Authorization` header (and `Proxy-Authorization`) is always masked, and the `Cookie` header is masked while `SILKY_HIDE_COOKIES = True` (the default).

Response bodies are matched on field names, so a link such as `https://example.com/api/products/` is kept, and a sensitive query parameter inside a URL is masked. Only Silk's copy changes, never the response sent to the client. HTML, plain text and other formats are stored as they are, and so is JSON that does not parse as one document, such as newline-delimited JSON.

Because the match is a substring, the default keys also mask some harmless names: `api` matches `capital` and `X-Api-Version`, and `key` matches `keyword`, `sort_key` and `Sec-WebSocket-Key`. Set `SILKY_SENSITIVE_KEYS` to a narrower set if that hides values you need.

SQL is stored as the query template (`... WHERE "django_session"."session_key" = %s`) with its parameters in a separate column, and the UI fills them back in as SQL literals. A parameter is masked when the column it binds to matches the same keys: `col = %s` and the other comparison operators (including `LIKE`, `REGEXP` and PostgreSQL's `~`, `~*`, `!~`, `!~*`), `col IN (%s, ...)`, `col BETWEEN %s AND %s`, tuples by position (`(a, b) IN ((%s, %s))`), and any expression after `SET col =` in an `UPDATE` (including `bulk_update`). Bare, `"quoted"` and `` `backticked` `` identifiers are recognised. When Silk cannot tell which column a parameter belongs to (a placeholder in a `SELECT` list, an expression on the left of the comparison, unusual raw SQL), the value is stored unmasked. JSONField key lookups such as `config__api_key=...` are matched on the column name (`config`), not on the key. Silk does not record `INSERT` statements at all: Django runs them outside the code path Silk wraps.

A masked value is stored as a short HMAC of the original keyed with `SECRET_KEY`, never shown in the UI, so Silk can still tell three lookups of different tokens (a possible N+1) from one token looked up three times (a duplicate). Queries with a masked value are not passed to `EXPLAIN`, because a plan can quote the values it ran with.

To store templates only, with no parameter values at all:

```python
SILKY_STORE_SQL_PARAMS = False  # default True
```

With this off, the UI shows the template with `%s` placeholders, no query is passed to `EXPLAIN` (its plan could quote the values), and a query repeated in one request is reported as a possible N+1 rather than a duplicate, because Silk cannot tell whether the values were the same.

Queries recorded before the upgrade to parameter storage keep the text they were stored with, values filled in and unmasked.

### How queries are stored

All SQL queries of a request are stored as one compressed row, and each distinct SQL template, stack and plan is stored once and shared by every request that has it. Bodies and headers are compressed too. `request.queries` and `SQLQuery.objects` still return `SQLQuery` objects with `query`, `params`, `traceback` and the other fields, with these limits:

- Queries stored this way cannot be changed one by one: `save()`, `update()` and deleting some of a request's queries raise `NotSupportedError`.
- Filters and aggregates over all requests (`SQLQuery.objects.filter(query__contains=...)`) read every request's queries in Python. Filter by request when you can.
- `annotate()`, `union()` and regex filters on them raise `NotSupportedError`. Work on the list instead.
- Lookups that start from another model, such as `Request.objects.filter(queries__time_taken__gt=100)`, and raw SQL on `silk_sqlquery` do not see them.

Clearing Silk's data on the settings page or with `silk_clear_request_log` deletes the shared texts too. A server process checks at least once a minute that the texts it uses are still there and stores the missing ones again. A text that is gone, for instance after a `flush` in another process, is shown as "not stored any more", never as another query's text.

A request in which a `silk_profile` block ran queries still gets one row per query, because the block links to them. To do that for every request:

```python
SILKY_COMPACT_QUERIES = False  # default True
```

Requests recorded before the upgrade stay as they are and show up next to new ones. To go back to an earlier version, run `python manage.py migrate silk 0012` first: it writes the compact data out as ordinary rows, which needs as much space as before.

### Custom profiler storage

```python
# Django >= 4.2
STORAGES = {
    'SILKY_STORAGE': {
        'BACKEND': 'path.to.StorageClass',
    },
}

SILKY_PYTHON_PROFILER_RESULT_PATH = '/path/to/profiles/'
```

---

## Development

```bash
git clone https://github.com/VaishnavGhenge/django-silky.git
cd django-silky
python -m venv .venv && source .venv/bin/activate
pip install -e ".[formatting]"
pip install --group test  # pip >= 25.1

# Run the example project
DB_ENGINE=sqlite3 python project/manage.py migrate
# Replace old profiling records with a week of synthetic shop traffic
DB_ENGINE=sqlite3 python project/manage.py silk_seed --clear --requests 1000 --days 7 --seed 42
DB_ENGINE=sqlite3 python project/manage.py runserver
# Visit http://127.0.0.1:8000/silk/  (login: admin / admin)

# Watch SCSS while editing UI (Node Version 24.15)
pnpm install || npm install
npm run watch

# For CSS Build
npm run build

# Run tests
DB_ENGINE=sqlite3 python -m pytest project/tests/ -q
```

`silk_seed` simulates a week of traffic for a fictional Django kitchenware shop: a storefront
API, cart and checkout, logins, the Django admin, payment webhooks and a staff sales report.
Traffic follows a daily rhythm with an evening peak. The data includes the problems Silk is
meant to find: an N+1 on the order list, a 100-row admin changelist N+1, an exchange rate
fetched once per product variant, slow `LIKE` searches, a multi-second report with cProfile
output, and occasional 4xx and 500 responses (gateway timeouts, statement timeouts, a webhook
race). SQL and profiles stay within their request's timeline, and recorded query counts match
the stored queries. The application paths in tracebacks are fictional, so source links do not
open. `--clear` deletes only Silk profiling records. With SQLite, the default database
file is named `postgres`; set `DB_NAME` to use a different file.

---

## Credits

django-silky is a fork of [django-silk](https://github.com/django-commons/django-silk), created by [Michael Ford](https://github.com/mtford90), maintained for years by [Jazzband](https://jazzband.co/) and now part of [Django Commons](https://github.com/django-commons). Request, SQL and profile capture come from the upstream project. This fork rebuilds the interface and adds N+1 detection, template-line attribution, SQL patterns, hotspots and request comparison.

---

## License

MIT, the same as the upstream [django-silk](https://github.com/django-commons/django-silk).

# Change Log

<!-- ──────────────────────────────────────────────────────────────────────────
     django-silky releases (fork maintained by Vaishnav Ghenge)
     https://github.com/VaishnavGhenge/django-silky
     ────────────────────────────────────────────────────────────────────────── -->

## [1.10.0](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.10.0) (2026-12-31)

Opens requests with very large responses at once, and shows what is loading and how long it took. No new migrations since 1.9.0.

### New Features

- **Every page shows how much it loaded and how long that took**, such as `397 KB in 65 ms`, in the top bar. It follows each panel, list and body you load after that. Hover over it for the time spent waiting for the server.

### Improvements

- **A request with a very large response opens at once.** Silk parsed and indented the whole body twice to show its first 20,000 characters, on a tab that was not open. For a 102 MB response that took 2.2 s. The body is now loaded when its section is on screen, and only its start is indented. "Show more" loads it in steps instead of all at once.
- **Lists no longer load the bodies of their requests.** The Requests, SQL and Compare pages decompressed every response body they never showed.
- **The browser tab shows the Silky fish, our logo.** It still had django-silk's icon.

### Bug Fixes

- **A click shows that something is loading.** The request panel opens immediately with the method, status and path of the row, the region that will change dims, and a bar runs along the top of the window. The dimming styles existed, but never applied. A request that fails to load now says so.
- **The last request you click is the one you get.** A slower request clicked earlier could replace it, or reopen a panel you had closed.
- **Bodies survive the back button.** They came back as one long line that could not be folded.

## [1.9.0](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.9.0) (2026-12-31)

Records requests with less overhead and in far less space, and names the serializer field behind an N+1. Run `migrate silk`: `0013_querypack_sharedtext` adds two empty tables and does not touch existing rows. Older versions and django-silk cannot read what 1.9.0 records, so migrate back before you downgrade (see [MIGRATING.md](MIGRATING.md)).

### New Features

- **API projects see which serializer field causes an N+1.** Queries run inside a Django REST framework serializer were blamed on the server's entry line, because no line of the project is on the stack. Silk now names the field (`UserSerializer.groups`), shows the line that declares it, and suggests the full path to fetch, such as `prefetch_related('groups__permissions')`. Django Ninja schema fields are named too, with a path only for fields of the outermost schema. Queries run by a generic view, a viewset or a Ninja endpoint without a line of their own are blamed on that view. Applies to new recordings, and costs about 5 µs per query run this way.

### Improvements

- **Recorded requests take far less space.** A request's SQL queries are stored as one compressed row, and each distinct SQL template, stack and plan once, instead of a row with a full stack for every query. Bodies and headers are compressed, and a JSON response body is stored once instead of twice. A request with 241 queries went from 1,450 KB to about 3 KB on SQLite. Old requests stay readable next to new ones, and `migrate silk 0012` writes everything back as ordinary rows. Set `SILKY_COMPACT_QUERIES = False` to keep one row per query. See "How queries are stored" in the README for what this changes for code that reads `SQLQuery` itself.
- **Recording queries costs much less.** Silk formatted the whole stack, masked the parameters and compiled the SQL a second time for every query. Each distinct stack and SQL text is now processed once per process, and the SQL is compiled once. The caches hold up to about 20 MB per process.
- **Each query shape is explained once per request.** An N+1 of 200 queries ran 200 extra `EXPLAIN`s. The page of a repeated query shows the plan of the first one, with a note that its values can differ, and `manage.py silk query` adds `plan_from_query_id`.
- **Recordings are saved after the response is sent.** Recording took 6 to 8 statements for a request without queries, before the client got its answer. It now takes 2 or 3 `INSERT`s once the response is out, and nothing is read back. The request row is no longer there while the view runs, and `SILKY_INTERCEPT_STATUS_CODES` no longer writes and deletes rows for requests it discards.
- **Garbage collection deletes with 8 statements per run** instead of loading the id of every query, unless your project has relations to Silk's tables or listens to their delete signals. It runs after the response, and an automatic run deletes at most 100 requests in most setups, so a large backlog no longer stalls one request.

### Bug Fixes

- **The likely fix for an N+1 only names relations that exist.** A reverse lookup was told to prefetch `<model>_set` even when the foreign key sets a `related_name`. Silk now reads the name from the model. A serializer field that reads a property is no longer suggested as a relation.
- **A repeated query is blamed on the line that ran most of it.** When a login's user lookup had the same SQL as a serializer's, the whole group was blamed on whichever ran first.
- **The rollback steps in MIGRATING.md and `migrate_to_silky.py` migrate back first.** They said that no migration was needed.

## [1.8.2](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.8.2) (2026-12-25)

Hides Silk from anonymous visitors, and fixes two crashes. No migrations.

### Security

- **Anonymous visitors get a 404 instead of a redirect to the login page.** Since 1.2.2, opening `/silk/` without a login redirected to `LOGIN_URL`, which told anyone that Silk is installed and where to log in, such as a hidden admin URL. It returns the site's 404 page again, as it already did for users who are not staff. Log in first, then open `/silk/`. With `DEBUG = True`, Django's 404 page says that a login is needed.

### Bug Fixes

- **Two simultaneous first requests no longer break every query.** In a multi-threaded server, both could wrap Django's SQL compiler. The wrapper then called itself, and every query in that process failed with `RecursionError` until a restart. This was rare, but it took the whole app down.
- **A request's SQL page opens in projects without sessions.** It failed with a 500 when `SessionMiddleware` was not installed, which is common in APIs with token authentication. The pages of a single query and a single profile had the same problem.

## [1.8.1](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.8.1) (2026-12-25)

Masks secrets in recorded response bodies, and accepts short request ids in `manage.py silk`. No migrations.

### Security

- **Secrets in response bodies are masked.** Request bodies were masked, but a response such as `{"access_token": "..."}` from a login endpoint was stored in clear and shown in the UI. JSON and form-encoded responses, gzipped ones included, are now masked by field name with `SILKY_SENSITIVE_KEYS`, and so are sensitive query parameters in URLs inside them. The default keys match substrings, so harmless fields such as `api_version` or `keywords` are masked too; set `SILKY_SENSITIVE_KEYS` to a narrower set if that hides values you need. HTML and plain text are stored as they are. Only new recordings are masked: run `python manage.py silk_clear_request_log` to remove older ones.

### New Features

- **Short request ids in `manage.py silk`.** `request`, `compare` and `profile` accept the first characters of an id (at least 4) when only one request matches, and say so when more than one does.

## [1.8.0](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.8.0) (2026-12-25)

Pages show less at once: charts instead of tables, one line per query, and one list of what to look at first. Silk now stores each query as its SQL template with the parameters in a separate column, and masks parameters bound to sensitive columns. Run `migrate silk`: `0011_backfill_sqlquery_pattern_location` (see Bug Fixes) and `0012_sqlquery_params` (one nullable column, no backfill).

### Security

- **A query string could make Silk read any file on the server** ([#30](https://github.com/VaishnavGhenge/django-silky/pull/30)). The profile detail page read the source file named in `file_path`. It no longer takes a path from the URL. Filter names from a form or the session can only name filters now; before, they could name any callable in `silk.request_filters`. It needed access to Silk's pages: staff by default, anyone when `SILKY_AUTHENTICATION` is off.
- **Secrets in headers and query strings are masked by substring** ([#33](https://github.com/VaishnavGhenge/django-silky/pull/33)). Only exact names matched, so `X-Api-Key` and `X-Auth-Token` were stored in clear, and query parameters were never masked. `Authorization` is always masked, and `Cookie` while `SILKY_HIDE_COOKIES` is on. Only new recordings are masked.

### Features

- **Masked SQL parameters.** A session lookup was stored as `... WHERE "django_session"."session_key" = 4f2c...`, with the key in clear and unquoted. Silk now stores the template and a JSON list of parameters, and replaces a value with `********************` when the column it binds to matches `SILKY_SENSITIVE_KEYS`: comparisons (including PostgreSQL's regex operators), `IN` lists and tuples in `WHERE`, and any expression after `SET col =` in `UPDATE` (including `bulk_update`). When the column cannot be read from the SQL, the value is stored as is. Silk does not record `INSERT` statements: Django runs them outside the code path Silk wraps. A masked value is stored as a short HMAC keyed with `SECRET_KEY`, so equal secrets still compare equal, and a query with a masked value is not passed to `EXPLAIN`, whose plan can quote the values. The SQL pages, request panel, SQL patterns, Hotspots and Compare show the query with the stored values filled in as SQL literals.
- **`manage.py silk`, a command line for coding agents.** Ten read-only commands (`overview`, `requests`, `request`, `patterns`, `pattern`, `hotspots`, `hotspot`, `query`, `compare`, `profile`) print the recorded data as JSON. SQL is printed without its values unless `--show-values` is passed; headers and bodies are never printed.
- **Each page has one focus.** The request page starts with where the time went (SQL, repeated SQL and the rest, and the usual time), then one list of what to look at, slowest first: repeated queries with the likely fix folded under them, slow queries, and code blocks that are slow outside SQL, then bodies; headers are folded, and curl, the test client call and the query-count test are in one Copy menu. Single queries are listed only when they take 5% of the request or more. Summary starts with "Fix these first"; a chart you hide stays hidden in that browser. Requests and SQL start with one line of totals instead of tiles. Profiling opens on cProfile when no code blocks were recorded.
- **Bodies fold and load in parts.** JSON objects and lists collapse one by one or all at once. Long bodies show their first 60 lines with a "Show more" button. Values are shown as recorded: `10.0` stays `10.0` and large ids are not rounded.
- **Compare, Settings and the detail pages follow the same rule.** Compare lists the endpoints whose p95 moved by at least 5% and 5 ms, and folds the rest. The SQL query page folds library frames in the traceback. Settings lists risky and changed values first and folds the defaults. The cProfile page shows 25 functions before the fold.
- **Profiling is drawn instead of listed.** The cProfile page opens with a flame graph (click to zoom) and one bar that splits own time into your code, the database and libraries. A request's Profiling tab and a single run show blocks and queries on one timeline, with repeated queries marked. The Profiling page draws every run of a block as a dot. The function table, call graph and raw output are folded. The flame graph needs `SILKY_PYTHON_PROFILER_BINARY = True`; cProfile records callers one level deep, so the widths below a function with several callers are estimates.
- **SQL and Hotspots show one line per row.** The SQL page prints what tells a query apart (`COUNT(*) WHERE is_active AND category_id = ?`) instead of its column list, and Hotspots puts the code next to a short path. The full SQL and path are in the panel. Time per table moved from a chart above the list into the "All tables" filter menu.
- **"Open in editor" no longer assumes VS Code.** When Django runs on the same computer as the browser, Silk looks for installed editors and uses the first one it finds; the button shows its name and icon, and its arrow switches to another. When none is found, the first click asks. The choice is remembered. If the editor does not open, the picker comes back with "Copy path". Zed and Windsurf are new in the list.
- **Every chart has a tooltip.** Points, bars and cells show their exact values on hover, tap or keyboard focus, and text cut off with an ellipsis shows in full.
- **`SILKY_EXPLAIN_QUERIES`** (default `True`). Set it to `False` to never run `EXPLAIN` ([#32](https://github.com/VaishnavGhenge/django-silky/pull/32)).
- **`SILKY_STORE_SQL_PARAMS`** (default `True`). Set it to `False` to store templates only; the UI then shows `%s` placeholders.

### Bug Fixes

- **Upgrading from 0009 no longer locks `silk_sqlquery` for the whole backfill** ([#36](https://github.com/VaishnavGhenge/django-silky/pull/36)). Migration 0010 ran the Python backfill inside its schema transaction, so Silk's inserts from host requests waited for every row. 0010 now only adds the columns and indexes, and the new 0011 backfills in batches that each commit on their own. 0011 skips rows that already have a pattern hash, so it is safe to rerun and nearly instant on databases that already applied 0010.
- **Silk no longer breaks or replaces a host request's own error** ([#32](https://github.com/VaishnavGhenge/django-silky/pull/32)). `EXPLAIN` runs only after a successful `SELECT`, in a savepoint inside a transaction, and never raises. On PostgreSQL a failed query's `IntegrityError` could be replaced by an error from Silk, and `SILKY_ANALYZE_QUERIES` ran `UPDATE` and `DELETE` a second time. Errors in Silk's middleware, `SILKY_INTERCEPT_FUNC` and response recording are logged instead of returned as a 500.
- **Dynamic profiling is applied once per process** ([#32](https://github.com/VaishnavGhenge/django-silky/pull/32)). Decorators from `SILKY_DYNAMIC_PROFILING` stacked up with every request.
- **`silk_profile` does nothing outside a recorded request** ([#32](https://github.com/VaishnavGhenge/django-silky/pull/32)). In Celery workers it raised or piled up profiles in memory.
- **Garbage collection runs once per request, keeps the request being recorded, and deletes `.prof` files with their requests** ([#32](https://github.com/VaishnavGhenge/django-silky/pull/32)).
- **Bad input no longer takes a page down** ([#30](https://github.com/VaishnavGhenge/django-silky/pull/30)). Compare failed once a 404 was recorded, and a malformed sort or page size saved in the session broke the Requests page until the session was cleared.
- **Compare no longer overstates DB time on busy ranges** ([#30](https://github.com/VaishnavGhenge/django-silky/pull/30)). It divided by a capped request count, so ranges looked up to 5 times slower than they were.
- **Dates follow the local timezone** ([#30](https://github.com/VaishnavGhenge/django-silky/pull/30)). They could show the wrong day near midnight.
- **Two-character response headers are stored correctly** ([#33](https://github.com/VaishnavGhenge/django-silky/pull/33)). `Content-Length: 42` was stored as `{"4": "2"}`.
- **Repeated writes get advice that fits.** A repeated `UPDATE` or `DELETE` was told to use `select_related()`, or to cache the result when the values were identical. The likely fix is now `bulk_update()`, `.update()` or `.delete()` on one queryset, with a note on the signals and methods they skip.
- **Lookups by string value group into one pattern.** String parameters were inserted without quotes, so the pattern fingerprint kept them, and every session key got its own pattern. Patterns are now hashed from the template.
- **Duplicate or N+1 is decided on SQL and parameters.** Identical templates with different parameters count as an N+1, the same template with the same parameters as a duplicate.
- **Long bodies no longer stretch the request page.** A curl command or a one-line body wider than the window widened every card on the page; it now scrolls inside its own card.
- **JSON bodies are always indented, in one card.** Masking stored request bodies on one line although the page said "formatted". The request page formats the body when it shows it, so requests recorded earlier are indented too. The original text is behind the Raw button.
- **Raw response bodies are shown as text.** The request page and the raw page printed them as `b'...'`. They are decoded with the charset of the response, or UTF-8.
- **Compare tables are readable on a phone.** The phone layout of the Requests list was applied to them, so values landed in the wrong place and the change column was cut off.
- **Compare names the older and the newer request.** Side A was always labelled "before", also when it was the newer one.
- **The request panel no longer says "Profile 0" when there is a cProfile recording.** The number counts `@silk_profile()` blocks only, so it is left out when there are none but cProfile ran. The tab shows where the time went and opens the recording.
- **The request panel uses the full width on a phone.** It took half, with the close button cut off.
- **cProfile file paths keep their leading slash in place.** `/srv/shop/views.py:14` was shown as `srv/shop/views.py:14/`.
- **Charts and links work in every locale.** With a decimal-comma language such as Dutch, German or French, or with `USE_THOUSAND_SEPARATOR`, Silk wrote `left:50,5%` and `?b=1,234` into its pages: chart dots collapsed into a corner, bars were empty, and links to a code block or editor line above 999 were wrong.
- **The curl snippet for a JSON list body is valid JSON.** It printed the Python list, with `True` and single quotes. From upstream [#928](https://github.com/django-commons/django-silk/pull/928).
- **An invalid regex in `SILKY_SENSITIVE_KEYS` no longer raises in the query path.** A key such as `tok(en` that does not compile as a regex is matched literally.

### Performance

- **N+1 counts are computed in the database** ([#31](https://github.com/VaishnavGhenge/django-silky/pull/31)). Pages read the SQL text of every query into Python, and used two definitions of N+1 that could disagree. On 5,000 requests the N+1 quick view takes 91 ms instead of 262 ms. The request panel no longer loads every traceback: 2 to 7 MB instead of 27 MB for 5,000 queries.
- **Slow aggregates are cached for 30 s** ([#31](https://github.com/VaishnavGhenge/django-silky/pull/31), [#37](https://github.com/VaishnavGhenge/django-silky/pull/37)). Only those that take 50 ms or more, so small databases always show the latest request.
- **Recording runs fewer statements** ([#32](https://github.com/VaishnavGhenge/django-silky/pull/32)). A request with 20 queries takes 51 statements instead of 91, or 31 with `SILKY_EXPLAIN_QUERIES = False`.
- **The Requests page runs the N+1 subquery 6 times instead of 12 with the N+1 filter on.** Count, error count and averages come from one aggregate, the paginator reuses that count, and the N+1 count and row badges are not recomputed when every row is already an N+1 request.

### Upgrade notes

- Pattern history splits at the upgrade for queries with string values only: old rows were hashed from text with the string filled in unquoted, so such a query shape appears once for old rows and once for new ones until the old rows are garbage collected. Numeric values, and placeholders in new rows, both fingerprint as `?`, so those patterns carry on.
- Queries recorded before the upgrade keep any secrets they already stored. Run `python manage.py silk_clear_request_log` to remove them.

### Development

- The default branch is now `main`. For an existing clone: `git branch -m master main`, `git fetch origin`, `git branch -u origin/main main`.
- Synced with upstream [django-commons/django-silk](https://github.com/django-commons/django-silk) through commit `a501655`. Its other fixes since 5.6.0 (the `SILKY_EXPLAIN_QUERIES` setting, no `EXPLAIN` after a failed query, one profile per decorated call, header values of two characters) were already in this fork, and their tests are now included.
- `pillow` is no longer a test dependency.
- CI also tests PostgreSQL 18, MySQL 8.4 and Python 3.10 to 3.15, and the source package is 0.8 MB instead of 8.7 MB ([#34](https://github.com/VaishnavGhenge/django-silky/pull/34)).
- CONTRIBUTING.md, the code of conduct and package.json describe this fork instead of Jazzband ([#35](https://github.com/VaishnavGhenge/django-silky/pull/35)).

---

## [1.7.2](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.7.2) (2026-12-03)

### Bug Fixes

- **Support Silk tables on a secondary database** ([#29](https://github.com/VaishnavGhenge/django-silky/issues/29)). N+1 detection, SQL patterns, and Hotspots now run their aggregates on the database selected by Django's read router for Silk queries. The N+1 cache is scoped to that database. No migration is required.

---

## [1.7.1](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.7.1) (2026-10-30)

Silk now points at the code that actually ran a query when your own line only hands control to something else: a template, a library, or a middleware that calls `get_response`. No migration. Queries recorded before the upgrade keep the location they were recorded with.

### Features

- **Template lines** ([#24](https://github.com/VaishnavGhenge/django-silky/pull/24), [#27](https://github.com/VaishnavGhenge/django-silky/pull/27)). A query triggered by `{{ obj.customer.name }}` or by a `{% for %}` over a lazy queryset was blamed on the view's `render()` call. Silk now records the template file and line, read from the origin and token Django attaches to every parsed node, so the likely fix, the SQL page, Hotspots and "Open in editor" point at the template. Jinja2 templates get the same treatment: their frames carried the generated code's line number (17 instead of 3 in the test template) and now map back to the template line. Neither needs `DEBUG`. If reading template state fails, Silk records the plain frame and the query runs as usual.
- **The library call behind a line** ([#23](https://github.com/VaishnavGhenge/django-silky/pull/23)). When a library runs the query, the nearest app frame is often a line that only passes control on. On one DRF project, a pass-through middleware was the top hotspot with 1,115 queries; they were simplejwt's `get_user()` (447), `get_object_or_404()` (318) and DRF serializers (275). The likely fix, SQL pattern and Hotspots panels now add "Query runs in `rest_framework_simplejwt/authentication.py:132`, `get_user()`, which this line calls into." Hotspots names one library for a line only when all of its query patterns share it, and otherwise names it per pattern.

### Bug Fixes

- **Standard library frames are no longer app code** ([#25](https://github.com/VaishnavGhenge/django-silky/pull/25)). With Python from Homebrew, pyenv or the system, a venv does not contain the standard library, so frames such as `contextlib.py` (which wraps every view) were highlighted as your code and could be picked as the line that ran a query.
- **Request paths stay readable with the side panel open** ([#26](https://github.com/VaishnavGhenge/django-silky/pull/26)). At 1280 px the path column was 47 px wide and showed every path as "/…". It is now 198 px.

### Development

- `jinja2` is a test dependency.

### Tests

- Test baseline: **407 passed, 1 skipped** (up from 391).

---

## [1.7.0](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.7.0) (2026-10-26)

A rebuilt interface. Every page is redesigned, three pages are new (SQL, Hotspots, Compare), and filtering, sorting and opening a request update the page in place instead of reloading it. On 5,000 recorded requests the Summary page renders in **59 ms instead of 465 ms**, a filter change takes 70 ms instead of a 180 ms reload, and JavaScript per page drops from 0.7 to 2.4 MB to **20 to 78 KB**. Full figures are in [`benchmarks/README.md`](benchmarks/README.md).

### Upgrading

- **Run `manage.py migrate silk`.** Migration `0010_sqlquery_pattern_location` adds `SQLQuery.pattern_hash` and `SQLQuery.code_location` with two composite indexes, and backfills existing rows in batches. The backfill took about 10 s for 76,000 queries on SQLite. Both columns have a database default, so django-silk keeps recording after a downgrade; `migrate silk 0009` removes them (see [MIGRATING.md](MIGRATING.md)).
- **Template overrides need checking.** The old base templates, per-page CSS and JS, and the unused inclusion templates are removed (110 files). A project that overrides `silk/base/*.html` or other Silk templates should compare them against the new ones. No URL names or `SILKY_*` settings changed.
- Saved colour schemes migrate on first load: midnight and high contrast become the dark theme. The header-style option is gone.

### Features

- **App shell.** A sidebar (collapsible, a drawer on phones, or top tabs) with counts, a search box in the top bar on every page, and quick views for slow requests, server errors, N+1 suspects, requests slower than usual for their endpoint, and writes. Themes are system, light or dark, with four accents. Fonts and icons ship locally, so Silk works offline.
- **Requests.** Filter chips with counts replace the slide-out filter form, and the list swaps in place through htmx. Clicking a row opens the request in a side panel with Overview, SQL, Request, Response and Profile tabs (the SQL tab places each query where it ran within the request, or groups them by shape); `j` and `k` step between requests, `Esc` closes it, and Ctrl or Cmd click still opens the full page. Five headline cards (requests with a trend line, p95, 5xx rate, N+1 suspects, average queries) sit above the list.
- **Request overview.** The SQL versus Python split, the endpoint's usual time and query count, N+1 versus duplicate detection with a likely fix that points at the calling line, the slowest queries, and copyable curl and `assertNumQueries` tests.
- **SQL page (new).** Every recorded query grouped by shape, with calls, requests, total, average and p95 time, DB time per table, and a panel with the formatted SQL, the calling line, a duration histogram, the requests that run it and a likely fix. The p95 is estimated over the newest 20,000 queries.
- **Hotspots page (new).** Lines of application code ranked by the database time they cause, with lines that run inside a loop flagged.
- **Summary.** Latency over time, "Fix these first" (endpoints ranked by total time, with the reasons they cost), status codes, an endpoint table with trend lines, and a queries-versus-time scatter and latency heatmap that can be scoped to one endpoint. Charts render server-side and each can be hidden.
- **Profiling.** Profiles grouped into code blocks by name, function and location, with a panel showing the spread and the slowest runs. cProfile output is parsed into a sortable function list. The call-graph library (1.8 MB) loads only when a graph is opened.
- **Compare (new).** Two requests side by side (verdict, metric changes, query pattern diff, stepping through the endpoint's history), or two time ranges with presets, an endpoint scope and per-endpoint and per-pattern changes. Request pages link to a comparison with the previous request.
- **Settings.** Editor links (VS Code, Cursor, PyCharm, Sublime Text) with path mapping for Docker and VMs, and three thresholds stored as cookies so the server applies them: when a request counts as slow, when it turns amber, and how many repeats of one query count as N+1 (default 3). Also the recording configuration with notes on risky values, and data actions including garbage collection.
- **Keyboard.** `Ctrl`/`Cmd`+`K` opens a command palette, `?` lists shortcuts, `/` focuses search, and `g` plus a letter jumps between pages.
- Durations read in seconds from 1,000 ms ("5.09 s"), and large counts carry thousands separators.

### Performance

- The requests list joins each row's response and computes DB time as a subquery: **59 queries down to 13** for the list itself. Its HTML no longer grows with recorded data (697 KB down to 53 KB at 5,000 requests).
- Query grouping for the SQL and Hotspots pages is a database `GROUP BY` on the new indexed columns: 116 and 108 ms at 5,000 requests, against about 1 s when normalising in Python.
- Sidebar counts and the set of N+1 request ids are cached for 30 s in Django's default cache. The N+1 cache key carries the newest query id, so newly recorded requests show up at once. With a cold cache the counts add about 21 ms and 9 queries to a page.
- Silk's CSS and JS URLs carry a version stamp (the installed version, or the file's modification time in `DEBUG`), so browsers never run stale assets after an upgrade.

### Removed

- Bootstrap, both jQuery UI builds, the datetime picker, sortable.js, d3, Lucide, and the Fira and Fantasque fonts. jQuery is gone from every page. `silk/static` drops from 4.6 MB to 2.0 MB.
- The multi-column sort chips and the cards view on the requests list. Existing multi-column sort URLs still work.

### Bug Fixes

- The calling line of a query is detected correctly for real recordings, which store the innermost frame first.
- The likely-fix model name is right for app labels that contain underscores.
- The profile tabs show as current when a profile is opened outside its request.
- Sticky table headers no longer leave a gap on pages without a page bar.

### Development

- `benchmarks/` holds a server benchmark (render time, queries and HTML size per page, through the test client) and a browser benchmark (load, LCP, layout shift, blocking time and asset weight in headless Chromium), with results for every phase of the redesign.

### Tests

- Test baseline: **391 passed, 1 skipped** (up from 346).

---

## [1.6.0](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.6.0) (2026-10-25)

Sync with upstream [jazzband/django-silk](https://github.com/jazzband/django-silk) through 5.6.0 and its post-5.6.0 master (commit `d273516`). No new migrations.

### Features

- **`SILKY_INTERCEPT_STATUS_CODES`** (upstream [#922](https://github.com/jazzband/django-silk/pull/922)) keeps only requests whose response status is in the given set, e.g. `{500, 501}` to record server errors only. The default `None` records every request. The status is only known once the response is ready, so Silk still writes each request as it arrives and deletes it afterwards if the status does not match. A value that is not `None` or an iterable of integers raises `SilkNotConfigured` at startup.

### Bug Fixes

- **Gzip response bodies are decompressed in the raw body view** (upstream [#900](https://github.com/jazzband/django-silk/pull/900)). A malformed gzip body falls back to the stored bytes instead of raising.
- **`silk.__version__` no longer raises `PackageNotFoundError`** when package metadata is missing (upstream [#911](https://github.com/jazzband/django-silk/pull/911)). The lookup tries `django-silky`, then `django-silk`, then reports `"unknown"`.

### Development

- `requirements.txt` is gone. Test dependencies live in the `test` dependency group in `pyproject.toml` (upstream [#914](https://github.com/jazzband/django-silk/pull/914)); install them with `pip install --group test` (pip 25.1 or later).
- README documents `SILKY_INTERCEPT_STATUS_CODES` and `SILKY_IGNORE_PATHS`.

### Tests

- Test baseline: **346 passed, 1 skipped** (up from 338). Upstream also fixed a profile parser test that failed when GC finalizers ran during profiling.

---

## [1.5.1](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.5.1) (2026-09-01)

### Bug Fixes

- **Oracle: `ORA-00932: inconsistent datatypes: expected - got NCLOB`** ([#21](https://github.com/VaishnavGhenge/django-silky/issues/21), upstream [#255](https://github.com/jazzband/django-silk/issues/255)). The summary page, the requests list sorted by DB time, and the num-queries and DB-time filters all annotated whole `Request` rows with `Count('queries')` or `Sum('queries__time_taken')`. Django only collapses that GROUP BY down to the primary key on PostgreSQL, so on Oracle the statement grouped by all 17 columns, five of which are `TextField` (NCLOB), and Oracle refuses to group by a LOB. Filters and list sorting now annotate through correlated subqueries (`silk/utils/aggregation.py`), and the summary aggregates group over `values('pk')`. Results are unchanged on every backend: counts still read 0 for requests with no queries, sums still read NULL.

### Tests

- New `project/tests/test_oracle_lob_group_by.py` asserts that no statement the summary or requests page runs names a LOB column in a GROUP BY, so the regression is caught on SQLite without an Oracle instance. Test baseline: **338 passed, 1 skipped**.

---

## [1.5.0](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.5.0) (2026-08-31)

Sync with upstream [jazzband/django-silk](https://github.com/jazzband/django-silk) through 5.5.2 and its post-5.5.2 master (commit `3c431d9`).

### Compatibility (breaking)

- **Django 6.1 is supported; Django 4.2 and 5.1 are no longer.** Both are end of life upstream, and `install_requires` is now `Django>=5.2`. Pip will keep resolving `django-silky` 1.4.0 for projects still on 4.2 or 5.1. Supported matrix: Django 5.2, 6.0, 6.1 on Python 3.10 through 3.15.
- **New migration `silk.0009_alter_request_prof_file`.** Run `manage.py migrate silk` after upgrading. `Request.prof_file` now takes a storage *callable* (`silk.models.get_silk_storage`) rather than an instance resolved at import time, so the recorded migration state no longer depends on the project's `STORAGES` setting. The old `silk.models.silk_storage` name is kept for historical migrations.
- The `settings.DEFAULT_FILE_STORAGE` fallback is gone (Django 5.1 removed the setting). Point `STORAGES['SILKY_STORAGE']` or `SILKY_STORAGE_CLASS` at your storage backend instead.

### Bug Fixes

- **`SILKY_IGNORE_PATHS` now matches behind a `SCRIPT_NAME` prefix** (upstream [#888](https://github.com/jazzband/django-silk/pull/888)). Matching uses `request.path_info`, which has the deployment prefix stripped, so an entry written as `/health/` in settings.py matches whether or not the app is mounted behind a prefix.
- **View filter dropdown skips NULL view names** (upstream [#882](https://github.com/jazzband/django-silk/pull/882)): requests recorded without a resolved view no longer contribute a blank option.
- **curl generation with non-string query params** (upstream [#885](https://github.com/jazzband/django-silk/pull/885)) no longer raises `AttributeError`.
- **`FiltersManager.get()` without session support** (upstream [#887](https://github.com/jazzband/django-silk/pull/887)) returns `{}` instead of raising `AttributeError` when `save()` has not run for that request.

### UI

- The filter nav's Apply and Clear actions are native `<button>` elements submitting the form, not `<div>`s with `onclick` handlers (upstream [#890](https://github.com/jazzband/django-silk/pull/890)). Keyboard and screen reader users can now reach them. The fork's themed styling is preserved.

### CI

- Test matrix moved to Python 3.12, 3.13, 3.14 against Django 5.2, 6.0 and 6.1.

### Tests

- Test baseline: **326 passed, 1 skipped** (up from 315, upstream backfilled filter and middleware tests).

---

## [1.4.0](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.4.0) (2026-07-04)

### Features

- **Time-based retention** ([#16](https://github.com/VaishnavGhenge/django-silky/issues/16), [#17](https://github.com/VaishnavGhenge/django-silky/pull/17)) — recorded requests can now be trimmed by age instead of (or in addition to) row count. Set `SILKY_GARBAGE_COLLECT_MODE` to `'count'` (default, unchanged), `'time'`, or `'both'`, and `SILKY_MAX_RECORDED_TIME` to the window in minutes (e.g. `60 * 24 * 7` keeps the last 7 days). The `silk_request_garbage_collect` management command gains `--mode` and `--max-time` overrides for cron-driven cleanup, and the settings page shows the active retention policy.

### Bug Fixes / Hardening

- **Retention misconfiguration guards** ([#18](https://github.com/VaishnavGhenge/django-silky/pull/18)) — a negative `SILKY_MAX_RECORDED_TIME` no longer produces a future cutoff that would delete every recorded request (it is treated as disabled, and `--max-time` rejects negatives); an unrecognised `SILKY_GARBAGE_COLLECT_MODE` now logs a warning and falls back to `'count'` instead of silently disabling all garbage collection; and time-based collection now runs deterministically — the `SILKY_MAX_RECORDED_REQUESTS_CHECK_PERCENT` sampling only applies to count-based collection.
- **New system checks** — `silk.E001` (unknown garbage-collect mode), `silk.E002` (invalid `SILKY_MAX_RECORDED_TIME`), and `silk.W001` (`'time'`/`'both'` mode with no window set) surface retention misconfiguration at startup via `manage.py check`.

### Performance

- **Summary dashboard aggregates in SQL** ([#19](https://github.com/VaishnavGhenge/django-silky/pull/19)) — percentiles, histograms, and the status distribution no longer materialise entire columns (or feed every request pk back through an `IN (...)` clause) in Python on each page load. Rows transferred per dashboard load are now constant regardless of how many requests are recorded; chart output is unchanged.

### Tests

- Test baseline: **315 passed, 1 skipped**.

---

## [1.3.0](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.3.0) (2026-06-06)

### Features

- **System theme** ([#11](https://github.com/VaishnavGhenge/django-silky/issues/11)) — a new **System** theme follows the OS `prefers-color-scheme` setting and is now the default, so the UI matches light/dark mode automatically. Explicit Light/Dark selections still persist.
- **Header modes** — the page header can be set to **sticky** (stays pinned while scrolling) or **normal**, with the preference persisted across pages.
- **Copy-to-clipboard** — all code/`pre` blocks now have a copy button; clipboard use is guarded in insecure contexts where the API is unavailable.
- **Theme-aware chrome** — scrollbar and `::selection` styling now adapt to every colour scheme.
- **Collapsible settings sections** — the settings page groups options into collapsible **Appearance**, **Header**, and **Data** sections.

### Build / Tooling

- **Gulp removed** — the Gulp asset pipeline (`gulpfile.js`, `gulp-sass`) is gone; SCSS now compiles directly via the `sass` CLI through `npm run build` / `npm run watch`.

### Tests

- Test baseline: **292 passed, 1 skipped**.

---

## [1.2.2](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.2.2) (2026-05-26)

### Bug Fixes

- **Traceback frame highlighting** ([#12](https://github.com/VaishnavGhenge/django-silky/issues/12)) — SQL detail traceback now visually distinguishes your application code (normal weight, primary colour) from third-party/library frames (muted, lighter weight). Previously the `virtualenv_path` template check was always falsy when `VIRTUAL_ENV` was unset, so all frames rendered identically. Classification moved to Python (`_is_lib_frame`) using `site-packages` substring detection with `sys.prefix` as fallback; traceback links inside muted frames now inherit the muted colour instead of reverting to the global link colour.
- **Unauthenticated access redirects to login** — visiting `/silk/` while unauthenticated now returns **302 → `/login/?next=…`** instead of 404. Matches standard Django auth UX; `SILKY_AUTHENTICATION = False` still disables the check entirely.
- **Hot-path links pre-select filters** ([#10](https://github.com/VaishnavGhenge/django-silky/issues/10)) — clicking a path or view name on the Summary page now arrives on the Requests list with the corresponding filter chip pre-selected and the filter bar auto-opened. Previously `?path=` was applied to the queryset but never saved to session, so the filter UI showed "Any" even though results were already filtered.

### Upstream changes (cherry-picked from jazzband/django-silk)

- **`finalise()` TypeError fix** ([upstream #872](https://github.com/jazzband/django-silk/pull/872)) — `finalise()` no longer raises `TypeError` on retry when a `'model'` key is already present in the query dict.
- **`SILKY_ANALYZE_QUERIES` docs** ([upstream #875](https://github.com/jazzband/django-silk/pull/875)) — configuration documentation now includes a warning about the performance impact of `SILKY_ANALYZE_QUERIES`.

### Build / Tooling

- **npm `watch` and `build` scripts** — `npm run build` and `npm run watch` now compile SCSS directly via the `sass` CLI, replacing the gulp dependency for day-to-day UI work.

### Tests

- Test baseline: **289 passed, 1 skipped**.

---

## [1.2.1](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.2.1) (2026-05-03)

### Bug Fixes

- **JS content type filter** — `application/javascript`, `text/javascript`, and `application/x-javascript` responses that cannot be parsed as JSON no longer emit spurious `WARNING` log entries. Only `application/json` / `text/x-json` responses that fail to parse will warn. Cherry-picked from upstream [jazzband/django-silk#868](https://github.com/jazzband/django-silk/pull/868).
- **`ResponseModelFactory` warning safety** — guard against `self.request` being `None` (e.g. in tests or outside an active request context) when formatting the unparseable-body warning.

---

## [1.2.0](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.2.0) (2026-04-17)

### BREAKING CHANGES

- **Silk UI is now locked down by default.** `SILKY_AUTHENTICATION` and `SILKY_AUTHORISATION` now default to `True`. Unauthenticated or non-staff requests to `/silk/` return **404 Not Found** (not 302 to `LOGIN_URL`, not 403 Forbidden). This closes the most common django-silk foot-gun: accidentally shipping an unauthenticated profiling UI to production. To opt out (internal dev-only deployments), set both flags to `False` in `settings.py`. See `MIGRATING.md` for the full migration note.

  Credit: addresses upstream [jazzband/django-silk#860](https://github.com/jazzband/django-silk/issues/860) and PR [#861](https://github.com/jazzband/django-silk/pull/861), which upstream declined on major-bump grounds. Ships here as a minor bump — see `django-silky`'s versioning policy.

### Internal

- `silk/auth.py` simplified: both `login_possibly_required` and `user_passes_test` now raise `Http404` uniformly. Dropped dependency on `django.contrib.auth.decorators.login_required` and `django.core.exceptions.PermissionDenied` in this module.
- `project/tests/conftest.py` introduced with an autouse fixture that disables silk auth flags for every test in the suite, so view-level tests can exercise the UI without staging a staff user.

---

## [1.1.1](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.1.1) (2026-04-08)

### Documentation

- **PyPI README rendering fixes** — screenshot `<img src="...">` paths rewritten from relative (`screenshots/...`) to absolute `raw.githubusercontent.com` URLs so they render on the PyPI project page (PyPI's README renderer does not resolve relative paths).
- **All-time downloads badge** — added `static.pepy.tech` total-downloads badge alongside the existing monthly badge; monthly badge relabeled `downloads/month` for clarity.

### Packaging

- **Author metadata corrected** — `setup.py` now lists Vaishnav Ghenge (`vaishnavghenge@gmail.com`) as both author and maintainer of the `django-silky` fork. Original `django-silk` attribution to Michael Ford and Jazzband remains in `README.md` and `LICENSE`.

---

## [1.1.0](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.1.0) (2026-04-07)

### Features

- **Four colour schemes + scheme picker** ([#4](https://github.com/VaishnavGhenge/django-silky/issues/4)) — Light, Dark, Midnight, and High Contrast themes selectable from a picker in the nav and on a redesigned settings page. All schemes share the same `--silk-*` token surface so component CSS works unchanged.
- **Analytics insights** — new insight cards on the dashboard surface notable patterns (slow endpoints, error spikes, N+1 candidates) alongside the existing charts.
- **Flat chart palettes + font-size tokens** — chart colours moved to a flat, vivid palette per scheme; font sizes centralised as CSS tokens (`--silk-fs-*`) so typography scales consistently.
- **Production/Stable classifier** — package now ships with the `Development Status :: 5 - Production/Stable` PyPI classifier.

### Bug Fixes

- **View filter uses checkboxes, not radios** — fixes a Chrome quirk where `onchange` on a radio group with the same value did not fire, leaving the filter visually selected but functionally inert.
- **`?view=` URL param now persists to session** — visiting `…/silk/requests/?view=foo` now saves a `ViewNameFilter` into the session so the filter bar reflects the active filter on the next pageview, instead of silently dropping it.
- **Scheme picker CSS scoped globally** — moved from `requests.scss` into `theme_toggle.scss` so it works on all pages, not just the requests list. Purple chart accent dropped from the dark scheme (poor contrast against `--silk-bg`).
- **Performance pill colours rebalanced** — perf palette and pill text colours adjusted for better legibility across all four schemes.

### CI / Tooling

- **Lean SQLite pytest workflow** — replaced the upstream tox matrix with a single `DB_ENGINE=sqlite3 pytest` job; runs in seconds instead of minutes.
- **Test dependencies completed** — `pytest-cov`, `factory-boy`, `freezegun`, `networkx`, `pydot`, `Pillow`, `autopep8` added as missing dev requirements.

### Documentation

- **README screenshots reorganised** — replaced numbered screenshots with named ones (`analytics-dashboard.png`, `requests-filter-bar.png`, etc.); added CI status, downloads, and PyPI keyword badges.

### Tests

- Test baseline: **277 passed, 1 skipped**.

---

## [1.0.6](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.0.6) (2026-04-06)

### Bug Fixes

- **N+1 filter button non-functional** ([#2](https://github.com/VaishnavGhenge/django-silky/issues/2)) — `silkToggleN1` was defined inside the IIFE in `requests.js` but never exported to `window`, making the inline `onclick` handler a no-op. Fixed by adding `window.silkToggleN1 = silkToggleN1` to the expose block.

---

## [1.0.5](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.0.5) (2026-03-26)

### Features

- **N+1 filter on request listing** — new "N+1 only" toggle button in the filter bar that shows only requests with potential N+1 SQL patterns (3+ structurally identical queries). Implemented as `NPlusOneFilter`, serialised/persisted in the session like all other filters.
- **Multi-select HTTP method filter** — method buttons now support multi-toggle (`MultiMethodFilter`). Backward-compatible with existing single-value sessions.
- **Multi-select status code filter** — replaced with a searchable multi-select dropdown showing coloured badges (`MultiStatusCodeFilter`). Backward-compatible.
- **Multi-select path filter** — replaced with a searchable multi-select dropdown (`MultiPathFilter`). Backward-compatible.
- **"Changes pending" indicator** — filter bar now shows a "Changes pending" label whenever a filter value is modified but not yet applied.
- **Syntax highlighting upgrade** — replaced highlight.js 8.x with 11.11.1; language hints on all code blocks (Python, SQL, JSON, Bash); light/dark theme awareness via CSS custom properties.
- **N+1 banner redesign** — expandable per-pattern rows with count badge, truncated SQL preview, total cost in ms, and lazy syntax highlighting on expand.
- **`silk_seed` management command** — populate realistic dev data (normal, N+1, error, slow-with-cProfile scenarios) for onboarding and UI development.

### Bug Fixes

- All bare `Model.objects.get()` in views replaced with `get_object_or_404`; stale/deleted UUIDs now return 404 instead of 500.
- `ProfilingDetailView` scoped to `request__pk` to prevent cross-request profile access.
- Curl code-gen crash fixed when query param values are non-string types.
- Active filter states now visible in dark mode (`--silk-action-bg` / `--silk-action-text` tokens).
- Hover contrast fixed for HEAD/OPTIONS method buttons.
- Number inputs highlight border on focus and when non-empty.

### Tests

- Added 29 new tests covering `MultiMethodFilter`, `MultiPathFilter`, `MultiStatusCodeFilter`, and `NPlusOneFilter` (unit + view-level).
- Test baseline: **277 passed, 1 skipped**.

---

## [1.0.4](https://github.com/VaishnavGhenge/django-silky/releases/tag/v1.0.4) (2026-02-19)

### Bug Fixes

- Chart accent colour now visible in dark mode.
- N+1 banner on the SQL queries page shows real SQL instead of placeholder text.

---

## [1.0.0 – 1.0.3](https://github.com/VaishnavGhenge/django-silky/releases)

See git history for changes in v1.0.0–v1.0.3.

---

<!-- ──────────────────────────────────────────────────────────────────────────
     Upstream django-silk changelog (jazzband/django-silk)
     Kept for reference only — upstream changes are not automatically included.
     ────────────────────────────────────────────────────────────────────────── -->

## Unreleased

**Maintenance and Cleanup:**

 - Switched to trusted publisher release process with Django Commons
 - Switch from Jazzband org to Django Commons


## [5.6.0](https://github.com/django-commons/django-silk/tree/5.6.0) (2026-09-11)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.5.2..5.6.0)

**Backwards incompatible:** `SILKY_IGNORE_PATHS` entries are now matched against
`request.path_info` instead of `request.path`.  For most deployments these are
identical and nothing changes.  If silk runs behind a front-end web server that
sets a `SCRIPT_NAME` prefix, and you worked around #349 by writing that prefix
into your `SILKY_IGNORE_PATHS` entries (e.g. `/some-prefix/healthz`), remove the
prefix (`/healthz`) or those paths will no longer be ignored.

**Fixes:**

 - Fix SILKY_IGNORE_PATHS matching when used with a SCRIPT_NAME prefix (#888) @agu2347
 - Fix false-positive migration for Request.prof_file (#906) @richardmilles
 - Fix PackageNotFoundError when determining __version__ (#911) @aoright

**Features/Enhancements:**

 - Add support for Django 6.1 (#893) @albertyw

**Maintenance and Cleanup:**

 - Drop support for EOL Django 4.2 and 5.1 (#891) @albertyw
 - Fix grammar and typos in middleware comments (#904) @aoright
 - Remove outdated compatibility logic for old versions of python/django (#902) @albertyw
 - Remove outdated settings.DEFAULT_FILE_STORAGE (#901) @albertyw


## [5.5.2](https://github.com/django-commons/django-silk/tree/5.5.2) (2026-08-11)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.5.0..5.5.2)

This is a re-release of 5.5.1 due to build/release issues.

This will be the final release to support Django 4.2 and Django 5.1.

**Fixes:**

 - Fix making a release build (#897) @albertyw

## [5.5.1](https://github.com/django-commons/django-silk/tree/5.5.1) (2026-08-01)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.5.0..5.5.1)

This will be the final release to support Django 4.2 and Django 5.1

**Fixes:**

 - Fix HTML in request_summary.html (#852) @JortRoelofs
 - Fix filtering for JS content (#868) @albertyw
 - Fix silk collector finalise raising TypeError when a "model" key is present in query dict (#872) @albertyw
 - Exclude NULL view_names from View filter dropdown (#882) @albertyw
 - Fix FiltersManager.get() raising AttributeError without session support (#887) @agu2347
 - Fix AttributeError generating curl command for non-string query params (#885) @agu2347

**Features/Enhancements:**

 - Add support for Python 3.15 (#892) @hugovk

**Maintenance and Cleanup:**

 - Fix test coverage flakiness (#850) @albertyw
 - Fix test project (#871) @VaishnavGhenge
 - Dependency updates

## [5.5.0](https://github.com/django-commons/django-silk/tree/5.5.0) (2026-03-06)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.4.3..5.5.0)

**Fixes:**
 - Fix context manager for `_process_response` (#827) @izabala033
 - Fix mouse event for sql navigation (#847) @albertyw

**Features/Enhancements:**

 - Add support for Django 6.0 (#836) @albertyw
 - Add support for Python 3.14 (#834) @albertyw
 - Get paginator limit from URL params (#646) @strig
 - Hide pagination when there's only one page (#844) @ShlomoCode

**Maintenance and Cleanup:**
 - Remove official support for Python 3.9 (#834) @albertyw
 - Dependency updates


## [5.4.3](https://github.com/django-commons/django-silk/tree/5.4.3) (2025-09-08)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.4.2..5.4.3)

**Fixes:**

 - Fix double EXPLAIN when calling explain on queryset (#654) @stereodamage
 - Fix serialization issues for binary and json fields (#821) @albertyw


## [5.4.2](https://github.com/django-commons/django-silk/tree/5.4.2) (2025-08-17)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.4.1..5.4.2)

**Fixes:**

 - Reverts #798 which causes issues when serializing JSONFields (#807) @albertyw
 - Also reverts #798 which has a race condition when modifying `execute_sql` (#816) @albertyw
 - Catch and ignore sql encoding errors (#810) @albertyw @bpascard

**Maintenance and Cleanup:**

 - Document that context_processors.request is required (#815) @albertyw
 - Fix documentation formatting (#810) @albertyw
 - Test refactors (#814) @albertyw


## [5.4.1](https://github.com/django-commons/django-silk/tree/5.4.1) (2025-08-10)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.4.0..5.4.1)

**Fixes:**

 - Fixes curl/client values rendering in request_detail (#797) @bcmyguest
 - Fix serialization of non-unicode binary data, add cleanup in middleware (#798) @glennmatthews
 - Make transactions target the DB alias selected by the router (#801) @OscarVanL

**Maintenance and Cleanup:**

 - Dependency updates
 - Documentation updates


## [5.4.0](https://github.com/django-commons/django-silk/tree/5.4.0) (2025-05-03)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.3.2..5.4.0)

**Note: this release removes support for Django 5.0**
**Note: this release removes autoformatting of python snippets; continue formatting by pip installing `django-silk[formatting]`**

**Features/Enhancements:**

 - Add support for Django 5.2 (#784) @albertyw
 - Support opening SQL details in a new window (#788) @joaopedroalbq
 - Avoid timeouts when deserializing large jsons (#768) @quertenmont
 - Make autopep8 optional (#782) @albertyw

**Fixes:**

 - Fix masking sensitive data when an empty `SILKY_SENSITIVE_KEYS` is provided (#777) @ahsanshafiq742

**Maintenance and Cleanup:**

 - Remove support for Django 5.0 (#783) @albertyw
 - Fix logger deprecations (#766) @rjdebastiani
 - Update dependencies and various autoupdate cleanups


## [5.3.2](https://github.com/django-commons/django-silk/tree/5.3.2) (2024-12-05)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.3.1..5.3.2)

**Fixes:**

 - Fix missing image from jQuery UI 1.13.2 (#757) @Tatsh

**Maintenance and Cleanup:**

 - Adds updated documentation on middleware ordering (#758) @SoyJoseC
 - Updated python dependencies (#761, #760) @albertyw


## [5.3.1](https://github.com/django-commons/django-silk/tree/5.3.1) (2024-11-08)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.3.0..5.3.1)

**Fixes:**

 - Fix missing jQuery UI images (#754) @Tatsh
 - Fix swallowing exceptions when processing response in silk middleware (#753) @albertyw


## [5.3.0](https://github.com/django-commons/django-silk/tree/5.3.0) (2024-10-25)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.2.0..5.3.0)

**Note: this release removes support for Django 3.2 and Python 3.8**

**Features/Enhancements:**

 - Support python 3.13 (#747)

**Fixes:**

 - Upgrade jQuery-UI to 1.13.2 to fix XSS vulnerability (#742)

**Maintenance and Cleanup:**

 - Remove Django 3.2 support (#736)
 - Drop support for python 3.8 (#749)
 - Update python dependencies (#748)


## [5.2.0](https://github.com/django-commons/django-silk/tree/5.2.0) (2024-08-17)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.1.0..5.2.0)

**Features/Enhancements:**

 - Support Django 5.1 (#734, #732) @albertyw

**Fixes:**

 - Fix when Session, Authentication or Message middleware are not present (#667) @mgaligniana
 - Update 'tables_involved' property to include tables from UPDATE operation (#717) @emregeldegul
 - Fix double-escaping of the curl and Python example code (#709) @SpecLad
 - Correct units in profiling and requests pages (#725) @ka28kumar

**Maintenance and Cleanup:**

 - Update python dependencies (#733) @albertyw
 - Refactor SQL query time calculation to use Django aggregation (#720) @beltagymohamed
 - Fix test failures on Windows (#707) @SpecLad
 - Update workflow actions (#700) @albertyw
 - Update test matrix to latest version of django, postgres, and mariadb #701) @albertyw


## [5.1.0](https://github.com/django-commons/django-silk/tree/5.1.0) (2023-12-30)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.0.4..5.1.0)

**Upgrading:**

This release includes [Fix deprecation warning for get_storage_class #669](https://github.com/django-commons/django-silk/pull/669)
which deprecates `SILKY_STORAGE_CLASS`.  Users should instead use the Django
`STORAGES` configuration.  See [README](https://github.com/albertyw/django-silk/blob/master/README.md#profiling)
and [Django documentation](https://docs.djangoproject.com/en/5.0/ref/settings/#std-setting-STORAGES)
for more information.

Also, for python 3.12, the `cProfile` stdlib library cannot be enabled multiple times concurrently.
Silk will therefore skip profiling if another profile is already enabled.


**Features/Enhancements:**

 - Allow option to delete profiles (#652) @viralj

**Fixes:**

 - Gracefully error out when there are concurrent profilers (#692) @albertyw
 - Always disable cProfile as part of cleanup (#699) @albertyw
 - Fix when Session, Authentication or Message middlewares are not present (#667) @mgaligniana

**Maintenance and Cleanup:**

 - Fix deprecation warning for get_storage_class (#669) @albertyw
 - Support Django 4.2 (#685) @albertyw
 - Support python 3.12 (#683) @albertyw
 - Support Django 5 (#686) @albertyw
 - Remove deprecated datetime.timezone.utc (#687) @albertyw
 - Derive version from importlib (#697) @robinchow

**Dependencies:**

 - Update python dependencies (#693) @albertyw


## [5.0.4](https://github.com/django-commons/django-silk/tree/5.0.4) (2023-09-17)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.0.3..5.0.4)

**Features/Enhancements:**

 - Handle case-insensitive sensitive headers (#674) @shtimn
 - Add a "pagetitle" block to Silky templates (#661) @vsajip
 - Allow to generate more informative profile file name (#638) @k4rl85

**Maintenance and Cleanup:**

 - Remove unsupported versions of Django and Python (#668) @albertyw
 - Outsource all inline scripts and styles (#635) @sgelis
 - Remove support for looking up headers on django &lt;3.2 (#643) @albertyw

**Dependencies:**

 - Update python dependencies (#677) @albertyw


## [5.0.3](https://github.com/django-commons/django-silk/tree/5.0.3) (2023-01-12)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.0.2..5.0.3)

**Fixes:**

 - #46 Retain ordering, view style and limit (#614)
 - #157 prevent encoding errors in params (#617)
 - #594 Silk fails on constraint check queries (#618) (Fixes compatibility with Django 4.1)

**Features/Enhancements:**

 - #132 Add action on sql query list (#611)
 - traceback only when needed (#387)

**Dependencies:**

 - #625 Drop dependency to jinja2


## [5.0.2](https://github.com/django-commons/django-silk/tree/5.0.2) (2022-10-12)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.0.1...5.0.2)

**Fixes:**

 - Multipart forms and RawPostDataException (#592)
 - Decrease unnecessary database hits (#587) (#588)

**Features/Enhancements:**

 - Remove unneeded pytz package (#603)
 - Use contextlib in test_profile_parser (#590)
 - Add support for storages, that don't implement full filesystem path (#596)


## [5.0.1](https://github.com/django-commons/django-silk/tree/5.0.1) (2022-07-03)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/5.0.0...5.0.1)

**Fixes:**

 - Add jquery UI 1.13.1 images and fix collectstatic (#576)


## [5.0.0](https://github.com/django-commons/django-silk/tree/5.0.0) (2022-06-20)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/4.4.0...5.0.0)

**Features/Enhancements:**

- Drop support for Django 2.2 (EOL) (#567)
- Added silk_request_garbage_collect command for out-of-band garbage collection. (#541)


## [4.4.1](https://github.com/django-commons/django-silk/tree/4.4.1) (2022-07-03)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/4.4.0...4.4.1)

**Fixes:**

 - Add jquery UI 1.13.1 images and fix collectstatic (#576)


## [4.4.0](https://github.com/django-commons/django-silk/tree/4.4.0) (2022-06-20)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/4.3.0...4.4.0)

**Features/Enhancements:**

- Switch 'Apply' and 'Clear all filters' ordering
- Make filters on Requests tab more visible
- Add small margin for filter selects
- Add 'Clear all filters' button
- Add message when there are no requests to display
- Making the error logging more accurate and explicit
- Fixing #530 - Adding support for SILKY_EXPLAIN_FLAGS

**Maintenance and Cleanup:**

- Remove unused js compilation pipeline (#561)
- Fix pre-commit-config

**Dependencies:**

- Update jquery to 3.6.0 and jquery-ui to 1.13.1 [#508]
- [pre-commit.ci] pre-commit autoupdate (#560, #571)
- Add django-upgrade to pre-commit hooks (#566)

**Moved to 5.0.0**

- Drop support for Django 2.2 (EOL) (#567)


## [4.3.0](https://github.com/django-commons/django-silk/tree/4.3.0) (2022-03-01)
:release-by: Albert Wang (@albertyw)
[Full Changelog](https://github.com/django-commons/django-silk/compare/4.2.0...4.3.0)

**Fixes:**

- Use correct db in a multi db setup (https://github.com/django-commons/django-silk/issues/522)

**Dependencies:**

- Drop support for Python 3.6
- Add Python 3.10 compatibility
- Add Django 4.0 to tox.ini
- Update django version (#544)
- Django main (#528)
- Remove unneeded dependency Pygments

**Maintenance and Cleanup:**

- Jazzband: Created local 'CODE_OF_CONDUCT.md' from remote 'CODE_OF_CONDUCT.md'
- fix installation instructions in README
- Replace assertDictContainsSubset (#536)
- Fix issue avoid-misusing-assert-true found at https://codereview.doctor (#550)
- pre-commit autoupdate

## [4.2.0](https://github.com/django-commons/django-silk/tree/4.2.0) (2021-23-10)
:release-by: Asif Saif Uddin (@auvipy)
[Full Changelog](https://github.com/django-commons/django-silk/compare/4.1.0...4.2.0)
- #427 Passed wsgi request to SILKY_PYTHON_PROFILER_FUNC
- Added Django 3.1 & 3.2 to test matrix
- Replace url with re_path for Django 4.0
- Move CI to GitHub Actions. [\#460](https://github.com/django-commons/django-silk/pull/432) ([jezdez](https://github.com/jezdez))
- Do not crash when silk app is not included in urls
- Add the SILKY_JSON_ENSURE_ASCII configuration item to support Chinese
- Add row view for requests page (#440)
- RequestModelFactory: fallback if request body too large, fix #162 (#451)
- Add query execution plan to sql_detail (#452)
- Add Python 3.9 compatibility (#404)
- Replace re_path with path
- Fix transaction error for mysql
- parse query when count joins to match only Keyword
- fix: DB connection to ClearDB when multiple databases
- fix: DataCollector sql_queries model not found on filter(request=self.request)
- Generate missing row.css from sass
- Filter null values from most time overall summary
- Ensure sorting between longest requests
- Filter null values from most db time summary
- Ensure sorting between most db time requests
- Temporary fix for testing Django 2.2
- Fix egg metadata error
- Fixed a bug that the profile tab could not be opened when the source code contains japanese
- fix incorrectly made decorator
- Ensure sorting between most db queries requests
- Add tests that access the actual DB (#493)
- remove python 2 style codes from across the codebase
- Fix broken test on Windows 10 (SQLite) (#504)
- Remove Make Migrations (#503)
- Add Python 3.10 compatibility (#527)


## [4.1.0](https://github.com/django-commons/django-silk/tree/4.1.0) (2020-08-07)

[Full Changelog](https://github.com/django-commons/django-silk/compare/4.0.1...4.1.0)


**New features/Implemented enhancements:**

- Make compatible with Django 3.1 [\#432](https://github.com/django-commons/django-silk/pull/432) ([Tirzono](https://github.com/Tirzono))


**Fixed bugs:**

- Capture entire key name during cleansing in \_mask\_credentials [\#414](https://github.com/django-commons/django-silk/pull/414) ([ThePumpingLemma](https://github.com/ThePumpingLemma))
- Clear DB error when configuring silk to use a non-' default' database [\#417](https://github.com/django-commons/django-silk/pull/417) ([eshxcmhk](https://github.com/eshxcmhk))
- Fix force\_text RemovedInDjango40Warning [\#422](https://github.com/django-commons/django-silk/pull/422) ([justinmayhew](https://github.com/justinmayhew))


**Closed issues:**

- \_mask\_credentials uses UGC in a regex substitution [\#410](https://github.com/django-commons/django-silk/issues/410) ([barm](https://github.com/barm))
- Django Silk is not compatible with Django 3.1: EmptyResultSet is removed in Django 3.1 [\#431](https://github.com/django-commons/django-silk/issues/431) ([Tirzono](https://github.com/Tirzono))


**Merged pull requests:**

- Wrap re.sub() in try-except [\#412](https://github.com/django-commons/django-silk/pull/412) ([bambookchos](https://github.com/bambookchos))
- Replace the call to re.findall with re.sub in \_mask\_credentials so matched values are not treated as regex patterns [\#413](https://github.com/django-commons/django-silk/pull/413) ([ThePumpingLemma](https://github.com/ThePumpingLemma))
- Capture entire key name during cleansing in \_mask\_credentials [\#414](https://github.com/django-commons/django-silk/pull/414) ([ThePumpingLemma](https://github.com/ThePumpingLemma))
- Clear DB error when configuring silk to use a non-' default' database [\#417](https://github.com/django-commons/django-silk/pull/417) ([eshxcmhk](https://github.com/eshxcmhk))
- Fix force\_text RemovedInDjango40Warning [\#422](https://github.com/django-commons/django-silk/pull/422) ([justinmayhew](https://github.com/justinmayhew))
- Make compatible with Django 3.1 [\#432](https://github.com/django-commons/django-silk/pull/432) ([Tirzono](https://github.com/Tirzono))
- Update README.md django-silk is tested with Django 3.1 [\#433](https://github.com/django-commons/django-silk/pull/433) ([Tirzono](https://github.com/Tirzono))


## [4.0.1](https://github.com/django-commons/django-silk/tree/4.0.1) (2020-03-12)

[Full Changelog](https://github.com/django-commons/django-silk/compare/4.0.0...4.0.1)


**New features/Implemented enhancements:**

- Restructured clear db HTML [\#399](https://github.com/django-commons/django-silk/pull/399) ([nasirhjafri](https://github.com/nasirhjafri))
- JS workflow cleanup [\#397](https://github.com/django-commons/django-silk/pull/397) ([nasirhjafri](https://github.com/nasirhjafri))
- Refactor QA setup [\#393](https://github.com/django-commons/django-silk/pull/393) ([aleksihakli](https://github.com/aleksihakli))


**Fixed bugs:**

- docs: Fix simple typo, tracebackk -> traceback [\#406](https://github.com/django-commons/django-silk/pull/406) ([timgates42](https://github.com/timgates42))
- Clear DB page doesn't work with PostgreSQL and SQLite [\#396](https://github.com/django-commons/django-silk/pull/396) ([nasirhjafri](https://github.com/nasirhjafri))


**Closed issues:**

- The "Clear DB" page doesn't work with PostgreSQL [\#395](https://github.com/django-commons/django-silk/issues/395) ([Ikalou](https://github.com/Ikalou))


**Merged pull requests:**

- docs: Fix simple typo, tracebackk -> traceback [\#406](https://github.com/django-commons/django-silk/pull/406) ([timgates42](https://github.com/timgates42))
- Restructured clear db HTML [\#399](https://github.com/django-commons/django-silk/pull/399) ([nasirhjafri](https://github.com/nasirhjafri))
- JS workflow cleanup [\#397](https://github.com/django-commons/django-silk/pull/397) ([nasirhjafri](https://github.com/nasirhjafri))
- Clear DB page doesn't work with PostgreSQL and SQLite [\#396](https://github.com/django-commons/django-silk/pull/396) ([nasirhjafri](https://github.com/nasirhjafri))
- Refactor QA setup [\#393](https://github.com/django-commons/django-silk/pull/393) ([aleksihakli](https://github.com/aleksihakli))


## [4.0.0](https://github.com/django-commons/django-silk/tree/4.0.0) (2020-01-09)

[Full Changelog](https://github.com/django-commons/django-silk/compare/3.0.4...4.0.0)

**New features/Implemented enhancements:**

- Ability to clean up all requests/queries [\#368](https://github.com/django-commons/django-silk/pull/368) ([nasirhjafri](https://github.com/nasirhjafri))
- Used bulk_create to save number of queries [\#370](https://github.com/django-commons/django-silk/pull/370) ([nasirhjafri](https://github.com/nasirhjafri))
- Dropped Python 2 and 3.4 support [\#380](https://github.com/django-commons/django-silk/pull/380) ([munza](https://github.com/munza))
- Added Python 3.8 support [\#380](https://github.com/django-commons/django-silk/pull/380) ([nasirhjafri](https://github.com/nasirhjafri))
- Removed django<2.2 support and added django 3.0 support [\#385](https://github.com/django-commons/django-silk/pull/385) ([nasirhjafri](https://github.com/nasirhjafri))
- Add function support for enabling profiling [\#391](https://github.com/django-commons/django-silk/pull/391) ([tredzko](https://github.com/tredzko))

**Fixed bugs:**

- Mask authorization header [\#376](https://github.com/django-commons/django-silk/pull/376) ([StefanMich](https://github.com/StefanMich))

**Closed issues:**

- Ability to clean up all requests/queries [\#365](https://github.com/django-commons/django-silk/issues/365)
- Use bulk_create to save number of queries [\#369](https://github.com/django-commons/django-silk/issues/369)
- Headers are not sanitized [\#375](https://github.com/django-commons/django-silk/issues/375)
- Django 3 support [\#382](https://github.com/django-commons/django-silk/issues/382)
- Support functional cProfile enable [\#390](https://github.com/django-commons/django-silk/issues/390)


**Merged pull requests:**

- Mask authorization header [\#376](https://github.com/django-commons/django-silk/pull/376) ([StefanMich](https://github.com/StefanMich))
- Ability to clean up all requests/queries [\#368](https://github.com/django-commons/django-silk/pull/368) ([nasirhjafri](https://github.com/nasirhjafri))
- Used bulk_create to save number of queries [\#370](https://github.com/django-commons/django-silk/pull/370) ([nasirhjafri](https://github.com/nasirhjafri))
- Dropped Python 2 and 3.4 support [\#380](https://github.com/django-commons/django-silk/pull/380) ([munza](https://github.com/munza))
- Added Python 3.8 support [\#380](https://github.com/django-commons/django-silk/pull/380) ([nasirhjafri](https://github.com/nasirhjafri))
- Removed django<2.2 support and added django 3.0 support [\#385](https://github.com/django-commons/django-silk/pull/385) ([nasirhjafri](https://github.com/nasirhjafri))
- Add function support for enabling profiling [\#391](https://github.com/django-commons/django-silk/pull/391) ([tredzko](https://github.com/tredzko))


## [3.0.4](https://github.com/django-commons/django-silk/tree/3.0.4) (2019-08-12)

[Full Changelog](https://github.com/django-commons/django-silk/compare/3.0.2...3.0.4)

**Implemented enhancements:**

- templates: limit select width to its container one [\#351](https://github.com/django-commons/django-silk/pull/351) ([xrmx](https://github.com/xrmx))
- Clean up RemovedInDjango30Warning with {% load staticfiles %} [\#353](https://github.com/django-commons/django-silk/pull/353) ([devmonkey22](https://github.com/devmonkey22))
- Simplify pattern masking and handle dicts [\#355](https://github.com/django-commons/django-silk/pull/355) ([Chris7](https://github.com/Chris7))

**Fixed bugs:**

- Fix masking sensitive data in batch JSON request [\#342](https://github.com/django-commons/django-silk/pull/342) ([nikolaik](https://github.com/nikolaik))
- Fix project url on PyPi [\#343](https://github.com/django-commons/django-silk/pull/343) ([luzfcb](https://github.com/luzfcb))

**Closed issues:**

- Clean up RemovedInDjango30Warning warning re `load staticfiles` in Django 2.1+ [\#352](https://github.com/django-commons/django-silk/issues/352)

**Merged pull requests:**

- Fix masking sensitive data in batch JSON request [\#342](https://github.com/django-commons/django-silk/pull/342) ([nikolaik](https://github.com/nikolaik))
- Fix project url on PyPi [\#343](https://github.com/django-commons/django-silk/pull/343) ([luzfcb](https://github.com/luzfcb))
- templates: limit select width to its container one [\#351](https://github.com/django-commons/django-silk/pull/351) ([xrmx](https://github.com/xrmx))
- Clean up RemovedInDjango30Warning with {% load staticfiles %} [\#353](https://github.com/django-commons/django-silk/pull/353) ([devmonkey22](https://github.com/devmonkey22))
- Simplify pattern masking and handle dicts [\#355](https://github.com/django-commons/django-silk/pull/355) ([Chris7](https://github.com/Chris7))


## [3.0.2](https://github.com/django-commons/django-silk/tree/3.0.2) (2019-04-23)

[Full Changelog](https://github.com/django-commons/django-silk/compare/3.0.1...3.0.2)

**Implemented enhancements:**

- Add testing support for django 2.2 [\#340](https://github.com/django-commons/django-silk/pull/340) ([mbeacom](https://github.com/mbeacom))
- SILKY\_MIDDLEWARE\_CLASS option [\#334](https://github.com/django-commons/django-silk/pull/334) ([vartagg](https://github.com/vartagg))

**Fixed bugs:**

- Long url path causes Http 500 [\#312](https://github.com/django-commons/django-silk/issues/312)

**Closed issues:**

- Permission checking is skipped due to order of silk\_profile decorator [\#336](https://github.com/django-commons/django-silk/issues/336)
- Support gprof2dot 2017.09.19 [\#332](https://github.com/django-commons/django-silk/issues/332)
- Duplicate \#310 [\#328](https://github.com/django-commons/django-silk/issues/328)
- Profiling management commands [\#327](https://github.com/django-commons/django-silk/issues/327)
- NoReverseMatch at /cart/detail/ Reverse for 'cart\_add' with arguments not found. [\#324](https://github.com/django-commons/django-silk/issues/324)
- Request body sanitization [\#305](https://github.com/django-commons/django-silk/issues/305)
- How to profile middleware? [\#303](https://github.com/django-commons/django-silk/issues/303)
- Disabling Silk for specific URLs [\#292](https://github.com/django-commons/django-silk/issues/292)
- silk\_clear\_request\_log fails on Postgres [\#290](https://github.com/django-commons/django-silk/issues/290)
- silk profile is not work, with dango-version 2.0.2 and django-silk version 2.0.0 [\#277](https://github.com/django-commons/django-silk/issues/277)
- DataError: value too long for type character varying\(190\) [\#179](https://github.com/django-commons/django-silk/issues/179)

**Merged pull requests:**

- Update gprof2dot requirement [\#333](https://github.com/django-commons/django-silk/pull/333) ([Regzon](https://github.com/Regzon))
- Make Request.garbage\_collect cheaper [\#331](https://github.com/django-commons/django-silk/pull/331) ([xrmx](https://github.com/xrmx))
- Sort view filters values [\#330](https://github.com/django-commons/django-silk/pull/330) ([xrmx](https://github.com/xrmx))
- Update Travis CI matrix [\#326](https://github.com/django-commons/django-silk/pull/326) ([kevin-brown](https://github.com/kevin-brown))
- Fix unit for max response body size in readme [\#325](https://github.com/django-commons/django-silk/pull/325) ([st4lk](https://github.com/st4lk))
- Mask sensitive data [\#322](https://github.com/django-commons/django-silk/pull/322) ([egichuri](https://github.com/egichuri))
- Disclose security issues [\#321](https://github.com/django-commons/django-silk/pull/321) ([acu192](https://github.com/acu192))
- If there is no DataCollector\(\).request then don't wrap sql queries [\#320](https://github.com/django-commons/django-silk/pull/320) ([rwlogel](https://github.com/rwlogel))
- Prevent path or view\_name being longer than 190 characters [\#314](https://github.com/django-commons/django-silk/pull/314) ([smaccona](https://github.com/smaccona))
- Disable postgres USER triggers [\#299](https://github.com/django-commons/django-silk/pull/299) ([gforcada](https://github.com/gforcada))
- Fix \#297 remove explicit byte string from migration 0003 [\#298](https://github.com/django-commons/django-silk/pull/298) ([florianm](https://github.com/florianm))
- Modernize middleware [\#296](https://github.com/django-commons/django-silk/pull/296) ([gforcada](https://github.com/gforcada))
- Added a simple view in request detail context allowing to get python profile [\#295](https://github.com/django-commons/django-silk/pull/295) ([laurentb2](https://github.com/laurentb2))

## [3.0.1](https://github.com/django-commons/django-silk/tree/3.0.1) (2018-07-03)
[Full Changelog](https://github.com/django-commons/django-silk/compare/3.0.0...3.0.1)

**Closed issues:**

- ProgrammingError raised from silk\_clear\_request\_log [\#293](https://github.com/django-commons/django-silk/issues/293)
- Make a new release of django-silk [\#282](https://github.com/django-commons/django-silk/issues/282)

**Merged pull requests:**

- \#290 Fix silk\_clear\_request\_log errors on Postgres [\#291](https://github.com/django-commons/django-silk/pull/291) ([devmonkey22](https://github.com/devmonkey22))

## [3.0.0](https://github.com/django-commons/django-silk/tree/3.0.0) (2018-05-15)
[Full Changelog](https://github.com/django-commons/django-silk/compare/2.0.0...3.0.0)

**Implemented enhancements:**

- Limiting request/response data don't available in pypi version  [\#218](https://github.com/django-commons/django-silk/issues/218)

**Fixed bugs:**

- silk\_clear\_request\_log taking longer than 30 minutes [\#239](https://github.com/django-commons/django-silk/issues/239)

**Closed issues:**

- Meta profiling does not work with Django 2.0 and higher [\#274](https://github.com/django-commons/django-silk/issues/274)
- Force opening a new window for SQL queries is very annoying [\#271](https://github.com/django-commons/django-silk/issues/271)
- DB Deadlock when stress testing with silk [\#265](https://github.com/django-commons/django-silk/issues/265)
- proplem with propagating code to pypi  [\#264](https://github.com/django-commons/django-silk/issues/264)
- PSA: Cleanup silk\_requests before updating to 1.1.0 [\#261](https://github.com/django-commons/django-silk/issues/261)
- Release 2.0.0 [\#259](https://github.com/django-commons/django-silk/issues/259)

**Merged pull requests:**

- Remove gitter links [\#285](https://github.com/django-commons/django-silk/pull/285) ([albertyw](https://github.com/albertyw))
- Release 3.0.0 [\#283](https://github.com/django-commons/django-silk/pull/283) ([albertyw](https://github.com/albertyw))
- Fix garbage collection logic for small tables [\#280](https://github.com/django-commons/django-silk/pull/280) ([albertyw](https://github.com/albertyw))
- Fix view name [\#278](https://github.com/django-commons/django-silk/pull/278) ([drppi44](https://github.com/drppi44))
- Revert "Opening sql queries in new tab is very useful" [\#276](https://github.com/django-commons/django-silk/pull/276) ([albertyw](https://github.com/albertyw))
- Fix issue \#274 [\#275](https://github.com/django-commons/django-silk/pull/275) ([MKolman](https://github.com/MKolman))
- Truncate tables when running silk\_clear\_request\_log [\#270](https://github.com/django-commons/django-silk/pull/270) ([albertyw](https://github.com/albertyw))
- Makes example\_app.models.Product.photo.upload\_to a string instead of bytes [\#268](https://github.com/django-commons/django-silk/pull/268) ([vbawa](https://github.com/vbawa))
- Make garbage collection filter more efficient [\#267](https://github.com/django-commons/django-silk/pull/267) ([albertyw](https://github.com/albertyw))
-  Drop support for Django \< 1.11 and remove workarounds [\#266](https://github.com/django-commons/django-silk/pull/266) ([jdufresne](https://github.com/jdufresne))

## [2.0.0](https://github.com/django-commons/django-silk/tree/2.0.0) (2018-01-16)
[Full Changelog](https://github.com/django-commons/django-silk/compare/1.1.0...2.0.0)

**Fixed bugs:**

- Links for Readme.md not working. [\#250](https://github.com/django-commons/django-silk/issues/250)

**Closed issues:**

- pypi version [\#252](https://github.com/django-commons/django-silk/issues/252)
- Remove support for django 1.7 [\#247](https://github.com/django-commons/django-silk/issues/247)
- migrations/0005\_increase\_request\_prof\_file\_length.py does not match code [\#244](https://github.com/django-commons/django-silk/issues/244)
- Excessive number of queries in class method profile [\#240](https://github.com/django-commons/django-silk/issues/240)
- Django 2.0 support [\#229](https://github.com/django-commons/django-silk/issues/229)
- Create new release of silk [\#187](https://github.com/django-commons/django-silk/issues/187)

**Merged pull requests:**

- Release 2.0.0 [\#260](https://github.com/django-commons/django-silk/pull/260) ([albertyw](https://github.com/albertyw))
- function declaration fix [\#254](https://github.com/django-commons/django-silk/pull/254) ([Yolley](https://github.com/Yolley))
- Opening sql queries in new tab is very useful [\#253](https://github.com/django-commons/django-silk/pull/253) ([lokeshatbigbasket](https://github.com/lokeshatbigbasket))
- Use force\_text in ResponseModelFactory to avoid b' prefix in django 2 [\#251](https://github.com/django-commons/django-silk/pull/251) ([aadu](https://github.com/aadu))
- Remove django support 1.7 [\#249](https://github.com/django-commons/django-silk/pull/249) ([albertyw](https://github.com/albertyw))
- Remove django 1.6 references [\#248](https://github.com/django-commons/django-silk/pull/248) ([albertyw](https://github.com/albertyw))
- Update development status and python support to package classifiers [\#246](https://github.com/django-commons/django-silk/pull/246) ([albertyw](https://github.com/albertyw))
- fix migration for request.prof\_file field [\#245](https://github.com/django-commons/django-silk/pull/245) ([dennybiasiolli](https://github.com/dennybiasiolli))
- fix alternative github tags installation url [\#243](https://github.com/django-commons/django-silk/pull/243) ([dennybiasiolli](https://github.com/dennybiasiolli))

## [1.1.0](https://github.com/django-commons/django-silk/tree/1.1.0) (2017-12-27)
[Full Changelog](https://github.com/django-commons/django-silk/compare/1.0.0...1.1.0)

**Implemented enhancements:**

- RemovedInDjango20Warning: on\_delete will be a required arg for OneToOneField in Django 2.0. [\#183](https://github.com/django-commons/django-silk/issues/183)
- README missing info about how to import decorator [\#180](https://github.com/django-commons/django-silk/issues/180)
- Use redis for backend [\#163](https://github.com/django-commons/django-silk/issues/163)
- Difficult to install on windows: Needs wheels. [\#149](https://github.com/django-commons/django-silk/issues/149)
- Organise cProfile output as a sortable, more organised table. [\#33](https://github.com/django-commons/django-silk/issues/33)

**Closed issues:**

- Silk is incompatible with django-fullclean [\#219](https://github.com/django-commons/django-silk/issues/219)
- The dashboard shows views with no queries as most time taken in database [\#217](https://github.com/django-commons/django-silk/issues/217)
- No end\_time for any captured request [\#213](https://github.com/django-commons/django-silk/issues/213)
- Bad alignment in profile table [\#206](https://github.com/django-commons/django-silk/issues/206)
- Visualization not visible [\#205](https://github.com/django-commons/django-silk/issues/205)
- Storage class as a setting [\#202](https://github.com/django-commons/django-silk/issues/202)
- Consider moving project to jazzband [\#184](https://github.com/django-commons/django-silk/issues/184)
- Request detail page never loads [\#175](https://github.com/django-commons/django-silk/issues/175)
- Number of queries and time showing as 0 [\#174](https://github.com/django-commons/django-silk/issues/174)
- NameError: name 'silk\_profile' is not defined [\#172](https://github.com/django-commons/django-silk/issues/172)
- Query time-outs [\#158](https://github.com/django-commons/django-silk/issues/158)

**Merged pull requests:**

- Release 1.1.0 [\#242](https://github.com/django-commons/django-silk/pull/242) ([albertyw](https://github.com/albertyw))
- Update package versions for test project [\#241](https://github.com/django-commons/django-silk/pull/241) ([albertyw](https://github.com/albertyw))
- Return immediately [\#235](https://github.com/django-commons/django-silk/pull/235) ([Stranger6667](https://github.com/Stranger6667))
- Fix missing db\_time field [\#234](https://github.com/django-commons/django-silk/pull/234) ([albertyw](https://github.com/albertyw))
- Test django 2 in travis [\#233](https://github.com/django-commons/django-silk/pull/233) ([albertyw](https://github.com/albertyw))
- Lint silk directory and fix a python 3 blocker [\#232](https://github.com/django-commons/django-silk/pull/232) ([albertyw](https://github.com/albertyw))
- Fix flaky test by rounding off floats [\#231](https://github.com/django-commons/django-silk/pull/231) ([albertyw](https://github.com/albertyw))
- Fix github silk links to point to jazzband [\#230](https://github.com/django-commons/django-silk/pull/230) ([albertyw](https://github.com/albertyw))
- Update docs to clarify how to install the middleware [\#228](https://github.com/django-commons/django-silk/pull/228) ([albertyw](https://github.com/albertyw))
- Fix Django 2 deprecations [\#227](https://github.com/django-commons/django-silk/pull/227) ([albertyw](https://github.com/albertyw))
- Add extra documentation covering environment variables and running tests [\#226](https://github.com/django-commons/django-silk/pull/226) ([richardnias](https://github.com/richardnias))
- Filter out views that took no time in the database for the most time … [\#225](https://github.com/django-commons/django-silk/pull/225) ([hvdklauw](https://github.com/hvdklauw))
- Removed typo errors and fixed contractions [\#222](https://github.com/django-commons/django-silk/pull/222) ([basifat](https://github.com/basifat))
- gprof2dot had a breaking change in 2017.09.19 [\#221](https://github.com/django-commons/django-silk/pull/221) ([richardnias](https://github.com/richardnias))
- Allow prof\_file to be blank, not null [\#220](https://github.com/django-commons/django-silk/pull/220) ([richardnias](https://github.com/richardnias))
- Changed the theme of gprof2dot output to be more inline with rest of silk design [\#210](https://github.com/django-commons/django-silk/pull/210) ([danielbradburn](https://github.com/danielbradburn))
- configurable storage class [\#204](https://github.com/django-commons/django-silk/pull/204) ([smcoll](https://github.com/smcoll))
- increase Request.prof\_file max\_length to 300 [\#203](https://github.com/django-commons/django-silk/pull/203) ([smcoll](https://github.com/smcoll))
- \#33 organise cprofile output as a sortable table [\#200](https://github.com/django-commons/django-silk/pull/200) ([danielbradburn](https://github.com/danielbradburn))
- left align pre tag text [\#199](https://github.com/django-commons/django-silk/pull/199) ([smcoll](https://github.com/smcoll))
- add .venv\* to .gitignore [\#198](https://github.com/django-commons/django-silk/pull/198) ([danielbradburn](https://github.com/danielbradburn))
- Add missing gprof2dot to setup.py [\#197](https://github.com/django-commons/django-silk/pull/197) ([danielbradburn](https://github.com/danielbradburn))
- README changes for visualisation and sql summary table sorting [\#195](https://github.com/django-commons/django-silk/pull/195) ([danielbradburn](https://github.com/danielbradburn))
- Added UI element to filter requests by http verb [\#194](https://github.com/django-commons/django-silk/pull/194) ([danielbradburn](https://github.com/danielbradburn))
- Sortable sql table [\#193](https://github.com/django-commons/django-silk/pull/193) ([danielbradburn](https://github.com/danielbradburn))
- Visualize profile result [\#192](https://github.com/django-commons/django-silk/pull/192) ([danielbradburn](https://github.com/danielbradburn))
- Added status code filter [\#191](https://github.com/django-commons/django-silk/pull/191) ([danielbradburn](https://github.com/danielbradburn))
- Set jazzband to limit the number of rows of request/response data [\#190](https://github.com/django-commons/django-silk/pull/190) ([albertyw](https://github.com/albertyw))
- Add python 3.6 to travis config [\#189](https://github.com/django-commons/django-silk/pull/189) ([albertyw](https://github.com/albertyw))
- Add explicit on\_delete to foreign key and one to one relationships [\#188](https://github.com/django-commons/django-silk/pull/188) ([albertyw](https://github.com/albertyw))
- Replace django-silk organization with jazzband [\#186](https://github.com/django-commons/django-silk/pull/186) ([albertyw](https://github.com/albertyw))
- Jazzband migration [\#185](https://github.com/django-commons/django-silk/pull/185) ([mtford90](https://github.com/mtford90))
- Deprecation: update to warning [\#177](https://github.com/django-commons/django-silk/pull/177) ([lammertw](https://github.com/lammertw))
- Add text-align property to pyprofile class for readability [\#176](https://github.com/django-commons/django-silk/pull/176) ([jeffreyckchau](https://github.com/jeffreyckchau))
- Mention collectstatic [\#173](https://github.com/django-commons/django-silk/pull/173) ([goetzk](https://github.com/goetzk))

## [1.0.0](https://github.com/django-commons/django-silk/tree/1.0.0) (2017-03-25)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.7.3...1.0.0)

**Fixed bugs:**

- Silk shows 0 time for all requests? [\#161](https://github.com/django-commons/django-silk/issues/161)
- Failed to install index for silk.Request model: \(1071, 'Specified key was too long; max key length is 767 bytes'\) [\#38](https://github.com/django-commons/django-silk/issues/38)
- IntegrityError: duplicate key value violates unique constraint "silk\_response\_request\_id\_key" [\#26](https://github.com/django-commons/django-silk/issues/26)

**Closed issues:**

- There is no reference to download a profile [\#170](https://github.com/django-commons/django-silk/issues/170)
- Build fails occasionally due to "missing manage.py" [\#32](https://github.com/django-commons/django-silk/issues/32)

**Merged pull requests:**

- Fixes \#170 [\#171](https://github.com/django-commons/django-silk/pull/171) ([perdy](https://github.com/perdy))
- Wheel support [\#168](https://github.com/django-commons/django-silk/pull/168) ([auvipy](https://github.com/auvipy))
- Improved MySQL support [\#167](https://github.com/django-commons/django-silk/pull/167) ([smaccona](https://github.com/smaccona))
- some style improvements [\#166](https://github.com/django-commons/django-silk/pull/166) ([auvipy](https://github.com/auvipy))
- Update travis matrix and requirments dependencies versions [\#165](https://github.com/django-commons/django-silk/pull/165) ([auvipy](https://github.com/auvipy))
- Fixes \#161 [\#164](https://github.com/django-commons/django-silk/pull/164) ([perdy](https://github.com/perdy))

## [0.7.3](https://github.com/django-commons/django-silk/tree/0.7.3) (2017-02-13)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.7.2...0.7.3)

**Fixed bugs:**

- Profiling files get copied into MEDIA\_ROOT [\#151](https://github.com/django-commons/django-silk/issues/151)
- Bad requirements for postgres based installations [\#142](https://github.com/django-commons/django-silk/issues/142)

**Closed issues:**

- Middleware setting in Django 1.10 [\#159](https://github.com/django-commons/django-silk/issues/159)
- When installing silk asking for mysql library. But I'm using postgresql. [\#150](https://github.com/django-commons/django-silk/issues/150)
- No Silk profiling was performed for this request. Use the silk\_profile decorator/context manager to do so. [\#147](https://github.com/django-commons/django-silk/issues/147)
- ProgrammingError on postgresql [\#146](https://github.com/django-commons/django-silk/issues/146)
- \[Error\]\[Bug\]adding silk middleware in MIDDLEWARE causes ImportError [\#108](https://github.com/django-commons/django-silk/issues/108)

**Merged pull requests:**

- Update middleware setting for Django \>= 1.10 [\#160](https://github.com/django-commons/django-silk/pull/160) ([ukjin1192](https://github.com/ukjin1192))
- Add favorite icons [\#156](https://github.com/django-commons/django-silk/pull/156) ([phuong](https://github.com/phuong))
- Bugfix for issue \#153 [\#155](https://github.com/django-commons/django-silk/pull/155) ([Drache91](https://github.com/Drache91))
- Improve profile storage [\#152](https://github.com/django-commons/django-silk/pull/152) ([r3m0t](https://github.com/r3m0t))

## [0.7.2](https://github.com/django-commons/django-silk/tree/0.7.2) (2016-12-03)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.7.1...0.7.2)

**Closed issues:**

- Pypi version upload [\#141](https://github.com/django-commons/django-silk/issues/141)

**Merged pull requests:**

- Allow using Django 1.10 MIDDLEWARE setting instead of MIDDLEWARE\_CLASSES [\#148](https://github.com/django-commons/django-silk/pull/148) ([lockie](https://github.com/lockie))
- Travis config to test on the different django database backends. [\#145](https://github.com/django-commons/django-silk/pull/145) ([mattjegan](https://github.com/mattjegan))
- Updates exception handling to use Django DatabaseError class [\#144](https://github.com/django-commons/django-silk/pull/144) ([hanleyhansen](https://github.com/hanleyhansen))
- Fix for byte string incompatibility in ResponseModelFactory.body\(\) on py3 [\#143](https://github.com/django-commons/django-silk/pull/143) ([aljp](https://github.com/aljp))

## [0.7.1](https://github.com/django-commons/django-silk/tree/0.7.1) (2016-10-01)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.7.0...0.7.1)

**Merged pull requests:**

- Operational Error When Silk Is Used On Big SQL Queries [\#140](https://github.com/django-commons/django-silk/pull/140) ([hanleyhansen](https://github.com/hanleyhansen))

## [0.7.0](https://github.com/django-commons/django-silk/tree/0.7.0) (2016-09-21)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.6.2...0.7.0)

**Implemented enhancements:**

- Select a path to save profiling files [\#131](https://github.com/django-commons/django-silk/issues/131)

**Merged pull requests:**

- Remove trailing slashes in MANIFEST.in [\#139](https://github.com/django-commons/django-silk/pull/139) ([leifdenby](https://github.com/leifdenby))
- Django 1.10 compatibility [\#138](https://github.com/django-commons/django-silk/pull/138) ([shanx](https://github.com/shanx))
- Swap imports to avoid emitting warnings [\#136](https://github.com/django-commons/django-silk/pull/136) ([blag](https://github.com/blag))
- Profiler files path configurable [\#135](https://github.com/django-commons/django-silk/pull/135) ([javaguirre](https://github.com/javaguirre))
- Fix ignored content body [\#134](https://github.com/django-commons/django-silk/pull/134) ([aehlke](https://github.com/aehlke))
- Namespaced loggers [\#133](https://github.com/django-commons/django-silk/pull/133) ([aehlke](https://github.com/aehlke))

## [0.6.2](https://github.com/django-commons/django-silk/tree/0.6.2) (2016-07-28)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.6.1...0.6.2)

**Closed issues:**

- SnakeViz integration [\#83](https://github.com/django-commons/django-silk/issues/83)

**Merged pull requests:**

- don't crash when a route is 404 [\#129](https://github.com/django-commons/django-silk/pull/129) ([chrono](https://github.com/chrono))

## [0.6.1](https://github.com/django-commons/django-silk/tree/0.6.1) (2016-07-13)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.6.0...0.6.1)

**Closed issues:**

- Latest version of django-silk not installing because of missing dependency [\#127](https://github.com/django-commons/django-silk/issues/127)
- README.md missing in v0.6 [\#125](https://github.com/django-commons/django-silk/issues/125)

**Merged pull requests:**

- use any readme [\#128](https://github.com/django-commons/django-silk/pull/128) ([SzySteve](https://github.com/SzySteve))

## [0.6.0](https://github.com/django-commons/django-silk/tree/0.6.0) (2016-07-12)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.5.7...0.6.0)

**Closed issues:**

- Local Dev of Silk. Template Error. [\#121](https://github.com/django-commons/django-silk/issues/121)
- Using django six rather then maintaining one [\#112](https://github.com/django-commons/django-silk/issues/112)
- PyPi release [\#106](https://github.com/django-commons/django-silk/issues/106)

**Merged pull requests:**

- update pillow requirement so installation succeeds [\#124](https://github.com/django-commons/django-silk/pull/124) ([SzySteve](https://github.com/SzySteve))
- Give users the ability to export .prof binary files for every request [\#123](https://github.com/django-commons/django-silk/pull/123) ([hanleyhansen](https://github.com/hanleyhansen))
- Make Silk Great Again and Upgrade Dev Project [\#122](https://github.com/django-commons/django-silk/pull/122) ([hanleyhansen](https://github.com/hanleyhansen))
- make file paths clickable that don't start with a slash [\#120](https://github.com/django-commons/django-silk/pull/120) ([chrono](https://github.com/chrono))
- clear data store in chunks [\#119](https://github.com/django-commons/django-silk/pull/119) ([chrono](https://github.com/chrono))
- remove claim to support django 1.6 [\#118](https://github.com/django-commons/django-silk/pull/118) ([chrono](https://github.com/chrono))
- removed six six utils and tests [\#117](https://github.com/django-commons/django-silk/pull/117) ([auvipy](https://github.com/auvipy))
- used django utils six instead of sils utls six in some module [\#116](https://github.com/django-commons/django-silk/pull/116) ([auvipy](https://github.com/auvipy))
- Lint fix and code cleaning [\#114](https://github.com/django-commons/django-silk/pull/114) ([auvipy](https://github.com/auvipy))
- small updates [\#113](https://github.com/django-commons/django-silk/pull/113) ([auvipy](https://github.com/auvipy))
- Render function instead of render\_to\_response [\#111](https://github.com/django-commons/django-silk/pull/111) ([auvipy](https://github.com/auvipy))
- remove south migrations as not needed in less then 1.7 [\#110](https://github.com/django-commons/django-silk/pull/110) ([auvipy](https://github.com/auvipy))
- versions upgrade and obsolete versions removal  [\#109](https://github.com/django-commons/django-silk/pull/109) ([auvipy](https://github.com/auvipy))
- Supporting django\<1.8 [\#107](https://github.com/django-commons/django-silk/pull/107) ([wm3ndez](https://github.com/wm3ndez))

## [0.5.7](https://github.com/django-commons/django-silk/tree/0.5.7) (2016-03-16)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.5.6...0.5.7)

**Implemented enhancements:**

- Unittesting [\#87](https://github.com/django-commons/django-silk/issues/87)
- Add Ascending/Descending sort order GET parameter in RequestsView [\#84](https://github.com/django-commons/django-silk/issues/84)
- Support binary response bodies [\#1](https://github.com/django-commons/django-silk/issues/1)

**Fixed bugs:**

- TemplateSyntaxError at /silk/ Invalid filter: 'silk\_date\_time' [\#82](https://github.com/django-commons/django-silk/issues/82)

**Closed issues:**

- base64 encoded responses break unit tests for Python3 [\#98](https://github.com/django-commons/django-silk/issues/98)
- Refactor Unit Tests to test new sort ordering structure. [\#96](https://github.com/django-commons/django-silk/issues/96)
- Running tests from the Travis config file fails because of difference in django-admin/manage.py [\#91](https://github.com/django-commons/django-silk/issues/91)
- Support for missing URL names in Django 1.8 and 1.9 [\#89](https://github.com/django-commons/django-silk/issues/89)
- UnicodeDecodeError in sql.py: leads to 500 internal error [\#85](https://github.com/django-commons/django-silk/issues/85)

**Merged pull requests:**

- remove simplejson [\#105](https://github.com/django-commons/django-silk/pull/105) ([digitaldavenyc](https://github.com/digitaldavenyc))
- Fixing Depreciation, Saving and Performance Tweaks [\#104](https://github.com/django-commons/django-silk/pull/104) ([Wrhector](https://github.com/Wrhector))
- Django 1.9 compatibility for the csrf context processor [\#100](https://github.com/django-commons/django-silk/pull/100) ([blag](https://github.com/blag))
- URL patterns are just Python lists for Django 1.9+ [\#99](https://github.com/django-commons/django-silk/pull/99) ([blag](https://github.com/blag))
- Refactor Unit Tests to test new sort ordering structure. [\#97](https://github.com/django-commons/django-silk/pull/97) ([trik](https://github.com/trik))
- Add Ascending/Descending sort order GET parameter in RequestsView [\#95](https://github.com/django-commons/django-silk/pull/95) ([trik](https://github.com/trik))
- Response bodies are now stored b64 encoded \(support for binary responses\). [\#94](https://github.com/django-commons/django-silk/pull/94) ([trik](https://github.com/trik))
- Unittests for models [\#93](https://github.com/django-commons/django-silk/pull/93) ([Alkalit](https://github.com/Alkalit))
- Conditional migration tests [\#92](https://github.com/django-commons/django-silk/pull/92) ([florisdenhengst](https://github.com/florisdenhengst))
- Added support for missing URL names in Django 1.8-1.9. [\#90](https://github.com/django-commons/django-silk/pull/90) ([florisdenhengst](https://github.com/florisdenhengst))
- Avoid errors when doing migrate command [\#86](https://github.com/django-commons/django-silk/pull/86) ([msaelices](https://github.com/msaelices))
- Namespace templatetags so they don't clash with existing application templatetags [\#81](https://github.com/django-commons/django-silk/pull/81) ([lmortimer](https://github.com/lmortimer))
- Added the use of Lambdas in settings.py to the README. [\#77](https://github.com/django-commons/django-silk/pull/77) ([bryson](https://github.com/bryson))

## [0.5.6](https://github.com/django-commons/django-silk/tree/0.5.6) (2015-09-06)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.5.5...0.5.6)

**Closed issues:**

- Post-processing static assets fails due to missing font files [\#51](https://github.com/django-commons/django-silk/issues/51)

**Merged pull requests:**

- Fixed report handling timing not included in meta-timing [\#76](https://github.com/django-commons/django-silk/pull/76) ([rodcloutier](https://github.com/rodcloutier))
- Support UUID in request headers [\#75](https://github.com/django-commons/django-silk/pull/75) ([rodcloutier](https://github.com/rodcloutier))
- test on latest django versions in travis [\#72](https://github.com/django-commons/django-silk/pull/72) ([nikolas](https://github.com/nikolas))

## [0.5.5](https://github.com/django-commons/django-silk/tree/0.5.5) (2015-06-04)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.5.3...0.5.5)

**Fixed bugs:**

- Pin six.py within silk to avoid version incompatibility. [\#70](https://github.com/django-commons/django-silk/issues/70)

**Closed issues:**

- IntegrityError: NOT NULL constraint failed: silk\_request.view\_name [\#71](https://github.com/django-commons/django-silk/issues/71)

## [0.5.3](https://github.com/django-commons/django-silk/tree/0.5.3) (2015-06-04)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.5.2...0.5.3)

**Closed issues:**

- null value in column "view\_name" violates not-null constraint [\#66](https://github.com/django-commons/django-silk/issues/66)
- Migrations do not work with Django 1.5.9 [\#64](https://github.com/django-commons/django-silk/issues/64)

**Merged pull requests:**

- It's not random, is it? [\#69](https://github.com/django-commons/django-silk/pull/69) ([peterbe](https://github.com/peterbe))
- Fix issue when view\_name was Null [\#67](https://github.com/django-commons/django-silk/pull/67) ([bartoszhernas](https://github.com/bartoszhernas))

## [0.5.2](https://github.com/django-commons/django-silk/tree/0.5.2) (2015-04-15)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.5.1...0.5.2)

**Merged pull requests:**

- Update model\_factory.py [\#62](https://github.com/django-commons/django-silk/pull/62) ([karabijavad](https://github.com/karabijavad))

## [0.5.1](https://github.com/django-commons/django-silk/tree/0.5.1) (2015-04-08)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.5...0.5.1)

**Implemented enhancements:**

- UTC time in templates [\#49](https://github.com/django-commons/django-silk/issues/49)

**Fixed bugs:**

- AttributeError: This StreamingHttpResponse instance has no `content` attribute [\#50](https://github.com/django-commons/django-silk/issues/50)

**Closed issues:**

- Django 1.8 support [\#55](https://github.com/django-commons/django-silk/issues/55)
- Should not have to manually add a logger for silk [\#53](https://github.com/django-commons/django-silk/issues/53)

## [0.5](https://github.com/django-commons/django-silk/tree/0.5) (2015-04-08)
[Full Changelog](https://github.com/django-commons/django-silk/compare/v0.4...0.5)

**Implemented enhancements:**

- 'thread.\_local' object has no attribute 'temp\_identifier' \(should log a warning stating that this is likely a middleware issue\) [\#52](https://github.com/django-commons/django-silk/issues/52)
- Check to see if process\_request of SilkyMiddleware has been called, and issue warnings on middleware placement if not [\#42](https://github.com/django-commons/django-silk/issues/42)
- Django 1.7 support [\#29](https://github.com/django-commons/django-silk/issues/29)

**Fixed bugs:**

- Django 1.5 support broken [\#60](https://github.com/django-commons/django-silk/issues/60)

**Closed issues:**

- Tests broken [\#61](https://github.com/django-commons/django-silk/issues/61)
- Deploying silk site-wide [\#56](https://github.com/django-commons/django-silk/issues/56)
- Migration error [\#54](https://github.com/django-commons/django-silk/issues/54)
- Silky doesn't work when django.middleware.gzip.GZipMiddleware is enabled [\#43](https://github.com/django-commons/django-silk/issues/43)
- static files not found problem [\#41](https://github.com/django-commons/django-silk/issues/41)
- No handlers could be found for logger "silk" [\#35](https://github.com/django-commons/django-silk/issues/35)

**Merged pull requests:**

- Add configuration option for custom intercept logic. [\#59](https://github.com/django-commons/django-silk/pull/59) ([kkaehler](https://github.com/kkaehler))
- commit\_on\_success -\> atomic, for 1.8, as commit\_on\_success was removed [\#58](https://github.com/django-commons/django-silk/pull/58) ([karabijavad](https://github.com/karabijavad))
- Update README.md [\#57](https://github.com/django-commons/django-silk/pull/57) ([karabijavad](https://github.com/karabijavad))
- Add a Gitter chat badge to README.md [\#48](https://github.com/django-commons/django-silk/pull/48) ([gitter-badger](https://github.com/gitter-badger))
- Tox integration added [\#47](https://github.com/django-commons/django-silk/pull/47) ([brmc](https://github.com/brmc))
- Edited ReadMe.md to avoid UnicodeDevodeError [\#44](https://github.com/django-commons/django-silk/pull/44) ([brmc](https://github.com/brmc))
- Added utf8 in curl query parameters [\#39](https://github.com/django-commons/django-silk/pull/39) ([ilvar](https://github.com/ilvar))
- Revert "Fix errors in manifest file" [\#37](https://github.com/django-commons/django-silk/pull/37) ([mtford90](https://github.com/mtford90))
- Fix IntegrityError caused by Request being saved 'None' raw\_body [\#36](https://github.com/django-commons/django-silk/pull/36) ([JannKleen](https://github.com/JannKleen))
- Fix errors in manifest file [\#34](https://github.com/django-commons/django-silk/pull/34) ([joaofrancese](https://github.com/joaofrancese))

## [v0.4](https://github.com/django-commons/django-silk/tree/v0.4) (2014-08-17)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.3.2...v0.4)

**Closed issues:**

- Live demo link is broken [\#30](https://github.com/django-commons/django-silk/issues/30)

**Merged pull requests:**

- Ability to not log every request, optimizations, db\_index, and a management command [\#31](https://github.com/django-commons/django-silk/pull/31) ([JoshData](https://github.com/JoshData))

## [0.3.2](https://github.com/django-commons/django-silk/tree/0.3.2) (2014-07-22)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.3.1...0.3.2)

**Fixed bugs:**

- No data profiled [\#25](https://github.com/django-commons/django-silk/issues/25)
- Incorrect interface for execute\_sql [\#24](https://github.com/django-commons/django-silk/issues/24)

**Closed issues:**

- Don't pin versions in setup.py [\#23](https://github.com/django-commons/django-silk/issues/23)
- Ability to clear old runs [\#14](https://github.com/django-commons/django-silk/issues/14)

**Merged pull requests:**

- Added tests for \_should\_intercept and fixed bug with requests not being ... [\#28](https://github.com/django-commons/django-silk/pull/28) ([mackeian](https://github.com/mackeian))
- Added missing requirement for running tests: mock [\#27](https://github.com/django-commons/django-silk/pull/27) ([mackeian](https://github.com/mackeian))

## [0.3.1](https://github.com/django-commons/django-silk/tree/0.3.1) (2014-07-05)
[Full Changelog](https://github.com/django-commons/django-silk/compare/0.3...0.3.1)

**Implemented enhancements:**

- Conform to charset flag in Content-Type header of request/response [\#20](https://github.com/django-commons/django-silk/issues/20)
- Enhance filtering  [\#17](https://github.com/django-commons/django-silk/issues/17)

**Fixed bugs:**

- Conform to charset flag in Content-Type header of request/response [\#20](https://github.com/django-commons/django-silk/issues/20)
- HttpRequest body has UTF-8 Character  causes UnicodeDecodeError ? [\#19](https://github.com/django-commons/django-silk/issues/19)

**Closed issues:**

- Problems with `six.moves.urllib` [\#22](https://github.com/django-commons/django-silk/issues/22)
- Incorrect string value: '\xCE\xBB, \xCF\x86...' for column 'raw\_body' at row 1 [\#21](https://github.com/django-commons/django-silk/issues/21)
- Silk fails on binary staticfiles content [\#16](https://github.com/django-commons/django-silk/issues/16)
- Silk's static assets are served from the wrong path [\#11](https://github.com/django-commons/django-silk/issues/11)

## [0.3](https://github.com/django-commons/django-silk/tree/0.3) (2014-06-17)
[Full Changelog](https://github.com/django-commons/django-silk/compare/V0.2.2...0.3)

## [V0.2.2](https://github.com/django-commons/django-silk/tree/V0.2.2) (2014-06-13)
[Full Changelog](https://github.com/django-commons/django-silk/compare/v0.2.2...V0.2.2)

## [v0.2.2](https://github.com/django-commons/django-silk/tree/v0.2.2) (2014-06-13)
[Full Changelog](https://github.com/django-commons/django-silk/compare/v0.2...v0.2.2)

**Closed issues:**

- request: timestamp on list of requests [\#15](https://github.com/django-commons/django-silk/issues/15)
- AttributeError: 'thread.\_local' object has no attribute 'temp\_identifier' [\#12](https://github.com/django-commons/django-silk/issues/12)

## [v0.2](https://github.com/django-commons/django-silk/tree/v0.2) (2014-06-12)
[Full Changelog](https://github.com/django-commons/django-silk/compare/v0.1.1...v0.2)

**Fixed bugs:**

- Stacktrace inspector allows users to see any file on the filesystem [\#10](https://github.com/django-commons/django-silk/issues/10)

## [v0.1.1](https://github.com/django-commons/django-silk/tree/v0.1.1) (2014-06-07)
[Full Changelog](https://github.com/django-commons/django-silk/compare/v0.1...v0.1.1)

**Closed issues:**

- Pip install direct from repo fails [\#9](https://github.com/django-commons/django-silk/issues/9)
- urls.py uses incorrect regex expressions [\#7](https://github.com/django-commons/django-silk/issues/7)
- requirements.txt must specify exact versions or version upper bounds [\#6](https://github.com/django-commons/django-silk/issues/6)
- Switch to PyPI for managing releases [\#4](https://github.com/django-commons/django-silk/issues/4)

**Merged pull requests:**

- Ensure README file is properly closed by setup.py [\#8](https://github.com/django-commons/django-silk/pull/8) ([svisser](https://github.com/svisser))
- updated readme [\#5](https://github.com/django-commons/django-silk/pull/5) ([rosscdh](https://github.com/rosscdh))

## [v0.1](https://github.com/django-commons/django-silk/tree/v0.1) (2014-06-06)


\* *This Change Log was automatically generated by [github_changelog_generator](https://github.com/skywinder/Github-Changelog-Generator)*⏎

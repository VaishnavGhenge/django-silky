---
myst:
  html_meta:
    description: Read django-silky recordings from the terminal as JSON, for scripts and coding agents.
---

# Command line

`python manage.py silk` prints what Silk recorded as JSON, for scripts, coding agents, or a server where you can't open the pages. It only reads, and needs no login.

```bash
python manage.py silk overview --since 2h
python manage.py silk requests --n1 --sort time
python manage.py silk request 9994eb9a
```

Lists print ids that the detail commands take. You can shorten a request id to its first characters (at least 4) while only one request matches.

| Command | Prints |
|---|---|
| `overview` | Totals, and endpoints by the time they cost |
| `requests` | Recorded requests |
| `request ID` | Repeated queries with the calling line and a likely fix, the slowest queries, and the usual time |
| `patterns` | Queries grouped by shape |
| `pattern HASH` | One query shape: its calling line, a likely fix, and the requests that run it |
| `hotspots` | Lines of your code by the database time they cause |
| `hotspot FILE:LINE` | One line of code: its queries and endpoints |
| `query ID` | One query with your part of its stack |
| `compare BEFORE_ID AFTER_ID` | What changed between two requests |
| `profile ID` | `silk_profile` blocks and cProfile functions of a request |

Run `python manage.py silk <command> --help` for the options. The most useful ones:

| Option | Works with | What it does |
|---|---|---|
| `--since 30m` | `overview`, `requests` | Only requests from the last 30 minutes. `2h` and `7d` work too |
| `--n1` | `requests` | Only requests with a repeated query |
| `--endpoint NAME`, `--path TEXT` | `requests` | Only one view, or only paths with this text |
| `--status 5xx`, `--min-ms 500` | `requests` | Only these responses, or only slow ones |
| `--sort time` | `requests` | Slowest first. `recent` and `queries` work too |
| `--repeated` | `patterns`, `hotspots` | Only what repeats inside one request |
| `--limit 50` | Lists | Rows to print, 20 by default |

## What it leaves out

SQL is printed without its values, because this output often goes to an AI provider. `--show-values` prints them, along with the `EXPLAIN` plan.

Headers, bodies and query strings are never printed. Request paths and source lines always are, and so are values that your own code writes into raw SQL.

## Use it with a coding agent

Add this to your `CLAUDE.md` or `AGENTS.md`:

```markdown
To investigate a slow endpoint or an N+1, read Silk's recordings: `python manage.py silk --help`.
After a fix, send the request again and check it with `python manage.py silk compare BEFORE_ID AFTER_ID`.
```

## Other commands

`python manage.py silk_request_garbage_collect`
: Deletes recordings over the limit now. See [How long recordings are kept](storage.md#how-long-recordings-are-kept).

`python manage.py silk_clear_request_log`
: Deletes every recording. It doesn't ask first.

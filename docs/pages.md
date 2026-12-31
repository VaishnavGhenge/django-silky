---
myst:
  html_meta:
    description: What each page of django-silky shows, from the summary of slow endpoints to comparing two requests.
---

# What each page is for

## Summary

Start here when you don't know what to fix. It ranks endpoints by the share of all request time they take, and gives the reason next to each: a slow p95, or an N+1. Below that are latency over time and a table of every endpoint.

```{image} images/summary-light.webp
:class: only-light
:alt: Summary page with three endpoints to fix first
```
```{image} images/summary-dark.webp
:class: only-dark
:alt: Summary page with three endpoints to fix first
```

## Requests

Every recorded request, newest first. Filter by method, status, slow, N+1 suspects, time range or number of queries. A request opens beside the list and shows:

- how its time splits into SQL, repeated SQL, and Python and other
- how it compares with the usual time and query count of that endpoint
- what to look at, slowest first, with the calling line and a likely fix

**Copy as** gives you a curl command, a Django test client call, or a query-count test.

```{image} images/requests-light.webp
:class: only-light
:alt: Requests list with one request open and an N+1 in it
```
```{image} images/requests-dark.webp
:class: only-dark
:alt: Requests list with one request open and an N+1 in it
```

## SQL

Every query across all requests, grouped by shape: the same SQL with other values is one row. Sort by total time to find a query that is fast but runs thousands of times. Open a row for its p95, the line that calls it most, and the requests that run it.

## Hotspots

Lines of your own code, ranked by the database time they cause. Library code is skipped, so a query from inside Django points at the line of yours that led to it. Lines that run queries in a loop are marked.

```{image} images/hotspots-light.webp
:class: only-light
:alt: Hotspots page with lines of code ranked by database time
```
```{image} images/hotspots-dark.webp
:class: only-dark
:alt: Hotspots page with lines of code ranked by database time
```

## Profiling

Blocks you timed with `silk_profile`, and requests recorded with cProfile. See [Profiling](profiling.md).

## Compare

Compare two requests to the same endpoint, or two time ranges such as the days before and after a deploy. You get the change in time, queries and errors, per endpoint and per query.

## Settings

The theme, your editor, and when a request counts as slow or a query as repeated are saved in your browser, so they don't change what a colleague sees. The same page shows how recording is set up, with a warning next to risky values. Its buttons that clear data delete it for everyone.

### Open code in your editor

Source locations open in VS Code, Cursor, Zed, Windsurf, PyCharm or Sublime Text. If your code runs in Docker or a VM, add a path mapping, so that `/app/shop/views.py` opens the file on your own disk.

## Keyboard shortcuts

| Keys | What they do |
|---|---|
| {kbd}`Ctrl` or {kbd}`Cmd` + {kbd}`K` | Command palette |
| {kbd}`/` | Search |
| {kbd}`j` and {kbd}`k` | Next and previous request |
| {kbd}`g` then {kbd}`r`, {kbd}`s`, {kbd}`h`, {kbd}`d`, {kbd}`p`, {kbd}`c` or {kbd}`,` | Requests, SQL, Hotspots, Summary, Profiling, Compare or Settings |
| {kbd}`t` | Switch theme |
| {kbd}`?` | All shortcuts |

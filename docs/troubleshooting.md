---
myst:
  html_meta:
    description: Fixes for common django-silky problems, such as a 404 at /silk/, missing requests and unstyled pages.
---

# Troubleshooting

## `/silk/` returns a 404

You aren't logged in as a staff user. Log in first, for example at `/admin/`, then open `/silk/` again. With `DEBUG = True`, the 404 page says so. See [who can open Silk](shared-servers.md#who-can-open-silk).

## The pages have no styling

The static files aren't served. Run `python manage.py collectstatic` and check that your server serves `/static/silk/`.

## A request is missing

- **A middleware above Silk answered it.** Move `SilkyMiddleware` up.
- **It was sampled out**, by one of the [recording settings](settings.md#what-is-recorded).
- **It was deleted.** Silk keeps the newest 10,000 requests by default.

## `INSERT` queries are missing

Silk doesn't record them. Django runs an `INSERT` outside the code that Silk wraps.

## `'str' object has no attribute 'path'`

Add `django.template.context_processors.request` to the context processors in your `TEMPLATES` setting.

## `Incorrect string value` on MySQL

The tables aren't stored as UTF-8, so a body with other characters can't be saved. Convert the database to `utf8mb4`. This [django-silk issue](https://github.com/django-commons/django-silk/issues/21) has the details.

## SQL time and Python time don't add up

A request's time is the time between its start and its end. **SQL** is the sum of its queries, **Repeated SQL** is the part of that spent on queries that ran more than once, and **Python and other** is the rest.

So a request of 1,500 ms with queries of 80 and 120 ms shows 200 ms of SQL, and 1,300 ms of Python and other. "Other" includes waiting for anything that isn't your database, such as an API.

## Something else

[Open an issue](https://github.com/VaishnavGhenge/django-silky/issues) with your versions of django-silky, Django, Python and the database.

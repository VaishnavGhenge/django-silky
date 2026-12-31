---
myst:
  html_meta:
    description: Install django-silky, add it to your Django settings and URLs, and record your first request.
---

# Quickstart

## Install

```bash
pip install django-silky
```

Silk can also show each request as a Python snippet for Django's test client. To have those snippets formatted, install `django-silky[formatting]` instead.

If django-silk is installed, [remove it first](migrating.md): both provide the `silk` package.

## Add it to your settings

```python
INSTALLED_APPS = [
    ...
    'silk',
]

MIDDLEWARE = [
    ...
    'silk.middleware.SilkyMiddleware',
]
```

Silk records what happens inside its middleware. A middleware above it that answers by itself, such as a cache or a redirect, is not recorded. If you use `GZipMiddleware`, keep it above Silk.

Silk's pages also need `django.template.context_processors.request` in your template settings. Projects made with `startproject` have it already:

```python
TEMPLATES = [{
    ...
    'OPTIONS': {
        'context_processors': [
            ...
            'django.template.context_processors.request',
        ],
    },
}]
```

## Add its URL

```python
from django.urls import include, path

urlpatterns += [
    path('silk/', include('silk.urls', namespace='silk')),
]
```

## Create its tables

```bash
python manage.py migrate silk
```

## Record a request

1. Start your app and send it a few requests, from a browser, your frontend or curl.
2. Log in as a staff user, for example at `/admin/`. If you have none yet, run `python manage.py createsuperuser`.
3. Open `/silk/`.

```{admonition} Getting a 404?
:class: tip

Silk shows your site's 404 page to anyone who isn't logged in as staff. With `DEBUG = True` that page says why. See [who can open Silk](shared-servers.md#who-can-open-silk).
```

If your static files aren't served by `runserver`, run `python manage.py collectstatic` too.

## Next

- [Fix an N+1](fix-n-plus-one.md) with what you just recorded.
- [What each page is for](pages.md).

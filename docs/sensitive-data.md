---
myst:
  html_meta:
    description: What django-silky masks before it stores a request, what it can't recognise, and how to store less.
---

# Sensitive data

Silk stores real requests: paths, headers, bodies and SQL. It masks values that are named like a secret before it saves them. It can't recognise a secret under a harmless name, or personal data such as an email address.

## What is masked

A value is replaced with `********************` when its name contains one of these words, in any case:

```python
SILKY_SENSITIVE_KEYS = {'username', 'api', 'token', 'key', 'secret', 'password', 'signature'}
```

This covers:

- fields in form and JSON bodies, of requests and responses
- header names
- query string parameters, also in URLs inside headers such as `Referer` and `Location`
- SQL parameters, by the column they belong to

The `Authorization` and `Proxy-Authorization` headers are always masked, and `Cookie` while `SILKY_HIDE_COOKIES` is on, which is the default.

Setting `SILKY_SENSITIVE_KEYS` replaces the whole list, so include the defaults you want to keep:

```python
SILKY_SENSITIVE_KEYS = {
    'username', 'api', 'token', 'key', 'secret', 'password', 'signature',
    'email', 'phone', 'iban',
}
```

A part of the name is enough, so harmless names can match too. `key` also matches `keyword` and `sort_key`, and `api` matches `capital`.

File uploads and other `multipart/form-data` bodies are never stored.

Only Silk's copy changes, never the response your visitor gets.

## What is not masked

- **HTML, plain text and other bodies** that aren't form data or JSON. JSON with one document per line isn't masked either.
- **The path itself**, such as `/reset/<token>/`.
- **SQL values Silk can't tie to a column**: in a `SELECT` list, after an expression, or in unusual raw SQL.
- **Values inside a `JSONField`**, which are matched on the column name only.
- **Values your code writes into raw SQL** instead of passing them as parameters.
- **Recordings made before 1.8.0.** They keep what they stored. Run `python manage.py silk_clear_request_log` to delete them, along with every other recording.

## Store less

Keep SQL without any values:

```python
SILKY_STORE_SQL_PARAMS = False
```

Silk then shows `%s` instead of the values and stores no query plans. It also reports a duplicate query as a possible N+1, because it can't tell whether the values were the same.

Store no bodies:

```python
SILKY_MAX_REQUEST_BODY_SIZE = 0
SILKY_MAX_RESPONSE_BODY_SIZE = 0
```

## How masked SQL values are stored

As a short HMAC made with your `SECRET_KEY`, and never shown. That lets Silk tell three lookups of different tokens (an N+1) from one token looked up three times (a duplicate). A query with a masked value gets no `EXPLAIN` plan, because plans can quote values.

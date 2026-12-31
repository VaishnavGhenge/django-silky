---
myst:
  html_meta:
    description: Time a block of Python code in Django with silk_profile, or record a whole request with cProfile.
---

# Profiling

Use `silk_profile` to time one block of code, and cProfile when you don't know which block is slow.

## Time a block of code

As a decorator, on a function or a method:

```python
from silk.profiling.profiler import silk_profile


@silk_profile(name='View blog post')
def post(request, post_id):
    p = Post.objects.get(pk=post_id)
    return render(request, 'post.html', {'post': p})
```

Or around a few lines:

```python
def post(request, post_id):
    with silk_profile(name='Load post'):
        p = Post.objects.get(pk=post_id)
    return render(request, 'post.html', {'post': p})
```

Silk records how long the block took and the queries it ran. The **Profiling** page groups runs by name and place, so keep the name the same for every run: a name with an id in it makes a new group each time.

`silk_profile` only records inside a request that Silk is recording. Anywhere else, such as in a Celery worker, it does nothing.

## Record a whole request with cProfile

```python
SILKY_PYTHON_PROFILER = True
SILKY_PYTHON_PROFILER_BINARY = True
```

The first setting records every function call. The second also saves a `.prof` file per request, which the flame graph and the call graph need. Set [`SILKY_PYTHON_PROFILER_RESULT_PATH`](settings.md#profiling) to choose the folder, because the default is your `MEDIA_ROOT`.

cProfile slows every request it records. To record only some of them:

```python
def should_profile(request):
    return request.path.startswith('/reports/')

SILKY_PYTHON_PROFILER_FUNC = should_profile
```

When this function is set, it decides, whatever `SILKY_PYTHON_PROFILER` says.

```{image} images/profiling-light.webp
:class: only-light
:alt: Flame graph of one request
```
```{image} images/profiling-dark.webp
:class: only-dark
:alt: Flame graph of one request
```

cProfile remembers only the direct caller of each function. In the flame graph, the widths below a function with several callers are therefore estimates.

A call includes the time it waits for the database. Don't add SQL time to a cProfile total: it is already in there.

## Profile code you can't edit

List functions in your settings and Silk wraps them when the app runs. This is meant for code in a dependency:

```python
SILKY_DYNAMIC_PROFILING = [
    {'module': 'shop.reports', 'function': 'build_report'},
    {'module': 'shop.payments', 'function': 'Gateway.charge'},
]
```

You can also time some of the lines in a function. Line numbers count from the start of the function:

```python
SILKY_DYNAMIC_PROFILING = [{
    'module': 'shop.reports',
    'function': 'build_report',
    'start_line': 3,
    'end_line': 8,
    'name': 'Load rows',
}]
```

Name the module that **uses** the function, as you would with `unittest.mock.patch`. If `shop.views` has `from vendor.export import to_csv`, use `'module': 'shop.views'`. Wrapping `vendor.export` comes too late, because `shop.views` already holds the original.

from django.core.paginator import Paginator

__author__ = 'mtford'

DEFAULT_PER_PAGE = 25


def clean_per_page(value, options):
    """`value` as a page size between 1 and the largest of `options`, or None when it is not one."""
    try:
        per_page = int(value)
    except (TypeError, ValueError):
        return None
    return per_page if 0 < per_page <= max(options) else None


def get_page(request, query_set, per_page=DEFAULT_PER_PAGE, count=None):
    """The page named by ?page=, the first page when it is not a number, the last when it is out of range.

    Pass *count* when the caller already counted *query_set*, to skip the paginator's own COUNT.
    """
    try:
        per_page = int(per_page)
    except (TypeError, ValueError):
        per_page = DEFAULT_PER_PAGE
    if per_page < 1:
        per_page = DEFAULT_PER_PAGE
    paginator = Paginator(query_set, per_page)
    if count is not None:
        paginator.count = count
    return paginator.get_page(request.GET.get('page'))


# Backward-compatible alias
_page = get_page

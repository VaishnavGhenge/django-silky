from functools import WRAPPER_ASSIGNMENTS, wraps

from django.conf import settings
from django.http import Http404

from silk.config import SilkyConfig


def _no_access(reason):
    """The 404 for a visitor without access, with the reason on Django's debug page only.

    A redirect to the login page, or a reason a custom 404 page could show, would
    tell an anonymous visitor that Silk is installed and where to log in.
    """
    return Http404(reason if settings.DEBUG else '')


def login_possibly_required(function=None, **kwargs):
    if not SilkyConfig().SILKY_AUTHENTICATION:
        return function

    @wraps(function, assigned=WRAPPER_ASSIGNMENTS)
    def _wrapped_view(request, *args, **kw):
        if not request.user.is_authenticated:
            raise _no_access('Silk needs a login: log in to this site first, then open this page again.')
        return function(request, *args, **kw)

    return _wrapped_view


def permissions_possibly_required(function=None):
    if SilkyConfig().SILKY_AUTHORISATION:
        actual_decorator = user_passes_test(
            SilkyConfig().SILKY_PERMISSIONS
        )
        if function:
            return actual_decorator(function)
        return actual_decorator
    return function


def user_passes_test(test_func):
    def decorator(view_func):
        @wraps(view_func, assigned=WRAPPER_ASSIGNMENTS)
        def _wrapped_view(request, *args, **kwargs):
            if test_func(request.user):
                return view_func(request, *args, **kwargs)
            raise _no_access('Your user may not open Silk. By default it must be staff; see SILKY_PERMISSIONS.')

        return _wrapped_view

    return decorator

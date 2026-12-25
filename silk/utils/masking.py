import re
from functools import lru_cache

from silk.config import SilkyConfig

# What a masked header, body field or SQL parameter is replaced with.
MASK = '********************'


def _as_regex(key):
    """*key* as a regex alternative; a key that is not a valid regex (such as c++) matches literally."""
    try:
        re.compile(f'(?:{key})')
    except re.error:
        return re.escape(key)
    return key


def sensitive_key_pattern(extra_keys=()):
    """Regex matching names listed in SILKY_SENSITIVE_KEYS (plus *extra_keys*), or None if there are none."""
    return _pattern((*SilkyConfig().SILKY_SENSITIVE_KEYS, *extra_keys))


@lru_cache(maxsize=16)
def _pattern(keys):
    # An empty key would add an empty alternative that matches every name.
    keys = [_as_regex(k) for k in keys if k]
    if not keys:
        return None
    return re.compile('|'.join(f'(?:{k})' for k in keys), re.I)

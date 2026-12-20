import re

from silk.config import SilkyConfig

# What a masked header, body field or SQL parameter is replaced with.
MASK = '********************'


def sensitive_key_pattern(extra_keys=()):
    """Regex matching names listed in SILKY_SENSITIVE_KEYS (plus *extra_keys*), or None if there are none."""
    # An empty key would add an empty alternative that matches every name.
    keys = [k for k in (*SilkyConfig().SILKY_SENSITIVE_KEYS, *extra_keys) if k]
    if not keys:
        return None
    return re.compile('|'.join(keys), re.I)

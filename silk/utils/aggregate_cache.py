"""Short-lived cache for aggregates over the whole Silk tables.

Only aggregates that took SLOW_SECONDS or more to compute are stored, so on a
small or development database every page shows what was just recorded. Big
tables are where the cost is, and there a stored value is never older than
BUCKET_SECONDS: keys hold the database alias Django's router reads Silk models
from and the current time bucket. Keying on table contents instead (the newest
id, say) misses on every view under live traffic.
"""
import hashlib
import logging
import pickle
import time

from django.core.cache import cache

BUCKET_SECONDS = 30
SLOW_SECONDS = 0.05
MAX_BYTES = 900 * 1024  # memcached refuses items over 1 MB by default

logger = logging.getLogger('silk.utils.aggregate_cache')


def _alias():
    from silk.models import SQLQuery

    return SQLQuery.objects.db


def _generation(alias):
    return cache.get(f'silky:gen:{alias}', 0)


def bucket_key(name, *parts):
    alias = _alias()
    bucket = int(time.time() // BUCKET_SECONDS)
    digest = hashlib.sha1(repr(parts).encode('utf-8')).hexdigest()[:20]
    return f'silky:{name}:{alias}:{_generation(alias)}:{bucket}:{digest}'


def invalidate():
    """Drop every cached aggregate for Silk's database, e.g. after its tables are cleared."""
    key = f'silky:gen:{_alias()}'
    try:
        try:
            cache.incr(key)
        except ValueError:
            cache.set(key, 1, None)
    except Exception:
        logger.warning('Could not invalidate Silk aggregate cache', exc_info=True)


def cached(name, parts, compute):
    """compute(), cached for the current time bucket when it took SLOW_SECONDS or more.

    Values that pickle to more than MAX_BYTES are not stored. A failing cache
    backend only costs the cache: the value is computed and returned.
    """
    try:
        key = bucket_key(name, *parts)
        value = cache.get(key)
    except Exception:
        logger.warning('Silk aggregate cache unavailable', exc_info=True)
        return compute()
    if value is None:
        started = time.perf_counter()
        value = compute()
        if time.perf_counter() - started < SLOW_SECONDS:
            return value
        try:
            if len(pickle.dumps(value, pickle.HIGHEST_PROTOCOL)) <= MAX_BYTES:
                cache.set(key, value, BUCKET_SECONDS)
        except Exception:
            logger.warning('Could not store Silk aggregate in cache', exc_info=True)
    return value

"""Cached Ticket Analysis catalog data (options, defaults, tag tree)."""
from __future__ import annotations

from django.core.cache import cache

OPTIONS_MAP_KEY = 'ta:options_map:v1'
DEFAULTS_SEEDED_KEY = 'ta:defaults_seeded:v1'
TAG_OPTIONS_VERSION_KEY = 'ta:tag_options_version:v1'
DASHBOARD_CONTEXT_KEY = 'ta:dashboard_context:v1'
DASHBOARD_CONTEXT_TTL = 300


def get_cached_options_map(builder):
    data = cache.get(OPTIONS_MAP_KEY)
    if data is None:
        data = builder()
        cache.set(OPTIONS_MAP_KEY, data, timeout=3600)
    return data


def invalidate_options_map():
    cache.delete(OPTIONS_MAP_KEY)


def ensure_ta_defaults_once(*, option_count_fn, ensure_options_fn, ensure_tags_fn):
    """Run default seeding at most once until cache is cleared."""
    if cache.get(DEFAULTS_SEEDED_KEY):
        return
    if not option_count_fn():
        ensure_options_fn()
    ensure_tags_fn()
    cache.set(DEFAULTS_SEEDED_KEY, True, timeout=None)


def tag_options_cache_key(user_id, admin: bool) -> str:
    version = cache.get(TAG_OPTIONS_VERSION_KEY, 1)
    role = 'a' if admin else 'u'
    return f'ta:tag_options:v{version}:{user_id}:{role}'


def get_cached_tag_options(user_id, admin: bool, builder):
    key = tag_options_cache_key(user_id, admin)
    data = cache.get(key)
    if data is None:
        data = builder()
        cache.set(key, data, timeout=300)
    return data


def invalidate_tag_options_cache():
    version = cache.get(TAG_OPTIONS_VERSION_KEY, 1)
    try:
        version = int(version)
    except (TypeError, ValueError):
        version = 1
    cache.set(TAG_OPTIONS_VERSION_KEY, version + 1, timeout=None)


def get_cached_dashboard_context(builder):
    data = cache.get(DASHBOARD_CONTEXT_KEY)
    if data is None:
        data = builder()
        cache.set(DASHBOARD_CONTEXT_KEY, data, timeout=DASHBOARD_CONTEXT_TTL)
    return data


def invalidate_dashboard_cache():
    cache.delete(DASHBOARD_CONTEXT_KEY)

"""Column search / pattern helpers (from DataCleansing preprocess)."""
from __future__ import annotations

import fnmatch
import re


def filter_columns(columns: list[str], query: str, match_mode: str) -> list[str]:
    query = (query or '').strip()
    if not query:
        return columns
    tokens = [t for t in query.replace(',', ' ').split() if t]
    if not tokens:
        return columns

    def matches(name: str) -> bool:
        lower = name.lower()
        checks = [tok.lower() in lower for tok in tokens]
        return all(checks) if match_mode == 'and' else any(checks)

    return [c for c in columns if matches(c)]


def match_pattern(columns: list[str], pattern: str, mode: str) -> list[str]:
    pattern = (pattern or '').strip()
    if not pattern:
        return []

    if mode == 'prefix':
        return [c for c in columns if c.startswith(pattern)]
    if mode == 'contains':
        return [c for c in columns if pattern in c]
    if mode == 'suffix':
        return [c for c in columns if c.endswith(pattern)]
    if mode == 'wildcard':
        glob = pattern if any(ch in pattern for ch in '*?') else f'{pattern}*'
        return [c for c in columns if fnmatch.fnmatch(c, glob)]
    if mode == 'regex':
        rx = re.compile(pattern)
        return [c for c in columns if rx.search(c)]
    raise ValueError(f'unknown pattern mode: {mode}')

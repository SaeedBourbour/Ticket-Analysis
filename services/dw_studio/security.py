"""Identifier quoting and derived-expression allowlist for DW Studio."""
from __future__ import annotations

import re

IDENT_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
# Allow NVARCHAR(255), DECIMAL(18,2), etc.
SQL_TYPE_RE = re.compile(
    r'^(?:'
    r'NVARCHAR\(\d{1,4}\)|VARCHAR\(\d{1,4}\)|NCHAR\(\d{1,3}\)|CHAR\(\d{1,3}\)|'
    r'INT|BIGINT|SMALLINT|TINYINT|BIT|FLOAT|REAL|'
    r'DECIMAL\(\d{1,2},\d{1,2}\)|NUMERIC\(\d{1,2},\d{1,2}\)|'
    r'DATE|DATETIME2(?:\(\d\))?|DATETIME|TIME(?:\(\d\))?|'
    r'UNIQUEIDENTIFIER|MONEY'
    r')$',
    re.IGNORECASE,
)

# Derived expressions: only CAST / CASE / ISNULL / COALESCE / simple ops on [col]
DERIVED_FORBIDDEN = re.compile(
    r';b(?:INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|EXEC|EXECUTE|TRUNCATE|MERGE|'
    r'GRANT|REVOKE|XP_|SP_|OPENROWSET|OPENDATASOURCE|BULK)\b|;|--|/\*|\*/',
    re.IGNORECASE,
)
DERIVED_ALLOWED_CHARS = re.compile(
    r"^[A-Za-z0-9_\[\]\.\s\,\(\)\+\-\*/'=<>]+$"
)


def quote_ident(name: str) -> str:
    raw = (name or '').strip()
    if not raw or not IDENT_RE.match(raw):
        raise ValueError(f'Invalid SQL identifier: {name!r}')
    return f'[{raw}]'


def quote_table(schema: str, table: str) -> str:
    return f'{quote_ident(schema or "dbo")}.{quote_ident(table)}'


def validate_sql_type(sql_type: str) -> str:
    t = (sql_type or '').strip()
    if not t or not SQL_TYPE_RE.match(t):
        raise ValueError(f'Unsupported SQL type: {sql_type!r}')
    return t.upper().replace('NVARCHAR', 'NVARCHAR').replace('VARCHAR', 'VARCHAR')


def validate_derived_expr(expr: str) -> str:
    text = (expr or '').strip()
    if not text:
        raise ValueError('Derived expression is empty')
    if len(text) > 500:
        raise ValueError('Derived expression too long')
    if DERIVED_FORBIDDEN.search(text):
        raise ValueError('Derived expression contains forbidden SQL')
    if not DERIVED_ALLOWED_CHARS.match(text):
        raise ValueError('Derived expression has illegal characters')
    return text


def safe_column_list(cols: list[str]) -> list[str]:
    out = []
    for c in cols or []:
        name = (c or '').strip()
        if not name:
            continue
        if not IDENT_RE.match(name):
            raise ValueError(f'Invalid column name: {c!r}')
        out.append(name)
    return out

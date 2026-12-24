"""Load services/SDM_Data/*.csv into local SQL database Ticketing (DESKTOP-863HT1C).

Uses Windows Trusted Connection (sa password not required).

  python scripts/load_sdm_into_ticketing.py
  python scripts/load_sdm_into_ticketing.py --only TBL_WFAI_DATASOURCE.csv
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
import time
from pathlib import Path

import pyodbc

SERVER = 'DESKTOP-863HT1C'
DATABASE = 'Ticketing'
DRIVER = 'ODBC Driver 17 for SQL Server'
CHUNK = 2000
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = ROOT / 'services' / 'SDM_Data'

csv.field_size_limit(min(sys.maxsize, 2**31 - 1))


def connect(db: str = DATABASE):
    cs = (
        f'DRIVER={{{DRIVER}}};SERVER={SERVER};DATABASE={db};'
        f'Trusted_Connection=yes;TrustServerCertificate=yes;'
    )
    conn = pyodbc.connect(cs, timeout=30, autocommit=False)
    conn.timeout = 0
    return conn


def q_ident(name: str) -> str:
    return '[' + (name or '').replace(']', ']]') + ']'


def safe_column(raw: str, used: set[str]) -> str:
    text = (raw or '').strip().lstrip('\ufeff')
    text = re.sub(r'[^\w]+', '_', text, flags=re.UNICODE).strip('_')
    if not text:
        text = 'COL'
    if text[0].isdigit():
        text = 'C_' + text
    text = text[:120]
    base = text
    n = 2
    while text.casefold() in used:
        text = f'{base}_{n}'
        n += 1
    used.add(text.casefold())
    return text


def table_name_for(csv_path: Path) -> str:
    stem = csv_path.stem
    # Keep SDM names; map legacy DataStore naming if present.
    if stem.casefold() == 'tbl_datastore':
        return 'TBL_DATASTORE'
    return stem


def read_headers(path: Path) -> list[str]:
    with path.open('r', encoding='utf-8-sig', newline='') as stream:
        row = next(csv.reader(stream), [])
    used: set[str] = set()
    headers = [safe_column(h, used) for h in row if (h or '').strip()]
    if not headers:
        raise ValueError(f'Empty header: {path.name}')
    return headers


def recreate_table(cur, table: str, headers: list[str]) -> None:
    cur.execute(
        f"IF OBJECT_ID(N'dbo.{table}', N'U') IS NOT NULL DROP TABLE dbo.{q_ident(table)}"
    )
    cols = ',\n'.join(f'    {q_ident(h)} NVARCHAR(MAX) NULL' for h in headers)
    cur.execute(f'CREATE TABLE dbo.{q_ident(table)} (\n{cols}\n)')


def load_one(path: Path, *, replace: bool = True) -> dict:
    table = table_name_for(path)
    headers = read_headers(path)
    t0 = time.perf_counter()
    conn = connect()
    cur = conn.cursor()
    cur.fast_executemany = True
    try:
        if replace:
            recreate_table(cur, table, headers)
            conn.commit()
        placeholders = ','.join('?' for _ in headers)
        col_list = ','.join(q_ident(h) for h in headers)
        sql = f'INSERT INTO dbo.{q_ident(table)} ({col_list}) VALUES ({placeholders})'
        batch: list[tuple] = []
        read = 0
        with path.open('r', encoding='utf-8-sig', newline='') as stream:
            reader = csv.reader(stream)
            next(reader, None)  # header
            for row in reader:
                read += 1
                if len(row) < len(headers):
                    row = row + [''] * (len(headers) - len(row))
                elif len(row) > len(headers):
                    row = row[: len(headers)]
                batch.append(tuple((c if c != '' else None) for c in row))
                if len(batch) >= CHUNK:
                    cur.executemany(sql, batch)
                    conn.commit()
                    batch.clear()
                    if read % 50_000 == 0:
                        print(f'  … {path.name}: {read:,} rows', flush=True)
            if batch:
                cur.executemany(sql, batch)
                conn.commit()
        cur.execute(f'SELECT COUNT_BIG(*) FROM dbo.{q_ident(table)} WITH (NOLOCK)')
        count = int(cur.fetchone()[0])
        return {
            'file': path.name,
            'table': table,
            'columns': len(headers),
            'read': read,
            'rows': count,
            'seconds': round(time.perf_counter() - t0, 1),
        }
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--dir', default=str(DEFAULT_DIR))
    parser.add_argument('--only', action='append', default=[])
    parser.add_argument('--skip-existing', action='store_true')
    args = parser.parse_args()
    folder = Path(args.dir)
    if not folder.is_dir():
        print(f'Folder not found: {folder}', file=sys.stderr)
        return 2

    files = sorted(folder.glob('*.csv'), key=lambda p: p.name.casefold())
    if args.only:
        wanted = {x.casefold() for x in args.only}
        files = [p for p in files if p.name.casefold() in wanted]
    if not files:
        print('No CSV files to load.')
        return 1

    # Ensure DB exists
    master = connect('master')
    try:
        master.autocommit = True
        cur = master.cursor()
        cur.execute(
            "IF DB_ID(N'Ticketing') IS NULL CREATE DATABASE [Ticketing]"
        )
    finally:
        master.close()

    existing: set[str] = set()
    if args.skip_existing:
        conn = connect()
        try:
            cur = conn.cursor()
            cur.execute('SELECT name FROM sys.tables')
            existing = {str(r[0]).casefold() for r in cur.fetchall()}
        finally:
            conn.close()

    print(f'Server={SERVER}  Database={DATABASE}')
    print(f'Folder={folder}  files={len(files)}')
    print('')
    results = []
    for path in files:
        table = table_name_for(path)
        if args.skip_existing and table.casefold() in existing:
            print(f'SKIP {path.name} (table {table} exists)')
            continue
        size_mb = path.stat().st_size / (1024 * 1024)
        print(f'LOAD {path.name} ({size_mb:.1f} MB) -> dbo.{table} …', flush=True)
        try:
            info = load_one(path, replace=True)
            results.append(info)
            print(
                f"  OK dbo.{info['table']}: read={info['read']:,} "
                f"rows={info['rows']:,} cols={info['columns']} "
                f"in {info['seconds']}s",
                flush=True,
            )
        except Exception as exc:
            print(f'  FAIL {path.name}: {exc}', flush=True)
            results.append({'file': path.name, 'error': str(exc)})

    print('')
    ok = [r for r in results if 'error' not in r]
    bad = [r for r in results if 'error' in r]
    print(f'Done: {len(ok)} ok, {len(bad)} failed')
    if bad:
        for item in bad:
            print(f"  - {item['file']}: {item['error']}")
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

# Ticket Analysis

ServiceManager source for Ticket Analysis and the related service catalog.

Operational data is not included. Ticket exports, SDM downloads, uploaded media, logs, database dumps, and runtime folders stay outside this repository.

## Requirements

- Python 3
- SQL Server with ODBC Driver 17
- Packages from `requirements.txt`

## Configuration

Set these environment variables before starting the app:

- `DJANGO_SECRET_KEY`
- `DB_HOST`
- `DB_NAME`
- `DB_USER`
- `DB_PASSWORD`
- `MAGICDATA_DB_HOST`, `MAGICDATA_DB_NAME`, `MAGICDATA_DB_USER`, `MAGICDATA_DB_PASSWORD` when MagicData is separate
- `INFRASTRUCTURE_PASSWORD`
- `TRIGGER_MANAGEMENT_PASSWORD`
- `TAN_SFTP_PASSWORD` when SFTP import is used

## Run

```powershell
python -m pip install -r requirements.txt
python manage.py migrate
python serve.py
```

The local server listens on `127.0.0.1:8090` unless `HOST` and `PORT` are set.

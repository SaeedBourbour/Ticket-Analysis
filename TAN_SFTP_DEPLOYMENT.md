# Ticket Analysis New — SFTP deployment

## Required server configuration

Set these values in the environment of both the web application service and any
Windows Scheduled Task that runs the sync command:

```powershell
$env:TAN_SFTP_PASSWORD = '<secret supplied by operations>'
$env:TAN_SFTP_HOST_KEY = 'SHA256:<fingerprint verified by the SFTP owner>'
```

Do not put the password in `.env`, source code, a migration, a command line, or
Task Scheduler arguments. Configure it through the service account/environment
secret mechanism. `TAN_SFTP_HOST_KEY` may instead be saved in the Management UI.

The application deliberately refuses to connect without a trusted host-key
fingerprint. Obtain and verify that fingerprint with the SFTP/server owner over
an independent channel before the first sync.

## Offline installation

Copy the application files and `offline_packages/tan_sftp_wheels`, then run:

```powershell
.\WF\Scripts\python.exe -m pip install --no-index `
  --find-links .\ServiceManager\offline_packages\tan_sftp_wheels `
  paramiko==3.5.1
.\WF\Scripts\python.exe .\ServiceManager\manage.py migrate
.\WF\Scripts\python.exe .\ServiceManager\manage.py check
```

Restart the application service after migration. Open:

`/services/management/ticket-analysis-new-sftp/`

Confirm host, port `22222`, user `ics-bi`, remote path
`/home/ics-bi/SDM_Data`, fingerprint, interval, and secret status. Run
**Test connection**, then **Validate only**, then **Force full sync**.

## Commands and scheduling

Validation without publication:

```powershell
python manage.py sync_ticket_analysis_new_sftp --dry-run
```

First full import:

```powershell
python manage.py sync_ticket_analysis_new_sftp --full
```

Optional Windows Task Scheduler safety net (run every five minutes; the command
honors the interval and enabled flag configured in Management):

```powershell
python manage.py sync_ticket_analysis_new_sftp --scheduled
```

The web process also has a one-minute due-checker. A database lease ensures only
one process imports at a time.

## Publication and rollback behavior

- SFTP is the only business-data source for Ticket Analysis New.
- CSV rows are preserved with their original column names in raw JSON storage.
- The UI reads normalized rows from the active local batch.
- A failed or partial import never changes the active batch.
- The current and previous successful raw/normalized batches are retained.
- To roll back, set `TicketAnalysisNewConfig.active_batch_id` to the previous
  successful run's `batch_id`, then rebuild the legacy snapshot or rerun that
  source export.

## Files to deploy

- `requirements.txt`
- `services/models.py`
- `services/migrations/0092_tan_sftp_import.py`
- `services/apps.py` (already starts the scheduler)
- `services/urls.py`
- `services/ticket_analysis_new_sftp.py`
- `services/ticket_analysis_new_import.py`
- `services/ticket_analysis_new_sync.py`
- `services/ticket_analysis_new_source.py`
- `services/ticket_analysis_new_sdm.py`
- `services/ticket_analysis_new_workflow.py`
- `services/ticket_analysis_new_metrics.py`
- `services/ticket_analysis_new_qa.py`
- `services/ticket_analysis_new_views.py`
- `services/ticket_analysis_new_management.py`
- `services/management/commands/sync_ta_new_sdm.py`
- `services/management/commands/sync_ticket_analysis_new_sftp.py`
- `services/templates/services/base.html`
- `services/templates/services/magicdata_tables.html`
- `services/templates/services/ticket_analysis_new_sftp_management.html`
- `services/test_ticket_analysis_new_sftp.py`
- `offline_packages/tan_sftp_wheels/*`

## Verification

After a successful import, check that Management reports:

- 13 imported files
- a non-empty active batch
- non-zero tickets and workflow events
- zero or reviewed rejected rows

Then verify All Tickets, Actions & Logs, Workflow Tickets (including Records),
tag filters, Admin Queue, Work Audit, and QA. SQL/RPT source selection now
returns HTTP 410 and cannot replace the SFTP source.

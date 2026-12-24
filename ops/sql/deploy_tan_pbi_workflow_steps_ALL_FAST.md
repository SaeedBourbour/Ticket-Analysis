# VW_TAN_PBI_WORKFLOW_STEPS_ALL — Fact/Dim FAST (no Jalali)

Do **not** run the old monolithic `*_ALL_SFTP*.sql` script (29+ min / hangs).

## Deploy (ops)

From ServiceManager app root (after copying files from the ZIP):

```bat
python manage.py deploy_tan_pbi_workflow_steps_all_fast --skip-checks
```

Expected: ~5–10 minutes on a typical ops DB (local test: ~8 min for ~960k step rows / ~175k tickets).

## Objects

| Object | Role |
|--------|------|
| `_dim_tan_um_user` / `_dim_tan_um_group` / `_dim_tan_operator` / `_dim_tan_formconf` | Name + form-option dims |
| `tan_dim_ticket` | One row per process (ticket header) |
| `tan_fact_workflow_step` | One row per PROCESS_RECORD step |
| `tan_pbi_workflow_steps_all` | Denormalized Power BI Import table |
| `VW_TAN_PBI_WORKFLOW_STEPS_ALL` | Thin view over publish table |
| `VW_TAN_PBI_WORKFLOW_STEPS_CURRENT` | Same (compat) |

No Shamsi/Jalali columns. All Ticket Types present as `tan_sftp_TBL_WF*_DATASOURCE`.

## Power BI

Import / DirectQuery: `dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL` or `dbo.tan_pbi_workflow_steps_all`.

VW_TAN_PBI_WORKFLOW_STEPS_ALL
=============================

Grain: one row per NF_SYS_PROCESS_RECORD step.
Join: every tan_sftp_TBL_WF*_DATASOURCE  INNER/via DimTicket on PROCESSID
      + tan_sftp_NF_SYS_PROCESS_RECORD on PROCESSID.

Required datasource stems (used when present on WF):
  TBL_WFAI, WFCDA, WFDBR, WFDC, WFDCIM, WFDR, WFHDR, WFIGM, WFIPBB, WFIRM,
  WFNR, WFNSI, WFOPS, WFOS, WFOSR, WFPMP, WFPMR, WFPRJ, WFPSB, WFPSR,
  WFRA, WFSCM, WFSEC, WFSTR, WFVDI, WFVIR, WFVMR, WFVRA, WFWAN, WFZBX
  (_DATASOURCE suffix)

Report columns (spec image):
  Ticket ID, Title, Service Catalog, Workflow Name, Ticket Type, Project Name,
  Create Time, Current Status, Current Assignee, Action, Phase, Status,
  Next Phase, Assign To, Running Activity, Manager, Start Time, End Time,
  Last Step Time, Last Step Flag, Finish Time, Step Age, Step Age (Running), Age

Deploy (ops — do NOT run old monolithic ALL_SFTP.sql):
  python manage.py deploy_tan_pbi_workflow_steps_all_fast --skip-checks

Objects:
  tan_dim_ticket / tan_fact_workflow_step / tan_pbi_workflow_steps_all
  VW_TAN_PBI_WORKFLOW_STEPS_ALL  (= thin view over publish table)
  VW_TAN_PBI_WORKFLOW_STEPS_CURRENT (compat alias)

Query:
  SELECT TOP 100 * FROM dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL WITH (NOLOCK);

import os
import re
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'ServiceManager.settings')
django.setup()

from services.ticket_analysis_new_bi_view import build_vw_tan_bi_ticket_steps_sql

body = build_vw_tan_bi_ticket_steps_sql().replace("N'MCI-%%'", "N'MCI-%'")
for old, new in {
    '[Create Time (Shamsi)]': '[Create Time (Jalali)]',
    '[Start Time (Shamsi)]': '[Start Time (Jalali)]',
    '[End Time (Shamsi)]': '[End Time (Jalali)]',
    '[Last Step Time (Shamsi)]': '[Last Step Time (Jalali)]',
    '[Finish Time (Shamsi)]': '[Finish Time (Jalali)]',
}.items():
    body = body.replace(f' AS {old}', f' AS {new}')

# Point UM applies at dim tables
body = re.sub(
    r'FROM dbo\.\[tan_sftp_TBL_UM_USER\] AS u WITH \(NOLOCK\)\s+'
    r'WHERE (?P<uid>[^\n]+)\s+IS NOT NULL\s+'
    r'AND LTRIM\(RTRIM\(CONVERT\(nvarchar\(80\), u\.USER_ID\)\)\) = (?P=uid)\s+'
    r'ORDER BY CASE WHEN u\.PROCESSID = [^\n]+ THEN 0 ELSE 1 END',
    r'FROM dbo.[_dim_tan_um_user] AS u WITH (NOLOCK)\n'
    r'            WHERE \g<uid> IS NOT NULL\n'
    r'              AND u.USER_ID = \g<uid>',
    body,
    flags=re.I,
)
body = re.sub(
    r'FROM dbo\.\[tan_sftp_TBL_UM_GROUP\] AS g WITH \(NOLOCK\)\s+'
    r'WHERE (?P<gid>[^\n]+)\s+IS NOT NULL\s+'
    r'AND LTRIM\(RTRIM\(CONVERT\(nvarchar\(80\), g\.GROUP_ID\)\)\) = (?P=gid)\s+'
    r'ORDER BY CASE WHEN g\.PROCESSID = [^\n]+ THEN 0 ELSE 1 END',
    r'FROM dbo.[_dim_tan_um_group] AS g WITH (NOLOCK)\n'
    r'            WHERE \g<gid> IS NOT NULL\n'
    r'              AND g.GROUP_ID = \g<gid>',
    body,
    flags=re.I,
)
body = body.replace(
    "COALESCE(\n                    NULLIF(LTRIM(RTRIM(g.GROUP_NAME)), N''),\n"
    "                    NULLIF(LTRIM(RTRIM(g.FULLNAME)), N'')\n"
    "                ) AS full_name\n            FROM dbo.[_dim_tan_um_group]",
    "g.GROUP_NAME AS full_name\n            FROM dbo.[_dim_tan_um_group]",
)

# Point OPERATORID fallback at operator dim (covers ids missing from UM_USER)
body = body.replace(
    'FROM dbo.[tan_sftp_NF_SYS_PROCESS_RECORD] AS op WITH (NOLOCK)',
    'FROM dbo.[_dim_tan_operator] AS op WITH (NOLOCK)',
)
body = body.replace(
    'LTRIM(RTRIM(CONVERT(nvarchar(80), op.OPERATORID))) = ',
    'op.OPERATORID = ',
)
# Nuke any accidental Python-style escapes that break T-SQL
body = body.replace("N\\'\\'", "N''")
body = body.replace("N\\'", "N'")

marker = '\nFROM steps AS s\nINNER JOIN ds'
pos = body.rfind(marker)
if pos < 0:
    raise SystemExit('marker not found')
body_into = body[:pos] + '\nINTO dbo.tan_pbi_workflow_steps_all_stg' + body[pos:]

header = r'''/*
  VW_TAN_PBI_WORKFLOW_STEPS_ALL — SFTP کامل + resolve نام
  ========================================================
  Current Assignee / Assign To / Creator:
    1) UM_USER / UM_GROUP
    2) fallback: OPERATORID → OPERATORNAME از PROCESS_RECORD
  Operator: مستقیم از NF_SYS_PROCESS_RECORD.OPERATORNAME
  Creator: از NF_SYS_PROCESS.CREATORID (resolve شده)

  پیش‌نیاز: deploy_tan_shamsi.sql
  اجرا: کل فایل F5 (چند دقیقه)
*/
SET NOCOUNT ON;
SET LOCK_TIMEOUT 600000;
GO

IF OBJECT_ID(N'dbo.tan_shamsi', N'IF') IS NULL
BEGIN
    RAISERROR(N'dbo.tan_shamsi missing — run deploy_tan_shamsi.sql first', 16, 1);
    RETURN;
END
GO

IF OBJECT_ID(N'dbo._dim_tan_um_user_stg', N'U') IS NOT NULL DROP TABLE dbo._dim_tan_um_user_stg;
IF OBJECT_ID(N'dbo._dim_tan_um_group_stg', N'U') IS NOT NULL DROP TABLE dbo._dim_tan_um_group_stg;
IF OBJECT_ID(N'dbo._dim_tan_operator_stg', N'U') IS NOT NULL DROP TABLE dbo._dim_tan_operator_stg;

SELECT
    LTRIM(RTRIM(CONVERT(nvarchar(80), USER_ID))) AS USER_ID,
    MAX(NULLIF(LTRIM(RTRIM(FULLNAME)), N'')) AS FULLNAME,
    MAX(NULLIF(LTRIM(RTRIM(USERNAME)), N'')) AS USERNAME
INTO dbo._dim_tan_um_user_stg
FROM dbo.tan_sftp_TBL_UM_USER WITH (NOLOCK)
WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), USER_ID))), N'') IS NOT NULL
GROUP BY LTRIM(RTRIM(CONVERT(nvarchar(80), USER_ID)));
CREATE UNIQUE CLUSTERED INDEX IX__dim_tan_um_user_stg ON dbo._dim_tan_um_user_stg(USER_ID);

SELECT
    LTRIM(RTRIM(CONVERT(nvarchar(80), GROUP_ID))) AS GROUP_ID,
    MAX(COALESCE(NULLIF(LTRIM(RTRIM(GROUP_NAME)), N''), NULLIF(LTRIM(RTRIM(FULLNAME)), N''))) AS GROUP_NAME
INTO dbo._dim_tan_um_group_stg
FROM dbo.tan_sftp_TBL_UM_GROUP WITH (NOLOCK)
WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), GROUP_ID))), N'') IS NOT NULL
GROUP BY LTRIM(RTRIM(CONVERT(nvarchar(80), GROUP_ID)));
CREATE UNIQUE CLUSTERED INDEX IX__dim_tan_um_group_stg ON dbo._dim_tan_um_group_stg(GROUP_ID);

/* covers user ids that are NOT in UM_USER (most assignees) */
SELECT
    LTRIM(RTRIM(CONVERT(nvarchar(80), OPERATORID))) AS OPERATORID,
    MAX(NULLIF(LTRIM(RTRIM(OPERATORNAME)), N'')) AS OPERATORNAME
INTO dbo._dim_tan_operator_stg
FROM dbo.tan_sftp_NF_SYS_PROCESS_RECORD WITH (NOLOCK)
WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), OPERATORID))), N'') IS NOT NULL
  AND NULLIF(LTRIM(RTRIM(OPERATORNAME)), N'') IS NOT NULL
GROUP BY LTRIM(RTRIM(CONVERT(nvarchar(80), OPERATORID)));
CREATE UNIQUE CLUSTERED INDEX IX__dim_tan_operator_stg ON dbo._dim_tan_operator_stg(OPERATORID);

BEGIN TRY IF OBJECT_ID(N'dbo._dim_tan_um_user', N'U') IS NOT NULL DROP TABLE dbo._dim_tan_um_user; END TRY BEGIN CATCH END CATCH
BEGIN TRY IF OBJECT_ID(N'dbo._dim_tan_um_group', N'U') IS NOT NULL DROP TABLE dbo._dim_tan_um_group; END TRY BEGIN CATCH END CATCH
BEGIN TRY IF OBJECT_ID(N'dbo._dim_tan_operator', N'U') IS NOT NULL DROP TABLE dbo._dim_tan_operator; END TRY BEGIN CATCH END CATCH

EXEC sys.sp_rename N'dbo._dim_tan_um_user_stg', N'_dim_tan_um_user';
EXEC sys.sp_rename N'dbo._dim_tan_um_group_stg', N'_dim_tan_um_group';
EXEC sys.sp_rename N'dbo._dim_tan_operator_stg', N'_dim_tan_operator';
PRINT N'OK dims (UM user/group + operator)';
GO

IF OBJECT_ID(N'dbo.tan_pbi_workflow_steps_all_stg', N'U') IS NOT NULL DROP TABLE dbo.tan_pbi_workflow_steps_all_stg;
GO

'''

footer = r'''
GO

IF OBJECT_ID(N'dbo.tan_pbi_workflow_steps_all_stg', N'U') IS NULL
BEGIN
    RAISERROR(N'Materialize failed — tan_pbi_workflow_steps_all_stg missing', 16, 1);
    RETURN;
END

CREATE CLUSTERED INDEX IX_tan_pbi_wf_all_stg_create
ON dbo.tan_pbi_workflow_steps_all_stg ([Create Time], [Ticket ID]);
CREATE NONCLUSTERED INDEX IX_tan_pbi_wf_all_stg_ticket
ON dbo.tan_pbi_workflow_steps_all_stg ([Ticket ID]);

BEGIN TRY IF OBJECT_ID(N'dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL', N'V') IS NOT NULL DROP VIEW dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL; END TRY BEGIN CATCH END CATCH
BEGIN TRY IF OBJECT_ID(N'dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT', N'V') IS NOT NULL DROP VIEW dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT; END TRY BEGIN CATCH END CATCH
BEGIN TRY IF OBJECT_ID(N'dbo.tan_pbi_workflow_steps_all', N'U') IS NOT NULL DROP TABLE dbo.tan_pbi_workflow_steps_all; END TRY BEGIN CATCH END CATCH

EXEC sys.sp_rename N'dbo.tan_pbi_workflow_steps_all_stg', N'tan_pbi_workflow_steps_all';
PRINT N'OK tan_pbi_workflow_steps_all';
GO

CREATE OR ALTER VIEW dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL
AS
SELECT * FROM dbo.tan_pbi_workflow_steps_all WITH (NOLOCK);
GO

CREATE OR ALTER VIEW dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT
AS
SELECT * FROM dbo.tan_pbi_workflow_steps_all WITH (NOLOCK);
GO

SELECT COUNT_BIG(*) AS row_count, COUNT(DISTINCT [Ticket ID]) AS distinct_tickets
FROM dbo.tan_pbi_workflow_steps_all WITH (NOLOCK);

SELECT TOP (30)
    [Ticket ID], [Creator], [Current Assignee], [Assign To], [Operator], [Operator ID],
    [Phase], [Status], [Action]
FROM dbo.tan_pbi_workflow_steps_all WITH (NOLOCK)
ORDER BY [Create Time] DESC;

SELECT
    SUM(CASE WHEN [Current Assignee] LIKE N'user:%' OR [Current Assignee] LIKE N'group:%' THEN 1 ELSE 0 END) AS unresolved_assignee,
    SUM(CASE WHEN [Assign To] LIKE N'user:%' OR [Assign To] LIKE N'group:%' THEN 1 ELSE 0 END) AS unresolved_assign_to,
    SUM(CASE WHEN [Creator] LIKE N'user:%' OR [Creator] LIKE N'group:%' OR [Creator] NOT LIKE N'%[^0-9]%' THEN 1 ELSE 0 END) AS unresolved_creator_guess,
    COUNT_BIG(*) AS total
FROM dbo.tan_pbi_workflow_steps_all WITH (NOLOCK);
GO
'''

path = os.path.join(os.path.dirname(__file__), 'deploy_vw_tan_pbi_workflow_steps_ALL_SFTP.sql')
with open(path, 'w', encoding='utf-8') as f:
    f.write(header)
    f.write(body_into.strip())
    f.write(footer)

text = open(path, encoding='utf-8').read()
print('wrote', path, os.path.getsize(path))
print('Creator col', '[Creator]' in text)
print('Operator col', '[Operator]' in text)
print('operator dim', text.count('_dim_tan_operator'))
print('record fallback left', 'tan_sftp_NF_SYS_PROCESS_RECORD] AS op' in text)

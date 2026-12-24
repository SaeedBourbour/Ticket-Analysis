/*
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

WITH period_process AS (
    SELECT
        p.PROCESSID AS process_id,
        TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.CREATETIME)), N'')) AS create_time,
        CASE
            WHEN LOWER(LTRIM(RTRIM(p.PROCESSSTATUS))) IN (N'completed', N'complete', N'closed', N'done')
                THEN TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.ENDTIME)), N''))
            ELSE NULL
        END AS finish_time,
        CASE
            WHEN LOWER(LTRIM(RTRIM(p.PROCESSSTATUS))) IN (N'completed', N'complete', N'closed', N'done')
                THEN N'Completed'
            WHEN LOWER(LTRIM(RTRIM(p.PROCESSSTATUS))) IN (
                N'abort', N'aborted', N'deleted', N'cancelled', N'canceled'
            ) THEN N'Aborted'
            ELSE N'Running'
        END AS current_status,
        p.PARTICIPANT AS participant,
        LTRIM(RTRIM(p.[CREATORID])) AS creator_id
    FROM dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK)
    WHERE p.ORDERID LIKE N'MCI-%'
      AND TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.CREATETIME)), N'')) IS NOT NULL
      
),
ds AS (
    SELECT
                N'AI' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CAITITLE_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'AI Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFAI_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFAI_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'CDA' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CDACTITLE_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'CDA Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFCDA_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFCDA_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'DBR' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CDBRTITLE_])), N''), NULLIF(LTRIM(RTRIM(d.[CDBRAPDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[CDBRDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[SECDBRDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'DBR Requests' AS service_catalog,
                wf_type.option_label AS workflow_name,
                N'TBL_WFDBR_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFDBR_DATASOURCE] AS d WITH (NOLOCK)
            OUTER APPLY (
    SELECT TOP (1)
        NULLIF(NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N''), N'None') AS option_label
    FROM dbo.[tan_sftp_TBL_FORMCONF_OPTIONS] AS f WITH (NOLOCK)
    WHERE f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CDBRREQUESTTYPE_])))
    ORDER BY f.tan_row_id DESC
) AS wf_type
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'DC' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CDCTITLE_])), N''), NULLIF(LTRIM(RTRIM(d.[CDCDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'DC Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFDC_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFDC_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'DCIM' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CDCIMTITLE_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'DCIM Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFDCIM_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFDCIM_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'DR' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CDRTITLE_])), N''), NULLIF(LTRIM(RTRIM(d.[APDRDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[CDRDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[MANDRDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[SEDRDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[SERVDRDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'DR Requests' AS service_catalog,
                wf_type.option_label AS workflow_name,
                N'TBL_WFDR_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFDR_DATASOURCE] AS d WITH (NOLOCK)
            OUTER APPLY (
    SELECT TOP (1)
        NULLIF(NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N''), N'None') AS option_label
    FROM dbo.[tan_sftp_TBL_FORMCONF_OPTIONS] AS f WITH (NOLOCK)
    WHERE f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CDRREQUESTTYP_])))
    ORDER BY f.tan_row_id DESC
) AS wf_type
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'HDR' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CHDRTITLE_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'HDR Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFHDR_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFHDR_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'IGM' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CIGMTITLE_])), N''), NULLIF(LTRIM(RTRIM(d.[IGRHDTITLE_])), N''), NULLIF(LTRIM(RTRIM(d.[AIGRDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[CGIMDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[CONFIGRDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[PIGRDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[PIGRFIVEDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[PIGROMDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'IGM Requests' AS service_catalog,
                wf_type.option_label AS workflow_name,
                N'TBL_WFIGM_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFIGM_DATASOURCE] AS d WITH (NOLOCK)
            OUTER APPLY (
    SELECT TOP (1)
        NULLIF(NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N''), N'None') AS option_label
    FROM dbo.[tan_sftp_TBL_FORMCONF_OPTIONS] AS f WITH (NOLOCK)
    WHERE f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.[IGRREQUESTTYPEOPTION_])))
    ORDER BY f.tan_row_id DESC
) AS wf_type
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'IPBB' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[AIPBBDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[AIPBBDESCRIPTIONTHRE_])), N''), NULLIF(LTRIM(RTRIM(d.[AIPBBDESCRIPTIONTOW_])), N''), NULLIF(LTRIM(RTRIM(d.[CIPBBDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[MIPBBDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'IPBB Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFIPBB_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFIPBB_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'IRM' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CIRMTITLE_])), N''), NULLIF(LTRIM(RTRIM(d.[AIRMTHREEDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[CIRMDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[CNFDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[DIRECTIRMDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[PIRMTWODESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'IRM Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFIRM_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFIRM_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'NR' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CNRTITLE_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CNRPROJECTNAME_])), N''), NULLIF(LTRIM(RTRIM(d.[CNRPROJECTLIST_])), N''), NULLIF(LTRIM(RTRIM(d.[CNRPROJECTCUSTOM_])), N''), N'') AS project_name,
                N'Network Requests' AS service_catalog,
                COALESCE(wf_type.option_label, CASE WHEN wf_policy.option_label = N'Default Policy' THEN wf_policy.option_label END) AS workflow_name,
                N'TBL_WFNR_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFNR_DATASOURCE] AS d WITH (NOLOCK)
            OUTER APPLY (
    SELECT TOP (1)
        NULLIF(NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N''), N'None') AS option_label
    FROM dbo.[tan_sftp_TBL_FORMCONF_OPTIONS] AS f WITH (NOLOCK)
    WHERE f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CNRNETWORKTYPE_])))
    ORDER BY f.tan_row_id DESC
) AS wf_type
OUTER APPLY (
    SELECT TOP (1)
        NULLIF(NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N''), N'None') AS option_label
    FROM dbo.[tan_sftp_TBL_FORMCONF_OPTIONS] AS f WITH (NOLOCK)
    WHERE f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CNRNETWORKPROCESS_])))
    ORDER BY f.tan_row_id DESC
) AS wf_policy
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'NSI' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CNISTITLE_])), N''), NULLIF(LTRIM(RTRIM(d.[ASSNAKINSDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[NISPPDDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[NSIMATERIALDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CNSIPROJECTNAME_])), N''), N'') AS project_name,
                N'Network Security Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFNSI_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFNSI_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'OPS' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[COPSHIFTRTITLE_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[COPCPROJECTNAME_])), N''), NULLIF(LTRIM(RTRIM(d.[CROCPPROJECTNAME_])), N''), NULLIF(LTRIM(RTRIM(d.[COPCOTHERPROJECTNAME_])), N''), N'') AS project_name,
                N'OpenShift Requests' AS service_catalog,
                wf_type.option_label AS workflow_name,
                N'TBL_WFOPS_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFOPS_DATASOURCE] AS d WITH (NOLOCK)
            OUTER APPLY (
    SELECT TOP (1)
        NULLIF(NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N''), N'None') AS option_label
    FROM dbo.[tan_sftp_TBL_FORMCONF_OPTIONS] AS f WITH (NOLOCK)
    WHERE f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.[OPENSHIFTRREQUESTTYPE_])))
    ORDER BY f.tan_row_id DESC
) AS wf_type
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'OS' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[OSANALYZEINFRADESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'OS Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFOS_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFOS_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'OSR' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[COSRTITLE_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[COSRRELATEDPROJECT_])), N''), N'') AS project_name,
                N'Operational Service Requests' AS service_catalog,
                wf_type.option_label AS workflow_name,
                N'TBL_WFOSR_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFOSR_DATASOURCE] AS d WITH (NOLOCK)
            OUTER APPLY (
    SELECT TOP (1)
        NULLIF(NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N''), N'None') AS option_label
    FROM dbo.[tan_sftp_TBL_FORMCONF_OPTIONS] AS f WITH (NOLOCK)
    WHERE f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.[COSRREQUESTTYPE_])))
    ORDER BY f.tan_row_id DESC
) AS wf_type
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'PMP' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CPMPTITLE_])), N''), NULLIF(LTRIM(RTRIM(d.[CPMPDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'PMP Requests' AS service_catalog,
                wf_type.option_label AS workflow_name,
                N'TBL_WFPMP_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFPMP_DATASOURCE] AS d WITH (NOLOCK)
            OUTER APPLY (
    SELECT TOP (1)
        NULLIF(NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N''), N'None') AS option_label
    FROM dbo.[tan_sftp_TBL_FORMCONF_OPTIONS] AS f WITH (NOLOCK)
    WHERE f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CPMPREQUESTTYPE_])))
    ORDER BY f.tan_row_id DESC
) AS wf_type
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'PMR' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CPMRTITLE_])), N''), NULLIF(LTRIM(RTRIM(d.[CPMRTITLEPOWEROFF_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CPMRPROJECTNAME_])), N''), N'') AS project_name,
                N'Physical Machine Requests' AS service_catalog,
                wf_type.option_label AS workflow_name,
                N'TBL_WFPMR_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFPMR_DATASOURCE] AS d WITH (NOLOCK)
            OUTER APPLY (
    SELECT TOP (1)
        NULLIF(NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N''), N'None') AS option_label
    FROM dbo.[tan_sftp_TBL_FORMCONF_OPTIONS] AS f WITH (NOLOCK)
    WHERE f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CPMRREQUESTTYPE_])))
    ORDER BY f.tan_row_id DESC
) AS wf_type
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'PRJ' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CPRJTITLE_])), N''), NULLIF(LTRIM(RTRIM(d.[CPRJDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'PRJ Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFPRJ_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFPRJ_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'PSB' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CPSBTITLE_])), N''), NULLIF(LTRIM(RTRIM(d.[ABRDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[CPSBDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[PBRDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[PBREIGHTDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[PBRFIVEDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[PBRNINEDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[PBRSEVENDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'PSB Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFPSB_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFPSB_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'PSR' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[BWTITLE_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CPSRPROJECTCUSTOM_])), N''), N'') AS project_name,
                N'Platform Service Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFPSR_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFPSR_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'RA' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[RACTITLE_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'RA Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFRA_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFRA_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'SCM' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[SCMTITLE_])), N''), NULLIF(LTRIM(RTRIM(d.[DESSCMDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[DRSCMDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(d.[SCMTECHDESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'SCM Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFSCM_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFSCM_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'SEC' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[SECCTITLE_])), N''), NULLIF(LTRIM(RTRIM(d.[CODESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'SEC Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFSEC_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFSEC_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'STR' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CSTRTITLE_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'STR Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFSTR_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFSTR_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'VDI' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CVDITITLE_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'VDI Requests' AS service_catalog,
                wf_type.option_label AS workflow_name,
                N'TBL_WFVDI_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFVDI_DATASOURCE] AS d WITH (NOLOCK)
            OUTER APPLY (
    SELECT TOP (1)
        NULLIF(NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N''), N'None') AS option_label
    FROM dbo.[tan_sftp_TBL_FORMCONF_OPTIONS] AS f WITH (NOLOCK)
    WHERE f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CVDIREQUESTTYPE_])))
    ORDER BY f.tan_row_id DESC
) AS wf_type
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'VIR' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'VIR Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFVIR_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFVIR_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'VMR' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CVMTITLE_])), N''), NULLIF(LTRIM(RTRIM(d.[CVMRDECRIPTION_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CVMRPROJECTNAME_])), N''), NULLIF(LTRIM(RTRIM(d.[CVMRMAINPROJECT_])), N''), NULLIF(LTRIM(RTRIM(d.[VMRPROJECTNAMEMULTITWO_])), N''), N'') AS project_name,
                N'VM Requests' AS service_catalog,
                wf_type.option_label AS workflow_name,
                N'TBL_WFVMR_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFVMR_DATASOURCE] AS d WITH (NOLOCK)
            OUTER APPLY (
    SELECT TOP (1)
        NULLIF(NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N''), N'None') AS option_label
    FROM dbo.[tan_sftp_TBL_FORMCONF_OPTIONS] AS f WITH (NOLOCK)
    WHERE f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CVMREQUESTTYPE_])))
    ORDER BY f.tan_row_id DESC
) AS wf_type
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'VRA' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CVRATITLE_])), N''), NULLIF(LTRIM(RTRIM(d.[AVRATWODESCRIPTION_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'VRA Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFVRA_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFVRA_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'WAN' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CWANTITLE_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'WAN Requests' AS service_catalog,
                CAST(NULL AS nvarchar(200)) AS workflow_name,
                N'TBL_WFWAN_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFWAN_DATASOURCE] AS d WITH (NOLOCK)
            
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
UNION ALL
SELECT
                N'ZBX' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) AS ticket_id,
                COALESCE(NULLIF(LTRIM(RTRIM(d.[CZBXTITLE_])), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N'') AS title,
                N'' AS project_name,
                N'Zabbix Requests' AS service_catalog,
                wf_type.option_label AS workflow_name,
                N'TBL_WFZBX_DATASOURCE' AS source_table
            FROM dbo.[tan_sftp_TBL_WFZBX_DATASOURCE] AS d WITH (NOLOCK)
            OUTER APPLY (
    SELECT TOP (1)
        NULLIF(NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N''), N'None') AS option_label
    FROM dbo.[tan_sftp_TBL_FORMCONF_OPTIONS] AS f WITH (NOLOCK)
    WHERE f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CZBXREQUESTTYPE_])))
    ORDER BY f.tan_row_id DESC
) AS wf_type
            LEFT JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK) ON p.PROCESSID = d.PROCESSID
            WHERE LTRIM(RTRIM(COALESCE(NULLIF(LTRIM(RTRIM(d.[ORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[CUSTOMORDERID])), N''), NULLIF(LTRIM(RTRIM(d.[PROCESSID])), N'')))) LIKE N'MCI-%'
),
steps AS (
    SELECT
        r.PROCESSID AS process_id,
        TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.[OPERATETIME])), N'')) AS end_time,
        NULLIF(LTRIM(RTRIM(r.[PERFORMMETHOD])), N'') AS action,
        NULLIF(LTRIM(RTRIM(r.[WORKITEMNAME])), N'') AS phase_raw,
        NULLIF(LTRIM(RTRIM(r.[BUSINESSSTATUS])), N'') AS step_status,
        NULLIF(LTRIM(RTRIM(r.[NEXTSTEP])), N'') AS next_phase,
        NULLIF(LTRIM(RTRIM(r.[ASSIGNTO])), N'') AS assign_to,
        NULLIF(LTRIM(RTRIM(r.[MEMO])), N'') AS memo,
        NULLIF(LTRIM(RTRIM(r.[OPERATORNAME])), N'') AS operator_name,
        NULLIF(LTRIM(RTRIM(r.[OPERATORID])), N'') AS operator_id,
        TRY_CONVERT(BIGINT, NULLIF(LTRIM(RTRIM(r.[_csv_ID])), N'')) AS record_id,
        ROW_NUMBER() OVER (
            PARTITION BY r.PROCESSID
            ORDER BY TRY_CONVERT(DATETIME2, NULLIF(LTRIM(RTRIM(r.[OPERATETIME])), N'')), TRY_CONVERT(BIGINT, NULLIF(LTRIM(RTRIM(r.[_csv_ID])), N''))
        ) AS step_no,
        ROW_NUMBER() OVER (
            PARTITION BY r.PROCESSID
            ORDER BY TRY_CONVERT(DATETIME2, NULLIF(LTRIM(RTRIM(r.[OPERATETIME])), N'')) DESC, TRY_CONVERT(BIGINT, NULLIF(LTRIM(RTRIM(r.[_csv_ID])), N'')) DESC
        ) AS step_rev,
        LAG(TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.[OPERATETIME])), N''))) OVER (
            PARTITION BY r.PROCESSID
            ORDER BY TRY_CONVERT(DATETIME2, NULLIF(LTRIM(RTRIM(r.[OPERATETIME])), N'')), TRY_CONVERT(BIGINT, NULLIF(LTRIM(RTRIM(r.[_csv_ID])), N''))
        ) AS prev_end_time,
        MAX(TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.[OPERATETIME])), N''))) OVER (
            PARTITION BY r.PROCESSID
        ) AS last_step_time,
        FIRST_VALUE(NULLIF(LTRIM(RTRIM(r.[PERFORMMETHOD])), N'')) OVER (
            PARTITION BY r.PROCESSID
            ORDER BY TRY_CONVERT(DATETIME2, NULLIF(LTRIM(RTRIM(r.[OPERATETIME])), N'')) DESC, TRY_CONVERT(BIGINT, NULLIF(LTRIM(RTRIM(r.[_csv_ID])), N'')) DESC
        ) AS current_phase
    FROM dbo.[tan_sftp_NF_SYS_PROCESS_RECORD] AS r WITH (NOLOCK)
    INNER JOIN period_process AS pp
        ON pp.process_id = r.PROCESSID
    WHERE r.PROCESSID IS NOT NULL
      AND r.PROCESSID <> N''
),
manager AS (
    SELECT process_id, operator_name AS manager
    FROM steps
    WHERE step_no = 2
      AND operator_name IS NOT NULL
),
hdr AS (
    SELECT
        pp.process_id,
        pp.create_time,
        pp.finish_time,
        pp.current_status,
        COALESCE(cur_grp.full_name, cur_user.full_name, cur_op.full_name, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(400), p.PARTICIPANT))), N'')) AS current_assignee,
        COALESCE(cre_user.full_name, cre_op.full_name, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(400), LTRIM(RTRIM(p.[CREATORID]))))), N'')) AS creator_name
    FROM period_process AS pp
    INNER JOIN dbo.[tan_sftp_NF_SYS_PROCESS] AS p WITH (NOLOCK)
        ON p.PROCESSID = pp.process_id
    
        OUTER APPLY (
            SELECT TOP (1)
                COALESCE(
                    NULLIF(LTRIM(RTRIM(u.FULLNAME)), N''),
                    NULLIF(LTRIM(RTRIM(u.USERNAME)), N'')
                ) AS full_name
            FROM dbo.[_dim_tan_um_user] AS u WITH (NOLOCK)
            WHERE CASE WHEN LOWER(LEFT(LTRIM(p.PARTICIPANT), 5)) = N'user:' THEN REPLACE(SUBSTRING(LTRIM(p.PARTICIPANT), 6, 40), N';', N'') ELSE NULL END IS NOT NULL
              AND u.USER_ID = CASE WHEN LOWER(LEFT(LTRIM(p.PARTICIPANT), 5)) = N'user:' THEN REPLACE(SUBSTRING(LTRIM(p.PARTICIPANT), 6, 40), N';', N'') ELSE NULL END
        ) AS cur_user
        
        OUTER APPLY (
            SELECT TOP (1)
                NULLIF(LTRIM(RTRIM(op.OPERATORNAME)), N'') AS full_name
            FROM dbo.[_dim_tan_operator] AS op WITH (NOLOCK)
            WHERE CASE WHEN LOWER(LEFT(LTRIM(p.PARTICIPANT), 5)) = N'user:' THEN REPLACE(SUBSTRING(LTRIM(p.PARTICIPANT), 6, 40), N';', N'') ELSE NULL END IS NOT NULL
              AND op.OPERATORID = CASE WHEN LOWER(LEFT(LTRIM(p.PARTICIPANT), 5)) = N'user:' THEN REPLACE(SUBSTRING(LTRIM(p.PARTICIPANT), 6, 40), N';', N'') ELSE NULL END
              AND NULLIF(LTRIM(RTRIM(op.OPERATORNAME)), N'') IS NOT NULL
        ) AS cur_op
        
    
        OUTER APPLY (
            SELECT TOP (1)
                g.GROUP_NAME AS full_name
            FROM dbo.[_dim_tan_um_group] AS g WITH (NOLOCK)
            WHERE CASE WHEN LOWER(LEFT(LTRIM(p.PARTICIPANT), 6)) = N'group:' THEN REPLACE(SUBSTRING(LTRIM(p.PARTICIPANT), 7, 40), N';', N'') ELSE NULL END IS NOT NULL
              AND g.GROUP_ID = CASE WHEN LOWER(LEFT(LTRIM(p.PARTICIPANT), 6)) = N'group:' THEN REPLACE(SUBSTRING(LTRIM(p.PARTICIPANT), 7, 40), N';', N'') ELSE NULL END
        ) AS cur_grp
        
    
        OUTER APPLY (
            SELECT TOP (1)
                COALESCE(
                    NULLIF(LTRIM(RTRIM(u.FULLNAME)), N''),
                    NULLIF(LTRIM(RTRIM(u.USERNAME)), N'')
                ) AS full_name
            FROM dbo.[_dim_tan_um_user] AS u WITH (NOLOCK)
            WHERE CASE WHEN LOWER(LEFT(LTRIM(LTRIM(RTRIM(p.[CREATORID]))), 6)) = N'group:' THEN NULL ELSE COALESCE(CASE WHEN LOWER(LEFT(LTRIM(LTRIM(RTRIM(p.[CREATORID]))), 5)) = N'user:' THEN REPLACE(SUBSTRING(LTRIM(LTRIM(RTRIM(p.[CREATORID]))), 6, 40), N';', N'') ELSE NULL END, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), LTRIM(RTRIM(p.[CREATORID]))))), N'')) END IS NOT NULL
              AND u.USER_ID = CASE WHEN LOWER(LEFT(LTRIM(LTRIM(RTRIM(p.[CREATORID]))), 6)) = N'group:' THEN NULL ELSE COALESCE(CASE WHEN LOWER(LEFT(LTRIM(LTRIM(RTRIM(p.[CREATORID]))), 5)) = N'user:' THEN REPLACE(SUBSTRING(LTRIM(LTRIM(RTRIM(p.[CREATORID]))), 6, 40), N';', N'') ELSE NULL END, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), LTRIM(RTRIM(p.[CREATORID]))))), N'')) END
        ) AS cre_user
        
        OUTER APPLY (
            SELECT TOP (1)
                NULLIF(LTRIM(RTRIM(op.OPERATORNAME)), N'') AS full_name
            FROM dbo.[_dim_tan_operator] AS op WITH (NOLOCK)
            WHERE CASE WHEN LOWER(LEFT(LTRIM(LTRIM(RTRIM(p.[CREATORID]))), 6)) = N'group:' THEN NULL ELSE COALESCE(CASE WHEN LOWER(LEFT(LTRIM(LTRIM(RTRIM(p.[CREATORID]))), 5)) = N'user:' THEN REPLACE(SUBSTRING(LTRIM(LTRIM(RTRIM(p.[CREATORID]))), 6, 40), N';', N'') ELSE NULL END, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), LTRIM(RTRIM(p.[CREATORID]))))), N'')) END IS NOT NULL
              AND op.OPERATORID = CASE WHEN LOWER(LEFT(LTRIM(LTRIM(RTRIM(p.[CREATORID]))), 6)) = N'group:' THEN NULL ELSE COALESCE(CASE WHEN LOWER(LEFT(LTRIM(LTRIM(RTRIM(p.[CREATORID]))), 5)) = N'user:' THEN REPLACE(SUBSTRING(LTRIM(LTRIM(RTRIM(p.[CREATORID]))), 6, 40), N';', N'') ELSE NULL END, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), LTRIM(RTRIM(p.[CREATORID]))))), N'')) END
              AND NULLIF(LTRIM(RTRIM(op.OPERATORNAME)), N'') IS NOT NULL
        ) AS cre_op
        
    
)
SELECT
    ds.ticket_id AS [Ticket ID],
    ds.process_id AS [PROCESSID],
    CASE
        WHEN NULLIF(ds.process_id, N'') IS NULL THEN NULL
        ELSE CONCAT(
            N'https://sdm.mci.ir/sdm/formconfig/WorkflowFormAll.jsp?processId=',
            ds.process_id,
            N'&isAuto='
        )
    END AS [OpenInSDM],
    ds.title AS [Title],
    ds.service_catalog AS [Service Catalog],
    ds.workflow_name AS [Workflow Name],
    ds.ticket_type AS [Ticket Type],
    NULLIF(ds.project_name, N'') AS [Project Name],
    hdr.create_time AS [Create Time],
    shamsi_create.shamsi AS [Create Time (Jalali)],
    CASE WHEN hdr.create_time IS NULL THEN NULL ELSE YEAR(hdr.create_time) END AS [Create Year],
    CASE WHEN hdr.create_time IS NULL THEN NULL ELSE (YEAR(hdr.create_time) - CASE WHEN (YEAR(hdr.create_time)) % 2 = 0 THEN 1 ELSE 0 END) END AS [Create Period Start Year],
    CASE WHEN hdr.create_time IS NULL THEN NULL ELSE CONCAT(CONVERT(nvarchar(4), (YEAR(hdr.create_time) - CASE WHEN (YEAR(hdr.create_time)) % 2 = 0 THEN 1 ELSE 0 END)), N'-', CONVERT(nvarchar(4), (YEAR(hdr.create_time) - CASE WHEN (YEAR(hdr.create_time)) % 2 = 0 THEN 1 ELSE 0 END) + 1)) END AS [Create Period],
    hdr.current_status AS [Current Status],
    hdr.current_assignee AS [Current Assignee],
    hdr.creator_name AS [Creator],
    s.action AS [Action],
    -- Phase = workitem / phase name; Status = business status of that stage
    COALESCE(s.phase_raw, s.action) AS [Phase],
    COALESCE(s.step_status, s.current_phase) AS [Status],
    s.next_phase AS [Next Phase],
    COALESCE(asg_grp.full_name, asg_user.full_name, asg_op.full_name, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(400), s.assign_to))), N'')) AS [Assign To],
    -- Person who worked this step (NF_SYS_PROCESS_RECORD.OPERATORNAME)
    s.operator_name AS [Operator],
    s.operator_id AS [Operator ID],
    COALESCE(s.memo, s.step_status, s.action) AS [Running Activity],
    mgr.manager AS [Manager],
    step_bounds.start_time AS [Start Time],
    shamsi_start.shamsi AS [Start Time (Jalali)],
    s.end_time AS [End Time],
    shamsi_end.shamsi AS [End Time (Jalali)],
    s.last_step_time AS [Last Step Time],
    shamsi_last.shamsi AS [Last Step Time (Jalali)],
    CASE WHEN s.step_rev = 1 THEN CAST(1 AS bit) ELSE CAST(0 AS bit) END AS [Last Step Flag],
    hdr.finish_time AS [Finish Time],
    shamsi_finish.shamsi AS [Finish Time (Jalali)],
    -- Running open step: age until now; closed step: inbox→action
    DATEDIFF_BIG(
        SECOND,
        step_bounds.start_time,
        CASE
            WHEN s.step_rev = 1 AND hdr.current_status = N'Running'
                THEN SYSDATETIME()
            ELSE COALESCE(s.end_time, SYSDATETIME())
        END
    ) AS [Step Age],
    DATEDIFF_BIG(
        SECOND,
        hdr.create_time,
        CASE
            WHEN hdr.current_status = N'Completed'
                THEN COALESCE(hdr.finish_time, s.last_step_time)
            ELSE SYSDATETIME()
        END
    ) AS [Age]
INTO dbo.tan_pbi_workflow_steps_all_stg
FROM steps AS s
INNER JOIN ds
    ON ds.process_id = s.process_id
INNER JOIN hdr
    ON hdr.process_id = s.process_id
LEFT JOIN manager AS mgr
    ON mgr.process_id = s.process_id
CROSS APPLY (
    SELECT CASE
        WHEN s.step_no = 1 THEN hdr.create_time
        ELSE s.prev_end_time
    END AS start_time
) AS step_bounds
OUTER APPLY dbo.tan_shamsi(hdr.create_time) AS shamsi_create
OUTER APPLY dbo.tan_shamsi(step_bounds.start_time) AS shamsi_start
OUTER APPLY dbo.tan_shamsi(s.end_time) AS shamsi_end
OUTER APPLY dbo.tan_shamsi(s.last_step_time) AS shamsi_last
OUTER APPLY dbo.tan_shamsi(hdr.finish_time) AS shamsi_finish

        OUTER APPLY (
            SELECT TOP (1)
                COALESCE(
                    NULLIF(LTRIM(RTRIM(u.FULLNAME)), N''),
                    NULLIF(LTRIM(RTRIM(u.USERNAME)), N'')
                ) AS full_name
            FROM dbo.[_dim_tan_um_user] AS u WITH (NOLOCK)
            WHERE CASE WHEN LOWER(LEFT(LTRIM(s.assign_to), 5)) = N'user:' THEN REPLACE(SUBSTRING(LTRIM(s.assign_to), 6, 40), N';', N'') ELSE NULL END IS NOT NULL
              AND u.USER_ID = CASE WHEN LOWER(LEFT(LTRIM(s.assign_to), 5)) = N'user:' THEN REPLACE(SUBSTRING(LTRIM(s.assign_to), 6, 40), N';', N'') ELSE NULL END
        ) AS asg_user
        
        OUTER APPLY (
            SELECT TOP (1)
                NULLIF(LTRIM(RTRIM(op.OPERATORNAME)), N'') AS full_name
            FROM dbo.[_dim_tan_operator] AS op WITH (NOLOCK)
            WHERE CASE WHEN LOWER(LEFT(LTRIM(s.assign_to), 5)) = N'user:' THEN REPLACE(SUBSTRING(LTRIM(s.assign_to), 6, 40), N';', N'') ELSE NULL END IS NOT NULL
              AND op.OPERATORID = CASE WHEN LOWER(LEFT(LTRIM(s.assign_to), 5)) = N'user:' THEN REPLACE(SUBSTRING(LTRIM(s.assign_to), 6, 40), N';', N'') ELSE NULL END
              AND NULLIF(LTRIM(RTRIM(op.OPERATORNAME)), N'') IS NOT NULL
        ) AS asg_op
        

        OUTER APPLY (
            SELECT TOP (1)
                g.GROUP_NAME AS full_name
            FROM dbo.[_dim_tan_um_group] AS g WITH (NOLOCK)
            WHERE CASE WHEN LOWER(LEFT(LTRIM(s.assign_to), 6)) = N'group:' THEN REPLACE(SUBSTRING(LTRIM(s.assign_to), 7, 40), N';', N'') ELSE NULL END IS NOT NULL
              AND g.GROUP_ID = CASE WHEN LOWER(LEFT(LTRIM(s.assign_to), 6)) = N'group:' THEN REPLACE(SUBSTRING(LTRIM(s.assign_to), 7, 40), N';', N'') ELSE NULL END
        ) AS asg_grp
        
WHERE ds.ticket_id LIKE N'MCI-%'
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

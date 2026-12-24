/*
  FAST Power BI views — minutes, not hours.
  Builds thin tan_bi_capacity_ticket_* (1 row / PROCESSID) then JOINs steps.

  Column names are resolved from sys.columns (ops schemas differ).
*/
SET NOCOUNT ON;
SET LOCK_TIMEOUT 180000;
GO

/* ========== helpers as temp procs for this session ========== */
IF OBJECT_ID(N'tempdb..#col') IS NOT NULL DROP TABLE #col;
CREATE TABLE #col (tbl sysname NOT NULL, col sysname NOT NULL);

INSERT INTO #col(tbl, col)
SELECT t.name, c.name
FROM sys.tables AS t
INNER JOIN sys.columns AS c ON c.object_id = t.object_id
WHERE t.schema_id = SCHEMA_ID(N'dbo')
  AND t.name IN (
      N'tan_sftp_TBL_WFVMR_DATASOURCE', N'TBL_WFVMR_DATASOURCE',
      N'tan_sftp_TBL_WFPMR_DATASOURCE', N'TBL_WFPMR_DATASOURCE',
      N'tan_sftp_TBL_WFPSR_DATASOURCE', N'TBL_WFPSR_DATASOURCE',
      N'tan_sftp_TBL_FORMCONF_OPTIONS', N'TBL_FORMCONF_OPTIONS'
  );
GO

/* Resolve object names */
DECLARE @steps sysname =
(
    SELECT TOP (1) t.name
    FROM sys.tables AS t
    WHERE t.schema_id = SCHEMA_ID(N'dbo')
      AND t.name LIKE N'tan_bi_ticket_steps_[0-9][0-9][0-9][0-9]_[0-9][0-9][0-9][0-9]'
    ORDER BY t.name DESC
);
IF @steps IS NULL
BEGIN
    RAISERROR(N'No tan_bi_ticket_steps_YYYY_YYYY found.', 16, 1);
    RETURN;
END

DECLARE @suffix nvarchar(20) = REPLACE(@steps, N'tan_bi_ticket_steps_', N'');
DECLARE @attrs sysname = N'tan_bi_capacity_ticket_' + @suffix;

DECLARE @vmr sysname = (
    SELECT TOP 1 name FROM sys.tables
    WHERE schema_id = SCHEMA_ID(N'dbo')
      AND name IN (N'tan_sftp_TBL_WFVMR_DATASOURCE', N'TBL_WFVMR_DATASOURCE')
    ORDER BY CASE WHEN name LIKE N'tan_sftp%' THEN 0 ELSE 1 END
);
DECLARE @pmr sysname = (
    SELECT TOP 1 name FROM sys.tables
    WHERE schema_id = SCHEMA_ID(N'dbo')
      AND name IN (N'tan_sftp_TBL_WFPMR_DATASOURCE', N'TBL_WFPMR_DATASOURCE')
    ORDER BY CASE WHEN name LIKE N'tan_sftp%' THEN 0 ELSE 1 END
);
DECLARE @psr sysname = (
    SELECT TOP 1 name FROM sys.tables
    WHERE schema_id = SCHEMA_ID(N'dbo')
      AND name IN (N'tan_sftp_TBL_WFPSR_DATASOURCE', N'TBL_WFPSR_DATASOURCE')
    ORDER BY CASE WHEN name LIKE N'tan_sftp%' THEN 0 ELSE 1 END
);
DECLARE @form sysname = (
    SELECT TOP 1 name FROM sys.tables
    WHERE schema_id = SCHEMA_ID(N'dbo')
      AND name IN (N'tan_sftp_TBL_FORMCONF_OPTIONS', N'TBL_FORMCONF_OPTIONS')
    ORDER BY CASE WHEN name LIKE N'tan_sftp%' THEN 0 ELSE 1 END
);

PRINT N'steps = ' + @steps;
PRINT N'attrs = ' + @attrs;
PRINT N'vmr/pmr/psr = ' + ISNULL(@vmr,N'?') + N' / ' + ISNULL(@pmr,N'?') + N' / ' + ISNULL(@psr,N'?');
PRINT N'form = ' + ISNULL(@form, N'(none)');

IF @vmr IS NULL OR @pmr IS NULL
BEGIN
    RAISERROR(N'VMR/PMR tables missing.', 16, 1);
    RETURN;
END

/* ---- pick first existing column from a preferred list ---- */
DECLARE @pick nvarchar(max);  /* reused */
DECLARE @sql nvarchar(max);

/* Function-like: build COALESCE of CONVERT exprs for columns that exist */
DECLARE @proj_vmr nvarchar(max) = N'CAST(NULL AS nvarchar(300))';
DECLARE @proj_pmr nvarchar(max) = N'CAST(NULL AS nvarchar(300))';
DECLARE @proj_psr nvarchar(max) = N'CAST(NULL AS nvarchar(300))';

;WITH pref AS (
    SELECT * FROM (VALUES
        (1, N'CVMRPROJECTNAME_'),
        (2, N'CVMRMAINPROJECT_'),
        (3, N'VMRPROJECTNAMEMULTITWO_'),
        (4, N'PROJECTID')
    ) AS v(ord, col)
),
hit AS (
    SELECT p.ord, c.col
    FROM pref AS p
    INNER JOIN #col AS c ON c.tbl = @vmr AND c.col = p.col
)
SELECT @proj_vmr = STUFF((
    SELECT N', NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), d.' + QUOTENAME(col) + N'))), N'''')'
    FROM hit ORDER BY ord
    FOR XML PATH(''), TYPE
).value('.', 'nvarchar(max)'), 1, 2, N'');
IF @proj_vmr IS NULL OR @proj_vmr = N'' SET @proj_vmr = N'CAST(NULL AS nvarchar(300))';
ELSE SET @proj_vmr = N'COALESCE(' + @proj_vmr + N')';

;WITH pref AS (
    SELECT * FROM (VALUES
        (1, N'CPMRPROJECTNAME_'),
        (2, N'PROJECTID')
    ) AS v(ord, col)
),
hit AS (
    SELECT p.ord, c.col
    FROM pref AS p
    INNER JOIN #col AS c ON c.tbl = @pmr AND c.col = p.col
)
SELECT @proj_pmr = STUFF((
    SELECT N', NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), d.' + QUOTENAME(col) + N'))), N'''')'
    FROM hit ORDER BY ord
    FOR XML PATH(''), TYPE
).value('.', 'nvarchar(max)'), 1, 2, N'');
IF @proj_pmr IS NULL OR @proj_pmr = N'' SET @proj_pmr = N'CAST(NULL AS nvarchar(300))';
ELSE SET @proj_pmr = N'COALESCE(' + @proj_pmr + N')';

IF @psr IS NOT NULL
BEGIN
    ;WITH pref AS (
        SELECT * FROM (VALUES
            (1, N'CPSRPROJECTCUSTOM_'),
            (2, N'PROJECTID')
        ) AS v(ord, col)
    ),
    hit AS (
        SELECT p.ord, c.col
        FROM pref AS p
        INNER JOIN #col AS c ON c.tbl = @psr AND c.col = p.col
    )
    SELECT @proj_psr = STUFF((
        SELECT N', NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), d.' + QUOTENAME(col) + N'))), N'''')'
        FROM hit ORDER BY ord
        FOR XML PATH(''), TYPE
    ).value('.', 'nvarchar(max)'), 1, 2, N'');
    IF @proj_psr IS NULL OR @proj_psr = N'' SET @proj_psr = N'CAST(NULL AS nvarchar(300))';
    ELSE SET @proj_psr = N'COALESCE(' + @proj_psr + N')';
END

PRINT N'project_vmr = ' + @proj_vmr;
PRINT N'project_pmr = ' + @proj_pmr;

/* numeric / text col helper */
DECLARE @has table (tbl sysname, col sysname, PRIMARY KEY (tbl, col));
INSERT INTO @has SELECT tbl, col FROM #col;

DECLARE @dec nvarchar(max);
DECLARE @dec_build nvarchar(max);

/* Returns COALESCE of TRY_CONVERT for existing cols; else NULL decimal */
DECLARE @fn_dec nvarchar(max); /* not a real fn — we inline per use */

/* form map */
DECLARE @form_map nvarchar(max);
IF @form IS NULL
    SET @form_map = N'(SELECT CAST(NULL AS nvarchar(80)) AS csv_id, CAST(NULL AS nvarchar(200)) AS option_label WHERE 1=0)';
ELSE
    SET @form_map = N'(
        SELECT f._csv_ID AS csv_id,
               MAX(NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N'''')) AS option_label
        FROM dbo.' + QUOTENAME(@form) + N' AS f WITH (NOLOCK)
        WHERE f._csv_ID IS NOT NULL AND f._csv_ID <> N''''
        GROUP BY f._csv_ID
    )';

/* ---- optional column expression builders ---- */
DECLARE @c nvarchar(200);

DECLARE @vmr_disk nvarchar(max) = N'CAST(NULL AS decimal(18,4))';
IF EXISTS (SELECT 1 FROM @has WHERE tbl=@vmr AND col=N'CVMRDISKPERGB_')
    SET @vmr_disk = N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CVMRDISKPERGB_]))), N''''))';

DECLARE @vmr_nic nvarchar(max) = N'CAST(NULL AS decimal(18,4))';
IF EXISTS (SELECT 1 FROM @has WHERE tbl=@vmr AND col=N'CVMRNICMODI_')
    SET @vmr_nic = N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CVMRNICMODI_]))), N''''))';

DECLARE @vmr_cpu nvarchar(max) = N'CAST(NULL AS decimal(18,4))';
IF EXISTS (SELECT 1 FROM @has WHERE tbl=@vmr AND col=N'CVMRCPUPRECORE_')
    SET @vmr_cpu = N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CVMRCPUPRECORE_]))), N''''))';

DECLARE @vmr_vm nvarchar(max) = N'CAST(NULL AS decimal(18,4))';
IF EXISTS (SELECT 1 FROM @has WHERE tbl=@vmr AND col=N'CVMRVMQUANTITY_')
    SET @vmr_vm = N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CVMRVMQUANTITY_]))), N''''))';

DECLARE @vmr_ram nvarchar(max) = N'CAST(NULL AS decimal(18,4))';
SET @vmr_ram = N'COALESCE(' +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@vmr AND col=N'CVMRRAMPER_')
         THEN N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CVMRRAMPER_]))), N'''')),' ELSE N'' END +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@vmr AND col=N'CVMRRAM_')
         THEN N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CVMRRAM_]))), N'''')),' ELSE N'' END +
    N'CAST(NULL AS decimal(18,4)))';

DECLARE @vmr_req nvarchar(200) = N'NULL';
IF EXISTS (SELECT 1 FROM @has WHERE tbl=@vmr AND col=N'CVMREQUESTTYPE_') SET @vmr_req = N'd.[CVMREQUESTTYPE_]';
DECLARE @vmr_appr nvarchar(200) = N'NULL';
IF EXISTS (SELECT 1 FROM @has WHERE tbl=@vmr AND col=N'VMRMANAPPROVE_') SET @vmr_appr = N'd.[VMRMANAPPROVE_]';
DECLARE @vmr_off nvarchar(max) = N'NULL';
SET @vmr_off = N'COALESCE(' +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@vmr AND col=N'CVMRGNRLOFFICEDD_') THEN N'd.[CVMRGNRLOFFICEDD_],' ELSE N'' END +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@vmr AND col=N'CVMROFFICENAME_') THEN N'd.[CVMROFFICENAME_],' ELSE N'' END +
    N'NULL)';

DECLARE @vmr_pid nvarchar(max) = N'CAST(NULL AS nvarchar(200))';
IF EXISTS (SELECT 1 FROM @has WHERE tbl=@vmr AND col=N'PROJECTID')
    SET @vmr_pid = N'NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), d.[PROJECTID]))), N'''')';

/* PMR */
DECLARE @pmr_disk nvarchar(max) = N'COALESCE(' +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'CPMRDISKSPACEINGB_')
         THEN N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CPMRDISKSPACEINGB_]))), N'''')),' ELSE N'' END +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'CPMRDISKSPACE_')
         THEN N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CPMRDISKSPACE_]))), N'''')),' ELSE N'' END +
    N'CAST(NULL AS decimal(18,4)))';
DECLARE @pmr_sfp nvarchar(max) = N'COALESCE(' +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'CPMRSFPCOUNT_')
         THEN N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CPMRSFPCOUNT_]))), N'''')),' ELSE N'' END +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'CPMRSFP_')
         THEN N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CPMRSFP_]))), N'''')),' ELSE N'' END +
    N'CAST(NULL AS decimal(18,4)))';
DECLARE @pmr_hba nvarchar(max) = N'COALESCE(' +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'CPMRHBACPUNT_')
         THEN N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CPMRHBACPUNT_]))), N'''')),' ELSE N'' END +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'CPMRHBA_')
         THEN N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CPMRHBA_]))), N'''')),' ELSE N'' END +
    N'CAST(NULL AS decimal(18,4)))';
DECLARE @pmr_nic nvarchar(max) = N'COALESCE(' +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'APMRNICCOUNT_')
         THEN N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[APMRNICCOUNT_]))), N'''')),' ELSE N'' END +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'CPMRNICCOUNT_')
         THEN N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CPMRNICCOUNT_]))), N'''')),' ELSE N'' END +
    N'CAST(NULL AS decimal(18,4)))';
DECLARE @pmr_cpu nvarchar(max) = N'COALESCE(' +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'CPMRCPUCORECOUNT_')
         THEN N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CPMRCPUCORECOUNT_]))), N'''')),' ELSE N'' END +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'CPMRCPUCPRECOUNT_')
         THEN N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CPMRCPUCPRECOUNT_]))), N'''')),' ELSE N'' END +
    N'CAST(NULL AS decimal(18,4)))';
DECLARE @pmr_ps nvarchar(max) = N'CAST(NULL AS decimal(18,4))';
IF EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'CPMRSERVERCOUNT_')
    SET @pmr_ps = N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CPMRSERVERCOUNT_]))), N''''))';
DECLARE @pmr_pstb nvarchar(max) = N'CAST(NULL AS decimal(18,4))';
IF EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'CPMRREQUESTEDSIZE_')
    SET @pmr_pstb = N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CPMRREQUESTEDSIZE_]))), N''''))';
DECLARE @pmr_ram nvarchar(max) = N'COALESCE(' +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'CPMRRAMINGB_')
         THEN N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CPMRRAMINGB_]))), N'''')),' ELSE N'' END +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'CPMRRAMGB_')
         THEN N'TRY_CONVERT(decimal(18,4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), d.[CPMRRAMGB_]))), N'''')),' ELSE N'' END +
    N'CAST(NULL AS decimal(18,4)))';
DECLARE @pmr_req nvarchar(200) = N'NULL';
IF EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'CPMRREQUESTTYPE_') SET @pmr_req = N'd.[CPMRREQUESTTYPE_]';
DECLARE @pmr_appr nvarchar(200) = N'NULL';
IF EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'MANPMROPERMODE_') SET @pmr_appr = N'd.[MANPMROPERMODE_]';
DECLARE @pmr_off nvarchar(max) = N'COALESCE(' +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'CPMRGNRLOFFICEDD_') THEN N'd.[CPMRGNRLOFFICEDD_],' ELSE N'' END +
    CASE WHEN EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'CPMROFFICENAME_') THEN N'd.[CPMROFFICENAME_],' ELSE N'' END +
    N'NULL)';
DECLARE @pmr_pid nvarchar(max) = N'CAST(NULL AS nvarchar(200))';
IF EXISTS (SELECT 1 FROM @has WHERE tbl=@pmr AND col=N'PROJECTID')
    SET @pmr_pid = N'NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), d.[PROJECTID]))), N'''')';

/* 1) Workflow view */
SET @sql = N'
CREATE OR ALTER VIEW dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT AS
SELECT
    s.[Ticket ID], s.[Title], s.[Service Catalog], s.[Workflow Name], s.[Ticket Type],
    s.[Project Name], s.[Create Time],
    s.[Create Time (Shamsi)] AS [Create Time (Jalali)],
    s.[Current Status], s.[Current Assignee], s.[Action], s.[Phase], s.[Status],
    s.[Next Phase], s.[Assign To], s.[Running Activity], s.[Manager],
    s.[Start Time], s.[Start Time (Shamsi)] AS [Start Time (Jalali)],
    s.[End Time], s.[End Time (Shamsi)] AS [End Time (Jalali)],
    s.[Last Step Time], s.[Last Step Time (Shamsi)] AS [Last Step Time (Jalali)],
    CASE WHEN s.[Last Step Flag] = 1 THEN CAST(1 AS bit) ELSE CAST(0 AS bit) END AS [Last Step Flag],
    s.[Finish Time], s.[Finish Time (Shamsi)] AS [Finish Time (Jalali)],
    s.[Step Age], s.[Age], s.[PROCESSID], s.[OpenInSDM], s.[Create Year], s.[Create Period]
FROM dbo.' + QUOTENAME(@steps) + N' AS s WITH (NOLOCK);';
EXEC sys.sp_executesql @sql;
PRINT N'OK VW_TAN_PBI_WORKFLOW_STEPS_CURRENT';

/* 2) Thin capacity ticket */
IF OBJECT_ID(N'dbo._stgv_cap_ticket', N'V') IS NOT NULL DROP VIEW dbo._stgv_cap_ticket;
IF OBJECT_ID(N'dbo._stgt_cap_ticket', N'U') IS NOT NULL DROP TABLE dbo._stgt_cap_ticket;

DECLARE @vmr_vmtb nvarchar(max) =
    CASE WHEN @vmr_disk LIKE N'TRY_CONVERT%'
         THEN N'CAST((' + @vmr_disk + N') / 1024.0 AS decimal(18,4))'
         ELSE N'CAST(NULL AS decimal(18,4))' END;

SET @sql = N'
CREATE VIEW dbo._stgv_cap_ticket AS
WITH raw_cap AS (
    SELECT
        N''VMR'' AS ticket_type,
        d.PROCESSID AS process_id,
        ' + @vmr_pid + N' AS project_id,
        ' + @proj_vmr + N' AS project_name,
        ' + @vmr_disk + N' AS disk_gb,
        CAST(NULL AS decimal(18,4)) AS sfp_count,
        CAST(NULL AS decimal(18,4)) AS hba_count,
        ' + @vmr_nic + N' AS nic_core,
        ' + @vmr_cpu + N' AS cpu_core_count,
        ' + @vmr_vm + N' AS vm_count,
        CAST(NULL AS decimal(18,4)) AS request_size_ps_tb,
        ' + @vmr_vmtb + N' AS request_size_vm_tb,
        CAST(NULL AS decimal(18,4)) AS ps_count,
        ' + @vmr_ram + N' AS ram,
        f_req.option_label AS request_type,
        f_appr.option_label AS manager_approval,
        f_off.option_label AS general_office
    FROM dbo.' + QUOTENAME(@vmr) + N' AS d WITH (NOLOCK)
    LEFT JOIN ' + @form_map + N' AS f_req
        ON f_req.csv_id = LTRIM(RTRIM(CONVERT(nvarchar(80), ' + @vmr_req + N')))
    LEFT JOIN ' + @form_map + N' AS f_appr
        ON f_appr.csv_id = LTRIM(RTRIM(CONVERT(nvarchar(80), ' + @vmr_appr + N')))
    LEFT JOIN ' + @form_map + N' AS f_off
        ON f_off.csv_id = LTRIM(RTRIM(CONVERT(nvarchar(80), ' + @vmr_off + N')))
    WHERE d.PROCESSID IS NOT NULL AND d.PROCESSID <> N''''

    UNION ALL

    SELECT
        N''PMR'', d.PROCESSID,
        ' + @pmr_pid + N',
        ' + @proj_pmr + N',
        ' + @pmr_disk + N',
        ' + @pmr_sfp + N',
        ' + @pmr_hba + N',
        ' + @pmr_nic + N',
        ' + @pmr_cpu + N',
        CAST(NULL AS decimal(18,4)),
        ' + @pmr_pstb + N',
        CAST(NULL AS decimal(18,4)),
        ' + @pmr_ps + N',
        ' + @pmr_ram + N',
        f_req.option_label, f_appr.option_label, f_off.option_label
    FROM dbo.' + QUOTENAME(@pmr) + N' AS d WITH (NOLOCK)
    LEFT JOIN ' + @form_map + N' AS f_req
        ON f_req.csv_id = LTRIM(RTRIM(CONVERT(nvarchar(80), ' + @pmr_req + N')))
    LEFT JOIN ' + @form_map + N' AS f_appr
        ON f_appr.csv_id = LTRIM(RTRIM(CONVERT(nvarchar(80), ' + @pmr_appr + N')))
    LEFT JOIN ' + @form_map + N' AS f_off
        ON f_off.csv_id = LTRIM(RTRIM(CONVERT(nvarchar(80), ' + @pmr_off + N')))
    WHERE d.PROCESSID IS NOT NULL AND d.PROCESSID <> N''''
';

IF @psr IS NOT NULL
BEGIN
    DECLARE @psr_req nvarchar(200) = N'NULL';
    IF EXISTS (SELECT 1 FROM @has WHERE tbl=@psr AND col=N'CRREQUESTTYPECREATE_') SET @psr_req = N'd.[CRREQUESTTYPECREATE_]';
    DECLARE @psr_appr nvarchar(200) = N'NULL';
    IF EXISTS (SELECT 1 FROM @has WHERE tbl=@psr AND col=N'BWMANAGEROPERATIONMODE_') SET @psr_appr = N'd.[BWMANAGEROPERATIONMODE_]';
    DECLARE @psr_off nvarchar(200) = N'NULL';
    IF EXISTS (SELECT 1 FROM @has WHERE tbl=@psr AND col=N'BWCRGENERALOFFICE_') SET @psr_off = N'd.[BWCRGENERALOFFICE_]';
    DECLARE @psr_pid nvarchar(max) = N'CAST(NULL AS nvarchar(200))';
    IF EXISTS (SELECT 1 FROM @has WHERE tbl=@psr AND col=N'PROJECTID')
        SET @psr_pid = N'NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), d.[PROJECTID]))), N'''')';

    SET @sql += N'
    UNION ALL
    SELECT
        N''PSR'', d.PROCESSID,
        ' + @psr_pid + N',
        ' + @proj_psr + N',
        CAST(NULL AS decimal(18,4)), CAST(NULL AS decimal(18,4)), CAST(NULL AS decimal(18,4)),
        CAST(NULL AS decimal(18,4)), CAST(NULL AS decimal(18,4)), CAST(NULL AS decimal(18,4)),
        CAST(NULL AS decimal(18,4)), CAST(NULL AS decimal(18,4)), CAST(NULL AS decimal(18,4)),
        CAST(NULL AS decimal(18,4)),
        f_req.option_label, f_appr.option_label, f_off.option_label
    FROM dbo.' + QUOTENAME(@psr) + N' AS d WITH (NOLOCK)
    LEFT JOIN ' + @form_map + N' AS f_req
        ON f_req.csv_id = LTRIM(RTRIM(CONVERT(nvarchar(80), ' + @psr_req + N')))
    LEFT JOIN ' + @form_map + N' AS f_appr
        ON f_appr.csv_id = LTRIM(RTRIM(CONVERT(nvarchar(80), ' + @psr_appr + N')))
    LEFT JOIN ' + @form_map + N' AS f_off
        ON f_off.csv_id = LTRIM(RTRIM(CONVERT(nvarchar(80), ' + @psr_off + N')))
    WHERE d.PROCESSID IS NOT NULL AND d.PROCESSID <> N''''
';
END

SET @sql += N'
),
ranked AS (
    SELECT raw_cap.*,
           ROW_NUMBER() OVER (PARTITION BY raw_cap.process_id ORDER BY raw_cap.ticket_type) AS rn
    FROM raw_cap
    WHERE EXISTS (
        SELECT 1 FROM dbo.' + QUOTENAME(@steps) + N' AS s WITH (NOLOCK)
        WHERE s.[PROCESSID] = raw_cap.process_id
    )
)
SELECT ticket_type, process_id, project_id, project_name,
       disk_gb, sfp_count, hba_count, nic_core, cpu_core_count, vm_count,
       request_size_ps_tb, request_size_vm_tb, ps_count, ram,
       request_type, manager_approval, general_office
FROM ranked
WHERE rn = 1;';

PRINT N'Building thin capacity ticket table…';
EXEC sys.sp_executesql @sql;

SELECT * INTO dbo._stgt_cap_ticket FROM dbo._stgv_cap_ticket WITH (NOLOCK);
DROP VIEW dbo._stgv_cap_ticket;

IF OBJECT_ID(N'dbo.' + @attrs, N'U') IS NOT NULL
BEGIN
    DECLARE @drop nvarchar(400) = N'DROP TABLE dbo.' + QUOTENAME(@attrs);
    EXEC sys.sp_executesql @drop;
END
EXEC sp_rename N'dbo._stgt_cap_ticket', @attrs;

BEGIN TRY
    DECLARE @pk nvarchar(500) =
        N'ALTER TABLE dbo.' + QUOTENAME(@attrs) +
        N' ADD CONSTRAINT [PK_' + @attrs + N'] PRIMARY KEY CLUSTERED ([process_id])';
    EXEC sys.sp_executesql @pk;
END TRY BEGIN CATCH PRINT N'PK skipped: ' + ERROR_MESSAGE(); END CATCH

DECLARE @cnt bigint, @cnt_sql nvarchar(400) =
    N'SELECT @c = COUNT_BIG(*) FROM dbo.' + QUOTENAME(@attrs) + N' WITH (NOLOCK)';
EXEC sys.sp_executesql @cnt_sql, N'@c bigint OUTPUT', @c=@cnt OUTPUT;
PRINT N'OK ' + @attrs + N' rows=' + CONVERT(nvarchar(20), @cnt);

/* 3) Capacity PBI */
SET @sql = N'
CREATE OR ALTER VIEW dbo.VW_TAN_PBI_CAPACITY_CURRENT AS
SELECT
    a.disk_gb AS [disk space in GB],
    a.sfp_count AS [sfp count],
    a.hba_count AS [hba count],
    a.nic_core AS [NIC core],
    a.cpu_core_count AS [cpu core count],
    a.vm_count AS [vm],
    a.request_size_ps_tb AS [requst size ps in TB],
    a.request_size_vm_tb AS [requst size vm in TB],
    a.ps_count AS [ps],
    a.request_type AS [request type],
    a.manager_approval AS [manager approval],
    a.ram AS [ram],
    COALESCE(NULLIF(s.[Ticket Type], N''''), a.ticket_type) AS [ticket type],
    CONCAT(CONVERT(nvarchar(80), s.[PROCESSID]), N'' / '', CONVERT(nvarchar(80), s.[Ticket ID])) AS [process id/ order id],
    s.[Current Status] AS [state],
    s.[Status] AS [status],
    COALESCE(NULLIF(s.[Project Name], N''''), NULLIF(a.project_name, N'''')) AS [project name],
    a.project_id AS [project id],
    s.[Create Time] AS [create date],
    s.[Last Step Time] AS [last modification],
    s.[Age] AS [ticket age],
    s.[Step Age] AS [step age],
    s.[Action] AS [step name],
    s.[Ticket ID] AS [ticket id],
    a.general_office AS [general office],
    s.[Title] AS [title],
    s.[Current Assignee] AS [assignee],
    s.[Assign To] AS [assigne to(proccessor)],
    s.[Start Time] AS [enter date of each step]
FROM dbo.' + QUOTENAME(@steps) + N' AS s WITH (NOLOCK)
INNER JOIN dbo.' + QUOTENAME(@attrs) + N' AS a WITH (NOLOCK)
    ON a.process_id = s.[PROCESSID];';
EXEC sys.sp_executesql @sql;
PRINT N'OK VW_TAN_PBI_CAPACITY_CURRENT';

/* 4) Delivery */
IF OBJECT_ID(N'dbo.tan_shamsi', N'IF') IS NULL
    PRINT N'WARN: dbo.tan_shamsi missing — skip delivery Jalali view';
ELSE
BEGIN
    SET @sql = N'
CREATE OR ALTER VIEW dbo.VW_TAN_PBI_DELIVERY_CURRENT AS
WITH hdr AS (
    SELECT s.[Ticket ID] AS ticket_id, s.[PROCESSID] AS process_id,
           s.[Title] AS title, s.[Workflow Name] AS workflow_name,
           s.[Project Name] AS project_name, s.[Create Time] AS create_time,
           s.[Create Time (Shamsi)] AS create_time_jalali, s.[Manager] AS manager
    FROM dbo.' + QUOTENAME(@steps) + N' AS s WITH (NOLOCK)
    WHERE s.[Last Step Flag] = 1
),
confirm AS (
    SELECT s.[Ticket ID] AS ticket_id, MIN(s.[Start Time]) AS confirm_start
    FROM dbo.' + QUOTENAME(@steps) + N' AS s WITH (NOLOCK)
    WHERE (CHARINDEX(N''Confirm'', s.[Action]) > 0
        OR CHARINDEX(N''Confirm'', s.[Next Phase]) > 0
        OR CHARINDEX(N''Confirm'', s.[Phase]) > 0
        OR CHARINDEX(N''Confirm'', s.[Status]) > 0)
      AND s.[Start Time] IS NOT NULL
    GROUP BY s.[Ticket ID]
)
SELECT
    h.ticket_id AS [Ticket ID], h.title AS [Title], h.workflow_name AS [Workflow Name],
    COALESCE(NULLIF(h.project_name, N''''), NULLIF(a.project_name, N'''')) AS [Project Name],
    h.create_time AS [Create Time], h.create_time_jalali AS [Create Time (Jalali)],
    h.manager AS [Manager], cf.confirm_start AS [Start Time],
    shamsi_start.shamsi AS [Start Time (Jalali)],
    a.general_office AS [General Office],
    a.ps_count AS [Server Count], a.vm_count AS [VM Count],
    CASE WHEN h.create_time IS NOT NULL AND cf.confirm_start IS NOT NULL
         THEN DATEDIFF_BIG(SECOND, h.create_time, cf.confirm_start) END AS [Delivery Duration]
FROM hdr AS h
INNER JOIN confirm AS cf ON cf.ticket_id = h.ticket_id
LEFT JOIN dbo.' + QUOTENAME(@attrs) + N' AS a WITH (NOLOCK) ON a.process_id = h.process_id
OUTER APPLY dbo.tan_shamsi(cf.confirm_start) AS shamsi_start;';
    EXEC sys.sp_executesql @sql;
    PRINT N'OK VW_TAN_PBI_DELIVERY_CURRENT';
END

IF OBJECT_ID(N'tempdb..#smoke') IS NOT NULL DROP TABLE #smoke;
CREATE TABLE #smoke (v nvarchar(40), n bigint);
INSERT INTO #smoke SELECT N'WORKFLOW', COUNT_BIG(*) FROM dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT WITH (NOLOCK);
INSERT INTO #smoke SELECT N'CAPACITY', COUNT_BIG(*) FROM dbo.VW_TAN_PBI_CAPACITY_CURRENT WITH (NOLOCK);
IF OBJECT_ID(N'dbo.VW_TAN_PBI_DELIVERY_CURRENT', N'V') IS NOT NULL
    INSERT INTO #smoke SELECT N'DELIVERY', COUNT_BIG(*) FROM dbo.VW_TAN_PBI_DELIVERY_CURRENT WITH (NOLOCK);
SELECT * FROM #smoke;
GO

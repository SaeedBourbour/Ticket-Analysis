/*
================================================================================
dbo.VW_RejectTickets  (FAST — reads materialized live table)
--------------------------------------------------------------------------------
Do NOT SELECT from dbo.VW_TAN_REJECT_BY_TARGET_TEAMS in SSMS (can take 20+ min).

Preferred:
  SELECT TOP (500) * FROM dbo.VW_RejectTickets ORDER BY [تاریخ و ساعت ثبت اکشن] DESC;
  -- or --
  SELECT TOP (500) * FROM dbo.tan_reject_tickets_live ORDER BY [تاریخ و ساعت ثبت اکشن] DESC;

Refresh live table after SFTP (Python):
  python manage.py deploy_vw_reject_tickets --skip-checks

Or from app: import post-step calls refresh_reject_tickets_live().

PREREQ: dbo.tan_reject_tickets_live must exist (created by refresh).
If missing, run: python manage.py deploy_vw_reject_tickets
================================================================================
*/

SET NOCOUNT ON;

IF OBJECT_ID(N'dbo.tan_reject_tickets_live', N'U') IS NULL
BEGIN
    RAISERROR(
        N'tan_reject_tickets_live missing. Run: python manage.py deploy_vw_reject_tickets',
        16,
        1
    );
END
GO

CREATE OR ALTER VIEW dbo.VW_TAN_REJECT_BY_TARGET_TEAMS_LAST_3M
AS
SELECT
    [شناسه درخواست],
    [نوع درخواست],
    [عنوان درخواست],
    [نام فرایند],
    [مرحله ثبت Reject],
    [تیم یا واحد ثبت‌کننده Reject],
    [نام گروه SDM],
    [تاریخ و ساعت ثبت اکشن],
    [نوع اکشن Reject],
    [متن کامل کامنت Reject],
    [اپراتور ثبت‌کننده],
    [شناسه اپراتور],
    [PROCESSID],
    [وضعیت فعلی فرایند],
    [زمان ایجاد درخواست],
    [زمان پایان فرایند],
    [OpenInSDM],
    [record_row_id]
FROM dbo.tan_reject_tickets_live WITH (NOLOCK);
GO

CREATE OR ALTER VIEW dbo.VW_RejectTickets
AS
SELECT
    v.[شناسه درخواست]                         AS [شناسه درخواست],
    v.[نوع درخواست]                           AS [نوع درخواست],
    v.[عنوان درخواست]                         AS [عنوان درخواست],
    v.[نام فرایند]                            AS [نام فرایند],
    v.[مرحله ثبت Reject]                      AS [مرحله ثبت Reject],
    v.[تیم یا واحد ثبت‌کننده Reject]          AS [تیم یا واحد ثبت‌کننده Reject],
    v.[تاریخ و ساعت ثبت اکشن]                 AS [تاریخ و ساعت ثبت اکشن],
    v.[متن کامل کامنت Reject]                 AS [متن کامل و کامنت علت Reject],
    v.[شناسه درخواست]                         AS [TicketId],
    v.[نوع درخواست]                           AS [TicketType],
    v.[عنوان درخواست]                         AS [TicketTitle],
    v.[نام فرایند]                            AS [ProcessName],
    v.[مرحله ثبت Reject]                      AS [RejectStage],
    v.[تیم یا واحد ثبت‌کننده Reject]          AS [RejectingTeam],
    v.[تاریخ و ساعت ثبت اکشن]                 AS [RejectAt],
    v.[متن کامل کامنت Reject]                 AS [RejectComment],
    v.[نوع اکشن Reject]                       AS [RejectAction],
    v.[اپراتور ثبت‌کننده]                     AS [OperatorName],
    v.[نام گروه SDM]                          AS [SdmGroupName],
    v.[وضعیت فعلی فرایند]                     AS [CurrentProcessStatus],
    v.[زمان ایجاد درخواست]                    AS [TicketCreateTime],
    v.[زمان پایان فرایند]                     AS [TicketEndTime],
    v.[PROCESSID]                             AS [PROCESSID],
    v.[OpenInSDM]                             AS [OpenInSDM],
    v.[record_row_id]                         AS [RecordRowId],
    v.[refreshed_at]                          AS [RefreshedAt]
FROM dbo.tan_reject_tickets_live AS v WITH (NOLOCK);
GO

PRINT N'dbo.VW_RejectTickets ready (FAST live table).';
GO

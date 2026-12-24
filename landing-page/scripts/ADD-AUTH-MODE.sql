-- Add authMode to PortalService (SQL Server / ICSPortal DB)
-- Run once on the portal database, then restart ICSPortal.
--
-- Values:
--   app_login  = open target app login (DEFAULT — no sso_token)
--   portal_sso = append ?sso_token=... (only when real SSO exists)

IF COL_LENGTH('dbo.PortalService', 'authMode') IS NULL
BEGIN
  ALTER TABLE [dbo].[PortalService]
    ADD [authMode] NVARCHAR(32) NOT NULL
      CONSTRAINT [PortalService_authMode_df] DEFAULT ('app_login');
END
GO

UPDATE [dbo].[PortalService]
SET [authMode] = N'app_login',
    [url] = N'/app/services/',
    [updatedAt] = SYSUTCDATETIME()
WHERE [code] IN (N'MCatalog', N'MCATALOG', N'mcatalog');
GO

UPDATE [dbo].[PortalService]
SET [authMode] = N'app_login',
    [url] = N'/reports',
    [updatedAt] = SYSUTCDATETIME()
WHERE [code] IN (N'POWER_BI', N'POWERBI', N'PowerBI');
GO

SELECT [code], [title], [url], [authMode] FROM [dbo].[PortalService] ORDER BY [sortOrder];
GO

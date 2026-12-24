/*
DepartmentNode org person fields (manage-departments dynamic tree).
Safe to re-run.
*/
SET NOCOUNT ON;

IF COL_LENGTH(N'dbo.department_nodes', N'person_full_name') IS NULL
    ALTER TABLE dbo.department_nodes ADD person_full_name NVARCHAR(255) NULL;
GO
IF COL_LENGTH(N'dbo.department_nodes', N'person_username') IS NULL
    ALTER TABLE dbo.department_nodes ADD person_username NVARCHAR(150) NULL;
GO
IF COL_LENGTH(N'dbo.department_nodes', N'person_mobile') IS NULL
    ALTER TABLE dbo.department_nodes ADD person_mobile NVARCHAR(20) NULL;
GO
IF COL_LENGTH(N'dbo.department_nodes', N'building') IS NULL
    ALTER TABLE dbo.department_nodes ADD building NVARCHAR(255) NULL;
GO
IF COL_LENGTH(N'dbo.department_nodes', N'role') IS NULL
    ALTER TABLE dbo.department_nodes ADD role NVARCHAR(32) NULL;
GO

IF NOT EXISTS (
    SELECT 1 FROM dbo.django_migrations
    WHERE app = N'services' AND name = N'0113_department_node_org_person_fields'
)
BEGIN
    INSERT INTO dbo.django_migrations (app, name, applied)
    VALUES (N'services', N'0113_department_node_org_person_fields', SYSUTCDATETIME());
END
GO

PRINT N'0113_department_node_org_person_fields applied.';

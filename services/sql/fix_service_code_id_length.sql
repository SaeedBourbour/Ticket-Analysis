-- Fix service_code_id column length in service_catalog table
-- This script changes the service_code_id column from NVARCHAR(9) to NVARCHAR(50)
-- Run this script in SQL Server Management Studio or your SQL Server client

USE WF;
GO

-- Check current column definition
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = 'service_catalog' AND COLUMN_NAME = 'service_code_id';
GO

-- Alter the column to increase length to 50 characters
ALTER TABLE WF.dbo.service_catalog
ALTER COLUMN service_code_id NVARCHAR(50) NOT NULL;
GO

-- Verify the change
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = 'service_catalog' AND COLUMN_NAME = 'service_code_id';
GO

PRINT 'Column service_code_id has been updated to NVARCHAR(50)';
GO


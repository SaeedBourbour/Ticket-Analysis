-- Fix final_code column length in code_proj table
-- This script changes the final_code column from its current length to 9 characters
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
WHERE TABLE_NAME = 'code_proj' AND COLUMN_NAME = 'final_code';
GO

-- Alter the column to ensure it's exactly 9 characters
-- Note: This will fail if there are existing values longer than 9 characters
ALTER TABLE WF.dbo.code_proj
ALTER COLUMN final_code NVARCHAR(9) NOT NULL;
GO

-- Verify the change
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = 'code_proj' AND COLUMN_NAME = 'final_code';
GO

PRINT 'Column final_code has been updated to NVARCHAR(9)';
GO


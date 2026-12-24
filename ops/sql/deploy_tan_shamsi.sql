-- Deploy dbo.tan_shamsi once (SSMS on WF DB). Run when DB is quieter.
-- Then: python manage.py refresh_tan_dashboard_data --bi-only
--
-- Check first:
--   SELECT OBJECT_ID(N'dbo.tan_shamsi', N'IF');

SET LOCK_TIMEOUT 600000;
GO

CREATE OR ALTER FUNCTION dbo.tan_shamsi(@dt datetime2)
RETURNS TABLE
WITH SCHEMABINDING
AS
RETURN
WITH src AS (
    SELECT
        YEAR(@dt) AS gy,
        MONTH(@dt) AS gm,
        DAY(@dt) AS gd,
        CONVERT(char(5), @dt, 108) AS hm
),
base AS (
    SELECT
        gy,
        hm,
        355666
            + (365 * gy)
            + ((CASE WHEN gm > 2 THEN gy + 1 ELSE gy END + 3) / 4)
            - ((CASE WHEN gm > 2 THEN gy + 1 ELSE gy END + 99) / 100)
            + ((CASE WHEN gm > 2 THEN gy + 1 ELSE gy END + 399) / 400)
            + gd
            + CASE gm
                WHEN 1 THEN 0 WHEN 2 THEN 31 WHEN 3 THEN 59 WHEN 4 THEN 90
                WHEN 5 THEN 120 WHEN 6 THEN 151 WHEN 7 THEN 181 WHEN 8 THEN 212
                WHEN 9 THEN 243 WHEN 10 THEN 273 WHEN 11 THEN 304 ELSE 334
              END AS days
    FROM src
    WHERE @dt IS NOT NULL
),
y1 AS (
    SELECT
        hm,
        -1595 + (33 * (days / 12053)) AS jy,
        days % 12053 AS days
    FROM base
),
y2 AS (
    SELECT
        hm,
        jy + (4 * (days / 1461)) AS jy,
        days % 1461 AS days
    FROM y1
),
y3 AS (
    SELECT
        hm,
        CASE
            WHEN days > 365 THEN jy + ((days - 1) / 365)
            ELSE jy
        END AS jy,
        CASE
            WHEN days > 365 THEN (days - 1) % 365
            ELSE days
        END AS days
    FROM y2
)
SELECT
    CONVERT(nvarchar(16),
        CONCAT(
            RIGHT(CONCAT(N'0000', CONVERT(nvarchar(8), jy)), 4),
            N'/',
            RIGHT(CONCAT(N'0', CONVERT(nvarchar(4),
                CASE WHEN days < 186 THEN 1 + (days / 31) ELSE 7 + ((days - 186) / 30) END
            )), 2),
            N'/',
            RIGHT(CONCAT(N'0', CONVERT(nvarchar(4),
                CASE WHEN days < 186 THEN 1 + (days % 31) ELSE 1 + ((days - 186) % 30) END
            )), 2),
            N' ',
            hm
        )
    ) AS shamsi
FROM y3;
GO

SELECT OBJECT_ID(N'dbo.tan_shamsi', N'IF') AS tan_shamsi_object_id;
GO

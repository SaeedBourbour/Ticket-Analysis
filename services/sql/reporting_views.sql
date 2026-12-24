/*
  Reporting views for ServiceManager dashboards.
  Apply with:  python manage.py create_reporting_views
  Or run this script in SSMS against the WF database.

  LIVE / ONLINE: every object below is a normal SQL Server VIEW (CREATE VIEW),
  not a snapshot, not an indexed/materialized view. SELECT always reads current
  rows from the base tables (WF + cross-database MagicData where used).
  After INSERT/UPDATE/DELETE in those tables, the next query on the view
  already reflects the change — no refresh job is required.

  All views include date columns for time-based filtering/reporting where relevant.
*/

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

/* ============================================================
   1) Full catalog + tree (1 row per service code)
   Filter later by priority / type / status / dates.
   ============================================================ */
CREATE OR ALTER VIEW dbo.vw_rpt_service_catalog
AS
SELECT
    cp.final_code                         AS service_code,
    LEFT(cp.final_code, 3)                AS primary_code,
    SUBSTRING(cp.final_code, 4, 4)        AS sub_code,
    RIGHT(cp.final_code, 2)               AS mm_code,

    s.service_id                          AS primary_id,
    s.service_name                        AS primary_name,
    ss.subservice_id                      AS sub_id,
    ss.subservice_name                    AS sub_name,
    ms.microservice_id                    AS micro_id,
    ms.microservice_name                  AS micro_name,

    sn.service_name                       AS service_display_name,
    sn.primary_service_name               AS sn_primary_name,
    sn.sub_service_name                   AS sn_sub_name,
    sn.micro_service_name                 AS sn_micro_name,
    sn.sdm_service_name,
    sn.irm_service_name,

    sm.mode_name                          AS catalog_service_mode,
    st.type_name                          AS service_type,
    sp.priority_name                      AS service_priority,
    sp.priority_level,
    sz.zone_name                          AS service_zone,
    sst.status_name                       AS service_status,

    sc.service_scope,
    sc.service_availability,
    sc.service_infra_model,
    sc.service_support_level,
    sc.mgn_service_level,
    sc.service_target,
    sc.throughput_size,
    sc.throughput_unit,
    sc.service_description,
    sc.service_owner                      AS catalog_owner_text,
    sc.technical_contact,
    sc.business_contact,
    sc.approve                            AS catalog_approve,

    cp.service_delivery_code,
    cp.vendor_id,
    cp.approve                            AS code_approve,
    cp.is_deleted                         AS code_is_deleted,

    cp.created_at                         AS code_created_at,
    cp.deleted_at                         AS code_deleted_at,
    sc.created_at                         AS catalog_created_at,
    sc.updated_at                         AS catalog_updated_at,
    sc.deleted_at                         AS catalog_deleted_at,
    sn.created_at                         AS service_name_created_at,
    CAST(cp.created_at AS date)           AS code_created_date,
    CAST(sc.updated_at AS date)           AS catalog_updated_date
FROM dbo.code_proj AS cp
INNER JOIN dbo.services AS s
    ON s.service_id = cp.service_id
INNER JOIN dbo.subservices AS ss
    ON ss.subservice_id = cp.subservice_id
LEFT JOIN dbo.microservices AS ms
    ON ms.microservice_id = cp.microservice_id
LEFT JOIN dbo.service_catalog AS sc
    ON sc.service_code_id = cp.final_code
   AND ISNULL(sc.is_deleted, 0) = 0
LEFT JOIN dbo.service_modes AS sm
    ON sm.mode_id = sc.service_mode_id
LEFT JOIN dbo.service_types AS st
    ON st.type_id = sc.service_type_id
LEFT JOIN dbo.service_priorities AS sp
    ON sp.priority_id = sc.service_priority_id
LEFT JOIN dbo.service_zones AS sz
    ON sz.zone_id = sc.service_zone_id
LEFT JOIN dbo.service_statuses AS sst
    ON sst.status_id = sc.service_status_id
OUTER APPLY (
    SELECT TOP (1) snx.*
    FROM dbo.ServiceName AS snx
    WHERE snx.codeProject = LEFT(cp.final_code, 9)
       OR snx.codeProject = cp.final_code
    ORDER BY snx.id DESC
) AS sn
WHERE ISNULL(cp.is_deleted, 0) = 0;
GO

/* ============================================================
   2) Catalog + DataCenter (filter by datacenter_name)
   One row per service × datacenter assignment.
   ============================================================ */
CREATE OR ALTER VIEW dbo.vw_rpt_service_catalog_by_datacenter
AS
SELECT
    dc.name                               AS datacenter_name,
    dc.datacenter_id,
    dcm.mode_name                         AS datacenter_service_mode,
    sa.availability_name                  AS datacenter_availability,
    sa.availability_percentage,
    sdc.cluster                           AS datacenter_cluster,

    cat.service_code,
    cat.primary_code,
    cat.sub_code,
    cat.mm_code,
    cat.primary_name,
    cat.sub_name,
    cat.micro_name,
    cat.service_display_name,
    cat.sn_primary_name,
    cat.sn_sub_name,
    cat.sn_micro_name,
    cat.sdm_service_name,
    cat.irm_service_name,

    cat.catalog_service_mode,
    cat.service_type,
    cat.service_priority,
    cat.priority_level,
    cat.service_zone,
    cat.service_status,
    cat.service_scope,
    cat.service_availability,
    cat.service_infra_model,
    cat.service_support_level,
    cat.mgn_service_level,
    cat.service_target,
    cat.throughput_size,
    cat.throughput_unit,
    cat.service_description,
    cat.catalog_owner_text,
    cat.technical_contact,
    cat.business_contact,
    cat.catalog_approve,
    cat.service_delivery_code,
    cat.vendor_id,

    /* Dates */
    sdc.created_at                        AS dc_assignment_created_at,
    sdc.updated_at                        AS dc_assignment_updated_at,
    sdc.deleted_at                        AS dc_assignment_deleted_at,
    dc.created_at                         AS datacenter_created_at,
    cat.code_created_at,
    cat.catalog_created_at,
    cat.catalog_updated_at,
    cat.service_name_created_at,
    CAST(sdc.created_at AS date)          AS dc_assignment_created_date,
    CAST(sdc.updated_at AS date)          AS dc_assignment_updated_date,
    CAST(cat.catalog_updated_at AS date)  AS catalog_updated_date,
    CAST(cat.code_created_at AS date)     AS code_created_date
FROM dbo.service_data_center_modes AS sdc
INNER JOIN dbo.data_centers AS dc
    ON dc.datacenter_id = sdc.datacenter_id
INNER JOIN dbo.data_center_service_modes AS dcm
    ON dcm.mode_id = sdc.mode_id
LEFT JOIN dbo.service_availabilities AS sa
    ON sa.availability_id = sdc.availability_id
INNER JOIN dbo.vw_rpt_service_catalog AS cat
    ON cat.service_code = sdc.service_code
WHERE ISNULL(sdc.is_deleted, 0) = 0;
GO

/* ============================================================
   3) DataCenter inventory (quick DC dashboard)
   ============================================================ */
CREATE OR ALTER VIEW dbo.vw_rpt_datacenter_inventory
AS
SELECT
    dc.datacenter_id,
    dc.name                               AS datacenter_name,
    dcm.mode_name                         AS datacenter_service_mode,
    sa.availability_name                  AS datacenter_availability,
    sdc.cluster,
    sdc.service_code,
    cat.service_display_name,
    cat.primary_name,
    cat.sub_name,
    cat.micro_name,
    cat.service_priority,
    cat.service_type,
    cat.service_status,
    cat.service_scope,
    sdc.created_at                        AS assignment_created_at,
    sdc.updated_at                        AS assignment_updated_at,
    dc.created_at                         AS datacenter_created_at,
    CAST(sdc.created_at AS date)          AS assignment_created_date,
    CAST(sdc.updated_at AS date)          AS assignment_updated_date
FROM dbo.service_data_center_modes AS sdc
INNER JOIN dbo.data_centers AS dc
    ON dc.datacenter_id = sdc.datacenter_id
INNER JOIN dbo.data_center_service_modes AS dcm
    ON dcm.mode_id = sdc.mode_id
LEFT JOIN dbo.service_availabilities AS sa
    ON sa.availability_id = sdc.availability_id
LEFT JOIN dbo.vw_rpt_service_catalog AS cat
    ON cat.service_code = sdc.service_code
WHERE ISNULL(sdc.is_deleted, 0) = 0;
GO

/* ============================================================
   4) Services by Priority (dashboard-ready)
   ============================================================ */
CREATE OR ALTER VIEW dbo.vw_rpt_service_by_priority
AS
SELECT
    service_priority,
    priority_level,
    service_code,
    service_display_name,
    primary_name,
    sub_name,
    micro_name,
    service_type,
    service_status,
    service_scope,
    service_zone,
    catalog_service_mode,
    service_infra_model,
    service_support_level,
    code_created_at,
    catalog_created_at,
    catalog_updated_at,
    code_created_date,
    catalog_updated_date
FROM dbo.vw_rpt_service_catalog;
GO

/* ============================================================
   5) Services by Type / Status / Scope
   ============================================================ */
CREATE OR ALTER VIEW dbo.vw_rpt_service_by_type_status
AS
SELECT
    service_type,
    service_status,
    service_scope,
    service_priority,
    service_code,
    service_display_name,
    primary_name,
    sub_name,
    micro_name,
    service_zone,
    catalog_service_mode,
    service_infra_model,
    service_support_level,
    mgn_service_level,
    service_target,
    code_created_at,
    catalog_created_at,
    catalog_updated_at,
    code_created_date,
    catalog_updated_date
FROM dbo.vw_rpt_service_catalog;
GO

/* ============================================================
   6) Service Delivery history + service names + dates
   ============================================================ */
CREATE OR ALTER VIEW dbo.vw_rpt_service_delivery
AS
SELECT
    sdr.id                                AS delivery_record_id,
    sdr.service_delivery_code,
    sdr.final_code                        AS service_code,
    sdr.delivery_type,
    sdr.delivery_description,
    sdr.department                        AS delivery_department,
    sdr.delivered_by_name,
    u.username                            AS delivered_by_username,
    LTRIM(RTRIM(CONCAT(ISNULL(u.first_name, ''), ' ', ISNULL(u.last_name, '')))) AS delivered_by_full_name,

    cat.service_display_name,
    cat.primary_name,
    cat.sub_name,
    cat.micro_name,
    cat.service_priority,
    cat.service_type,
    cat.service_status,

    sdr.delivery_date,
    sdr.created_at                        AS delivery_created_at,
    CAST(sdr.delivery_date AS date)       AS delivery_date_only,
    CAST(sdr.created_at AS date)          AS delivery_created_date,
    YEAR(ISNULL(sdr.delivery_date, sdr.created_at))  AS delivery_year,
    MONTH(ISNULL(sdr.delivery_date, sdr.created_at)) AS delivery_month
FROM dbo.service_delivery_record AS sdr
LEFT JOIN dbo.auth_user AS u
    ON u.id = sdr.delivered_by_id
LEFT JOIN dbo.vw_rpt_service_catalog AS cat
    ON cat.service_code = sdr.final_code;
GO

/* ============================================================
   7) Service Owners + hierarchy + dates
   ============================================================ */
CREATE OR ALTER VIEW dbo.vw_rpt_service_owners
AS
SELECT
    so.owner_id,
    so.service_code,
    so.owner_name,
    so.email,
    so.cell_phone,
    so.location_address,
    so.description                        AS owner_description,
    ot.owner_type_name,
    sd.department_name,
    so.approve                            AS owner_approve,

    cat.service_display_name,
    cat.primary_name,
    cat.sub_name,
    cat.micro_name,
    cat.service_priority,
    cat.service_type,
    cat.service_status,

    so.created_at                         AS owner_created_at,
    so.updated_at                         AS owner_updated_at,
    so.deleted_at                         AS owner_deleted_at,
    CAST(so.created_at AS date)           AS owner_created_date,
    CAST(so.updated_at AS date)           AS owner_updated_date
FROM dbo.service_owner AS so
LEFT JOIN dbo.service_owner_types AS ot
    ON ot.owner_type_id = so.owner_type_id
LEFT JOIN dbo.service_departments AS sd
    ON sd.department_id = so.department_id
LEFT JOIN dbo.vw_rpt_service_catalog AS cat
    ON cat.service_code = so.service_code
WHERE ISNULL(so.is_deleted, 0) = 0;
GO

/* ============================================================
   8) Tree hierarchy only (Primary / Sub / Micro) + dates
   ============================================================ */
CREATE OR ALTER VIEW dbo.vw_rpt_service_tree
AS
SELECT
    cp.final_code                         AS service_code,
    s.service_id                          AS primary_id,
    s.service_name                        AS primary_name,
    ss.subservice_id                      AS sub_id,
    ss.subservice_name                    AS sub_name,
    ms.microservice_id                    AS micro_id,
    ms.microservice_name                  AS micro_name,
    sn.service_name                       AS service_display_name,
    s.created_at                          AS primary_created_at,
    ss.created_at                         AS sub_created_at,
    ms.created_at                         AS micro_created_at,
    cp.created_at                         AS code_created_at,
    CAST(cp.created_at AS date)           AS code_created_date,
    CAST(s.created_at AS date)            AS primary_created_date,
    CAST(ss.created_at AS date)           AS sub_created_date
FROM dbo.code_proj AS cp
INNER JOIN dbo.services AS s ON s.service_id = cp.service_id
INNER JOIN dbo.subservices AS ss ON ss.subservice_id = cp.subservice_id
LEFT JOIN dbo.microservices AS ms ON ms.microservice_id = cp.microservice_id
OUTER APPLY (
    SELECT TOP (1) snx.service_name
    FROM dbo.ServiceName AS snx
    WHERE snx.codeProject = LEFT(cp.final_code, 9)
       OR snx.codeProject = cp.final_code
    ORDER BY snx.id DESC
) AS sn
WHERE ISNULL(cp.is_deleted, 0) = 0
  AND ISNULL(s.is_deleted, 0) = 0
  AND ISNULL(ss.is_deleted, 0) = 0;
GO

/* ============================================================
   9) DataCenter summary counts (for quick KPI cards)
   ============================================================ */
CREATE OR ALTER VIEW dbo.vw_rpt_datacenter_summary
AS
SELECT
    datacenter_name,
    datacenter_id,
    COUNT(DISTINCT service_code)          AS service_count,
    COUNT(*)                              AS assignment_count,
    MIN(assignment_created_at)            AS first_assignment_at,
    MAX(assignment_updated_at)            AS last_assignment_at,
    MIN(CAST(assignment_created_at AS date)) AS first_assignment_date,
    MAX(CAST(assignment_updated_at AS date)) AS last_assignment_date
FROM dbo.vw_rpt_datacenter_inventory
GROUP BY datacenter_name, datacenter_id;
GO

/* ============================================================
   10) Service <-> RackUnit <-> RackDetails (MagicData) — LIVE view
   One row per (service_code x RackUnit x RackDetails) sharing CodeProject.

   IMPORTANT: These are standard SQL Server VIEWS (not snapshots / not
   materialized). Any INSERT/UPDATE/DELETE in underlying WF or MagicData
   tables is visible immediately on the next SELECT from the view.

   DC_Rack improvement: MagicData often stores DC_Rack as prefix+RackNumber
   (e.g. BabaeiR801 / Persian prefix+R801). The view exposes the prefix only
   while RackNumber stays in its own column — matching the preferred report layout.
   ============================================================ */
CREATE OR ALTER VIEW dbo.vw_rpt_service_rack_location
AS
WITH direct_rows AS (
    /*
      Prefer the live CodeProject stored directly in MagicData. LEFT JOIN is
      intentional: a service must not disappear just because RackDetails has
      not been populated yet.
    */
    SELECT
        LTRIM(RTRIM(ru.CodeProject)) AS service_code,
        rd.ServiceName AS magic_service_name,
        ru.DC,
        ru.Rack,
        ru.Unit,
        rd.Floor,
        rd.DC_Rack,
        rd.RackNumber,
        rd.Telco_Tech,
        rd.Location,
        rd.Zone,
        ru.ID AS rackunit_id,
        rd.ID AS rackdetails_id,
        ru.Unit_dev_name AS unit_dev_name,
        ru.Dev_name AS rack_dev_name,
        ru.Owner AS rack_owner,
        rd.Macro_Service AS macro_service,
        rd.MicroService AS micro_service,
        ru.ServiceDeliveryId AS rackunit_delivery_id,
        rd.ServiceDeliveryId AS rackdetails_delivery_id,
        ru.service_delivery_Date AS rackunit_delivery_date,
        rd.service_delivery_Date AS rackdetails_delivery_date
    FROM MagicData.dbo.RackUnit AS ru
    LEFT JOIN MagicData.dbo.RackDetails AS rd
        ON LTRIM(RTRIM(ISNULL(ru.CodeProject, N''))) <> N''
       AND LTRIM(RTRIM(ru.CodeProject)) = LTRIM(RTRIM(rd.CodeProject))
    WHERE LTRIM(RTRIM(ISNULL(ru.CodeProject, N''))) <> N''

    UNION ALL

    /* Also retain a service that exists only in RackDetails. */
    SELECT
        LTRIM(RTRIM(rd.CodeProject)) AS service_code,
        rd.ServiceName AS magic_service_name,
        NULL AS DC,
        NULL AS Rack,
        NULL AS Unit,
        rd.Floor,
        rd.DC_Rack,
        rd.RackNumber,
        rd.Telco_Tech,
        rd.Location,
        rd.Zone,
        NULL AS rackunit_id,
        rd.ID AS rackdetails_id,
        NULL AS unit_dev_name,
        NULL AS rack_dev_name,
        NULL AS rack_owner,
        rd.Macro_Service AS macro_service,
        rd.MicroService AS micro_service,
        NULL AS rackunit_delivery_id,
        rd.ServiceDeliveryId AS rackdetails_delivery_id,
        NULL AS rackunit_delivery_date,
        rd.service_delivery_Date AS rackdetails_delivery_date
    FROM MagicData.dbo.RackDetails AS rd
    WHERE LTRIM(RTRIM(ISNULL(rd.CodeProject, N''))) <> N''
      AND NOT EXISTS (
          SELECT 1
          FROM MagicData.dbo.RackUnit AS ru
          WHERE LTRIM(RTRIM(ISNULL(ru.CodeProject, N''))) =
                LTRIM(RTRIM(rd.CodeProject))
      )
),
mediator_rows AS (
    /*
      Fallback for legacy records whose MagicData CodeProject is empty but
      WF Table Relations still contain RackUnit_ID / Rack_DataSet_ID.
    */
    SELECT
        LTRIM(RTRIM(CAST(mru.ProjectId AS NVARCHAR(50)))) AS service_code,
        rd.ServiceName AS magic_service_name,
        ru.DC,
        ru.Rack,
        ru.Unit,
        rd.Floor,
        rd.DC_Rack,
        rd.RackNumber,
        rd.Telco_Tech,
        rd.Location,
        rd.Zone,
        ru.ID AS rackunit_id,
        rd.ID AS rackdetails_id,
        ru.Unit_dev_name AS unit_dev_name,
        ru.Dev_name AS rack_dev_name,
        ru.Owner AS rack_owner,
        rd.Macro_Service AS macro_service,
        rd.MicroService AS micro_service,
        ru.ServiceDeliveryId AS rackunit_delivery_id,
        rd.ServiceDeliveryId AS rackdetails_delivery_id,
        ru.service_delivery_Date AS rackunit_delivery_date,
        rd.service_delivery_Date AS rackdetails_delivery_date
    FROM dbo.Mediator_RackUnit_ID AS mru
    INNER JOIN dbo.Mediator_Rack_DataSet_ID AS mrd
        ON LTRIM(RTRIM(CAST(mrd.ProjectId AS NVARCHAR(50)))) =
           LTRIM(RTRIM(CAST(mru.ProjectId AS NVARCHAR(50))))
    INNER JOIN MagicData.dbo.RackUnit AS ru
        ON ru.ID = TRY_CONVERT(INT, LTRIM(RTRIM(CAST(mru.FieldValue AS NVARCHAR(50)))))
    LEFT JOIN MagicData.dbo.RackDetails AS rd
        ON rd.ID = TRY_CONVERT(INT, LTRIM(RTRIM(CAST(mrd.FieldValue AS NVARCHAR(50)))))
    WHERE LTRIM(RTRIM(CAST(mru.ProjectId AS NVARCHAR(50)))) <> N''
      AND NOT EXISTS (
          SELECT 1
          FROM direct_rows AS dr
          WHERE dr.service_code =
                LTRIM(RTRIM(CAST(mru.ProjectId AS NVARCHAR(50))))
      )
)
SELECT
    cat.service_code,
    COALESCE(cat.service_display_name, rows_from_magic.magic_service_name, N'') AS serviceName,

    rows_from_magic.DC                    AS DC,
    rows_from_magic.Rack                  AS Rack,
    rows_from_magic.Unit                  AS Unit,
    rows_from_magic.Floor                 AS Floor,

    /* Strip trailing RackNumber from concatenated DC_Rack source values. */
    CASE
        WHEN rows_from_magic.RackNumber IS NOT NULL
         AND LEN(LTRIM(RTRIM(rows_from_magic.RackNumber))) > 0
         AND rows_from_magic.DC_Rack IS NOT NULL
         AND RIGHT(
                LTRIM(RTRIM(rows_from_magic.DC_Rack)),
                LEN(LTRIM(RTRIM(rows_from_magic.RackNumber)))
             ) = LTRIM(RTRIM(rows_from_magic.RackNumber))
        THEN LEFT(
                LTRIM(RTRIM(rows_from_magic.DC_Rack)),
                LEN(LTRIM(RTRIM(rows_from_magic.DC_Rack))) -
                LEN(LTRIM(RTRIM(rows_from_magic.RackNumber)))
             )
        ELSE rows_from_magic.DC_Rack
    END                                   AS DC_Rack,

    rows_from_magic.RackNumber            AS RackNumber,
    rows_from_magic.Telco_Tech            AS Telco_Tech,
    rows_from_magic.Location              AS Location,
    rows_from_magic.Zone                  AS Zone,
    rows_from_magic.rackunit_id,
    rows_from_magic.rackdetails_id,
    rows_from_magic.unit_dev_name,
    rows_from_magic.rack_dev_name,
    rows_from_magic.rack_owner,
    rows_from_magic.macro_service,
    rows_from_magic.micro_service,

    cat.primary_name,
    cat.sub_name,
    cat.micro_name,
    cat.service_priority,
    cat.service_type,
    cat.service_status,

    rows_from_magic.rackunit_delivery_id,
    rows_from_magic.rackdetails_delivery_id,
    rows_from_magic.rackunit_delivery_date,
    rows_from_magic.rackdetails_delivery_date,
    CAST(rows_from_magic.rackunit_delivery_date AS date) AS rackunit_delivery_date_only,
    CAST(rows_from_magic.rackdetails_delivery_date AS date) AS rackdetails_delivery_date_only
FROM dbo.vw_rpt_service_catalog AS cat
LEFT JOIN (
    SELECT * FROM direct_rows
    UNION ALL
    SELECT * FROM mediator_rows
) AS rows_from_magic
    ON rows_from_magic.service_code = cat.service_code;
GO

/* ============================================================
   11) Same rack/location inventory via WF Mediator links (LIVE)
   Use when MagicData.CodeProject is empty but catalog Table Relations
   (Mediator_RackUnit_ID / Mediator_Rack_DataSet_ID) still link the IDs.
   Grain: service x linked RackUnit x linked RackDetails.
   ============================================================ */
CREATE OR ALTER VIEW dbo.vw_rpt_service_rack_location_via_mediator
AS
SELECT
    LTRIM(RTRIM(CAST(mru.ProjectId AS NVARCHAR(50)))) AS service_code,
    COALESCE(sn.service_name, rd.ServiceName, N'') AS serviceName,

    ru.DC                                 AS DC,
    ru.Rack                               AS Rack,
    ru.Unit                               AS Unit,
    rd.Floor                              AS Floor,

    CASE
        WHEN rd.RackNumber IS NOT NULL
         AND LEN(LTRIM(RTRIM(rd.RackNumber))) > 0
         AND rd.DC_Rack IS NOT NULL
         AND RIGHT(
                LTRIM(RTRIM(rd.DC_Rack)),
                LEN(LTRIM(RTRIM(rd.RackNumber)))
             ) = LTRIM(RTRIM(rd.RackNumber))
        THEN LEFT(
                LTRIM(RTRIM(rd.DC_Rack)),
                LEN(LTRIM(RTRIM(rd.DC_Rack))) - LEN(LTRIM(RTRIM(rd.RackNumber)))
             )
        ELSE rd.DC_Rack
    END                                   AS DC_Rack,

    rd.RackNumber                         AS RackNumber,
    rd.Telco_Tech                         AS Telco_Tech,
    rd.Location                           AS Location,

    rd.Zone                               AS Zone,
    ru.ID                                 AS rackunit_id,
    rd.ID                                 AS rackdetails_id,
    LTRIM(RTRIM(CAST(mru.FieldValue AS NVARCHAR(50)))) AS mediator_rackunit_value,
    LTRIM(RTRIM(CAST(mrd.FieldValue AS NVARCHAR(50)))) AS mediator_rackdetails_value,

    cat.primary_name,
    cat.sub_name,
    cat.micro_name,
    cat.service_priority,
    cat.service_type,
    cat.service_status,

    ru.service_delivery_Date              AS rackunit_delivery_date,
    rd.service_delivery_Date              AS rackdetails_delivery_date,
    CAST(ru.service_delivery_Date AS date) AS rackunit_delivery_date_only,
    CAST(rd.service_delivery_Date AS date) AS rackdetails_delivery_date_only
FROM dbo.Mediator_RackUnit_ID AS mru
INNER JOIN dbo.Mediator_Rack_DataSet_ID AS mrd
    ON LTRIM(RTRIM(CAST(mrd.ProjectId AS NVARCHAR(50)))) =
       LTRIM(RTRIM(CAST(mru.ProjectId AS NVARCHAR(50))))
INNER JOIN MagicData.dbo.RackUnit AS ru
    ON ru.ID = TRY_CONVERT(INT, LTRIM(RTRIM(CAST(mru.FieldValue AS NVARCHAR(50)))))
INNER JOIN MagicData.dbo.RackDetails AS rd
    ON rd.ID = TRY_CONVERT(INT, LTRIM(RTRIM(CAST(mrd.FieldValue AS NVARCHAR(50)))))
LEFT JOIN dbo.vw_rpt_service_catalog AS cat
    ON cat.service_code = LTRIM(RTRIM(CAST(mru.ProjectId AS NVARCHAR(50))))
OUTER APPLY (
    SELECT TOP (1) snx.service_name
    FROM dbo.ServiceName AS snx
    WHERE snx.codeProject = LEFT(LTRIM(RTRIM(CAST(mru.ProjectId AS NVARCHAR(50)))), 9)
       OR snx.codeProject = LTRIM(RTRIM(CAST(mru.ProjectId AS NVARCHAR(50))))
    ORDER BY snx.id DESC
) AS sn;
GO
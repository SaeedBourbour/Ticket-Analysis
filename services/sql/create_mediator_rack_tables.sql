-- ایجاد جداول Mediator_RackUnit_ID و Mediator_Rack_DataSet_ID
-- این اسکریپت برای ایجاد جداول Mediator برای RackUnit_ID و Rack_DataSet_ID استفاده می‌شود

USE [WF]
GO

-- ایجاد جدول Mediator_RackUnit_ID
IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[Mediator_RackUnit_ID]') AND type in (N'U'))
BEGIN
    CREATE TABLE [dbo].[Mediator_RackUnit_ID](
        [MediatorId] [int] IDENTITY(1,1) NOT NULL,
        [ProjectId] [nvarchar](20) NULL,
        [FieldValue] [nvarchar](max) NULL,
        [CreatedAt] [datetime] NULL DEFAULT (getdate()),
        [servicedeliveryId] [nvarchar](20) NULL,
        [service_delivery_Date] [datetime] NULL,
        CONSTRAINT [PK_Mediator_RackUnit_ID] PRIMARY KEY CLUSTERED ([MediatorId] ASC)
    ) ON [PRIMARY] TEXTIMAGE_ON [PRIMARY]
    
    PRINT 'Table Mediator_RackUnit_ID created successfully'
END
ELSE
BEGIN
    PRINT 'Table Mediator_RackUnit_ID already exists'
    
    -- بررسی وجود ستون service_delivery_Date
    IF NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID(N'[dbo].[Mediator_RackUnit_ID]') AND name = 'service_delivery_Date')
    BEGIN
        ALTER TABLE [dbo].[Mediator_RackUnit_ID] ADD [service_delivery_Date] [datetime] NULL
        PRINT 'Column service_delivery_Date added to Mediator_RackUnit_ID'
    END
END
GO

-- ایجاد جدول Mediator_Rack_DataSet_ID
IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[Mediator_Rack_DataSet_ID]') AND type in (N'U'))
BEGIN
    CREATE TABLE [dbo].[Mediator_Rack_DataSet_ID](
        [MediatorId] [int] IDENTITY(1,1) NOT NULL,
        [ProjectId] [nvarchar](20) NULL,
        [FieldValue] [nvarchar](max) NULL,
        [CreatedAt] [datetime] NULL DEFAULT (getdate()),
        [servicedeliveryId] [nvarchar](20) NULL,
        [service_delivery_Date] [datetime] NULL,
        CONSTRAINT [PK_Mediator_Rack_DataSet_ID] PRIMARY KEY CLUSTERED ([MediatorId] ASC)
    ) ON [PRIMARY] TEXTIMAGE_ON [PRIMARY]
    
    PRINT 'Table Mediator_Rack_DataSet_ID created successfully'
END
ELSE
BEGIN
    PRINT 'Table Mediator_Rack_DataSet_ID already exists'
    
    -- بررسی وجود ستون service_delivery_Date
    IF NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID(N'[dbo].[Mediator_Rack_DataSet_ID]') AND name = 'service_delivery_Date')
    BEGIN
        ALTER TABLE [dbo].[Mediator_Rack_DataSet_ID] ADD [service_delivery_Date] [datetime] NULL
        PRINT 'Column service_delivery_Date added to Mediator_Rack_DataSet_ID'
    END
END
GO

PRINT 'Script completed successfully'


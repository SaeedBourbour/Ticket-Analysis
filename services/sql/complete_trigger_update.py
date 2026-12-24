#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
اسکریپت کامل برای به‌روزرسانی خودکار تمام Triggerها
افزودن ServiceDeliveryCode و ServiceDeliveryDate به تمام INSERT و UPDATE statement‌ها
"""

import re

# خواندن فایل
with open('CREATE_ALL_TRIGGERS.sql', 'r', encoding='utf-8') as f:
    lines = f.readlines()

content = ''.join(lines)
original_content = content

# لیست نام جدول‌ها برای هر Trigger
table_names = {
    'TRG_IRM_PHM_ID': 'Irm_Physical',
    'TRG_IRM_VM_ID': 'Irm_VM',
    'TRG_Rack_DataSet_ID': 'Rack_DataSet',
    'TRG_RackUnit_ID': 'RackUnit',
    'TRG_VDI_ID': 'VDI',
    'TRG_NR_ID': 'NR',
    'TRG_Network_ID': 'Network',
    'TRG_DCIM': 'DCIM',
    'TRG_SDM_Key': 'SDM',
    'TRG_IPBB_iPAM': 'IPBB_iPAM',
    'TRG_ServiceDescription': 'ServiceDescription'
}

# الگوی 1: افزودن متغیرها (فقط برای Triggerهایی که ندارند)
declare_pattern = r'(DECLARE @ProjectID NVARCHAR\(20\);\s+DECLARE @FieldValue NVARCHAR\(MAX\);\s+DECLARE @ServiceType NVARCHAR\(100\);\s+DECLARE @Exists BIT = 0;)(?!\s+DECLARE @ServiceDeliveryCode)'
declare_replacement = r'''\1
        DECLARE @ServiceDeliveryCode NVARCHAR(50);
        DECLARE @ServiceDeliveryDate DATETIME;'''

content = re.sub(declare_pattern, declare_replacement, content)

# الگوی 2: افزودن SELECT (فقط برای Triggerهایی که ندارند)
select_pattern = r'(SELECT @ServiceType = st\.type_name\s+FROM \[WF\]\.\[dbo\]\.\[service_catalog\] sc\s+INNER JOIN \[WF\]\.\[dbo\]\.\[service_types\] st ON sc\.service_type_id = st\.type_id\s+WHERE sc\.service_code_id = @ProjectID;)(?!\s+-- دریافت ServiceDeliveryCode)'
select_replacement = r'''\1
            
            -- دریافت ServiceDeliveryCode و تاریخ Service Delivery از code_proj
            SELECT 
                @ServiceDeliveryCode = service_delivery_code,
                @ServiceDeliveryDate = created_at
            FROM [WF].[dbo].[code_proj]
            WHERE final_code = @ProjectID;'''

content = re.sub(select_pattern, select_replacement, content)

# الگوی 3: به‌روزرسانی UPDATE statements
# این الگو برای UPDATE هایی که فقط CodeProject را set می‌کنند
def replace_update(match):
    table_name = match.group(1)
    where_clause = match.group(2).strip()
    table_var = table_name.replace('[', '').replace(']', '').replace('.', '_')
    
    return f'''DECLARE @UpdateSQL_{table_var} NVARCHAR(MAX) = '';
                    IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[{table_name}]') AND name = 'CodeProject')
                    BEGIN
                        SET @UpdateSQL_{table_var} = 'CodeProject = @ProjectID';
                        
                        IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[{table_name}]') AND name = 'ServiceDeliveryCode')
                            SET @UpdateSQL_{table_var} = @UpdateSQL_{table_var} + ', ServiceDeliveryCode = @ServiceDeliveryCode';
                        
                        IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[{table_name}]') AND name = 'ServiceDeliveryDate')
                            SET @UpdateSQL_{table_var} = @UpdateSQL_{table_var} + ', ServiceDeliveryDate = @ServiceDeliveryDate';
                        
                        IF LEN(@UpdateSQL_{table_var}) > 0
                        BEGIN
                            DECLARE @UpdateQuery_{table_var} NVARCHAR(MAX) = 'UPDATE [MagicData].[dbo].[{table_name}] SET ' + @UpdateSQL_{table_var} + ' WHERE {where_clause}';
                            EXEC sp_executesql @UpdateQuery_{table_var}, N'@ProjectID NVARCHAR(20), @FieldValue NVARCHAR(MAX), @ServiceDeliveryCode NVARCHAR(50), @ServiceDeliveryDate DATETIME', @ProjectID, @FieldValue, @ServiceDeliveryCode, @ServiceDeliveryDate;
                        END
                    END'''

# الگوی UPDATE ساده
update_pattern = r'UPDATE \[MagicData\]\.\[dbo\]\.\[(\w+)\]\s+SET CodeProject = @ProjectID\s+(WHERE .+?);'
content = re.sub(update_pattern, replace_update, content, flags=re.DOTALL)

# الگوی 4: به‌روزرسانی INSERT statements با VALUES
def replace_insert_values(match):
    table_name = match.group(1)
    id_col = match.group(2)
    table_var = table_name.replace('[', '').replace(']', '')
    
    return f'''DECLARE @InsertCols_{table_var} NVARCHAR(MAX) = '[{id_col}]';
                            DECLARE @InsertVals_{table_var} NVARCHAR(MAX) = '@FieldValue';
                            
                            SET @InsertCols_{table_var} = @InsertCols_{table_var} + ', CodeProject';
                            SET @InsertVals_{table_var} = @InsertVals_{table_var} + ', @ProjectID';
                            
                            IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[{table_name}]') AND name = 'ServiceDeliveryCode')
                            BEGIN
                                SET @InsertCols_{table_var} = @InsertCols_{table_var} + ', ServiceDeliveryCode';
                                SET @InsertVals_{table_var} = @InsertVals_{table_var} + ', @ServiceDeliveryCode';
                            END
                            
                            IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[{table_name}]') AND name = 'ServiceDeliveryDate')
                            BEGIN
                                SET @InsertCols_{table_var} = @InsertCols_{table_var} + ', ServiceDeliveryDate';
                                SET @InsertVals_{table_var} = @InsertVals_{table_var} + ', @ServiceDeliveryDate';
                            END
                            
                            DECLARE @InsertQry_{table_var} NVARCHAR(MAX) = 'INSERT INTO [MagicData].[dbo].[{table_name}] (' + @InsertCols_{table_var} + ') VALUES (' + @InsertVals_{table_var} + ')';
                            EXEC sp_executesql @InsertQry_{table_var}, N'@FieldValue NVARCHAR(MAX), @ProjectID NVARCHAR(20), @ServiceDeliveryCode NVARCHAR(50), @ServiceDeliveryDate DATETIME', @FieldValue, @ProjectID, @ServiceDeliveryCode, @ServiceDeliveryDate;'''

# الگوی INSERT با VALUES
insert_values_pattern = r'INSERT INTO \[MagicData\]\.\[dbo\]\.\[(\w+)\] \(\[([ID|Id|id]+)\], CodeProject\) VALUES \(@FieldValue, @ProjectID\);'
content = re.sub(insert_values_pattern, replace_insert_values, content)

# الگوی INSERT با SELECT
def replace_insert_select(match):
    table_name = match.group(1)
    id_col = match.group(2)
    table_var = table_name.replace('[', '').replace(']', '')
    
    return f'''DECLARE @InsertCols_{table_var}_sel NVARCHAR(MAX) = '[{id_col}]';
                        DECLARE @InsertVals_{table_var}_sel NVARCHAR(MAX) = '@FieldValue';
                        
                        SET @InsertCols_{table_var}_sel = @InsertCols_{table_var}_sel + ', CodeProject';
                        SET @InsertVals_{table_var}_sel = @InsertVals_{table_var}_sel + ', @ProjectID';
                        
                        IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[{table_name}]') AND name = 'ServiceDeliveryCode')
                        BEGIN
                            SET @InsertCols_{table_var}_sel = @InsertCols_{table_var}_sel + ', ServiceDeliveryCode';
                            SET @InsertVals_{table_var}_sel = @InsertVals_{table_var}_sel + ', @ServiceDeliveryCode';
                        END
                        
                        IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[{table_name}]') AND name = 'ServiceDeliveryDate')
                        BEGIN
                            SET @InsertCols_{table_var}_sel = @InsertCols_{table_var}_sel + ', ServiceDeliveryDate';
                            SET @InsertVals_{table_var}_sel = @InsertVals_{table_var}_sel + ', @ServiceDeliveryDate';
                        END
                        
                        DECLARE @InsertQry_{table_var}_sel NVARCHAR(MAX) = 'INSERT INTO [MagicData].[dbo].[{table_name}] (' + @InsertCols_{table_var}_sel + ') SELECT ' + @InsertVals_{table_var}_sel + ' WHERE NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[{table_name}] WHERE [{id_col}] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue)';
                        EXEC sp_executesql @InsertQry_{table_var}_sel, N'@FieldValue NVARCHAR(MAX), @ProjectID NVARCHAR(20), @ServiceDeliveryCode NVARCHAR(50), @ServiceDeliveryDate DATETIME', @FieldValue, @ProjectID, @ServiceDeliveryCode, @ServiceDeliveryDate;'''

# الگوی INSERT با SELECT
insert_select_pattern = r'INSERT INTO \[MagicData\]\.\[dbo\]\.\[(\w+)\] \(\[([ID|Id|id]+)\], CodeProject\)\s+SELECT @FieldValue, @ProjectID\s+WHERE NOT EXISTS \(SELECT 1 FROM \[MagicData\]\.\[dbo\]\.\[(\w+)\] WHERE \[([ID|Id|id]+)\] = @FieldValue OR \[Id\] = @FieldValue OR \[id\] = @FieldValue\);'
content = re.sub(insert_select_pattern, replace_insert_select, content, flags=re.DOTALL)

# ذخیره فایل
with open('CREATE_ALL_TRIGGERS_UPDATED.sql', 'w', encoding='utf-8') as f:
    f.write(content)

print("✅ فایل به‌روزرسانی شده در CREATE_ALL_TRIGGERS_UPDATED.sql ذخیره شد.")
print("\n⚠️  توجه: لطفاً فایل را بررسی کنید و تغییرات باقی‌مانده را به صورت دستی اعمال کنید.")


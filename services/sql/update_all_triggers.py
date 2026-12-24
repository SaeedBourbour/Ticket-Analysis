#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
اسکریپت برای به‌روزرسانی خودکار تمام Triggerها و افزودن ServiceDeliveryCode و ServiceDeliveryDate
"""

import re

# خواندن فایل
with open('CREATE_ALL_TRIGGERS.sql', 'r', encoding='utf-8') as f:
    content = f.read()

# لیست نام جدول‌های مقصد برای هر Trigger
table_mappings = {
    'Irm_Physical': 'Irm_Physical',
    'Irm_VM': 'Irm_VM',
    'Rack_DataSet': 'Rack_DataSet',
    'RackUnit': 'RackUnit',
    'VDI': 'VDI',
    'NR': 'NR',
    'Network': 'Network',
    'DCIM': 'DCIM',
    'SDM': 'SDM',
    'IPBB_iPAM': 'IPBB_iPAM',
    'ServiceDescription': 'ServiceDescription'
}

# الگوی 1: افزودن متغیرها به DECLARE section
declare_pattern = r'(DECLARE @ProjectID NVARCHAR\(20\);\s+DECLARE @FieldValue NVARCHAR\(MAX\);\s+DECLARE @ServiceType NVARCHAR\(100\);\s+DECLARE @Exists BIT = 0;)'
declare_replacement = r'''\1
        DECLARE @ServiceDeliveryCode NVARCHAR(50);
        DECLARE @ServiceDeliveryDate DATETIME;'''

content = re.sub(declare_pattern, declare_replacement, content)

# الگوی 2: افزودن SELECT برای ServiceDeliveryCode و ServiceDeliveryDate
select_pattern = r'(SELECT @ServiceType = st\.type_name\s+FROM \[WF\]\.\[dbo\]\.\[service_catalog\] sc\s+INNER JOIN \[WF\]\.\[dbo\]\.\[service_types\] st ON sc\.service_type_id = st\.type_id\s+WHERE sc\.service_code_id = @ProjectID;)'
select_replacement = r'''\1
            
            -- دریافت ServiceDeliveryCode و تاریخ Service Delivery از code_proj
            SELECT 
                @ServiceDeliveryCode = service_delivery_code,
                @ServiceDeliveryDate = created_at
            FROM [WF].[dbo].[code_proj]
            WHERE final_code = @ProjectID;'''

content = re.sub(select_pattern, select_replacement, content)

# الگوی 3: به‌روزرسانی UPDATE statements ساده
# این الگو پیچیده است و باید برای هر جدول جداگانه اعمال شود
# برای سادگی، یک الگوی کلی ایجاد می‌کنیم

# الگوی UPDATE ساده: UPDATE [MagicData].[dbo].[TableName] SET CodeProject = @ProjectID WHERE ...
def replace_simple_update(match):
    table_name = match.group(1)
    where_clause = match.group(2)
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

# الگوی UPDATE: UPDATE [MagicData].[dbo].[TableName] SET CodeProject = @ProjectID WHERE ...
update_pattern = r'UPDATE \[MagicData\]\.\[dbo\]\.\[(\w+)\]\s+SET CodeProject = @ProjectID\s+(WHERE .+?);'
content = re.sub(update_pattern, replace_simple_update, content, flags=re.DOTALL)

# الگوی 4: به‌روزرسانی INSERT statements
# این الگو هم پیچیده است و باید برای هر جدول جداگانه اعمال شود

print("⚠️  توجه: این اسکریپت فقط بخشی از تغییرات را اعمال می‌کند.")
print("برای تکمیل، باید تمام INSERT statement‌ها را به صورت دستی به‌روزرسانی کنید.")

# ذخیره فایل
with open('CREATE_ALL_TRIGGERS_UPDATED.sql', 'w', encoding='utf-8') as f:
    f.write(content)

print("\nفایل به‌روزرسانی شده در CREATE_ALL_TRIGGERS_UPDATED.sql ذخیره شد.")
print("\nتغییرات اعمال شده:")
print("1. ✅ متغیرهای @ServiceDeliveryCode و @ServiceDeliveryDate اضافه شدند")
print("2. ✅ SELECT برای خواندن این مقادیر از code_proj اضافه شد")
print("3. ⚠️  UPDATE statement‌ها نیاز به بررسی دستی دارند")
print("4. ⚠️  INSERT statement‌ها نیاز به بررسی دستی دارند")


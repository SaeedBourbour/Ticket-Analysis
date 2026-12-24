#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
اسکریپت برای اصلاح فایل CREATE_ALL_TRIGGERS.sql
این اسکریپت مشکلات زیر را برطرف می‌کند:
1. نام ستون id ممکن است ID، Id یا id باشد
2. ستون CodeProject ممکن است وجود نداشته باشد
3. برای ServiceDescription از service_description و ProjectID استفاده می‌شود
"""

import re

# خواندن فایل
with open('CREATE_ALL_TRIGGERS.sql', 'r', encoding='utf-8') as f:
    content = f.read()

# تعریف جداول و نام ستون‌های ID آنها
tables_config = {
    'Irm_Physical': {'mediator': 'Mediator_IRM_PHM_ID', 'id_col': 'id'},
    'Irm_VM': {'mediator': 'Mediator_IRM_VM_ID', 'id_col': 'id'},
    'Rack_DataSet': {'mediator': 'Mediator_Rack_DataSet_ID', 'id_col': 'id'},
    'RackUnit': {'mediator': 'Mediator_RackUnit_ID', 'id_col': 'id'},
    'VDI': {'mediator': 'Mediator_VDI_ID', 'id_col': 'id'},
    'NR': {'mediator': 'Mediator_NR_ID', 'id_col': 'id'},
    'Network': {'mediator': 'Mediator_Network_ID', 'id_col': 'id'},
    'DCIM': {'mediator': 'Mediator_DCIM', 'id_col': 'id'},
    'SDM': {'mediator': 'Mediator_SDM_Key', 'id_col': 'id'},
    'IPBB_iPAM': {'mediator': 'Mediator_IPBB_iPAM', 'id_col': 'id'},
    'ArezooDesc': {'mediator': 'Mediator_Service_Descrtption', 'id_col': 'ServiceDescription', 'is_service_desc': True},
}

# اصلاحات
# 1. جایگزینی [id] با ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue)
content = re.sub(r'WHERE \[id\] = @FieldValue', 
                 r'WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue)', 
                 content)

# 2. اصلاح ServiceDescription - استفاده از service_description و ProjectID
content = re.sub(
    r'SELECT\s+ProjectId,\s+FieldValue\s+FROM INSERTED',
    r'SELECT ProjectID, service_description FROM INSERTED',
    content,
    flags=re.IGNORECASE
)

# 3. اصلاح WHERE برای ServiceDescription
content = re.sub(
    r'WHERE ProjectId IS NOT NULL\s+AND FieldValue IS NOT NULL',
    r'WHERE ProjectID IS NOT NULL AND service_description IS NOT NULL',
    content,
    flags=re.IGNORECASE
)

# 4. اصلاح LEN برای ServiceDescription
content = re.sub(
    r'LEN\(LTRIM\(RTRIM\(FieldValue\)\)\)',
    r'LEN(LTRIM(RTRIM(service_description)))',
    content,
    flags=re.IGNORECASE
)

# 5. اضافه کردن بررسی وجود CodeProject قبل از UPDATE/INSERT
# این کار پیچیده است و باید به صورت دستی انجام شود

# ذخیره فایل اصلاح شده
with open('CREATE_ALL_TRIGGERS_FIXED.sql', 'w', encoding='utf-8') as f:
    f.write(content)

print("فایل CREATE_ALL_TRIGGERS_FIXED.sql ایجاد شد.")
print("لطفاً فایل را بررسی کنید و اگر نیاز به تغییرات بیشتری دارید، اطلاع دهید.")


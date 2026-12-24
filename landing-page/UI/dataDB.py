import pandas as pd
from sqlalchemy import create_engine

# مسیر فایل اکسل یا CSV خودت را اینجا بده
file_path = 'data.xlsx' # یا فایل csv
# اگر فایل اکسل است:
df = pd.read_excel(file_path)
# اگر فایل csv است (برای جلوگیری از خطای انکودینگ):
# df = pd.read_csv(file_path, encoding='utf-8')

# اتصال به دیتابیس (نام کاربر، پسورد، پورت و نام دیتابیس خودت را جایگزین کن)
engine = create_engine('mysql+pymysql://root:your_password@localhost:3306/your_database_name')

# انتقال به جدول (اگر جدول وجود ندارد، خودش می‌سازد یا به جدول موجود اضافه می‌کند)
df.to_sql('sso_users', con=engine, if_exists='append', index=False)

print("Data imported successfully!")
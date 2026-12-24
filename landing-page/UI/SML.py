import os
import mysql.connector

def get_db_connection():
    return mysql.connector.connect(
        host="localhost",
        user="root",
        password=os.environ.get("MYSQL_PASSWORD", ""),
        database="sso_portal_db"
    )

try:
    conn = get_db_connection()
    if conn.is_connected():
        print("Connected to MySQL successfully!")
    conn.close()
except Exception as e:
    print(f"Connection failed: {e}")
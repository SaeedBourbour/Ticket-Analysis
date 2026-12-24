from flask import Flask, jsonify, request
from flask_cors import CORS
from flask import Flask, request, jsonify
from flask_cors import CORS
import os
import mysql.connector

app = Flask(__name__)
CORS(app, supports_credentials=True)    

def get_db_connection():
    return mysql.connector.connect(
        host="localhost",
        user="root",
        password=os.environ.get("MYSQL_PASSWORD", ""),
        database="sso_portal_db"
    )

# @app.route('/api/powerbi', methods=['GET'])
# def get_powerbi():
#     # کوئری گرفتن از دیتابیس برای گزارش‌ها
#     reports = [
#         {
#             "title": "Infrastructure Telemetry & Health",
#             "description": "Real-time performance metrics and server status.",
#             "link_url": "https://ics-reports.mci.ir/"
#         }
#     ]
#     return jsonify(reports)



# @app.route('/api/login', methods=['POST'])
# def login():
#     data = request.json
#     username = data.get('username')
#     password = data.get('password')
    
#     try:
#         conn = mysql.connector.connect(**get_db_connection)
#         cursor = conn.cursor(dictionary=True)
        
#         # بررسی یوزر و پسورد در جدول کاربران
#         cursor.execute("SELECT * FROM sso_users WHERE username = %s AND password = %s", (username, password))
#         user = cursor.fetchone()       
        
#         if user:
#             cursor.execute("SELECT service_code FROM user_services WHERE username = %s", (username,))
#             services = [row['service_code'] for row in cursor.fetchall()]
            
#             cursor.close()
#             conn.close()

#             # اگر کاربر پیدا شد، اطلاعاتش را برمی‌گردانیم
#             return jsonify({
#                 "status": "success",
#                 "message": "Login successful",
#                 "user": {
#                     "username": user['username'],
#                     "full_name": user['full_name'],
#                     "role": user['role'],
#                     "permissions": services
#                 }
#             }), 200
#         else:
#             cursor.close()
#             conn.close()
#             return jsonify({"status": "error", "message": "نام کاربری یا رمز عبور اشتباه است."}), 401

#     except Exception as e:
#         return jsonify({"status": "error", "message": str(e)}), 500



@app.route('/api/login', methods=['POST'])
def login():
    conn = None
    cursor = None

    try:
        data = request.get_json(silent=True)

        if not data:
            return jsonify({
                "status": "error",
                "message": "Invalid or missing JSON data"
            }), 400

        username = data.get('username')
        password = data.get('password')

        if not username or not password:
            return jsonify({
                "status": "error",
                "message": "Username and password are required"
            }), 400

        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT id, username, full_name, role
            FROM sso_users
            WHERE username = %s AND password = %s
            """,
            (username, password)
        )

        user = cursor.fetchone()

        if not user:
            return jsonify({
                "status": "error",
                "message": "Invalid username or password"
            }), 401

        return jsonify({
            "status": "success",
            "user": user
        }), 200

    except mysql.connector.Error as e:
        app.logger.exception("MySQL error during login")
        return jsonify({
            "status": "error",
            "message": "Database error"
        }), 500

    except Exception:
        app.logger.exception("Unexpected login error")
        return jsonify({
            "status": "error",
            "message": "Internal server error"
        }), 500

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None and conn.is_connected():
            conn.close()

    
@app.route('/api/dashboard', methods=['GET'])
def get_dashboard():
    username = request.args.get('user', 's.valizadeh')
    
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # گرفتن تیکت‌ها
    cursor.execute("SELECT * FROM user_tickets WHERE username = %s", (username,))
    tickets = cursor.fetchall()
    
    # گرفتن VMها
    cursor.execute("SELECT * FROM virtual_machines WHERE username = %s", (username,))
    vms = cursor.fetchall()
    
    # گرفتن سرورها
    cursor.execute("SELECT * FROM physical_servers WHERE username = %s", (username,))
    servers = cursor.fetchall()
    
    cursor.close()
    conn.close()
    
    return jsonify({
        "tickets": tickets,
        "virtual_machines": vms,
        "physical_servers": servers,
        "total_tasks": sum(1 for t in tickets if t['ticket_type'] == 'running'),
        "total_tickets": sum(1 for t in tickets if t['ticket_type'] == 'created'),
        "total_pending": sum(1 for t in tickets if t['ticket_type'] == 'pending')
    })


@app.route('/api/powerbi', methods=['GET'])
def get_powerbi():
    username = request.args.get('user', 's.valizadeh')
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM user_reports WHERE username = %s", (username,))
    reports = cursor.fetchall()
    cursor.close()
    conn.close()
    return jsonify(reports)

@app.route('/api/register', methods=['POST'])
def register():
    data = request.get_json()
    if data and data.get('username'):
        return jsonify({"status": "success", "message": "Registered successfully"})
    return jsonify({"status": "error", "message": "Registration failed"}), 400



if __name__ == '__main__':
    app.run(port=5000, debug=True)


    
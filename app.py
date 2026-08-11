from flask import Flask, render_template, request, jsonify
import sqlite3
import requests
import json
import re
from datetime import datetime

app = Flask(__name__)

# --- Database Setup ---
DB_FILE = 'otp_history.db'

def init_db():
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS success_otps (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone_number TEXT,
            range_name TEXT,
            service TEXT,
            otp_code TEXT,
            full_message TEXT,
            date_recorded TEXT,
            timestamp TEXT,
            UNIQUE(phone_number, otp_code)
        )
    ''')
    conn.commit()
    conn.close()

init_db()

APP_CONFIG = {
    "cookies": {},
    "service": "facebook",
    "range": ""
}

IVAS_BASE_URL = "http://ivasms.com"

def parse_cookies(cookie_input):
    if not cookie_input:
        return {}
    try:
        return json.loads(cookie_input)
    except:
        cookies = {}
        for item in str(cookie_input).split(';'):
            if '=' in item:
                k, v = item.strip().split('=', 1)
                cookies[k] = v
        return cookies

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/history')
def history():
    return render_template('history.html')

@app.route('/api/save-config', methods=['POST'])
def save_config():
    data = request.get_json(silent=True) or {}
    APP_CONFIG['cookies'] = parse_cookies(data.get('cookies', ''))
    APP_CONFIG['service'] = data.get('service', 'facebook').lower()
    APP_CONFIG['range'] = data.get('range', '')
    return jsonify({"status": "success", "message": "Configuration saved!"})

@app.route('/api/fetch-live', methods=['GET'])
def fetch_live_messages():
    if not APP_CONFIG['cookies']:
        return jsonify({"status": "error", "message": "Cookies not set"}), 400

    headers = {'User-Agent': 'Mozilla/5.0'}
    
    try:
        response = requests.get(
            f"{IVAS_BASE_URL}/api/sms", 
            cookies=APP_CONFIG['cookies'], 
            headers=headers,
            timeout=10
        )
        
        if response.status_code == 200:
            raw_data = response.json()
            sms_list = raw_data.get('otp_messages', raw_data.get('data', []))
            numbers_list = raw_data.get('numbers', raw_data.get('my_numbers', []))
            
            live_data = []
            today_str = datetime.now().strftime("%Y-%m-%d")
            time_now = datetime.now().strftime("%H:%M:%S")

            conn = sqlite3.connect(DB_FILE)
            cursor = conn.cursor()

            # ১. যদি কোনো নতুন মেসেজ থাকে
            for item in sms_list:
                phone = item.get('phone_number', '')
                msg = item.get('otp_message', '')
                msg_range = item.get('range', '')
                
                if APP_CONFIG['range'] and APP_CONFIG['range'] not in msg_range and APP_CONFIG['range'] not in phone:
                    continue

                otp_match = re.search(r'\b\d{4,8}\b', msg)
                extracted_otp = otp_match.group(0) if otp_match else "N/A"

                item_info = {
                    "phone_number": phone,
                    "range": msg_range or APP_CONFIG['range'] or "NEPAL",
                    "service": APP_CONFIG['service'],
                    "full_message": msg,
                    "otp": extracted_otp,
                    "timestamp": time_now
                }
                live_data.append(item_info)

                if extracted_otp != "N/A":
                    try:
                        cursor.execute('''
                            INSERT OR IGNORE INTO success_otps 
                            (phone_number, range_name, service, otp_code, full_message, date_recorded, timestamp)
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                        ''', (phone, msg_range, APP_CONFIG['service'], extracted_otp, msg, today_str, time_now))
                    except Exception:
                        pass

            # ২. যদি কোনো মেসেজ না থাকে, কিন্তু সক্রিয় নাম্বার থাকে তবে শুধু নাম্বারগুলো দেখাবে
            if not live_data and numbers_list:
                for num_item in numbers_list:
                    phone = num_item if isinstance(num_item, str) else num_item.get('number', num_item.get('phone', ''))
                    live_data.append({
                        "phone_number": phone,
                        "range": APP_CONFIG['range'] or "NEPAL",
                        "service": APP_CONFIG['service'],
                        "full_message": "Waiting for incoming SMS...",
                        "otp": "Pending",
                        "timestamp": time_now
                    })
            
            conn.commit()
            conn.close()

            return jsonify({"status": "success", "data": live_data})
        else:
            return jsonify({"status": "error", "message": "Failed to connect to IVAS"}), 400

    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/history/dates', methods=['GET'])
def get_history_dates():
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute('SELECT DISTINCT date_recorded FROM success_otps ORDER BY date_recorded DESC')
    dates = [row[0] for row in cursor.fetchall()]
    conn.close()
    return jsonify({"status": "success", "dates": dates})

@app.route('/api/history/get', methods=['GET'])
def get_history_by_date():
    target_date = request.args.get('date', datetime.now().strftime("%Y-%m-%d"))
    
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT phone_number, range_name, service, otp_code, full_message, timestamp 
        FROM success_otps WHERE date_recorded = ? ORDER BY id DESC
    ''', (target_date,))
    
    rows = cursor.fetchall()
    conn.close()

    history_list = []
    for r in rows:
        history_list.append({
            "phone_number": r[0],
            "range": r[1],
            "service": r[2],
            "otp": r[3],
            "full_message": r[4],
            "timestamp": r[5]
        })

    return jsonify({"status": "success", "data": history_list})

@app.route('/api/history/delete', methods=['DELETE'])
def delete_history_by_date():
    target_date = request.args.get('date')
    if not target_date:
        return jsonify({"status": "error", "message": "Date is required"}), 400

    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute('DELETE FROM success_otps WHERE date_recorded = ?', (target_date,))
    conn.commit()
    conn.close()

    return jsonify({"status": "success", "message": f"Data for {target_date} deleted successfully!"})

@app.route('/api/get-number', methods=['GET'])
def api_get_number():
    res = fetch_live_messages()
    res_data = res.get_json() if hasattr(res, 'get_json') else {}

    if res_data.get("status") == "success" and len(res_data.get("data", [])) > 0:
        return jsonify({
            "status": "success",
            "phone_number": res_data["data"][0]["phone_number"]
        })
    return jsonify({"status": "pending", "message": "No active numbers available"}), 444

@app.route('/api/get-otp', methods=['GET'])
def api_get_otp():
    phone = request.args.get('phone_number', '')
    if not phone:
        return jsonify({"status": "error", "message": "Phone number required"}), 400

    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute('SELECT otp_code, full_message FROM success_otps WHERE phone_number LIKE ? ORDER BY id DESC LIMIT 1', (f"%{phone}%",))
    row = cursor.fetchone()
    conn.close()

    if row:
        return jsonify({
            "status": "success",
            "phone_number": phone,
            "otp": row[0],
            "full_message": row[1]
        })
    return jsonify({"status": "pending", "message": "OTP not received yet"}), 200

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000)

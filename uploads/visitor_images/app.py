import os
import io
import cv2
import threading
import time
import uuid
from camera_service import (
    start_camera, stop_camera, get_camera_state,
    camera_state
)
from datetime import datetime
from fpdf import FPDF
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from flask import send_file
from datetime import datetime
from flask import Flask, request, jsonify
from flask_cors import CORS
from config.database import get_db_connection
from flask import send_from_directory
from datetime import datetime, timedelta
app = Flask(__name__)
CORS(app)  # allows our HTML pages to call this server without being blocked

# Simple test route to check server is alive
@app.route('/')
def home():
    return "Flask server is running!"

# Login API
@app.route('/api/login', methods=['POST'])
def login():
    data = request.get_json()
    email = data.get('email')
    password = data.get('password')

    if not email or not password:
        return jsonify({"success": False, "message": "Email and password are required"}), 400

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("SELECT * FROM users WHERE email = %s", (email,))
    user = cursor.fetchone()

    cursor.close()
    conn.close()

    if not user:
        return jsonify({"success": False, "message": "Invalid email or password"}), 401

    if user['password'] != password:
        return jsonify({"success": False, "message": "Invalid email or password"}), 401

    if user['status'] != 'Active':
        return jsonify({"success": False, "message": "Your account is inactive"}), 403

    return jsonify({
        "success": True,
        "message": "Login successful",
        "user": {
            "user_id": user['user_id'],
            "full_name": user['full_name'],
            "email": user['email'],
            "role": user['role']
        }
    })
    
# Dashboard API
@app.route('/api/dashboard', methods=['GET'])
def dashboard():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Total vehicles entered today
    cursor.execute("""
        SELECT COUNT(*) AS total FROM entry_exit_logs
        WHERE DATE(entry_time) = CURDATE()
    """)
    total_today = cursor.fetchone()['total']

    # Vehicles currently inside (no exit yet)
    cursor.execute("""
        SELECT COUNT(*) AS total FROM entry_exit_logs
        WHERE status = 'Inside'
    """)
    inside_now = cursor.fetchone()['total']

    # Vehicles exited today
    cursor.execute("""
        SELECT COUNT(*) AS total FROM entry_exit_logs
        WHERE DATE(exit_time) = CURDATE() AND status = 'Exited'
    """)
    exited_today = cursor.fetchone()['total']

    # Visitor vehicles today
    cursor.execute("""
        SELECT COUNT(*) AS total FROM visitors
        WHERE DATE(entry_time) = CURDATE()
    """)
    visitors_today = cursor.fetchone()['total']

    # Last 5 entry/exit records
    cursor.execute("""
        SELECT vehicle_number, owner_name, role, vehicle_type,
               entry_time, exit_time, status
        FROM entry_exit_logs
        ORDER BY entry_time DESC
        LIMIT 5
    """)
    last_records = cursor.fetchall()

    # Vehicles inside by type
    cursor.execute("""
        SELECT vehicle_type, COUNT(*) AS count
        FROM entry_exit_logs
        WHERE status = 'Inside'
        GROUP BY vehicle_type
    """)
    by_type = cursor.fetchall()

    cursor.close()
    conn.close()

    # convert datetime objects to strings so they can be sent as JSON
    for record in last_records:
        if record['entry_time']:
            record['entry_time'] = record['entry_time'].strftime('%I:%M %p')
        if record['exit_time']:
            record['exit_time'] = record['exit_time'].strftime('%I:%M %p')
        else:
            record['exit_time'] = '-'
    
    # ── Hourly activity for dashboard chart ──
    cursor.execute("""
    SELECT HOUR(entry_time) AS hour,
           COUNT(*) AS entries,
           SUM(CASE WHEN status='Exited' THEN 1 ELSE 0 END) AS exits
    FROM entry_exit_logs
    WHERE DATE(entry_time) = CURDATE()
    GROUP BY HOUR(entry_time)
    ORDER BY hour
    """)
    hourly_raw = cursor.fetchall()

    # Map to 7 time slots: 12AM,4AM,8AM,12PM,4PM,8PM,Now
    slots      = [0, 4, 8, 12, 16, 20, 23]
    h_entries  = []
    h_exits    = []
    for slot in slots:
     found = next((r for r in hourly_raw if r['hour'] == slot), None)
    h_entries.append(found['entries'] if found else 0)
    h_exits.append(int(found['exits'] or 0) if found else 0)        

    return jsonify({
        "success": True,
        "stats": {
            "total_today": total_today,
            "visitors_today": visitors_today,
            "inside_now": inside_now,
            "exited_today": exited_today
        },
        "last_records": last_records,
        "vehicles_by_type": by_type,
        "hourly_activity": {"entries": h_entries, "exits": h_exits}
    })
    
# Add Vehicle API
@app.route('/api/add-vehicle', methods=['POST'])
def add_vehicle():
    try:
        # get form data sent from HTML page
        vehicle_number  = request.form.get('vehicle_number', '').strip().upper()
        owner_name      = request.form.get('owner_name', '').strip()
        identity_number = request.form.get('identity_number', '').strip()
        role            = request.form.get('role', '').strip()
        mobile_no       = request.form.get('mobile_no', '').strip()
        email           = request.form.get('email', '').strip()
        department_id   = request.form.get('department_id', None)
        address         = request.form.get('address', '').strip()
        vehicle_type    = request.form.get('vehicle_type', '').strip()
        vehicle_brand   = request.form.get('vehicle_brand', '').strip()
        model           = request.form.get('model', '').strip()
        color           = request.form.get('color', '').strip()
        fuel_type       = request.form.get('fuel_type', '').strip()

        # validate required fields
        if not vehicle_number:
            return jsonify({"success": False, "message": "Vehicle number is required"}), 400
        if not owner_name:
            return jsonify({"success": False, "message": "Owner name is required"}), 400
        if not identity_number:
            return jsonify({"success": False, "message": "Identity number is required"}), 400
        if not role:
            return jsonify({"success": False, "message": "Role is required"}), 400
        if not mobile_no:
            return jsonify({"success": False, "message": "Mobile number is required"}), 400
        if not vehicle_type:
            return jsonify({"success": False, "message": "Vehicle type is required"}), 400

        # handle vehicle image upload
        vehicle_image_path = None
        if 'vehicle_image' in request.files:
            file = request.files['vehicle_image']
            if file and file.filename != '':
                # build folder: uploads/vehicle_profiles/
                upload_folder = os.path.join('..', 'uploads', 'vehicle_profiles')
                os.makedirs(upload_folder, exist_ok=True)

                # filename: MH12AB1234_20260629_113000.jpg
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                ext = os.path.splitext(file.filename)[1].lower()
                filename = f"{vehicle_number}_{timestamp}{ext}"
                filepath = os.path.join(upload_folder, filename)
                file.save(filepath)

                vehicle_image_path = f"uploads/vehicle_profiles/{filename}"

        # insert into database
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("""
            INSERT INTO vehicles
            (vehicle_number, owner_name, identity_number, role, mobile_no,
             email, department_id, address, vehicle_type, vehicle_brand,
             model, color, fuel_type, vehicle_image, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'Active')
        """, (
            vehicle_number, owner_name, identity_number, role, mobile_no,
            email or None,
            int(department_id) if department_id else None,
            address or None,
            vehicle_type,
            vehicle_brand or None,
            model or None,
            color or None,
            fuel_type or None,
            vehicle_image_path
        ))

        conn.commit()
        new_id = cursor.lastrowid
        cursor.close()
        conn.close()

        return jsonify({
            "success": True,
            "message": f"Vehicle {vehicle_number} added successfully!",
            "vehicle_id": new_id
        })

    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500
    
    
# Get all departments for dropdown
@app.route('/api/departments', methods=['GET'])
def get_departments():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT department_id, department_name FROM departments WHERE status = 'Active' ORDER BY department_name")
    departments = cursor.fetchall()
    cursor.close()
    conn.close()
    return jsonify({"success": True, "departments": departments})     

# Vehicles List API
@app.route('/api/vehicles', methods=['GET'])
def get_vehicles():
    try:
        search      = request.args.get('search', '').strip()
        role        = request.args.get('role', '').strip()
        dept_id     = request.args.get('department_id', '').strip()
        vtype       = request.args.get('vehicle_type', '').strip()
        status      = request.args.get('status', '').strip()
        page        = int(request.args.get('page', 1))
        per_page    = 7

        conn   = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        # build WHERE conditions dynamically
        conditions = []
        params     = []

        if search:
            conditions.append("(v.vehicle_number LIKE %s OR v.owner_name LIKE %s OR v.mobile_no LIKE %s)")
            params += [f'%{search}%', f'%{search}%', f'%{search}%']
        if role:
            conditions.append("v.role = %s")
            params.append(role)
        if dept_id:
            conditions.append("v.department_id = %s")
            params.append(dept_id)
        if vtype:
            conditions.append("v.vehicle_type = %s")
            params.append(vtype)
        if status:
            conditions.append("v.status = %s")
            params.append(status)

        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

        # total count
        cursor.execute(f"SELECT COUNT(*) AS total FROM vehicles v {where}", params)
        total = cursor.fetchone()['total']

        # stat counts
        cursor.execute("SELECT COUNT(*) AS c FROM vehicles WHERE role='Student'")
        student_count = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM vehicles WHERE role='Staff'")
        staff_count = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM vehicles WHERE status='Active'")
        active_count = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM vehicles WHERE status='Inactive'")
        inactive_count = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM vehicles")
        total_all = cursor.fetchone()['c']

        other_count = total_all - student_count - staff_count

        # paginated results
        offset = (page - 1) * per_page
        query = f"""
            SELECT v.*, d.department_name
            FROM vehicles v
            LEFT JOIN departments d ON v.department_id = d.department_id
            {where}
            ORDER BY v.created_at DESC
            LIMIT %s OFFSET %s
        """
        cursor.execute(query, params + [per_page, offset])
        vehicles = cursor.fetchall()

        cursor.close()
        conn.close()

        # convert datetime to string
        for veh in vehicles:
            if veh.get('created_at'):
                veh['created_at'] = veh['created_at'].strftime('%d %b %Y %I:%M %p')

        return jsonify({
            "success": True,
            "stats": {
                "total":    total_all,
                "student":  student_count,
                "staff":    staff_count,
                "other":    other_count,
                "active":   active_count,
                "inactive": inactive_count
            },
            "vehicles":   vehicles,
            "total":      total,
            "page":       page,
            "per_page":   per_page,
            "total_pages": -(-total // per_page)  # ceiling division
        })

    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500
    
# Delete Vehicle API
@app.route('/api/vehicles/<int:vehicle_id>', methods=['DELETE'])
def delete_vehicle(vehicle_id):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM vehicles WHERE vehicle_id = %s", (vehicle_id,))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True, "message": "Vehicle deleted successfully"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500  
         
@app.route('/uploads/<path:filename>')
def serve_upload(filename):
    upload_folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'uploads')
    return send_from_directory(upload_folder, filename)   

# Visitors List API
@app.route('/api/visitors', methods=['GET'])
def get_visitors():
    try:
        search   = request.args.get('search', '').strip()
        status   = request.args.get('status', '').strip()
        purpose  = request.args.get('purpose', '').strip()
        page     = int(request.args.get('page', 1))
        per_page = 7

        conn   = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        conditions = []
        params     = []

        if search:
            conditions.append("(visitor_name LIKE %s OR vehicle_number LIKE %s OR mobile_no LIKE %s OR person_to_meet LIKE %s)")
            params += [f'%{search}%', f'%{search}%', f'%{search}%', f'%{search}%']
        if status:
            conditions.append("status = %s")
            params.append(status)
        if purpose:
            conditions.append("purpose = %s")
            params.append(purpose)

        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

        # stat counts
        cursor.execute("SELECT COUNT(*) AS c FROM visitors")
        total_all = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM visitors WHERE status = 'Inside'")
        inside_count = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM visitors WHERE status = 'Exited'")
        exited_count = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM visitors WHERE DATE(entry_time) = CURDATE()")
        today_count = cursor.fetchone()['c']

        # total for pagination
        cursor.execute(f"SELECT COUNT(*) AS total FROM visitors {where}", params)
        total = cursor.fetchone()['total']

        # paginated results
        offset = (page - 1) * per_page
        cursor.execute(f"""
            SELECT v.*, d.department_name
            FROM visitors v
            LEFT JOIN departments d ON v.department_id = d.department_id
            {where}
            ORDER BY v.entry_time DESC
            LIMIT %s OFFSET %s
        """, params + [per_page, offset])
        visitors = cursor.fetchall()

        cursor.close()
        conn.close()

        # convert datetime to string
        for vis in visitors:
            if vis.get('entry_time'):
                vis['entry_time'] = vis['entry_time'].strftime('%d %b %Y %I:%M %p')
            if vis.get('exit_time'):
                vis['exit_time'] = vis['exit_time'].strftime('%d %b %Y %I:%M %p')
            else:
                vis['exit_time'] = '-'

        return jsonify({
            "success": True,
            "stats": {
                "total":   total_all,
                "inside":  inside_count,
                "exited":  exited_count,
                "today":   today_count
            },
            "visitors":    visitors,
            "total":       total,
            "page":        page,
            "per_page":    per_page,
            "total_pages": -(-total // per_page)
        })

    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


# Add Visitor API
@app.route('/api/visitors', methods=['POST'])
def add_visitor():
    try:
        data = request.get_json()
        visitor_name  = data.get('visitor_name', '').strip()
        mobile_no     = data.get('mobile_no', '').strip()
        vehicle_number= data.get('vehicle_number', '').strip().upper()
        vehicle_type  = data.get('vehicle_type', '').strip()
        purpose       = data.get('purpose', '').strip()
        person_to_meet= data.get('person_to_meet', '').strip()
        department_id = data.get('department_id') or None
        address       = data.get('address', '').strip()

        if not visitor_name:
            return jsonify({"success": False, "message": "Visitor name is required"}), 400
        if not mobile_no:
            return jsonify({"success": False, "message": "Mobile number is required"}), 400

        conn   = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO visitors
            (visitor_name, mobile_no, vehicle_number, vehicle_type,
             purpose, person_to_meet, department_id, address, entry_time, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW(), 'Inside')
        """, (visitor_name, mobile_no, vehicle_number, vehicle_type,
              purpose, person_to_meet,
              int(department_id) if department_id else None,
              address))
        conn.commit()
        new_id = cursor.lastrowid
        cursor.close()
        conn.close()

        return jsonify({"success": True, "message": f"Visitor {visitor_name} added successfully!", "visitor_id": new_id})

    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


# Mark visitor as exited
@app.route('/api/visitors/<int:visitor_id>/exit', methods=['PATCH'])
def visitor_exit(visitor_id):
    try:
        conn   = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE visitors SET exit_time = NOW(), status = 'Exited'
            WHERE visitor_id = %s
        """, (visitor_id,))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True, "message": "Visitor marked as exited"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

# Entry/Exit Records API - updated with department filter
@app.route('/api/entry-exit-records', methods=['GET'])
def get_entry_exit_records():
    try:
        search    = request.args.get('search', '').strip()
        status    = request.args.get('status', '').strip()
        role      = request.args.get('role', '').strip()
        vtype     = request.args.get('vehicle_type', '').strip()
        dept_id   = request.args.get('department_id', '').strip()
        date_from = request.args.get('date_from', '').strip()
        date_to   = request.args.get('date_to', '').strip()
        page      = int(request.args.get('page', 1))
        per_page  = 7

        conn   = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        conditions = []
        params     = []

        if search:
            conditions.append("(e.vehicle_number LIKE %s OR e.owner_name LIKE %s OR e.mobile_no LIKE %s)")
            params += [f'%{search}%', f'%{search}%', f'%{search}%']
        if status:
            conditions.append("e.status = %s")
            params.append(status)
        if role:
            conditions.append("e.role = %s")
            params.append(role)
        if vtype:
            conditions.append("e.vehicle_type = %s")
            params.append(vtype)
        if dept_id:
            conditions.append("e.department_id = %s")
            params.append(dept_id)
        if date_from:
            conditions.append("DATE(e.entry_time) >= %s")
            params.append(date_from)
        if date_to:
            conditions.append("DATE(e.entry_time) <= %s")
            params.append(date_to)

        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

        # stats (always unfiltered — show real totals)
        cursor.execute("SELECT COUNT(*) AS c FROM entry_exit_logs")
        total_all = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM entry_exit_logs WHERE DATE(entry_time) = CURDATE()")
        today_entries = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM entry_exit_logs WHERE status = 'Inside'")
        inside_now = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM entry_exit_logs WHERE status = 'Exited' AND DATE(exit_time) = CURDATE()")
        exited_today = cursor.fetchone()['c']

        # average duration of exited vehicles
        cursor.execute("""
            SELECT SEC_TO_TIME(AVG(TIME_TO_SEC(duration))) AS avg_dur
            FROM entry_exit_logs
            WHERE duration IS NOT NULL
        """)
        avg_row = cursor.fetchone()
        avg_duration = str(avg_row['avg_dur']) if avg_row and avg_row['avg_dur'] else '00:00:00'

        # total for pagination (with filters)
        cursor.execute(f"SELECT COUNT(*) AS total FROM entry_exit_logs e {where}", params)
        total = cursor.fetchone()['total']

        # paginated results
        offset = (page - 1) * per_page
        cursor.execute(f"""
            SELECT e.*, d.department_name
            FROM entry_exit_logs e
            LEFT JOIN departments d ON e.department_id = d.department_id
            {where}
            ORDER BY e.entry_time DESC
            LIMIT %s OFFSET %s
        """, params + [per_page, offset])
        records = cursor.fetchall()

        cursor.close()
        conn.close()

        # convert datetime to string
        for rec in records:
            if rec.get('entry_time'):
                rec['entry_time'] = rec['entry_time'].strftime('%d %b %Y %I:%M %p')
            if rec.get('exit_time'):
                rec['exit_time'] = rec['exit_time'].strftime('%d %b %Y %I:%M %p')
            else:
                rec['exit_time'] = '-'
            # convert duration timedelta to string
            if rec.get('duration') and not isinstance(rec['duration'], str):
                total_seconds = int(rec['duration'].total_seconds())
                hours   = total_seconds // 3600
                minutes = (total_seconds % 3600) // 60
                seconds = total_seconds % 60
                rec['duration'] = f"{hours:02}:{minutes:02}:{seconds:02}"

        return jsonify({
            "success": True,
            "stats": {
                "total_all":     total_all,
                "today_entries": today_entries,
                "inside_now":    inside_now,
                "exited_today":  exited_today,
                "avg_duration":  avg_duration
            },
            "records":     records,
            "total":       total,
            "page":        page,
            "per_page":    per_page,
            "total_pages": -(-total // per_page)
        })

    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

# Blacklisted Vehicles API
@app.route('/api/blacklisted', methods=['GET'])
def get_blacklisted():
    try:
        search    = request.args.get('search', '').strip()
        dept_id   = request.args.get('department_id', '').strip()
        vtype     = request.args.get('vehicle_type', '').strip()
        reason    = request.args.get('reason', '').strip()
        status    = request.args.get('status', '').strip()
        date_on   = request.args.get('blacklisted_on', '').strip()
        page      = int(request.args.get('page', 1))
        per_page  = 7

        conn   = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        conditions = []
        params     = []

        if search:
            conditions.append("(b.vehicle_number LIKE %s OR b.owner_name LIKE %s)")
            params += [f'%{search}%', f'%{search}%']
        if dept_id:
            conditions.append("b.department_id = %s")
            params.append(dept_id)
        if vtype:
            conditions.append("b.vehicle_type = %s")
            params.append(vtype)
        if reason:
            conditions.append("b.reason = %s")
            params.append(reason)
        if status:
            conditions.append("b.status = %s")
            params.append(status)
        if date_on:
            conditions.append("DATE(b.blacklisted_on) = %s")
            params.append(date_on)

        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

        # stats
        cursor.execute("SELECT COUNT(*) AS c FROM blacklisted_vehicles")
        total_all = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM blacklisted_vehicles WHERE MONTH(blacklisted_on) = MONTH(CURDATE()) AND YEAR(blacklisted_on) = YEAR(CURDATE())")
        added_month = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM blacklisted_vehicles WHERE status = 'Active'")
        active_count = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM blacklisted_vehicles WHERE status = 'Expired'")
        expired_count = cursor.fetchone()['c']

        # total for pagination
        cursor.execute(f"SELECT COUNT(*) AS total FROM blacklisted_vehicles b {where}", params)
        total = cursor.fetchone()['total']

        # paginated results
        offset = (page - 1) * per_page
        cursor.execute(f"""
            SELECT b.*, d.department_name
            FROM blacklisted_vehicles b
            LEFT JOIN departments d ON b.department_id = d.department_id
            {where}
            ORDER BY b.blacklisted_on DESC
            LIMIT %s OFFSET %s
        """, params + [per_page, offset])
        records = cursor.fetchall()

        cursor.close()
        conn.close()

        for rec in records:
            if rec.get('blacklisted_on'):
                rec['blacklisted_on'] = rec['blacklisted_on'].strftime('%d %b %Y %I:%M %p')
            if rec.get('created_at'):
                rec['created_at'] = rec['created_at'].strftime('%d %b %Y')

        return jsonify({
            "success": True,
            "stats": {
                "total_all":    total_all,
                "added_month":  added_month,
                "active":       active_count,
                "expired":      expired_count
            },
            "records":     records,
            "total":       total,
            "page":        page,
            "per_page":    per_page,
            "total_pages": -(-total // per_page)
        })

    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


# Add to Blacklist API
@app.route('/api/blacklisted', methods=['POST'])
def add_blacklisted():
    try:
        data = request.get_json()
        vehicle_number = data.get('vehicle_number','').strip().upper()
        owner_name     = data.get('owner_name','').strip()
        mobile_no      = data.get('mobile_no','').strip()
        vehicle_type   = data.get('vehicle_type','').strip()
        vehicle_brand  = data.get('vehicle_brand','').strip()
        department_id  = data.get('department_id') or None
        reason         = data.get('reason','').strip()
        description    = data.get('description','').strip()
        blacklisted_by = data.get('blacklisted_by','Admin').strip()

        if not vehicle_number:
            return jsonify({"success": False, "message": "Vehicle number is required"}), 400
        if not reason:
            return jsonify({"success": False, "message": "Reason is required"}), 400

        conn   = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO blacklisted_vehicles
            (vehicle_number, owner_name, mobile_no, vehicle_type, vehicle_brand,
             department_id, reason, description, blacklisted_by, blacklisted_on, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), 'Active')
        """, (vehicle_number, owner_name, mobile_no, vehicle_type, vehicle_brand,
              int(department_id) if department_id else None,
              reason, description, blacklisted_by))
        conn.commit()
        new_id = cursor.lastrowid
        cursor.close()
        conn.close()

        return jsonify({"success": True, "message": f"Vehicle {vehicle_number} blacklisted successfully!", "id": new_id})

    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


# Delete from Blacklist API
@app.route('/api/blacklisted/<int:bl_id>', methods=['DELETE'])
def delete_blacklisted(bl_id):
    try:
        conn   = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM blacklisted_vehicles WHERE blacklist_id = %s", (bl_id,))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True, "message": "Removed from blacklist"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

# Notifications API
@app.route('/api/notifications', methods=['GET'])
def get_notifications():
    try:
        ntype  = request.args.get('type', '').strip()
        priority = request.args.get('priority', '').strip()
        status = request.args.get('status', '').strip()
        search = request.args.get('search', '').strip()
        page   = int(request.args.get('page', 1))
        per_page = 7

        conn   = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        conditions = []
        params     = []

        if ntype:
            conditions.append("notification_type = %s")
            params.append(ntype)
        if priority:
            conditions.append("priority = %s")
            params.append(priority)
        if status:
            conditions.append("status = %s")
            params.append(status)
        if search:
            conditions.append("(title LIKE %s OR message LIKE %s)")
            params += [f'%{search}%', f'%{search}%']

        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

        # stats
        cursor.execute("SELECT COUNT(*) AS c FROM notifications")
        total_all = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM notifications WHERE status = 'Unread'")
        unread = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM notifications WHERE notification_type = 'Alert'")
        alerts = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM notifications WHERE notification_type = 'Info'")
        info = cursor.fetchone()['c']

        # total for pagination
        cursor.execute(f"SELECT COUNT(*) AS total FROM notifications {where}", params)
        total = cursor.fetchone()['total']

        # paginated results
        offset = (page - 1) * per_page
        cursor.execute(f"""
            SELECT * FROM notifications
            {where}
            ORDER BY created_at DESC
            LIMIT %s OFFSET %s
        """, params + [per_page, offset])
        notifications = cursor.fetchall()

        cursor.close()
        conn.close()

        for n in notifications:
            if n.get('created_at'):
                n['created_at'] = n['created_at'].strftime('%d %b %Y %I:%M %p')

        return jsonify({
            "success": True,
            "stats": {
                "total":  total_all,
                "unread": unread,
                "alerts": alerts,
                "info":   info
            },
            "notifications": notifications,
            "total":       total,
            "page":        page,
            "per_page":    per_page,
            "total_pages": -(-total // per_page)
        })

    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


# Mark notification as read
@app.route('/api/notifications/<int:notif_id>/read', methods=['PATCH'])
def mark_notification_read(notif_id):
    try:
        conn   = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("UPDATE notifications SET status = 'Read' WHERE notification_id = %s", (notif_id,))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True, "message": "Marked as read"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


# Mark all notifications as read
@app.route('/api/notifications/read-all', methods=['PATCH'])
def mark_all_read():
    try:
        conn   = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("UPDATE notifications SET status = 'Read' WHERE status = 'Unread'")
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True, "message": "All marked as read"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


# Delete notification
@app.route('/api/notifications/<int:notif_id>', methods=['DELETE'])
def delete_notification(notif_id):
    try:
        conn   = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM notifications WHERE notification_id = %s", (notif_id,))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True, "message": "Notification deleted"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

# Users List API
@app.route('/api/users', methods=['GET'])
def get_users():
    try:
        search   = request.args.get('search', '').strip()
        role     = request.args.get('role', '').strip()
        dept_id  = request.args.get('department_id', '').strip()
        status   = request.args.get('status', '').strip()
        page     = int(request.args.get('page', 1))
        per_page = 7

        conn   = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        conditions = []
        params     = []

        if search:
            conditions.append("(u.full_name LIKE %s OR u.email LIKE %s OR u.mobile LIKE %s)")
            params += [f'%{search}%', f'%{search}%', f'%{search}%']
        if role:
            conditions.append("u.role = %s")
            params.append(role)
        if dept_id:
            conditions.append("u.department_id = %s")
            params.append(dept_id)
        if status:
            conditions.append("u.status = %s")
            params.append(status)

        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

        # stats
        cursor.execute("SELECT COUNT(*) AS c FROM users")
        total_all = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM users WHERE MONTH(created_at)=MONTH(CURDATE()) AND YEAR(created_at)=YEAR(CURDATE())")
        added_month = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM users WHERE status='Active'")
        active_count = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM users WHERE status='Inactive'")
        inactive_count = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(DISTINCT role) AS c FROM users")
        roles_count = cursor.fetchone()['c']

        # total for pagination
        cursor.execute(f"SELECT COUNT(*) AS total FROM users u {where}", params)
        total = cursor.fetchone()['total']

        # paginated results
        offset = (page - 1) * per_page
        cursor.execute(f"""
            SELECT u.*, d.department_name
            FROM users u
            LEFT JOIN departments d ON u.department_id = d.department_id
            {where}
            ORDER BY u.created_at DESC
            LIMIT %s OFFSET %s
        """, params + [per_page, offset])
        users = cursor.fetchall()

        cursor.close()
        conn.close()

        for u in users:
            if u.get('created_at'):
                u['created_at'] = u['created_at'].strftime('%d %b %Y %I:%M %p')
            if u.get('last_login'):
                u['last_login'] = u['last_login'].strftime('%d %b %Y %I:%M %p')
            # never send password to frontend
            u.pop('password', None)

        return jsonify({
            "success": True,
            "stats": {
                "total":    total_all,
                "added":    added_month,
                "active":   active_count,
                "inactive": inactive_count,
                "roles":    roles_count
            },
            "users":       users,
            "total":       total,
            "page":        page,
            "per_page":    per_page,
            "total_pages": -(-total // per_page)
        })

    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


# Add User API - FIXED
@app.route('/api/users', methods=['POST'])
def add_user():
    try:
        data        = request.get_json()
        full_name   = data.get('full_name','').strip()
        email       = data.get('email','').strip()
        mobile      = data.get('mobile','').strip()
        role        = data.get('role','').strip()
        department_id = data.get('department_id') or None
        password    = data.get('password','').strip()

        if not full_name:
            return jsonify({"success": False, "message": "Full name is required"}), 400
        if not email:
            return jsonify({"success": False, "message": "Email is required"}), 400
        if not role:
            return jsonify({"success": False, "message": "Role is required"}), 400
        if not password:
            return jsonify({"success": False, "message": "Password is required"}), 400

        conn   = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT user_id FROM users WHERE email = %s", (email,))
        if cursor.fetchone():
            cursor.close()
            conn.close()
            return jsonify({"success": False, "message": "Email already exists"}), 400

        cursor.execute("""
            INSERT INTO users (full_name, email, mobile, role, department_id, password, status, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, 'Active', NOW())
        """, (full_name, email, mobile, role,
              int(department_id) if department_id else None,
              password))
        conn.commit()
        new_id = cursor.lastrowid
        cursor.close()
        conn.close()

        return jsonify({"success": True, "message": f"User {full_name} created successfully!", "user_id": new_id})

    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

# Upload User Profile Image
@app.route('/api/users/<int:user_id>/upload-image', methods=['POST'])
def upload_user_image(user_id):
    try:
        if 'profile_image' not in request.files:
            return jsonify({"success": False, "message": "No image provided"}), 400

        file = request.files['profile_image']
        if file.filename == '':
            return jsonify({"success": False, "message": "No file selected"}), 400

        upload_folder = os.path.join('..', 'uploads', 'user_profiles')
        os.makedirs(upload_folder, exist_ok=True)

        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        ext = os.path.splitext(file.filename)[1].lower()
        filename = f"user_{user_id}_{timestamp}{ext}"
        filepath = os.path.join(upload_folder, filename)
        file.save(filepath)

        image_path = f"uploads/user_profiles/{filename}"

        conn   = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("UPDATE users SET profile_image = %s WHERE user_id = %s", (image_path, user_id))
        conn.commit()
        cursor.close()
        conn.close()

        return jsonify({"success": True, "message": "Profile image updated!", "image_path": image_path})

    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500
    
# Delete User API
@app.route('/api/users/<int:user_id>', methods=['DELETE'])
def delete_user(user_id):
    try:
        conn   = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM users WHERE user_id = %s", (user_id,))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True, "message": "User deleted successfully"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

# Edit User API
@app.route('/api/users/<int:user_id>', methods=['PUT'])
def edit_user(user_id):
    try:
        data          = request.get_json()
        full_name     = data.get('full_name','').strip()
        email         = data.get('email','').strip()
        mobile        = data.get('mobile','').strip()
        role          = data.get('role','').strip()
        department_id = data.get('department_id') or None
        status        = data.get('status','Active').strip()
        password      = data.get('password','').strip()

        if not full_name:
            return jsonify({"success": False, "message": "Full name is required"}), 400
        if not email:
            return jsonify({"success": False, "message": "Email is required"}), 400

        conn   = get_db_connection()
        cursor = conn.cursor()

        if password:
            cursor.execute("""
                UPDATE users SET full_name=%s, email=%s, mobile=%s, role=%s,
                department_id=%s, status=%s, password=%s WHERE user_id=%s
            """, (full_name, email, mobile, role,
                  int(department_id) if department_id else None,
                  status, password, user_id))
        else:
            cursor.execute("""
                UPDATE users SET full_name=%s, email=%s, mobile=%s, role=%s,
                department_id=%s, status=%s WHERE user_id=%s
            """, (full_name, email, mobile, role,
                  int(department_id) if department_id else None,
                  status, user_id))

        conn.commit()
        cursor.close()
        conn.close()

        return jsonify({"success": True, "message": "User updated successfully!"})

    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

# ════════════════════════════════════════════
#  SETTINGS API — GET + POST
# ════════════════════════════════════════════
@app.route('/api/settings', methods=['GET'])
def get_settings():
    try:
        conn   = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM settings LIMIT 1")
        row = cursor.fetchone()
        cursor.close()
        conn.close()

        if not row:
            return jsonify({
                "success": True,
                "settings": {
                    "organization_name":    "Your Company",
                    "organization_address": "",
                    "contact_email":        "",
                    "contact_phone":        "",
                    "system_title":         "Vehicle Entry System",
                    "timezone":             "Asia/Kolkata",
                    "date_format":          "DD/MM/YYYY",
                    "time_format":          "12 Hour (AM/PM)",
                    "language":             "English",
                    "sms_notifications":    1,
                    "email_notifications":  1
                }
            })

        # Convert row to plain dict (handles datetime, tinyint etc.)
        settings = {}
        for key, val in row.items():
            if hasattr(val, 'strftime'):
                settings[key] = val.strftime('%Y-%m-%d %H:%M:%S')
            else:
                settings[key] = val

        return jsonify({"success": True, "settings": settings})

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"success": False, "message": str(e)}), 500


@app.route('/api/settings', methods=['POST'])
def save_settings():
    try:
        data = request.get_json()
        if not data:
            return jsonify({"success": False, "message": "No data received."}), 400

        # ── Map frontend keys → exact DB column names ──
        org_name  = data.get('company_name',   '').strip()   # → organization_name
        sys_title = data.get('system_title',   '').strip()   # → system_title
        timezone  = data.get('timezone',       'Asia/Kolkata').strip()
        address   = data.get('address',        '').strip()   # → organization_address
        phone     = data.get('contact_number', '').strip()   # → contact_phone
        email     = data.get('email_address',  '').strip()   # → contact_email
        date_fmt  = data.get('date_format',    'DD/MM/YYYY').strip()
        time_fmt  = data.get('time_format',    '12 Hour (AM/PM)').strip()
        language  = data.get('language',       'English').strip()
        sms_notif   = 1 if data.get('sms_notifications',   True) else 0
        email_notif = 1 if data.get('email_notifications', True) else 0

        if not org_name:
            return jsonify({"success": False, "message": "Company name is required."}), 400

        conn   = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        # Check if row exists
        cursor.execute("SELECT COUNT(*) AS cnt FROM settings")
        cnt = cursor.fetchone()['cnt']

        if cnt > 0:
            # UPDATE
            cursor.execute("""
                UPDATE settings SET
                    organization_name    = %s,
                    organization_address = %s,
                    contact_email        = %s,
                    contact_phone        = %s,
                    system_title         = %s,
                    timezone             = %s,
                    date_format          = %s,
                    time_format          = %s,
                    language             = %s,
                    sms_notifications    = %s,
                    email_notifications  = %s,
                    updated_at           = NOW()
            """, (org_name, address, email, phone,
                  sys_title, timezone, date_fmt, time_fmt, language,
                  sms_notif, email_notif))
        else:
            # INSERT first row
            cursor.execute("""
                INSERT INTO settings
                    (organization_name, organization_address, contact_email, contact_phone,
                     system_title, timezone, date_format, time_format, language,
                     sms_notifications, email_notifications, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
            """, (org_name, address, email, phone,
                  sys_title, timezone, date_fmt, time_fmt, language,
                  sms_notif, email_notif))

        conn.commit()
        cursor.close()
        conn.close()

        return jsonify({"success": True, "message": "Settings saved successfully!"})

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"success": False, "message": str(e)}), 500

# Topbar notifications (latest 5 unread)
@app.route('/api/notifications/topbar', methods=['GET'])
def get_topbar_notifications():
    try:
        conn   = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        # unread count
        cursor.execute("SELECT COUNT(*) AS c FROM notifications WHERE status='Unread'")
        unread_count = cursor.fetchone()['c']

        # latest 5 notifications
        cursor.execute("""
            SELECT notification_id, title, message, notification_type,
                   priority, status, created_at
            FROM notifications
            ORDER BY created_at DESC
            LIMIT 5
        """)
        notifs = cursor.fetchall()
        cursor.close()
        conn.close()

        for n in notifs:
            if n.get('created_at'):
                n['created_at'] = n['created_at'].strftime('%d %b %I:%M %p')

        return jsonify({
            "success":      True,
            "unread_count": unread_count,
            "notifications": notifs
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

# ════════════════════════════════════════════
#  HELPER: Get records based on report type
# ════════════════════════════════════════════
def get_export_records(report_type, date_from, date_to, dept_id, vehicle_type, record_type, owner_type, search=''):
    conn   = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # ── ENTRY / EXIT REPORT ──
    if report_type == 'Entry / Exit Report':
        conditions = []
        params     = []
        if date_from:
            conditions.append("DATE(e.entry_time) >= %s")
            params.append(date_from)
        if date_to:
            conditions.append("DATE(e.entry_time) <= %s")
            params.append(date_to)
        if dept_id:
            conditions.append("e.department_id = %s")
            params.append(dept_id)
        if vehicle_type and vehicle_type not in ['', 'All Types']:
            conditions.append("e.vehicle_type = %s")
            params.append(vehicle_type)
        if record_type == 'Entry Only':
            conditions.append("e.status = 'Inside'")
        elif record_type == 'Exit Only':
            conditions.append("e.status = 'Exited'")
        elif record_type == 'Currently Inside':
            conditions.append("e.status = 'Inside'")
        if owner_type and owner_type not in ['', 'All (Student / Staff)']:
            conditions.append("e.role = %s")
            params.append(owner_type)
        if search:
            conditions.append("(e.vehicle_number LIKE %s OR e.owner_name LIKE %s)")
            params.extend([f'%{search}%', f'%{search}%'])
        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        cursor.execute(f"""
            SELECT e.log_id, e.vehicle_number, e.owner_name, e.role,
                   e.vehicle_type, e.mobile_no, e.identity_number,
                   e.entry_time, e.exit_time, e.duration, e.status,
                   e.entry_image, e.exit_image,
                   d.department_name
            FROM entry_exit_logs e
            LEFT JOIN departments d ON e.department_id = d.department_id
            {where}
            ORDER BY e.entry_time DESC LIMIT 1000
        """, params)
        records = cursor.fetchall()
        for rec in records:
            if rec.get('entry_time'):
                rec['entry_time'] = rec['entry_time'].strftime('%d %b %Y %I:%M %p')
            if rec.get('exit_time'):
                rec['exit_time']  = rec['exit_time'].strftime('%d %b %Y %I:%M %p')
            else:
                rec['exit_time']  = '-'
            if rec.get('duration') and not isinstance(rec['duration'], str):
                ts = int(rec['duration'].total_seconds())
                rec['duration'] = f"{ts//3600:02}:{(ts%3600)//60:02}:{ts%60:02}"
            elif not rec.get('duration'):
                rec['duration'] = '-'

    # ── VEHICLE REPORT ──
    elif report_type == 'Vehicle Report':
        conditions = []
        params     = []
        if dept_id:
            conditions.append("v.department_id = %s")
            params.append(dept_id)
        if vehicle_type and vehicle_type not in ['', 'All Types']:
            conditions.append("v.vehicle_type = %s")
            params.append(vehicle_type)
        if owner_type and owner_type not in ['', 'All (Student / Staff)']:
            conditions.append("v.role = %s")
            params.append(owner_type)
        if search:
            conditions.append("(v.vehicle_number LIKE %s OR v.owner_name LIKE %s)")
            params.extend([f'%{search}%', f'%{search}%'])
        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        cursor.execute(f"""
            SELECT v.vehicle_id, v.vehicle_number, v.owner_name, v.role,
                   v.vehicle_type, v.vehicle_brand, v.model, v.color,
                   v.fuel_type, v.mobile_no, v.identity_number,
                   v.address, v.status, v.vehicle_image,
                   d.department_name
            FROM vehicles v
            LEFT JOIN departments d ON v.department_id = d.department_id
            {where}
            ORDER BY v.created_at DESC LIMIT 1000
        """, params)
        records = cursor.fetchall()

    # ── VISITOR REPORT ──
    elif report_type == 'Visitor Report':
        conditions = []
        params     = []
        if date_from:
            conditions.append("DATE(v.entry_time) >= %s")
            params.append(date_from)
        if date_to:
            conditions.append("DATE(v.entry_time) <= %s")
            params.append(date_to)
        if dept_id:
            conditions.append("v.department_id = %s")
            params.append(dept_id)
        if vehicle_type and vehicle_type not in ['', 'All Types']:
            conditions.append("v.vehicle_type = %s")
            params.append(vehicle_type)
        if search:
            conditions.append("(v.vehicle_number LIKE %s OR v.visitor_name LIKE %s)")
            params.extend([f'%{search}%', f'%{search}%'])
        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        cursor.execute(f"""
            SELECT v.visitor_id, v.visitor_name AS owner_name,
                   v.mobile_no, v.vehicle_number, v.vehicle_type,
                   v.purpose, v.person_to_meet, v.status,
                   v.entry_time, v.exit_time,
                   d.department_name
            FROM visitors v
            LEFT JOIN departments d ON v.department_id = d.department_id
            {where}
            ORDER BY v.entry_time DESC LIMIT 1000
        """, params)
        records = cursor.fetchall()
        for rec in records:
            if rec.get('entry_time'):
                rec['entry_time'] = rec['entry_time'].strftime('%d %b %Y %I:%M %p')
            if rec.get('exit_time'):
                rec['exit_time']  = rec['exit_time'].strftime('%d %b %Y %I:%M %p')
            else:
                rec['exit_time']  = '-'

    # ── BLACKLIST REPORT ──
    else:
        conditions = []
        params     = []
        if date_from:
            conditions.append("DATE(b.blacklisted_on) >= %s")
            params.append(date_from)
        if date_to:
            conditions.append("DATE(b.blacklisted_on) <= %s")
            params.append(date_to)
        if dept_id:
            conditions.append("b.department_id = %s")
            params.append(dept_id)
        if vehicle_type and vehicle_type not in ['', 'All Types']:
            conditions.append("b.vehicle_type = %s")
            params.append(vehicle_type)
        if search:
            conditions.append("(b.vehicle_number LIKE %s OR b.owner_name LIKE %s)")
            params.extend([f'%{search}%', f'%{search}%'])
        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        cursor.execute(f"""
            SELECT b.blacklist_id, b.vehicle_number, b.owner_name,
                   b.vehicle_type, b.vehicle_brand, b.mobile_no,
                   b.reason, b.description, b.blacklisted_by,
                   b.blacklisted_on, b.status,
                   d.department_name
            FROM blacklisted_vehicles b
            LEFT JOIN departments d ON b.department_id = d.department_id
            {where}
            ORDER BY b.blacklisted_on DESC LIMIT 1000
        """, params)
        records = cursor.fetchall()
        for rec in records:
            if rec.get('blacklisted_on'):
                rec['blacklisted_on'] = rec['blacklisted_on'].strftime('%d %b %Y %I:%M %p')

    cursor.close()
    conn.close()
    return records

# ════════════════════════════════════════════
#  HELPER: Load image as base64 for PDF
# ════════════════════════════════════════════
def load_image_for_pdf(image_path):
    """Returns full filesystem path if image exists, else None"""
    if not image_path:
        return None
    # image_path is like "uploads/entry_images/filename.jpg"
    base_dir = os.path.dirname(os.path.abspath(__file__))
    full_path = os.path.join(base_dir, '..', image_path)
    if os.path.exists(full_path):
        return full_path
    # try without going up one level
    full_path2 = os.path.join(base_dir, image_path)
    if os.path.exists(full_path2):
        return full_path2
    return None


# ════════════════════════════════════════════
#  PDF EXPORT — All 4 Report Types
# ════════════════════════════════════════════
@app.route('/api/export/pdf', methods=['GET'])
def export_pdf():
    try:
        report_type  = request.args.get('report_type', 'Entry / Exit Report')
        date_from    = request.args.get('date_from', '')
        date_to      = request.args.get('date_to', '')
        dept_id      = request.args.get('department_id', '')
        vehicle_type = request.args.get('vehicle_type', '')
        record_type  = request.args.get('record_type', '')
        owner_type   = request.args.get('owner_type', '')
        department   = request.args.get('department', 'All Departments')
        gate         = request.args.get('gate', 'All Gates')
        search       = request.args.get('search', '')

        records = get_export_records(report_type, date_from, date_to, dept_id, vehicle_type, record_type, owner_type, search)

        # ════════════════════
        # PDF CLASS
        # ════════════════════
        class PDF(FPDF):
            def __init__(self, orientation='L'):
                super().__init__(orientation=orientation, unit='mm', format='A4')
                self.rpt_type = report_type

            def header(self):
                self.set_fill_color(13, 27, 62)
                self.rect(0, 0, self.w, 34, 'F')
                self.set_y(7)
                self.set_font('Helvetica', 'B', 17)
                self.set_text_color(255, 255, 255)
                self.cell(0, 9, 'Vehicle Entry & Exit Management System', align='C', ln=True)
                self.set_font('Helvetica', 'B', 11)
                self.set_text_color(150, 200, 255)
                self.cell(0, 7, self.rpt_type, align='C', ln=True)
                self.set_text_color(0, 0, 0)
                self.ln(5)

            def footer(self):
                self.set_y(-12)
                self.set_font('Helvetica', 'I', 8)
                self.set_text_color(130, 130, 130)
                self.cell(0, 8,
                    f'Page {self.page_no()}  |  Generated: {datetime.now().strftime("%d %b %Y %I:%M %p")}  |  Vehicle Entry System',
                    align='C')

            def report_info_box(self, info_items, page_w):
                y0 = self.get_y()
                box_h = 22
                self.set_fill_color(240, 246, 255)
                self.set_draw_color(191, 219, 254)
                self.set_line_width(0.3)
                self.rect(8, y0, page_w, box_h, 'DF')
                self.set_xy(13, y0 + 3)
                self.set_font('Helvetica', 'B', 8.5)
                self.set_text_color(37, 99, 235)
                self.cell(0, 5, 'REPORT FILTER DETAILS', ln=True)
                col_w = page_w / 4
                y_info = self.get_y() + 1
                for idx, (label, value) in enumerate(info_items):
                    col = idx % 4
                    row = idx // 4
                    x   = 13 + col * col_w
                    y   = y_info + row * 5.5
                    self.set_xy(x, y)
                    self.set_font('Helvetica', 'B', 7.5)
                    self.set_text_color(107, 114, 128)
                    self.cell(col_w * 0.42, 5, label + ':', ln=False)
                    self.set_font('Helvetica', '', 7.5)
                    self.set_text_color(17, 24, 39)
                    max_v = max(5, int(col_w * 0.52 / 1.7))
                    v_str = str(value)[:max_v] + '..' if len(str(value)) > max_v else str(value)
                    self.cell(col_w * 0.55, 5, v_str, ln=False)
                self.set_y(y0 + box_h + 3)

            def table_header(self, headers, widths):
                self.set_fill_color(37, 99, 235)
                self.set_text_color(255, 255, 255)
                self.set_font('Helvetica', 'B', 8)
                self.set_draw_color(255, 255, 255)
                self.set_line_width(0.2)
                for h, w in zip(headers, widths):
                    self.cell(w, 9, h, border=1, align='C', fill=True)
                self.ln()

            def summary_box(self, text, page_w):
                self.ln(4)
                if self.get_y() > self.h - 30:
                    self.add_page()
                self.set_fill_color(239, 246, 255)
                self.set_draw_color(191, 219, 254)
                self.set_line_width(0.3)
                self.rect(8, self.get_y(), page_w, 14, 'DF')
                self.set_xy(13, self.get_y() + 3)
                self.set_font('Helvetica', 'B', 8.5)
                self.set_text_color(37, 99, 235)
                self.cell(35, 5, 'SUMMARY', ln=False)
                self.set_font('Helvetica', '', 8.5)
                self.set_text_color(55, 65, 81)
                self.cell(0, 5, text, ln=True)

        # ══════════════════════════════════════════════════
        # ENTRY / EXIT REPORT  (with ANPR images per record)
        # ══════════════════════════════════════════════════
        if report_type == 'Entry / Exit Report':
            # Check if any record has images
            has_images = any(rec.get('entry_image') or rec.get('exit_image') for rec in records)

            if has_images:
                # Portrait — one record per "card" with images
                pdf = PDF(orientation='P')
                pdf.set_auto_page_break(auto=True, margin=15)
                pdf.add_page()
                pdf.set_margins(8, 8, 8)
                page_w = pdf.w - 16

                info_items = [
                    ('Report Type', report_type),
                    ('From Date',   date_from or 'All Dates'),
                    ('To Date',     date_to   or 'All Dates'),
                    ('Department',  department),
                    ('Vehicle Type', vehicle_type or 'All Types'),
                    ('Record Type', record_type or 'All'),
                    ('Total Records', str(len(records))),
                    ('Generated',  datetime.now().strftime('%d %b %Y %I:%M %p')),
                ]
                pdf.report_info_box(info_items, page_w)
                pdf.ln(2)

                for idx, rec in enumerate(records):
                    # Estimate height needed
                    needed_h = 44  # base card height
                    if rec.get('entry_image') or rec.get('exit_image'):
                        needed_h = 68

                    if pdf.get_y() + needed_h > pdf.h - 18:
                        pdf.add_page()

                    card_y = pdf.get_y()
                    card_h = needed_h

                    # Card background
                    is_even = idx % 2 == 0
                    pdf.set_fill_color(248, 250, 252) if is_even else pdf.set_fill_color(255, 255, 255)
                    pdf.set_draw_color(220, 228, 240)
                    pdf.set_line_width(0.2)
                    pdf.rect(8, card_y, page_w, card_h, 'DF')

                    # Serial + Vehicle Number
                    pdf.set_xy(11, card_y + 3)
                    pdf.set_font('Helvetica', 'B', 9)
                    pdf.set_text_color(37, 99, 235)
                    status = rec.get('status', '-')
                    pdf.cell(0, 5, f"#{idx+1}  {rec.get('vehicle_number','-')}  |  {rec.get('owner_name','-')}  ({rec.get('role','-')})", ln=True)

                    # Row 1: department, type, mobile
                    pdf.set_xy(11, card_y + 10)
                    pdf.set_font('Helvetica', 'B', 7.5)
                    pdf.set_text_color(107, 114, 128)
                    pdf.cell(28, 4.5, 'Department:', ln=False)
                    pdf.set_font('Helvetica', '', 7.5)
                    pdf.set_text_color(55, 65, 81)
                    pdf.cell(50, 4.5, str(rec.get('department_name','-') or '-'), ln=False)
                    pdf.set_font('Helvetica', 'B', 7.5)
                    pdf.set_text_color(107, 114, 128)
                    pdf.cell(24, 4.5, 'Vehicle Type:', ln=False)
                    pdf.set_font('Helvetica', '', 7.5)
                    pdf.set_text_color(55, 65, 81)
                    pdf.cell(38, 4.5, str(rec.get('vehicle_type','-') or '-'), ln=False)
                    pdf.set_font('Helvetica', 'B', 7.5)
                    pdf.set_text_color(107, 114, 128)
                    pdf.cell(20, 4.5, 'Mobile:', ln=False)
                    pdf.set_font('Helvetica', '', 7.5)
                    pdf.set_text_color(55, 65, 81)
                    pdf.cell(0, 4.5, str(rec.get('mobile_no','-') or '-'), ln=True)

                    # Row 2: entry time, exit time, duration, status
                    pdf.set_xy(11, card_y + 16)
                    pdf.set_font('Helvetica', 'B', 7.5)
                    pdf.set_text_color(107, 114, 128)
                    pdf.cell(24, 4.5, 'Entry Time:', ln=False)
                    pdf.set_font('Helvetica', '', 7.5)
                    pdf.set_text_color(55, 65, 81)
                    pdf.cell(50, 4.5, str(rec.get('entry_time','-')), ln=False)
                    pdf.set_font('Helvetica', 'B', 7.5)
                    pdf.set_text_color(107, 114, 128)
                    pdf.cell(22, 4.5, 'Exit Time:', ln=False)
                    pdf.set_font('Helvetica', '', 7.5)
                    pdf.set_text_color(55, 65, 81)
                    pdf.cell(50, 4.5, str(rec.get('exit_time','-')), ln=False)
                    pdf.set_font('Helvetica', 'B', 7.5)
                    pdf.set_text_color(107, 114, 128)
                    pdf.cell(18, 4.5, 'Duration:', ln=False)
                    pdf.set_font('Helvetica', '', 7.5)
                    pdf.set_text_color(55, 65, 81)
                    pdf.cell(0, 4.5, str(rec.get('duration','-')), ln=True)

                    # Row 3: Status
                    pdf.set_xy(11, card_y + 22)
                    pdf.set_font('Helvetica', 'B', 7.5)
                    pdf.set_text_color(107, 114, 128)
                    pdf.cell(18, 4.5, 'Status:', ln=False)
                    if status == 'Inside':
                        pdf.set_text_color(22, 163, 74)
                    elif status == 'Exited':
                        pdf.set_text_color(107, 114, 128)
                    else:
                        pdf.set_text_color(55, 65, 81)
                    pdf.set_font('Helvetica', 'B', 7.5)
                    pdf.cell(0, 4.5, status, ln=True)

                    # Images section
                    img_y     = card_y + 28
                    img_w     = 80
                    img_h     = 36
                    entry_img = load_image_for_pdf(rec.get('entry_image'))
                    exit_img  = load_image_for_pdf(rec.get('exit_image'))

                    # Entry Image label
                    pdf.set_xy(11, img_y)
                    pdf.set_font('Helvetica', 'B', 7.5)
                    pdf.set_text_color(37, 99, 235)
                    pdf.cell(img_w, 5, 'ENTRY IMAGE (ANPR)', align='C', ln=False)
                    # Exit Image label
                    pdf.set_xy(11 + img_w + 4, img_y)
                    pdf.set_text_color(107, 114, 128)
                    pdf.cell(img_w, 5, 'EXIT IMAGE (ANPR)', align='C', ln=True)

                    # Entry image box
                    box_y = img_y + 5
                    pdf.set_draw_color(191, 219, 254)
                    pdf.set_line_width(0.3)
                    pdf.rect(11, box_y, img_w, img_h)
                    if entry_img:
                        try:
                            pdf.image(entry_img, 11, box_y, img_w, img_h)
                            # Timestamp overlay bottom
                            pdf.set_xy(11, box_y + img_h - 6)
                            pdf.set_font('Helvetica', 'B', 6.5)
                            pdf.set_text_color(255, 255, 255)
                            # Draw small dark rect for label
                            pdf.set_fill_color(0, 0, 0)
                            pdf.rect(11, box_y + img_h - 6, img_w, 6, 'F')
                            pdf.set_xy(13, box_y + img_h - 5.5)
                            pdf.cell(img_w - 4, 5, f"Entry: {str(rec.get('entry_time',''))[:16]}", ln=False)
                        except:
                            pdf.set_xy(11, box_y + img_h/2 - 3)
                            pdf.set_font('Helvetica', '', 8)
                            pdf.set_text_color(150, 150, 150)
                            pdf.cell(img_w, 5, 'Image not available', align='C', ln=False)
                    else:
                        pdf.set_xy(11, box_y + img_h/2 - 5)
                        pdf.set_font('Helvetica', '', 8)
                        pdf.set_text_color(180, 180, 180)
                        pdf.cell(img_w, 5, 'No Entry Image Captured', align='C', ln=False)
                        pdf.set_xy(11, box_y + img_h/2 + 1)
                        pdf.set_font('Helvetica', '', 7)
                        pdf.cell(img_w, 5, '(ANPR not triggered)', align='C', ln=False)

                    # Exit image box
                    ex_x = 11 + img_w + 4
                    pdf.set_draw_color(229, 231, 235)
                    pdf.rect(ex_x, box_y, img_w, img_h)
                    if status == 'Inside':
                        pdf.set_xy(ex_x, box_y + img_h/2 - 5)
                        pdf.set_font('Helvetica', '', 8)
                        pdf.set_text_color(34, 197, 94)
                        pdf.cell(img_w, 5, 'Vehicle Still Inside', align='C', ln=False)
                        pdf.set_xy(ex_x, box_y + img_h/2 + 1)
                        pdf.set_font('Helvetica', '', 7)
                        pdf.set_text_color(150, 150, 150)
                        pdf.cell(img_w, 5, '(No exit recorded)', align='C', ln=False)
                    elif exit_img:
                        try:
                            pdf.image(exit_img, ex_x, box_y, img_w, img_h)
                            pdf.set_fill_color(0, 0, 0)
                            pdf.rect(ex_x, box_y + img_h - 6, img_w, 6, 'F')
                            pdf.set_xy(ex_x + 2, box_y + img_h - 5.5)
                            pdf.set_font('Helvetica', 'B', 6.5)
                            pdf.set_text_color(255, 255, 255)
                            pdf.cell(img_w - 4, 5, f"Exit: {str(rec.get('exit_time',''))[:16]}", ln=False)
                        except:
                            pdf.set_xy(ex_x, box_y + img_h/2 - 3)
                            pdf.set_font('Helvetica', '', 8)
                            pdf.set_text_color(150, 150, 150)
                            pdf.cell(img_w, 5, 'Image not available', align='C', ln=False)
                    else:
                        pdf.set_xy(ex_x, box_y + img_h/2 - 3)
                        pdf.set_font('Helvetica', '', 8)
                        pdf.set_text_color(180, 180, 180)
                        pdf.cell(img_w, 5, 'No Exit Image Captured', align='C', ln=False)

                    pdf.set_y(card_y + card_h + 3)

            else:
                # No images — standard landscape table
                headers   = ['#', 'Vehicle No', 'Owner Name', 'Role', 'Department', 'Veh Type', 'Mobile', 'Identity No', 'Entry Time', 'Exit Time', 'Duration', 'Status']
                col_widths= [8,   26,           34,          16,     36,           18,         26,       20,           36,           36,         20,        16]
                col_aligns= ['C','C','L','C','L','C','C','C','L','L','C','C']

                pdf = PDF(orientation='L')
                pdf.set_auto_page_break(auto=True, margin=14)
                pdf.add_page()
                pdf.set_margins(8, 8, 8)
                page_w = pdf.w - 16

                info_items = [
                    ('Report Type', report_type), ('From Date', date_from or 'All'),
                    ('To Date', date_to or 'All'), ('Department', department),
                    ('Vehicle Type', vehicle_type or 'All Types'),
                    ('Record Type', record_type or 'All'),
                    ('Total Records', str(len(records))),
                    ('Generated', datetime.now().strftime('%d %b %Y %I:%M %p')),
                ]
                pdf.report_info_box(info_items, page_w)

                scale        = page_w / sum(col_widths)
                scaled_widths = [round(w * scale, 1) for w in col_widths]
                pdf.table_header(headers, scaled_widths)

                pdf.set_draw_color(229, 231, 235)
                pdf.set_line_width(0.15)
                for idx, rec in enumerate(records):
                    is_even = idx % 2 == 0
                    pdf.set_fill_color(249, 250, 251) if is_even else pdf.set_fill_color(255, 255, 255)
                    pdf.set_font('Helvetica', '', 7.5)
                    status = rec.get('status', '-')
                    row_vals = [
                        str(idx+1), rec.get('vehicle_number','-'), rec.get('owner_name','-'),
                        rec.get('role','-') or '-', rec.get('department_name','-') or '-',
                        rec.get('vehicle_type','-') or '-', rec.get('mobile_no','-') or '-',
                        rec.get('identity_number','-') or '-',
                        rec.get('entry_time','-'), rec.get('exit_time','-'),
                        rec.get('duration','-'), status
                    ]
                    for i, (val, w, al) in enumerate(zip(row_vals, scaled_widths, col_aligns)):
                        if i == 11:  # status
                            pdf.set_text_color(22,163,74) if val=='Inside' else pdf.set_text_color(107,114,128)
                        else:
                            pdf.set_text_color(55, 65, 81)
                        mc = max(3, int(w / 1.55))
                        dv = str(val)[:mc] + '..' if len(str(val)) > mc else str(val)
                        pdf.cell(w, 7, dv, border=1, align=al, fill=is_even)
                    pdf.ln()
                    if pdf.get_y() > pdf.h - 20:
                        pdf.add_page()
                        pdf.table_header(headers, scaled_widths)

            total  = len(records)
            inside = sum(1 for r in records if r.get('status') == 'Inside')
            exited = total - inside
            sum_txt = f'Total Records: {total}  |  Currently Inside: {inside}  |  Exited: {exited}  |  Vehicle Entry System'
            pdf.summary_box(sum_txt, page_w if 'page_w' in dir() else pdf.w - 16)

        # ══════════════════════════════════════════════════
        # VEHICLE REPORT
        # ══════════════════════════════════════════════════
        elif report_type == 'Vehicle Report':
            headers    = ['#', 'Vehicle No', 'Owner Name', 'Role', 'Department', 'Type', 'Brand', 'Model', 'Color', 'Fuel', 'Mobile', 'Identity No', 'Status']
            col_widths = [8,   24,           32,          16,     34,           16,    22,     20,     14,    14,    22,    18,          14]
            col_aligns = ['C','C','L','C','L','C','L','L','C','C','C','C','C']

            pdf = PDF(orientation='L')
            pdf.set_auto_page_break(auto=True, margin=14)
            pdf.add_page()
            pdf.set_margins(8, 8, 8)
            page_w = pdf.w - 16

            info_items = [
                ('Report Type', report_type), ('Department', department),
                ('Vehicle Type', vehicle_type or 'All Types'), ('Owner Type', owner_type or 'All'),
                ('Total Records', str(len(records))), ('Search', search or 'None'),
                ('Generated', datetime.now().strftime('%d %b %Y %I:%M %p')), ('System', 'Vehicle Entry System'),
            ]
            pdf.report_info_box(info_items, page_w)

            scale         = page_w / sum(col_widths)
            scaled_widths = [round(w * scale, 1) for w in col_widths]
            pdf.table_header(headers, scaled_widths)

            pdf.set_draw_color(229, 231, 235)
            pdf.set_line_width(0.15)
            for idx, rec in enumerate(records):
                is_even = idx % 2 == 0
                pdf.set_fill_color(249, 250, 251) if is_even else pdf.set_fill_color(255, 255, 255)
                pdf.set_font('Helvetica', '', 7.5)
                status = rec.get('status', 'Active') or 'Active'
                row_vals = [
                    str(idx+1), rec.get('vehicle_number','-'), rec.get('owner_name','-'),
                    rec.get('role','-') or '-', rec.get('department_name','-') or '-',
                    rec.get('vehicle_type','-') or '-', rec.get('vehicle_brand','-') or '-',
                    rec.get('model','-') or '-', rec.get('color','-') or '-',
                    rec.get('fuel_type','-') or '-', rec.get('mobile_no','-') or '-',
                    rec.get('identity_number','-') or '-', status
                ]
                for i, (val, w, al) in enumerate(zip(row_vals, scaled_widths, col_aligns)):
                    if i == 12:
                        pdf.set_text_color(22,163,74) if val=='Active' else pdf.set_text_color(239,68,68)
                    else:
                        pdf.set_text_color(55, 65, 81)
                    mc = max(3, int(w / 1.55))
                    dv = str(val)[:mc] + '..' if len(str(val)) > mc else str(val)
                    pdf.cell(w, 7, dv, border=1, align=al, fill=is_even)
                pdf.ln()
                if pdf.get_y() > pdf.h - 20:
                    pdf.add_page()
                    pdf.table_header(headers, scaled_widths)

            pdf.summary_box(f'Total Vehicles: {len(records)}  |  Vehicle Report  |  Vehicle Entry System', page_w)

        # ══════════════════════════════════════════════════
        # VISITOR REPORT
        # ══════════════════════════════════════════════════
        elif report_type == 'Visitor Report':
            headers    = ['#', 'Visitor Name', 'Mobile', 'Vehicle No', 'Veh Type', 'Purpose', 'Person to Meet', 'Department', 'Entry Time', 'Exit Time', 'Status']
            col_widths = [8,   34,             24,       24,          16,         32,        32,               30,           34,           34,          16]
            col_aligns = ['C','L','C','C','C','L','L','L','L','L','C']

            pdf = PDF(orientation='L')
            pdf.set_auto_page_break(auto=True, margin=14)
            pdf.add_page()
            pdf.set_margins(8, 8, 8)
            page_w = pdf.w - 16

            info_items = [
                ('Report Type', report_type), ('From Date', date_from or 'All'),
                ('To Date', date_to or 'All'), ('Department', department),
                ('Vehicle Type', vehicle_type or 'All Types'), ('Search', search or 'None'),
                ('Total Records', str(len(records))),
                ('Generated', datetime.now().strftime('%d %b %Y %I:%M %p')),
            ]
            pdf.report_info_box(info_items, page_w)

            scale         = page_w / sum(col_widths)
            scaled_widths = [round(w * scale, 1) for w in col_widths]
            pdf.table_header(headers, scaled_widths)

            pdf.set_draw_color(229, 231, 235)
            pdf.set_line_width(0.15)
            for idx, rec in enumerate(records):
                is_even = idx % 2 == 0
                pdf.set_fill_color(249, 250, 251) if is_even else pdf.set_fill_color(255, 255, 255)
                pdf.set_font('Helvetica', '', 7.5)
                status = rec.get('status', '-')
                row_vals = [
                    str(idx+1), rec.get('owner_name','-'), rec.get('mobile_no','-') or '-',
                    rec.get('vehicle_number','-') or '-', rec.get('vehicle_type','-') or '-',
                    rec.get('purpose','-') or '-', rec.get('person_to_meet','-') or '-',
                    rec.get('department_name','-') or '-',
                    rec.get('entry_time','-'), rec.get('exit_time','-'), status
                ]
                for i, (val, w, al) in enumerate(zip(row_vals, scaled_widths, col_aligns)):
                    if i == 10:
                        pdf.set_text_color(22,163,74) if val=='Inside' else pdf.set_text_color(107,114,128)
                    else:
                        pdf.set_text_color(55, 65, 81)
                    mc = max(3, int(w / 1.55))
                    dv = str(val)[:mc] + '..' if len(str(val)) > mc else str(val)
                    pdf.cell(w, 7, dv, border=1, align=al, fill=is_even)
                pdf.ln()
                if pdf.get_y() > pdf.h - 20:
                    pdf.add_page()
                    pdf.table_header(headers, scaled_widths)

            total  = len(records)
            inside = sum(1 for r in records if r.get('status') == 'Inside')
            pdf.summary_box(f'Total Visitors: {total}  |  Inside: {inside}  |  Exited: {total-inside}  |  Vehicle Entry System', page_w)

        # ══════════════════════════════════════════════════
        # BLACKLIST REPORT
        # ══════════════════════════════════════════════════
        else:
            headers    = ['#', 'Vehicle No', 'Owner Name', 'Veh Type', 'Brand', 'Department', 'Reason', 'Description', 'Blacklisted On', 'Blacklisted By', 'Status']
            col_widths = [8,   24,           32,          16,         20,      28,            40,       38,            32,               24,               16]
            col_aligns = ['C','C','L','C','L','L','L','L','L','C','C']

            pdf = PDF(orientation='L')
            pdf.set_auto_page_break(auto=True, margin=14)
            pdf.add_page()
            pdf.set_margins(8, 8, 8)
            page_w = pdf.w - 16

            info_items = [
                ('Report Type', report_type), ('From Date', date_from or 'All'),
                ('To Date', date_to or 'All'), ('Department', department),
                ('Vehicle Type', vehicle_type or 'All Types'), ('Search', search or 'None'),
                ('Total Records', str(len(records))),
                ('Generated', datetime.now().strftime('%d %b %Y %I:%M %p')),
            ]
            pdf.report_info_box(info_items, page_w)

            scale         = page_w / sum(col_widths)
            scaled_widths = [round(w * scale, 1) for w in col_widths]
            pdf.table_header(headers, scaled_widths)

            pdf.set_draw_color(229, 231, 235)
            pdf.set_line_width(0.15)
            for idx, rec in enumerate(records):
                is_even = idx % 2 == 0
                pdf.set_fill_color(249, 250, 251) if is_even else pdf.set_fill_color(255, 255, 255)
                pdf.set_font('Helvetica', '', 7.5)
                status = rec.get('status', '-')
                row_vals = [
                    str(idx+1), rec.get('vehicle_number','-'), rec.get('owner_name','-'),
                    rec.get('vehicle_type','-') or '-', rec.get('vehicle_brand','-') or '-',
                    rec.get('department_name','-') or '-', rec.get('reason','-') or '-',
                    rec.get('description','-') or '-',
                    rec.get('blacklisted_on','-'), rec.get('blacklisted_by','Admin'), status
                ]
                for i, (val, w, al) in enumerate(zip(row_vals, scaled_widths, col_aligns)):
                    if i == 10:
                        pdf.set_text_color(239,68,68) if val=='Active' else pdf.set_text_color(107,114,128)
                    else:
                        pdf.set_text_color(55, 65, 81)
                    mc = max(3, int(w / 1.55))
                    dv = str(val)[:mc] + '..' if len(str(val)) > mc else str(val)
                    pdf.cell(w, 7, dv, border=1, align=al, fill=is_even)
                pdf.ln()
                if pdf.get_y() > pdf.h - 20:
                    pdf.add_page()
                    pdf.table_header(headers, scaled_widths)

            active  = sum(1 for r in records if r.get('status') == 'Active')
            expired = len(records) - active
            pdf.summary_box(f'Total Blacklisted: {len(records)}  |  Active: {active}  |  Expired: {expired}  |  Vehicle Entry System', page_w)

        # Output PDF
        pdf_bytes  = pdf.output()
        pdf_buffer = io.BytesIO(bytes(pdf_bytes))
        pdf_buffer.seek(0)
        filename   = f"{report_type.replace(' ','_')}_{datetime.now().strftime('%d%m%Y_%H%M%S')}.pdf"
        return send_file(pdf_buffer, mimetype='application/pdf', as_attachment=True, download_name=filename)

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"success": False, "message": str(e)}), 500


# ════════════════════════════════════════════
#  EXCEL EXPORT — All 4 Report Types
# ════════════════════════════════════════════
@app.route('/api/export/excel', methods=['GET'])
def export_excel():
    try:
        report_type  = request.args.get('report_type', 'Entry / Exit Report')
        date_from    = request.args.get('date_from', '')
        date_to      = request.args.get('date_to', '')
        dept_id      = request.args.get('department_id', '')
        vehicle_type = request.args.get('vehicle_type', '')
        record_type  = request.args.get('record_type', '')
        owner_type   = request.args.get('owner_type', '')
        department   = request.args.get('department', 'All Departments')
        gate         = request.args.get('gate', 'All Gates')
        search       = request.args.get('search', '')

        records = get_export_records(report_type, date_from, date_to, dept_id, vehicle_type, record_type, owner_type, search)

        # ── Style helpers ──
        dark_blue   = "0D1B3E"
        mid_blue    = "2563EB"
        light_blue  = "EFF6FF"
        green_c     = "16A34A"
        red_c       = "DC2626"
        gray_c      = "6B7280"
        white       = "FFFFFF"
        row_alt     = "F8FAFC"

        thin = Border(
            left  =Side(style='thin', color='CBD5E1'),
            right =Side(style='thin', color='CBD5E1'),
            top   =Side(style='thin', color='CBD5E1'),
            bottom=Side(style='thin', color='CBD5E1')
        )
        hdr_border = Border(
            left  =Side(style='medium', color=white),
            right =Side(style='medium', color=white),
            top   =Side(style='medium', color=white),
            bottom=Side(style='medium', color=white)
        )

        wb = Workbook()
        ws = wb.active
        ws.title = report_type[:31]

        # ── Column definitions per report type ──
        if report_type == 'Entry / Exit Report':
            headers    = ['#','Vehicle Number','Owner Name','Role','Department','Vehicle Type','Mobile No.','Identity No.','Entry Time','Exit Time','Duration','Status']
            col_widths = [5,  16,             22,         12,    20,          13,            14,          14,           24,          24,         12,        12]
            def get_row(rec, i):
                return [i+1, rec.get('vehicle_number','-'), rec.get('owner_name','-'),
                        rec.get('role','-') or '-', rec.get('department_name','-') or '-',
                        rec.get('vehicle_type','-') or '-', rec.get('mobile_no','-') or '-',
                        rec.get('identity_number','-') or '-',
                        rec.get('entry_time','-'), rec.get('exit_time','-'),
                        rec.get('duration','-'), rec.get('status','-')]
            status_col = 12
            def status_color(val):
                return green_c if val == 'Inside' else gray_c

        elif report_type == 'Vehicle Report':
            headers    = ['#','Vehicle Number','Owner Name','Role','Department','Vehicle Type','Brand','Model','Color','Fuel Type','Mobile No.','Identity No.','Status']
            col_widths = [5,  16,             22,         12,    20,          13,            16,     15,     12,    12,         14,          14,            12]
            def get_row(rec, i):
                return [i+1, rec.get('vehicle_number','-'), rec.get('owner_name','-'),
                        rec.get('role','-') or '-', rec.get('department_name','-') or '-',
                        rec.get('vehicle_type','-') or '-', rec.get('vehicle_brand','-') or '-',
                        rec.get('model','-') or '-', rec.get('color','-') or '-',
                        rec.get('fuel_type','-') or '-', rec.get('mobile_no','-') or '-',
                        rec.get('identity_number','-') or '-', rec.get('status','Active') or 'Active']
            status_col = 13
            def status_color(val):
                return green_c if val == 'Active' else red_c

        elif report_type == 'Visitor Report':
            headers    = ['#','Visitor Name','Mobile No.','Vehicle Number','Vehicle Type','Purpose','Person to Meet','Department','Entry Time','Exit Time','Status']
            col_widths = [5,  22,           14,          16,             13,            22,       22,              20,          24,          24,         12]
            def get_row(rec, i):
                return [i+1, rec.get('owner_name','-'), rec.get('mobile_no','-') or '-',
                        rec.get('vehicle_number','-') or '-', rec.get('vehicle_type','-') or '-',
                        rec.get('purpose','-') or '-', rec.get('person_to_meet','-') or '-',
                        rec.get('department_name','-') or '-',
                        rec.get('entry_time','-'), rec.get('exit_time','-'), rec.get('status','-')]
            status_col = 11
            def status_color(val):
                return green_c if val == 'Inside' else gray_c

        else:  # Blacklist Report
            headers    = ['#','Vehicle Number','Owner Name','Vehicle Type','Brand/Model','Department','Reason','Description','Blacklisted On','Blacklisted By','Status']
            col_widths = [5,  16,             22,          13,            18,           20,          30,      32,           22,              18,              12]
            def get_row(rec, i):
                return [i+1, rec.get('vehicle_number','-'), rec.get('owner_name','-'),
                        rec.get('vehicle_type','-') or '-', rec.get('vehicle_brand','-') or '-',
                        rec.get('department_name','-') or '-', rec.get('reason','-') or '-',
                        rec.get('description','-') or '-',
                        rec.get('blacklisted_on','-'), rec.get('blacklisted_by','Admin'),
                        rec.get('status','-')]
            status_col = 11
            def status_color(val):
                return red_c if val == 'Active' else gray_c

        num_cols         = len(headers)
        last_col_letter  = ws.cell(row=1, column=num_cols).column_letter

        # ── Row 1: Title ──
        ws.merge_cells(f'A1:{last_col_letter}1')
        c = ws['A1']
        c.value     = 'VEHICLE ENTRY & EXIT MANAGEMENT SYSTEM'
        c.font      = Font(name='Calibri', bold=True, size=18, color=white)
        c.fill      = PatternFill('solid', fgColor=dark_blue)
        c.alignment = Alignment(horizontal='center', vertical='center')
        ws.row_dimensions[1].height = 36

        # ── Row 2: Report Type ──
        ws.merge_cells(f'A2:{last_col_letter}2')
        c = ws['A2']
        c.value     = report_type
        c.font      = Font(name='Calibri', bold=True, size=13, color='96C0FF')
        c.fill      = PatternFill('solid', fgColor=dark_blue)
        c.alignment = Alignment(horizontal='center', vertical='center')
        ws.row_dimensions[2].height = 22

        ws.row_dimensions[3].height = 5  # spacer

        # ── Rows 4-6: Filter info ──
        lf    = Font(name='Calibri', bold=True, size=10, color=mid_blue)
        vf    = Font(name='Calibri', size=10, color='111827')
        if_fl = PatternFill('solid', fgColor=light_blue)

        info_pairs = []
        if report_type == 'Entry / Exit Report':
            info_pairs = [
                [('Report Type', report_type), ('From Date', date_from or 'All Dates'), ('To Date', date_to or 'All Dates'), ('Department', department)],
                [('Vehicle Type', vehicle_type or 'All Types'), ('Record Type', record_type or 'All'), ('Owner Type', owner_type or 'All'), ('Gate', gate)],
                [('Search', search or 'None'), ('Total Records', str(len(records))), ('Generated', datetime.now().strftime('%d %b %Y %I:%M %p')), ('System', 'Vehicle Entry System')],
            ]
        elif report_type == 'Vehicle Report':
            info_pairs = [
                [('Report Type', report_type), ('Department', department), ('Vehicle Type', vehicle_type or 'All Types'), ('Owner Type', owner_type or 'All')],
                [('Search', search or 'None'), ('Total Records', str(len(records))), ('Generated', datetime.now().strftime('%d %b %Y %I:%M %p')), ('System', 'Vehicle Entry System')],
            ]
        elif report_type == 'Visitor Report':
            info_pairs = [
                [('Report Type', report_type), ('From Date', date_from or 'All Dates'), ('To Date', date_to or 'All Dates'), ('Department', department)],
                [('Vehicle Type', vehicle_type or 'All Types'), ('Search', search or 'None'), ('Total Records', str(len(records))), ('Generated', datetime.now().strftime('%d %b %Y %I:%M %p'))],
            ]
        else:
            info_pairs = [
                [('Report Type', report_type), ('From Date', date_from or 'All Dates'), ('To Date', date_to or 'All Dates'), ('Department', department)],
                [('Vehicle Type', vehicle_type or 'All Types'), ('Search', search or 'None'), ('Total Records', str(len(records))), ('Generated', datetime.now().strftime('%d %b %Y %I:%M %p'))],
            ]

        chunk = max(1, num_cols // 4)
        for r_idx, row_pairs in enumerate(info_pairs, start=4):
            ws.row_dimensions[r_idx].height = 18
            for p_idx, (label, value) in enumerate(row_pairs):
                lc = p_idx * chunk + 1
                vc = lc + 1
                if lc > num_cols: break
                lc_cell = ws.cell(row=r_idx, column=lc, value=label + ':')
                lc_cell.font = lf; lc_cell.fill = if_fl
                lc_cell.alignment = Alignment(horizontal='right', vertical='center')
                vc_cell = ws.cell(row=r_idx, column=vc, value=value)
                vc_cell.font = vf; vc_cell.fill = if_fl
                vc_cell.alignment = Alignment(horizontal='left', vertical='center')
                for fc in range(vc+1, lc + chunk):
                    if fc <= num_cols:
                        ws.cell(row=r_idx, column=fc).fill = if_fl

        spacer_row = 4 + len(info_pairs)
        ws.row_dimensions[spacer_row].height = 6

        # ── Table header ──
        header_row = spacer_row + 1
        ws.row_dimensions[header_row].height = 24
        for col_idx, (hdr, cw) in enumerate(zip(headers, col_widths), start=1):
            c = ws.cell(row=header_row, column=col_idx, value=hdr)
            c.font      = Font(name='Calibri', bold=True, size=10, color=white)
            c.fill      = PatternFill('solid', fgColor=mid_blue)
            c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            c.border    = hdr_border
            ws.column_dimensions[c.column_letter].width = cw

        # ── Data rows ──
        for row_idx, rec in enumerate(records, start=header_row + 1):
            ws.row_dimensions[row_idx].height = 16
            is_even = (row_idx - header_row) % 2 == 0
            bg      = row_alt if is_even else white
            row_data = get_row(rec, row_idx - header_row - 1)
            for col_idx, val in enumerate(row_data, start=1):
                c = ws.cell(row=row_idx, column=col_idx, value=val)
                c.fill   = PatternFill('solid', fgColor=bg)
                c.border = thin
                c.alignment = Alignment(horizontal='center' if col_idx == 1 else 'left', vertical='center')
                if col_idx == status_col:
                    color = status_color(str(val))
                    c.font = Font(name='Calibri', bold=True, size=9, color=color)
                else:
                    c.font = Font(name='Calibri', size=9, color='1F2937')

        # ── Summary row ──
        total   = len(records)
        sum_row = header_row + total + 2
        ws.merge_cells(f'A{sum_row}:{last_col_letter}{sum_row}')
        if report_type == 'Entry / Exit Report':
            inside  = sum(1 for r in records if r.get('status') == 'Inside')
            exited  = total - inside
            sum_txt = f'Total Records: {total}  |  Currently Inside: {inside}  |  Exited: {exited}  |  Generated: {datetime.now().strftime("%d %b %Y %I:%M %p")}'
        elif report_type == 'Vehicle Report':
            active  = sum(1 for r in records if (r.get('status') or 'Active') == 'Active')
            sum_txt = f'Total Vehicles: {total}  |  Active: {active}  |  Inactive: {total-active}  |  Generated: {datetime.now().strftime("%d %b %Y %I:%M %p")}'
        elif report_type == 'Visitor Report':
            inside  = sum(1 for r in records if r.get('status') == 'Inside')
            sum_txt = f'Total Visitors: {total}  |  Inside: {inside}  |  Exited: {total-inside}  |  Generated: {datetime.now().strftime("%d %b %Y %I:%M %p")}'
        else:
            active  = sum(1 for r in records if r.get('status') == 'Active')
            expired = total - active
            sum_txt = f'Total Blacklisted: {total}  |  Active: {active}  |  Expired: {expired}  |  Generated: {datetime.now().strftime("%d %b %Y %I:%M %p")}'

        sc = ws[f'A{sum_row}']
        sc.value     = sum_txt
        sc.font      = Font(name='Calibri', bold=True, size=10, color=mid_blue)
        sc.fill      = PatternFill('solid', fgColor=light_blue)
        sc.alignment = Alignment(horizontal='center', vertical='center')
        ws.row_dimensions[sum_row].height = 22

        # ── Freeze + Filter ──
        ws.freeze_panes = ws[f'A{header_row + 1}']
        ws.auto_filter.ref = f'A{header_row}:{last_col_letter}{header_row}'

        # Output
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        filename = f"{report_type.replace(' ','_')}_{datetime.now().strftime('%d%m%Y_%H%M%S')}.xlsx"
        return send_file(buf, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', as_attachment=True, download_name=filename)

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"success": False, "message": str(e)}), 500

# ════════════════════════════════════════════
#  ANALYTICS API
# ════════════════════════════════════════════
@app.route('/api/analytics', methods=['GET'])
def analytics():
    try:
        date_from   = request.args.get('date_from', '')
        date_to     = request.args.get('date_to', '')
        dept_id     = request.args.get('department_id', '')
        vtype       = request.args.get('vehicle_type', '')
        status_filt = request.args.get('status', '')

        conn   = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        # Build WHERE clause
        conditions = []
        params     = []
        if date_from:
            conditions.append("DATE(entry_time) >= %s"); params.append(date_from)
        if date_to:
            conditions.append("DATE(entry_time) <= %s"); params.append(date_to)
        if dept_id:
            conditions.append("department_id = %s"); params.append(dept_id)
        if vtype:
            conditions.append("vehicle_type = %s"); params.append(vtype)
        if status_filt:
            conditions.append("status = %s"); params.append(status_filt)
        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

        # Previous period (same duration, shifted back)
        prev_cond   = []
        prev_params = []
        if date_from and date_to:
            from_dt = datetime.strptime(date_from, '%Y-%m-%d')
            to_dt   = datetime.strptime(date_to,   '%Y-%m-%d')
            delta   = (to_dt - from_dt).days + 1
            prev_from = (from_dt - timedelta(days=delta)).strftime('%Y-%m-%d')
            prev_to   = (from_dt - timedelta(days=1)).strftime('%Y-%m-%d')
            prev_cond   = ["DATE(entry_time) >= %s", "DATE(entry_time) <= %s"]
            prev_params = [prev_from, prev_to]
        else:
            # Default: previous 7 days
            prev_cond   = ["DATE(entry_time) >= %s", "DATE(entry_time) <= %s"]
            prev_params = [(datetime.now() - timedelta(days=13)).strftime('%Y-%m-%d'),
                           (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d')]
        if dept_id:
            prev_cond.append("department_id = %s"); prev_params.append(dept_id)
        if vtype:
            prev_cond.append("vehicle_type = %s"); prev_params.append(vtype)
        prev_where = "WHERE " + " AND ".join(prev_cond) if prev_cond else ""

        # ── Current period stats ──
        cursor.execute(f"SELECT COUNT(*) AS total_entries FROM entry_exit_logs {where}", params)
        total_entries = cursor.fetchone()['total_entries']

        cursor.execute(f"SELECT COUNT(*) AS total_exits FROM entry_exit_logs {where} {'AND' if where else 'WHERE'} status = 'Exited'",
                       params)
        total_exits = cursor.fetchone()['total_exits']

        cursor.execute("SELECT COUNT(*) AS inside_now FROM entry_exit_logs WHERE status = 'Inside'")
        inside_now = cursor.fetchone()['inside_now']

        cursor.execute(f"""
            SELECT SEC_TO_TIME(AVG(TIME_TO_SEC(duration))) AS avg_dur
            FROM entry_exit_logs {where}
            {'AND' if where else 'WHERE'} duration IS NOT NULL AND status='Exited'
        """, params)
        avg_row  = cursor.fetchone()
        avg_dur  = str(avg_row['avg_dur'])[:8] if avg_row and avg_row['avg_dur'] else '00:00:00'
        total_mv = total_entries

        # ── Previous period stats ──
        cursor.execute(f"SELECT COUNT(*) AS total_entries FROM entry_exit_logs {prev_where}", prev_params)
        prev_entries = cursor.fetchone()['total_entries']

        cursor.execute(f"SELECT COUNT(*) AS total_exits FROM entry_exit_logs {prev_where} {'AND' if prev_where else 'WHERE'} status='Exited'", prev_params)
        prev_exits = cursor.fetchone()['total_exits']

        cursor.execute(f"SELECT COUNT(*) AS inside_now FROM entry_exit_logs {prev_where}", prev_params)
        prev_inside = cursor.fetchone()['inside_now']

        # ── Trend: entries & exits per day ──
        cursor.execute(f"""
            SELECT DATE(entry_time) AS date,
                   COUNT(*) AS entries,
                   SUM(CASE WHEN status='Exited' THEN 1 ELSE 0 END) AS exits
            FROM entry_exit_logs {where}
            GROUP BY DATE(entry_time)
            ORDER BY DATE(entry_time)
        """, params)
        trend_raw = cursor.fetchall()
        trend = []
        for t in trend_raw:
            trend.append({
                'date':    t['date'].strftime('%d %b') if t['date'] else '',
                'entries': t['entries'],
                'exits':   int(t['exits'] or 0)
            })

        # ── By vehicle type ──
        cursor.execute(f"""
            SELECT vehicle_type, COUNT(*) AS count
            FROM entry_exit_logs {where}
            GROUP BY vehicle_type ORDER BY count DESC
        """, params)
        by_type = cursor.fetchall()

        # ── By department ──
        cursor.execute(f"""
            SELECT d.department_name, COUNT(e.log_id) AS count
            FROM entry_exit_logs e
            LEFT JOIN departments d ON e.department_id = d.department_id
            {where}
            GROUP BY e.department_id, d.department_name
            ORDER BY count DESC LIMIT 8
        """, params)
        by_dept = cursor.fetchall()

        # ── Peak hours (entries per hour) ──
        cursor.execute(f"""
            SELECT HOUR(entry_time) AS hour, COUNT(*) AS count
            FROM entry_exit_logs {where}
            GROUP BY HOUR(entry_time) ORDER BY hour
        """, params)
        by_hour = cursor.fetchall()

        cursor.close()
        conn.close()

        return jsonify({
            "success": True,
            "stats": {
                "total_entries":   total_entries,
                "total_exits":     total_exits,
                "inside_now":      inside_now,
                "avg_duration":    avg_dur,
                "total_movements": total_mv,
                "prev_entries":    prev_entries,
                "prev_exits":      prev_exits,
                "prev_movements":  prev_entries,
            },
            "prev_stats": {
                "total_entries":   prev_entries,
                "total_exits":     prev_exits,
                "inside_now":      prev_inside,
                "avg_duration":    '--',
                "total_movements": prev_entries,
            },
            "trend":   trend,
            "by_type": [{"vehicle_type": r['vehicle_type'] or 'Unknown', "count": r['count']} for r in by_type],
            "by_dept": [{"department_name": r['department_name'] or 'Unknown', "count": r['count']} for r in by_dept],
            "by_hour": [{"hour": r['hour'], "count": r['count']} for r in by_hour],
        })

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"success": False, "message": str(e)}), 500

# ════════════════════════════════════════════════════════
#  CAMERA CONTROL ROUTES
# ════════════════════════════════════════════════════════

@app.route('/api/camera/start', methods=['POST'])
def camera_start():
    data  = request.get_json() or {}
    index = int(data.get('camera_index', 0))
    gate  = data.get('gate', 'Main Gate')
    ok    = start_camera(index, gate)
    return jsonify({
        'success': True,
        'message': 'Camera started' if ok else 'Camera already running',
        'camera_index': index,
        'gate': gate
    })

@app.route('/api/camera/stop', methods=['POST'])
def camera_stop():
    stop_camera()
    return jsonify({'success': True, 'message': 'Camera stopped'})

@app.route('/api/camera/status', methods=['GET'])
def camera_status():
    return jsonify({'success': True, **get_camera_state()})

@app.route('/api/camera/latest-event', methods=['GET'])
def camera_latest_event():
    """Frontend polls this to get the latest detection event."""
    with camera_state['lock']:
        event = camera_state.get('last_event')
    return jsonify({'success': True, 'event': event})


# ════════════════════════════════════════════════════════
#  LIVE VIDEO STREAM  (MJPEG)
#  Open this URL in <img> tag on frontend for live feed
# ════════════════════════════════════════════════════════
def generate_frames():
    """Generator that yields MJPEG frames for live stream."""
    import time as _time
    while True:
        with camera_state['lock']:
            frame = camera_state.get('annotated_frame')

        if frame is None:
            # Send placeholder black frame
            placeholder = 640 * 480 * 3 * b'\x00'
            import numpy as np
            blank = np.zeros((480, 640, 3), dtype=np.uint8)
            cv2.putText(blank, 'Camera not started', (100, 240),
                        cv2.FONT_HERSHEY_SIMPLEX, 1, (100, 100, 100), 2)
            _, buf = cv2.imencode('.jpg', blank)
            yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + buf.tobytes() + b'\r\n')
            _time.sleep(0.1)
            continue

        _, buf = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + buf.tobytes() + b'\r\n')
        _time.sleep(0.033)  # ~30fps


@app.route('/api/camera/live-feed')
def live_feed():
    """MJPEG live stream endpoint. Use in <img src='...'> tag."""
    from flask import Response
    return Response(
        generate_frames(),
        mimetype='multipart/x-mixed-replace; boundary=frame'
    )


# ════════════════════════════════════════════════════════
#  UPLOAD IMAGE MANUALLY (when camera not available)
#  POST /api/anpr/scan  — scan only, return plate
#  POST /api/anpr/entry — scan + log entry
#  POST /api/anpr/exit  — scan + log exit
# ════════════════════════════════════════════════════════
from anpr_engine import read_plate_from_frame, read_plate_from_image, add_timestamp_overlay
import numpy as np
from camera_service import process_vehicle_detection, save_image_with_timestamp

@app.route('/api/anpr/scan', methods=['POST'])
def anpr_scan():
    if 'image' not in request.files:
        return jsonify({'success': False, 'message': 'No image uploaded'}), 400
    file  = request.files['image']
    data  = np.frombuffer(file.read(), np.uint8)
    frame = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if frame is None:
        return jsonify({'success': False, 'message': 'Cannot decode image'}), 400
    result = read_plate_from_frame(frame)
    return jsonify(result)


@app.route('/api/anpr/entry', methods=['POST'])
def anpr_entry():
    if 'image' not in request.files:
        return jsonify({'success': False, 'message': 'No image uploaded'}), 400
    file  = request.files['image']
    gate  = request.form.get('gate', 'Main Gate')
    data  = np.frombuffer(file.read(), np.uint8)
    frame = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if frame is None:
        return jsonify({'success': False, 'message': 'Cannot decode image'}), 400
    result = read_plate_from_frame(frame)
    if not result['success']:
        return jsonify({'success': False, 'message': 'Plate not detected', 'anpr': result}), 200
    camera_state['gate'] = gate
    event = process_vehicle_detection(frame, result['plate_number'], result['confidence'])
    return jsonify({'success': True, 'event': event, 'anpr': result})


@app.route('/api/anpr/exit', methods=['POST'])
def anpr_exit():
    if 'image' not in request.files:
        return jsonify({'success': False, 'message': 'No image uploaded'}), 400
    file  = request.files['image']
    gate  = request.form.get('gate', 'Main Gate')
    data  = np.frombuffer(file.read(), np.uint8)
    frame = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if frame is None:
        return jsonify({'success': False, 'message': 'Cannot decode image'}), 400
    result = read_plate_from_frame(frame)
    if not result['success']:
        return jsonify({'success': False, 'message': 'Plate not detected', 'anpr': result}), 200
    camera_state['gate'] = gate
    event = process_vehicle_detection(frame, result['plate_number'], result['confidence'])
    return jsonify({'success': True, 'event': event, 'anpr': result})

@app.route('/api/anpr/manual-entry', methods=['POST'])
def anpr_manual_entry():
    data  = request.get_json() or {}
    plate = data.get('plate_number','').strip().upper()
    gate  = data.get('gate','Main Gate')
    if not plate:
        return jsonify({'success':False,'message':'Plate required'}),400
    camera_state['gate'] = gate
    import numpy as np
    blank = np.zeros((100,100,3), dtype=np.uint8)
    event = process_vehicle_detection(blank, plate, 1.0)
    return jsonify({'success': True, 'event': event})

@app.route('/api/anpr/manual-exit', methods=['POST'])
def anpr_manual_exit():
    data  = request.get_json() or {}
    plate = data.get('plate_number','').strip().upper()
    gate  = data.get('gate','Main Gate')
    if not plate:
        return jsonify({'success':False,'message':'Plate required'}),400
    camera_state['gate'] = gate
    import numpy as np
    blank = np.zeros((100,100,3), dtype=np.uint8)
    event = process_vehicle_detection(blank, plate, 1.0)
    return jsonify({'success': True, 'event': event})

@app.route('/api/anpr/status/<plate_number>', methods=['GET'])
def anpr_status(plate_number):
    plate = plate_number.upper().strip()
    conn   = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT status FROM entry_exit_logs WHERE vehicle_number=%s ORDER BY entry_time DESC LIMIT 1",(plate,))
    row = cursor.fetchone()
    cursor.close(); conn.close()
    return jsonify({'success':True,'plate_number':plate,'status': row['status'] if row else 'Unknown'})
                                             
if __name__ == '__main__':
    app.run(debug=True, port=5000)
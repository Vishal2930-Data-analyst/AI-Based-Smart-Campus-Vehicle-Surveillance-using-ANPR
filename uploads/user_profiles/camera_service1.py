# ════════════════════════════════════════════════════════
#  camera_service.py  —  Live USB Camera ANPR Service
#  Place inside: backend/
# ════════════════════════════════════════════════════════

import cv2
import os
import threading
import time
import uuid
import numpy as np
from datetime import datetime
from anpr_engine_improved import read_plate_from_frame, add_timestamp_overlay

# ── Global state ──
camera_state = {
    'running':         False,
    'frame':           None,
    'annotated_frame': None,
    'last_plate':      None,
    'last_result':     None,
    'last_event':      None,
    'camera_index':    0,
    'gate':            'Main Gate',
    'error':           None,
    'fps':             0,
    'lock':            threading.Lock()
}

# ── Config ──
CAPTURE_COOLDOWN  = 8      # seconds between captures for same plate
MIN_CONTOUR_AREA  = 3000   # minimum moving contour area
ANPR_EVERY_N_FRAMES = 25   # run ANPR every N frames (higher = smoother video)


def get_db_connection():
    from app import get_db_connection as _get
    return _get()


# ════════════════════════════════
#  SAVE IMAGE WITH TIMESTAMP OVERLAY
# ════════════════════════════════
def save_image_with_timestamp(frame, plate_number, owner_name, status, subfolder):
    """
    Save frame with timestamp+plate overlay to disk.
    Returns relative path like uploads/entry_images/20250628_093012_MH12AB1234.jpg
    """
    base_dir   = os.path.dirname(os.path.abspath(__file__))
    upload_dir = os.path.join(base_dir, '..', 'uploads', subfolder)
    os.makedirs(upload_dir, exist_ok=True)

    annotated = add_timestamp_overlay(frame, plate_number, owner_name, status)

    now      = datetime.now()
    filename = f"{now.strftime('%Y%m%d_%H%M%S')}_{plate_number or 'UNKNOWN'}_{uuid.uuid4().hex[:6]}.jpg"
    fullpath = os.path.join(upload_dir, filename)
    cv2.imwrite(fullpath, annotated, [cv2.IMWRITE_JPEG_QUALITY, 92])

    return f"uploads/{subfolder}/{filename}"


# ════════════════════════════════
#  MOTION DETECTION
# ════════════════════════════════
def detect_motion(prev_frame, curr_frame):
    """
    Frame-difference motion detection.
    Returns True if significant motion detected.
    """
    if prev_frame is None:
        return False
    try:
        prev_gray = cv2.cvtColor(prev_frame, cv2.COLOR_BGR2GRAY)
        curr_gray = cv2.cvtColor(curr_frame, cv2.COLOR_BGR2GRAY)
        prev_blur = cv2.GaussianBlur(prev_gray, (21, 21), 0)
        curr_blur = cv2.GaussianBlur(curr_gray, (21, 21), 0)
        diff      = cv2.absdiff(prev_blur, curr_blur)
        _, thresh = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
        dilated   = cv2.dilate(thresh, None, iterations=2)
        contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in contours:
            if cv2.contourArea(c) > MIN_CONTOUR_AREA:
                return True
    except:
        pass
    return False


# ════════════════════════════════
#  VEHICLE DETECTION & DB LOGGING
# ════════════════════════════════
def process_vehicle_detection(frame, plate_number, confidence):
    """
    Checks DB → logs entry or exit → saves image with overlay.
    Returns event dict.
    """
    conn   = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    event  = {}

    # ── If frame is blank (manual entry), create a proper placeholder ──
    
    if frame is None or (frame.shape[0] <= 100 and frame.shape[1] <= 100):
        # Create a dark placeholder image with manual entry text
        frame = np.zeros((400, 640, 3), dtype=np.uint8)
        frame[:] = (20, 20, 35)  # dark navy background

        cv2.putText(frame, 'MANUAL ENTRY', (160, 140),
                    cv2.FONT_HERSHEY_DUPLEX, 1.2, (100, 180, 255), 2)
        cv2.putText(frame, 'No Camera Image Available', (130, 190),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (120, 120, 120), 1)
        if plate_number:
            cv2.putText(frame, plate_number, (180, 260),
                        cv2.FONT_HERSHEY_DUPLEX, 1.8, (255, 255, 80), 3)
        cv2.putText(frame, datetime.now().strftime('%d %b %Y  %I:%M:%S %p'),
                    (140, 320), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (200, 200, 200), 1)

    try:
        gate = camera_state['gate']
        # ... rest of function continues same as before

        # ── Blacklist check ──
        cursor.execute("""
            SELECT * FROM blacklisted_vehicles
            WHERE vehicle_number = %s AND status = 'Active'
        """, (plate_number,))
        blacklisted = cursor.fetchone()

        if blacklisted:
            img_path = save_image_with_timestamp(
                frame, plate_number,
                blacklisted.get('owner_name', 'Unknown'),
                'Blacklisted', 'entry_images'
            )
            cursor.execute("""
                INSERT INTO notifications
                    (title, message, notification_type, priority, status, created_at)
                VALUES (%s, %s, 'Alert', 'High', 'Unread', NOW())
            """, (
                f"🚨 BLACKLISTED VEHICLE: {plate_number}",
                f"{blacklisted.get('owner_name','Unknown')} attempted entry at {gate}. DENIED."
            ))
            conn.commit()
            event = {
                'type':       'BLACKLISTED',
                'plate':      plate_number,
                'owner':      blacklisted.get('owner_name', 'Unknown'),
                'confidence': confidence,
                'image_path': img_path,
                'timestamp':  datetime.now().strftime('%d %b %Y %I:%M:%S %p'),
                'message':    f'⛔ BLACKLISTED vehicle {plate_number} — Entry DENIED!',
                'color':      'red'
            }
            return event

        # ── Is vehicle already INSIDE? → LOG EXIT ──
        cursor.execute("""
            SELECT * FROM entry_exit_logs
            WHERE vehicle_number = %s AND status = 'Inside'
            ORDER BY entry_time DESC LIMIT 1
        """, (plate_number,))
        open_log = cursor.fetchone()

        if open_log:
            entry_time = open_log['entry_time']
            exit_time  = datetime.now()
            duration   = exit_time - entry_time

            cursor.execute("""
                SELECT v.*, d.department_name FROM vehicles v
                LEFT JOIN departments d ON v.department_id = d.department_id
                WHERE v.vehicle_number = %s LIMIT 1
            """, (plate_number,))
            vehicle = cursor.fetchone()
            owner   = (vehicle or open_log).get('owner_name', 'Unknown')

            img_path = save_image_with_timestamp(
                frame, plate_number, owner, 'Exit', 'exit_images'
            )

            cursor.execute("""
                UPDATE entry_exit_logs SET
                    exit_time  = NOW(),
                    exit_image = %s,
                    duration   = %s,
                    status     = 'Exited'
                WHERE log_id = %s
            """, (img_path, duration, open_log['log_id']))

            h = int(duration.total_seconds() // 3600)
            m = int((duration.total_seconds() % 3600) // 60)
            s = int(duration.total_seconds() % 60)
            dur_str = f"{h:02}:{m:02}:{s:02}"

            cursor.execute("""
                INSERT INTO notifications
                    (title, message, notification_type, priority, status, created_at)
                VALUES (%s, %s, 'Exit', 'Low', 'Unread', NOW())
            """, (
                f"Vehicle Exit: {plate_number}",
                f"{owner} exited at {gate}. Duration: {dur_str}. Confidence: {int(confidence*100)}%"
            ))
            conn.commit()

            event = {
                'type':       'EXIT',
                'plate':      plate_number,
                'owner':      owner,
                'duration':   dur_str,
                'entry_time': entry_time.strftime('%d %b %Y %I:%M %p'),
                'exit_time':  exit_time.strftime('%d %b %Y %I:%M %p'),
                'confidence': confidence,
                'image_path': img_path,
                'log_id':     open_log['log_id'],
                'timestamp':  datetime.now().strftime('%d %b %Y %I:%M:%S %p'),
                'message':    f'✅ EXIT logged — {plate_number} | Duration: {dur_str}',
                'color':      'orange'
            }

        else:
            # ── LOG ENTRY ──
            cursor.execute("""
                SELECT v.*, d.department_name FROM vehicles v
                LEFT JOIN departments d ON v.department_id = d.department_id
                WHERE v.vehicle_number = %s LIMIT 1
            """, (plate_number,))
            vehicle    = cursor.fetchone()
            is_visitor = vehicle is None
            owner      = vehicle.get('owner_name', 'Unknown') if vehicle else 'Unknown Visitor'

            img_path = save_image_with_timestamp(
                frame, plate_number, owner,
                'Visitor Entry' if is_visitor else 'Entry',
                'entry_images'
            )

            if vehicle:
                cursor.execute("""
                    INSERT INTO entry_exit_logs
                        (vehicle_number, owner_name, role, vehicle_type, mobile_no,
                         identity_number, department_id, entry_time, entry_image, status)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, NOW(), %s, 'Inside')
                """, (
                    plate_number,
                    vehicle.get('owner_name'),
                    vehicle.get('role'),
                    vehicle.get('vehicle_type'),
                    vehicle.get('mobile_no'),
                    vehicle.get('identity_number'),
                    vehicle.get('department_id'),
                    img_path
                ))
            else:
                cursor.execute("""
                    INSERT INTO entry_exit_logs
                        (vehicle_number, owner_name, role, vehicle_type,
                         entry_time, entry_image, status)
                    VALUES (%s, 'Unknown Visitor', 'Visitor', 'Unknown', NOW(), %s, 'Inside')
                """, (plate_number, img_path))

            log_id = cursor.lastrowid

            cursor.execute("""
                INSERT INTO notifications
                    (title, message, notification_type, priority, status, created_at)
                VALUES (%s, %s, %s, %s, 'Unread', NOW())
            """, (
                f"{'⚠️ Visitor' if is_visitor else '✅'} Vehicle Entry: {plate_number}",
                f"{owner} entered at {gate}. Confidence: {int(confidence*100)}%"
            ))
            conn.commit()

            event = {
                'type':         'VISITOR_ENTRY' if is_visitor else 'ENTRY',
                'plate':        plate_number,
                'owner':        owner,
                'role':         vehicle.get('role', 'Visitor') if vehicle else 'Visitor',
                'vehicle_type': vehicle.get('vehicle_type', 'Unknown') if vehicle else 'Unknown',
                'department':   vehicle.get('department_name', '-') if vehicle else '-',
                'confidence':   confidence,
                'image_path':   img_path,
                'log_id':       log_id,
                'timestamp':    datetime.now().strftime('%d %b %Y %I:%M:%S %p'),
                'message':      f"{'⚠️ VISITOR' if is_visitor else '✅ ENTRY'} — {plate_number} | {owner}",
                'color':        'yellow' if is_visitor else 'green'
            }

    except Exception as e:
        import traceback
        traceback.print_exc()
        event = {'type': 'ERROR', 'message': str(e), 'color': 'red'}
    finally:
        cursor.close()
        conn.close()

    return event


# ════════════════════════════════
#  ANPR BACKGROUND THREAD
#  Runs ANPR without blocking camera
# ════════════════════════════════
def _run_anpr_background(frame, anpr_cooldown):
    """
    Runs ANPR detection in a separate thread.
    Camera loop never blocks — this runs independently.
    """
    try:
        result = read_plate_from_frame(frame)

        if result['success'] and result['plate_number']:
            plate = result['plate_number']
            conf  = result['confidence']
            now   = time.time()
            last  = anpr_cooldown.get(plate, 0)

            if now - last > CAPTURE_COOLDOWN:
                anpr_cooldown[plate] = now
                print(f"[ANPR] Detected: {plate} (conf: {conf:.2f}) — logging...")

                event = process_vehicle_detection(frame, plate, conf)

                with camera_state['lock']:
                    camera_state['last_plate']  = plate
                    camera_state['last_result'] = event
                    camera_state['last_event']  = event

                print(f"[ANPR] Event: {event.get('type')} — {event.get('message','')}")
            else:
                remaining = CAPTURE_COOLDOWN - (now - last)
                print(f"[ANPR] {plate} cooldown — {remaining:.1f}s remaining")

    except Exception as e:
        print(f"[ANPR Background] Error: {e}")


# ════════════════════════════════
#  MAIN CAMERA LOOP
# ════════════════════════════════
def camera_loop():
    """
    Runs in a background thread.
    Uses cap.grab() + cap.retrieve() instead of cap.read()
    to always get the LATEST frame and avoid buffer lag.
    """
    cam_index = camera_state['camera_index']
    print(f"[CAMERA] Opening camera index {cam_index}...")

    # Try CAP_DSHOW first (Windows USB — much faster)
    cap = cv2.VideoCapture(cam_index, cv2.CAP_DSHOW)
    if not cap.isOpened():
        cap = cv2.VideoCapture(cam_index)

    if not cap.isOpened():
        camera_state['error']   = f'Cannot open camera at index {cam_index}'
        camera_state['running'] = False
        print(f"[CAMERA] ERROR: {camera_state['error']}")
        return

    # ── Camera settings ──
    cap.set(cv2.CAP_PROP_FRAME_WIDTH,  1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    cap.set(cv2.CAP_PROP_FPS,          30)
    cap.set(cv2.CAP_PROP_BUFFERSIZE,   1)    # KEY: only buffer 1 frame

    actual_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    actual_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    print(f"[CAMERA] Opened at {actual_w}x{actual_h}")

    # ── Flush stale frames from buffer on startup ──
    print("[CAMERA] Flushing buffer...")
    for _ in range(10):
        cap.grab()
    print("[CAMERA] Buffer flushed. Streaming...")

    prev_frame    = None
    frame_count   = 0
    fps_timer     = time.time()
    anpr_cooldown = {}   # shared across ANPR background calls

    camera_state['running'] = True
    camera_state['error']   = None

    try:
        while camera_state['running']:

            # ════════════════════════════════════════
            # KEY FIX: Use grab() + retrieve() instead of read()
            # grab() discards buffer frames fast
            # retrieve() decodes only the very latest frame
            # This eliminates the "old frame" lag completely
            # ════════════════════════════════════════
            grabbed = cap.grab()
            if not grabbed:
                print("[CAMERA] Grab failed — retrying...")
                time.sleep(0.05)
                continue

            ret, frame = cap.retrieve()
            if not ret or frame is None:
                time.sleep(0.01)
                continue

            frame_count += 1

            # ── FPS calculation every 30 frames ──
            if frame_count % 30 == 0:
                elapsed = time.time() - fps_timer
                camera_state['fps'] = round(30 / elapsed, 1) if elapsed > 0 else 0
                fps_timer = time.time()

            # ── Motion detection ──
            motion     = detect_motion(prev_frame, frame)
            prev_frame = frame.copy()

            # ── Draw minimal overlay on display frame ──
            display_frame = frame.copy()
            status_text   = 'MOTION DETECTED' if motion else 'MONITORING...'
            status_color  = (0, 255, 0) if motion else (80, 80, 80)

            cv2.putText(
                display_frame,
                f"FPS: {camera_state['fps']}  |  Gate: {camera_state['gate']}  |  {status_text}",
                (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.65, status_color, 2
            )

            # ── Show last detected plate on frame ──
            with camera_state['lock']:
                last_plate = camera_state.get('last_plate')
            if last_plate:
                cv2.putText(
                    display_frame,
                    f"Last: {last_plate}",
                    (10, 65), cv2.FONT_HERSHEY_DUPLEX, 0.8, (0, 200, 255), 2
                )

            # ── Update annotated frame IMMEDIATELY for MJPEG stream ──
            # Do this BEFORE ANPR so stream is never delayed by OCR
            with camera_state['lock']:
                camera_state['annotated_frame'] = display_frame

            # ── Run ANPR in background thread on motion frames ──
            if motion and (frame_count % ANPR_EVERY_N_FRAMES == 0):
                t = threading.Thread(
                    target=_run_anpr_background,
                    args=(frame.copy(), anpr_cooldown),
                    daemon=True
                )
                t.start()

            # ── No sleep here — let camera run at full speed ──
            # The MJPEG generator controls output frame rate separately

    except Exception as e:
        import traceback
        traceback.print_exc()
        camera_state['error'] = str(e)
        print(f"[CAMERA] Loop error: {e}")
    finally:
        cap.release()
        camera_state['running']         = False
        camera_state['frame']           = None
        camera_state['annotated_frame'] = None
        print("[CAMERA] Camera stopped and released.")


# ════════════════════════════════
#  START / STOP / STATUS
# ════════════════════════════════
def start_camera(camera_index=0, gate='Main Gate'):
    if camera_state['running']:
        print("[CAMERA] Already running.")
        return False
    camera_state['camera_index'] = camera_index
    camera_state['gate']         = gate
    camera_state['error']        = None
    camera_state['last_event']   = None
    camera_state['last_plate']   = None
    t = threading.Thread(target=camera_loop, daemon=True)
    t.start()
    print(f"[CAMERA] Started — index={camera_index}, gate={gate}")
    return True


def stop_camera():
    camera_state['running'] = False
    print("[CAMERA] Stop signal sent.")


def get_camera_state():
    return {
        'running':    camera_state['running'],
        'last_plate': camera_state['last_plate'],
        'last_event': camera_state['last_event'],
        'gate':       camera_state['gate'],
        'fps':        camera_state['fps'],
        'error':      camera_state['error'],
    }
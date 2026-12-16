# ════════════════════════════════════════════════════════
#  camera_service.py  —  Live USB Camera ANPR Service
#  USB Camera: Index 1, Resolution: 1280x720
# ════════════════════════════════════════════════════════

import cv2
import os
import threading
import time
import uuid
import numpy as np
from datetime import datetime

from anpr_engine import (
    read_plate_from_frame,
    add_timestamp_overlay,
    detect_vehicles,
    detect_plate_in_region
)

# ════════════════════════════════
#  GLOBAL STATE
# ════════════════════════════════
camera_state = {
    'running':            False,
    'frame':              None,
    'annotated_frame':    None,
    'last_plate':         None,
    'last_result':        None,
    'last_event':         None,
    'last_bbox':          None,
    'last_vehicle_boxes': [],
    'camera_index':       1,        # USB camera
    'gate':               'Main Gate',
    'error':              None,
    'fps':                0,
    'lock':               threading.Lock()
}

# ════════════════════════════════
#  CONFIG
# ════════════════════════════════
CAPTURE_COOLDOWN    = 20.0   # seconds — don't re-log same plate
PLATE_CONFIRM_READS = 1      # same plate must be read N times
PLATE_VOTE_WINDOW   = 8.0    # seconds to keep plate votes
ANPR_INTERVAL       = 0.10   # seconds between OCR cycles
EVENT_COOLDOWN      = 20.0   # seconds — same plate not re-logged

# USB Camera settings — confirmed supported
USB_CAM_INDEX  = 1
USB_CAM_WIDTH  = 1280
USB_CAM_HEIGHT = 720
USB_CAM_FPS    = 30

# ════════════════════════════════
#  OCR WORKER STATE
# ════════════════════════════════
_anpr_condition      = threading.Condition()
_anpr_latest_frame   = None
_anpr_worker_running = False
_anpr_thread         = None

_plate_votes = {}
_last_logged = {}


# ════════════════════════════════
#  DB CONNECTION
# ════════════════════════════════
def get_db_connection():
    from app import get_db_connection as _get
    return _get()


# ════════════════════════════════
#  SAVE IMAGE WITH TIMESTAMP
# ════════════════════════════════
def save_image_with_timestamp(frame, plate_number, owner_name, status, subfolder):
    base_dir   = os.path.dirname(os.path.abspath(__file__))
    upload_dir = os.path.join(base_dir, '..', 'uploads', subfolder)
    os.makedirs(upload_dir, exist_ok=True)

    annotated = add_timestamp_overlay(frame, plate_number, owner_name, status)

    now      = datetime.now()
    filename = (
        f"{now.strftime('%Y%m%d_%H%M%S')}_"
        f"{plate_number or 'UNKNOWN'}_"
        f"{uuid.uuid4().hex[:6]}.jpg"
    )
    fullpath = os.path.join(upload_dir, filename)
    cv2.imwrite(fullpath, annotated, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return f"uploads/{subfolder}/{filename}"


# ════════════════════════════════
#  MANUAL ENTRY PLACEHOLDER
# ════════════════════════════════
def make_manual_placeholder(plate_number):
    img = np.zeros((400, 640, 3), dtype=np.uint8)
    img[:] = (20, 20, 35)
    cv2.putText(img, 'MANUAL ENTRY', (160, 120),
                cv2.FONT_HERSHEY_DUPLEX, 1.2, (100, 180, 255), 2)
    cv2.putText(img, 'No Camera Image Available', (120, 170),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (120, 120, 120), 1)
    if plate_number:
        cv2.putText(img, plate_number, (160, 250),
                    cv2.FONT_HERSHEY_DUPLEX, 1.8, (255, 255, 80), 3)
    cv2.putText(img, datetime.now().strftime('%d %b %Y  %I:%M:%S %p'),
                (130, 320), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (200, 200, 200), 1)
    return img


# ════════════════════════════════
#  DB LOGGING — ENTRY / EXIT
# ════════════════════════════════
def process_vehicle_detection(frame, plate_number, confidence):
    if frame is None or (frame.shape[0] <= 100 and frame.shape[1] <= 100):
        frame = make_manual_placeholder(plate_number)

    conn   = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    event  = {}

    try:
        gate = camera_state['gate']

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
                'message':    f'⛔ BLACKLISTED — {plate_number} — Entry DENIED!',
                'color':      'red'
            }
            return event

        # ── Already inside? → EXIT ──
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

            h_ = int(duration.total_seconds() // 3600)
            m_ = int((duration.total_seconds() % 3600) // 60)
            s_ = int(duration.total_seconds() % 60)
            dur = f"{h_:02}:{m_:02}:{s_:02}"

            cursor.execute("""
                INSERT INTO notifications
                    (title, message, notification_type, priority, status, created_at)
                VALUES (%s, %s, 'Exit', 'Low', 'Unread', NOW())
            """, (
                f"Vehicle Exit: {plate_number}",
                f"{owner} exited at {gate}. Duration: {dur}. "
                f"ANPR confidence: {int(confidence*100)}%"
            ))
            conn.commit()

            event = {
                'type':       'EXIT',
                'plate':      plate_number,
                'owner':      owner,
                'duration':   dur,
                'entry_time': entry_time.strftime('%d %b %Y %I:%M %p'),
                'exit_time':  exit_time.strftime('%d %b %Y %I:%M %p'),
                'confidence': confidence,
                'image_path': img_path,
                'log_id':     open_log['log_id'],
                'timestamp':  datetime.now().strftime('%d %b %Y %I:%M:%S %p'),
                'message':    f'✅ EXIT — {plate_number} | Duration: {dur}',
                'color':      'orange'
            }

        else:
            # ── New Entry ──
            cursor.execute("""
                SELECT v.*, d.department_name FROM vehicles v
                LEFT JOIN departments d ON v.department_id = d.department_id
                WHERE v.vehicle_number = %s LIMIT 1
            """, (plate_number,))
            vehicle    = cursor.fetchone()
            is_visitor = vehicle is None
            owner      = (
                vehicle.get('owner_name', 'Unknown')
                if vehicle else 'Unknown Visitor'
            )

            img_path = save_image_with_timestamp(
                frame, plate_number, owner,
                'Visitor Entry' if is_visitor else 'Entry',
                'entry_images'
            )

            if vehicle:
                cursor.execute("""
                    INSERT INTO entry_exit_logs
                        (vehicle_number, owner_name, role, vehicle_type,
                         mobile_no, identity_number, department_id,
                         entry_time, entry_image, status)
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
                    VALUES (%s, 'Unknown Visitor', 'Visitor', 'Unknown',
                            NOW(), %s, 'Inside')
                """, (plate_number, img_path))

            log_id     = cursor.lastrowid
            notif_type = 'Alert' if is_visitor else 'Entry'
            priority   = 'Medium' if is_visitor else 'Low'

            cursor.execute("""
                INSERT INTO notifications
                    (title, message, notification_type, priority, status, created_at)
                VALUES (%s, %s, %s, %s, 'Unread', NOW())
            """, (
                f"{'⚠️ Visitor' if is_visitor else '✅'} Vehicle Entry: {plate_number}",
                f"{owner} entered at {gate}. "
                f"ANPR confidence: {int(confidence*100)}%"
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
                'message':      (
                    f"{'⚠️ VISITOR' if is_visitor else '✅ ENTRY'} "
                    f"— {plate_number} | {owner}"
                ),
                'color':        'yellow' if is_visitor else 'green'
            }

    except Exception as e:
        import traceback
        traceback.print_exc()
        event = {
            'type':      'ERROR',
            'message':   str(e),
            'color':     'red',
            'plate':     plate_number,
            'timestamp': datetime.now().strftime('%d %b %Y %I:%M:%S %p')
        }
    finally:
        cursor.close()
        conn.close()

    return event


# ════════════════════════════════
#  PLATE VOTING / CONFIRMATION
# ════════════════════════════════
def _confirm_plate(plate, confidence, frame):
    now = time.time()

    for p in list(_plate_votes.keys()):
        _plate_votes[p] = [
            v for v in _plate_votes[p]
            if now - v[0] <= PLATE_VOTE_WINDOW
        ]
        if not _plate_votes[p]:
            del _plate_votes[p]

    votes = _plate_votes.setdefault(plate, [])
    votes.append((now, float(confidence), frame.copy()))
    votes.sort(key=lambda x: x[1], reverse=True)
    votes[:] = votes[:5]

    if len(votes) < PLATE_CONFIRM_READS:
        return False, None, 0.0

    avg_conf  = sum(v[1] for v in votes) / len(votes)
    best_vote = max(votes, key=lambda x: x[1])
    confirmed = (
        len(votes) >= PLATE_CONFIRM_READS
        and (avg_conf >= 0.45 or best_vote[1] >= 0.70)
    )
    if not confirmed:
        return False, None, 0.0

    return True, best_vote[2], float(avg_conf)


def _log_confirmed_plate(plate, confidence, frame):
    now  = time.time()
    last = _last_logged.get(plate, 0.0)
    if now - last < EVENT_COOLDOWN:
        remaining = EVENT_COOLDOWN - (now - last)
        print(f"[ANPR] {plate} cooldown — {remaining:.0f}s remaining")
        return
    _last_logged[plate] = now
    print(f"[ANPR] ✅ CONFIRMED: {plate} | conf={confidence:.2f} — logging...")
    event = process_vehicle_detection(frame, plate, confidence)
    with camera_state['lock']:
        camera_state['last_plate']  = plate
        camera_state['last_result'] = event
        camera_state['last_event']  = event
    print(f"[ANPR] EVENT: {event.get('type')} — {event.get('message','')}")


# ════════════════════════════════
#  OCR WORKER THREAD
# ════════════════════════════════
def _set_latest_anpr_frame(frame):
    global _anpr_latest_frame
    if frame is None:
        return
    with _anpr_condition:
        _anpr_latest_frame = frame.copy()
        _anpr_condition.notify()


def _get_latest_anpr_frame():
    global _anpr_latest_frame
    with _anpr_condition:
        frame = _anpr_latest_frame
        _anpr_latest_frame = None
        return frame


def _anpr_worker():
    global _anpr_worker_running
    print("[ANPR] OCR worker started — YOLO + EasyOCR pipeline active")

    while _anpr_worker_running:
        frame = _get_latest_anpr_frame()

        if frame is None:
            with _anpr_condition:
                _anpr_condition.wait(timeout=0.15)
            continue

        started = time.time()

        try:
            result = read_plate_from_frame(frame)

            with camera_state['lock']:
                camera_state['last_result'] = result
                if result.get('plate_bbox'):
                    camera_state['last_bbox'] = result['plate_bbox']
                if result.get('vehicle_bbox'):
                    camera_state['last_vehicle_boxes'] = [result['vehicle_bbox']]
                else:
                    camera_state['last_vehicle_boxes'] = []

            if result.get('success') and result.get('plate_number'):
                plate = result['plate_number']
                conf  = float(result.get('confidence', 0.0))

                print(
                    f"[ANPR] Candidate: {plate} | conf={conf:.2f} "
                    f"| vehicle={result.get('vehicle_type','?')} "
                    f"| votes={len(_plate_votes.get(plate,[]))}"
                )

                confirmed, best_frame, vote_conf = _confirm_plate(
                    plate, conf, frame
                )
                if confirmed:
                    _log_confirmed_plate(plate, max(conf, vote_conf), best_frame)

        except Exception as e:
            print(f"[ANPR Worker] Error: {e}")
            import traceback
            traceback.print_exc()

        elapsed   = time.time() - started
        remaining = ANPR_INTERVAL - elapsed
        if remaining > 0:
            time.sleep(remaining)

    print("[ANPR] OCR worker stopped.")


# ════════════════════════════════
#  BUILD DISPLAY FRAME
# ════════════════════════════════
def _build_display_frame(frame):
    display = frame.copy()

    with camera_state['lock']:
        last_plate         = camera_state.get('last_plate')
        last_bbox          = camera_state.get('last_bbox')
        last_vehicle_boxes = camera_state.get('last_vehicle_boxes', [])
        last_result        = camera_state.get('last_result')
        fps                = camera_state.get('fps', 0)
        gate               = camera_state.get('gate', 'Main Gate')

    h_frame, w_frame = display.shape[:2]

    # Draw vehicle boxes (green)
    for vbox in last_vehicle_boxes:
        if vbox and len(vbox) >= 4:
            try:
                vx1,vy1,vx2,vy2 = [int(v) for v in vbox[:4]]
                vx1 = max(0, min(vx1, w_frame-1))
                vy1 = max(0, min(vy1, h_frame-1))
                vx2 = max(0, min(vx2, w_frame-1))
                vy2 = max(0, min(vy2, h_frame-1))
                if vx2 > vx1 and vy2 > vy1:
                    cv2.rectangle(display, (vx1,vy1), (vx2,vy2), (0,255,0), 2)
                    cv2.putText(display, 'VEHICLE',
                                (vx1, max(20,vy1-8)),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0,255,0), 2)
            except:
                pass

    # Draw plate box (red)
    if last_bbox:
        try:
            px1,py1,px2,py2 = [int(v) for v in last_bbox]
            px1 = max(0, min(px1, w_frame-1))
            py1 = max(0, min(py1, h_frame-1))
            px2 = max(0, min(px2, w_frame-1))
            py2 = max(0, min(py2, h_frame-1))
            if px2 > px1 and py2 > py1:
                cv2.rectangle(display, (px1,py1), (px2,py2), (0,0,255), 3)
                label = last_plate if last_plate else 'PLATE?'
                cv2.putText(display, label,
                            (px1, max(20,py1-8)),
                            cv2.FONT_HERSHEY_DUPLEX, 0.85, (0,0,255), 2)
        except:
            pass

    # Top status bar
    overlay = display.copy()
    cv2.rectangle(overlay, (0,0), (w_frame,40), (0,0,0), -1)
    cv2.addWeighted(overlay, 0.7, display, 0.3, 0, display)

    cv2.putText(display,
        f"FPS:{fps}  Gate:{gate}  USB-CAM(1280x720)  YOLO+ANPR LIVE",
        (10, 27), cv2.FONT_HERSHEY_SIMPLEX, 0.60, (0,255,0), 2)

    # Plate result
    if last_plate:
        cv2.putText(display, f"PLATE: {last_plate}",
                    (10, 70), cv2.FONT_HERSHEY_DUPLEX, 0.9, (0,220,255), 2)
    else:
        cv2.putText(display, "Scanning for vehicle...",
                    (10, 70), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (80,80,80), 2)

    # Event type
    if isinstance(last_result, dict) and last_result.get('type'):
        etype = last_result['type']
        ecolor_map = {
            'ENTRY':         (0, 255, 100),
            'EXIT':          (0, 165, 255),
            'VISITOR_ENTRY': (0, 200, 255),
            'BLACKLISTED':   (0, 0, 255),
            'ERROR':         (0, 0, 200),
        }
        ecolor = ecolor_map.get(etype, (200,200,200))
        cv2.putText(display, f"EVENT: {etype}",
                    (10, 100), cv2.FONT_HERSHEY_SIMPLEX, 0.65, ecolor, 2)

    return display


# ════════════════════════════════
#  MAIN CAMERA LOOP
# ════════════════════════════════
def camera_loop():
    global _anpr_worker_running, _anpr_thread

    cam_index = camera_state['camera_index']
    print(f"[CAMERA] Opening USB camera index {cam_index}...")

    # Try CAP_DSHOW first (Windows — reduces latency)
    cap = cv2.VideoCapture(cam_index, cv2.CAP_DSHOW)
    if not cap.isOpened():
        cap = cv2.VideoCapture(cam_index)

    if not cap.isOpened():
        camera_state['error']   = f'Cannot open camera at index {cam_index}'
        camera_state['running'] = False
        print(f"[CAMERA] ERROR: {camera_state['error']}")
        return

    # ── Set 1280x720 (confirmed supported) ──
    cap.set(cv2.CAP_PROP_FRAME_WIDTH,  USB_CAM_WIDTH)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, USB_CAM_HEIGHT)
    cap.set(cv2.CAP_PROP_FPS,          USB_CAM_FPS)
    cap.set(cv2.CAP_PROP_BUFFERSIZE,   1)

    actual_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    actual_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    print(f"[CAMERA] USB Camera opened at {actual_w}x{actual_h} @ {USB_CAM_FPS}fps")

    # Flush stale buffer frames
    print("[CAMERA] Flushing buffer...")
    for _ in range(15):
        cap.grab()
    print("[CAMERA] Ready. LIVE streaming at 1280x720...")

    frame_count = 0
    fps_timer   = time.time()

    camera_state['running'] = True
    camera_state['error']   = None

    # Start ONE OCR worker thread
    _anpr_worker_running = True
    _anpr_thread = threading.Thread(
        target=_anpr_worker,
        daemon=True,
        name="ANPR-OCR-Worker"
    )
    _anpr_thread.start()

    try:
        while camera_state['running']:

            # Always grab latest frame — skip buffered frames
            grabbed = cap.grab()
            if not grabbed:
                time.sleep(0.03)
                continue

            ret, frame = cap.retrieve()
            if not ret or frame is None:
                time.sleep(0.01)
                continue

            frame_count += 1

            # FPS counter
            if frame_count % 30 == 0:
                elapsed = time.time() - fps_timer
                camera_state['fps'] = round(30/elapsed, 1) if elapsed > 0 else 0
                fps_timer = time.time()

            # Send to OCR worker
            _set_latest_anpr_frame(frame)

            # Build display frame
            display = _build_display_frame(frame)

            # Update stream
            with camera_state['lock']:
                camera_state['frame']           = frame
                camera_state['annotated_frame'] = display

    except Exception as e:
        import traceback
        traceback.print_exc()
        camera_state['error'] = str(e)
        print(f"[CAMERA] Loop error: {e}")

    finally:
        _anpr_worker_running = False
        with _anpr_condition:
            _anpr_condition.notify_all()
        cap.release()
        camera_state['running']         = False
        camera_state['frame']           = None
        camera_state['annotated_frame'] = None
        print("[CAMERA] USB Camera stopped and released.")


# ════════════════════════════════
#  GENERATE FRAMES FOR MJPEG
# ════════════════════════════════
def generate_frames():
    import time as _time
    while True:
        with camera_state['lock']:
            frame = camera_state.get('annotated_frame')

        if frame is None:
            blank = np.zeros((480, 640, 3), dtype=np.uint8)
            cv2.putText(blank, 'USB Camera not started',
                        (80, 240), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (60,60,60), 2)
            _, buf = cv2.imencode('.jpg', blank, [cv2.IMWRITE_JPEG_QUALITY, 50])
            yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + buf.tobytes() + b'\r\n')
            _time.sleep(0.2)
            continue

        # Resize to 800px width for smooth streaming
        h, w = frame.shape[:2]
        if w > 800:
            scale = 800 / w
            frame = cv2.resize(frame, (800, int(h*scale)),
                               interpolation=cv2.INTER_LINEAR)

        _, buf = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 55])
        yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + buf.tobytes() + b'\r\n')
        _time.sleep(0.033)  # 30fps max


# ════════════════════════════════
#  START / STOP / STATUS
# ════════════════════════════════
def start_camera(camera_index=1, gate='Main Gate'):  # DEFAULT = 1 (USB)
    if camera_state['running']:
        print("[CAMERA] Already running.")
        return False

    camera_state['camera_index']       = camera_index
    camera_state['gate']               = gate
    camera_state['error']              = None
    camera_state['last_event']         = None
    camera_state['last_plate']         = None
    camera_state['last_result']        = None
    camera_state['last_bbox']          = None
    camera_state['last_vehicle_boxes'] = []

    _plate_votes.clear()
    _last_logged.clear()

    t = threading.Thread(
        target=camera_loop,
        daemon=True,
        name="Camera-USB-Live"
    )
    t.start()
    print(f"[CAMERA] USB Camera started — index={camera_index}, gate={gate}")
    return True


def stop_camera():
    camera_state['running'] = False
    with _anpr_condition:
        _anpr_condition.notify_all()
    print("[CAMERA] Stop signal sent.")


def get_camera_state():
    with camera_state['lock']:
        return {
            'running':    camera_state['running'],
            'last_plate': camera_state['last_plate'],
            'last_event': camera_state['last_event'],
            'gate':       camera_state['gate'],
            'fps':        camera_state['fps'],
            'error':      camera_state['error'],
        }
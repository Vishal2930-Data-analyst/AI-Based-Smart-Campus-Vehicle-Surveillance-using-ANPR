# ════════════════════════════════════════════════════════════════
#  anpr_engine.py — LEAN ANPR ENGINE v2
#  YOLO Vehicle + YOLO Plate + EasyOCR
#  Fast: max 2-4 OCR calls per frame (under 5 seconds on CPU)
# ════════════════════════════════════════════════════════════════

import cv2
import numpy as np
import easyocr
import re
import os
import warnings
from datetime import datetime

warnings.filterwarnings("ignore")

# ════════════════════════════════
#  LOAD MODELS
# ════════════════════════════════
USE_GPU = os.getenv("ANPR_GPU", "0").lower() in ("1", "true", "yes")
print("[ANPR] Loading EasyOCR...")
reader = easyocr.Reader(["en"], gpu=USE_GPU, verbose=False)
print(f"[ANPR] EasyOCR ready | GPU={USE_GPU}")

from ultralytics import YOLO
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

vehicle_model = YOLO(os.path.join(BASE_DIR, 'models', 'vehicle_detector.pt'))
print("[ANPR] Vehicle detector loaded")

plate_model = YOLO(os.path.join(BASE_DIR, 'models', 'plate_detector.pt'))
print("[ANPR] Plate detector loaded")
print("[ANPR] ALL MODELS READY")


# ════════════════════════════════
#  CONSTANTS
# ════════════════════════════════
VEHICLE_CLASSES = {2: 'car', 3: 'motorcycle', 5: 'bus', 7: 'truck'}

STATE_CODES = {
    "AN","AP","AR","AS","BR","CG","CH","DD","DL","DN","GA","GJ","HP",
    "HR","JH","JK","KA","KL","LA","LD","MH","ML","MN","MP","MZ","NL",
    "OD","OR","PB","PY","RJ","SK","TN","TR","TS","UK","UP","WB","UT"
}

D2L = {"0":"O", "1":"I", "2":"Z", "5":"S", "6":"G", "8":"B"}
L2D = {"O":"0", "Q":"0", "I":"1", "L":"1", "Z":"2", "S":"5", "G":"6", "B":"8", "D":"0"}


# ════════════════════════════════
#  TEXT HELPERS
# ════════════════════════════════
def clean(text):
    """Remove all non-alphanumeric chars including bullet dots."""
    t = str(text).upper()
    for ch in "•·.-*|_: ,;'\"()[]{}":
        t = t.replace(ch, "")
    return re.sub(r'[^A-Z0-9]', '', t)


def fix_by_position(plate):
    """Fix OCR character confusion based on position in Indian plate."""
    p = list(clean(plate))
    if len(p) < 7:
        return ''.join(p)
    # Pos 0,1 → state letters
    for i in [0, 1]:
        if i < len(p) and p[i].isdigit():
            p[i] = D2L.get(p[i], p[i])
    # Pos 2,3 → district digits
    for i in [2, 3]:
        if i < len(p) and p[i].isalpha():
            p[i] = L2D.get(p[i], p[i])
    # Pos 4,5 → series letters
    if len(p) > 4:
        for i in [4, 5]:
            if i < len(p) and p[i].isdigit():
                p[i] = D2L.get(p[i], p[i])
    # Pos 6+ → number digits
    for i in range(6, len(p)):
        if p[i].isalpha():
            p[i] = L2D.get(p[i], p[i])
    return ''.join(p)


def is_valid_plate(text):
    """Validate Indian license plate format."""
    p = clean(text)
    if len(p) < 7 or len(p) > 11:
        return False, p
    patterns = [
        r'^[A-Z]{2}\d{1,3}[A-Z]{1,3}\d{1,4}$',
        r'^[A-Z]{2}\d{4,6}$',
        r'^\d{2}BH\d{4}[A-Z]{1,2}$',
    ]
    for pat in patterns:
        if re.match(pat, p):
            if pat.startswith(r'^\d'):
                return True, p
            if p[:2] in STATE_CODES:
                return True, p
    return False, p


def find_best_plate(ocr_results):
    """Extract best valid Indian plate from OCR results."""
    candidates = {}
    texts = []

    for bbox, text, conf in ocr_results:
        t = clean(text)
        if len(t) >= 2:
            texts.append((t, float(conf)))

    # Try each text individually + corrected version
    for t, conf in texts:
        for variant in [t, fix_by_position(t)]:
            valid, plate = is_valid_plate(variant)
            if valid and len(plate) >= 7:
                if plate not in candidates or conf > candidates[plate]:
                    candidates[plate] = conf

    # Try combining 2-4 adjacent texts
    raw_texts = [t for t, c in texts]
    for i in range(len(raw_texts)):
        for j in range(i+1, min(i+5, len(raw_texts)+1)):
            combined = ''.join(raw_texts[i:j])
            for variant in [combined, fix_by_position(combined)]:
                valid, plate = is_valid_plate(variant)
                if valid and len(plate) >= 7:
                    if plate not in candidates or 0.6 > candidates.get(plate, 0):
                        candidates[plate] = 0.6

    if not candidates:
        return None, 0.0, []

    # Sort — prefer known state codes
    ranked = sorted(candidates.items(), key=lambda x: x[1], reverse=True)
    all_cands = [{"plate": p, "confidence": round(c, 3)} for p, c in ranked[:5]]

    for plate, conf in ranked:
        if plate[:2] in STATE_CODES:
            return plate, conf, all_cands

    return ranked[0][0], ranked[0][1], all_cands


# ════════════════════════════════
#  OCR — SINGLE CALL
# ════════════════════════════════
def ocr_image(image):
    """Run EasyOCR once. Returns raw results."""
    try:
        return reader.readtext(
            image,
            detail=1,
            paragraph=False,
            allowlist="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
            min_size=5,
            text_threshold=0.25,
            low_text=0.12,
            link_threshold=0.20,
            width_ths=0.50,
            height_ths=0.60,
            add_margin=0.05,
            batch_size=1
        )
    except:
        return []


# ════════════════════════════════
#  PREPROCESS + OCR (max 2 calls)
# ════════════════════════════════
def preprocess_and_ocr(crop, debug_name=""):
    """
    Preprocess crop and run OCR.
    MAX 2 OCR calls per crop.
    Resizes to max 640px width for speed.
    """
    if crop is None or crop.size == 0:
        return None, 0.0, []

    h, w = crop.shape[:2]
    if h < 10 or w < 20:
        return None, 0.0, []

    # ── Limit width to 640px for speed ──
    if w > 640:
        scale_d = 640 / w
        crop = cv2.resize(crop, (640, int(h * scale_d)), interpolation=cv2.INTER_AREA)
        h, w = crop.shape[:2]

    # ── Upscale small plates to readable height ──
    if h < 80:
        scale = min(3.0, 120 / float(h))
        crop = cv2.resize(crop, (int(w * scale), int(h * scale)),
                          interpolation=cv2.INTER_CUBIC)

    # ── Add small border ──
    crop = cv2.copyMakeBorder(crop, 6, 6, 6, 6, cv2.BORDER_REPLICATE)

    # ── Grayscale + CLAHE enhance ──
    gray  = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if len(crop.shape) == 3 else crop
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    enh   = clahe.apply(gray)

    # ── OCR attempt 1: enhanced grayscale ──
    results1 = ocr_image(enh)

    # Debug: print raw OCR text
    raw1 = [clean(t) for _, t, c in results1 if clean(t)]
    if raw1:
        print(f"[OCR] {debug_name} enh: {raw1}")

    plate, conf, cands = find_best_plate(results1)
    if plate and conf >= 0.50:
        return plate, conf, cands

    # ── OCR attempt 2: sharpened ──
    blur  = cv2.GaussianBlur(enh, (3, 3), 0)
    sharp = cv2.addWeighted(enh, 1.5, blur, -0.5, 0)
    results2 = ocr_image(sharp)

    raw2 = [clean(t) for _, t, c in results2 if clean(t)]
    if raw2:
        print(f"[OCR] {debug_name} sharp: {raw2}")

    # Combine all results from both attempts
    all_results = results1 + results2
    return find_best_plate(all_results)


# ════════════════════════════════
#  YOLO VEHICLE DETECTION
# ════════════════════════════════
def detect_vehicles(frame, conf_threshold=0.20):
    """Detect vehicles. Tries normal + half-size for close vehicles."""
    vehicles = []

    results = vehicle_model(frame, conf=conf_threshold, iou=0.45,
                            verbose=False, classes=list(VEHICLE_CLASSES.keys()))
    for r in results:
        for box in r.boxes:
            cls_id = int(box.cls[0])
            if cls_id in VEHICLE_CLASSES:
                x1, y1, x2, y2 = map(int, box.xyxy[0])
                vehicles.append((x1, y1, x2, y2,
                                 VEHICLE_CLASSES[cls_id], float(box.conf[0])))

    # If nothing found — try half size (helps with very close vehicles)
    if not vehicles:
        h, w = frame.shape[:2]
        small = cv2.resize(frame, (w // 2, h // 2))
        results2 = vehicle_model(small, conf=conf_threshold, iou=0.45,
                                 verbose=False, classes=list(VEHICLE_CLASSES.keys()))
        for r in results2:
            for box in r.boxes:
                cls_id = int(box.cls[0])
                if cls_id in VEHICLE_CLASSES:
                    x1, y1, x2, y2 = map(int, box.xyxy[0])
                    vehicles.append((x1 * 2, y1 * 2, x2 * 2, y2 * 2,
                                     VEHICLE_CLASSES[cls_id], float(box.conf[0])))

    return vehicles


# ════════════════════════════════
#  YOLO PLATE DETECTION
# ════════════════════════════════
def detect_plate_yolo(frame, vehicle_box=None):
    """Detect license plate using YOLO plate model."""
    if vehicle_box:
        x1, y1, x2, y2 = vehicle_box
        h, w = frame.shape[:2]
        pad = 15
        rx1 = max(0, x1 - pad); ry1 = max(0, y1 - pad)
        rx2 = min(w, x2 + pad); ry2 = min(h, y2 + pad)
        region = frame[ry1:ry2, rx1:rx2]
        offset = (rx1, ry1)
    else:
        region = frame
        offset = (0, 0)

    if region.size == 0:
        return []

    results = plate_model(region, conf=0.12, iou=0.45, verbose=False)
    plates  = []
    for r in results:
        for box in r.boxes:
            px1, py1, px2, py2 = map(int, box.xyxy[0])
            fx1 = px1 + offset[0]; fy1 = py1 + offset[1]
            fx2 = px2 + offset[0]; fy2 = py2 + offset[1]
            fh, fw = frame.shape[:2]
            pad = 12
            cx1 = max(0, fx1 - pad); cy1 = max(0, fy1 - pad)
            cx2 = min(fw, fx2 + pad); cy2 = min(fh, fy2 + pad)
            crop = frame[cy1:cy2, cx1:cx2]
            if crop.size > 0:
                plates.append({
                    "crop": crop,
                    "bbox": (fx1, fy1, fx2, fy2),
                    "conf": float(box.conf[0])
                })

    plates.sort(key=lambda x: x["conf"], reverse=True)
    return plates


# Alias for camera_service.py
def detect_plate_in_region(frame, vehicle_box=None, conf_threshold=0.15):
    return detect_plate_yolo(frame, vehicle_box)


# ════════════════════════════════════════════
#  MAIN: READ PLATE FROM FRAME
#  3 strategies — fast, targeted, reliable
# ════════════════════════════════════════════
def read_plate_from_frame(frame):
    if frame is None or frame.size == 0:
        return _empty("Empty frame")

    best_plate = None
    best_conf  = 0.0
    best_cands = []
    best_vbox  = None
    best_pbbox = None
    best_vtype = None

    h, w = frame.shape[:2]

    # ════════════════════════════════════════
    # STRATEGY 1: YOLO Vehicle → crop plate area → OCR
    # Tries 4 sub-crops inside vehicle bounding box
    # ════════════════════════════════════════
    vehicles = detect_vehicles(frame, 0.20)
    print(f"[ANPR] Vehicles: {len(vehicles)}")

    for (vx1, vy1, vx2, vy2, vclass, vconf) in vehicles:
        print(f"[ANPR]   → {vclass} ({vconf:.2f})")
        vh = vy2 - vy1
        vw = vx2 - vx1

        # A) YOLO plate detector inside vehicle box
        plate_dets = detect_plate_yolo(frame, (vx1, vy1, vx2, vy2))
        for pd in plate_dets[:1]:
            if pd["conf"] >= 0.20:
                plate, conf, cands = preprocess_and_ocr(pd["crop"], "yolo_plate")
                if plate and conf > best_conf:
                    best_plate = plate; best_conf = conf; best_cands = cands
                    best_vbox = (vx1, vy1, vx2, vy2)
                    best_pbbox = pd["bbox"]; best_vtype = vclass
                    print(f"[ANPR]   ✓ yolo_plate: {plate} ({conf:.2f})")
        if best_conf >= 0.55:
            break

        # B) Bottom 40% of vehicle — full width
        bot40_y = vy1 + int(vh * 0.60)
        bot40   = frame[bot40_y:vy2, vx1:vx2]
        if bot40.size > 0:
            plate, conf, cands = preprocess_and_ocr(bot40, "veh_bot40")
            if plate and conf > best_conf:
                best_plate = plate; best_conf = conf; best_cands = cands
                best_vbox = (vx1, vy1, vx2, vy2)
                best_pbbox = (vx1, bot40_y, vx2, vy2); best_vtype = vclass
                print(f"[ANPR]   ✓ veh_bot40: {plate} ({conf:.2f})")
        if best_conf >= 0.50:
            break

        # C) Bottom 30% center 80% — tighter crop around plate
        bot30_y  = vy1 + int(vh * 0.70)
        cx_start = vx1 + int(vw * 0.10)
        cx_end   = vx2 - int(vw * 0.10)
        bot30    = frame[bot30_y:vy2, cx_start:cx_end]
        if bot30.size > 0:
            plate, conf, cands = preprocess_and_ocr(bot30, "veh_bot30")
            if plate and conf > best_conf:
                best_plate = plate; best_conf = conf; best_cands = cands
                best_vbox = (vx1, vy1, vx2, vy2)
                best_pbbox = (cx_start, bot30_y, cx_end, vy2); best_vtype = vclass
                print(f"[ANPR]   ✓ veh_bot30: {plate} ({conf:.2f})")
        if best_conf >= 0.45:
            break

        # D) Middle band (bikes — plate sometimes in center)
        mid_y1 = vy1 + int(vh * 0.45)
        mid_y2 = vy1 + int(vh * 0.75)
        mid    = frame[mid_y1:mid_y2, vx1:vx2]
        if mid.size > 0 and not best_plate:
            plate, conf, cands = preprocess_and_ocr(mid, "veh_mid")
            if plate and conf > best_conf:
                best_plate = plate; best_conf = conf; best_cands = cands
                best_vbox = (vx1, vy1, vx2, vy2)
                best_pbbox = (vx1, mid_y1, vx2, mid_y2); best_vtype = vclass
                print(f"[ANPR]   ✓ veh_mid: {plate} ({conf:.2f})")
        if best_conf >= 0.45:
            break

    # ════════════════════════════════════════
    # STRATEGY 2: YOLO Plate on full frame (no vehicle box)
    # ════════════════════════════════════════
    if not best_plate:
        print("[ANPR] Trying YOLO plate on full frame...")
        plate_dets = detect_plate_yolo(frame, None)
        for pd in plate_dets[:1]:
            if pd["conf"] >= 0.25:
                plate, conf, cands = preprocess_and_ocr(pd["crop"], "full_yolo_plate")
                if plate and conf > best_conf:
                    best_plate = plate; best_conf = conf; best_cands = cands
                    best_pbbox = pd["bbox"]; best_vtype = "vehicle"
                    print(f"[ANPR]   ✓ full_plate: {plate} ({conf:.2f})")

    # ════════════════════════════════════════
    # STRATEGY 3: Direct OCR on small targeted frame regions
    # Each crop is max ~640x200px — keeps OCR under 3 seconds
    # ════════════════════════════════════════
    if not best_plate:
        print("[ANPR] Direct OCR on targeted regions...")

        regions = [
            # Where plate text actually appears in most frames
            ("plate_band",   frame[int(h*0.55):int(h*0.80), int(w*0.15):int(w*0.85)]),
            ("lower_band",   frame[int(h*0.65):int(h*0.85), int(w*0.10):int(w*0.90)]),
            ("center_strip", frame[int(h*0.45):int(h*0.70), int(w*0.20):int(w*0.80)]),
        ]

        for rname, region in regions:
            if region is None or region.size == 0:
                continue
            plate, conf, cands = preprocess_and_ocr(region, f"direct_{rname}")
            if plate and conf > best_conf:
                best_plate = plate; best_conf = conf; best_cands = cands
                best_vtype = best_vtype or "vehicle"
                print(f"[ANPR]   ✓ {rname}: {plate} ({conf:.2f})")
            if best_conf >= 0.45:
                break

    # ════════════════════════════════════════
    # RESULT
    # ════════════════════════════════════════
    print(f"[ANPR] FINAL: {best_plate or 'NONE'} | conf={best_conf:.2f}")

    if best_plate and best_conf >= 0.35:
        return {
            "success":        True,
            "plate_number":   best_plate,
            "confidence":     round(best_conf, 3),
            "all_candidates": best_cands,
            "vehicle_type":   best_vtype or "Unknown",
            "vehicle_bbox":   best_vbox,
            "plate_bbox":     best_pbbox,
            "debug_bbox":     best_pbbox,
            "error":          None,
        }
    else:
        return _empty("Plate not readable")


def _empty(error):
    return {
        "success":        False,
        "plate_number":   None,
        "confidence":     0.0,
        "all_candidates": [],
        "vehicle_type":   None,
        "vehicle_bbox":   None,
        "plate_bbox":     None,
        "debug_bbox":     None,
        "error":          error,
    }


def read_plate_from_image(image_path):
    """Read plate from image file."""
    frame = cv2.imread(image_path)
    if frame is None:
        return _empty("Cannot read image")
    return read_plate_from_frame(frame)


# ════════════════════════════════
#  TIMESTAMP OVERLAY
# ════════════════════════════════
def add_timestamp_overlay(image, plate_number=None, owner_name=None, status="Entry"):
    """Draw date, time, plate, owner overlay on captured image."""
    img  = image.copy()
    h, w = img.shape[:2]

    color_map = {
        "Entry":         (34, 139, 34),
        "Visitor Entry": (180, 120, 0),
        "Exit":          (0, 60, 180),
        "Blacklisted":   (0, 0, 200),
    }
    color = color_map.get(status, (80, 80, 80))

    # Top bar
    overlay = img.copy()
    cv2.rectangle(overlay, (0, 0), (w, 42), color, -1)
    cv2.addWeighted(overlay, 0.82, img, 0.18, 0, img)

    # Bottom bar
    bot_h   = 82
    overlay = img.copy()
    cv2.rectangle(overlay, (0, h - bot_h), (w, h), (0, 0, 0), -1)
    cv2.addWeighted(overlay, 0.75, img, 0.25, 0, img)

    now = datetime.now()
    cv2.putText(img,
        f"{status.upper()} | {now.strftime('%d %b %Y')} | {now.strftime('%I:%M:%S %p')}",
        (8, 28), cv2.FONT_HERSHEY_DUPLEX, 0.70, (255, 255, 255), 1, cv2.LINE_AA)

    y_base = h - bot_h + 28
    if plate_number:
        cv2.putText(img, f"PLATE: {plate_number}",
                    (10, y_base),
                    cv2.FONT_HERSHEY_DUPLEX, 1.0, (255, 255, 80), 2, cv2.LINE_AA)
    if owner_name:
        cv2.putText(img, f"OWNER: {owner_name}",
                    (10, h - 16),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.52, (210, 210, 210), 1, cv2.LINE_AA)

    wm      = "Vehicle Entry System | ANPR"
    wm_size = cv2.getTextSize(wm, cv2.FONT_HERSHEY_SIMPLEX, 0.42, 1)[0]
    cv2.putText(img, wm, (w - wm_size[0] - 10, h - 6),
                cv2.FONT_HERSHEY_SIMPLEX, 0.42, (100, 100, 100), 1, cv2.LINE_AA)
    return img


# ════════════════════════════════
#  LIVE TEST — USB Camera (index 1)
# ════════════════════════════════
if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1:
        # Test with image file
        print(f"Testing: {sys.argv[1]}")
        r = read_plate_from_image(sys.argv[1])
        print(f"\n{'='*40}")
        print(f"  Plate:    {r['plate_number']}")
        print(f"  Conf:     {r['confidence']}")
        print(f"  Vehicle:  {r['vehicle_type']}")
        print(f"  Error:    {r['error']}")
        print(f"  All:      {r['all_candidates']}")
        print(f"{'='*40}")
    else:
        # Live camera test
        print("=" * 60)
        print("LEAN ANPR v2 — USB Camera (index 1)")
        print("S = Scan  |  Q = Quit")
        print("=" * 60)

        cap = cv2.VideoCapture(1, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
            print("[CAMERA] Fallback to camera 0")

        cap.set(cv2.CAP_PROP_FRAME_WIDTH,  1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        cap.set(cv2.CAP_PROP_BUFFERSIZE,   1)

        # Flush old frames
        for _ in range(10):
            cap.grab()

        last = None

        while True:
            cap.grab()
            ret, frame = cap.retrieve()
            if not ret:
                continue

            disp = frame.copy()

            # Draw vehicle boxes (green)
            vehicles = detect_vehicles(frame, 0.20)
            for (vx1, vy1, vx2, vy2, vclass, vconf) in vehicles:
                cv2.rectangle(disp, (vx1, vy1), (vx2, vy2), (0, 255, 0), 2)
                cv2.putText(disp, f"{vclass} {vconf:.2f}",
                            (vx1, max(20, vy1 - 10)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)

            # Draw plate boxes (red)
            plate_dets = detect_plate_yolo(frame, None)
            for pd in plate_dets[:2]:
                px1, py1, px2, py2 = pd["bbox"]
                cv2.rectangle(disp, (px1, py1), (px2, py2), (0, 0, 255), 2)
                cv2.putText(disp, f"plate {pd['conf']:.2f}",
                            (px1, max(20, py1 - 8)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 2)

            # Status text
            cv2.putText(disp,
                f"Vehicles:{len(vehicles)} Plates:{len(plate_dets)} S=Scan Q=Quit",
                (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)

            # Show last detection result
            if last and last["success"]:
                txt = f"PLATE: {last['plate_number']} ({int(last['confidence']*100)}%)"
                cv2.putText(disp, txt, (10, 70),
                            cv2.FONT_HERSHEY_DUPLEX, 1.0, (0, 255, 100), 2)
                # Draw plate bbox if available
                if last.get("plate_bbox"):
                    px1, py1, px2, py2 = [int(v) for v in last["plate_bbox"]]
                    cv2.rectangle(disp, (px1, py1), (px2, py2), (0, 0, 255), 3)
                    cv2.putText(disp, last["plate_number"],
                                (px1, max(20, py1 - 10)),
                                cv2.FONT_HERSHEY_DUPLEX, 0.85, (0, 0, 255), 2)

            cv2.imshow("LEAN ANPR v2 — S=Scan Q=Quit", disp)
            key = cv2.waitKey(1) & 0xFF

            if key == ord("q"):
                break
            elif key == ord("s"):
                print("\n>>> SCANNING...")
                import time
                t0 = time.time()
                last = read_plate_from_frame(frame)
                elapsed = time.time() - t0
                print(f"  Plate:   {last['plate_number']}")
                print(f"  Conf:    {last['confidence']}")
                print(f"  Vehicle: {last['vehicle_type']}")
                print(f"  Time:    {elapsed:.2f}s")
                print(f"  Error:   {last['error']}")
                print(f"  All:     {last['all_candidates']}")
                print("-" * 50)

        cap.release()
        cv2.destroyAllWindows()
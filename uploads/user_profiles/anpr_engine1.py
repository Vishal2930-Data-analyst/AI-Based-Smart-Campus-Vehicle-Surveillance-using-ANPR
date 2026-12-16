# ════════════════════════════════════════════════════════
#  anpr_engine.py  —  Full ANPR Pipeline
#  Improved for Indian plates with better OCR correction
# ════════════════════════════════════════════════════════

import cv2
import numpy as np
import easyocr
import re
import os
import warnings
warnings.filterwarnings('ignore')

print("[ANPR] Loading EasyOCR model... please wait ~30 seconds on first run")
reader = easyocr.Reader(['en'], gpu=False, verbose=False)
print("[ANPR] EasyOCR ready!")

# ════════════════════════════════
#  INDIAN STATE CODES
# ════════════════════════════════
INDIAN_STATE_CODES = {
    'AN','AP','AR','AS','BR','CG','CH','DD','DL','DN','GA','GJ','HP',
    'HR','JH','JK','KA','KL','LA','LD','MH','ML','MN','MP','MZ','NL',
    'OD','OR','PB','PY','RJ','SK','TN','TR','TS','UK','UP','WB','UT'
}

# ════════════════════════════════
#  CHARACTER CORRECTION MAPS
#  Based on position in Indian plate format: SS DD LL DDDD
#  S=State(letter) D=District(digit) L=Series(letter) D=Number(digit)
# ════════════════════════════════

# Letters that look like digits — used at LETTER positions
DIGIT_TO_LETTER = {
    '0': 'O',
    '1': 'I',
    '2': 'Z',
    '5': 'S',
    '6': 'G',
    '8': 'B',
}

# Digits that look like letters — used at DIGIT positions
LETTER_TO_DIGIT = {
    'O': '0',
    'Q': '0',
    'I': '1',
    'L': '1',
    'Z': '2',
    'S': '5',
    'G': '6',
    'B': '8',
    'D': '0',
}


def clean(text):
    """Remove everything except A-Z and 0-9."""
    return re.sub(r'[^A-Z0-9]', '', text.upper().strip())


def fix_plate_by_position(plate):
    """
    Fix characters based on their expected position in Indian plate format.

    Indian plate format: MH 48 DB 7756
    Position 0,1     → State code  → MUST be letters
    Position 2,3     → District    → MUST be digits
    Position 4,5     → Series      → MUST be letters
    Position 6,7,8,9 → Number      → MUST be digits
    """
    plate = clean(plate)
    if len(plate) < 6:
        return plate

    chars = list(plate)

    # Position 0,1 — State code — must be letters
    for pos in [0, 1]:
        if pos < len(chars):
            if chars[pos].isdigit():
                chars[pos] = DIGIT_TO_LETTER.get(chars[pos], chars[pos])

    # Position 2,3 — District number — must be digits
    for pos in [2, 3]:
        if pos < len(chars):
            if chars[pos].isalpha():
                chars[pos] = LETTER_TO_DIGIT.get(chars[pos], chars[pos])

    # Position 4,5 — Series letters — must be letters
    for pos in [4, 5]:
        if pos < len(chars):
            if chars[pos].isdigit():
                chars[pos] = DIGIT_TO_LETTER.get(chars[pos], chars[pos])

    # Position 6 onwards — Registration number — must be digits
    for pos in range(6, len(chars)):
        if pos < len(chars):
            if chars[pos].isalpha():
                chars[pos] = LETTER_TO_DIGIT.get(chars[pos], chars[pos])

    return ''.join(chars)


def is_valid_indian_plate(text):
    """
    Validate Indian license plate format.
    Returns (is_valid, cleaned_plate)
    """
    plate = clean(text)

    # Must be 8-10 chars
    if len(plate) < 7 or len(plate) > 11:
        return False, plate

    # Standard: MH48DB7756
    if re.match(r'^[A-Z]{2}\d{1,2}[A-Z]{1,3}\d{1,4}$', plate):
        return True, plate

    # BH series: 22BH1234AA
    if re.match(r'^\d{2}BH\d{4}[A-Z]{1,2}$', plate):
        return True, plate

    # Old format: MH1234
    if re.match(r'^[A-Z]{2}\d{4,6}$', plate):
        return True, plate

    # Partial match — starts with 2 letters + digit
    if re.match(r'^[A-Z]{2}\d', plate) and len(plate) >= 7:
        return True, plate

    return False, plate


# ════════════════════════════════
#  IMAGE PREPROCESSING
# ════════════════════════════════
def preprocess_for_ocr(frame):
    """
    Return multiple preprocessed versions.
    More versions = better chance of correct reading.
    """
    versions = []

    # Resize to standard width
    h, w  = frame.shape[:2]
    scale = max(1.0, 1280 / w)
    if scale > 1.0:
        frame = cv2.resize(frame, (int(w*scale), int(h*scale)),
                           interpolation=cv2.INTER_CUBIC)

    versions.append(('original', frame))

    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

    # CLAHE — improves contrast
    clahe      = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8,8))
    gray_clahe = clahe.apply(gray)
    versions.append(('clahe', gray_clahe))

    # Bilateral filter — removes noise, keeps edges
    bilateral = cv2.bilateralFilter(gray_clahe, 11, 17, 17)
    versions.append(('bilateral', bilateral))

    # Sharpen
    kernel    = np.array([[-1,-1,-1],[-1,9,-1],[-1,-1,-1]])
    sharpened = cv2.filter2D(gray_clahe, -1, kernel)
    versions.append(('sharpened', sharpened))

    # Adaptive threshold
    thresh = cv2.adaptiveThreshold(
        bilateral, 255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY, 11, 2
    )
    versions.append(('adaptive_thresh', thresh))

    # Otsu threshold
    _, otsu = cv2.threshold(bilateral, 0, 255,
                            cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    versions.append(('otsu', otsu))

    # Inverted otsu (white text on black sometimes reads better)
    versions.append(('otsu_inv', cv2.bitwise_not(otsu)))

    # Upscaled 2x (helps with small plates)
    upscaled = cv2.resize(gray_clahe, (gray_clahe.shape[1]*2, gray_clahe.shape[0]*2),
                          interpolation=cv2.INTER_CUBIC)
    versions.append(('upscaled_2x', upscaled))

    return versions


# ════════════════════════════════
#  PLATE REGION DETECTION
# ════════════════════════════════
def find_plate_regions(frame):
    """
    Try to isolate the license plate region.
    Returns list of (name, cropped_image).
    Always includes full frame as fallback.
    """
    regions = []

    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if len(frame.shape)==3 else frame.copy()

    try:
        blurred  = cv2.GaussianBlur(gray, (5,5), 0)
        edges    = cv2.Canny(blurred, 50, 200)
        contours,_ = cv2.findContours(edges.copy(), cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
        contours   = sorted(contours, key=cv2.contourArea, reverse=True)[:30]
        img_area   = frame.shape[0] * frame.shape[1]

        for cnt in contours:
            peri   = cv2.arcLength(cnt, True)
            approx = cv2.approxPolyDP(cnt, 0.018*peri, True)
            if 4 <= len(approx) <= 6:
                x,y,w,h = cv2.boundingRect(approx)
                ratio    = w / float(h)
                area     = w * h
                # Plate ratio 2:1 to 6:1, area at least 0.5% of image
                if 1.5 <= ratio <= 7.0 and area > img_area * 0.005:
                    pad = 10
                    x1  = max(0, x-pad)
                    y1  = max(0, y-pad)
                    x2  = min(frame.shape[1], x+w+pad)
                    y2  = min(frame.shape[0], y+h+pad)
                    crop = frame[y1:y2, x1:x2]
                    if crop.size > 0 and crop.shape[0] > 10 and crop.shape[1] > 30:
                        # Upscale the crop for better OCR
                        crop_up = cv2.resize(crop, (crop.shape[1]*3, crop.shape[0]*3),
                                             interpolation=cv2.INTER_CUBIC)
                        regions.append(('plate_contour', crop_up))
                        regions.append(('plate_contour_orig', crop))
    except Exception as e:
        pass

    # Bottom third of frame (plates usually there)
    h = frame.shape[0]
    regions.append(('bottom_third', frame[h*2//3:, :]))

    # Bottom half
    regions.append(('bottom_half', frame[h//2:, :]))

    # Full frame fallback
    regions.append(('full_frame', frame))

    return regions


# ════════════════════════════════
#  RUN OCR
# ════════════════════════════════
def run_ocr(image):
    """Run EasyOCR on numpy array. Returns list of (text, confidence)."""
    try:
        results = reader.readtext(
            image,
            detail=1,
            paragraph=False,
            allowlist='ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789',
            min_size=8,
            text_threshold=0.4,   # lower = catches more
            low_text=0.2,
            link_threshold=0.4,
            width_ths=0.8,
            batch_size=1
        )
        return [(text.upper().strip(), conf)
                for (_, text, conf) in results
                if text.strip()]
    except:
        return []


# ════════════════════════════════
#  MAIN: READ PLATE FROM FRAME
# ════════════════════════════════
def read_plate_from_frame(frame):
    """
    Main ANPR function.
    Input  : OpenCV BGR frame
    Output : { plate_number, confidence, success, all_candidates, error }
    """
    all_found  = {}   # plate → best confidence
    best_plate = None
    best_conf  = 0.0

    preprocessed = preprocess_for_ocr(frame)
    regions      = find_plate_regions(frame)

    for prep_name, prep_img in preprocessed:
        for reg_name, reg_img in regions:

            # Use region image (not preprocessed) for contour crops
            # Use preprocessed image for full frame / bottom sections
            ocr_img = reg_img if 'contour' in reg_name else prep_img

            ocr_results = run_ocr(ocr_img)
            if not ocr_results:
                continue

            texts = [t for t,c in ocr_results]

            # ── Single box candidates ──
            for text, conf in ocr_results:
                # Try raw + position-fixed version
                for variant in [clean(text), fix_plate_by_position(clean(text))]:
                    valid, plate = is_valid_indian_plate(variant)
                    if valid and len(plate) >= 7:
                        if plate not in all_found or conf > all_found[plate]:
                            all_found[plate] = conf
                        if conf > best_conf:
                            best_conf  = conf
                            best_plate = plate

            # ── Combined adjacent boxes (plate split across 2 boxes) ──
            for i in range(len(texts)):
                for j in range(i+2, min(i+5, len(texts)+1)):
                    combined = clean(''.join(texts[i:j]))
                    for variant in [combined, fix_plate_by_position(combined)]:
                        valid, plate = is_valid_indian_plate(variant)
                        if valid and len(plate) >= 7:
                            conf = 0.65
                            if plate not in all_found or conf > all_found[plate]:
                                all_found[plate] = conf
                            if conf > best_conf:
                                best_conf  = conf
                                best_plate = plate

    # ── Sort candidates by confidence ──
    candidates = sorted(
        [{'plate': p, 'confidence': round(c,3)} for p,c in all_found.items()],
        key=lambda x: x['confidence'], reverse=True
    )

    # ── Pick best candidate that starts with a known state code ──
    for cand in candidates:
        state = cand['plate'][:2]
        if state in INDIAN_STATE_CODES:
            best_plate = cand['plate']
            best_conf  = cand['confidence']
            break

    print(f"[ANPR] Best: {best_plate} | Conf: {best_conf:.2f} | All: {[c['plate'] for c in candidates[:5]]}")

    return {
        'success':        best_plate is not None,
        'plate_number':   best_plate,
        'confidence':     round(best_conf, 3),
        'all_candidates': candidates[:5],
        'error':          None if best_plate else 'No valid plate detected'
    }


def read_plate_from_image(image_path):
    """Read plate from image file path."""
    frame = cv2.imread(image_path)
    if frame is None:
        return {'success': False, 'plate_number': None, 'confidence': 0,
                'all_candidates': [], 'error': 'Cannot read image file'}
    return read_plate_from_frame(frame)


# ════════════════════════════════
#  TIMESTAMP OVERLAY
# ════════════════════════════════
def add_timestamp_overlay(image, plate_number=None, owner_name=None, status='Entry'):
    """Add date, time, plate, owner and status overlay on captured image."""
    from datetime import datetime
    img  = image.copy()
    h, w = img.shape[:2]

    # Status color
    color_map = {
        'Entry':         (34,  139, 34),
        'Visitor Entry': (180, 120, 0),
        'Exit':          (0,   60,  180),
        'Blacklisted':   (0,   0,   200),
    }
    status_color = color_map.get(status, (80, 80, 80))

    # Top bar
    top_h    = 42
    overlay  = img.copy()
    cv2.rectangle(overlay, (0,0), (w, top_h), status_color, -1)
    cv2.addWeighted(overlay, 0.82, img, 0.18, 0, img)

    # Bottom bar
    bot_h    = 82
    overlay2 = img.copy()
    cv2.rectangle(overlay2, (0, h-bot_h), (w, h), (0,0,0), -1)
    cv2.addWeighted(overlay2, 0.75, img, 0.25, 0, img)

    now      = datetime.now()
    date_str = now.strftime('%d %b %Y')
    time_str = now.strftime('%I:%M:%S %p')

    font_bold  = cv2.FONT_HERSHEY_DUPLEX
    font_plain = cv2.FONT_HERSHEY_SIMPLEX

    # Top bar text
    cv2.putText(img,
        f"  {status.upper()}  |  {date_str}  |  {time_str}",
        (8, 28), font_bold, 0.7, (255,255,255), 1, cv2.LINE_AA)

    y_base = h - bot_h + 26

    # Plate number
    if plate_number:
        cv2.putText(img, 'PLATE:', (10, y_base),
                    font_plain, 0.48, (160,200,255), 1, cv2.LINE_AA)
        cv2.putText(img, plate_number, (75, y_base),
                    font_bold, 1.1, (255,255,80), 2, cv2.LINE_AA)

    # Owner name
    if owner_name:
        cv2.putText(img, f'OWNER: {owner_name}', (10, y_base+32),
                    font_plain, 0.52, (210,210,210), 1, cv2.LINE_AA)

    # Watermark
    wm      = 'Vehicle Entry System | ANPR'
    wm_size = cv2.getTextSize(wm, font_plain, 0.42, 1)[0]
    cv2.putText(img, wm, (w - wm_size[0] - 10, h-8),
                font_plain, 0.42, (100,100,100), 1, cv2.LINE_AA)

    # Border
    border_col = (0,255,0) if status=='Entry' else (0,100,255) if status=='Exit' else (80,80,80)
    cv2.rectangle(img, (2, top_h+2), (w-2, h-bot_h-2), border_col, 2)

    return img


# ════════════════════════════════
#  LIVE TEST
# ════════════════════════════════
if __name__ == '__main__':
    import sys
    if len(sys.argv) > 1:
        r = read_plate_from_image(sys.argv[1])
        print(f"Plate:      {r['plate_number']}")
        print(f"Confidence: {r['confidence']}")
        print(f"Candidates: {r['all_candidates']}")
    else:
        print("Opening camera... S=Scan  Q=Quit")
        cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        for _ in range(5): cap.grab()

        last = None
        while True:
            cap.grab()
            ret, frame = cap.retrieve()
            if not ret: continue

            disp = frame.copy()
            cv2.putText(disp, "S=Scan  Q=Quit", (10,30),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0,255,0), 2)
            if last:
                col = (0,255,100) if last['success'] else (0,100,255)
                txt = f"PLATE: {last['plate_number']} ({int((last['confidence'] or 0)*100)}%)" \
                      if last['success'] else f"NOT FOUND"
                cv2.putText(disp, txt, (10,70),
                            cv2.FONT_HERSHEY_DUPLEX, 0.9, col, 2)
                for idx,c in enumerate(last.get('all_candidates',[])[:3]):
                    cv2.putText(disp,
                        f"  Alt{idx+1}: {c['plate']} ({int(c['confidence']*100)}%)",
                        (10, 110+idx*28), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200,200,0), 1)

            cv2.imshow('ANPR Test — S=Scan  Q=Quit', disp)
            key = cv2.waitKey(1) & 0xFF
            if key == ord('q'): break
            elif key == ord('s'):
                print("Scanning...")
                last = read_plate_from_frame(frame)
                print(f"  Plate:      {last['plate_number']}")
                print(f"  Confidence: {last['confidence']}")
                print(f"  Candidates: {last['all_candidates']}")
                print("-"*40)

        cap.release()
        cv2.destroyAllWindows()
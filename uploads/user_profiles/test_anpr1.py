# test_anpr.py — run this directly to test ANPR
# Usage: python test_anpr.py
# It will open camera and show what it detects

import cv2
import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from anpr_engine import read_plate_from_frame, add_timestamp_overlay

print("=" * 50)
print("ANPR TEST — Press Q to quit, S to scan current frame")
print("=" * 50)

cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
if not cap.isOpened():
    cap = cv2.VideoCapture(0)

if not cap.isOpened():
    print("ERROR: Cannot open camera!")
    exit()

cap.set(cv2.CAP_PROP_FRAME_WIDTH,  1280)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
cap.set(cv2.CAP_PROP_BUFFERSIZE,   1)

# Flush buffer
for _ in range(5):
    cap.grab()

print("Camera opened. Show number plate to camera...")
print("Press S = Scan  |  Q = Quit")

last_result = None

while True:
    cap.grab()
    ret, frame = cap.retrieve()
    if not ret:
        continue

    display = frame.copy()

    # Show instructions
    cv2.putText(display, "Press S to SCAN plate | Q to QUIT",
                (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)

    # Show last result
    if last_result:
        if last_result['success']:
            txt   = f"DETECTED: {last_result['plate_number']}  ({int(last_result['confidence']*100)}%)"
            color = (0, 255, 100)
        else:
            txt   = f"NOT DETECTED: {last_result['error']}"
            color = (0, 100, 255)
        cv2.putText(display, txt, (10, 70),
                    cv2.FONT_HERSHEY_DUPLEX, 0.9, color, 2)

    cv2.imshow('ANPR Test — Press S to Scan, Q to Quit', display)

    key = cv2.waitKey(1) & 0xFF

    if key == ord('q') or key == 27:
        break

    elif key == ord('s'):
        print("\nScanning frame...")
        result = read_plate_from_frame(frame)
        last_result = result
        print(f"  Success:     {result['success']}")
        print(f"  Plate:       {result['plate_number']}")
        print(f"  Confidence:  {result['confidence']}")
        print(f"  Candidates:  {result['all_candidates']}")
        print(f"  Error:       {result['error']}")
        print("-" * 40)

cap.release()
cv2.destroyAllWindows()
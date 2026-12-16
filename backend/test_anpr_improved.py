# test_anpr.py
# ANPR V5 accuracy test.
# S = scan | Q/ESC = quit

import cv2
import time

from anpr_engine_improved import read_plate_from_frame


print("=" * 70)
print("COLLEGE GATE ANPR V5 - ACCURATE OCR")
print("S = SCAN VEHICLE | Q / ESC = QUIT")
print("=" * 70)


cap = cv2.VideoCapture(
    0,
    cv2.CAP_DSHOW
)

if not cap.isOpened():
    cap = cv2.VideoCapture(0)

if not cap.isOpened():
    print("ERROR: Cannot open camera!")
    raise SystemExit


cap.set(
    cv2.CAP_PROP_FRAME_WIDTH,
    1280
)

cap.set(
    cv2.CAP_PROP_FRAME_HEIGHT,
    720
)

cap.set(
    cv2.CAP_PROP_BUFFERSIZE,
    1
)


for _ in range(3):
    cap.grab()


last = None
debug_bbox = None


while True:

    cap.grab()

    ret, frame = cap.retrieve()

    if not ret:
        continue

    display = frame.copy()

    if debug_bbox:

        x1, y1, x2, y2 = debug_bbox

        cv2.rectangle(
            display,
            (x1, y1),
            (x2, y2),
            (0, 255, 0),
            3
        )

        cv2.putText(
            display,
            "PLATE OCR REGION",
            (
                max(5, x1),
                max(55, y1 - 10)
            ),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.60,
            (0, 255, 0),
            2,
            cv2.LINE_AA
        )


    cv2.putText(
        display,
        "S = SCAN VEHICLE | Q = QUIT",
        (10, 30),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.72,
        (0, 255, 0),
        2,
        cv2.LINE_AA
    )


    if last:

        if last["success"]:

            text = (
                f"PLATE: "
                f"{last['plate_number']} "
                f"("
                f"{int(last['confidence'] * 100)}%"
                f")"
            )

            color = (0, 255, 100)

        else:

            text = "PLATE NOT CONFIRMED"
            color = (0, 100, 255)


        cv2.putText(
            display,
            text,
            (10, 70),
            cv2.FONT_HERSHEY_DUPLEX,
            0.85,
            color,
            2,
            cv2.LINE_AA
        )


    cv2.imshow(
        "College Gate ANPR V5",
        display
    )


    key = cv2.waitKey(1) & 0xFF


    if key in (
        ord("q"),
        27
    ):
        break


    if key == ord("s"):

        print(
            "\n[ANPR] Scanning..."
        )

        start = time.perf_counter()

        cap.grab()

        ok, scan_frame = cap.retrieve()

        if not ok:
            print(
                "[ANPR] Could not capture frame."
            )
            continue

        result = read_plate_from_frame(
            scan_frame
        )

        elapsed = (
            time.perf_counter()
            - start
        )

        last = result

        debug_bbox = result.get(
            "debug_bbox"
        )

        print(
            f"Time:        {elapsed:.2f} sec"
        )

        print(
            f"Success:     {result['success']}"
        )

        print(
            f"Plate:       {result['plate_number']}"
        )

        print(
            f"Confidence:  {result['confidence']}"
        )

        print(
            f"Candidates:  {result['all_candidates']}"
        )

        print(
            f"BBox:        {result.get('debug_bbox')}"
        )

        print(
            f"Error:       {result['error']}"
        )

        print(
            "-" * 60
        )


cap.release()
cv2.destroyAllWindows()

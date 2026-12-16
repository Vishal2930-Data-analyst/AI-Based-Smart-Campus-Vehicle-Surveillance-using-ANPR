# save as check_cameras.py in backend folder
import cv2

print("Checking available cameras...")
for i in range(4):
    cap = cv2.VideoCapture(i, cv2.CAP_DSHOW)
    if cap.isOpened():
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        print(f"  Camera {i}: FOUND — {w}x{h}")
        cap.release()
    else:
        print(f"  Camera {i}: Not available")

print("\nDone. Use the index of your USB camera.")
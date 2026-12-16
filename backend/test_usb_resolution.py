# save as test_usb_resolution.py
import cv2

print("Testing USB Camera (index 1) resolutions...")
cap = cv2.VideoCapture(1, cv2.CAP_DSHOW)

resolutions = [
    (1920, 1080),
    (1280, 720),
    (1024, 768),
    (800, 600),
    (640, 480),
]

for w, h in resolutions:
    cap.set(cv2.CAP_PROP_FRAME_WIDTH,  w)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
    actual_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    actual_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    supported = "✅ SUPPORTED" if actual_w == w and actual_h == h else f"❌ Got {actual_w}x{actual_h}"
    print(f"  {w}x{h} → {supported}")

cap.release()
print("\nUse the highest SUPPORTED resolution above.")
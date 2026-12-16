# save as identify_cameras.py in backend folder
import cv2

print("Opening Camera 0 for 5 seconds... check which one opens")
cap0 = cv2.VideoCapture(0, cv2.CAP_DSHOW)
if cap0.isOpened():
    for _ in range(5):
        cap0.grab()
    ret, frame = cap0.retrieve()
    if ret:
        cv2.imshow("Camera 0 - Is this laptop or USB?", frame)
        cv2.waitKey(3000)
    cap0.release()
    cv2.destroyAllWindows()

print("Opening Camera 1 for 5 seconds... check which one opens")
cap1 = cv2.VideoCapture(1, cv2.CAP_DSHOW)
if cap1.isOpened():
    for _ in range(5):
        cap1.grab()
    ret, frame = cap1.retrieve()
    if ret:
        cv2.imshow("Camera 1 - Is this laptop or USB?", frame)
        cv2.waitKey(3000)
    cap1.release()
    cv2.destroyAllWindows()

print("Done - which window showed your USB camera view?")
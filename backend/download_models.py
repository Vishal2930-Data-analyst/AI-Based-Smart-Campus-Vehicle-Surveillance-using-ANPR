# download_models.py
# Run once to download all required models
# python download_models.py

import os
import urllib.request

print("Creating models directory...")
os.makedirs('models', exist_ok=True)

# ── Model 1: YOLOv8n for vehicle detection (COCO pretrained) ──
# This detects cars, bikes, trucks from 15m away
print("\n[1/2] Downloading YOLOv8n vehicle detector...")
from ultralytics import YOLO
vehicle_model = YOLO('yolov8n.pt')  # downloads automatically ~6MB
vehicle_model.save('models/vehicle_detector.pt')
print("     ✅ Vehicle detector saved to models/vehicle_detector.pt")

# ── Model 2: License Plate Detector ──
# Pretrained on Indian + global plates
# We use the best free Indian plate detector from ultralytics hub
print("\n[2/2] Downloading License Plate Detector...")
plate_model = YOLO('https://github.com/Muhammad-Zeerak-Khan/Automatic-License-Plate-Recognition-using-YOLOv8/raw/main/license_plate_detector.pt')
plate_model.save('models/plate_detector.pt')
print("     ✅ Plate detector saved to models/plate_detector.pt")

print("\n✅ All models downloaded successfully!")
print("   models/vehicle_detector.pt")
print("   models/plate_detector.pt")
# AI-Based Smart Campus Vehicle Surveillance and Access Control System using ANPR

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-Backend-000000?logo=flask&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-Database-4479A1?logo=mysql&logoColor=white)
![Bootstrap](https://img.shields.io/badge/Bootstrap-5.3-7952B3?logo=bootstrap&logoColor=white)
![ONNX Runtime](https://img.shields.io/badge/ONNX%20Runtime-CPU-005CED)
![License](https://img.shields.io/badge/License-MIT-green)

A web-based campus security system that uses **Automatic Number Plate Recognition (ANPR)** to replace the manual gate register. It records vehicle entry and exit automatically, separates registered, visitor, blacklisted and unregistered vehicles, raises security alerts, and provides a dashboard with analytics and PDF/Excel reports.

> **MCA Capstone Project** | Department of Computer Applications, St. John College of Engineering and Management, Palghar

---

## Table of Contents
- [Screenshots](#screenshots)
- [Features](#features)
- [Tech Stack](#tech-stack)
- [System Architecture](#system-architecture)
- [ANPR Pipeline](#anpr-pipeline)
- [Database Design](#database-design)
- [REST API](#rest-api)
- [Installation and Setup](#installation-and-setup)
- [Usage](#usage)
- [Project Structure](#project-structure)
- [Testing](#testing)
- [Results](#results)
- [Future Scope](#future-scope)
- [Team](#team)
- [License](#license)

---

## Screenshots

| | |
|---|---|
| **Login**<br>![Login](screenshots/01_Login.png) | **Dashboard**<br>![Dashboard](screenshots/02_Dashboard.png) |
| **Add Vehicle**<br>![Add Vehicle](screenshots/03_Add_Vehicle.png) | **Vehicles**<br>![Vehicles](screenshots/04_Vehicles.png) |
| **Visitors**<br>![Visitors](screenshots/05_Visitors.png) | **Entry / Exit Records**<br>![Entry Exit Records](screenshots/06_Entry_Exit_Records.png) |
| **Reports**<br>![Reports](screenshots/07_Reports.png) | **Analytics**<br>![Analytics](screenshots/08_Analytics.png) |
| **Blacklisted Vehicles**<br>![Blacklisted Vehicles](screenshots/09_Blacklisted_Vehicles.png) | **Notifications**<br>![Notifications](screenshots/10_Notifications.png) |
| **Settings**<br>![Settings](screenshots/11_Settings.png) | **Users**<br>![Users](screenshots/12_Users.png) |

---

## Features

**Vehicle monitoring**
- Real-time vehicle and number plate detection from a live camera feed
- Automatic **ENTRY / EXIT** marking with time, stay duration and a snapshot
- Multi-frame plate voting: a plate is confirmed only after repeated matches, which prevents duplicate and false alerts
- Validation of Indian plate formats (state codes, BH series, two-row bike plates) with automatic correction of common OCR confusions such as O/0 and I/1

**Access control**
- Separate handling of **registered**, **visitor**, **blacklisted** and **unregistered** vehicles
- Blacklisted vehicles are refused and raise a high-priority alert
- One-click visitor registration for unknown plates, with exit marking

**Management dashboard**
- Live counts: vehicles today, visitors, vehicles inside, vehicles exited
- Vehicle registry with owner, role, department and vehicle details
- Searchable and filterable entry/exit records with snapshots
- Analytics: entry/exit trend, vehicle type distribution, department-wise movement, peak hours
- Notifications with priority, read/unread status and archive
- Role-based user management and system settings
- **Export to PDF and Excel**

---

## Tech Stack

| Layer | Technology |
|---|---|
| Language | Python 3, JavaScript |
| Backend | Flask, Flask-CORS |
| Database | MySQL (`mysql-connector-python`) |
| Frontend | HTML5, CSS3, Bootstrap 5.3, Bootstrap Icons, Chart.js |
| Vehicle detection | RF-DETR Nano (COCO) |
| Plate detection | YOLOv9-Tiny (384 px) |
| Plate OCR | CCT-XS v2 |
| AI runtime | ONNX Runtime (CPU), OpenCV |
| Reports | FPDF (PDF), OpenPyXL (Excel) |

---

## System Architecture

```
 Camera / Video / Photo
          |
          v
 +----------------------+      +--------------------------+
 |   ANPR AI ENGINE     |      |      FLASK BACKEND       |
 |  Vehicle detection   | ---> |  REST APIs, gate logic,  |
 |  Plate detection     |      |  reports, notifications  |
 |  OCR + validation    |      +------------+-------------+
 |  Multi-frame voting  |                   |
 +----------------------+                   v
                                  +--------------------+
                                  |   MySQL DATABASE   |
                                  +---------+----------+
                                            |
                                            v
                                  +--------------------+
                                  |   WEB DASHBOARD    |
                                  | Bootstrap + Chart.js|
                                  +--------------------+
```

Layers: **Input** (camera) -> **AI engine** (detect, read, validate) -> **Application layer** (Flask) -> **Data layer** (MySQL) -> **Presentation layer** (web dashboard).

---

## ANPR Pipeline

1. **Capture** a frame from the camera, video or an uploaded photo (OpenCV).
2. **Detect vehicles** (car, motorcycle, bus, truck) with RF-DETR Nano.
3. **Detect the number plate** inside each vehicle region with YOLOv9-Tiny.
4. **Read the plate** with the CCT-XS OCR model (up to 10 characters).
5. **Validate** the text against Indian plate formats and correct common OCR errors.
6. **Confirm** the plate using multi-frame voting.
7. **Check the database**, then mark ENTRY/EXIT, allow a visitor, or refuse and alert for a blacklisted vehicle.

All models run through **ONNX Runtime on a normal CPU**, so no GPU is required. In our tests the pipeline took about **45 ms per frame** for plate detection plus OCR.

> The ANPR engine code and ONNX model files belong in the `ai_engine/` folder. Large model files (over 100 MB) should not be committed to GitHub. Download them separately and place them in `ai_engine/models/`.

---

## Database Design

Database name: `Project_Sem3`

| Table | Purpose |
|---|---|
| `users` | Admin and operator accounts |
| `departments` | Departments / classes |
| `vehicles` | Registered vehicles with owner details |
| `entry_exit_logs` | Every entry and exit event with duration |
| `visitors` | Visitor vehicles with purpose and person to meet |
| `blacklisted_vehicles` | Vehicles that must be refused |
| `notifications` | Alerts and system messages |
| `generated_reports` | History of exported reports |
| `settings` | System configuration |

The schema and sample data are in [`database/Project Database.sql`](database/Project%20Database.sql).

---

## REST API

Base URL: `http://127.0.0.1:5000`

| Area | Endpoint | Methods |
|---|---|---|
| Auth | `/api/login` | POST |
| Dashboard | `/api/dashboard` | GET |
| Vehicles | `/api/vehicles`, `/api/add-vehicle`, `/api/vehicles/<id>` | GET, POST, DELETE |
| Visitors | `/api/visitors`, `/api/visitors/<id>/exit` | GET, POST, PATCH |
| Records | `/api/entry-exit-records` | GET |
| Blacklist | `/api/blacklisted`, `/api/blacklisted/<id>` | GET, POST, DELETE |
| Analytics | `/api/analytics` | GET |
| Notifications | `/api/notifications`, `/api/notifications/<id>/read`, `/api/notifications/read-all`, `/api/notifications/topbar` | GET, PATCH, DELETE |
| Users | `/api/users`, `/api/users/<id>`, `/api/users/<id>/upload-image` | GET, POST, PUT, DELETE |
| Settings | `/api/settings` | GET, POST |
| Departments | `/api/departments` | GET |
| Reports | `/api/export/pdf`, `/api/export/excel` | GET |
| Files | `/uploads/<path>` | GET |

---

## Installation and Setup

### Prerequisites
- Python 3.10 or newer
- MySQL Server 8.x (or MariaDB 10.x)
- Git

### 1. Clone the repository
```bash
git clone https://github.com/YOUR-USERNAME/YOUR-REPO-NAME.git
cd YOUR-REPO-NAME
```

### 2. Create the database
```bash
mysql -u root -p < "database/Project Database.sql"
```
This creates the `Project_Sem3` database, all tables and the sample data.

### 3. Configure the database connection
Open `backend/config/database.py` and set your MySQL details:
```python
host="127.0.0.1"
port=3306
user="root"
password="YOUR_MYSQL_PASSWORD"
database="Project_Sem3"
```

### 4. Install the Python packages
```bash
cd backend
python -m venv venv

# Windows
venv\Scripts\activate
# Linux / macOS
source venv/bin/activate

pip install flask flask-cors mysql-connector-python fpdf openpyxl
```

### 5. Start the backend
```bash
python app.py
```
The API runs at `http://127.0.0.1:5000`.

### 6. Start the frontend
Open a second terminal:
```bash
cd frontend
python -m http.server 8000
```
Then open **http://127.0.0.1:8000/login.html** in your browser.

---

## Usage

1. Sign in with the admin account created by the sample data in `database/Project Database.sql`. Change that password after the first login.
2. **Add Vehicle**: register students and staff with their vehicle details and photo.
3. **ANPR Gate / Dashboard**: start the camera. Plates are read automatically and ENTRY/EXIT is marked.
4. **Visitors**: register an unknown vehicle with one click and mark its exit later.
5. **Blacklisted Vehicles**: add vehicles that must be refused. An alert is raised when one is seen.
6. **Reports and Analytics**: filter by date, department and vehicle type, then export to PDF or Excel.

---

## Project Structure

```
.
├── ai_engine/               # ANPR models and detection code
├── assets/                  # icons, images, logo
├── backend/
│   ├── app.py               # Flask application and REST APIs
│   ├── config/
│   │   └── database.py      # MySQL connection
│   └── test_*.py            # API test scripts
├── database/
│   └── Project Database.sql # Schema and sample data
├── documentation/           # Project report and presentation
├── frontend/                # Web pages (HTML, CSS, JS)
│   ├── login.html
│   ├── dashboard.html
│   ├── add_vehicle.html
│   ├── vehicles.html
│   ├── visitors.html
│   ├── entry_exit_records.html
│   ├── reports.html
│   ├── analytics.html
│   ├── blacklisted_vehicles.html
│   ├── notifications.html
│   ├── settings.html
│   └── users.html
├── reports_storage/         # Generated reports
├── screenshots/             # Images used in this README
└── uploads/                 # Uploaded vehicle and user photos
```

---

## Testing

Manual test cases that were checked during development:

| Test case | Expected result | Result |
|---|---|---|
| Registered car in camera view | ENTRY marked with snapshot | Pass |
| Same car seen again | EXIT marked with duration | Pass |
| Car stays in front of camera | Marked only once | Pass |
| Unregistered plate | Alert raised | Pass |
| Blacklisted plate | Entry refused with high-priority alert | Pass |
| Registered visitor's car leaves | Visitor exit recorded | Pass |
| OCR text `MHI2AB1234` | Corrected to `MH12AB1234` | Pass |
| No camera connected | Clear error, no crash | Pass |
| Export entry/exit report | PDF / Excel downloaded | Pass |

Backend API test scripts are in `backend/test_*.py`.

---

## Results

- Reads Indian plates correctly from live footage and photos, with OCR confidence between 0.95 and 0.99 on the test images.
- Runs on a normal **CPU with no GPU**: about 45 ms per frame for plate detection plus OCR.
- No false alerts after multi-frame plate tracking was added. Before it, one vehicle could trigger an extra false alert.
- Complete web application: 12 pages and 30 REST endpoints in this repository.

---

## Supported Sustainable Development Goals

- **SDG 9**: Industry, Innovation and Infrastructure
- **SDG 11**: Sustainable Cities and Communities
- **SDG 12**: Responsible Consumption and Production
- **SDG 16**: Peace, Justice and Strong Institutions

---

## Future Scope

- Automatic boom-barrier control (Arduino / Raspberry Pi)
- Night-vision / IR cameras and support for multiple gates on one dashboard
- SMS, e-mail and WhatsApp alerts, and a mobile app for staff and students
- Fine-tuning the OCR model on a larger Indian number plate dataset
- Parking-slot monitoring
- Password hashing and role-based authentication hardening before production use

---

## Team

| Name | Role |
|---|---|
| **Vishal Borse** | Team member |
| **Jay Gajjar** | Team member |
| **Raman Jyoti** | Team member |
| **Shruti Shinde** | Team member |

**Project guide:** Ms. Rinkal Patil
**Institute:** St. John College of Engineering and Management, Palghar
**Department:** Department of Computer Applications (MCA)

---

## License

This project is licensed under the MIT License. See the [LICENSE](LICENSE) file for details.

---

If you find this project useful, please give it a star.

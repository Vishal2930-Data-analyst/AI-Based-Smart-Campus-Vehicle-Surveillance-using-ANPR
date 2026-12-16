Create Database Project_Sem3;
use Project_Sem3;

CREATE TABLE departments (
    department_id INT AUTO_INCREMENT PRIMARY KEY,
    department_name VARCHAR(100) NOT NULL,
    status ENUM('Active','Inactive') DEFAULT 'Active',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO departments (department_name, status) VALUES
('Computer Engineering', 'Active'),
('Information Technology', 'Active'),
('Mechanical Engineering', 'Active'),
('Electronics Engineering', 'Active'),
('Civil Engineering', 'Active'),
('Administration', 'Active'),
('Computer Application','Active');
Select * from departments;

CREATE TABLE users (
    user_id INT AUTO_INCREMENT PRIMARY KEY,
    full_name VARCHAR(100) NOT NULL,
    email VARCHAR(100) UNIQUE NOT NULL,
    password VARCHAR(255) NOT NULL,
    role ENUM('Super Admin','Admin','Security Guard'),
    mobile VARCHAR(15),
    profile_image VARCHAR(255),
    status ENUM('Active','Inactive') DEFAULT 'Active',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO users
(full_name, email, password, role, mobile, profile_image, status)
VALUES
(
    'Vishal Borse',
    'vishalborse8881@gmail.com',
    '8881',
    'Super Admin',
    '9373918881',
    'Image',
    'Active'
);

ALTER TABLE users ADD COLUMN last_login DATETIME;
ALTER TABLE users ADD COLUMN department_id INT;
UPDATE users SET department_id = '7' WHERE user_id = '1';
Select * from users;


CREATE TABLE vehicles (
    vehicle_id INT AUTO_INCREMENT PRIMARY KEY,
    vehicle_number VARCHAR(20) UNIQUE NOT NULL,
    owner_name VARCHAR(100) NOT NULL,
    identity_number VARCHAR(50) NOT NULL,
    role ENUM('Student','Staff') NOT NULL,
    mobile_no VARCHAR(15) NOT NULL,
    email VARCHAR(100),
    department_id INT,
    address TEXT,
    vehicle_type ENUM(
        'Bike',
        'Car',
        'Scooter',
        'Other'
    ) NOT NULL,
    vehicle_brand VARCHAR(50),
    model VARCHAR(50),
    color VARCHAR(30),
    fuel_type ENUM(
        'Petrol',
        'Diesel',
        'Electric',
        'CNG',
        'Hybrid',
        'Other'
    ),
    vehicle_image VARCHAR(255),
    status ENUM(
        'Active',
        'Inactive'
    ) DEFAULT 'Active',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (department_id)
    REFERENCES departments(department_id)

);
INSERT INTO vehicles (vehicle_number, owner_name, identity_number, role, mobile_no, email, department_id, address, vehicle_type, vehicle_brand, model, color, fuel_type, status) VALUES
('MH12AB1234', 'Rahul Sharma', '21CE045', 'Student', '9876543210', 'rahulsharma@gmail.com', 1, 'Pune, Maharashtra', 'Car', 'Toyota', 'Innova Crysta', 'White', 'Diesel', 'Active'),
('MH12CD5678', 'Priya Patel', 'ST1023', 'Staff', '8765432109', 'priyapatel@college.edu', 2, 'Mumbai, Maharashtra', 'Scooter', 'Honda', 'Activa 6G', 'Black', 'Petrol', 'Active'),
('MH12EF9012', 'Amit Singh', '22ME033', 'Student', '9022334455', 'amitsingh@gmail.com', 3, 'Nashik, Maharashtra', 'Car', 'Maruti Suzuki', 'Swift VXI', 'Red', 'Petrol', 'Active'),
('MH12GH3456', 'Sneha Verma', '21EC078', 'Student', '9028765432', 'sneha.verma@gmail.com', 4, 'Pune, Maharashtra', 'Scooter', 'TVS', 'Jupiter ZX', 'Blue', 'Petrol', 'Active'),
('MH12IJ7890', 'Vikram Mehta', 'ST1056', 'Staff', '9988776655', 'vikrammehta@office.com', 5, 'Nagpur, Maharashtra', 'Car', 'Hyundai', 'i20 Sportz', 'Silver', 'Petrol', 'Active');
Select * from vehicles;
DESCRIBE vehicles;
SELECT * FROM vehicles WHERE vehicle_id = 6;

CREATE TABLE entry_exit_logs (
    log_id INT AUTO_INCREMENT PRIMARY KEY,
    vehicle_id INT NOT NULL,
    vehicle_number VARCHAR(20) NOT NULL,
    owner_name VARCHAR(100) NOT NULL,
    identity_number VARCHAR(50),
    mobile_no VARCHAR(15),
    role ENUM('Student','Staff'),
    department_id INT,
    vehicle_type VARCHAR(30),
    entry_time DATETIME NOT NULL,
    exit_time DATETIME NULL,
    duration VARCHAR(50),
    entry_image VARCHAR(255),
    exit_image VARCHAR(255),
    status ENUM('Inside','Exited') DEFAULT 'Inside',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (vehicle_id)
    REFERENCES vehicles(vehicle_id),
    FOREIGN KEY (department_id)
    REFERENCES departments(department_id)
);
INSERT INTO entry_exit_logs (vehicle_id, vehicle_number, owner_name, identity_number, mobile_no, role, department_id, vehicle_type, entry_time, exit_time, duration, status) VALUES
(1, 'MH12AB1234', 'Rahul Sharma', '21CE045', '9876543210', 'Student', 1, 'Car', NOW() - INTERVAL 3 HOUR, NULL, NULL, 'Inside'),
(2, 'MH12CD5678', 'Priya Patel', 'ST1023', '8765432109', 'Staff', 2, 'Scooter', NOW() - INTERVAL 4 HOUR, NULL, NULL, 'Inside'),
(3, 'MH12EF9012', 'Amit Singh', '22ME033', '9022334455', 'Student', 3, 'Car', NOW() - INTERVAL 5 HOUR, NOW() - INTERVAL 2 HOUR, '03:00:00', 'Exited'),
(4, 'MH12GH3456', 'Sneha Verma', '21EC078', '9028765432', 'Student', 4, 'Scooter', NOW() - INTERVAL 6 HOUR, NULL, NULL, 'Inside'),
(5, 'MH12IJ7890', 'Vikram Mehta', 'ST1056', '9988776655', 'Staff', 5, 'Car', NOW() - INTERVAL 7 HOUR, NOW() - INTERVAL 1 HOUR, '06:00:00', 'Exited');
select * from entry_exit_logs;

CREATE TABLE visitors (
    visitor_id INT AUTO_INCREMENT PRIMARY KEY,
    visitor_name VARCHAR(100) NOT NULL,
    mobile_no VARCHAR(15) NOT NULL,
    vehicle_number VARCHAR(20) NOT NULL,
    vehicle_type ENUM(
        'Bike',
        'Car',
        'Scooter',
        'Other'
    ),
    purpose VARCHAR(255),
    person_to_meet VARCHAR(100),
    department_id INT,
    address TEXT,
    entry_time DATETIME NOT NULL,
    exit_time DATETIME NULL,
    duration VARCHAR(50),
    entry_image VARCHAR(255),
    exit_image VARCHAR(255),
    status ENUM(
        'Inside',
        'Exited'
    ) DEFAULT 'Inside',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (department_id)
    REFERENCES departments(department_id)
);
INSERT INTO visitors (visitor_name, mobile_no, vehicle_number, vehicle_type, purpose, person_to_meet, department_id, address, entry_time, exit_time, status) VALUES
('Vikrant Singh', '9876543210', 'MH12AB1234', 'Car', 'Official Meeting', 'Rahul Sharma', 1, 'Pune', NOW() - INTERVAL 2 HOUR, NOW() - INTERVAL 1 HOUR, 'Exited'),
('Neha Patel', '8765432109', 'MH12CD5678', 'Car', 'Vendor Visit', 'Priya Patel', 2, 'Mumbai', NOW() - INTERVAL 3 HOUR, NULL, 'Inside');
Select * from visitors;

CREATE TABLE blacklisted_vehicles (
    blacklist_id INT AUTO_INCREMENT PRIMARY KEY,
    vehicle_number VARCHAR(20) UNIQUE NOT NULL,
    owner_name VARCHAR(100),
    mobile_no VARCHAR(15),
    reason TEXT NOT NULL,
    blacklisted_by INT,
    blacklist_date DATETIME DEFAULT CURRENT_TIMESTAMP,
    vehicle_image VARCHAR(255),
    status ENUM(
        'Active',
        'Removed'
    ) DEFAULT 'Active',
    remarks TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (blacklisted_by)
    REFERENCES users(user_id)
);

CREATE TABLE notifications (
    notification_id INT AUTO_INCREMENT PRIMARY KEY,
    title VARCHAR(255) NOT NULL,
    message TEXT NOT NULL,
    notification_type ENUM(
        'Entry',
        'Exit',
        'Visitor',
        'Blacklist',
        'System',
        'Alert',
        'Info'
    ) NOT NULL,
    related_vehicle_number VARCHAR(20),
    is_read BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

ALTER TABLE notifications
ADD COLUMN priority ENUM('Low','Medium','High') DEFAULT 'Low',
ADD COLUMN status ENUM('Read','Unread') DEFAULT 'Unread';
INSERT INTO notifications (title, message, notification_type, priority, status, created_at) VALUES
('New Vehicle Entry',         'Vehicle MH48DB7756 entered through Main Gate',                    'Entry',   'Medium', 'Unread', NOW() - INTERVAL 10 MINUTE),
('Blacklisted Vehicle Alert', 'Blacklisted vehicle MH12EF9012 attempted entry at Main Gate',     'Alert',   'High',   'Unread', NOW() - INTERVAL 25 MINUTE),
('New Visitor Registered',    'Visitor Vikrant Singh registered for Official Meeting',            'Visitor', 'Low',    'Unread', NOW() - INTERVAL 1 HOUR),
('Vehicle Exit',              'Vehicle MH12CD5678 exited through Exit Gate',                     'Exit',    'Low',    'Read',   NOW() - INTERVAL 2 HOUR),
('System Update',             'System backup completed successfully',                             'Info',    'Low',    'Read',   NOW() - INTERVAL 3 HOUR),
('Unauthorized Access',       'Unauthorized vehicle MH12XY9999 attempted entry at Side Gate',    'Alert',   'High',   'Read',   NOW() - INTERVAL 5 HOUR);

CREATE TABLE generated_reports (
    report_id INT AUTO_INCREMENT PRIMARY KEY,
    report_name VARCHAR(255) NOT NULL,
    report_type ENUM('PDF','Excel') NOT NULL,
    report_category ENUM(
        'Vehicles',
        'Visitors',
        'EntryExit',
        'Blacklist'
    ) NOT NULL,
    generated_by INT NOT NULL,
    file_path VARCHAR(255),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (generated_by)
    REFERENCES users(user_id)
);

CREATE TABLE settings (
    setting_id INT AUTO_INCREMENT PRIMARY KEY,
    organization_name VARCHAR(255),
    organization_address TEXT,
    logo VARCHAR(255),
    contact_email VARCHAR(100),
    contact_phone VARCHAR(20),
    sms_notifications BOOLEAN DEFAULT TRUE,
    email_notifications BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    ON UPDATE CURRENT_TIMESTAMP
);
ALTER TABLE settings ADD COLUMN system_title VARCHAR(100);
ALTER TABLE settings ADD COLUMN timezone VARCHAR(50);
ALTER TABLE settings ADD COLUMN date_format VARCHAR(20);
ALTER TABLE settings ADD COLUMN time_format VARCHAR(20);
ALTER TABLE settings ADD COLUMN language VARCHAR(30);
select * from settings;
describe settings;
INSERT INTO settings (
  organization_name, organization_address, contact_email, contact_phone,
  system_title, timezone, date_format, time_format, language,
  sms_notifications, email_notifications, created_at, updated_at
)
SELECT
  'Your Company',
  '123, Smart Campus, Tech Park, Bangalore, Karnataka - 560100',
  'admin@yourcompany.com',
  '+91 9876543210',
  'Vehicle Entry System',
  'Asia/Kolkata',
  'DD/MM/YYYY',
  '12 Hour (AM/PM)',
  'English',
  '1', '1',
  NOW(), NOW()
WHERE NOT EXISTS (SELECT 1 FROM settings);
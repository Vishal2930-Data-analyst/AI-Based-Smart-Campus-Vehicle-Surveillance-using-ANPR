import requests

response = requests.post('http://127.0.0.1:5000/api/add-vehicle', data={
    "vehicle_number":  "MH12PQ9999",
    "owner_name":      "Test User",
    "identity_number": "TEST001",
    "role":            "Student",
    "mobile_no":       "9999999999",
    "email":           "test@test.com",
    "department_id":   "1",
    "address":         "Pune, Maharashtra",
    "vehicle_type":    "Car",
    "vehicle_brand":   "Honda",
    "model":           "City",
    "color":           "White",
    "fuel_type":       "Petrol"
})

print(response.json())
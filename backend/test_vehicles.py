# test_vehicles.py
import requests
response = requests.get('http://127.0.0.1:5000/api/vehicles')
data = response.json()
print("Stats:", data['stats'])
print("Total vehicles:", data['total'])
print("First vehicle:", data['vehicles'][0] if data['vehicles'] else 'None')
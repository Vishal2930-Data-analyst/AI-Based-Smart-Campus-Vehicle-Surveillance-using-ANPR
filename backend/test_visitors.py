# test_visitors.py
import requests
response = requests.get('http://127.0.0.1:5000/api/visitors')
data = response.json()
print("Stats:", data['stats'])
print("Total visitors:", data['total'])
print("Visitors:", data['visitors'])
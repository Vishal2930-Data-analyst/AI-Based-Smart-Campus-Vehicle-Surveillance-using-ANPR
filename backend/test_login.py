import requests

response = requests.post('http://127.0.0.1:5000/api/login', json={
    "email": "vishalborse8881@gmail.com",
    "password": "8881"
})

print(response.json())
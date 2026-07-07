import requests
import random

stations = [
    ("Connaught Place", [28.6315, 77.2167]),
    ("Karol Bagh", [28.6510, 77.1907]),
    ("Lajpat Nagar", [28.5677, 77.2433]),
    ("Dwarka", [28.5916, 77.0460]),
]

station, coords = random.choice(stations)

resp = requests.post("http://localhost:4000/incident", json={
    "station": station,
    "coordinates": coords
})

print("Sent incident:", station, coords, "->", resp.json())

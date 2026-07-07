from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.models.call import Call
from backend.app.schemas.call import CallCreate
import json

client = TestClient(app)

def test_create_call():
    response = client.post("/api/v1/calls/", json={
        "location": "123 Main St",
        "injured": 2,
        "deaths": 0,
        "fire_involved": "No",
        "vehicles_involved": 1
    })
    assert response.status_code == 201
    data = response.json()
    assert "id" in data
    assert data["location"] == "123 Main St"
    assert data["injured"] == 2

def test_get_call():
    response = client.get("/api/v1/calls/1")
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == 1

def test_get_all_calls():
    response = client.get("/api/v1/calls/")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)

def test_update_call():
    response = client.put("/api/v1/calls/1", json={
        "location": "456 Elm St",
        "injured": 3,
        "deaths": 1,
        "fire_involved": "Yes",
        "vehicles_involved": 2
    })
    assert response.status_code == 200
    data = response.json()
    assert data["location"] == "456 Elm St"
    assert data["injured"] == 3

def test_delete_call():
    response = client.delete("/api/v1/calls/1")
    assert response.status_code == 204
    response = client.get("/api/v1/calls/1")
    assert response.status_code == 404
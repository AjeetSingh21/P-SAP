from fastapi import WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi import APIRouter
from typing import List
import json

router = APIRouter()

active_connections: List[WebSocket] = []
emergency_calls = []

@router.websocket("/ws/emergency-calls")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    active_connections.append(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            await broadcast(data)
    except WebSocketDisconnect:
        active_connections.remove(websocket)

async def broadcast(message: str):
    for connection in active_connections:
        await connection.send_text(message)

def add_emergency_call(call_data: dict):
    emergency_calls.append(call_data)
    message = json.dumps(call_data)
    await broadcast(message)
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from typing import List, Dict
import json

router = APIRouter()

# Store active connections and call data
active_connections: List[WebSocket] = []
emergency_calls: Dict[str, dict] = {}

@router.websocket("/ws/emergency-calls")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    active_connections.append(websocket)
    
    try:
        while True:
            data = await websocket.receive_text()
            message = json.loads(data)
            event_id = message.get("event_id")
            
            if event_id and event_id in emergency_calls:
                await notify_clients(emergency_calls[event_id])
                
    except WebSocketDisconnect:
        active_connections.remove(websocket)

async def notify_clients(call_data: dict):
    message = json.dumps(call_data)
    for connection in active_connections:
        await connection.send_text(message)

def add_emergency_call(event_id: str, call_data: dict):
    emergency_calls[event_id] = call_data
    # Notify all connected clients about the new call
    for connection in active_connections:
        connection.send_text(json.dumps(call_data))
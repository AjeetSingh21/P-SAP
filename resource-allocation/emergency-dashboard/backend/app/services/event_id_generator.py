from uuid import uuid4

def generate_event_id():
    """Generate a unique event ID for each emergency call."""
    return str(uuid4())
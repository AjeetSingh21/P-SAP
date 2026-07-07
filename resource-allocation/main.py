import os
import threading
from uuid import uuid4
from datetime import datetime
from pathlib import Path
import traceback

import gradio as gr
import pandas as pd
from sqlalchemy import create_engine, Column, String, Integer, Text, DateTime, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship

# DB (shared with backend_api if used)
DB_URL = "sqlite:///./psap_calls.db"
engine = create_engine(DB_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()

class CallORM(Base):
    __tablename__ = "calls"
    event_id = Column(String, primary_key=True, index=True)
    caller_id = Column(String, nullable=True)
    transcript = Column(Text, nullable=False)
    status = Column(String, default="active")
    created_at = Column(DateTime, default=datetime.utcnow)
    recommendation = Column(Text, nullable=True)

class DispatchORM(Base):
    __tablename__ = "dispatches"
    id = Column(Integer, primary_key=True, index=True)
    event_id = Column(String, ForeignKey("calls.event_id"), nullable=False)
    resource = Column(String, nullable=False)
    units = Column(Integer, nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

Base.metadata.create_all(bind=engine)

# Prompt builder
def build_prompt_from_transcript(transcript: str) -> str:
    return (
        "You are a PSAP resource estimator. Based on the conversation transcript below, "
        "identify the emergency resources required and the recommended number of units to dispatch. "
        "Provide a concise bullet list with resource type and unit count.\n\n"
        "Conversation Transcript:\n"
        f"{transcript}\n\n"
        "Answer:"
    )

# Background prediction (tries to import Predict.generator)
def predict_and_store_local(event_id: str, transcript: str):
    db = SessionLocal()
    try:
        import importlib, time
        # small delay to let UI commit/display
        time.sleep(0.5)
        try:
            predict = importlib.import_module("Predict")
        except Exception as e:
            # store error
            call = db.query(CallORM).filter(CallORM.event_id == event_id).first()
            if call:
                call.recommendation = f"[PREDICT IMPORT ERROR] {e}"
                call.status = "error"
                db.add(call); db.commit()
            return

        if not hasattr(predict, "generator"):
            call = db.query(CallORM).filter(CallORM.event_id == event_id).first()
            if call:
                call.recommendation = "[PREDICT ERROR] generator not found in Predict.py"
                call.status = "error"
                db.add(call); db.commit()
            return

        prompt = build_prompt_from_transcript(transcript)
        try:
            out = predict.generator(
                prompt,
                max_new_tokens=200,
                temperature=0.3,
                top_p=0.9,
                do_sample=False,
            )
            generated = ""
            if isinstance(out, list) and out:
                generated = out[0].get("generated_text", "")
            else:
                generated = str(out)
        except Exception as e:
            generated = f"[MODEL ERROR] {e}\n{traceback.format_exc()}"

        call = db.query(CallORM).filter(CallORM.event_id == event_id).first()
        if call:
            call.recommendation = generated
            call.status = "predicted"
            db.add(call); db.commit()
    finally:
        db.close()

# DB helpers
def create_call_in_db(caller_id: str, transcript: str) -> str:
    db = SessionLocal()
    event_id = uuid4().hex
    call = CallORM(event_id=event_id, caller_id=caller_id or None, transcript=transcript, status="active", created_at=datetime.utcnow())
    db.add(call); db.commit(); db.close()
    # start background prediction thread
    threading.Thread(target=predict_and_store_local, args=(event_id, transcript), daemon=True).start()
    return event_id

def list_calls_df() -> pd.DataFrame:
    db = SessionLocal()
    rows = db.query(CallORM).order_by(CallORM.created_at.desc()).all()
    data = [{
        "event_id": r.event_id,
        "caller_id": r.caller_id,
        "status": r.status,
        "created_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S"),
        "short_transcript": (r.transcript[:120] + "…") if len(r.transcript) > 120 else r.transcript
    } for r in rows]
    db.close()
    return pd.DataFrame(data)

def get_call_detail(event_id: str):
    db = SessionLocal()
    call = db.query(CallORM).filter(CallORM.event_id == event_id).first()
    dispatches = db.query(DispatchORM).filter(DispatchORM.event_id == event_id).order_by(DispatchORM.created_at).all()
    db.close()
    if not call:
        return None
    return {
        "event_id": call.event_id,
        "caller_id": call.caller_id,
        "transcript": call.transcript,
        "status": call.status,
        "created_at": call.created_at.strftime("%Y-%m-%d %H:%M:%S"),
        "recommendation": call.recommendation or "",
        "dispatches": [{
            "id": d.id,
            "resource": d.resource,
            "units": d.units,
            "notes": d.notes,
            "created_at": d.created_at.strftime("%Y-%m-%d %H:%M:%S")
        } for d in dispatches]
    }

def create_dispatch_in_db(event_id: str, resource: str, units: int, notes: str):
    db = SessionLocal()
    call = db.query(CallORM).filter(CallORM.event_id == event_id).first()
    if not call:
        db.close()
        raise ValueError("Call not found")
    dispatch = DispatchORM(event_id=event_id, resource=resource, units=int(units), notes=notes, created_at=datetime.utcnow())
    db.add(dispatch); db.commit(); db.close()
    return dispatch.id

# Gradio UI
def submit_call(caller_id, transcript):
    if not transcript or not transcript.strip():
        return gr.update(value="Transcript required"), None
    eid = create_call_in_db(caller_id, transcript)
    return f"Created event: {eid}", eid

def refresh_calls():
    df = list_calls_df()
    if df.empty:
        return gr.Dataframe.update(value=pd.DataFrame(columns=["event_id","caller_id","status","created_at","short_transcript"])), []
    return gr.Dataframe.update(value=df), df["event_id"].tolist()

def select_call(event_id):
    if not event_id:
        return "", "", "", "", ""
    info = get_call_detail(event_id)
    if not info:
        return "Not found", "", "", "", ""
    # dispatches formatted
    disp_md = "\n".join([f"- {d['units']} x {d['resource']} ({d['created_at']}) — {d['notes'] or ''}" for d in info["dispatches"]]) or "No dispatches"
    return info["transcript"], info["recommendation"], info["status"], disp_md, info["created_at"]

def add_dispatch(event_id, resource, units, notes):
    if not event_id:
        return "Select an event first"
    try:
        create_dispatch_in_db(event_id, resource, units, notes or "")
        return f"Dispatch added to {event_id}"
    except Exception as e:
        return f"Error: {e}"

with gr.Blocks(title="PSAP Calls Dashboard") as demo:
    gr.Markdown("## PSAP - Calls Dashboard (Gradio)")
    with gr.Row():
        with gr.Column(scale=1):
            gr.Markdown("### New Call")
            caller = gr.Textbox(label="Caller ID (optional)")
            transcript = gr.Textbox(label="Conversation transcript", lines=8, placeholder="Paste transcript here...")
            submit_btn = gr.Button("Create Call")
            submit_out = gr.Textbox(label="Status", interactive=False)
            submit_btn.click(fn=submit_call, inputs=[caller, transcript], outputs=[submit_out, gr.State()], _js=None)
            # The second output (event id) returned via State isn't directly used here;
            # user can refresh the list to see created event.
            gr.Markdown("### Calls List")
            calls_table = gr.Dataframe(value=list_calls_df(), headers=["event_id","caller_id","status","created_at","short_transcript"], interactive=False)
            refresh_btn = gr.Button("Refresh")
            refresh_btn.click(fn=refresh_calls, inputs=None, outputs=[calls_table, gr.Dropdown(choices=[])])
        with gr.Column(scale=1):
            gr.Markdown("### Inspect Call")
            event_dropdown = gr.Dropdown(choices=list_calls_df()["event_id"].tolist() if not list_calls_df().empty else [], label="Select Event ID")
            refresh_btn.click(fn=refresh_calls, inputs=None, outputs=[calls_table, event_dropdown])
            event_dropdown.change(fn=select_call, inputs=event_dropdown, outputs=[
                gr.Textbox(label="Transcript", lines=8),
                gr.Textbox(label="Recommendation", lines=8),
                gr.Textbox(label="Status"),
                gr.Markdown("Dispatches"),
                gr.Textbox(label="Created At")
            ])
            gr.Markdown("### Add Dispatch")
            disp_resource = gr.Textbox(label="Resource (eg. Ambulance)")
            disp_units = gr.Number(value=1, label="Units")
            disp_notes = gr.Textbox(label="Notes (optional)")
            add_disp_btn = gr.Button("Add Dispatch")
            add_disp_out = gr.Textbox(label="Dispatch status", interactive=False)
            add_disp_btn.click(fn=add_dispatch, inputs=[event_dropdown, disp_resource, disp_units, disp_notes], outputs=add_disp_out)

    gr.Markdown("Refresh list after adding calls/dispatches. Predictions run in background (may take time).")

if __name__ == "__main__":
    # recommend installing requirements if missing
    print("Starting Gradio dashboard on http://localhost:7860")
    demo.launch(server_name="0.0.0.0", server_port=7860, share=False)
import google.generativeai as genai
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import os
from dotenv import load_dotenv
import traceback
import json
import re

load_dotenv()

# Configure Gemini API
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))

# Set credentials file if needed
os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = r"social-media-aut-467104-0be19bd806b4.json"

# Model
model = genai.GenerativeModel("gemini-2.5-flash")

app = FastAPI()

# Allow frontend → backend calls
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class Conversation(BaseModel):
    transcript: str

# In-memory log
call_logs = []

# --------------------------------------------
# SAFE JSON EXTRACTOR (robust)
# --------------------------------------------
def extract_json(text: str):
    """
    Extracts clean JSON even if Gemini sends text, markdown, or extra characters.
    """
    # Try direct JSON
    try:
        return json.loads(text)
    except:
        pass

    # Try regex match for JSON-like block
    match = re.search(r"\{[\s\S]*\}", text)
    if match:
        try:
            return json.loads(match.group())
        except:
            pass

    # No valid JSON found
    raise ValueError("Gemini did not return valid JSON. Raw output:\n" + text)


@app.post("/process")
def process_conversation(data: Conversation):

    transcript = data.transcript.strip()

    # If empty → return default JSON
    if transcript == "":
        default_json = {
            "location": "",
            "incident_type": "",
            "ambulance": 0,
            "pcr": 0,
            "fire_engine": 0
        }
        call_logs.append(default_json)
        return {"result": default_json, "logs": call_logs}

    prompt = f"""
You MUST reply with ONLY JSON. No explanation. No extra text.

JSON FORMAT:
{{
  "location": "",
  "incident_type": "",
  "ambulance": 0,
  "pcr": 0,
  "fire_engine": 0
}}

Now extract details from this conversation:

\"\"\"{transcript}\"\"\"
"""

    try:
        response = model.generate_content(prompt)

        text = getattr(response, "text", "")
        if not text:
            text = str(response)

        result_json = extract_json(text)

    except Exception as e:
        return {
            "result": None,
            "logs": call_logs,
            "error": {
                "message": str(e),
                "trace": traceback.format_exc(),
            }
        }

    call_logs.append(result_json)
    return {"result": result_json, "logs": call_logs}


@app.get("/logs")
def get_logs():
    return call_logs

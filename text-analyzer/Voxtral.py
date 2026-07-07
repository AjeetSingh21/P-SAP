import os
import google.generativeai as genai
import pandas as pd
import json
import re
from bs4 import BeautifulSoup
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

# 🔑 Configure Gemini
genai.configure(api_key="YOUR_GEMINI_API_KEY")   # replace with your actual key
model = genai.GenerativeModel("gemini-2.5-flash")

# Function to extract clean text from HTML
def extract_text_from_html(html_path):
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()
    soup = BeautifulSoup(html, "html.parser")
    return soup.get_text(separator="\n", strip=True)

# Strict JSON-only prompt with first-responder style
def process_fir(text):
    prompt = f"""
    You are an FIR data extractor.
    Read the following FIR and extract structured details.

    FIR Text:
    {text}

    Return the output in **valid JSON only**, no explanations, no extra text.
    Use exactly this format:
    {{
        "FIR_ID": "...",
        "Location": "...",
        "Vehicles_Assigned": "...",
        "Vehicle_Count": "...",
        "Incident_Description": "..."
    }}

    Special rule:
    - Incident_Description must always be rewritten in natural first responder view
      (as if I am reporting the incident). Example: "I arrived at the scene and saw two vehicles collided..."

    If something is missing, put "NA".
    """
    response = model.generate_content(prompt)
    return response.text.strip()

# Safe JSON parser with regex fallback
def safe_json_parse(response_text):
    try:
        return json.loads(response_text)
    except:
        match = re.search(r"\{.*\}", response_text, re.DOTALL)
        if match:
            json_str = match.group(0)
            try:
                return json.loads(json_str)
            except:
                pass
        return None

# Function to process a single FIR file
def process_file(file_path):
    file_name = os.path.basename(file_path)
    print(f"Processing: {file_name}")
    try:
        fir_text = extract_text_from_html(file_path)
        structured_data = process_fir(fir_text)
        record = safe_json_parse(structured_data)
        if record:
            record["Source_File"] = file_name
            record["Processed_Date"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            return record
        else:
            print(f"⚠️ Could not parse JSON for: {file_name}")
            return {
                "FIR_ID": "NA",
                "Location": "NA",
                "Vehicles_Assigned": "NA",
                "Vehicle_Count": "NA",
                "Incident_Description": structured_data,
                "Source_File": file_name,
                "Processed_Date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
    except Exception as e:
        print(f"❌ Error reading {file_name}: {e}")
        return {
            "FIR_ID": "NA",
            "Location": "NA",
            "Vehicles_Assigned": "NA",
            "Vehicle_Count": "NA",
            "Incident_Description": str(e),
            "Source_File": file_name,
            "Processed_Date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }

# 🔹 Gather all FIR HTML files
base_folder = "/content/drive/MyDrive/MTP1/PSAP Automation /FIR_delhi_north/FIR_delhi_north"
all_files = []
for root, dirs, files in os.walk(base_folder):
    for file in files:
        if file.endswith(".html"):
            all_files.append(os.path.join(root, file))

print(f"Total FIR files found: {len(all_files)}")

# 🔹 Process in parallel
records = []
max_workers = 5  # adjust based on your system and API limits

with ThreadPoolExecutor(max_workers=max_workers) as executor:
    future_to_file = {executor.submit(process_file, f): f for f in all_files}
    for future in as_completed(future_to_file):
        result = future.result()
        if result:
            records.append(result)

# 🔹 Save to Excel
if records:
    df = pd.DataFrame(records)
    df.to_excel("/content/drive/MyDrive/MTP1/PSAP Automation /FIR_delhi_north/FIR_delhi_north/FIR_Dataset.xlsx", index=False)
    print("✅ Dataset saved as FIR_Dataset.xlsx with", len(records), "records")
else:
    print("⚠️ No FIR records extracted")

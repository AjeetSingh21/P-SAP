import ollama
from Assistant import emergency_bot

report = emergency_bot()
conversation = report



#for testing, lets read the incident_reports\incident_report_2025-09-19 11-24.txt file

# with open("incident_reports/incident_report_2025-09-19 11-24.txt", "r", encoding="utf-8") as f:
#     conversation = f.read()

sys_prompt = f"""
You are an emergency dispatcher.
Given the Caller - Assistant conversation, decide if Ambulance and Fire Engine are required.
Return only List format [Summary of incident, Say "Ambulance is required" if there is need of Ambulance otherwise "Ambulance is not required", say "Fire Engine is required" if there is need of Fire Engine otherwise "Fire Engine is not required", Number of injured people: ?, Number of dead people: ?]

Caller -Assistant conversation: {conversation}

"""

# google  audio model




response = ollama.chat(
    model="gemma3:4b",
    messages=[{"role": "user", "content": sys_prompt}]
)

print(response['message']['content'])


#lets the content only whithin the [] from response['message']['content']
import re
match = re.search(r'\[(.*?)\]', response['message']['content'])
if match:
    content_within_brackets = match.group(1)
    print(content_within_brackets)


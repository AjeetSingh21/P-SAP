import os, time, datetime, queue, sys
import sounddevice as sd
import numpy as np
import soundfile as sf
import whisper
from gtts import gTTS
import pygame
import re
import subprocess
import json

# -----------------------------
# Setup folders
# -----------------------------
os.makedirs("recordings", exist_ok=True)
os.makedirs("logs", exist_ok=True)

# -----------------------------
# Load models
# -----------------------------
asr_model = whisper.load_model("small")
pygame.mixer.init()

# -----------------------------
# System prompt
# -----------------------------
system_prompt = '''
You are an Emergency Response Assistant for a Public Safety Answering Point (PSAP).

Your job:
- Greet the caller politely and ask what happened.
- Ask follow-up questions step by step to collect:
  1. Location of the incident
  2. Type of incident
  3. Number of injured people
  4. Number of dead people
  5. Whether there is fire
- Be conversational and natural, like a real call taker.
- Respond in the same language the caller is using (Hindi or English).
- Keep replies short (1–2 sentences).
- Once you have all details, summarize them back to the caller and say that help is on the way.
- Do not give rescue/medical advice.
'''

# -----------------------------
# TTS Function
# -----------------------------
def speak(text, lang="en"):
    import tempfile

    # Create a temp file to avoid name conflicts
    with tempfile.NamedTemporaryFile(delete=False, suffix=".mp3") as tmp:
        filename = tmp.name

    tts = gTTS(text=text, lang=lang)
    tts.save(filename)

    # Load as Sound and play
    sound = pygame.mixer.Sound(filename)
    channel = sound.play()

    # Wait for playback to finish
    while channel.get_busy():
        pygame.time.Clock().tick(10)

    # Stop and cleanup
    channel.stop()
    sound.stop()
    try:
        os.remove(filename)
    except PermissionError:
        # Wait a tiny bit and retry
        time.sleep(0.5)
        os.remove(filename)



# -----------------------------
# Audio recording with silence detection
# -----------------------------
def record_audio(filename, samplerate=16000, silence_thresh=500, silence_sec=1.5):
    q = queue.Queue()
    recording = []
    silence_start = None

    def callback(indata, frames, time_, status):
        if status:
            print(status, file=sys.stderr)
        q.put(indata.copy())

    print("🎤 Listening...")
    with sd.InputStream(samplerate=samplerate, channels=1, callback=callback):
        while True:
            try:
                data = q.get(timeout=2)
                recording.append(data)
                volume = np.linalg.norm(data) * 1000
                if volume < silence_thresh:
                    if silence_start is None:
                        silence_start = time.time()
                    elif time.time() - silence_start > silence_sec:
                        break
                else:
                    silence_start = None
            except queue.Empty:
                break

    audio_data = np.concatenate(recording, axis=0)
    sf.write(filename, audio_data, samplerate)
    print(f"💾 Saved recording: {filename}")
    return filename

# -----------------------------
# Transcription
# -----------------------------
def transcribe_audio(audio_file):
    result = asr_model.transcribe(audio_file, fp16=False)
    return result["text"], result["language"]

# -----------------------------
# Extract report info
# -----------------------------
def extract_report_fields(user_text, report):
    loc_match = re.search(r"in (\w+)", user_text, re.IGNORECASE)
    if loc_match: report["location"] = loc_match.group(1)

    inj_match = re.search(r"(\d+)\s*(injured|hurt)", user_text, re.IGNORECASE)
    if inj_match: report["injured"] = inj_match.group(1)

    death_match = re.search(r"(\d+)\s*(dead|died|death)", user_text, re.IGNORECASE)
    if death_match: report["deaths"] = death_match.group(1)

    if "fire" in user_text.lower(): report["fire"] = True

    return report

# -----------------------------
# Ollama call with system prompt
# -----------------------------
def ask_ollama(conversation_history):
    # Build messages with system prompt
    messages = [{"role": "system", "content": system_prompt}] + conversation_history
    prompt = "\n".join([f"{msg['role'].upper()}: {msg['content']}" for msg in messages])

    try:
        process = subprocess.Popen(
            ["ollama", "generate", "gemma3:4b", "--json", "--prompt", prompt],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        stdout, stderr = process.communicate(timeout=15)
        if stderr:
            print("⚠️ Ollama error:", stderr)
        response_json = json.loads(stdout.strip())
        return response_json.get("completion", "Sorry, I could not generate a proper response.")
    except Exception as e:
        print("⚠️ Ollama error:", e)
        return "Sorry, I could not generate a proper response."

# -----------------------------
# Save report
# -----------------------------
def save_report(report):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    with open("incident_reports.txt", "a", encoding="utf-8") as f:
        f.write(f"\n--- Report {ts} ---\n")
        for k, v in report.items():
            f.write(f"{k}: {v}\n")

# -----------------------------
# Emergency bot main loop
# -----------------------------
def emergency_bot():
    conversation_history = []
    report = {"location": None, "incident": None, "injured": None, "deaths": None, "fire": None}

    speak("This is emergency services. Please tell me what happened.", "en")

    while True:
        audio_file = f"recordings/user_{int(time.time()*1000)}.wav"
        record_audio(audio_file)
        user_text, lang = transcribe_audio(audio_file)
        if not user_text.strip():
            continue
        print(f"👤 User: {user_text}")

        conversation_history.append({"role": "user", "content": user_text})
        report = extract_report_fields(user_text, report)

        # End call if user says stop
        if any(kw in user_text.lower() for kw in ["end call", "bye", "stop"]):
            speak("We have received all necessary information. Help is on the way.", "en")
            save_report(report)
            break

        # Generate bot reply
        bot_text = ask_ollama(conversation_history)
        speak(bot_text, "hi" if lang=="hi" else "en")
        conversation_history.append({"role": "assistant", "content": bot_text})

    print("✅ Call ended.")

# -----------------------------
# Run bot
# -----------------------------
if __name__ == "__main__":
    emergency_bot()

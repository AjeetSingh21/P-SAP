import os
import sys
import tempfile
import subprocess
import time
import webrtcvad
# --- Audio I/O Libraries ---
import pyaudio
import wave 
import pandas as pd
import json

# --- Google Cloud Libraries (TTS/STT) ---
from google.cloud import speech
from google.cloud import texttospeech

# --- Gemini API Library ---
from google import genai
from google.genai import types

# --- Configuration ---
# 1. Google Cloud Credentials (for TTS/STT - uses service account JSON)
# IMPORTANT: Ensure this path is correct and accessible for TTS/STT.
os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = r"social-media-aut-467104-0be19bd806b4.json"

# 2. Gemini API Key (for conversational logic - uses environment variable)
# Set GEMINI_API_KEY in your shell environment: $env:GEMINI_API_KEY="YOUR_API_KEY_HERE"
# --- Initialize Clients ---
try:
    # Initialize Google Cloud clients (for audio)
    speech_client = speech.SpeechClient()
    tts_client = texttospeech.TextToSpeechClient()
    
    # Initialize Gemini client
    gemini_client = genai.Client() 
    
except Exception as e:
    print(f"Error initializing clients. Ensure GOOGLE_APPLICATION_CREDENTIALS and GEMINI_API_KEY are set: {e}")
    sys.exit(1)


# --- Utility Functions ---

def clean_text_for_tts(text):
    """Removes unwanted symbols, markers, and excessive whitespace from text."""
    # 1. Remove common markdown/formatting symbols
    text = text.replace('**', '').replace('*', '')  # Remove bold markers
    text = text.replace('"', '').replace("'", '')  # Remove quotes
    
    # 2. Handle structured data markers if they appear accidentally
    text = text.replace('{', ' ').replace('}', ' ')
    text = text.replace('[', ' ').replace(']', ' ')
    
    # 3. Replace double spaces with single spaces
    text = ' '.join(text.split()) 
    
    return text

def speak(text, language_code="en-US", voice_name="en-US-Wavenet-D"):
    """Synthesizes text to speech and plays the audio."""
    print(f"\nAI: {text}")
    synthesis_input = texttospeech.SynthesisInput(text=text)
    voice = texttospeech.VoiceSelectionParams(language_code=language_code, name=voice_name)
    audio_config = texttospeech.AudioConfig(audio_encoding=texttospeech.AudioEncoding.MP3)
    response = tts_client.synthesize_speech(input=synthesis_input, voice=voice, audio_config=audio_config)
    
    tmp_file = tempfile.NamedTemporaryFile(delete=False, suffix=".mp3")
    tmp_file.write(response.audio_content)
    tmp_file.close()
    
    # Play audio (simple duration estimation for flow)
    if os.name == "nt": 
        os.startfile(tmp_file.name)
        time.sleep(len(text) / 15)
    else:
        subprocess.call(["open" if sys.platform == "darwin" else "xdg-open", tmp_file.name])
        time.sleep(len(text) / 15)
        
    os.unlink(tmp_file.name)

def record_audio(filename="temp_recording.wav", rate=16000):
    """
    Records audio from the microphone, stopping automatically when silence is detected.
    """
    # VAD Configuration
    VAD_MODE = 2  # Less aggressive mode
    FRAME_DURATION_MS = 30 
    CHUNK = int(rate * FRAME_DURATION_MS / 1000)
    SILENCE_TIMEOUT_CHUNKS = 60 # 1.8 seconds of silence to stop
    SILENCE_START_CHUNKS = 10 
    
    p = pyaudio.PyAudio()
    vad = webrtcvad.Vad(VAD_MODE)
    
    stream = p.open(format=pyaudio.paInt16, channels=1, rate=rate, input=True, frames_per_buffer=CHUNK)

    print("\n\n*** LISTEN: Recording... Speak when ready. ***")
    
    frames = []
    silent_chunks_count = 0
    speech_started = False
    
    while True:
        try:
            data = stream.read(CHUNK, exception_on_overflow=False)
        except IOError as e:
            print(f"Warning: IOError during recording: {e}")
            continue

        is_speech = vad.is_speech(data, rate)

        if not speech_started:
            if is_speech:
                speech_started = True
                print("--- Speech Detected ---")
            
            if silent_chunks_count < SILENCE_START_CHUNKS:
                frames.append(data)
                silent_chunks_count += 1
            continue
            
        frames.append(data)
        
        if is_speech:
            silent_chunks_count = 0
        else:
            silent_chunks_count += 1
            
            if silent_chunks_count > SILENCE_TIMEOUT_CHUNKS:
                print(f"--- Silence detected for {SILENCE_TIMEOUT_CHUNKS * FRAME_DURATION_MS / 1000}s. Stopping. ---")
                break

    print("*** STOP: Recording finished. ***\n")

    stream.stop_stream()
    stream.close()
    p.terminate()

    wf = wave.open(filename, 'wb')
    wf.setnchannels(1)
    wf.setsampwidth(p.get_sample_size(pyaudio.paInt16))
    wf.setframerate(rate)
    wf.writeframes(b''.join(frames))
    wf.close()
    
    return filename

def listen(audio_file_path, language_code="en-US"):
    """Transcribes audio using Google Speech-to-Text."""
    with open(audio_file_path, "rb") as f:
        audio_content = f.read()
    
    audio = speech.RecognitionAudio(content=audio_content)
    config = speech.RecognitionConfig(
        encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,
        sample_rate_hertz=16000,
        language_code=language_code,
        enable_automatic_punctuation=True
    )
    
    response = speech_client.recognize(config=config, audio=audio)
    transcript = " ".join([result.alternatives[0].transcript for result in response.results])
    return transcript.strip()

def save_to_excel(report_data_json_string, incident_summary, filename="emergency_logs.xlsx"):
    """
    Parses the final JSON report, adds the summary, and appends it as a new row to an Excel file.
    """
    try:
        data_dict = json.loads(report_data_json_string)
    except json.JSONDecodeError as e:
        print(f"\n[EXCEL SAVE ERROR] Failed to decode final report JSON: {e}")
        print(f"Raw data: {report_data_json_string}")
        return

    # Add the summary to the dictionary
    data_dict['Incident_Summary'] = incident_summary 
    
    # Convert the dictionary into a DataFrame
    new_record_df = pd.DataFrame([data_dict])

    # Add a Timestamp column
    new_record_df['Timestamp'] = pd.Timestamp.now()
    
    # Ensure Timestamp and Summary are the first columns
    cols = ['Timestamp', 'Incident_Summary'] + [col for col in new_record_df.columns if col not in ['Timestamp', 'Incident_Summary']]
    new_record_df = new_record_df[cols]

    # Define file path
    file_path = os.path.join(os.getcwd(), filename)
    
    # File handling logic (read/append or create)
    if os.path.exists(file_path):
        try:
            existing_df = pd.read_excel(file_path)
            updated_df = pd.concat([existing_df, new_record_df], ignore_index=True)
            updated_df.to_excel(file_path, index=False)
            print(f"\n✅ Successfully appended data to: {filename}")
        except Exception as e:
            print(f"\n[EXCEL SAVE ERROR] Could not read/write existing file: {e}")
    else:
        try:
            new_record_df.to_excel(file_path, index=False)
            print(f"\n✅ Created new emergency log file: {filename}")
        except Exception as e:
            print(f"\n[EXCEL SAVE ERROR] Could not create new file: {e}")

# --- GEMINI CONVERSATION LOGIC (FINAL) ---

def handle_gemini_call():
    """Manages the interactive emergency call dialogue using Gemini."""
    
    # FINAL REFINED System Instruction
    system_instruction = (
        "You are a highly efficient, calm, and professional Emergency Dispatch AI. "
        "Your sole objective is to obtain five critical pieces of information from the caller: "
        "1. Location, 2. Injured count, 3. Death count, 4. Fire involvement (Yes/No), and 5. Vehicle count. "
        
        "Crucially, if the caller provides descriptive words for counts (e.g., 'a lot,' 'many,' 'several'), "
        "accept this information and convert it internally to an appropriate numerical estimate or use 'Unknown' if the count is vague. "
        "Your output fields must remain numerical or simple strings (like '5', 'Unknown', 'Yes')."
        
        "Start by asking for the emergency and location. Be concise. "
        "DO NOT use conversational fillers or thank the user until all data is gathered. "
        "Only ask one necessary follow-up question at a time. "
        
        "When the conversation is complete and you have all five pieces of information, "
        "your FINAL response MUST begin with the phrase 'FINAL DATA:' followed immediately by the structured JSON report "
        "with fields: Location, Injured, Deaths, Fire_Involved, and Vehicles_Involved. "
        "Immediately after the JSON, append a new line and include a CONCISE, 1-sentence summary of the incident starting with 'SUMMARY: '."
    )
    
    chat = gemini_client.chats.create(
        model="gemini-2.5-flash",
        config=types.GenerateContentConfig(
            system_instruction=system_instruction
        )
    )
    
    temp_wav_file = "call_response.wav"
    
    speak("Connecting to Emergency Dispatch AI...")

    # Start the conversation by sending the initial trigger message
    initial_trigger = "Start the emergency call sequence."
    response = chat.send_message(initial_trigger)
    gemini_response_text = response.text.strip()
    
    # Main conversation loop
    while True:
        try:
            # 1. Check for Conversation Completion
            if gemini_response_text.startswith("FINAL DATA:"):
                # Split the raw text into lines (JSON and SUMMARY)
                lines = gemini_response_text.replace("FINAL DATA:", "").strip().split('\n', 1)
                
                final_data_json = lines[0].strip()
                incident_summary = "N/A"
                if len(lines) > 1 and lines[1].strip().startswith("SUMMARY:"):
                    incident_summary = lines[1].replace("SUMMARY:", "").strip()

                print("\n--- GEMINI DISPATCH COMPLETE ---")
                speak("Thank you for your cooperation. Aid is being dispatched immediately based on your report.")
                print("Final Extracted JSON:\n", final_data_json)
                print("Incident Summary:\n", incident_summary)
                
                # Pass both JSON and Summary to be saved
                save_to_excel(final_data_json, incident_summary)
                
                break # Exit the loop
            
            # 2. Speak Gemini's prompt
            cleaned_text = clean_text_for_tts(gemini_response_text)
            speak(cleaned_text)

            # 3. Record, Transcribe user's response
            user_audio_path = record_audio(filename=temp_wav_file)
            user_transcript = listen(user_audio_path)
            
            print(f"YOU: {user_transcript}")
            
            if os.path.exists(temp_wav_file):
                os.unlink(temp_wav_file)
            
            if not user_transcript:
                speak("I didn't quite catch that. Please repeat your information clearly.")
                # Send the failed transcription back to Gemini so it repeats the question
                user_transcript = "Caller did not respond or transcription failed."


            # 4. Send user's transcription to Gemini and get the next response
            response = chat.send_message(user_transcript)
            gemini_response_text = response.text.strip() # This response is processed in the next loop iteration

        except Exception as e:
            print(f"\n[FATAL ERROR IN CHAT LOOP: {e}]")
            speak("I'm sorry, an error occurred in the system. Please try calling back.")
            break


if __name__ == "__main__":
    handle_gemini_call()
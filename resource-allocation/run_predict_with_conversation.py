"""
run_predict_with_conversation.py

Reads the entire conversation from 'call.py' and passes it as a prompt to the generator
defined in Predict.py to predict required emergency resources.
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

CALL_FILE = PROJECT_ROOT / "call.py"
PREDICT_MODULE_NAME = "Predict"

def load_conversation(path: Path) -> str:
    if not path.exists():
        raise FileNotFoundError(f"Conversation file not found: {path}")
    return path.read_text(encoding="utf-8")

def build_prompt(conversation_text: str) -> str:
    return (
        "You are a PSAP resource estimator. Based on the conversation transcript below, "
        "identify the emergency resources required and the recommended number of units to dispatch. "
        "Provide a concise bullet list with resource type and unit count.\n\n"
        "Conversation Transcript:\n"
        f"{conversation_text}\n\n"
        "Answer:"
    )

def main():
    try:
        conversation = load_conversation(CALL_FILE)
    except Exception as e:
        print(f"Error loading conversation: {e}")
        sys.exit(1)

    prompt = build_prompt(conversation)

    try:
        import Predict as predict
    except Exception as e:
        print(f"Error importing Predict module: {e}")
        sys.exit(1)

    if not hasattr(predict, "generator"):
        print("Predict module does not expose 'generator'.")
        sys.exit(1)

    print("Running model inference... This may take some time.\n")
    output = predict.generator(
        prompt,
        max_new_tokens=200,
        temperature=0.3,
        top_p=0.9,
        do_sample=False,
    )

    generated = ""
    if isinstance(output, list) and output:
        generated = output[0].get("generated_text", "")
    else:
        generated = str(output)

    print("\nModel prediction:\n")
    print(generated)

if __name__ == "__main__":
    main()
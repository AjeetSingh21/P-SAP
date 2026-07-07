# Predict.py
# ---------------------------------------------------------------
# PSAP Automation – Fine-tuned Gemma Model (Quantized 4-bit Load)
# ---------------------------------------------------------------

from transformers import AutoTokenizer, AutoModelForCausalLM, pipeline
import torch

# ---------------------------------------------------------------
# 1. Model path and configuration
# ---------------------------------------------------------------
MODEL_PATH = "./gemma_psap_finetuned"

# ---------------------------------------------------------------
# 2. Device setup
# ---------------------------------------------------------------
device = "cuda" if torch.cuda.is_available() else "cpu"
print(f"🟢 Using device: {device}")

# ---------------------------------------------------------------
# 3. Load tokenizer
# ---------------------------------------------------------------
print("🔹 Loading tokenizer...")
tokenizer = AutoTokenizer.from_pretrained(MODEL_PATH)

# ---------------------------------------------------------------
# 4. Load model with 4-bit quantization
# ---------------------------------------------------------------
print("🔹 Loading fine-tuned model in 4-bit mode...")

base_model = AutoModelForCausalLM.from_pretrained(
    MODEL_PATH,
    device_map="auto",          # automatically uses GPU + CPU
    load_in_4bit=True,          # 4-bit quantization via bitsandbytes
    torch_dtype=torch.float16,  # efficient mixed precision
)

# ---------------------------------------------------------------
# 5. Create a text-generation pipeline
# ---------------------------------------------------------------
generator = pipeline(
    "text-generation",
    model=base_model,
    tokenizer=tokenizer,
    device_map="auto"
)

# ---------------------------------------------------------------
# 6. Example prediction
# ---------------------------------------------------------------
prompt = """
Emergency call received: “There is a road accident near NH44 involving a bus and two cars.
Two people are injured and need urgent medical help.”
Identify the required emergency vehicles and the number of units to dispatch.
"""

print("\n🧠 Running inference...\n")
output = generator(
    prompt,
    max_new_tokens=150,
    temperature=0.7,
    top_p=0.9,
    do_sample=True,
)

# ---------------------------------------------------------------
# 7. Display result
# ---------------------------------------------------------------
response_text = output[0]["generated_text"]
print("🔸 Model response:\n")
print(response_text)

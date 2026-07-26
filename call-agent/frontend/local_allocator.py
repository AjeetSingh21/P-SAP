"""
Frontend loader for the MTP-1 *fine-tuned* Gemma allocator (Path A).
===================================================================

Loads the base model ``google/gemma-2b-it`` and attaches the project's LoRA
adapter from ``../resource-allocation/gemma_psap_finetuned/`` to reproduce the
fine-tuned Resource Allocation model — the actual MTP-1 thesis model.

Why this lives in the frontend (backend stays untouched):
  * The backend ``Predict.py`` loads the *adapter directory* directly with
    ``AutoModelForCausalLM(..., load_in_4bit=True)``. That is incorrect (a LoRA
    adapter must be attached to its base model via PeftModel) and it forces a
    CUDA + bitsandbytes 4-bit load, which does not exist on a Mac. So — exactly
    like the ``_GeminiFixed`` adapter — we do the correct, cross-platform load
    here without editing ``resource-allocation/``.
  * Runs on Apple-Silicon **MPS**, CUDA, or CPU (no bitsandbytes required).
  * The prompt + generation settings mirror
    ``run_predict_with_conversation.py`` so behaviour matches the backend intent.

Heavy libraries (torch/transformers/peft) are imported lazily inside the
functions, so importing this module never breaks a machine that lacks them.
"""
from __future__ import annotations

import os
from pathlib import Path

FRONTEND_DIR = Path(__file__).resolve().parent
REPO_ROOT = FRONTEND_DIR.parent                                   # .../PSAP (this repo)
# The re-tuned LoRA adapter (properly trained on sample1000, 2026-07-03). It now
# BUNDLES gemma's sentencepiece tokenizer, so the app is self-contained in this
# repo — a fresh clone works without the sibling ``resource-allocation`` folder.
RETUNED_ADAPTER_DIR = REPO_ROOT / "mtp1_eval" / "retune" / "gemma_adapter"
# Fallback: the original (failed) adapter under the sibling resource-allocation folder, if present.
OLD_ADAPTER_DIR = REPO_ROOT.parent / "resource-allocation" / "gemma_psap_finetuned"
ADAPTER_DIR = RETUNED_ADAPTER_DIR if RETUNED_ADAPTER_DIR.exists() else OLD_ADAPTER_DIR
# Tokenizer must include gemma's tokenizer.model; prefer whichever dir bundles it.
TOKENIZER_DIR = (RETUNED_ADAPTER_DIR
                 if (RETUNED_ADAPTER_DIR / "tokenizer.model").exists()
                 else OLD_ADAPTER_DIR)
BASE_MODEL = "google/gemma-2b-it"                                 # adapter_config.json

# Prompt/target schema the re-tuned model was trained on (mtp1_eval/retune).
DISPATCH_PROMPT = "Incident: {desc}\n\nResponse:\n"

# Matches run_predict_with_conversation.py (do_sample=False -> deterministic/greedy,
# which makes temperature/top_p irrelevant, so we omit them to avoid warnings).
GEN_KWARGS = dict(max_new_tokens=200, do_sample=False)


def build_prompt(transcript: str) -> str:
    """The exact PSAP-estimator prompt used by the backend driver script."""
    return (
        "You are a PSAP resource estimator. Based on the conversation transcript below, "
        "identify the emergency resources required and the recommended number of units to dispatch. "
        "Provide a concise bullet list with resource type and unit count.\n\n"
        "Conversation Transcript:\n"
        f"{transcript}\n\n"
        "Answer:"
    )


def base_model_cached() -> bool:
    """True if the base weights are already on disk.

    Asked with ``local_files_only`` so that merely checking whether the button will work
    can never kick off a multi-gigabyte download.
    """
    try:
        from huggingface_hub import snapshot_download
        snapshot_download(BASE_MODEL, local_files_only=True)
        return True
    except Exception:
        return False


def check_requirements() -> tuple[bool, str]:
    """Return (ready, message). Ready only if deps, adapter AND base weights are present.

    The adapter is a LoRA layer — a few megabytes that only mean something bolted onto
    ``BASE_MODEL``. Reporting "Ready." on the adapter alone sent the operator to a button
    that could only fail, and fail late, after a spinner. The base weights are a gated
    download, so their absence is the normal case on a fresh machine and deserves a
    message that says what to do about it.
    """
    missing = []
    # protobuf is imported as ``google.protobuf`` but installed as ``protobuf``;
    # transformers needs it to convert Gemma's sentencepiece tokenizer.
    for mod, import_name in (
        ("torch", "torch"),
        ("transformers", "transformers"),
        ("peft", "peft"),
        ("sentencepiece", "sentencepiece"),
        ("protobuf", "google.protobuf"),
    ):
        try:
            __import__(import_name)
        except ImportError:
            missing.append(mod)
    if missing:
        return False, (
            "Missing packages: " + ", ".join(missing)
            + ".  Install them with:  pip install -r frontend/requirements-finetuned.txt"
        )
    if not ADAPTER_DIR.exists():
        return False, f"LoRA adapter folder not found at {ADAPTER_DIR}."
    if not base_model_cached():
        return False, (
            f"The base model `{BASE_MODEL}` is not on this machine. The adapter in "
            f"`{ADAPTER_DIR.name}` is only the fine-tuned layer — it has to sit on top of "
            "those base weights, so it cannot run alone.\n\n"
            f"It is a gated download (~5 GB): open https://huggingface.co/{BASE_MODEL}, "
            "accept Google's licence, then run `hf auth login` followed by "
            f"`hf download {BASE_MODEL}`.\n\n"
            "Until then use **⚡ Quick** — it needs no model at all."
        )
    return True, "Ready."


def _pick_device() -> str:
    import torch

    if torch.cuda.is_available():
        return "cuda"
    mps = getattr(torch.backends, "mps", None)
    if mps is not None and mps.is_available():
        return "mps"
    return "cpu"


class FineTunedAllocator:
    """Loads base model + LoRA adapter once, then generates resource text.

    Instantiation is expensive (downloads/loads the base model), so callers
    should cache it (the Streamlit app wraps this in ``st.cache_resource``).
    """

    def __init__(self) -> None:
        # Let unsupported MPS ops fall back to CPU instead of crashing.
        os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
        # If the gated base model is already cached, load fully offline (no HF
        # token needed). On a fresh machine it isn't cached, so we do NOT force
        # offline — the normal one-time download runs (needs a valid
        # `huggingface-cli login` for the gated google/gemma-2b-it).
        hub = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub"
        if (hub / "models--google--gemma-2b-it").exists():
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        from peft import PeftModel

        self.device = _pick_device()
        # Gemma can emit NaNs in fp16; bfloat16 is the safe choice on GPU/MPS.
        dtype = torch.float32 if self.device == "cpu" else torch.bfloat16

        # Tokenizer comes from the dir that ships tokenizer.model; the LoRA
        # weights come from ADAPTER_DIR (the re-tuned adapter when present).
        self.tokenizer = AutoTokenizer.from_pretrained(str(TOKENIZER_DIR))
        base = AutoModelForCausalLM.from_pretrained(BASE_MODEL, torch_dtype=dtype)
        self.model = PeftModel.from_pretrained(base, str(ADAPTER_DIR))
        self.model.to(self.device)
        self.model.eval()

    def generate(self, transcript: str) -> str:
        import torch

        prompt = build_prompt(transcript)
        inputs = self.tokenizer(prompt, return_tensors="pt").to(self.device)
        with torch.no_grad():
            out = self.model.generate(
                **inputs,
                **GEN_KWARGS,
                pad_token_id=self.tokenizer.eos_token_id,
            )
        full = self.tokenizer.decode(out[0], skip_special_tokens=True)
        # Keep only the model's answer (after the final "Answer:").
        if "Answer:" in full:
            return full.split("Answer:", 1)[1].strip()
        if full.startswith(prompt):
            return full[len(prompt):].strip()
        return full.strip()

    def complete(self, prompt: str) -> str:
        """Raw completion for an *arbitrary* prompt — returns only the newly
        generated text (no prompt echo). Unlike ``generate()``, this does NOT
        wrap the input in the PSAP-estimator prompt, so it can be fed the exact
        prompt the model was fine-tuned on (``Incident Description: …``)."""
        import torch

        inputs = self.tokenizer(prompt, return_tensors="pt").to(self.device)
        in_len = inputs["input_ids"].shape[1]
        with torch.no_grad():
            out = self.model.generate(
                **inputs,
                **GEN_KWARGS,
                pad_token_id=self.tokenizer.eos_token_id,
            )
        gen = out[0][in_len:]
        return self.tokenizer.decode(gen, skip_special_tokens=True).strip()

    def dispatch(self, desc: str) -> dict:
        """Run the RE-TUNED model on an incident narrative using its training
        prompt, and parse the structured `Nature / Vehicle_Count / Vehicles`
        output into a dict. Returns {raw, nature, vehicle_count, vehicles}."""
        import re
        import torch

        prompt = DISPATCH_PROMPT.format(desc=desc)
        inputs = self.tokenizer(prompt, return_tensors="pt").to(self.device)
        in_len = inputs["input_ids"].shape[1]
        with torch.no_grad():
            out = self.model.generate(
                **inputs, max_new_tokens=48, do_sample=False,
                pad_token_id=self.tokenizer.eos_token_id,
            )
        gen = self.tokenizer.decode(out[0][in_len:], skip_special_tokens=True).strip()
        mnat = re.search(r"Nature:\s*(.+)", gen)
        mcnt = re.search(r"Vehicle_Count:\s*(\d+)", gen)
        mveh = re.search(r"Vehicles:\s*(.+)", gen)
        return {
            "raw": gen,
            "nature": mnat.group(1).strip() if mnat else None,
            "vehicle_count": int(mcnt.group(1)) if mcnt else None,
            "vehicles": [t.strip() for t in re.split(r"[,/]", mveh.group(1)) if t.strip()]
            if mveh else [],
        }

    def info(self) -> str:
        tag = "re-tuned" if ADAPTER_DIR == RETUNED_ADAPTER_DIR else "original"
        return f"base={BASE_MODEL} · adapter={tag} · device={self.device}"

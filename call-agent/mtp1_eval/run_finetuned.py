"""
Quick test of the FINE-TUNED Gemma allocator (MTP-1) on real sample calls.
=========================================================================

Loads the base google/gemma-2b-it + your LoRA adapter (correctly, via PeftModel)
and prints the resource recommendation for a few sample conversations. Use this
on the Mac to confirm the fine-tuned model runs and to see what its output looks
like (so we can then build head-to-head benchmark scoring around that format).

Reads only; no backend or dataset file is modified.

Usage:
    python mtp1_eval/run_finetuned.py            # 3 sample calls
    python mtp1_eval/run_finetuned.py --n 5
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # D:/PSAP/PSAP  (or ~/.../PSAP)
sys.path.insert(0, str(ROOT / "frontend"))
sys.path.insert(0, str(ROOT / "call_agent_system"))

import local_allocator as local                          # noqa: E402
from data.dataset import load_dataset                    # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=3, help="how many sample calls to run")
    args = ap.parse_args()

    ready, msg = local.check_requirements()
    if not ready:
        sys.exit("Not ready: " + msg)

    print("Loading the fine-tuned model (first run downloads the ~5GB base model)…")
    alloc = local.FineTunedAllocator()
    print("Loaded:", alloc.info(), "\n")

    calls = load_dataset(path=str(ROOT / "frontend" / "demo_dataset.json"))
    for c in calls[: args.n]:
        print("=" * 70)
        print(f"CALL {c.call_id}")
        print(c.clean_conversation.strip()[:400])
        print("--- fine-tuned model recommendation ---")
        print(alloc.generate(c.clean_conversation).strip())
        print()


if __name__ == "__main__":
    main()

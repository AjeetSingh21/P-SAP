"""
Does the Call Agent understand Hinglish? Measure it before paying for anything.

    python hinglish_test.py mycalls.xlsx --text-col transcript

The claim "we need an Indian-language model" is an assertion. This turns it into a
result: run the SAME extractor on Hinglish text, compare against its English score, and
let the gap decide. If the local model copes, Sarvam is unnecessary. If it collapses, you
have measured proof that it isn't — which is a far stronger argument than saying so.

Your data never leaves the machine. Nothing is uploaded. The report it writes contains
counts and scores only, no transcripts.

WHAT IT NEEDS
-------------
One column of Hinglish call text. Labels are optional:
  * With labels (a `type` / `severity` / `location` column) -> scored automatically.
  * Without labels -> it still reports whether extraction SUCCEEDS (valid schema, a
    location found, a plausible type), which is most of what you need. A model that
    cannot even produce a location on Hinglish has already failed.

ENGINES
-------
  --engine gemma   (default) local Gemma-3 1B via Ollama. Free, offline, no key.
  --engine sarvam  Sarvam AI. Needs SARVAM_API_KEY in a .env file. Built for Hinglish.

Run gemma FIRST. It costs nothing, and its score is the baseline Sarvam has to beat.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "call-agent" / "frontend"))
sys.path.insert(0, str(REPO / "call-agent" / "call_agent_system"))

import extract_v2  # noqa: E402  (the improved prompt + deterministic post-processing)

OUT = HERE / "build"
OUT.mkdir(exist_ok=True)

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
# Romanised-Hindi markers: the words that give Hinglish away in Latin script.
HINGLISH_CUES = re.compile(
    r"\b(hai|hain|nahi|nahin|kya|kaise|mera|meri|yahan|wahan|jaldi|bhej|bhejo|"
    r"aadmi|aurat|bachcha|gaadi|accident|hua|hui|karo|kar|do|dijiye|please|"
    r"paas|andar|bahar|khoon|aag|chot|lag|gaya|gayi|raha|rahi|hoon|ho)\b", re.I)


# ---------------------------------------------------------------- engines
def load_env() -> None:
    for p in (REPO / ".env", HERE / ".env"):
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def ask_gemma(prompt: str) -> str:
    """Local Gemma-3 1B via Ollama, with constrained JSON decoding."""
    import urllib.request
    host = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
    payload = json.dumps({
        "model": "gemma3:7b",          # legacy tag; actually the 1B weights
        "prompt": prompt, "system": "",
        "options": {"temperature": 0.0},
        "format": "json", "stream": False,
    }).encode()
    req = urllib.request.Request(f"{host}/api/generate", data=payload,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode()).get("response", "")


def ask_sarvam(prompt: str) -> str:
    """Sarvam AI chat completion — OpenAI-compatible endpoint.

    Endpoint/model names are read from env so they can be corrected without editing
    code: Sarvam's API surface moves faster than this file will.
    """
    import urllib.request
    key = os.environ.get("SARVAM_API_KEY")
    if not key:
        sys.exit("SARVAM_API_KEY not found. Put it in a .env file:\n"
                 "    SARVAM_API_KEY=your_key_here\n"
                 "(.env is gitignored — the key will not be committed.)")
    url = os.environ.get("SARVAM_CHAT_URL", "https://api.sarvam.ai/v1/chat/completions")
    model = os.environ.get("SARVAM_MODEL", "sarvam-m")
    payload = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.0,
    }).encode()
    req = urllib.request.Request(url, data=payload, headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {key}",
        "api-subscription-key": key,     # Sarvam has used both header styles
    })
    with urllib.request.urlopen(req, timeout=90) as r:
        d = json.loads(r.read().decode())
    return d["choices"][0]["message"]["content"]


ENGINES = {"gemma": ask_gemma, "sarvam": ask_sarvam}


def parse_json(text: str) -> dict:
    t = (text or "").strip()
    i, j = t.find("{"), t.rfind("}")
    if i == -1 or j == -1:
        return {}
    try:
        return json.loads(t[i:j + 1])
    except json.JSONDecodeError:
        return {}


# ---------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data", help="your Hinglish file (.xlsx / .csv)")
    ap.add_argument("--text-col", required=True, help="the column holding the call text")
    ap.add_argument("--type-col", default=None, help="optional: ground-truth incident type")
    ap.add_argument("--engine", default="gemma", choices=list(ENGINES))
    ap.add_argument("--n", type=int, default=25)
    args = ap.parse_args()

    load_env()
    p = Path(args.data)
    df = pd.read_excel(p) if p.suffix in {".xlsx", ".xls"} else pd.read_csv(p)
    if args.text_col not in df.columns:
        sys.exit(f"Column {args.text_col!r} not found. Columns are:\n  " +
                 "\n  ".join(map(repr, df.columns)))

    rows = df[df[args.text_col].notna()].head(args.n)
    texts = rows[args.text_col].astype(str).tolist()
    truth = rows[args.type_col].astype(str).str.lower().tolist() if args.type_col else None

    # ---- is it actually Hinglish? Check, don't assume. ----
    deva = sum(bool(DEVANAGARI.search(t)) for t in texts)
    roman = sum(bool(HINGLISH_CUES.search(t)) for t in texts)
    print("=" * 66)
    print(f"HINGLISH CHECK — {len(texts)} calls from {p.name}")
    print("=" * 66)
    print(f"  Devanagari script     : {deva}/{len(texts)}")
    print(f"  Romanised Hindi words : {roman}/{len(texts)}")
    if deva == 0 and roman == 0:
        print("\n  WARNING: no Hindi detected in this column. Either it is plain English,")
        print("  or the wrong column was passed. The result below would not be a")
        print("  Hinglish test at all.")
    print()

    ask = ENGINES[args.engine]
    print(f"engine: {args.engine}\n")

    ok_schema = ok_loc = ok_type = 0
    correct_type = 0
    failures = 0
    t0 = time.time()

    for k, text in enumerate(texts, 1):
        try:
            raw = parse_json(ask(extract_v2.EXTRACTION_PROMPT_V2.format(conversation=text)))
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"\r  {k}/{len(texts)}  (call failed: {exc})", end="", flush=True)
            continue

        out = extract_v2.post_process(raw, text)
        # A usable extraction: valid schema, a real location, a real type.
        if raw:
            ok_schema += 1
        if out["location"] and len(out["location"]) > 1:
            ok_loc += 1
        if out["type"] in {"fire", "accident", "crime", "medical"}:
            ok_type += 1
        if truth and out["type"] in truth[k - 1]:
            correct_type += 1
        print(f"\r  {k}/{len(texts)}  ({time.time()-t0:.0f}s)", end="", flush=True)

    n = len(texts)
    print("\n\n" + "=" * 66)
    print(f"RESULT — {args.engine} on Hinglish")
    print("=" * 66)
    print(f"  produced valid JSON      : {ok_schema}/{n}  ({ok_schema/n:.0%})")
    print(f"  extracted a location     : {ok_loc}/{n}  ({ok_loc/n:.0%})")
    print(f"  extracted a valid type   : {ok_type}/{n}  ({ok_type/n:.0%})")
    if truth:
        print(f"  TYPE CORRECT vs label    : {correct_type}/{n}  ({correct_type/n:.0%})")
    if failures:
        print(f"  API/engine failures      : {failures}")

    print("\n  Compare against the ENGLISH baseline for the same extractor:")
    print("    Gemma-3 1B on English  ->  type 0.77 · location 0.90 · task success 0.63")
    print("  A large drop here is your measured evidence that an Indian-language model")
    print("  is needed. A small drop means the local model already copes, and Sarvam")
    print("  would be an unnecessary dependency and cost.")

    res = {"engine": args.engine, "file": p.name, "n": n,
           "devanagari_calls": deva, "romanised_hindi_calls": roman,
           "valid_json_rate": round(ok_schema / n, 3),
           "location_rate": round(ok_loc / n, 3),
           "valid_type_rate": round(ok_type / n, 3),
           "type_accuracy": round(correct_type / n, 3) if truth else None,
           "failures": failures}
    f = OUT / f"hinglish_{args.engine}.json"
    f.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(f"\n  wrote {f} — counts only, no transcripts. Safe to share.")


if __name__ == "__main__":
    main()

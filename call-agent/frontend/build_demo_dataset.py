"""
Build `demo_dataset.json` for the Streamlit live demo.

The Call Agent backend (`data/dataset.py`) expects an `outputs.json`-style
file where every call carries a full 7-field `extracted_info` ground truth
(type, severity, location, services, victims, hazards, emotion) plus an
`asr_metrics.wer` used to decide whether the call is "noisy".

The raw research file `Media/Responses.json` only stores `type`, `services`
and `emotion`. This script enriches each call with heuristically-inferred
severity / location / victims / hazards derived from the conversation text,
so the interactive demo produces a complete, realistic incident record.

NOTE: this is *illustrative* demo data for the interactive page only. The
Results Dashboard uses the real evaluation outputs in
`call_agent_system/results/`. Nothing in the backend is modified.

Run:  python build_demo_dataset.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
REPO_ROOT = APP_DIR.parent
SOURCE = REPO_ROOT / "Media" / "Responses.json"
OUT = APP_DIR / "demo_dataset.json"

# Schema value spaces (mirror call_agent/llm/base.py and prompts.py)
EMOTION_MAP = {"distressed": "panic"}  # map to documented emotion vocabulary

# Multi-word locations must be checked before single words.
LOCATION_KEYWORDS = [
    "parking area", "parking lot", "bus stop", "metro station",
    "railway station", "petrol pump", "gas station", "shopping mall",
    "apartment", "highway", "market", "school", "college", "office",
    "building", "basement", "kitchen", "factory", "warehouse", "hospital",
    "restaurant", "hotel", "temple", "park", "bridge", "river", "lake",
    "road", "street", "house", "shop", "station", "mall", "garage",
    "rooftop", "balcony", "stairs", "subway", "tunnel", "field",
]

CRITICAL_WORDS = [
    "not breathing", "can't breathe", "cannot breathe", "unconscious",
    "collapsed", "trapped", "bleeding", "unresponsive", "drowning",
    "stabbed", "shot", "not moving", "heart attack", "no pulse", "dying",
]

HAZARDS_BY_TYPE = {
    "fire": ["fire", "smoke"],
    "accident": ["traffic"],
    "medical": [],
    "crime": [],
}
WEAPON_WORDS = ["knife", "gun", "weapon", "pistol", "blade", "armed"]


def caller_text(conversation: str) -> str:
    lines = [ln.split(":", 1)[1].strip()
             for ln in conversation.split("\n")
             if ln.lower().startswith("caller:")]
    return " ".join(lines).lower()


def infer_location(text: str) -> str:
    for kw in LOCATION_KEYWORDS:
        if kw in text:
            return kw
    return "unknown location"


def infer_victims(text: str) -> str:
    m = re.search(r"\b(\d+)\b", text)
    if m:
        return str(min(int(m.group(1)), 99))
    if any(w in text for w in ["everyone", "crowd", "many people", "several"]):
        return "3"
    if any(w in text for w in [" two ", "both ", "couple"]):
        return "2"
    return "1"


def infer_severity(text: str, typ: str, emotion: str) -> str:
    if any(w in text for w in CRITICAL_WORDS):
        return "critical"
    if typ == "fire" or emotion in ("panic", "distressed"):
        return "high"
    if emotion == "calm":
        return "medium"
    return "medium"


def infer_hazards(text: str, typ: str) -> list:
    haz = list(HAZARDS_BY_TYPE.get(typ, []))
    if typ == "crime" and any(w in text for w in WEAPON_WORDS):
        haz.append("weapon")
    if "gas" in text and "gas" not in haz:
        haz.append("gas")
    if "water" in text or "flood" in text:
        haz.append("water")
    return haz


def wer_for(call_id: int) -> float:
    """Deterministically mark ~30% of calls 'noisy' (wer >= 0.15)."""
    bucket = call_id % 10
    if bucket < 3:
        return round(0.16 + (bucket * 0.02), 3)   # 0.16 - 0.20  -> noisy
    return round(0.05 + (bucket * 0.005), 3)       # 0.05 - 0.095 -> clean


def main() -> int:
    raw = json.loads(SOURCE.read_text(encoding="utf-8"))
    out = []
    for r in raw:
        conv = r["conversation"]
        text = caller_text(conv)
        typ = r["ground_truth"].get("type")
        services = r["ground_truth"].get("services", [])
        emotion = EMOTION_MAP.get(r.get("emotion"), r.get("emotion", "calm"))
        cid = int(r["id"])

        extracted = {
            "type": typ,
            "severity": infer_severity(text, typ, emotion),
            "location": infer_location(text),
            "services": services,
            "victims": infer_victims(text),
            "hazards": infer_hazards(text, typ),
            "emotion": emotion,
        }
        out.append({
            "call_id": cid,
            "clean_conversation": conv,
            "transcript": conv,
            "extracted_info": extracted,
            "asr_metrics": {"wer": wer_for(cid)},
            "simulation": {"orig_latency": r.get("latency"),
                           "orig_response_time": r.get("response_time")},
        })

    OUT.write_text(json.dumps(out, indent=2), encoding="utf-8")
    noisy = sum(1 for c in out if c["asr_metrics"]["wer"] >= 0.15)
    print(f"Wrote {len(out)} calls -> {OUT}")
    print(f"  noisy (wer>=0.15): {noisy}  clean: {len(out) - noisy}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

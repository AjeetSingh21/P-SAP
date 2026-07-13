"""CUE SAFETY SCANS — run these after ANY edit to a cue list in extract_v2.py.

    python cue_safety.py

WHY THIS FILE EXISTS
--------------------
The most dangerous bug this system can have is a cue that matches a DIFFERENT word and
reroutes the vehicle. Three have shipped, all crime cues, all hitting MEDICAL calls, all of
them withholding an ambulance from a patient:

    "beating"       fuzzy-matched "breathing"      (0.875)
    "breaking into" fuzzy-matched "breathing in"   (0.800)
    "loot"          EXACTLY matched ASR-corrupted "look"

The last one is the lesson. Every medical call in demo_dataset says "they LOOK very weak";
the ASR substitutes a character at a random index; one flipped keystroke makes the crime cue
literally. No threshold could have caught it — the match was exact. LENGTH is what makes a cue
safe, not the threshold: a short cue is one keystroke from a common word, and the ASR supplies
the keystroke.

None of the ordinary tests catch this. pipeline_test passes 8/8 and the live eval scores fine,
because the bug fires on 0.06% of calls — and is fatal every single time it does.

WHAT IT CHECKS
--------------
1. COLLISIONS — every cue against the vocabulary of real emergency speech, at the LIVE
   thresholds. A TYPE collision reroutes the vehicle (fatal). A SEVERITY/INJURY collision only
   over-triages (costly, not fatal), because _escalate can never lower and _injured can never
   remove an ambulance.
2. TYPE CORRUPTION — seed _pin_type with the CORRECT type over 500 calls x 10 ASR noise seeds.
   It must stay at ZERO. A medical->crime corruption is not a metric; it is a dead patient.

demo_dataset.json holds CLEAN transcripts — the ASR corruption is applied at RUNTIME. Scanning
the raw file proves nothing, so this ports the real corrupter and degrades the corpus itself,
across many seeds (one seed is one noise draw; tuning to it fits the seed).
"""
from __future__ import annotations

import collections
import json
import random
import string
import sys
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / "frontend")]

for _stream in (sys.stdout, sys.stderr):          # the console is cp1252 on Windows
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

import extract_v2 as X                            # noqa: E402

DATASET = ROOT / "frontend" / "demo_dataset.json"
SEEDS = [42, 1, 7, 13, 99, 2024, 5, 77, 314, 808]
WER_NOISY, WER_CLEAN = 0.25, 0.10

# Words a real 112 caller actually says. The medically critical ones are here on purpose:
# they are what a mis-firing crime cue steals the ambulance from.
VOCAB = """
breathing breathe breath unconscious conscious collapsed collapse look looks looking
bleeding bleed blood wound wounded injured injury hurt hurting pain painful weak
heart attack cardiac arrest chest choking choke seizure stroke fainted faint dizzy
pregnant labour baby child children elderly father mother brother sister
fire smoke burning burnt flames gas cylinder leak leaking petrol diesel
crash crashed collision accident vehicle car bike truck bus scooter cash
police crime thief theft robbery robbed snatched snatching stolen steal stealing
fight fighting fought beating beaten threatening threaten threat unsafe danger
breaking break broke broken enter entering entered trespass burglar burglary
knife knives gun gunshot weapon stabbed stabbing shot shoot attacked attack
trapped trap stuck inside under rubble debris building wall roof
help please hurry quickly fast emergency ambulance hospital doctor
nobody anybody somebody someone everyone people person man woman
street road highway market shop house apartment parking metro station
""".split()


def corrupt(text: str, wer: float, rng: random.Random) -> str:
    """Verbatim port of call_agent_system/call_agent/asr/base.py::_corrupt.

    Copied rather than imported ON PURPOSE: the backend is never touched, and a scan that
    silently drifts from the real corrupter is a scan that lies.
    """
    ch = list(text)
    for _ in range(max(0, int(len(ch) * wer * 0.6))):
        i = rng.randrange(len(ch))
        op = rng.choice(("sub", "sub", "sub", "del", "ins"))
        if op == "sub":
            ch[i] = rng.choice(string.ascii_lowercase)
        elif op == "del" and len(ch) > 1:
            ch.pop(i)
        else:
            ch.insert(i, rng.choice(string.ascii_lowercase))
    return "".join(ch)


def degraded_corpus(raw: list) -> list:
    out = []
    for seed in SEEDS:
        for j, r in enumerate(raw):
            gt = r["extracted_info"]
            rng = random.Random(hash((seed, j)))
            wer = WER_NOISY if float(r.get("asr_metrics", {}).get("wer", 0)) >= 0.15 else WER_CLEAN
            out.append((corrupt(r["transcript"] or "", wer, rng).lower(), gt["type"], gt["severity"]))
    return out


# ---------------------------------------------------------------------------------------
# SCAN 1 — cue collisions
# ---------------------------------------------------------------------------------------
def scan_collisions() -> int:
    sets = [("TYPE:fire",     X._TYPE_CUES.get("fire", ()),     X._FUZZY_THRESHOLD,          True),
            ("TYPE:accident", X._TYPE_CUES.get("accident", ()), X._FUZZY_THRESHOLD,          True),
            ("TYPE:crime",    X._TYPE_CUES.get("crime", ()),    X._FUZZY_THRESHOLD,          True),
            ("TYPE:medical",  X._TYPE_CUES.get("medical", ()),  X._FUZZY_THRESHOLD,          True),
            ("NEGATION",      X._NEGATIONS,                     X._SEVERITY_FUZZY_THRESHOLD, True),
            ("SEV:critical",  X._CRITICAL_CUES,                 X._SEVERITY_FUZZY_THRESHOLD, False),
            ("SEV:high",      X._HIGH_CUES,                     X._SEVERITY_FUZZY_THRESHOLD, False),
            ("INJURY",        X._INJURY_CUES,                   X._SEVERITY_FUZZY_THRESHOLD, False)]

    fatal, benign = [], []
    for label, cues, th, reroutes in sets:
        for cue in cues:
            c = str(cue).lower()
            if len(c) < X._FUZZY_MIN_LEN:
                continue                       # exact-only, and word-anchored: cannot collide
            for w in VOCAB:
                if w == c or w in c or c in w:
                    continue                   # same word, not a collision
                r = SequenceMatcher(None, c, w).ratio()
                if r >= th:
                    (fatal if reroutes else benign).append((r, label, cue, w))

    print("=" * 88)
    print("SCAN 1 — CUE COLLISIONS  (a cue matching a DIFFERENT word)")
    print("=" * 88)
    print(f"thresholds: type/negation {X._FUZZY_THRESHOLD}  severity/injury "
          f"{X._SEVERITY_FUZZY_THRESHOLD}  min fuzzy length {X._FUZZY_MIN_LEN}\n")

    if fatal:
        print("  *** DANGEROUS — these REROUTE THE VEHICLE or SUPPRESS a real cue ***")
        for r, label, cue, w in sorted(fatal, reverse=True):
            print(f"    {r:.3f}  [{label}] {cue!r} <-> {w!r}")
        print("\n  A TYPE collision sends the wrong vehicle. A NEGATION collision suppresses a")
        print("  real cue and UNDER-TRIAGES. Neither is acceptable. Delete or lengthen the cue.")
    else:
        print("  CLEAN — no type cue and no negation collides with a different emergency word.")

    if benign:
        print(f"\n  {len(benign)} severity/injury collisions (OVER-triage only — the safe direction):")
        for r, label, cue, w in sorted(benign, reverse=True)[:6]:
            print(f"    {r:.3f}  [{label}] {cue!r} <-> {w!r}")
    return len(fatal)


# ---------------------------------------------------------------------------------------
# SCAN 2 — type corruption under ASR noise
# ---------------------------------------------------------------------------------------
FATALITY = {("medical", "crime"): "FATAL — police, NO AMBULANCE, to a patient",
            ("medical", "fire"):  "FATAL — no ambulance to a patient",
            ("medical", "accident"): "FATAL — retypes a patient",
            ("accident", "crime"): "SERIOUS — ambulance dropped from a crash",
            ("fire", "crime"):     "SERIOUS — no fire engine to a fire"}


def scan_type_corruption(corpus: list) -> int:
    corr = collections.Counter()
    for t, ty, _ in corpus:
        got = X._pin_type(ty, t)               # seeded with the CORRECT type
        if got != ty:
            corr[(ty, got)] += 1

    print("\n" + "=" * 88)
    print("SCAN 2 — TYPE CORRUPTION UNDER ASR NOISE  (must be ZERO)")
    print("=" * 88)
    print(f"{len(corpus)} degraded transcripts ({len(SEEDS)} noise seeds x {len(corpus)//len(SEEDS)} calls)\n")
    total = sum(corr.values())
    if not total:
        print("  CLEAN — the type ladder never retypes a correct call under ASR noise.")
        return 0
    print(f"  *** {total} CORRUPTIONS — the cue ladder is rerouting vehicles ***")
    for (a, b), n in corr.most_common():
        print(f"    {n:5d}x  {a} -> {b}    {FATALITY.get((a, b), 'changes services')}")
    return total


def main() -> int:
    raw = json.loads(DATASET.read_text(encoding="utf-8"))
    fatal = scan_collisions()
    corrupted = scan_type_corruption(degraded_corpus(raw))

    print("\n" + "=" * 88)
    if fatal or corrupted:
        print(f"FAIL — {fatal} dangerous collision(s), {corrupted} type corruption(s).")
        print("A cue is rerouting the vehicle. Fix it before this ships; nothing else matters more.")
        return 1
    print("PASS — no dangerous collisions, no type corruptions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

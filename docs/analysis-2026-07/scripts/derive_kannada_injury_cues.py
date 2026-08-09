"""Which Kannada words actually distinguish an injury FIR from a no-injury one?

WHY DERIVE RATHER THAN TRANSLATE
--------------------------------
`_INJURY_CUES` holds 60 entries: 25 Latin, 35 Devanagari, ZERO Kannada. On a Kannada call
`_injured` cannot fire, which is why it now returns None there rather than False.

Translating the English list would be faster and is the wrong tool. A mistranslated or
non-colloquial term fails SILENTLY and in the under-triage direction — it reads as "no
injury", the gate withholds an ambulance, and nothing in this repository could tell you it
happened. `c6940c2` is what that looks like when it ships.

IPC sections give ground truth for free: 337 (hurt), 338 (grievous hurt) and 304A (death by
negligence) mean somebody was injured; 279 alone means nobody was. So the discriminating
vocabulary can be MEASURED on real Bengaluru FIRs instead of guessed.

WHAT IS REPORTED, AND WHY IT IS RECALL
--------------------------------------
Precision and recall are not symmetric here. A false cue sends an ambulance that was not
needed. A missed cue WITHHOLDS one. So the headline is recall on a held-out set of injury
FIRs, and candidates are ranked to favour it.

Fitted on a training split and reported on a held-out split, because a cue list validated on
the FIRs that produced it measures nothing.

    python docs/analysis-2026-07/scripts/derive_kannada_injury_cues.py
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[3]
FIRS = ROOT / "datasets" / "FIR dataset" / "fir yogesh"

SEC = re.compile(r"U/s-([\d(),A-Za-z\-]+)")
KAN_WORD = re.compile(r"[\u0c80-\u0cff]{3,}")

MIN_DF = 8          # a term in fewer FIRs than this cannot be measured reliably
TOP_N = 40          # candidates to print
TRAIN_FRAC = 0.7


def load(p: Path) -> dict | None:
    try:
        txt = "".join((pg.extract_text() or "") for pg in PdfReader(str(p)).pages)
    except Exception:                                     # noqa: BLE001
        return None
    secs = ",".join(SEC.findall(txt))
    hurt = bool(re.search(r"\b337", secs))
    grievous = bool(re.search(r"\b338", secs))
    fatal = bool(re.search(r"\b304\s*\(?\s*A", secs))
    rash = bool(re.search(r"\b279", secs))
    return {"file": p.name, "text": txt, "rash": rash,
            "any_injury": hurt or grievous or fatal}


def main() -> int:
    firs = [f for f in (load(p) for p in sorted(FIRS.rglob("*.pdf"))) if f]
    if not firs:
        print(f"  no FIRs found under {FIRS}")
        return 2

    inj = [f for f in firs if f["any_injury"]]
    non = [f for f in firs if f["rash"] and not f["any_injury"]]
    print(f"  injury FIRs   : {len(inj)}")
    print(f"  no-injury FIRs: {len(non)}")

    cut_i, cut_n = int(len(inj) * TRAIN_FRAC), int(len(non) * TRAIN_FRAC)
    tr_i, te_i = inj[:cut_i], inj[cut_i:]
    tr_n = non[:cut_n]
    print(f"  train: {len(tr_i)} injury / {len(tr_n)} no-injury")
    print(f"  held-out injury FIRs for recall: {len(te_i)}\n")

    def df(docs: list[dict]) -> Counter:
        c: Counter = Counter()
        for d in docs:
            for w in set(KAN_WORD.findall(d["text"])):
                c[w] += 1
        return c

    di, dn = df(tr_i), df(tr_n)
    rows = []
    for w, n_i in di.items():
        if n_i < MIN_DF:
            continue
        p_i = n_i / len(tr_i)
        p_n = dn.get(w, 0) / max(1, len(tr_n))
        rows.append((p_i - p_n, p_i, p_n, n_i, w))
    rows.sort(reverse=True)

    print(f"  {'lift':>6}{'in injury':>11}{'in no-inj':>11}   term")
    print("  " + "-" * 60)
    for lift, p_i, p_n, _n_i, w in rows[:TOP_N]:
        print(f"  {lift:>6.2f}{p_i:>11.2f}{p_n:>11.2f}   {w}")

    cues = [w for _l, _pi, _pn, _n, w in rows[:TOP_N]]
    hit = sum(1 for d in te_i if any(c in d["text"] for c in cues))
    print(f"\n  RECALL on {len(te_i)} held-out injury FIRs: {hit}/{len(te_i)} "
          f"({hit / max(1, len(te_i)):.0%})")
    print("\n  Recall is the safety number: a missed cue withholds an ambulance.")
    print("  Nothing is written to extract_v2.py — adopting these is a separate, reviewed step.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

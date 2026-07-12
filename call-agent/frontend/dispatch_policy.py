"""
How many units to send — decided by a table learned from real dispatchers.

The rule this replaces was invented, and it was wrong:

    ambulances = max(1, victims)

Nine casualties do not need nine ambulances. One vehicle carries more than one patient,
and a rule that scales linearly with the headcount would empty a district's fleet for a
single bus crash. `training-kit/learn_dispatch_policy.py` reads a real dispatch log and
records what trained humans ACTUALLY sent for each (type x severity x casualty band).
This module looks the answer up.

WHY A TABLE, NOT A MODEL
------------------------
The count must be auditable. A dispatcher can be asked why three ambulances went, and
"the policy sends three for a critical multi-casualty fire, learned from 412 such calls"
is an answer that survives an inquiry. "The model predicted 3.4" is not. It also holds the
architecture's central line: the language model reads the call; a deterministic policy
picks the vehicles. **The LLM never picks the ambulance.**

WHEN THERE IS NO TABLE
----------------------
Fall back to a conservative rule that is honest about being one — and that never scales
linearly with victims, because that was the original mistake.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
POLICY_PATH = HERE / "dispatch_policy.json"

BANDS = [(0, 0, "0"), (1, 1, "1"), (2, 3, "2-3"), (4, 9, "4-9"), (10, 10_000, "10+")]


def band(n: int) -> str:
    for lo, hi, name in BANDS:
        if lo <= n <= hi:
            return name
    return "10+"


@lru_cache(maxsize=1)
def _policy() -> dict | None:
    if not POLICY_PATH.exists():
        return None
    try:
        return json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def is_learned() -> bool:
    return _policy() is not None


# Which output field a learned table is allowed to drive. A log records ONE kind of
# vehicle; it can only teach you about that kind.
_FIELD_FOR_KIND = {
    "police_vehicle": "pcr",
    "ambulance": "ambulance",
    "fire_engine": "fire_engine",
}


def source() -> str:
    p = _policy()
    if not p:
        return ("No learned policy — using the conservative fallback. Run "
                "training-kit/learn_dispatch_policy.py on a real dispatch log and copy "
                "dispatch_policy.json here.")
    kind = p.get("unit_kind", "unit")
    field = _FIELD_FOR_KIND.get(kind)
    msg = (f"{field or kind} counts learned from {p['n_rows_used']:,} real dispatches "
           f"in {p.get('source', 'a dispatch log')} "
           f"(p{p['percentile']}; historical under-dispatch "
           f"{p['under_dispatch_rate']:.1%}).")
    others = [f for f in ("ambulance", "pcr", "fire_engine") if f != field]
    if field:
        msg += (f" The log contains no {' or '.join(others)} data, so those counts "
                f"remain on the conservative fallback.")
    if not p.get("has_severity") or not p.get("has_victims"):
        missing = [n for n, k in (("severity", "has_severity"),
                                  ("casualty count", "has_victims")) if not p.get(k)]
        msg += (f" The log carries no {' or '.join(missing)}, so the table is keyed on "
                f"incident type alone.")
    return msg


def _fallback_ambulances(itype: str, severity: str, victims: int) -> int:
    """No table? Then be conservative, and SUBLINEAR in casualties.

    One ambulance takes more than one patient. Roughly one per two casualties, floor of
    one for anything medical, and never fewer than one when life is threatened. Escalate
    on severity rather than on headcount — a single critical patient can need two crews,
    while ten walking-wounded may need three, not ten.
    """
    if itype == "crime" and victims == 0 and severity in {"low", "medium"}:
        return 0
    n = 1 if victims <= 1 else math.ceil(victims / 2)
    if severity == "critical":
        n += 1
    return max(1, min(n, 6))          # cap: no single incident empties the fleet


def _lookup(p: dict, itype: str, severity: str, victims: int) -> tuple[int | None, str]:
    """The learned count for this incident, and the provenance of the number."""
    # A log with no severity/casualty columns produces a table keyed on type alone.
    # Querying it with a severity would miss every cell and fall through to the
    # fallback, which is the same number by a more confusing route — so key it honestly.
    if p.get("has_severity") or p.get("has_victims"):
        key = f"{itype}|{severity}|{band(victims)}"
        hit = p["policy"].get(key)
        if hit is not None:
            return int(hit), f"learned from real dispatches: policy[{key}]"

    hit = p["fallback_by_type"].get(itype)
    if hit is not None:
        # Cite the number of incidents OF THIS TYPE, not the size of the whole log.
        # "p75 of 77,342 dispatches" reads as 77,342 fires; there were 741. The strength
        # of the evidence for this cell is what a reviewer is entitled to see.
        n = sum(c["n"] for c in p.get("cells", []) if c["type"] == itype)
        return int(hit), (f"learned from real dispatches: p{p['percentile']} of what was "
                          f"actually sent to {itype} incidents"
                          + (f" (n={n:,})" if n else ""))
    return None, ""


def units_for(itype: str, severity: str, victims: int) -> dict:
    """Return the units to dispatch, and say where each number came from.

    A learned table drives ONLY the vehicle kind its source log recorded. `jan2019` is a
    police MPV log: it can say how many police cars went to a quarrel, and it is silent
    on ambulances. Letting its counts land in the `ambulance` field would be a
    provenance error that no downstream check could catch — the number would look
    learned, cite 77,342 real dispatches, and mean something else entirely. So the field
    is chosen by the log's `unit_kind`, and every other count stays on the conservative
    fallback and says so.
    """
    itype = (itype or "medical").lower()
    severity = (severity or "medium").lower()
    victims = max(0, int(victims or 0))

    # Conservative defaults. A fire needs an engine, a crime needs police.
    out = {
        "ambulance": _fallback_ambulances(itype, severity, victims),
        "pcr": 1 if itype in {"crime", "accident"} else 0,
        "fire_engine": 1 if itype == "fire" else 0,
    }
    why = {k: "conservative default (no learned policy loaded)" for k in out}

    p = _policy()
    if p:
        for k in why:
            why[k] = "conservative default (the learned log has no data on this vehicle)"
        field = _FIELD_FOR_KIND.get(p.get("unit_kind", ""))
        if field:
            n, prov = _lookup(p, itype, severity, victims)
            if n is not None:
                out[field] = n
                why[field] = prov
            else:
                why[field] = f"conservative default ({itype!r} not in the learned policy)"

    out["why"] = why
    out["learned_fields"] = [k for k, v in why.items() if v.startswith("learned")]
    out["learned"] = bool(out["learned_fields"])
    return out

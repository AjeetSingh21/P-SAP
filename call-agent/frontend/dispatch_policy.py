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
# Learned from datasets/ambulance-2018.xlsx by training-kit/learn_dispatch_policy.py.
# Kept beside the police table rather than read out of training-kit/build/, so the
# frontend's system-of-record is one directory and a build artefact cannot change
# dispatch behaviour by being regenerated.
AMBULANCE_POLICY_PATH = HERE / "dispatch_policy_ambulance.json"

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


@lru_cache(maxsize=1)
def _policies() -> tuple[dict, ...]:
    """Every learned table available, one per vehicle kind.

    There used to be exactly one, and the single-table assumption ran all the way through
    `units_for`: whichever kind that log recorded got a learned number and every other
    vehicle sat on the conservative rule. That was right while the only log was a police
    MPV log. It stopped being right when `datasets/ambulance-2018.xlsx` arrived, and the
    code kept saying "no data on this vehicle" for a year's worth of CATS dispatches.

    Each table still drives ONLY the field matching its own `unit_kind`. A police log
    cannot teach you about ambulances and the reverse is equally true; the whole point of
    keying on `unit_kind` is that a count can never land in the wrong field and cite real
    dispatches for it.
    """
    out = []
    for path in (POLICY_PATH, AMBULANCE_POLICY_PATH):
        if not path.exists():
            continue
        try:
            p = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if isinstance(p, dict) and p.get("policy") is not None:
            out.append(p)
    return tuple(out)


def is_learned() -> bool:
    return bool(_policies())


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
        unlearned = [f for f in others if f not in _LEARNED_BUT_UNADOPTED]
        if unlearned:
            msg += (f" The log contains no {' or '.join(unlearned)} data, so those counts "
                    f"remain on the conservative fallback.")
        for f in others:
            if f in _LEARNED_BUT_UNADOPTED:
                msg += (f" The {f} count is a conservative default even though a learned "
                        f"policy exists for it — see units_for()['why'] for why it was not "
                        f"adopted.")
    if not p.get("has_severity") or not p.get("has_victims"):
        missing = [n for n, k in (("severity", "has_severity"),
                                  ("casualty count", "has_victims")) if not p.get(k)]
        msg += (f" The log carries no {' or '.join(missing)}, so the table is keyed on "
                f"incident type alone.")
    return msg


# A learned ambulance policy EXISTS and was deliberately not adopted. Saying "no data" is
# not a harmless simplification of that: it is false, it invites the next reader to go
# looking for a dataset already in the repository, and it hides a human decision behind what
# looks like a missing file.
# Nothing is in here now. The ambulance policy WAS in this position — learned, and
# deliberately not used — and the operator was told so. It was adopted on 9 August 2026 by
# the project owner, who was shown the counts it would produce (3 -> 1 on multi-casualty)
# and the recorded argument against, and asked for the real numbers anyway.
#
# The argument against has not gone away and is not refuted by adopting: CATS may have sent
# one ambulance because one was FREE rather than because one sufficed, and
# `datasets/ambulance-2018.xlsx` cannot separate fleet scarcity from clinical need. What
# changed is who is carrying that risk, and that they did so knowingly.
# See docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md §1.
_LEARNED_BUT_UNADOPTED: dict[str, str] = {}

# CATS grades its top tier "emergency"; this system calls it "critical". Same tier, two
# vocabularies, and without this the WORST calls would miss every learned cell and drop to
# the conservative rule — the one case where a silent fallback matters most. Mapped rather
# than left to chance, and only for the ambulance table, which is the only one that uses
# CATS's words.
_SEVERITY_ALIASES = {"critical": "emergency"}

# AT OR ABOVE THIS MANY CASUALTIES THE LEARNED AMBULANCE TABLE IS NOT TRUSTED.
#
# `datasets/ambulance-2018.xlsx` has no casualty column. `has_victims` is False and every
# learned cell therefore sits in band "0" — the table has never once distinguished a
# ten-casualty crash from a single-patient call. Its answer of 1 is well evidenced for
# ordinary incidents, where 199,391 of them averaged 1.03 vehicles, and is pure
# extrapolation above them, on precisely the incidents where too few ambulances is worst.
#
# So the learned number is used where the data speaks and the conservative rule takes over
# where it does not. The threshold is 4 because `BANDS` already calls 4-9 a band; using the
# module's own boundary rather than inventing a second one means there is one definition of
# "multi-casualty" here, not two that can drift.
#
# `max` of the two, never the learned one alone: if CATS ever recorded MORE than the
# conservative rule would send, the real number wins. This can only ever raise a count.
MASS_CASUALTY_VICTIMS = 4


def _unlearned_reason(field: str, p: dict) -> str:
    """Why this vehicle's count is not learned — accurately, per vehicle.

    Every field used to share one sentence claiming the log had no data on that vehicle.
    True for the fire engine. False for the ambulance since 7 August 2026, and a dispatcher
    reading that string was being told a decision was an absence.
    """
    if field in _LEARNED_BUT_UNADOPTED:
        return _LEARNED_BUT_UNADOPTED[field]
    kind = p.get("unit_kind", "the learned log")
    return (f"conservative default — {p.get('source', 'the learned log')} records "
            f"{kind} dispatches only and carries no data on this vehicle")


def _fallback_ambulances(itype: str, severity: str, victims: int) -> int:
    """No table? Then be conservative, and SUBLINEAR in casualties.

    NOT because the number is unknown. A learned policy from 59,241 real CATS incidents
    says 1 for every cell; see `_LEARNED_BUT_UNADOPTED` for why it is not used. This rule
    is a deliberate over-dispatch, and the direction it errs in is the survivable one.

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
    #
    # And query ONLY on the dimensions the table actually varies on. The Delhi log has no
    # casualty column, so every learned cell is stored under band "0"; asking it for band
    # "2-3" because this caller reported two victims misses every row and drops to the
    # type-only fallback — throwing away the severity the table *does* carry. A fatal
    # crash with two victims would then be dispatched as an ordinary one.
    if p.get("has_severity") or p.get("has_victims"):
        sev = severity if p.get("has_severity") else "unknown"
        # CATS writes "emergency" where this system writes "critical". Without the alias
        # the most serious calls miss every cell and fall through to the conservative
        # rule — quietly, and precisely where a wrong number costs the most.
        if p.get("policy") and f"{itype}|{sev}|{band(victims) if p.get('has_victims') else '0'}" \
                not in p["policy"]:
            sev = _SEVERITY_ALIASES.get(sev, sev)
        vband = band(victims) if p.get("has_victims") else "0"
        key = f"{itype}|{sev}|{vband}"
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

    policies = _policies()
    if policies:
        for k in why:
            why[k] = _unlearned_reason(k, policies[0])
        for p in policies:
            field = _FIELD_FOR_KIND.get(p.get("unit_kind", ""))
            if not field:
                continue
            n, prov = _lookup(p, itype, severity, victims)
            if n is None:
                why[field] = (f"conservative default ({itype!r} not in the learned "
                              f"{p.get('unit_kind', 'policy')} table)")
                continue
            if field == "ambulance" and victims >= MASS_CASUALTY_VICTIMS \
                    and not p.get("has_victims"):
                safe = _fallback_ambulances(itype, severity, victims)
                if safe > n:
                    out[field] = safe
                    why[field] = (
                        f"conservative rule, NOT the learned table: {victims} casualties is "
                        f"at or above the {MASS_CASUALTY_VICTIMS}-casualty threshold, and "
                        f"{p.get('source', 'the learned log')} carries no casualty column — "
                        f"every learned cell sits in band '0', so its answer of {n} has "
                        f"never distinguished a mass-casualty incident from a single-patient "
                        f"one. Learned counts are used below the threshold.")
                    continue
            out[field] = n
            why[field] = prov

    out["why"] = why
    out["learned_fields"] = [k for k, v in why.items() if v.startswith("learned")]
    out["learned"] = bool(out["learned_fields"])
    return out


# ---------------------------------------------------------------------------
# Reconciling what is NEEDED with what is REACHABLE
# ---------------------------------------------------------------------------
def reconcile(needed: int, reachable: int, within_budget: int,
              budget_min: float | None = None) -> dict:
    """Decide what actually goes, knowing both what the incident needs and what exists.

    WHY THIS FUNCTION HAS TO EXIST
    ------------------------------
    `units_for` answers "how many does this incident deserve?" from 77,342 real
    dispatches. The fleet dispatcher answers "how many can physically get there?" from
    the optimizer's travel times. Until now nothing put those two answers together: the
    policy asked for three ambulances, the dispatcher found one, and the shortfall
    surfaced as a red box on a screen AFTER the decision had already been made.

    A red box is a report, not a decision. The moment the fleet cannot meet the need is
    exactly the moment a human has to be pulled in — to call mutual aid, to pull a unit
    from a neighbouring district, to warn the hospital that the patient will arrive late
    or not at all. Leaving that to whoever happens to read the screen is how a shortfall
    becomes a death nobody can explain afterwards.

    WHAT IT WILL NOT DO
    -------------------
    It never lowers the need. `needed` is what the incident warrants and it stays on the
    record even when it cannot be met, because "we sent one because one was all there
    was" and "we decided one was enough" are different sentences, and only the first is
    true. The shortfall is carried, not absorbed.

    It also does not choose vehicles, bases or hospitals. Those stay with the optimizer.
    This decides how many go and whether a human must be told — nothing more.

    Args:
        needed:        what the policy says the incident warrants.
        reachable:     units the dispatcher actually found, at any ETA.
        within_budget: of those, how many can still close the 30-minute chain.
        budget_min:    minutes available to reach the scene, for the operator message.

    Returns a dict with `send`, `shortfall`, `escalate`, `severity_of_gap` and `reasons`.
    """
    needed = max(0, int(needed or 0))
    reachable = max(0, int(reachable or 0))
    within_budget = max(0, min(int(within_budget or 0), reachable))

    send = min(needed, reachable)
    shortfall = needed - send
    late = max(0, send - within_budget)

    reasons: list[str] = []
    escalate = False
    gap = "none"

    if needed == 0:
        reasons.append("the incident does not call for this unit type")
    elif reachable == 0:
        gap, escalate = "total", True
        reasons.append(
            f"NOTHING AVAILABLE: {needed} needed, none reachable. "
            f"Escalate now — mutual aid or a neighbouring district.")
    elif shortfall > 0:
        # Under-dispatch is the error that kills; it is never allowed to pass quietly.
        gap, escalate = "partial", True
        reasons.append(
            f"SHORTFALL: {needed} needed, only {send} reachable. "
            f"{shortfall} short — escalate for the remainder.")
    else:
        reasons.append(f"all {send} units required are reachable")

    if late > 0:
        escalate = True
        gap = "late" if gap == "none" else gap
        budget = f" (budget {budget_min:.0f} min)" if budget_min is not None else ""
        reasons.append(
            f"{late} of {send} cannot close the 30-minute chain{budget} — "
            f"warn the receiving hospital.")

    return {
        "needed": needed,
        "send": send,
        "shortfall": shortfall,
        "late": late,
        "escalate": escalate,
        "severity_of_gap": gap,          # none | late | partial | total
        "reasons": reasons,
    }

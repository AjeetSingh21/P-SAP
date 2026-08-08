"""
Builds the pre-arrival summary sent ahead to the receiving hospital.

The hospital's question is narrow and practical: *what is coming through my door, how
bad, and how long have I got?* Answering it before the ambulance arrives is what lets
a trauma bay be ready instead of reacting.

The division of labour here is the same rule that governs the rest of the system, and
it is load-bearing:

  * Every **fact** — the unit, the ETA, the hospital, the arrival time — is injected
    from the optimizer's Dispatch object. The model is never asked for a number.
  * The **prose** is the only thing a model may write, and only when one is available.

So a hallucinated ETA is not merely unlikely, it is structurally impossible: the
minutes on the page were computed, not generated. Without a model the template output
below is used verbatim — it is complete on its own, not a degraded fallback.
"""
from __future__ import annotations

from fleet_dispatcher import ON_SCENE_MIN, Dispatch

_SEVERITY_PREP = {
    "critical": "Resuscitation bay and trauma team on standby.",
    "high": "Trauma team on standby.",
    "medium": "Standard emergency assessment.",
    "low": "Standard emergency assessment.",
}


def _clean(v, default="not reported") -> str:
    if v is None:
        return default
    s = str(v).strip()
    if not s or s.lower() in {"none", "null", "unknown", "nan", "n/a"}:
        return default
    return s


def facts(extracted: dict, d: Dispatch) -> dict:
    """The hard numbers. Every one of these is computed, never generated."""
    lead = d.lead
    return {
        "hospital": d.hospital_name,
        "unit": lead.unit if lead else "unassigned",
        "from_base": lead.base_name if lead else "-",
        "incident_type": _clean(extracted.get("type")),
        "severity": _clean(extracted.get("severity")),
        "victims": _clean(extracted.get("victims")),
        "hazards": _clean(extracted.get("hazards"), "none reported"),
        "location": _clean(extracted.get("location")),
        "eta_to_scene_min": round(d.travel_to_scene, 1),
        "on_scene_min": round(ON_SCENE_MIN, 1),
        "scene_to_hospital_min": round(d.hospital_min, 1),
        "arrival_at_hospital_min": round(d.total_min, 1),
        "within_30_min_standard": d.meets_standard,
    }


def template(f: dict) -> str:
    """The summary, assembled deterministically. Works with no model at all."""
    prep = _SEVERITY_PREP.get(str(f["severity"]).lower(), "Standard emergency assessment.")
    hazard_line = (f"- Scene hazards: {f['hazards']}\n"
                   if f["hazards"] != "none reported" else "")
    return (
        f"PRE-ARRIVAL NOTIFICATION — {f['hospital']}\n"
        f"\n"
        f"- Incoming unit: {f['unit']} (from {f['from_base']})\n"
        f"- Incident: {f['incident_type']}, severity {f['severity']}\n"
        f"- Casualties: {f['victims']}\n"
        f"{hazard_line}"
        f"- Scene: {f['location']}\n"
        f"\n"
        f"- ETA to scene: {f['eta_to_scene_min']} min\n"
        f"- On-scene care: {f['on_scene_min']} min\n"
        f"- Transport to you: {f['scene_to_hospital_min']} min\n"
        f"- EXPECTED ARRIVAL AT YOUR DOOR: {f['arrival_at_hospital_min']} min from dispatch\n"
        f"\n"
        f"Prepare: {prep}"
    )


def prompt_for_llm(f: dict) -> str:
    """Ask a model to phrase the handover — and to invent nothing.

    The facts are restated inside the prompt so the model has no reason to reach for a
    number, and it is told explicitly that the figures are fixed.
    """
    return (
        "You are writing a short pre-arrival handover from an ambulance service to a "
        "hospital emergency department. Write 3-4 sentences of clear clinical prose that "
        "a charge nurse can act on immediately.\n\n"
        "Use ONLY the facts below. Do not invent or alter any number, time, or detail. "
        "The times are already calculated — reproduce them exactly as given.\n\n"
        f"Receiving hospital: {f['hospital']}\n"
        f"Incoming unit: {f['unit']} from {f['from_base']}\n"
        f"Incident type: {f['incident_type']}\n"
        f"Severity: {f['severity']}\n"
        f"Casualties: {f['victims']}\n"
        f"Scene hazards: {f['hazards']}\n"
        f"Scene location: {f['location']}\n"
        f"Expected arrival at the hospital: {f['arrival_at_hospital_min']} minutes from dispatch\n\n"
        "Do not add a greeting or sign-off. Start with what is coming in."
    )

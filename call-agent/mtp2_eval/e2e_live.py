"""End-to-end LIVE test of the two-agent pipeline, with per-agent accuracy.

Agent 1 (Call Agent / extraction): live local Gemma-3 (Ollama) reads each call
    and extracts the structured incident. Scored strict + lenient vs ground truth.
Agent 2 (Dispatch / allocation): decides which services to send. Measured
    (a) in ISOLATION on ground-truth incidents (its own logic) and
    (b) END-TO-END on Agent 1's live output (the realistic number).

Everything runs through the exact functions the Streamlit app uses.
"""
from __future__ import annotations
import json, os, random, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
APP = ROOT / "frontend"
BE = ROOT / "call_agent_system"
sys.path[:0] = [str(BE), str(APP), str(HERE)]

import warnings; warnings.filterwarnings("ignore")
import streamlit_app as app
import extract_v2
from data.dataset import load_dataset
from evaluation.metrics import score_call
from measure import score_lenient

N = 30
SERVICES = ("ambulance", "police", "fire")
# Which extraction prompt this run measures: "v1" = the backend's original, "v2" =
# frontend/extract_v2. Both arms run the SAME calls through the SAME scoring, so a
# difference is attributable to the prompt and to nothing else.
ARM = os.environ.get("PSAP_EXTRACTOR", "v2").lower()

# The dataset spells the fire service "fire_truck"; the dispatcher spells it "fire".
# Intersecting ground truth with SERVICES without reconciling that silently DROPPED
# "fire_truck" from every fire call's label, leaving gt={'ambulance'} — so a dispatcher
# that correctly sent an engine to a fire scored a false positive on all 131 of them.
# The vocabularies must be reconciled, not intersected.
_SERVICE_ALIASES = {"fire_truck": "fire", "fire_engine": "fire", "fire_brigade": "fire",
                    "pcr": "police", "ambulance": "ambulance", "police": "police",
                    "fire": "fire"}


def norm_services(raw) -> set:
    """Ground-truth service names -> the dispatcher's vocabulary."""
    out = set()
    for x in (raw or []):
        v = _SERVICE_ALIASES.get(str(x).strip().lower())
        if v:
            out.add(v)
    return out


def dispatch_services(extracted) -> set:
    d = app.rule_based_dispatch(extracted)
    s = set()
    if d["ambulance"] > 0: s.add("ambulance")
    if d["pcr"] > 0: s.add("police")
    if d["fire_engine"] > 0: s.add("fire")
    return s


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return round(p, 3), round(r, 3), round(f, 3)


def main():
    calls = load_dataset(path=str(APP / "demo_dataset.json"))
    idx = random.Random(42).sample(range(len(calls)), N)
    sample = [calls[i] for i in idx]

    a1_strict_fields = a1_len_fields = 0.0
    a1_strict_task = a1_len_task = 0
    from call_agent.config import REQUIRED_FIELDS
    perfield = {f: 0 for f in REQUIRED_FIELDS}
    # Agent 2 isolated (on ground truth) and end-to-end (on live extraction)
    iso_tp = iso_fp = iso_fn = 0; iso_exact = 0
    e2e_tp = e2e_fp = e2e_fn = 0; e2e_exact = 0
    e2e_task = 0
    misses: list[dict] = []
    t0 = time.time()

    for k, call in enumerate(sample, 1):
        gt = call.extracted_info
        gt_serv = norm_services(gt.get("services"))

        # ---- Agent 2 in isolation: dispatch from the GROUND-TRUTH incident ----
        # The ground-truth dict carries no `injured` flag — the DATASET does not label whether
        # anyone is hurt, only how many people were involved. Handing that dict straight to the
        # dispatcher measured Agent 2 while WITHHOLDING the injury signal it always has in
        # production, which is not Agent 2's logic, it is a missing field. So the arm supplies
        # the one thing extraction would: whether the caller said someone is hurt. Every other
        # field stays exactly as labelled — this is the isolated arm, and it must stay isolated.
        iso_incident = dict(gt)
        iso_incident.setdefault("injured", extract_v2._injured(call.transcript))
        iso = dispatch_services(iso_incident)
        iso_tp += len(iso & gt_serv); iso_fp += len(iso - gt_serv); iso_fn += len(gt_serv - iso)
        iso_exact += (iso == gt_serv)

        # ---- Agent 1 LIVE: local Gemma-3 extraction ----
        trace = app.run_call("whisper_base", "gemma3_7b", "pyttsx3", call,
                             call.is_noisy, seed=42, real_llm=True)
        sc, scl = score_call(trace.extracted, gt), score_lenient(trace.extracted, gt)
        a1_strict_fields += sc["overall_acc"]; a1_len_fields += scl["overall_acc"]
        a1_strict_task += sc["critical_ok"]; a1_len_task += scl["critical_ok"]
        for f in REQUIRED_FIELDS:
            perfield[f] += scl["per_field"][f]

        # ---- Agent 2 END-TO-END: dispatch from Agent 1's LIVE output ----
        pred = dispatch_services(trace.extracted)
        e2e_tp += len(pred & gt_serv); e2e_fp += len(pred - gt_serv); e2e_fn += len(gt_serv - pred)
        e2e_exact += (pred == gt_serv)
        e2e_task += (scl["critical_ok"] and pred == gt_serv)

        # Keep the losing cases so a miss can be DIAGNOSED, not just counted. Three
        # crime calls came back as `fire` in the previous run; a scalar score cannot
        # tell you why, and re-running a live model to find out is a wasted 15 minutes.
        misses.append({
            "call": k,
            "gt_type": gt.get("type"), "live_type": trace.extracted.get("type"),
            "gt_services": sorted(gt_serv), "live_services": sorted(pred),
            "gt_severity": gt.get("severity"),
            "live_severity": trace.extracted.get("severity"),
            "gt_location": gt.get("location"),
            "live_location": trace.extracted.get("location"),
            "critical_ok": bool(scl["critical_ok"]),
            "transcript": (trace.transcript or "")[:600],
        })
        print(f"  [{k}/{N}] gt={gt.get('type')}/{sorted(gt_serv)}  "
              f"live={trace.extracted.get('type')}/{sorted(pred)}  "
              f"crit={'ok' if scl['critical_ok'] else 'x'}", flush=True)

    n = len(sample)
    res = {
        "n_calls": n, "engine": "Agent1=local Gemma-3 (live) · Agent2=rule-based dispatch",
        "extractor": ARM,
        "secs": round(time.time() - t0),
        "AGENT1_extraction": {
            "field_acc_strict": round(a1_strict_fields / n, 3),
            "field_acc_lenient": round(a1_len_fields / n, 3),
            "task_success_strict": round(a1_strict_task / n, 3),
            "task_success_lenient": round(a1_len_task / n, 3),
            "per_field_lenient": {f: round(perfield[f] / n, 3) for f in perfield}},
        "AGENT2_dispatch_isolated_on_ground_truth": {
            "service_precision": prf(iso_tp, iso_fp, iso_fn)[0],
            "service_recall": prf(iso_tp, iso_fp, iso_fn)[1],
            "service_f1": prf(iso_tp, iso_fp, iso_fn)[2],
            "exact_set_match": round(iso_exact / n, 3)},
        "AGENT2_dispatch_end_to_end_on_live_extraction": {
            "service_precision": prf(e2e_tp, e2e_fp, e2e_fn)[0],
            "service_recall": prf(e2e_tp, e2e_fp, e2e_fn)[1],
            "service_f1": prf(e2e_tp, e2e_fp, e2e_fn)[2],
            "exact_set_match": round(e2e_exact / n, 3)},
        "END_TO_END_task_success (extraction crit + correct services)": round(e2e_task / n, 3),
    }
    # Filenames carry the arm. Two arms writing one filename is how a v1 run silently
    # overwrote a v2 report and made both look identical.
    out = Path(__file__).resolve().parent
    (out / f"e2e_{ARM}_report.json").write_text(json.dumps(res, indent=2))
    (out / f"e2e_{ARM}_calls.json").write_text(json.dumps(misses, indent=2))
    print("\n" + json.dumps(res, indent=2))

    wrong = [m for m in misses if m["gt_type"] != m["live_type"]]
    print(f"\n  type errors: {len(wrong)}/{n}")
    for m in wrong:
        print(f"    call {m['call']:>2}: {m['gt_type']} -> {m['live_type']}")
    print(f"  per-call detail written to {out / f'e2e_{ARM}_calls.json'}")


if __name__ == "__main__":
    main()

"""Does asking clarifying questions actually help? Measure it.

    python e2e_dialogue.py --arm scripted     # baseline: the caller ignores the agent
    python e2e_dialogue.py --arm responsive   # the caller answers

THE QUESTION
------------
The agent asks questions and nobody answers — the backend replays a fixed script. So the
Stage-1 requirement "ask clarifying questions" has never done anything, and has never been
measured. Meanwhile 60% of the dataset's calls never state a casualty count that the ground
truth nonetheless asserts. If asking works, that is precisely the gap it should close.

THE TWO ARMS
------------
Same 30 calls, same seed, same scoring, same extraction prompt. The ONLY difference is
whether the caller responds. Anything that moves is attributable to the dialogue and to
nothing else.

  scripted    - the caller's turns are replayed from the dataset. The agent's questions
                are generated and discarded. This is what ships today.
  responsive  - `frontend/caller_sim.py` answers the agent from a private scenario.

ASR IS HELD OUT OF BOTH ARMS ON PURPOSE. The other harness (`e2e_live.py`) runs a simulated
ASR that corrupts the text; mixing that in here would confound transcription noise with
dialogue quality. Both arms run on clean text, so the delta is the dialogue.

WHAT THIS CAN AND CANNOT CLAIM
------------------------------
A simulated caller who cooperatively answers is EASIER than a real, panicking, half-coherent
one. The responsive arm is therefore an UPPER BOUND: "what the loop could recover if the
caller answers", not a field accuracy. Reported as such, never as production performance.
"""
from __future__ import annotations
import argparse, json, random, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
APP = ROOT / "frontend"
BE = ROOT / "call_agent_system"
sys.path[:0] = [str(BE), str(APP), str(HERE)]

import warnings; warnings.filterwarnings("ignore")
import streamlit_app as app
import extract_v2
import caller_sim
import question_planner
from call_agent.config import REQUIRED_FIELDS
from call_agent.prompts import DISPATCHER_SYSTEM_PROMPT
from measure import score_lenient

N = 30
MAX_TURNS = 6
SERVICES = ("ambulance", "police", "fire")
_ALIASES = {"fire_truck": "fire", "fire_engine": "fire", "pcr": "police",
            "ambulance": "ambulance", "police": "police", "fire": "fire"}


def norm_services(raw) -> set:
    return {v for v in (_ALIASES.get(str(x).strip().lower()) for x in (raw or [])) if v}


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
    return 2 * p * r / (p + r) if p + r else 0.0


def caller_lines(conv: str) -> list[str]:
    return [l.split(":", 1)[1].strip() for l in conv.split("\n")
            if l.startswith("Caller:")]


def ask_operator(llm, history, last_caller) -> str:
    """The agent's next turn — the real DISPATCHER_SYSTEM_PROMPT, as the app uses it."""
    out = llm.chat(DISPATCHER_SYSTEM_PROMPT, history, last_caller)
    return (getattr(out, "text", "") or "").strip()


def run_scripted(llm, call) -> str:
    """Baseline: replay the script. The agent still speaks; nobody listens."""
    lines, history = [], []
    for utt in caller_lines(call["clean_conversation"])[:MAX_TURNS]:
        lines.append("Caller: " + utt)
        reply = ask_operator(llm, history, utt)
        history += [{"role": "user", "content": utt},
                    {"role": "assistant", "content": reply}]
        lines.append("Operator: " + reply)
    return "\n".join(lines)


def run_responsive(llm, caller_llm, json_llm, call) -> tuple[str, int, list[str]]:
    """The agent asks; the caller answers from a private scenario.

    The QUESTION is chosen by `question_planner` from what is still unknown — never by the
    LLM. Letting the model choose produced four consecutive requests for the address and
    zero questions about casualties. Each slot is asked at most once, so the loop cannot
    happen by construction.
    """
    gt = call["extracted_info"]
    opening = (caller_lines(call["clean_conversation"]) or ["I need help."])[0]
    # A FAITHFUL caller, not an LLM one. The LLM caller fabricated smoke and extra victims
    # on a cardiac-arrest call, and the agent faithfully extracted the fabrication — so the
    # experiment measured "agent + a lying instrument" rather than the value of asking.
    sim = caller_sim.FaithfulCaller(gt, opening)

    lines = ["Caller: " + opening]
    asked: set[str] = set()
    turns = 0
    for _ in range(MAX_TURNS):
        transcript = "\n".join(lines)
        ex = extract(json_llm, transcript)          # what do we know so far?
        slot = question_planner.next_slot(ex, transcript, asked)
        if slot is None:                            # nothing left worth asking
            break
        asked.add(slot)
        q = question_planner.question_for(slot)
        lines.append("Operator: " + q)
        lines.append("Caller: " + sim.respond(q))
        turns += 1
    return "\n".join(lines), turns, sim.violations


def extract(llm, transcript: str) -> dict:
    prompt = extract_v2.EXTRACTION_PROMPT_V2.format(conversation=transcript)
    reply = (llm._request(prompt, "") if hasattr(llm, "_request")
             else llm.chat("", [], prompt).text)
    raw = extract_v2.parse_json(reply)
    return extract_v2.post_process(raw, transcript) if raw else {}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", choices=("scripted", "responsive"), required=True)
    ap.add_argument("--llm", default="gemma3_7b")
    ap.add_argument("--n", type=int, default=N)
    args = ap.parse_args()

    calls = json.loads((APP / "demo_dataset.json").read_text(encoding="utf-8"))
    idx = random.Random(42).sample(range(len(calls)), args.n)   # SAME sample as e2e_live
    sample = [calls[i] for i in idx]

    # Two clients, deliberately. Conversation must NOT run under `format:"json"` — a
    # constrained-JSON decoder asked for a sentence emits "{" and grinds to a timeout.
    chat_llm = app.make_real_llm(args.llm, 42, chat=True)      # operator's questions
    caller_llm = app.make_real_llm(args.llm, 7, chat=True)     # the caller (other seed)
    json_llm = app.make_real_llm(args.llm, 42)                 # extraction only

    perfield = {f: 0.0 for f in REQUIRED_FIELDS}
    task = 0; tp = fp = fn = 0; exact = 0
    turns_used = 0; violations: list[str] = []
    rows = []
    t0 = time.time()

    for k, call in enumerate(sample, 1):
        gt = call["extracted_info"]
        gt_serv = norm_services(gt.get("services"))

        if args.arm == "scripted":
            transcript = run_scripted(chat_llm, call); turns = 0; viol = []
        else:
            transcript, turns, viol = run_responsive(chat_llm, caller_llm, json_llm, call)
        turns_used += turns; violations += viol

        ex = extract(json_llm, transcript)
        sc = score_lenient(ex, gt)
        for f in REQUIRED_FIELDS:
            perfield[f] += sc["per_field"][f]

        pred = dispatch_services(ex)
        tp += len(pred & gt_serv); fp += len(pred - gt_serv); fn += len(gt_serv - pred)
        exact += (pred == gt_serv)
        task += (sc["critical_ok"] and pred == gt_serv)

        rows.append({"call": k, "turns": turns,
                     "gt_victims": str(gt.get("victims")), "live_victims": str(ex.get("victims")),
                     "victims_ok": round(sc["per_field"]["victims"], 2),
                     "gt_type": gt.get("type"), "live_type": ex.get("type"),
                     "transcript": transcript[:800]})
        print(f"  [{k}/{args.n}] turns={turns} "
              f"victims {gt.get('victims')}->{ex.get('victims')} "
              f"type {gt.get('type')}->{ex.get('type')}", flush=True)

    n = len(sample)
    res = {"arm": args.arm, "n": n, "llm": args.llm, "secs": round(time.time() - t0),
           "avg_turns": round(turns_used / n, 2),
           "LABEL_LEAKS": len(violations),          # MUST be 0 or the test is void
           "leaked_words": sorted(set(violations)),
           "per_field": {f: round(perfield[f] / n, 3) for f in perfield},
           "field_acc": round(sum(perfield.values()) / (len(perfield) * n), 3),
           "service_f1": round(prf(tp, fp, fn), 3),
           "exact_services": round(exact / n, 3),
           "END_TO_END_task_success": round(task / n, 3)}

    (HERE / f"dialogue_{args.arm}_report.json").write_text(json.dumps(res, indent=2))
    (HERE / f"dialogue_{args.arm}_calls.json").write_text(json.dumps(rows, indent=2))
    print("\n" + json.dumps(res, indent=2))
    if violations:
        print(f"\n  *** {len(violations)} LABEL LEAKS — the caller spoke the answer key. "
              f"This arm's numbers are INVALID until fixed: {sorted(set(violations))}")


if __name__ == "__main__":
    main()

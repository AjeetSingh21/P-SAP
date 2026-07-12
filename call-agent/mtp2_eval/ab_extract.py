"""
A/B the old extraction prompt against the new one — a controlled experiment.

    python ab_extract.py --n 40                 # local Ollama (default)
    python ab_extract.py --n 40 --llm gemini_flash_2_5

Same model. Same calls. Same scorer. The ONLY thing that differs is the prompt.

That control matters here. The project's previous prompt result — "0.51 -> 0.76" — changed
the prompt AND swapped the model (cloud Gemini -> local Gemma-3) in one step, and its own
write-up admits the number cannot be attributed to either. This run fixes that: whatever
moves, moves because of the prompt.

Evaluated on the ODD-indexed calls only. The derived services/hazards rules in
extract_v2 were read off the EVEN-indexed half, so scoring them on the same rows they
came from would be marking your own homework.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
sys.path.insert(0, str(REPO_ROOT / "call_agent_system"))
sys.path.insert(0, str(REPO_ROOT / "frontend"))

from call_agent.config import REQUIRED_FIELDS, CRITICAL_FIELDS  # noqa: E402
from call_agent.llm import get_llm                              # noqa: E402
from call_agent.prompts import EXTRACTION_PROMPT                # noqa: E402

import extract_v2                                              # noqa: E402
from measure import score_lenient, load_env_keys               # noqa: E402

DEMO = REPO_ROOT / "frontend" / "demo_dataset.json"


def parse_json(text: str) -> dict:
    """Pull the first JSON object out of a model reply."""
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.split("```")[1] if "```" in t[3:] else t.strip("`")
        t = t[4:] if t.lower().startswith("json") else t
    i, j = t.find("{"), t.rfind("}")
    if i == -1 or j == -1:
        return {}
    try:
        return json.loads(t[i:j + 1])
    except json.JSONDecodeError:
        return {}


def make_llm(name: str, seed: int = 42):
    """Build the model EXACTLY as the app does — including the format:"json" patch.

    Without it a small local Gemma emits ``` fences and unquoted enums, the strict
    json.loads rejects them, and every field comes back null. A harness that skips the
    patch measures the parser, not the prompt: the first run of this A/B scored the old
    prompt at 0.28 accuracy when its known baseline is 0.76, which is how the bug was
    caught. Both arms must run through the same patched client or the comparison is
    meaningless.
    """
    import types
    inst = get_llm(name, mode="real", seed=seed)
    if name in {"gemma3_7b", "llama2_7b", "mistral_7b"}:      # local Ollama backends
        inst._request = types.MethodType(_ollama_request_json, inst)
    return inst


def _ollama_request_json(self, prompt: str, system: str = "") -> str:
    """Ollama's constrained decoding — the same fix the frontend applies."""
    import urllib.request
    payload = json.dumps({
        "model": self._model, "prompt": prompt, "system": system,
        "options": {"temperature": self.temperature},
        "format": "json", "stream": False,
    }).encode()
    req = urllib.request.Request(f"{self._host}/api/generate", data=payload,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode())
    return data.get("response", "")


def ask(llm, prompt: str) -> dict:
    """One extraction call. Same client, same settings, for both arms."""
    if hasattr(llm, "_request"):
        return parse_json(llm._request(prompt, ""))
    return parse_json(llm.chat("", [], prompt).text)


def normalise_v1(raw: dict) -> dict:
    """What the shipped extractor does with the old prompt's output."""
    from call_agent.extractor import InformationExtractor

    class _Stub:
        def extract(self, *a, **k):
            raise NotImplementedError

    out = {f: raw.get(f) for f in REQUIRED_FIELDS}
    ex = InformationExtractor(_Stub())
    return ex._normalise(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--llm", default="gemma3_7b")
    args = ap.parse_args()

    load_env_keys()
    calls = json.loads(DEMO.read_text(encoding="utf-8"))

    # HELD OUT: the v2 rules were derived on the even-indexed half.
    test = [c for i, c in enumerate(calls) if i % 2 == 1][: args.n]
    print(f"model: {args.llm} · {len(test)} held-out calls (odd-indexed)\n")

    llm = make_llm(args.llm, seed=42)

    # Sanity gate: if the OLD prompt cannot reproduce roughly its documented baseline
    # (~0.76 lenient accuracy on this model), the harness is broken and any "gain" the
    # new prompt shows is an artifact. Check it on a few calls before spending an hour.
    probe = []
    for c in test[:4]:
        conv = c.get("clean_conversation") or c.get("transcript") or ""
        v1 = normalise_v1(ask(llm, EXTRACTION_PROMPT.format(conversation=conv)))
        probe.append(score_lenient(v1, c["extracted_info"])["overall_acc"])
    base = sum(probe) / len(probe)
    print(f"  sanity: old prompt scores {base:.2f} accuracy on 4 calls "
          f"(documented baseline ~0.76)")
    if base < 0.45:
        sys.exit(f"\nABORT — the old prompt scores {base:.2f}, far below its known 0.76. "
                 f"The harness is broken (likely JSON parsing), not the prompt. "
                 f"Fix that before trusting any comparison.")
    print()

    rows = []
    t0 = time.time()
    for k, c in enumerate(test, 1):
        conv = c.get("clean_conversation") or c.get("transcript") or ""
        gt = c["extracted_info"]

        v1 = normalise_v1(ask(llm, EXTRACTION_PROMPT.format(conversation=conv)))
        raw2 = ask(llm, extract_v2.EXTRACTION_PROMPT_V2.format(conversation=conv))
        v2 = extract_v2.post_process(raw2, conv)

        rows.append({"gt": gt,
                     "v1": score_lenient(v1, gt),
                     "v2": score_lenient(v2, gt)})
        print(f"\r  {k}/{len(test)}  ({time.time()-t0:.0f}s)", end="", flush=True)
    print("\n")

    def agg(key):
        n = len(rows)
        per = {f: sum(r[key]["per_field"][f] for r in rows) / n for f in REQUIRED_FIELDS}
        return {"per_field": per,
                "accuracy": sum(r[key]["overall_acc"] for r in rows) / n,
                "task_success": sum(r[key]["critical_ok"] for r in rows) / n}

    a, b = agg("v1"), agg("v2")

    print("=" * 62)
    print(f"CONTROLLED A/B — same model ({args.llm}), same {len(rows)} calls")
    print("=" * 62)
    print(f"  {'field':<12}{'OLD':>8}{'NEW':>8}{'delta':>9}")
    print("  " + "-" * 37)
    for f in REQUIRED_FIELDS:
        d = b["per_field"][f] - a["per_field"][f]
        star = "  *" if f in CRITICAL_FIELDS else ""
        print(f"  {f:<12}{a['per_field'][f]:>7.2f}{b['per_field'][f]:>8.2f}"
              f"{d:>+9.2f}{star}")
    print("  " + "-" * 37)
    print(f"  {'accuracy':<12}{a['accuracy']:>7.2f}{b['accuracy']:>8.2f}"
          f"{b['accuracy']-a['accuracy']:>+9.2f}")
    print(f"  {'TASK SUCCESS':<12}{a['task_success']:>7.2f}{b['task_success']:>8.2f}"
          f"{b['task_success']-a['task_success']:>+9.2f}")
    print("\n  * = dispatch-critical field (all must be right for task success)")

    # ---- the benchmark's own degeneracy, reported rather than exploited ----
    fire_high = sum(r["gt"]["type"] == "fire" and r["gt"]["severity"] == "high"
                    for r in rows)
    fires = sum(r["gt"]["type"] == "fire" for r in rows)
    crit = [r for r in rows if r["gt"]["severity"] == "critical"]
    crit_med = sum(r["gt"]["type"] == "medical" for r in crit)

    print("\n" + "=" * 62)
    print("A CAVEAT ABOUT THE BENCHMARK ITSELF")
    print("=" * 62)
    print(f"  In these {len(rows)} calls: fire is 'high' in {fire_high}/{fires} cases,")
    print(f"  and 'critical' is medical in {crit_med}/{len(crit)}.")
    print("  Hardcoding those two rules would raise the severity score further.")
    print("  We do NOT, because they are false in the world — a house fire with a")
    print("  child inside is critical, not high. The gain would be benchmark-fitting,")
    print("  and it would make the agent worse at the actual job.")
    print("\n  services and hazards ARE derived from type, because that is genuine")
    print("  dispatch policy (a fire needs a fire engine), not a quirk of the data.")

    out = {"model": args.llm, "n": len(rows), "held_out": "odd-indexed calls",
           "old_prompt": a, "new_prompt": b,
           "delta_task_success": round(b["task_success"] - a["task_success"], 4),
           "delta_accuracy": round(b["accuracy"] - a["accuracy"], 4)}
    (HERE / "ab_extract_results.json").write_text(json.dumps(out, indent=2),
                                                  encoding="utf-8")
    print(f"\n  wrote {HERE / 'ab_extract_results.json'}")


if __name__ == "__main__":
    main()

"""Can this 8 GB laptop actually run gemma3:4b for extraction? Time it and compare to 1b."""
import json
import time
import urllib.request

CALL = ("Emergency call transcript:\n"
        "Operator: 112, what is your emergency?\n"
        "Caller: There has been a bike accident near Rohini Sector 4. A man is bleeding "
        "from his head and is not responding properly. Please send help fast.\n\n"
        "Return ONLY a JSON object with keys: type, severity, location, services, "
        "victims, hazards, emotion.")


def ask(model: str, prompt: str, timeout: int = 600):
    body = json.dumps({"model": model, "prompt": prompt, "stream": False,
                       "options": {"temperature": 0}}).encode()
    req = urllib.request.Request("http://localhost:11434/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read().decode())
    return time.time() - t0, d


for model in ("gemma3:1b", "gemma3:4b"):
    print("=" * 78)
    print(f"MODEL: {model}")
    print("=" * 78)
    try:
        secs, d = ask(model, CALL)
        print(f"  wall time     : {secs:.1f} s")
        print(f"  eval tokens   : {d.get('eval_count')}")
        ed = d.get("eval_duration") or 0
        if ed and d.get("eval_count"):
            print(f"  speed         : {d['eval_count']/(ed/1e9):.1f} tokens/sec")
        print(f"  load time     : {(d.get('load_duration') or 0)/1e9:.1f} s")
        print("  --- output ---")
        print("  " + (d.get("response", "").strip()[:700]).replace("\n", "\n  "))
    except Exception as e:
        print(f"  FAILED: {type(e).__name__}: {e}")
    print()

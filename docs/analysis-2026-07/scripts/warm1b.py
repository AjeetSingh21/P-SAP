"""Warm-run speed of gemma3:4b: is it fast enough to label a training set overnight?"""
import json
import time
import urllib.request

CALLS = [
    "Operator: 112, what is your emergency?\nCaller: A bike accident near Rohini Sector 4, "
    "a man is bleeding from his head and not responding. Send help fast.",
    "Operator: 112, what is your emergency?\nCaller: There's a fire in our building, second "
    "floor, Lajpat Nagar. Smoke everywhere, my mother can't walk down.",
    "Operator: 112 emergency.\nCaller: Do jhagda ho raha hai yahan, Karol Bagh market mein, "
    "ek aadmi ke paas chaku hai.",
]
P = ("Emergency call transcript:\n{c}\n\nReturn ONLY a JSON object with keys: type, "
     "severity, location, services, victims, hazards, emotion.")


def ask(model, prompt):
    body = json.dumps({"model": model, "prompt": prompt, "stream": False,
                       "options": {"temperature": 0}}).encode()
    req = urllib.request.Request("http://localhost:11434/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=900) as r:
        return time.time() - t0, json.loads(r.read().decode())


model = "gemma3:1b"
print(f"{model} -- 3 calls back to back (first includes load, rest are warm)\n")
warm = []
for i, c in enumerate(CALLS, 1):
    secs, d = ask(model, P.format(c=c))
    load = (d.get("load_duration") or 0) / 1e9
    ev = d.get("eval_count") or 0
    evd = (d.get("eval_duration") or 1) / 1e9
    print(f"call {i}: {secs:6.1f}s total | load {load:5.1f}s | {ev} tokens @ {ev/evd:.1f} tok/s")
    if i > 1:
        warm.append(secs)

if warm:
    avg = sum(warm) / len(warm)
    print(f"\nwarm average: {avg:.0f} s per call")
    for n in (200, 300, 500):
        print(f"  labelling {n} calls -> {n*avg/3600:.1f} hours")

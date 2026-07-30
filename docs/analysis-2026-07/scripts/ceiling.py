"""What size model actually fits on this 7.4 GB laptop? Measure, don't guess.

For each installed model: load it, read how much RAM Ollama says it needs, read how
much RAM Windows has left, and time a real extraction call.
"""
import json
import subprocess
import time
import urllib.request

CALL = ("Emergency call transcript:\n"
        "Operator: 112, what is your emergency?\n"
        "Caller: A bike accident near Rohini Sector 4, a man is bleeding from his head "
        "and not responding. Send help fast.\n\n"
        "Return ONLY a JSON object with keys: type, severity, location, services, "
        "victims, hazards, emotion.")


def free_gb() -> float:
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory"],
        capture_output=True, text=True).stdout.strip()
    return int(out) / 1024 / 1024


def ollama_ps() -> str:
    return subprocess.run(["ollama", "ps"], capture_output=True, text=True).stdout.strip()


def unload(model: str) -> None:
    body = json.dumps({"model": model, "keep_alive": 0}).encode()
    req = urllib.request.Request("http://localhost:11434/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=120).read()
    except Exception:
        pass
    time.sleep(3)


def ask(model: str):
    body = json.dumps({"model": model, "prompt": CALL, "stream": False,
                       "keep_alive": "5m", "options": {"temperature": 0}}).encode()
    req = urllib.request.Request("http://localhost:11434/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=1200) as r:
        return time.time() - t0, json.loads(r.read().decode())


MODELS = ["gemma3:1b", "gemma3:4b"]

print(f"Free RAM with nothing loaded: {free_gb():.2f} GB\n")

for m in MODELS:
    for other in MODELS:
        unload(other)
    base = free_gb()

    print("=" * 74)
    print(f"{m}")
    print("=" * 74)

    secs1, d1 = ask(m)                      # cold: includes load
    during = free_gb()
    secs2, d2 = ask(m)                      # warm

    ev, evd = d2.get("eval_count") or 0, (d2.get("eval_duration") or 1) / 1e9
    print(f"  ollama ps  : {ollama_ps().splitlines()[-1] if ollama_ps() else 'n/a'}")
    print(f"  free RAM   : {base:.2f} GB before  ->  {during:.2f} GB with model loaded")
    print(f"  RAM used   : ~{base - during:.2f} GB")
    print(f"  first call : {secs1:5.1f} s  (load {(d1.get('load_duration') or 0)/1e9:.1f} s)")
    print(f"  warm call  : {secs2:5.1f} s  @ {ev/evd:.1f} tokens/sec")
    print()

for m in MODELS:
    unload(m)
print(f"Free RAM after unloading everything: {free_gb():.2f} GB")

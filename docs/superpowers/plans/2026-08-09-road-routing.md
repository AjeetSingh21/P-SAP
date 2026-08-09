# Real Road Distances Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace straight-line distance with real road-network distance everywhere this system quotes one — the live console, the Streamlit app, and the coverage optimizer that decides which ambulance goes.

**Architecture:** Five layers in dependency order. `road_eta.enabled()` gains a three-state default so a self-hosted router switches itself on. The per-leg annotation currently living in `console/session.py` moves into `road_eta` so the console and Streamlit share one implementation rather than two mirrored copies. A new `coverage-optimizer/road_matrix.py` wraps OSRM's `/table` endpoint with chunking, an on-disk resumable cache and a refusal to bulk-hit the public server. `step3_traveltime.py` gains a road arm that re-fits the existing quantile calibration against road km and writes to `build/road/`. Finally steps 4–8 are re-run against both builds and the delta published.

**Tech Stack:** Python 3.12, `numpy`, `pandas`, `scipy.optimize`, `requests`, OSRM (local, via Docker). Tests are plain scripts that print a verdict and exit non-zero — no pytest.

**Spec:** `docs/superpowers/specs/2026-08-09-road-routing-design.md`

## Global Constraints

- **Live traffic is out of scope.** OSRM is a fixed speed profile per road class. No operator-facing string may describe its output as traffic-aware. The existing "About the two times" note in `console/static/app.js:551-556` is the model for this wording.
- **Never fall back to straight line and call it a road number.** In `road_eta.py` a `None` on failure is correct — a modelled time is always computed alongside and a caller must not lose their dispatch to a slow third party. In `road_matrix.py` there is no fallback and silence is corruption, so it aborts. The two modules make opposite choices deliberately; do not "fix" the inconsistency.
- **`coverage-optimizer/build/` is not written to by any task in this plan.** The road arm writes to `coverage-optimizer/build/road/`.
- **OSRM takes `lon,lat`** — the opposite order to every CSV in this repository. See `road_eta.py:116`.
- Run Python with `D:/PSAP/psap/call-agent/.venv/Scripts/python.exe`.
- Set `PYTHONIOENCODING=utf-8` on every command that prints non-ASCII — the Windows console default is cp1252.
- Commit directly to `main`. Do not create a branch.
- House test style: module docstring explaining *why*, data constants at the top, `main() -> int`, `raise SystemExit(main())`, one `PASS`/`FAIL` line per check, a `fails` list, a final count.
- New gate tests must be registered in `call-agent/run_tests.py`'s `GATES` list, and its docstring count updated — it has been corrected twice for exactly this.

---

### Task 1: A self-hosted router switches itself on

**Files:**
- Modify: `call-agent/frontend/road_eta.py:78-96` (`enabled` at 78-79, `status` at 86-96)
- Create: `call-agent/mtp2_eval/road_enable_test.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `road_eta.enabled() -> bool` and `road_eta.status() -> tuple[bool, str]`, both unchanged in signature. Task 2 depends on `enabled()` being switchable from the environment within one process.

**Why first:** every later task is unobservable while the feature is off.

- [ ] **Step 1: Write the failing test**

Create `call-agent/mtp2_eval/road_enable_test.py`:

```python
"""When is it legitimate for road ETAs to be ON without anyone asking?

WHY THIS EXISTS
---------------
Road ETAs have been implemented and off since 1f393b6, so nobody has seen them. The reason
they were off is real and must survive this change: using the PUBLIC router sends two Delhi
coordinates per call to a third party, and this project's headline promise is that
everything runs on your machine.

That reason does not apply to a router you host yourself. `PSAP_OSRM_URL` pointing at your
own instance IS the operator saying "nothing leaves my network" — there is no promise left
to protect and no reason to make them opt in twice.

So the default is three-state, and the case this test exists to pin is the LAST one: a
fresh clone with no local router must behave exactly as it does today. A regression there
would silently start shipping coordinates off-box for every user who never asked.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\road_enable_test.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import road_eta  # noqa: E402

LOCAL = "http://localhost:5000"

# (name, PSAP_ROAD_ETA, PSAP_OSRM_URL, expect_enabled)
CASES = [
    ("fresh clone, nothing set          -> OFF", None, None, False),
    ("public router, not asked for      -> OFF", None, "http://router.project-osrm.org", False),
    ("own router configured             -> ON",  None, LOCAL, True),
    ("own router, explicitly disabled   -> OFF", "0", LOCAL, False),
    ("public router, explicitly enabled -> ON",  "1", None, True),
    ("explicit 1 beats everything       -> ON",  "1", LOCAL, True),
]


def apply(flag: str | None, url: str | None) -> None:
    for key, val in (("PSAP_ROAD_ETA", flag), ("PSAP_OSRM_URL", url)):
        if val is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = val


def main() -> int:
    fails: list[str] = []
    saved = {k: os.environ.get(k) for k in ("PSAP_ROAD_ETA", "PSAP_OSRM_URL")}

    print("=" * 78)
    print("  when road ETAs are on, and when they are not")
    print("=" * 78)
    try:
        for name, flag, url, want in CASES:
            apply(flag, url)
            got = road_eta.enabled()
            ok = got is want
            if not ok:
                fails.append(f"{name}: enabled()={got}, wanted {want}")
            print(f"  {'PASS' if ok else 'FAIL'}  {name:42} -> {got}")

        print("\n" + "=" * 78)
        print("  the operator-facing string never claims live traffic")
        print("=" * 78)
        # OSRM answers from a fixed speed profile. An operator who reads "live" here quotes
        # it in a review as though a traffic-aware map produced it.
        for flag, url in ((None, LOCAL), ("1", None), (None, None)):
            apply(flag, url)
            _on, why = road_eta.status()
            bad = [w for w in ("live traffic", "real-time", "realtime") if w in why.lower()]
            ok = not bad
            if not ok:
                fails.append(f"status() claims {bad} in: {why!r}")
            print(f"  {'PASS' if ok else 'FAIL'}  {why[:60]}")
    finally:
        for key, val in saved.items():
            apply_val = val
            if apply_val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = apply_val

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails:
            print(f"    - {f}")
        return 1
    print(f"  All {len(CASES)} enable-policy checks pass.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: Run it to verify it fails**

```bash
call-agent/.venv/Scripts/python.exe call-agent/mtp2_eval/road_enable_test.py
```

Expected: FAIL on `own router configured -> ON` (today `enabled()` reads only `PSAP_ROAD_ETA`, so it returns False) and on `own router, explicitly disabled -> OFF` only if the first is wrongly fixed. The other four already pass.

- [ ] **Step 3: Make `enabled()` three-state**

Replace `road_eta.py:78-79`:

```python
def enabled() -> bool:
    """Is this on?

    Three states, not two. An explicit PSAP_ROAD_ETA always wins, in either direction.
    With it unset, a PSAP_OSRM_URL naming something other than the public demo server is
    taken as consent: a router you host is inside your own network, so the privacy reason
    this defaults off does not apply to it. A clone with neither variable set behaves
    exactly as it did before this function was touched.
    """
    flag = os.environ.get("PSAP_ROAD_ETA", "").strip().lower()
    if flag in {"1", "true", "yes", "on"}:
        return True
    if flag in {"0", "false", "no", "off"}:
        return False
    return base_url() != DEFAULT_OSRM
```

- [ ] **Step 4: Add the fourth `status()` string**

Replace the `if not enabled():` branch inside `status()` (`road_eta.py:88-90`) with:

```python
    if not enabled():
        return False, ("off — ETAs are the calibrated model. Set PSAP_ROAD_ETA=1 for real "
                       "road times (sends two coordinates per call to " + base_url() + "), "
                       "or point PSAP_OSRM_URL at your own OSRM instance, which switches "
                       "this on by itself and sends nothing off your network.")
```

And add, immediately before the final `return True, ...`:

```python
    if not os.environ.get("PSAP_ROAD_ETA", "").strip():
        return True, (f"on — real road times from your own router at {base_url()}. Nothing "
                      f"leaves your network. Road geometry, not traffic conditions.")
```

- [ ] **Step 5: Run the test to verify it passes**

```bash
call-agent/.venv/Scripts/python.exe call-agent/mtp2_eval/road_enable_test.py
```

Expected: all 6 cases PASS, all 3 strings PASS, exit 0.

- [ ] **Step 6: Register the gate and run the suite**

In `call-agent/run_tests.py`, add to `GATES` after the `turnout_test.py` entry (line 89):

```python
    ("road_enable_test.py", "road ETAs switch on for your own router, and stay off otherwise"),
```

Update the module docstring: `All eleven are GATES:` becomes `All twelve are GATES:`, add a matching docstring entry in the same position, and `The first nine finish in about twenty seconds` becomes `The first ten finish in about twenty seconds`.

```bash
call-agent/.venv/Scripts/python.exe call-agent/run_tests.py
```

Expected: `All gates pass.`, twelve gates listed. Needs Ollama serving and ~2 GB free.

- [ ] **Step 7: Commit**

```bash
git add call-agent/frontend/road_eta.py call-agent/mtp2_eval/road_enable_test.py call-agent/run_tests.py
git commit -m "A router you host yourself is consent, not a third party"
```

---

### Task 2: One road-leg implementation, not two mirrored ones

**Files:**
- Modify: `call-agent/frontend/road_eta.py` (add `annotate_legs`)
- Modify: `call-agent/console/session.py:196-238` (`_add_road_times` delegates)
- Modify: `call-agent/frontend/streamlit_app.py:958-967` (show the road columns)
- Create: `call-agent/mtp2_eval/road_parity_test.py`

**Interfaces:**
- Consumes: `road_eta.enabled()`, `road_eta.minutes()` from Task 1.
- Produces: `road_eta.annotate_legs(pts: dict, turnout_min: float) -> dict`. Returns the road fields as a plain dict — `road_travel_min`, `road_eta_min`, `road_km`, `road_hospital_min`, `road_hospital_km`, `road_source` — omitting any key whose leg the router could not answer. Empty dict when disabled. Task 5's documentation quotes these names.

**A deliberate departure from the spec.** The spec (section D) said to mirror the console's logic into Streamlit and assert the two agree, in the shape of `standdown_gate_test.py`. Writing it that way would create a third hand-mirrored pair in a codebase that has already been bitten twice by the first two. The gates are mirrored because the two apps genuinely compute units differently; the road legs are not — both already hold a `Dispatch` and both can call `leg_coords`. So the annotation moves into `road_eta` and both callers share it. The parity test stays, because it is cheap and it catches a future edit that reintroduces a local copy.

- [ ] **Step 1: Write the failing test**

Create `call-agent/mtp2_eval/road_parity_test.py`:

```python
"""The console and the Streamlit app must quote the same road numbers.

WHY THIS EXISTS
---------------
These two files carry mirrored logic by hand, and it has drifted twice. `session.py`'s own
docstring says "If the gates ever change in `streamlit_app.py`, they must change here too",
which is a comment doing a test's job. The injury gate landed in one before the other and
the difference was measured in ambulances.

Road ETAs were about to become the third mirrored pair. Instead `road_eta.annotate_legs`
is the single implementation and both apps call it. This test pins that: same points in,
same numbers out, and neither app computing its own.

The router is never contacted here. `annotate_legs` is driven through a stub so the test is
hermetic and runs in the twenty-second band of the suite.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\road_parity_test.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import road_eta  # noqa: E402

# Real Delhi coordinates, inside the bbox `_valid` enforces.
PTS = {"base": (28.6139, 77.2090), "scene": (28.5355, 77.3910), "hospital": (28.5672, 77.2100)}
TURNOUT = 2.18

# What the stub router returns for any leg. Distinct numbers so a swapped leg is visible.
STUB = {("base", "scene"): road_eta.Leg(minutes=9.0, km=7.5),
        ("scene", "hospital"): road_eta.Leg(minutes=6.0, km=4.25)}


def stub_minutes(a, b):
    if a == PTS["base"] and b == PTS["scene"]:
        return STUB[("base", "scene")]
    if a == PTS["scene"] and b == PTS["hospital"]:
        return STUB[("scene", "hospital")]
    return None


def main() -> int:
    fails: list[str] = []
    saved = os.environ.get("PSAP_ROAD_ETA")
    os.environ["PSAP_ROAD_ETA"] = "1"
    real_minutes = road_eta.minutes
    road_eta.minutes = stub_minutes                       # type: ignore[assignment]
    try:
        got = road_eta.annotate_legs(PTS, TURNOUT)

        print("=" * 78)
        print("  the fields, and what each one means")
        print("=" * 78)
        # road_eta_min carries turnout because the modelled eta_min does; road_hospital_min
        # does NOT, because the vehicle is already moving by then. turnout_test.py guards
        # the same asymmetry on the modelled side and it is easy to break here.
        want = {"road_travel_min": 9.0, "road_eta_min": 9.0 + TURNOUT, "road_km": 7.5,
                "road_hospital_min": 6.0, "road_hospital_km": 4.25}
        for key, expect in want.items():
            ok = abs(float(got.get(key, -999)) - expect) < 0.05
            if not ok:
                fails.append(f"{key}: got {got.get(key)!r}, wanted {expect}")
            print(f"  {'PASS' if ok else 'FAIL'}  {key:22} = {got.get(key)!r}")

        ok_src = "road_source" in got
        if not ok_src:
            fails.append("road_source missing — the operator cannot tell which router answered")
        print(f"  {'PASS' if ok_src else 'FAIL'}  road_source present")

        print("\n" + "=" * 78)
        print("  a leg the router cannot answer costs that leg only")
        print("=" * 78)
        partial = road_eta.annotate_legs({"base": PTS["base"], "scene": PTS["scene"],
                                          "hospital": None}, TURNOUT)
        ok_p = "road_eta_min" in partial and "road_hospital_min" not in partial
        if not ok_p:
            fails.append(f"a missing hospital cost the scene leg too: {partial!r}")
        print(f"  {'PASS' if ok_p else 'FAIL'}  no hospital -> scene leg survives")

        print("\n" + "=" * 78)
        print("  switched off, nothing is reported at all")
        print("=" * 78)
        os.environ["PSAP_ROAD_ETA"] = "0"
        off = road_eta.annotate_legs(PTS, TURNOUT)
        ok_off = off == {}
        if not ok_off:
            fails.append(f"disabled but returned {off!r}")
        print(f"  {'PASS' if ok_off else 'FAIL'}  disabled -> {off!r}")
        os.environ["PSAP_ROAD_ETA"] = "1"

        print("\n" + "=" * 78)
        print("  neither app computes its own road numbers")
        print("=" * 78)
        # A future edit that reintroduces a hand-mirrored copy shows up as one of these
        # files calling road_eta.minutes directly again.
        for name in ("console/session.py", "frontend/streamlit_app.py"):
            src = (Path(__file__).resolve().parents[1] / name).read_text(encoding="utf-8")
            ok_s = "road_eta.minutes(" not in src
            if not ok_s:
                fails.append(f"{name} calls road_eta.minutes directly — that is the mirror "
                             f"this task removed; call annotate_legs instead")
            print(f"  {'PASS' if ok_s else 'FAIL'}  {name} delegates")
    finally:
        road_eta.minutes = real_minutes                   # type: ignore[assignment]
        if saved is None:
            os.environ.pop("PSAP_ROAD_ETA", None)
        else:
            os.environ["PSAP_ROAD_ETA"] = saved

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails:
            print(f"    - {f}")
        return 1
    print("  Road legs are computed once and quoted identically by both apps.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: Run it to verify it fails**

```bash
call-agent/.venv/Scripts/python.exe call-agent/mtp2_eval/road_parity_test.py
```

Expected: FAIL with `AttributeError: module 'road_eta' has no attribute 'annotate_legs'`.

- [ ] **Step 3: Add `annotate_legs` to `road_eta.py`**

Append to `road_eta.py`, immediately before `def reset()`:

```python
def annotate_legs(pts: dict, turnout_min: float) -> dict:
    """Road time and distance for the two legs of a dispatch chain.

    `pts` is `{"base": (lat, lon) | None, "scene": ..., "hospital": ...}` — exactly what
    `fleet_dispatcher.leg_coords` returns. Returns only the keys it could fill:

        road_travel_min, road_eta_min, road_km     base -> scene
        road_hospital_min, road_hospital_km        scene -> hospital
        road_source                                which router answered

    `road_eta_min` carries `turnout_min` and `road_hospital_min` deliberately does not.
    The modelled `eta_min` counts mobilisation, so the road figure must too or the two are
    different quantities sitting next to each other on a screen. By the hospital leg the
    vehicle is already moving and there is nothing to mobilise.

    Lives here rather than in either app because both need it and hand-mirroring is how
    the injury gate came to exist in one file and not the other.
    """
    if not enabled():
        return {}
    out: dict = {}
    base, scene, hosp = pts.get("base"), pts.get("scene"), pts.get("hospital")
    if base and scene:
        leg = minutes(base, scene)
        if leg:
            out["road_travel_min"] = round(leg.minutes, 1)
            out["road_eta_min"] = round(leg.minutes + turnout_min, 1)
            out["road_km"] = round(leg.km, 1)
    if scene and hosp:
        leg = minutes(scene, hosp)
        if leg:
            out["road_hospital_min"] = round(leg.minutes, 1)
            out["road_hospital_km"] = round(leg.km, 1)
    if out:
        out["road_source"] = base_url()
    return out
```

- [ ] **Step 4: Make `session.py` delegate**

Replace the body of `_add_road_times` after its docstring (`session.py:215-238`) with:

```python
    try:
        pts = fleet.get_dispatcher().leg_coords(disp)
    except Exception:                                # noqa: BLE001 — never fatal
        return
    assignment.update(road_eta.annotate_legs(pts, fleet.TURNOUT_MIN))
```

Leave the docstring above it untouched — it documents the field names and is still accurate.

- [ ] **Step 5: Show the road columns in Streamlit**

In `streamlit_app.py`, replace the units dataframe at lines 960-967:

```python
    road = road_eta.annotate_legs(fd.leg_coords(d), fleet.TURNOUT_MIN)
    rows = []
    for a in d.assignments:
        row = {
            "Unit": a.unit,
            "From base": a.base_name,
            "ETA to scene": f"{a.eta_min:.1f} min",
            "Can still make 30 min": "✅" if a.within_budget else "❌",
        }
        # Two ETAs, labelled. The modelled one is a straight line with a fitted detour
        # factor; the road one is an actual route. Showing one number and letting the
        # operator guess which they are looking at is how "about 10 minutes" gets quoted
        # in a review as though a map produced it. Same wording as the console.
        if "road_eta_min" in road:
            row["By road, to scene"] = (f"{road['road_eta_min']:.1f} min"
                                        + (f" · {road['road_km']:.1f} km" if "road_km" in road else ""))
        rows.append(row)
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    if road:
        st.caption(
            "**About the two times** — *ETA to scene* is the calibrated model: a straight "
            "line, a fitted detour factor and real Delhi response times. *By road* is an "
            "actual route from " + road["road_source"] + ". Road geometry, not traffic "
            "conditions — neither figure knows about a jam.")
```

Add the import beside the existing `import fleet_dispatcher as fleet` at line 70:

```python
import road_eta                                    # noqa: E402  opt-in real road times
```

- [ ] **Step 6: Run the test to verify it passes**

```bash
call-agent/.venv/Scripts/python.exe call-agent/mtp2_eval/road_parity_test.py
```

Expected: all checks PASS, exit 0.

- [ ] **Step 7: Register the gate and run the suite**

Add to `GATES` in `run_tests.py`, after the `road_enable_test.py` entry:

```python
    ("road_parity_test.py", "the console and Streamlit quote the same road numbers"),
```

Update the docstring counts: twelve becomes thirteen, and `The first ten` becomes `The first eleven`.

```bash
call-agent/.venv/Scripts/python.exe call-agent/run_tests.py
```

Expected: `All gates pass.`, thirteen gates. Watch `turnout_test.py` — it guards the mobilisation asymmetry this task touches.

- [ ] **Step 8: Commit**

```bash
git add call-agent/frontend/road_eta.py call-agent/console/session.py call-agent/frontend/streamlit_app.py call-agent/mtp2_eval/road_parity_test.py call-agent/run_tests.py
git commit -m "Two apps quoting road times, one implementation between them"
```

---

### Task 3: A bulk router client that refuses to be reckless

**Files:**
- Create: `coverage-optimizer/road_matrix.py`
- Create: `coverage-optimizer/road_matrix_test.py`

**Interfaces:**
- Consumes: nothing from earlier tasks. `road_eta.py` is deliberately not reused — it is a per-call client with a fallback, and this is a bulk client without one.
- Produces:
  - `road_matrix.table(src, dst, cache=None, fetch=None) -> tuple[np.ndarray, np.ndarray]` — `(km, minutes)`, each shaped `(len(src), len(dst))`. `src`/`dst` are sequences of `(lat, lon)`.
  - `road_matrix.MAX_COORDS: int`, `road_matrix.PUBLIC_HOST: str`, `road_matrix.BulkRefused` (an `Exception` subclass).
  Task 4 consumes `table`.

**Why the public server is refused:** 202,536 pairs. `router.project-osrm.org` is a demo instance and is not intended for it. No flag in this plan overrides the refusal.

- [ ] **Step 1: Write the failing test**

Create `coverage-optimizer/road_matrix_test.py`:

```python
"""Does the bulk router client return the matrix it thinks it does?

WHY THIS EXISTS
---------------
Three things here fail silently and produce a full, plausible, wrong matrix:

  * OSRM takes lon,lat. Every CSV in this repository is lat,lon. Swapping them yields a
    confident answer about the wrong continent, and at 174x990 nobody reads the numbers.
  * Chunking. The matrix is assembled from blocks because a table request caps the
    coordinates it accepts. An off-by-one in the reassembly transposes or shifts a block,
    and the result still has the right shape and plausible magnitudes.
  * Resuming. The run is long enough to be interrupted. A resume that misplaces a block is
    the same failure arriving later.

None of these raise. All of them change which ambulance gets sent. So this drives the
client through a STUB router with a known analytic answer, where a wrong assembly is
arithmetically detectable.

    call-agent\\.venv\\Scripts\\python.exe coverage-optimizer\\road_matrix_test.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import road_matrix as rm  # noqa: E402

# A stub "router" whose answer is a known function of the coordinates, so a misassembled
# block is visibly wrong rather than merely plausible. Distance is deliberately asymmetric
# in lat and lon so a transpose cannot hide.
def stub_fetch(src, dst):
    d = np.array([[1000.0 * (100 * (b[0] - a[0]) + (b[1] - a[1])) for b in dst] for a in src])
    return {"distances": np.abs(d).tolist(), "durations": (np.abs(d) / 10.0).tolist()}


def expected(src, dst):
    km = np.abs(np.array([[100 * (b[0] - a[0]) + (b[1] - a[1]) for b in dst] for a in src]))
    return km, km * 100.0 / 60.0


def grid(n: int, lat0: float) -> list[tuple[float, float]]:
    return [(lat0 + i * 0.01, 77.0 + i * 0.013) for i in range(n)]


def main() -> int:
    fails: list[str] = []

    print("=" * 78)
    print("  1. a chunked matrix equals the unchunked one")
    print("=" * 78)
    src, dst = grid(7, 28.5), grid(11, 28.7)
    want_km, want_min = expected(src, dst)
    for max_coords in (200, 8, 4):
        rm.MAX_COORDS = max_coords
        with tempfile.TemporaryDirectory() as tmp:
            got_km, got_min = rm.table(src, dst, cache=Path(tmp) / "c", fetch=stub_fetch)
        ok = (np.allclose(got_km, want_km, atol=1e-6)
              and np.allclose(got_min, want_min, atol=1e-6)
              and got_km.shape == (len(src), len(dst)))
        if not ok:
            fails.append(f"MAX_COORDS={max_coords}: chunked result differs from analytic")
        print(f"  {'PASS' if ok else 'FAIL'}  MAX_COORDS={max_coords:3}  shape={got_km.shape}")

    print("\n" + "=" * 78)
    print("  2. lat/lon order reaches the router as lon,lat")
    print("=" * 78)
    seen: list = []

    def order_fetch(s, d):
        seen.append((list(s), list(d)))
        return stub_fetch(s, d)

    rm.MAX_COORDS = 200
    with tempfile.TemporaryDirectory() as tmp:
        rm.table([(28.6139, 77.2090)], [(28.5355, 77.3910)],
                 cache=Path(tmp) / "c", fetch=order_fetch)
    # `fetch` receives (lat, lon) tuples; building the lon,lat URL is the fetcher's job and
    # is asserted in check 3. What must hold here is that nothing upstream pre-swapped them.
    ok_ord = seen and seen[0][0][0] == (28.6139, 77.2090)
    if not ok_ord:
        fails.append(f"coordinates were altered before reaching fetch: {seen[:1]!r}")
    print(f"  {'PASS' if ok_ord else 'FAIL'}  fetch receives unmodified (lat, lon)")

    print("\n" + "=" * 78)
    print("  3. the URL the real fetcher builds is lon,lat")
    print("=" * 78)
    url = rm.build_url("http://localhost:5000", [(28.6139, 77.2090)], [(28.5355, 77.3910)])
    # Longitude first. 77.209 must appear before 28.6139, or the request describes a point
    # off the coast of Somalia.
    ok_url = url.index("77.209") < url.index("28.6139")
    if not ok_url:
        fails.append(f"URL is lat,lon — the wrong order for OSRM: {url}")
    print(f"  {'PASS' if ok_url else 'FAIL'}  {url[:72]}")

    print("\n" + "=" * 78)
    print("  4. an interrupted run resumes to the same matrix")
    print("=" * 78)
    calls = {"n": 0}

    def flaky(s, d):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("router went away mid-run")
        return stub_fetch(s, d)

    rm.MAX_COORDS = 4
    with tempfile.TemporaryDirectory() as tmp:
        cache = Path(tmp) / "c"
        try:
            rm.table(src, dst, cache=cache, fetch=flaky)
        except Exception:                                 # noqa: BLE001 — expected
            pass
        got_km, got_min = rm.table(src, dst, cache=cache, fetch=stub_fetch)
    ok_res = np.allclose(got_km, want_km, atol=1e-6) and np.allclose(got_min, want_min, atol=1e-6)
    if not ok_res:
        fails.append("resumed matrix differs from the uninterrupted one")
    print(f"  {'PASS' if ok_res else 'FAIL'}  interrupted then resumed, {calls['n']} fetches")

    print("\n" + "=" * 78)
    print("  5. bulk work against the public demo server is refused")
    print("=" * 78)
    try:
        rm.check_host(rm.PUBLIC_HOST)
        ok_ref = False
        fails.append("the public demo server was accepted for a bulk run")
    except rm.BulkRefused:
        ok_ref = True
    print(f"  {'PASS' if ok_ref else 'FAIL'}  {rm.PUBLIC_HOST} refused")
    try:
        rm.check_host("http://localhost:5000")
        ok_loc = True
    except rm.BulkRefused:
        ok_loc = False
        fails.append("a local router was refused")
    print(f"  {'PASS' if ok_loc else 'FAIL'}  localhost accepted")

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails:
            print(f"    - {f}")
        return 1
    print("  Chunking, coordinate order, resume and the public-host refusal all hold.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: Run it to verify it fails**

```bash
call-agent/.venv/Scripts/python.exe coverage-optimizer/road_matrix_test.py
```

Expected: FAIL with `ModuleNotFoundError: No module named 'road_matrix'`.

- [ ] **Step 3: Write `road_matrix.py`**

Create `coverage-optimizer/road_matrix.py`:

```python
"""Road distances for a whole source x destination block, from OSRM's /table endpoint.

WHY THIS IS NOT `call-agent/frontend/road_eta.py`
-------------------------------------------------
That module is a per-call client and its contract is that failure is never fatal: a router
that is slow or down returns None, the caller falls back to the calibrated model, and a
caller on the phone does not lose their dispatch to a third party having a bad day.

This module has the opposite contract. There is no fallback here. If a block cannot be
fetched, the matrix is incomplete, and an incomplete travel-time matrix that is quietly
filled with straight-line numbers is indistinguishable from a correct one — while changing
which ambulance is sent to which incident. So this raises, loudly, and the build stops.

Do not "fix" the inconsistency between the two modules. It is the point.

WHY /table
----------
The optimizer needs 174x174 base->zone and 174x990 zone->hospital: 202,536 pairs. Against
/route that is 202,536 requests, which is why `road_eta.py`'s docstring says a router is out
of the question for the optimizer. /table returns a whole block per request, which turns it
into roughly 120 — and that is the only reason this is tractable.

    python coverage-optimizer/road_matrix.py --selftest
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

try:
    import requests
except Exception:                                    # noqa: BLE001
    requests = None                                  # type: ignore[assignment]

PUBLIC_HOST = "router.project-osrm.org"

# Total coordinates a single /table request may carry (sources + destinations). The public
# demo caps this at 100; a self-hosted instance is whatever you passed to --max-table-size.
MAX_COORDS = 100

_RETRIES = 3
_BACKOFF_S = 2.0


class BulkRefused(Exception):
    """Raised rather than sending a bulk workload somewhere it does not belong."""


def check_host(base_url: str) -> None:
    """Refuse to point 202,536 pairs at a public demo server.

    Not a rate-limit workaround and not overridable. The demo instance is a courtesy; a
    bulk build belongs on a router you run. `PSAP_OSRM_URL=http://localhost:5000` after
    `docker run -p 5000:5000 osrm/osrm-backend osrm-routed --algorithm mld /data/delhi.osrm`.
    """
    if PUBLIC_HOST in base_url:
        raise BulkRefused(
            f"{base_url} is the public OSRM demo server and this is a bulk matrix build "
            f"(hundreds of thousands of pairs). Run your own router and set PSAP_OSRM_URL. "
            f"There is no flag to override this.")


def build_url(base_url: str, src, dst) -> str:
    """The /table URL for one block.

    OSRM takes lon,lat. Every CSV in this repository is lat,lon. Getting this backwards
    produces a complete, confident matrix describing somewhere else entirely, which is why
    it is built in one named function with a test on it.
    """
    coords = ";".join(f"{p[1]},{p[0]}" for p in list(src) + list(dst))
    s_idx = ";".join(str(i) for i in range(len(src)))
    d_idx = ";".join(str(i + len(src)) for i in range(len(dst)))
    return (f"{base_url.rstrip('/')}/table/v1/driving/{coords}"
            f"?sources={s_idx}&destinations={d_idx}&annotations=duration,distance")


def http_fetch(base_url: str, timeout: float = 60.0):
    """A `fetch(src, dst) -> {"distances": [[m]], "durations": [[s]]}` bound to a router."""
    check_host(base_url)
    if requests is None:
        raise RuntimeError("`requests` is not installed, so no router can be reached.")

    def fetch(src, dst):
        url = build_url(base_url, src, dst)
        last = None
        for attempt in range(_RETRIES):
            try:
                r = requests.get(url, timeout=timeout)
                if r.status_code == 200:
                    body = r.json() or {}
                    if body.get("code") == "Ok":
                        return body
                    last = RuntimeError(f"OSRM said {body.get('code')}: {body.get('message')}")
                else:
                    last = RuntimeError(f"HTTP {r.status_code}")
            except Exception as exc:                 # noqa: BLE001
                last = exc
            time.sleep(_BACKOFF_S * (attempt + 1))
        raise RuntimeError(f"router failed after {_RETRIES} attempts: {last}")

    return fetch


def _blocks(n: int, size: int):
    return [(i, min(i + size, n)) for i in range(0, n, size)]


def table(src, dst, cache: Path | None = None, fetch=None):
    """Road (km, minutes) for every src x dst pair. Both arrays are (len(src), len(dst)).

    Fetches in blocks and writes the partial result after each one, so an interrupted run
    resumes instead of restarting. A block that cannot be fetched raises: see the module
    docstring for why there is no fallback here.
    """
    src, dst = list(src), list(dst)
    n_s, n_d = len(src), len(dst)
    if fetch is None:
        raise ValueError("no fetch given — pass road_matrix.http_fetch(base_url)")

    km = np.full((n_s, n_d), np.nan)
    mins = np.full((n_s, n_d), np.nan)
    if cache is not None:
        cache = Path(cache)
        cache.mkdir(parents=True, exist_ok=True)
        if (cache / "km.npy").exists():
            prev_km, prev_min = np.load(cache / "km.npy"), np.load(cache / "min.npy")
            if prev_km.shape == km.shape:
                km, mins = prev_km, prev_min

    # Half the budget to each side. Equal blocks keep the request count near its minimum
    # for a square-ish problem and make the arithmetic easy to check by hand.
    side = max(1, MAX_COORDS // 2)
    todo = [(a, b) for a in _blocks(n_s, side) for b in _blocks(n_d, side)]
    done = 0
    for (s0, s1), (d0, d1) in todo:
        done += 1
        if not np.isnan(km[s0:s1, d0:d1]).any():
            continue                                  # already have this block
        body = fetch(src[s0:s1], dst[d0:d1])
        dist = np.asarray(body["distances"], dtype=float) / 1000.0
        dur = np.asarray(body["durations"], dtype=float) / 60.0
        if dist.shape != (s1 - s0, d1 - d0):
            raise RuntimeError(
                f"router returned {dist.shape} for a {(s1 - s0, d1 - d0)} block — the "
                f"sources/destinations indices and the block do not agree")
        km[s0:s1, d0:d1] = dist
        mins[s0:s1, d0:d1] = dur
        if cache is not None:
            np.save(cache / "km.npy", km)
            np.save(cache / "min.npy", mins)
            (cache / "progress.json").write_text(
                json.dumps({"blocks_done": done, "blocks_total": len(todo)}))

    if np.isnan(km).any():
        raise RuntimeError(f"{int(np.isnan(km).sum())} pairs were never filled — refusing "
                           f"to return a matrix with holes in it")
    return km, mins
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
call-agent/.venv/Scripts/python.exe coverage-optimizer/road_matrix_test.py
```

Expected: all five checks PASS, exit 0.

- [ ] **Step 5: Commit**

```bash
git add coverage-optimizer/road_matrix.py coverage-optimizer/road_matrix_test.py
git commit -m "A bulk router client with no fallback, because silence here is corruption"
```

---

### Task 4: Re-fit the calibration on road km

**Files:**
- Modify: `coverage-optimizer/step3_traveltime.py` (`calibrate` gains a distance argument; a `--road` arm added to `main`)
- Create: `coverage-optimizer/road_sanity_test.py`

**Interfaces:**
- Consumes: `road_matrix.table` from Task 3.
- Produces: `coverage-optimizer/build/road/` containing `traveltime_params.json`, `tt_base_to_zone.npy`, `tt_zone_to_hospital.npy`, `zone_hospital_time.csv`, `road_km_base_zone.npy`, `road_km_zone_hospital.npy`. Task 5 consumes all of them.

**The decision this task implements:** the fit stays, the regressor changes. `calibrate` currently derives its distance sample inside itself via `haversine_matrix`. It gains an optional precomputed `dist` so the road arm can hand it road km without duplicating the quantile machinery.

**Prerequisite:** a local OSRM. Without it, stop and report — do not proceed with straight-line numbers written into `build/road/`.

```bash
docker run -t -v "%cd%/osrm:/data" osrm/osrm-backend osrm-extract -p /opt/car.lua /data/delhi.osm.pbf
docker run -t -v "%cd%/osrm:/data" osrm/osrm-backend osrm-partition /data/delhi.osrm
docker run -t -v "%cd%/osrm:/data" osrm/osrm-backend osrm-customize /data/delhi.osrm
docker run -p 5000:5000 -v "%cd%/osrm:/data" osrm/osrm-backend osrm-routed --algorithm mld --max-table-size 1000 /data/delhi.osrm
```

Then `set PSAP_OSRM_URL=http://localhost:5000`. `--max-table-size 1000` matters: leave it at the default and `MAX_COORDS` must drop to 100 and the run takes ten times as many requests.

- [ ] **Step 1: Write the failing sanity test**

Create `coverage-optimizer/road_sanity_test.py`:

```python
"""Is the road matrix a road matrix, or is it something else with the right shape?

WHY THIS EXISTS
---------------
A travel-time matrix is 172,260 numbers nobody reads. Every way of getting it wrong —
swapped coordinates, the wrong OSM extract, metres read as kilometres, a transposed block —
produces a complete matrix of plausible-looking numbers that changes which ambulance is
sent. There is no error message and no crash.

One invariant catches nearly all of it and costs nothing: A ROAD ROUTE CANNOT BE SHORTER
THAN THE GREAT CIRCLE. Roads bend, the earth does not. So road_km >= haversine_km for every
pair, and a violation means the geometry is not what we think it is.

The second check is the loose upper bound. A road route much longer than the straight line
means the router could not find a way through and went round — a handful is real (the
Yamuna, the cantonment), thousands means the extract does not cover the city.

    call-agent\\.venv\\Scripts\\python.exe coverage-optimizer\\road_sanity_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config as C  # noqa: E402
from step3_traveltime import haversine_matrix  # noqa: E402

ROAD = C.BUILD / "road"

# A route may bend, but a route ten times the straight line means the router went round
# something enormous. A few are real; a lot means a bad extract.
DETOUR_ALARM = 10.0
MAX_ALARMING_FRACTION = 0.01


def main() -> int:
    if not (ROAD / "road_km_base_zone.npy").exists():
        print(f"  no road build at {ROAD} — run step3_traveltime.py --road first")
        return 2

    fails: list[str] = []
    zones = pd.read_csv(C.BUILD / "zones.csv")
    hospitals = pd.read_csv(C.BUILD / "hospitals.csv")
    bases = pd.read_csv(C.BUILD / "bases.csv")

    pairs = [
        ("base -> zone", np.load(ROAD / "road_km_base_zone.npy"),
         haversine_matrix(bases["lat"], bases["lon"], zones["lat"], zones["lon"])),
        ("zone -> hospital", np.load(ROAD / "road_km_zone_hospital.npy"),
         haversine_matrix(zones["lat"], zones["lon"], hospitals["lat"], hospitals["lon"])),
    ]

    print("=" * 78)
    print("  1. no road route is shorter than the great circle")
    print("=" * 78)
    for name, road, straight in pairs:
        if road.shape != straight.shape:
            fails.append(f"{name}: road {road.shape} vs straight {straight.shape}")
            print(f"  FAIL  {name:18} shape mismatch {road.shape} vs {straight.shape}")
            continue
        # 50 m of slack: OSRM snaps to the nearest routable way, so a point beside the road
        # legitimately produces a route a few metres shorter than the exact great circle.
        bad = int((road < straight - 0.05).sum())
        ok = bad == 0
        if not ok:
            worst = float((straight - road).max())
            fails.append(f"{name}: {bad} pairs shorter than straight line, worst by "
                         f"{worst:.2f} km — check coordinate order and the OSM extract")
        print(f"  {'PASS' if ok else 'FAIL'}  {name:18} {bad} of {road.size:,} shorter than straight")

    print("\n" + "=" * 78)
    print("  2. detours are bends, not the router giving up")
    print("=" * 78)
    for name, road, straight in pairs:
        if road.shape != straight.shape:
            continue
        ratio = road / np.maximum(straight, 0.05)
        frac = float((ratio > DETOUR_ALARM).mean())
        ok = frac <= MAX_ALARMING_FRACTION
        if not ok:
            fails.append(f"{name}: {frac:.1%} of routes exceed {DETOUR_ALARM}x the straight "
                         f"line — the extract probably does not cover the whole area")
        print(f"  {'PASS' if ok else 'FAIL'}  {name:18} {frac:.2%} above {DETOUR_ALARM}x "
              f"(median {float(np.median(ratio)):.2f}x)")

    print("\n" + "=" * 78)
    print("  3. nothing is missing")
    print("=" * 78)
    for name, road, _s in pairs:
        n_nan = int(np.isnan(road).sum())
        ok = n_nan == 0
        if not ok:
            fails.append(f"{name}: {n_nan} unfilled pairs")
        print(f"  {'PASS' if ok else 'FAIL'}  {name:18} {n_nan} NaN")

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails:
            print(f"    - {f}")
        return 1
    print("  The road matrices are geometrically consistent with the coordinates.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: Run it to verify it reports the build is missing**

```bash
call-agent/.venv/Scripts/python.exe coverage-optimizer/road_sanity_test.py
```

Expected: exit 2, `no road build at ... — run step3_traveltime.py --road first`. This is the correct pre-implementation state, not a pass.

- [ ] **Step 3: Let `calibrate` take a distance sample**

In `step3_traveltime.py`, change the signature and the first statement of `calibrate`:

```python
def calibrate(zones, crashes, response_times, dist=None):
    """Fit travel_minutes = turnout + minutes_per_km * distance_km.

    `dist` is one distance per crash: how far it was from the unit that serves it. Passing
    it in is what lets the road arm re-use this fit unchanged. Left None, it is the
    straight-line distance to the nearest police station, which is what every published
    number in this project was fitted on.

    The fit itself does not care which metric it is given — it is an order-statistics
    match between a distance distribution and a time distribution. What matters is that
    the SAME metric is used to build the matrices afterwards, or the slope is applied to a
    quantity it was not measured against.
    """
    if dist is None:
        # Real distance sample: each crash to its nearest police station.
        dist = haversine_matrix(
            crashes["lat"], crashes["lon"], zones["lat"], zones["lon"]
        ).min(axis=1)
```

Then, in the returned dict, rename the metric-specific key so the road arm cannot be read as the straight-line one. Replace `"minutes_per_straightline_km": minutes_per_km,` with:

```python
        "minutes_per_km": minutes_per_km,
        "distance_metric": "straight_line" if dist is None else "supplied",
```

Keep `"minutes_per_straightline_km": minutes_per_km,` **as well** — `travel_minutes()` and any downstream reader still expect it, and removing it is a separate change with its own blast radius.

- [ ] **Step 4: Add the road arm to `main`**

At the top of `step3_traveltime.py`, beside the other imports:

```python
import os
import sys

import road_matrix
```

Then replace `def main():` with `def main(road: bool = False):` and insert, immediately after `crashes = load_crash_points()`:

```python
    road_dir = C.BUILD / "road"
    if road:
        base_url = os.environ.get("PSAP_OSRM_URL", "")
        if not base_url:
            print("  PSAP_OSRM_URL is not set. The road arm needs a router you host —\n"
                  "  see the plan for the four docker commands. Refusing to write road\n"
                  "  numbers that are secretly straight lines.")
            return 2
        road_matrix.check_host(base_url)
        fetch = road_matrix.http_fetch(base_url)
        road_dir.mkdir(parents=True, exist_ok=True)
        print(f"  router               : {base_url}")
```

Immediately after the `params, dist, ... = calibrate(...)` call, add the road replacement of the distance sample. Insert **before** that call instead:

```python
    if road:
        # The fit needs one distance per crash: how far it was from the unit that serves
        # it. Doing that in road km for all 2,270 x 174 pairs is 395,000 routes, far more
        # than the matrices themselves. So the candidates are narrowed by straight line
        # first — the nearest station by road is almost always among the nearest few by
        # air — and only those are routed. K=5 rather than 1 because "nearest by air" and
        # "nearest by road" genuinely differ across a river, which is the entire reason
        # this arm exists.
        K = 5
        d_air = haversine_matrix(crashes["lat"], crashes["lon"], zones["lat"], zones["lon"])
        near = np.argsort(d_air, axis=1)[:, :K]
        crash_pts = list(zip(crashes["lat"], crashes["lon"]))
        zone_pts = list(zip(zones["lat"], zones["lon"]))
        cand = sorted({int(j) for row in near for j in row})
        km_cr, _min_cr = road_matrix.table(
            crash_pts, [zone_pts[j] for j in cand],
            cache=road_dir / "cache_crash_zone", fetch=fetch)
        col = {j: i for i, j in enumerate(cand)}
        dist = np.array([min(km_cr[i, col[int(j)]] for j in near[i])
                         for i in range(len(crash_pts))])
        np.save(road_dir / "road_km_crash_nearest.npy", dist)
        print(f"  crash->station road km: median {float(np.median(dist)):.2f} "
              f"(straight line was {float(np.median(d_air.min(axis=1))):.2f})")
    else:
        dist = None
```

and change the call itself to pass it:

```python
    params, dist, d_all, t_all, d_q, t_q, coeffs = calibrate(
        zones, crashes, response_times, dist=dist
    )
```

Then replace the four write sites so the road arm writes to `road_dir`. Replace `(C.BUILD / "traveltime_params.json").write_text(...)` with:

```python
    out_dir = road_dir if road else C.BUILD
    params["distance_metric"] = "osrm_road_km" if road else "straight_line"
    (out_dir / "traveltime_params.json").write_text(json.dumps(params, indent=2))
```

and the matrix block (lines 92-100 of `main`) with:

```python
    bases = zones[["zone_id", "station_name", "lat", "lon"]].copy()
    bases = bases.rename(columns={"zone_id": "base_id"})
    if not road:
        bases.to_csv(C.BUILD / "bases.csv", index=False)   # identical either way; written once

    base_pts = list(zip(bases["lat"], bases["lon"]))
    zone_pts = list(zip(zones["lat"], zones["lon"]))
    hosp_pts = list(zip(hospitals["lat"], hospitals["lon"]))

    if road:
        d_base_zone, _ = road_matrix.table(base_pts, zone_pts,
                                           cache=road_dir / "cache_base_zone", fetch=fetch)
        np.save(road_dir / "road_km_base_zone.npy", d_base_zone)
        d_zone_hosp, _ = road_matrix.table(zone_pts, hosp_pts,
                                           cache=road_dir / "cache_zone_hosp", fetch=fetch)
        np.save(road_dir / "road_km_zone_hospital.npy", d_zone_hosp)
    else:
        d_base_zone = haversine_matrix(bases["lat"], bases["lon"], zones["lat"], zones["lon"])
        d_zone_hosp = haversine_matrix(zones["lat"], zones["lon"],
                                       hospitals["lat"], hospitals["lon"])

    np.save(out_dir / "tt_base_to_zone.npy", travel_minutes(d_base_zone, params))
    np.save(out_dir / "tt_zone_to_hospital.npy", travel_minutes(d_zone_hosp, params))
```

The raw road km are saved as well as the fitted times so the fit can be re-derived without a second router run.

Finally, at the bottom of the file, replace the `main()` entry point:

```python
if __name__ == "__main__":
    raise SystemExit(main(road="--road" in sys.argv) or 0)
```

- [ ] **Step 5: Confirm the straight-line arm is byte-identical**

Before running the road arm, prove the refactor changed nothing:

```bash
call-agent/.venv/Scripts/python.exe -c "import shutil; shutil.copytree('coverage-optimizer/build','coverage-optimizer/build_before',dirs_exist_ok=True)"
call-agent/.venv/Scripts/python.exe coverage-optimizer/step3_traveltime.py
call-agent/.venv/Scripts/python.exe -c "import numpy as np; [print(f, np.allclose(np.load('coverage-optimizer/build/'+f), np.load('coverage-optimizer/build_before/'+f))) for f in ('tt_base_to_zone.npy','tt_zone_to_hospital.npy')]"
```

Expected: both `True`. If either is `False`, the refactor changed the published model and must be fixed before going further. Then remove the copy:

```bash
call-agent/.venv/Scripts/python.exe -c "import shutil; shutil.rmtree('coverage-optimizer/build_before')"
```

- [ ] **Step 6: Run the road arm**

With the router up and `PSAP_OSRM_URL` set:

```bash
call-agent/.venv/Scripts/python.exe coverage-optimizer/step3_traveltime.py --road
```

Expected: the crash→station median line, then two matrix builds. It resumes from `build/road/cache_*` if interrupted. Record the fitted `turnout_min` and `minutes_per_km`, and the median road-vs-air distance, in your report.

- [ ] **Step 7: Run the sanity test**

```bash
call-agent/.venv/Scripts/python.exe coverage-optimizer/road_sanity_test.py
```

Expected: all three checks PASS. **A failure on check 1 means the coordinate order is wrong** — do not proceed, and do not adjust the tolerance to make it pass.

- [ ] **Step 8: Commit**

```bash
git add coverage-optimizer/step3_traveltime.py coverage-optimizer/road_sanity_test.py
git commit -m "The same fit, asked about roads instead of straight lines"
```

Note: `build/road/` is generated and should not be committed unless `.gitignore` already tracks build outputs — check `git status` and follow whatever `coverage-optimizer/build/` does today.

---

### Task 5: Measure the difference, then publish it

**Files:**
- Create: `coverage-optimizer/compare_road_vs_straight.py`
- Modify: `PROJECT_STATUS.md`

**Interfaces:**
- Consumes: `build/` and `build/road/` from Task 4.
- Produces: a printed comparison and a documented result. No code depends on this task.

**This task does not replace anything.** Whether the road build becomes the published one is a decision to take after reading the delta.

- [ ] **Step 1: Write the comparison**

Create `coverage-optimizer/compare_road_vs_straight.py`:

```python
"""What does using real roads actually change?

WHY A COMPARISON AND NOT A REPLACEMENT
--------------------------------------
Every coverage number this project publishes rests on a travel-time matrix. Swapping that
matrix silently and republishing would leave no way to tell how much of any change came
from the roads and how much from something else that moved at the same time.

So both builds are kept and the difference is reported. The number that matters is not
"is coverage higher" — it is "by how much, and in which direction, and does the 30-minute
chain still close". A result that moves the headline DOWN is the expected one: roads are
longer than straight lines. It gets published either way.

    call-agent\\.venv\\Scripts\\python.exe coverage-optimizer\\compare_road_vs_straight.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config as C  # noqa: E402

ROAD = C.BUILD / "road"


def load(d: Path):
    return (json.loads((d / "traveltime_params.json").read_text()),
            np.load(d / "tt_base_to_zone.npy"),
            np.load(d / "tt_zone_to_hospital.npy"))


def main() -> int:
    if not (ROAD / "traveltime_params.json").exists():
        print(f"  no road build at {ROAD} — run step3_traveltime.py --road first")
        return 2

    ps, bz_s, zh_s = load(C.BUILD)
    pr, bz_r, zh_r = load(ROAD)

    print("=" * 78)
    print("  the fitted model")
    print("=" * 78)
    print(f"  straight line : {ps['turnout_min']:.2f} + "
          f"{ps['minutes_per_straightline_km']:.2f} min per straight-line km")
    print(f"  road          : {pr['turnout_min']:.2f} + "
          f"{pr['minutes_per_km']:.2f} min per road km")
    print(f"  fit quality R2: {ps['r_squared_travel_region']:.3f} -> "
          f"{pr['r_squared_travel_region']:.3f}")

    print("\n" + "=" * 78)
    print("  travel time to the scene, every base to every zone")
    print("=" * 78)
    for name, a, b in (("base -> zone", bz_s, bz_r), ("zone -> hospital", zh_s, zh_r)):
        print(f"  {name}")
        for q in (0.5, 0.9):
            print(f"    p{int(q * 100):<3} {np.quantile(a, q):7.2f} -> "
                  f"{np.quantile(b, q):7.2f} min  "
                  f"({np.quantile(b, q) - np.quantile(a, q):+.2f})")

    print("\n" + "=" * 78)
    print("  the 30-minute chain: zones reachable within the budget")
    print("=" * 78)
    budget = C.TOTAL_BUDGET_MIN - C.ON_SCENE_MIN
    for name, bz, zh in (("straight line", bz_s, zh_s), ("road", bz_r, zh_r)):
        # A zone is coverable if SOME base reaches it and its nearest hospital, inside the
        # budget. This is the chain the console reports, not the MEXCLP objective.
        chain = bz + zh.min(axis=1)[None, :]
        cover = float((chain.min(axis=0) <= budget).mean())
        print(f"  {name:14} {cover:6.1%} of zones close the chain "
              f"(budget {budget:.0f} min after {C.ON_SCENE_MIN:.0f} on scene)")

    print("\n  Steps 4-8 must be re-run against build/road/ for the coverage and fleet")
    print("  numbers. This compares the travel-time layer only, which is the layer that")
    print("  changed; anything downstream moving by more than this did so for another reason.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: Run it**

```bash
call-agent/.venv/Scripts/python.exe coverage-optimizer/compare_road_vs_straight.py
```

Record the whole output verbatim in your report.

- [ ] **Step 3: Re-run the downstream steps against the road build**

Steps 4–8 read `C.BUILD`. Point them at the road build for one run:

```bash
call-agent/.venv/Scripts/python.exe coverage-optimizer/step4_coverage_map.py
call-agent/.venv/Scripts/python.exe coverage-optimizer/step5_optimize.py
call-agent/.venv/Scripts/python.exe coverage-optimizer/step7_real_fleet.py
```

**Read each script's path handling before running it.** If they take `C.BUILD` unconditionally, do not edit `config.py` globally — copy `build/road/*.npy` over a scratch copy of `build/`, or add a `PSAP_BUILD_DIR` override to `config.py:18` and use it. Whichever you choose, `coverage-optimizer/build/` must be byte-identical afterwards; verify with `git status`.

If this turns out to need more than a small change, **stop and report** rather than restructuring the optimizer's path handling inside this task. That is its own piece of work.

- [ ] **Step 4: Document the result in `PROJECT_STATUS.md`**

Add a section recording: that the console and Streamlit now quote real road distances when a local router is configured; that `enabled()` defaults on for a self-hosted router and off otherwise; the fitted road model beside the straight-line one; the travel-time and chain-closure deltas from Step 2; and whichever downstream numbers Step 3 produced.

State plainly that this is **road geometry, not traffic**, and that the published `build/` numbers are unchanged pending a decision.

House convention: superseded wording corrected beside itself in italics, never deleted; every number names its source file.

- [ ] **Step 5: Run the full suite**

```bash
call-agent/.venv/Scripts/python.exe call-agent/run_tests.py
```

Expected: `All gates pass.`, thirteen gates.

- [ ] **Step 6: Commit**

```bash
git add coverage-optimizer/compare_road_vs_straight.py PROJECT_STATUS.md
git commit -m "What the roads cost, measured before anything is republished"
```

---

## Self-Review

**Spec coverage:**

| Spec requirement | Task |
|---|---|
| `enabled()` three-state, self-hosted router defaults on | Task 1, Step 3 |
| `status()` gains a fourth string, never claims live traffic | Task 1, Steps 4 and 1 (check 2) |
| Clone with no local router behaves as today | Task 1, case 1 |
| Streamlit gains both legs | Task 2, Step 5 |
| Console and Streamlit agree | Task 2 — by sharing one implementation, plus its test |
| `road_matrix.table` chunked, resumable, cached | Task 3, Step 3 |
| Refuses the public demo server | Task 3, Steps 1 (check 5) and 3 (`check_host`) |
| Fails loudly, never falls back to straight line | Task 3, Step 3 (`table` raises on holes); Task 4, Step 4 (no `PSAP_OSRM_URL` → return 2) |
| Re-fit on road km, not raw OSRM durations | Task 4, Steps 3-4 |
| Writes to `build/road/`, `build/` untouched | Task 4, Step 4 (`out_dir`); verified Step 5 |
| Raw road km kept for re-derivation | Task 4, Step 4 |
| lat/lon order guard | Task 3, Step 1 (checks 2 and 3) |
| road km ≥ haversine km | Task 4, Step 1 (check 1) |
| Chunk reassembly and resumability | Task 3, Step 1 (checks 1 and 4) |
| Stub-server tests need no network | Task 3, Step 1; Task 2, Step 1 |
| Existing suite stays green, `turnout_test.py` in particular | Task 1 Step 6, Task 2 Step 7, Task 5 Step 5 |
| Compare, then document; nothing republished | Task 5 |
| Live traffic excluded | Global Constraints; asserted in Task 1 check 2 |

No gaps.

**Placeholder scan:** none. Two steps are conditional on what the code turns out to say — Task 4 Step 8 (whether `build/` output is gitignored) and Task 5 Step 3 (how steps 4–8 resolve their build path). Both name the exact check to run and Task 5 Step 3 says to stop and report rather than improvise, which is the correct handling for a genuine unknown rather than a missing decision.

**Type consistency:** `road_eta.annotate_legs(pts: dict, turnout_min: float) -> dict` is defined in Task 2 Step 3 and called in Task 2 Steps 4 and 5 with the same signature. `road_matrix.table(src, dst, cache, fetch) -> (np.ndarray, np.ndarray)` is defined in Task 3 Step 3 and called in Task 4 Step 4 three times with the same keyword arguments. `check_host`, `build_url`, `http_fetch`, `BulkRefused`, `MAX_COORDS` and `PUBLIC_HOST` are used in Task 3's test exactly as Task 3 defines them. `calibrate(zones, crashes, response_times, dist=None)` is extended in Task 4 Step 3 and called with `dist=` in Step 4.

**One inconsistency deliberately preserved:** `params` carries both `minutes_per_km` and `minutes_per_straightline_km` after Task 4. `travel_minutes()` and unaudited downstream readers depend on the older name, and renaming it is a separate change with its own blast radius. Task 5's comparison reads the metric-appropriate key from each build.

**Ordering is load-bearing:** Task 1 before Task 2 (the annotation is unobservable while the feature is off). Task 3 before Task 4 (the fit cannot be re-derived without the router client). Task 4 before Task 5 (nothing to compare otherwise). Tasks 1 and 2 land without Docker; Tasks 4 and 5 do not.

---

## Execution notes (Tasks 1-2, 9 August 2026)

Two corrections found while executing, recorded so a later reader is not misled by the plan
above:

1. **The console function is `_add_road_times`, not `_attach_road_eta`.** Corrected inline
   above. The edit itself matched on the body, so nothing was applied to the wrong place.

2. **Task 2 Step 5's Streamlit snippet was wrong, and wrong in the direction this project
   cares about.** It wrote the road figure into every row of the units table. But
   `leg_coords` resolves `disp.lead.base_id`, so `annotate_legs` describes ONE vehicle
   leaving ONE base — putting it beside a unit dispatched from a different station is a
   wrong number wearing the appearance of a measured one. The console has the same scope
   (`_add_road_times` is called once, on the lead's assignment dict) and the plan copied the
   call without carrying the scope across. The shipped code shows the road figure on the
   lead's row and an em dash elsewhere, and the caption says "for the lead unit only".

   Per-unit road ETAs would need `leg_coords` to resolve each assignment's own base rather
   than only the lead's. That is a real improvement and it is NOT in this plan — the console
   would need it too, or the two diverge again.

"""Does the p90 safety gain survive the fleet being shared?

THE QUESTION
------------
learn_dispatch_policy.py reports under-dispatch by asking, for each incident on its own,
"would the policy have sent fewer vehicles than the dispatchers did?" At p90 the answer is
2.9%, down from 11.4% at p75. That is a real measurement, but it treats every incident as
if it were the only call in Delhi.

It is not. There is one fleet. p90 sends more vehicles to almost every incident (73% of
them get more than history sent), and a vehicle sent to one call is unavailable for the
next. So the honest question is not "did the policy ASK for enough vehicles" but "were
there any left to send".

This replays January 2019 as a queue: real incidents, in their real order, at their real
arrival times, against a finite fleet.

WHAT THIS CAN AND CANNOT SHOW
-----------------------------
  * No geography. Any free vehicle can serve any incident instantly. A real fleet also
    loses time to distance and to vehicles being on the wrong side of the city, so the
    shortage here is a FLOOR, not an estimate. Reality is worse for both policies.
  * The log has no clear/release time — 'MPV Reach Time' is 2.1% filled and there is no
    "back in service" column at all. So how long a vehicle stays busy is unknown and is
    SWEPT across a plausible range rather than guessed at once.
  * Fleet size is the number of distinct call-signs the log actually uses. That counts
    every vehicle seen in the month, so it is generous — not all are on shift at once.

Both simplifications flatter the result. If p90 runs out of vehicles even here, it
certainly does in Delhi.

    python docs/analysis-2026-07/scripts/fleet_contention_test.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]   # repo root, not a hardcoded drive

sys.path.insert(0, f"{ROOT}/training-kit")
import learn_dispatch_policy as L                     # noqa: E402

DATA = Path(rf"{ROOT}\training-kit\C.Files.deidentified\jan2019__Sheet1.csv")
# THIS SCRIPT'S INPUTS WERE NEVER COMMITTED, AND THAT IS WORSE THAN A WRONG PATH.
#
# It used to read policy_p75.json / policy_p90.json out of a temporary scratch directory -
# `C:\Users\ajeet\AppData\Local\Temp\scratch\E--PSAP\058a8436-...\scratchpad` - a temporary
# directory belonging to a session that ended, on a drive that no longer exists. Those two
# files are in no commit and on no disk, so the fleet-contention table in
# PROJECT_STATUS_LIVE.md (p75 vs p90 against fleet size) currently cannot be reproduced by
# anyone, including on this machine.
#
# Repointed at the repository's own build directory, which is where learn_dispatch_policy.py
# already writes. That does not conjure the files back - see the check in main() - but it
# means regenerating them puts them somewhere this script will find, and somewhere a second
# person could too.
POLICY_DIR = Path(__file__).resolve().parents[3] / "training-kit" / "build"
OUT = Path(rf"{ROOT}\docs\analysis-2026-07\results\fleet_contention.csv")

TYPE_COL = "Nature of Call"
GROUP_COL = "CR.D.D.No."
UNIT_COL = "Call Passed to MPV No.\n(Call-Sign)"
TIME_COL = "Call Received at PA-100\n(A)"

# How long a vehicle is tied up per dispatch. Unknown in the data, so swept.
SERVICE_MINUTES = [15, 30, 45, 60, 90]


def load_incidents() -> pd.DataFrame:
    """One row per incident: when it came in, what it was, how many vehicles it got."""
    df = pd.read_csv(DATA, low_memory=False)
    df.columns = [str(c).strip() for c in df.columns]

    df["_type"] = df[TYPE_COL].map(L.to_type)
    df["_sev"] = df[TYPE_COL].map(L.to_severity)
    df["_t"] = pd.to_datetime(df[TIME_COL], errors="coerce")
    df = df[df["_type"].notna() & df["_t"].notna()]

    inc = (df.groupby(GROUP_COL)
             .agg(t=("_t", "min"), type=("_type", "first"), sev=("_sev", "first"),
                  sent=(UNIT_COL, "nunique"))
             .reset_index()
             .sort_values("t"))
    return inc


def demand(policy: dict, itype: str, sev: str) -> int:
    """Vehicles the policy asks for. Victim counts are absent from this log, so the
    casualty band is '0' throughout — the same band the shipped policy is keyed on."""
    table, fallback = policy["policy"], policy["fallback_by_type"]
    return int(table.get(f"{itype}|{sev}|0",
                         fallback.get(itype, 1)))


def replay(inc: pd.DataFrame, policy: dict, fleet: int, service_min: int) -> dict:
    """Serve incidents in arrival order against `fleet` vehicles.

    free_at holds the time each vehicle comes back. A vehicle is available if it is
    already free when the call lands; there is no queueing or pre-emption, because a
    control room that cannot send a car now records a shortfall now.
    """
    free_at = np.zeros(fleet, dtype="datetime64[s]")
    free_at[:] = np.datetime64(inc["t"].iloc[0], "s")

    service = np.timedelta64(service_min * 60, "s")
    times = inc["t"].values.astype("datetime64[s]")
    wanted = inc["_want"].values

    short_incidents = 0
    short_vehicles = 0
    for i in range(len(inc)):
        now, want = times[i], int(wanted[i])
        idle = np.flatnonzero(free_at <= now)
        got = min(want, idle.size)
        if got < want:
            short_incidents += 1
            short_vehicles += want - got
        if got:
            # Send the ones idle longest, so the fleet is used evenly.
            pick = idle[np.argsort(free_at[idle])[:got]]
            free_at[pick] = now + service

    n = len(inc)
    return {
        "fleet": fleet,
        "service_min": service_min,
        "incidents": n,
        "vehicles_asked": int(wanted.sum()),
        "short_incidents": short_incidents,
        "short_rate": short_incidents / n,
        "short_vehicles": short_vehicles,
    }


def main() -> None:
    inc = load_incidents()
    fleet = int(pd.read_csv(DATA, low_memory=False)[UNIT_COL].nunique())

    print(f"January 2019, {len(inc):,} incidents, {fleet} distinct vehicles in the log")
    print(f"window: {inc['t'].min()}  ->  {inc['t'].max()}\n")

    policies = {}
    for tag in ("p75", "p90"):
        f = POLICY_DIR / f"policy_{tag}.json"
        if not f.exists():
            raise SystemExit(
                f"\nMissing input: {f}\n\n"
                f"This test replays January 2019 against two dispatch policies, and it "
                f"used to read them from a temporary scratch directory that no longer "
                f"exists. They were never committed, so they have to be regenerated:\n\n"
                f"    cd training-kit\n"
                f"    ..\\call-agent\\.venv\\Scripts\\python.exe learn_dispatch_policy.py "
                f"build/dispatch_all_logs.csv \\\n"
                f"        --type-col \"Nature of Call\" --percentile 75 ...\n\n"
                f"then save the result as {f.name} (and the same at --percentile 90).\n"
                f"See training-kit/README.md for the full argument list.\n"
                f"Until then the fleet-contention table in PROJECT_STATUS_LIVE.md cannot "
                f"be reproduced.")
        policies[tag] = json.loads(f.read_text())

    rows = []
    for tag, pol in policies.items():
        inc["_want"] = [demand(pol, t, s) for t, s in zip(inc["type"], inc["sev"])]
        asked = int(inc["_want"].sum())
        print(f"{tag}: asks for {asked:,} vehicle-dispatches "
              f"({asked/len(inc):.2f} per incident)")
        for s in SERVICE_MINUTES:
            r = replay(inc, pol, fleet, s)
            r["policy"] = tag
            rows.append(r)
            print(f"    busy {s:>3} min -> {r['short_rate']:>6.1%} of incidents "
                  f"could not be fully served  ({r['short_incidents']:,})")
        print()

    # History as a control: if replaying what dispatchers ACTUALLY sent shows a fleet
    # under no strain, the model is not manufacturing contention out of nothing.
    inc["_want"] = inc["sent"].values
    print(f"history: actually sent {int(inc['sent'].sum()):,} "
          f"({inc['sent'].mean():.2f} per incident)")
    for s in SERVICE_MINUTES:
        r = replay(inc, policies["p75"], fleet, s)
        r["policy"] = "history"
        rows.append(r)
        print(f"    busy {s:>3} min -> {r['short_rate']:>6.1%} could not be fully served")

    # 818 is every call-sign seen in the whole month, so treating them as simultaneously
    # available is the most generous assumption in here. A real shift is a fraction of
    # that, and it is the assumption most likely to be wrong — so sweep it.
    print(f"\n{'=' * 74}")
    print("HOW MANY VEHICLES ON SHIFT BEFORE p90 STARTS FAILING  (45 min per job)")
    print("=" * 74)
    print(f"{'on shift':>9}  {'history':>9}{'p75':>9}{'p90':>9}")
    for n in (818, 600, 450, 300, 200, 150, 120, 100, 80):
        cells = {}
        for tag in ("history", "p75", "p90"):
            if tag == "history":
                inc["_want"] = inc["sent"].values
                pol = policies["p75"]
            else:
                pol = policies[tag]
                inc["_want"] = [demand(pol, t, s)
                                for t, s in zip(inc["type"], inc["sev"])]
            r = replay(inc, pol, n, 45)
            r.update(policy=tag, fleet=n)
            rows.append(r)
            cells[tag] = r["short_rate"]
        print(f"{n:>9}  {cells['history']:>8.1%}{cells['p75']:>9.1%}"
              f"{cells['p90']:>9.1%}")

    out = pd.DataFrame(rows)[["policy", "service_min", "fleet", "incidents",
                              "vehicles_asked", "short_incidents", "short_rate",
                              "short_vehicles"]]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT, index=False)

    print(f"\n{'=' * 74}")
    print("SHORTAGE BY HOW LONG A VEHICLE STAYS BUSY  (all 818 vehicles available)")
    print("=" * 74)
    full = out[out.fleet == fleet]
    piv = full.pivot_table(index="service_min", columns="policy", values="short_rate")
    print(piv[["history", "p75", "p90"]].map(lambda v: f"{v:.1%}").to_string())
    print(f"\nwrote {OUT}")


if __name__ == "__main__":
    main()

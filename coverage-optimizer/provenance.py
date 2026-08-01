"""Record which inputs produced a result, and check whether they still match.

WHY THIS EXISTS
---------------
On 1 August 2026 build/ held results from two generations: steps 1-6 written on
26 July, steps 7-8 on 12 July, with step 7 reading three files that had been
regenerated in between. Those results may well have been correct — nothing
recorded which inputs produced them, so there was no way to tell without
re-running.

FINGERPRINTS, NOT TIMESTAMPS. Copying a file changes its date but not its
contents; editing changes both. A date says when a file was touched. A
fingerprint says whether it is the same file. Dates are what made the two
generations indistinguishable on inspection.

This module reports. It never re-runs a step and never deletes a file.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

FINGERPRINT_CHARS = 12
BLOCK_KEY = "provenance"

CURRENT = "CURRENT"
STALE = "STALE"
UNSTAMPED = "UNSTAMPED"
MISSING_INPUT = "MISSING_INPUT"


def fingerprint(path) -> str | None:
    """First 12 hex characters of the file's SHA-256, or None if it is not there."""
    p = Path(path)
    if not p.is_file():
        return None
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:FINGERPRINT_CHARS]


def _rel(path, root) -> str:
    """Path relative to the repository root, so stamps survive being moved."""
    p, r = Path(path).resolve(), Path(root).resolve()
    try:
        return p.relative_to(r).as_posix()
    except ValueError:
        return p.as_posix()


def _describe(paths, root) -> dict:
    out: dict[str, dict] = {}
    for path in paths:
        p = Path(path)
        out[_rel(p, root)] = {
            "sha256_12": fingerprint(p),
            "bytes": p.stat().st_size if p.is_file() else None,
        }
    return out


def _classify(recorded: dict, root) -> tuple[list[str], list[str]]:
    """Split recorded files into (missing, changed) against what is on disk."""
    missing, changed = [], []
    for name, meta in recorded.items():
        actual = fingerprint(Path(root) / name)
        if actual is None:
            missing.append(name)
        elif actual != meta.get("sha256_12"):
            changed.append(name)
    return missing, changed


def attach(results_path, step, inputs, outputs, root) -> dict:
    """Add a provenance block to a results file that has already been written.

    Call this as the LAST action of a step, once every output exists. Step 3
    writes its results file part-way through its run; stamping there would
    fingerprint outputs that had not been created yet.

    `outputs` lists the OTHER files the step wrote. A results file cannot
    fingerprint itself, so it carries the manifest for the rest of that step's
    output — which is how .npy matrices and .csv tables are covered without
    inventing sidecar files.
    """
    results_path = Path(results_path)
    data = json.loads(results_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(
            f"{results_path.name} holds a {type(data).__name__}, not an object. "
            f"A provenance block needs a JSON object — give the step a top-level "
            f"key first (step4_coverage_map.py shows the pattern)."
        )
    block = {
        "step": step,
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "inputs": _describe(inputs, root),
        "outputs": _describe(outputs, root),
    }
    data[BLOCK_KEY] = block
    results_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return block


def verify(results_path, root) -> dict:
    """Compare a results file's recorded inputs and outputs against disk.

    Verdict precedence, strongest signal first: a missing input beats a changed
    one, and either beats a problem with an output. UNSTAMPED is returned when
    there is no block at all — that is "we do not know", which is never the same
    as "fine", and treating it as fine is what let a two-week-old result sit
    beside fresh ones looking identical.
    """
    results_path = Path(results_path)
    report = {"file": results_path.name, "step": "-", "verdict": UNSTAMPED,
              "ok": 0, "total": 0, "reasons": []}

    try:
        data = json.loads(results_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        report["reasons"].append(f"unreadable: {exc}")
        return report

    block = data.get(BLOCK_KEY) if isinstance(data, dict) else None
    if not block:
        return report

    report["step"] = block.get("step", "-")
    recorded = dict(block.get("inputs", {}))
    report["total"] = len(recorded)

    missing, changed = _classify(recorded, root)
    report["ok"] = report["total"] - len(missing) - len(changed)

    out_missing, out_changed = _classify(dict(block.get("outputs", {})), root)

    if missing:
        report["verdict"] = MISSING_INPUT
        report["reasons"] = [f"input missing: {n}" for n in missing]
    elif changed:
        report["verdict"] = STALE
        report["reasons"] = [f"input changed: {n}" for n in changed]
    elif out_missing or out_changed:
        report["verdict"] = STALE
        report["reasons"] = ([f"output missing: {n}" for n in out_missing]
                             + [f"output changed: {n}" for n in out_changed])
    else:
        report["verdict"] = CURRENT
    return report

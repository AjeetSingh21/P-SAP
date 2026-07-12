"""
Build a deterministic, stratified train/test split — and refuse to build one on data
the audit condemned.

    python prep.py            # stops if no target is USABLE
    python prep.py --force    # split anyway (you accept the score will be inflated)

Stratified on the primary target: classes with >=5 rows hold out ~20%; classes with
2-4 rows contribute exactly one row to test; singletons stay in train, where they can
at least be learned from even though they can never be scored.

It also prints the majority baseline — the score a model that has learned nothing
already gets. Every result you report later is only meaningful as a margin over this,
which is why it is printed before you train rather than after.
"""
from __future__ import annotations

import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

import config as C
from audit import load_data, check_columns, split_multi

random.seed(C.SEED)


def main() -> None:
    force = "--force" in sys.argv

    audit_path = C.OUT / "audit.json"
    if not audit_path.exists():
        sys.exit("Run `python audit.py` first — it decides which targets are worth training.")
    report = json.loads(audit_path.read_text(encoding="utf-8"))

    usable = [t["target"] for t in report["targets"] if t["verdict"] == "USABLE"]
    condemned = {t["target"]: t["verdict"] for t in report["targets"]
                 if t["verdict"] != "USABLE"}

    if not usable and not force:
        print("The audit found no usable target:")
        for t, v in condemned.items():
            print(f"  {t}: {v}")
        print("\nTraining on this would produce a number you cannot defend.")
        print("Fix the data, or re-run with --force if you understand that.")
        sys.exit(1)
    if force and not usable:
        print("--force: training on condemned targets. Any score below is INFLATED.\n")

    df = load_data()
    check_columns(df)

    text_col = C.COLUMNS["text"]
    tcols = C.COLUMNS["targets"]
    primary = C.PRIMARY_TARGET

    rows = []
    for _, r in df.iterrows():
        text = str(r[text_col]).strip()
        if not text or text.lower() == "nan":
            continue
        rec = {"text": text}
        ok = True
        for name, col in tcols.items():
            v = r[col]
            if v is None or (isinstance(v, float) and v != v):
                ok = False
                break
            if name in C.MULTI_LABEL_TARGETS:
                rec[name] = sorted(set(split_multi(v)))
            else:
                rec[name] = str(v).strip().upper()
        if ok:
            rows.append(rec)

    by: dict[str, list] = {}
    for rec in rows:
        by.setdefault(rec[primary], []).append(rec)

    train, test = [], []
    for _, items in by.items():
        random.shuffle(items)
        n = len(items)
        k = 0 if n < 2 else (1 if n < 5 else max(1, round(C.TEST_FRAC * n)))
        test.extend(items[:k])
        train.extend(items[k:])
    random.shuffle(train)
    random.shuffle(test)

    labels = {"targets": list(tcols),
              "primary": primary,
              "classes": sorted({r[primary] for r in train})}

    (C.OUT / "train.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in train), encoding="utf-8")
    (C.OUT / "test.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in test), encoding="utf-8")
    (C.OUT / "labels.json").write_text(json.dumps(labels, indent=2), encoding="utf-8")

    maj = Counter(r[primary] for r in train).most_common(1)[0][0]
    base = sum(r[primary] == maj for r in test) / len(test) if test else 0.0

    print(f"usable rows   : {len(rows)}")
    print(f"train / test  : {len(train)} / {len(test)}")
    print(f"classes       : {len(labels['classes'])} (from train only)")
    print()
    print(f"MAJORITY BASELINE on test — the number your model must beat:")
    print(f"  always predict '{maj}'  ->  accuracy {base:.3f}")
    print(f"\n  If your model lands near {base:.3f}, it has learned nothing, whatever the")
    print(f"  accuracy looks like. Judge it on macro-F1 and on the margin over this.")
    print(f"\nwrote train.jsonl / test.jsonl / labels.json to {C.OUT}")


if __name__ == "__main__":
    main()

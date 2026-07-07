"""Build a single shared, deterministic train/test split from sample1000.xlsx.

Both the re-tuned Gemma-2b LoRA and the MPNet encoder train + evaluate on the
SAME split so the held-out comparison is apples-to-apples.

Task: incident_description  ->  {nature_of_call, vehicle_count, vehicles[]}

Stratified by nature-of-call:  classes with >=5 rows get ~20% held out;
classes with 2-4 rows contribute exactly 1 row to test; singletons stay in
train (can't be evaluated, but shouldn't leak).
"""
from __future__ import annotations
import json, random, re, warnings
from pathlib import Path
import pandas as pd
warnings.filterwarnings("ignore")

SRC = Path("/Users/prishakanodia/Desktop/PSAP/PSAP II/Text Analyzer/Data/sample1000.xlsx")
OUT = Path(__file__).resolve().parent
SEED = 42
random.seed(SEED)


def norm_vehicles(v) -> list[str]:
    toks = [t.strip().upper() for t in re.split(r"[,/]", str(v)) if t.strip()]
    return sorted(set(toks))


def main():
    df = pd.read_excel(SRC)
    df = df[["incident_description", "Nature of call", "vehicle_count",
             "vehicles_in_incident"]].dropna(subset=["incident_description", "Nature of call"])
    rows = []
    for _, r in df.iterrows():
        try:
            cnt = int(float(r["vehicle_count"]))
        except (TypeError, ValueError):
            continue
        rows.append({"desc": str(r["incident_description"]).strip(),
                     "nature": str(r["Nature of call"]).strip().upper(),
                     "count": cnt,
                     "vehicles": norm_vehicles(r["vehicles_in_incident"])})

    # group by nature for stratified split
    by_nat: dict[str, list] = {}
    for row in rows:
        by_nat.setdefault(row["nature"], []).append(row)

    train, test = [], []
    for nat, items in by_nat.items():
        random.shuffle(items)
        n = len(items)
        k = 0 if n < 2 else (1 if n < 5 else max(1, round(0.2 * n)))
        test.extend(items[:k])
        train.extend(items[k:])
    random.shuffle(train)
    random.shuffle(test)

    # label spaces derived from TRAIN only (honest: model can't know test-only labels)
    natures = sorted({r["nature"] for r in train})
    veh_vocab = sorted({v for r in train for v in r["vehicles"]})
    nature2id = {n: i for i, n in enumerate(natures)}

    (OUT / "train.jsonl").write_text(
        "\n".join(json.dumps(r) for r in train), encoding="utf-8")
    (OUT / "test.jsonl").write_text(
        "\n".join(json.dumps(r) for r in test), encoding="utf-8")
    (OUT / "labels.json").write_text(json.dumps(
        {"nature2id": nature2id, "veh_vocab": veh_vocab}, indent=2), encoding="utf-8")

    # report
    test_natures = {r["nature"] for r in test}
    print(f"total usable rows : {len(rows)}")
    print(f"train / test      : {len(train)} / {len(test)}")
    print(f"nature classes    : {len(natures)} (train) | {len(test_natures)} evaluable in test")
    print(f"vehicle vocab     : {len(veh_vocab)} codes -> {veh_vocab}")
    # majority baselines (what a trivial model would score on test)
    from collections import Counter
    maj_nat = Counter(r["nature"] for r in train).most_common(1)[0]
    maj_cnt = Counter(r["count"] for r in train).most_common(1)[0]
    test_nat_acc = sum(r["nature"] == maj_nat[0] for r in test) / len(test)
    test_cnt_acc = sum(r["count"] == maj_cnt[0] for r in test) / len(test)
    print(f"\nMAJORITY BASELINES on test (the number to beat):")
    print(f"  nature = always '{maj_nat[0]}'  -> acc {test_nat_acc:.3f}")
    print(f"  count  = always  {maj_cnt[0]}   -> acc {test_cnt_acc:.3f}")
    print(f"\nwrote: train.jsonl, test.jsonl, labels.json  in {OUT}")


if __name__ == "__main__":
    main()

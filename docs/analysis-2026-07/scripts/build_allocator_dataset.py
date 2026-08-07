"""Build the allocator's training set with the CORRECTED target, and say whether
retraining on it is worth anyone's GPU time.

WHAT WAS WRONG
--------------
The fine-tuned Gemma-2b LoRA was trained with

    prompt = "Incident Description: {desc}\\n\\nResponse:\\n"
    target = "Vehicle_Count: {n}\\nVehicles_Assigned: {vehicles}"

and `Vehicles_Assigned` is not one thing. Of 154 rows, 36 name a responding unit and
111 name the vehicles that CRASHED - row 1's ground truth is "Haryana Roadways Volvo Bus,
HR-55Q-3911", the bus that hit the pedestrian. A target that means "who came" on some
rows and "what crashed" on others cannot be learned, and the published score measured
memorisation of that mixture.

`rebuild_allocator_label.py` recovered the real answer from the FIR text: 112 of 154
narratives name the attending unit. This joins that back onto the model's own dataset,
by `Source_File`, so the corrected target sits in the exact format the training script
expects.

WHY A BASELINE MATTERS MORE THAN THE DATASET
--------------------------------------------
Retraining needs `google/gemma-2b-it` (~5 GB, gated) and roughly 5 GB of RAM. Nobody
should spend that before knowing whether the label carries enough signal to beat a
one-line rule. So this measures the majority-class baseline: what you score by always
answering "police van", ignoring the narrative completely. A fine-tuned model that
cannot beat that number is not worth the download.

    python docs/analysis-2026-07/scripts/build_allocator_dataset.py
"""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]   # repo root, not a hardcoded drive

XLSX = Path(rf"{ROOT}\resource-allocation\DATA\FIR_Dataset.xlsx")
LABEL = Path(rf"{ROOT}\docs\analysis-2026-07\results\allocator_label_rebuilt.csv")
# The joined file carries Gemini-rewritten narratives that still name real people
# ("I, Constable Nisant, was on duty at..."), so it stays out of the repo.
PRIVATE = Path(rf"{ROOT}\docs\analysis-2026-07\results\private")
OUT = PRIVATE / "allocator_training_corrected.csv"


def main() -> None:
    src = pd.read_excel(XLSX)
    lab = pd.read_csv(LABEL)

    df = src.merge(lab, left_on="Source_File", right_on="file", how="inner")
    print(f"source rows {len(src)}   labels {len(lab)}   joined {len(df)}")

    keep = df[df.has_label == 1].copy()
    print(f"rows with a recovered responder: {len(keep)}\n")

    keep["target"] = keep["responders"]
    PRIVATE.mkdir(parents=True, exist_ok=True)
    keep[["Source_File", "Incident_Description", "target", "n_services",
          "fatal", "hurt"]].to_csv(OUT, index=False, encoding="utf-8")

    print("=" * 72)
    print("WHAT THE CORRECTED TARGET LOOKS LIKE")
    print("=" * 72)
    vc = keep["target"].value_counts()
    for k, v in vc.items():
        print(f"   {k:<28} {v:>4}  ({v/len(keep):.0%})")

    print()
    print("=" * 72)
    print("THE BASELINE ANY FINE-TUNED MODEL MUST BEAT")
    print("=" * 72)
    top, n_top = vc.index[0], vc.iloc[0]
    print(f"   always answer {top!r}, ignoring the narrative entirely:")
    print(f"   -> {n_top}/{len(keep)} correct = {n_top/len(keep):.0%}")

    print()
    print("   Does the outcome help predict who attends?")
    for name, sub in (("fatal", keep[keep.fatal == 1]),
                      ("non-fatal", keep[keep.fatal == 0])):
        if len(sub):
            amb = sub["target"].str.contains("ambulance").mean()
            print(f"      {name:<10} n={len(sub):>3}   ambulance attends {amb:.0%}")

    fat = keep[keep.fatal == 1]["target"].str.contains("ambulance").mean()
    non = keep[keep.fatal == 0]["target"].str.contains("ambulance").mean()
    print(f"\n      gap = {fat - non:+.0%}")

    print()
    print("=" * 72)
    print("VERDICT")
    print("=" * 72)
    print(f"""   The corrected target is real - it comes from the FIR text rather than a
   model's guess - but it is thin. {n_top} of {len(keep)} rows are police-only, so a rule
   with no model in it scores {n_top/len(keep):.0%}. A fine-tuned Gemma-2b would have to beat
   that to justify a 5 GB gated download and ~5 GB of RAM this machine does not
   have spare.

   The honest recommendation is NOT to retrain on 112 rows. Use it as an
   EVALUATION set instead: it is a real, FIR-derived answer to "which service
   attended", and any future allocator can be scored against it.

   Vehicle COUNTS should keep coming from dispatch_policy.json, which is learned
   from 329,756 incidents where counts were actually recorded. An FIR says
   "PCR van"; it almost never says "two PCR vans".

   wrote {OUT}
   (private - the joined narratives still name real people)""")


if __name__ == "__main__":
    main()

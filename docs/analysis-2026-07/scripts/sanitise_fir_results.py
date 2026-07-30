"""Split the FIR test results into a private copy and a publishable one.

WHY THIS EXISTS
---------------
`datasets/` is gitignored and the 990 FIR documents were purged from git history on
2026-07-26, because an FIR names real people and their addresses — personal data under
India's DPDP Act. The Agent 1 test results are derived from those documents: each row
carries the FIR filename AND the street address the model extracted. Filename + address
+ "fatal" is a linkable record of a real person's death, so it must not enter the repo.

But the address column is also the evidence for one of the four scored claims — "found a
location, 154/154". Dropping it silently would make that claim unverifiable.

So: the address is replaced by its LENGTH. `locout_len > 1` reproduces the location score
exactly, and every other number in the analysis is untouched. The full file with addresses
stays on disk under results/private/, which is gitignored.

Run after any fir_agent1_test.py run:
    python docs/analysis-2026-07/scripts/sanitise_fir_results.py
"""
import shutil
from pathlib import Path

import pandas as pd

RESULTS = Path("E:/PSAP/docs/analysis-2026-07/results")
PRIVATE = RESULTS / "private"

# Files that contain FIR-extracted addresses. One per run — see fir_agent1_test.py
# for why earlier runs are never overwritten.
FIR_FILES = [
    "fir_agent1_results.csv",
    "fir_agent1_results_after_fix.csv",
    "fir_agent1_results_v3_spellingfix.csv",
]


def sanitise(name: str) -> None:
    public = RESULTS / name
    private = PRIVATE / name

    # The private copy is the source of truth. On the first run the full file is still
    # sitting at the public path, so move it across before overwriting anything.
    if not private.exists():
        if not public.exists():
            print(f"  {name:<38} missing, skipped")
            return
        PRIVATE.mkdir(parents=True, exist_ok=True)
        shutil.copy2(public, private)

    df = pd.read_csv(private)
    if "locout" not in df.columns:
        print(f"  {name:<38} no address column, nothing to strip")
        return

    loc = df["locout"].fillna("").astype(str)
    df = df.drop(columns=["locout"])
    df.insert(len(df.columns), "locout_len", loc.str.len())

    df.to_csv(public, index=False, encoding="utf-8")
    print(f"  {name:<38} {len(df):>3} rows  addresses -> lengths  "
          f"(full copy: private/{name})")


def main() -> None:
    print("stripping FIR addresses from the publishable results\n")
    for name in FIR_FILES:
        sanitise(name)
    print(f"\nfull versions kept in {PRIVATE} (gitignored, never leaves this machine)")


if __name__ == "__main__":
    main()

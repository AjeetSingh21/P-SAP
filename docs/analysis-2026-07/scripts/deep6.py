"""Deep pass 6: the last two — the Marathi narratives and the Bengaluru FIR PDFs."""
import re
import warnings
from collections import Counter
from pathlib import Path

import pandas as pd
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[3]   # repo root, not a hardcoded drive

warnings.filterwarnings("ignore")
DEVA = re.compile(r"[\u0900-\u097F]")


def hr(t):
    print("\n" + "=" * 92)
    print(t)
    print("=" * 92)


def mask(s):
    return re.sub(r"\d{4,}", "<num>", s or "")


# ---------------------------------------------------------------- Marathi
hr("accident_details_1.xlsx — 46,536 narratives. What are they, really?")
d = pd.read_excel(f"{ROOT}/datasets/accident_details_1.xlsx")
t = d["accident description"].dropna().astype(str)
print(f"rows {len(d):,}   non-null narratives {len(t):,}   unique {t.nunique():,}")
print(f"duplicate narratives: {len(t) - t.nunique():,}")
print(f"mean length {t.str.len().mean():.0f} chars   min {t.str.len().min()}   max {t.str.len().max()}")
print(f"contains Devanagari : {t.str.contains(DEVA).mean():.0%}")
print(f"contains latin a-z  : {t.str.contains('[a-zA-Z]{6,}').mean():.0%}")

# Marathi vs Hindi: a few high-frequency function words differ
MAR = r"(आहे|यांनी|मिळाले|सदर|नमूद|तक्रार|फिर्याद|वाहन|अपघात)"
HIN = r"(है|हैं|किया|गया|थाना|दिनांक|मुकदमा)"
print(f"Marathi markers     : {t.str.contains(MAR).mean():.0%}")
print(f"Hindi markers       : {t.str.contains(HIN).mean():.0%}")

print("\nwhat incidents are these? keyword scan:")
KW = {"accident/अपघात": r"(अपघात|accident)", "death/मृत": r"(मृत्यू|मृत|मयत|death)",
      "injury/जखमी": r"(जखमी|दुखापत|injur)", "theft/चोरी": r"(चोरी|theft)",
      "vehicle/वाहन": r"(वाहन|गाडी|मोटार|ट्रक|दुचाकी)",
      "hospital/रुग्णालय": r"(रुग्णालय|दवाखान|hospital)"}
for k, pat in KW.items():
    print(f"  {k:20} {t.str.contains(pat).mean():5.0%}")

print("\nis there any structure/label column? columns:", list(d.columns))
print(f"accident id sample: {d['accident id'].head(3).tolist()}")

# ---------------------------------------------------------------- Bengaluru PDFs
hr("The 566 Bengaluru FIR PDFs — sample and characterise")
base = Path(f"{ROOT}/datasets/FIR dataset/fir yogesh")
stations = [p for p in base.iterdir() if p.is_dir()]
print("stations:")
for s in stations:
    fs = list(s.glob("*"))
    exts = Counter(f.suffix.lower() for f in fs)
    print(f"  {s.name:34} {len(fs):>4} files  {dict(exts)}")

print("\nsampling 6 PDFs for readable text:")
sample = []
for s in stations:
    for f in sorted(s.glob("*.pdf"))[:2]:
        sample.append(f)
sample = sample[:6]

for f in sample:
    try:
        r = PdfReader(str(f))
        txt = " ".join((pg.extract_text() or "") for pg in r.pages[:3])
        txt = re.sub(r"\s+", " ", txt).strip()
        kan = len(re.findall(r"[\u0C80-\u0CFF]", txt))   # Kannada block
        print(f"\n  {f.parent.name}/{f.name}  pages={len(r.pages)}  "
              f"chars={len(txt)}  kannada={kan}")
        print(f"    {mask(txt[:220])}")
    except Exception as e:
        print(f"\n  {f.name}: FAILED {type(e).__name__}: {e}")

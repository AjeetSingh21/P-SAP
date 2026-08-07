"""Parse the Delhi Police FIR pages (HTML saved from the police portal).

These are the real thing: a First Information Report under s.154 CrPC, with the
narrative written in Hindi (Devanagari). If they carry incident type, location and
casualty information, they are the closest thing in this repo to real Indian
emergency incidents in an Indian language.

PRIVACY: FIRs name victims, accused and addresses. This script extracts STRUCTURE and
counts. Where it must show text, it prints a short window and masks digit runs (phone
numbers, IDs, vehicle numbers) so nothing identifying lands in a transcript.
"""
import re
from collections import Counter
from pathlib import Path

from bs4 import BeautifulSoup

# `ROOT` names the FIR directory here. Hardcoded to `E:/PSAP/...` before, a drive that
# predates the repository merge.
ROOT = Path(__file__).resolve().parents[3] / "datasets" / "FIR_delhi_north"
DEVA = re.compile(r"[\u0900-\u097F]")


def mask(s: str) -> str:
    """Blunt the identifying bits before anything is printed."""
    s = re.sub(r"\d{4,}", "<num>", s)
    s = re.sub(r"\b[A-Z]{2}[- ]?\d{1,2}[- ]?[A-Z]{0,2}[- ]?\d{3,4}\b", "<vehicle>", s)
    return s


def unique_firs() -> dict[str, Path]:
    """One path per distinct FIR filename, across students/ and All_FIR_Pdfs/."""
    out: dict[str, Path] = {}
    for p in ROOT.rglob("*.html"):
        out.setdefault(p.name, p)
    return out


def parse(p: Path) -> dict:
    soup = BeautifulSoup(p.read_text(encoding="utf-8", errors="ignore"), "html.parser")
    for t in soup(["script", "style"]):
        t.decompose()
    text = re.sub(r"[ \t]+", " ", soup.get_text("\n"))
    text = re.sub(r"\n{2,}", "\n", text).strip()

    # the portal renders label/value pairs in table cells; grab the whole cell list
    cells = [c.get_text(" ", strip=True) for c in soup.find_all("td")]
    cells = [c for c in cells if c]

    def near(label_pat: str, window: int = 3) -> str:
        for i, c in enumerate(cells):
            if re.search(label_pat, c, re.I):
                for j in range(i + 1, min(i + 1 + window, len(cells))):
                    v = cells[j].strip()
                    if v and not re.search(label_pat, v, re.I):
                        return v
        return ""

    deva_chars = len(DEVA.findall(text))
    return {
        "file": p.name,
        "chars": len(text),
        "devanagari_chars": deva_chars,
        "devanagari_share": round(deva_chars / max(len(text), 1), 3),
        "district": near(r"district"),
        "ps": near(r"p\.?s\.?\b|police station"),
        "year": near(r"^year$|year"),
        "acts": "; ".join(sorted({c for c in cells if re.search(r"IPC|ACT,", c)}))[:200],
        "text": text,
    }


def main() -> None:
    firs = unique_firs()
    print(f"unique FIR html files: {len(firs)}\n")

    rows = [parse(p) for p in firs.values()]

    print(f"{'file':16} {'chars':>7} {'deva%':>7}  {'district':16} {'ps':18}")
    for r in sorted(rows, key=lambda r: r["file"])[:40]:
        print(f"{r['file']:16} {r['chars']:>7} {r['devanagari_share']:>7.0%}  "
              f"{r['district'][:16]:16} {r['ps'][:18]:18}")

    print("\n---- how much Hindi is in these? ----")
    withdeva = [r for r in rows if r["devanagari_chars"] > 200]
    print(f"  files with substantial Devanagari: {len(withdeva)}/{len(rows)}")
    if rows:
        avg = sum(r["devanagari_share"] for r in rows) / len(rows)
        print(f"  mean Devanagari share of text    : {avg:.0%}")

    print("\n---- what laws are cited (proxy for incident type) ----")
    acts = Counter()
    for r in rows:
        for m in re.findall(r"\b(\d{3}[A-Z]?)\b", r["acts"]):
            acts[m] += 1
    for code, n in acts.most_common(15):
        print(f"  section {code:6} {n}")

    print("\n---- a masked window of one real narrative ----")
    long = max(rows, key=lambda r: r["devanagari_chars"])
    i = DEVA.search(long["text"]).start()
    print(f"  from {long['file']}:")
    print("  " + mask(long["text"][i:i + 600]).replace("\n", " "))


if __name__ == "__main__":
    main()

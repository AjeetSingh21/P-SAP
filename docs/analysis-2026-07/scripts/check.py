"""Close look at the two files that could actually train the call-agent extractor."""
import re
from pathlib import Path

import pandas as pd

# A string, not a Path, because every use below is `ROOT + "some/relative/path"`.
# Hardcoded to "E:/PSAP/" before — a drive that predates the repository merge.
ROOT = Path(__file__).resolve().parents[3].as_posix() + "/"

print("=" * 90)
print("A. Police Data_Delhi.xlsx  -- real Delhi crash records with a written Description")
print("=" * 90)
acc = pd.read_excel(ROOT + "text-analyzer/Data/Police Data_Delhi.xlsx", sheet_name="accidentdetails")
road = pd.read_excel(ROOT + "text-analyzer/Data/Police Data_Delhi.xlsx", sheet_name="roaddetails")
print(f"rows={len(acc)}  unique Crash_id={acc['Crash_id'].nunique()}  "
      f"unique (Crash_id,Internal coding)={acc.groupby(['Crash_id','Internal coding']).ngroups}")
print(f"unique Description texts = {acc['Description'].nunique()}")
print(f"duplicated rows (all cols) = {acc.duplicated().sum()}")

print("\n-- 8 real Descriptions --")
for d in acc["Description"].dropna().drop_duplicates().head(8):
    print(f"   * {d}")

# leakage: does the description literally state the outcome?
desc = acc["Description"].fillna("").str.lower()
for word in ["death", "died", "kill", "fatal", "injur", "grievous", "minor"]:
    print(f"   '{word}' appears in {desc.str.contains(word).mean():6.1%} of descriptions")

print("\n-- what victim counts look like (these are REAL, not written into the text) --")
vic = acc[["No.of persons Killed", "No.of persons greviously injured",
           "No. of persons with minor injury"]].apply(pd.to_numeric, errors="coerce")
print(vic.describe().loc[["mean", "min", "max"]].to_string())
print(f"   rows where total victims > 1: {(vic.sum(axis=1) > 1).mean():.1%}")

print("\n-- location quality (roaddetails) --")
print(f"   Landmark filled  : {road['Landmark'].notna().mean():.1%}  unique={road['Landmark'].nunique()}")
lat = pd.to_numeric(road["Lattitute"].astype(str).str.replace(",", "").str.strip(), errors="coerce")
lon = pd.to_numeric(road["Longitude"], errors="coerce")
inside = ((lat.between(28.3, 28.9)) & (lon.between(76.8, 77.4)))
print(f"   lat/lon parse ok : {lat.notna().mean():.1%} / {lon.notna().mean():.1%}   "
      f"inside Delhi bbox: {inside.mean():.1%}")

print("\n" + "=" * 90)
print("B. accident_conversations_200.xlsx  -- operator/caller dialogue, the right SHAPE")
print("=" * 90)
conv = pd.read_excel(ROOT + "resource-allocation/accident_conversations_200.xlsx",
                     sheet_name="Conversations")
print(f"rows={len(conv)}  unique={conv['Conversation'].nunique()}")
c0 = conv["Conversation"].iloc[0]
print(f"\n-- full text of conversation #1 ({len(c0)} chars) --\n{c0}\n")
c1 = conv["Conversation"].iloc[7]
print(f"-- conversation #8 --\n{c1[:700]}\n")

# how templated are they? (the audit's "repeated opening" test)
openings = conv["Conversation"].str.slice(0, 60).str.lower()
print(f"repeated-opening rate (first 60 chars): {1 - openings.nunique()/len(conv):.1%}")
cities = {}
for c in conv["Conversation"]:
    for city in ["hyderabad", "delhi", "mumbai", "bangalore", "chennai", "pune"]:
        if city in c.lower():
            cities[city] = cities.get(city, 0) + 1
print(f"city mentions: {cities}")

print("\n" + "=" * 90)
print("C. audio_transcriptions.csv -- REAL 911 call audio, transcribed")
print("=" * 90)
au = pd.read_csv(ROOT + "call-agent/Media/audio_transcriptions.csv")
print(f"rows={len(au)}  unique transcripts={au['transcription'].nunique()}")
print(f"mean length={au['transcription'].str.len().mean():.0f} chars")
for t in au["transcription"].drop_duplicates().head(6):
    print(f"   * {t[:200]}")

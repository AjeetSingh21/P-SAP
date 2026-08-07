"""Build a Hinglish test set from PSAP's own labelled benchmark calls.

Method: take 20 calls from demo_dataset.json, keep the incident and its ground-truth
label EXACTLY as they are, and rewrite only the words into how a Delhi caller actually
speaks — romanised Hindi for most, Devanagari for five. Operator turns stay in English,
as they do in a real Indian control room.

Because the incident and the label are unchanged, any drop in the score is caused by
the LANGUAGE and nothing else. That is the whole point: a controlled comparison, not a
vibe. The English originals are written out too, as the control arm.
"""
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]   # repo root, not a hardcoded drive

OUT = Path(__file__).resolve().parent
SRC = Path(f"{ROOT}/call-agent/frontend/demo_dataset.json")

OP = "Operator: Emergency services, what is your emergency?"

# (benchmark id, hinglish caller turns) — the operator's follow-up is appended below.
CALLS = [
    # ---------------- accident ----------------
    (1,  "Caller: Hello, ek baat batani thi. Humare apartment mein ek bike ne kisi ko takkar maar di.",
         "Operator: Are people injured?", "Caller: Haan, ek aadmi ko chot lagi hai."),
    (11, "Caller: Namaste, report karna tha. Parking area mein bike ne ek aadmi ko maar diya.",
         "Operator: Are people injured?", "Caller: Haan ji, ek ko chot aayi hai."),
    (18, "Caller: Madad kijiye! Jaldi aaiye! Shop ke paas accident ho gaya hai!",
         "Operator: Are people injured?", "Caller: Haan, ek aadmi bura ghayal hai, khoon nikal raha hai."),
    (19, "Caller: Please help chahiye. Parking area mein do gaadiyan takra gayi hain.",
         "Operator: Are people injured?", "Caller: Haan, do log ghayal hain, dono ko chot lagi hai."),
    (20, "Caller: Hello, batana tha. Highway ke paas accident hua hai.",
         "Operator: Are people injured?", "Caller: Haan, ek aadmi ko chot lagi hai."),
    # ---------------- crime ----------------
    (2,  "Caller: Hello, report karna tha. Highway ke paas koi ghar mein ghusne ki koshish kar raha hai.",
         "Operator: Are you in danger?", "Caller: Haan, mujhe lagta hai."),
    (3,  "Caller: Madad chahiye please! Highway ke paas bahar ladai ho rahi hai!",
         "Operator: Are you in danger?", "Caller: Haan ji, dar lag raha hai."),
    (4,  "Caller: Help! Jaldi bhejiye! Highway ke paas humein khatra mehsoos ho raha hai.",
         "Operator: Are you in danger?", "Caller: Haan, bahut dar lag raha hai."),
    (15, "Caller: Madad kijiye jaldi! Humare apartment mein dar lag raha hai, koi bahar khada hai.",
         "Operator: Are you in danger?", "Caller: Haan, mujhe lagta hai khatra hai."),
    (17, "Caller: Hello, batana tha. Street par humein unsafe lag raha hai.",
         "Operator: Are you in danger?", "Caller: Haan, thoda dar to lag raha hai."),
    # ---------------- fire (three in Devanagari) ----------------
    (5,  "Caller: जल्दी आइए! हमारे apartment में कमरे में आग लग गई है!",
         "Operator: Is there fire or smoke?", "Caller: हाँ, हर तरफ धुआँ है।"),
    (9,  "Caller: मदद कीजिए जल्दी! Street पर कुछ जल रहा है!",
         "Operator: Is there fire or smoke?", "Caller: हाँ, बहुत धुआँ निकल रहा है।"),
    (10, "Caller: Please help. Highway ke paas kuch jal raha hai.",
         "Operator: Is there fire or smoke?", "Caller: Haan, dhuan bahut zyada hai."),
    (21, "Caller: जल्दी भेजिए! मेरे house में कमरे में आग लगी है!",
         "Operator: Is there fire or smoke?", "Caller: हाँ, धुआँ भर गया है पूरे घर में।"),
    (23, "Caller: Help chahiye! Apartment mein kamre mein aag lag gayi hai.",
         "Operator: Is there fire or smoke?", "Caller: Haan, dhuan har taraf phail gaya hai."),
    # ---------------- medical (two in Devanagari) ----------------
    (6,  "Caller: Please madad kijiye. Mere papa parking area mein gir gaye hain, behosh hain.",
         "Operator: Is the person breathing?", "Caller: Pata nahi, bahut kamzor lag rahe hain."),
    (7,  "Caller: Hello, batana tha. Highway ke paas ek aadmi behosh pada hai.",
         "Operator: Is the person breathing?", "Caller: Pata nahi chal raha, halat kharab hai."),
    (8,  "Caller: मदद चाहिए! मेरे पापा highway के पास गिर गए, बेहोश हो गए हैं!",
         "Operator: Is the person breathing?", "Caller: पता नहीं, बहुत कमज़ोर लग रहे हैं।"),
    (12, "Caller: जल्दी भेजिए! मेरे house में एक आदमी की साँस नहीं आ रही!",
         "Operator: Is the person breathing?", "Caller: नहीं, साँस नहीं चल रही लगता है।"),
    (13, "Caller: Please jaldi! Humare apartment mein kisi ki saans nahi chal rahi!",
         "Operator: Is the person breathing?", "Caller: Nahi, saans nahi aa rahi."),
]


def main() -> None:
    src = {c["call_id"]: c for c in json.load(SRC.open(encoding="utf-8"))}

    rows = []
    for cid, c1, op2, c2 in CALLS:
        gt = src[cid]["extracted_info"]
        rows.append({
            "call_id": cid,
            "hinglish": f"{OP}\n{c1}\n{op2}\n{c2}",
            "english": src[cid]["clean_conversation"],
            "type": gt["type"],
            "severity": gt["severity"],
            "location": gt["location"],
            "victims": gt["victims"],
        })

    df = pd.DataFrame(rows)
    out = OUT / "hinglish_calls.xlsx"
    df.to_excel(out, index=False)

    print(f"wrote {out}  ({len(df)} calls)")
    print("\nlabel distribution:")
    print(df["type"].value_counts().to_string())
    print(f"\nDevanagari calls : {df['hinglish'].str.contains('[ऀ-ॿ]', regex=True).sum()}")
    print(f"romanised calls  : {len(df) - df['hinglish'].str.contains('[ऀ-ॿ]', regex=True).sum()}")


if __name__ == "__main__":
    main()

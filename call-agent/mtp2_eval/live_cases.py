"""LIVE demo on fresh, realistic emergency scenarios (not from any dataset).

Runs each scenario through the real pipeline the app uses:
  Agent 1 — live local Gemma-3 extraction (7 incident fields)
  Agent 2a — Quick rule-based dispatch (ambulance / police / fire)
  Agent 2b — the retuned fine-tuned gemma-2b dispatcher (nature + units)
"""
from __future__ import annotations
import sys, warnings
from pathlib import Path
warnings.filterwarnings("ignore")
sys.path[:0] = ["/Users/prishakanodia/Desktop/PSAP/PSAP/call_agent_system",
                "/Users/prishakanodia/Desktop/PSAP/PSAP/frontend"]
import streamlit_app as app
import local_allocator as local

CASES = [
    ("Fire",     "There's a fire on the third floor of an apartment on MG Road, I can see "
                 "flames and smoke and two people are still trapped inside."),
    ("Accident", "A car and a motorcycle just collided at the Ring Road junction, the biker "
                 "was thrown off and is bleeding from the head and not moving."),
    ("Medical",  "My father suddenly collapsed clutching his chest, he's breathing heavily "
                 "and sweating a lot, please send help fast."),
    ("Crime",    "Two men with a knife just robbed the jewellery shop on Main Street and ran "
                 "off towards the market."),
    ("Domestic", "I can hear my neighbour screaming, her husband is beating her badly, please "
                 "send someone right now."),
    ("Gas leak", "There is a strong smell of gas in our building and a few people are feeling "
                 "dizzy, I think there is a leak somewhere."),
]


def main():
    print("Loading the fine-tuned dispatcher (gemma-2b, ~1 min)…", flush=True)
    ft = local.FineTunedAllocator()
    print("ready.\n" + "=" * 74)
    for name, text in CASES:
        ex = app.extract_from_text(text, "gemma3_7b")          # Agent 1 (live)
        q = app.rule_based_dispatch(ex)                        # Agent 2a
        fd = ft.dispatch(text)                                 # Agent 2b (fine-tuned)
        print(f"\n📞 {name.upper()} CASE")
        print(f"   \"{text[:88]}…\"")
        print(f"   ── Agent 1 (Gemma-3 extraction) ──")
        print(f"      type={ex.get('type')}  severity={ex.get('severity')}  "
              f"location={ex.get('location')!r}")
        print(f"      services={ex.get('services')}  victims={ex.get('victims')}  "
              f"hazards={ex.get('hazards')}")
        print(f"   ── Agent 2a (Quick dispatch) ──")
        print(f"      🚑 ambulance={q['ambulance']}  🚓 police={q['pcr']}  🚒 fire={q['fire_engine']}")
        print(f"   ── Agent 2b (fine-tuned dispatcher) ──")
        print(f"      nature={fd.get('nature')}  units={fd.get('vehicle_count')}")
    print("\n" + "=" * 74 + "\nDONE — all cases processed live.")


if __name__ == "__main__":
    main()

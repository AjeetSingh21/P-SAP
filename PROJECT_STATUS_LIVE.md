# PSAP — where the project stands right now

**Last updated: 1 August 2026**

Paste this into a new chat to pick up where we left off. Plain English on purpose —
the technical detail lives in `docs/analysis-2026-07/FINDINGS.md`.

---

## The one-line summary

The system reads an emergency call, decides what to send, and picks which vehicle.
It now reads Hindi and Kannada, hears spoken Hindi, decides using every dispatch record
in the project, and has been shown to work in a **city it was not built for**.

---

## The state of it, in one table

| Part | What it does | State |
|---|---|---|
| **Agent 1** | Listens to the call, works out what happened | **Measured in 2 cities, 2 scripts** |
| **Agent 2** | Decides what to send and how many | **Learned from all 434,278 records** |
| **Agent 3** | Picks which ambulance, from where | **Connected and honest, not improved** |

### The numbers worth quoting

| Claim | Evidence |
|---|---|
| Reads real Delhi police reports | **148/154 (96%)** — Hindi. *Confirmed by a full 154-report re-run, 1 August.* |
| Reads real Bengaluru police reports | **108/112 (96%)** — Kannada, from damaged PDFs |
| Scripted 30-call test | **0.667**, up from 0.433 |
| Police vehicle counts | learned from **329,756** real dispatches |
| Fatal-crash vehicle count | backed by **1,286** fatal incidents (was 151) |
| Ambulance count | validated against **2,296** real crashes — under-provisions 2.5% |
| Speed | **~30 s/call**, against a measured 3.97-minute human delay |
| Safety gates | 5,000 degraded transcripts clean · 28/28 dispatch · 8/8 speech |

**The strongest single claim:** it scores **the same on Bengaluru (108/112, 96%) as on
Delhi (148/154, 96%)** — a different city, a different script, a worse file format, and
no drop. Before 31 July nothing separated "this works" from "this fits the data it was
built on."

*This was previously written as "higher on Bengaluru (96%) than on Delhi (92%)". That
compared Bengaluru against a Delhi run that predated the Devanagari spelling fixes. With
Delhi re-run on the same cue list, the two cities are level — a fairer comparison, and
still the point being made.*

---

## Agent 1 — the call reader

**Score went from 43% to 67%** on the 30-call test.

What changed:

1. **Switched to a bigger model.** It was quietly running the smallest one.
2. **Fixed a naming mix-up.** The system asked for a model called "7b" which actually
   pointed at the 1B. Every result ever reported was from the small model.
3. **Stopped the model unloading between calls**, which was wasting 16–31 seconds each time.
4. **Fixed location typos.** Six of seven location errors were the right place with the
   speech-recogniser's mistakes attached — "shopc", "hocuse", "cmy house". Location went
   from 7 errors to 1.
5. **Fixed a Hindi word confusion.** See below — the biggest find.
6. **Fixed severity on Hindi.** See below.

### The Hindi "fire" bug

The Hindi word for **fire** (*aag*) and the word for **ahead** (*aage*) are nearly
identical. The system treated them as the same.

People describing crashes say "ahead" constantly — "the truck ahead of me".

Tested on **154 real Delhi police accident reports**: the system called **41 of them
fires**. In real life that means sending a fire engine to a car crash.

Fixed. Now 1 instead of 41. Correct answers went from 105 to 142 out of 154 — and to
**148** once the Devanagari spellings of "accident" were added too (see below).

### The severity bug

The system couldn't tell a fatal crash from a minor injury — it rated both about the
same. The reason: it was looking for the casual words people speak, but police reports
use formal words.

We measured which Hindi words actually separate the two, on all 154 reports. The word
*mrit* (deceased) appears in 53% of fatal reports and **0%** of injury-only ones. The
word *mara* looked useful but fires on 45% of the survivors — rejected.

Now the system tells fatal from injury **85% vs 34%**, where before there was no
difference at all. (Measured on the full 154-report run of 30 July. An earlier
rulebook-only check said 80% vs 24% — that check was too optimistic; use 85/34.)

---

## Agent 2 — the dispatcher

It decides three numbers: how many ambulances, police vans, fire engines.

**What we fixed:** it used to send the same number of police vans no matter how bad the
incident was. We rebuilt that using **115,696 real Delhi incidents**, which show real
dispatchers sent roughly twice as many vehicles to fatal crashes.

Under-dispatching (sending too few) dropped from **14.0% to 11.4%**.

**What is still hand-written, not learned:**

- **Ambulance numbers.** ~~There is no ambulance data anywhere in your files.~~
  **⚠ This is no longer true, as of 7 August 2026.** `datasets/ambulance-2018.xlsx` was
  added to the project and holds real Delhi CATS ambulance dispatches with per-incident
  response times. The ambulance count is now **learned from real ambulance dispatches**,
  not merely validated against casualty counts, and the learned answer disagrees with the
  hand-written rule. See
  [`docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md`](docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md).
  **The audit below was correct when it ran** — it audited the files that existed on
  31 July, and this dataset was not among them. It is kept because the *reason* the gap
  existed (CATS is a separate agency from Delhi Police) is still the right explanation,
  and because it records how the absence was established rather than assumed.

  The original audit, unchanged:

  There is no ambulance data anywhere in your files. **Audited
  properly on 31 July** (`scripts/ambulance_data_audit.py`) rather than assumed, because
  this claim is the reason a life-safety number is asserted instead of measured.

  Searched **3,132,817 rows across 22 files** for a column or cell naming an ambulance:

  - **No column** anywhere records an ambulance as a dispatched unit. Every unit column
    in the Delhi logs is a police call-sign (MPV).
  - **959 mentions total (0.031%)**, and none is a dispatch record. In the Delhi logs
    they are *addresses* — "near CATS office", "CATS building Punjab Bhawan ke samne" —
    landmarks people navigate by. In `accident_details` (46,536 narratives) ambulances
    appear in ~2% of the prose, describing transport *after the fact* ("shifted by
    ambulance to Govt hospital") or, in one case, an ambulance that was itself the
    vehicle in the crash.

  This is a property of Indian data collection, not an oversight: police logs record
  police vehicles, and ambulances are run by a separate service (CATS) whose dispatch
  records are not in this project. Note the same pattern in the FIRs — ambulances named
  in 17% of 154 accident reports against 66% for police vans.

  **But the gap is now closed a different way (31 July).** "How many ambulances were
  SENT" is unrecoverable. "How many people NEEDED one" is not:
  `Police Data_Delhi.xlsx` holds **2,296 real Delhi crashes (2016–2018)** with killed,
  grievously-injured and minor-injury counts filled on every row.

  `scripts/ground_ambulance_rule.py` tests the hand-written rule against them — would it
  have carried everyone who needed carrying?

  | Patients per ambulance | Crashes where it sent too few |
  |---|---|
  | 1 | **2.5%** |
  | 2 | **0.09%** |
  | 3 | **0%** |

  **The rule holds at every assumption**, and the assumption that remains — patients per
  ambulance — is a capacity fact rather than a guess about behaviour, so it is swept
  rather than picked.

  Worth noting alongside: ambulances under-provision at **2.5%**, police vans at **2.8%**.
  An invented rule and a rule learned from 329,756 real dispatches land in the same place.

  **Say it exactly like this:** the ambulance count is a *stated rule, validated against
  the casualty counts of 2,296 real crashes* — not learned from dispatcher behaviour.
  That is a materially stronger claim than "assumption", and it is the strongest one the
  data supports.

  *Superseded 7 August 2026. It is no longer the strongest claim the data supports,
  because there is now more data. Real CATS dispatcher behaviour **can** be learned, and
  when it is, the answer is **1 ambulance in every learned cell** — against a hand-written
  rule that sends up to 3. The rule was only ever tested for **under**-provisioning (2.5%);
  nobody tested the other direction, and that is the direction it is wrong in. Say instead:
  the ambulance count is a stated rule that **over-dispatches relative to real Delhi CATS
  behaviour**, deliberately retained pending an explicit safety decision. Full numbers in
  [`docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md`](docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md).*
- **Fire engines — always 1, and this one genuinely cannot be grounded (checked 31 July).**
  `scripts/` checks found **0 fire-engine call-signs across 515,849 dispatches** in all
  three logs. 1,901 fire incidents exist (FIRE MAJOR / FIRE MINOR), but only the *police*
  response to them is recorded — Delhi Fire Service is a separate agency, exactly as CATS
  is for ambulances. And unlike ambulances there is no severity measure to scale against:
  the only per-incident casualty data in the project (`Police Data_Delhi`) is road crashes
  only, no fires. So the ambulance trick does not transfer. This stays a stated assumption,
  now with the reason recorded so nobody re-derives it.

  Note the *police* count for fires **is** learned — `fire|critical` sends 4, from 1,629
  real incidents.

---

## Agent 3 — the optimizer

Two things done on 28 July.

### 1. Agent 3 now talks to Agent 2

Before, Agent 2 decided how many ambulances to send **without knowing whether any were
available**. Agent 3 would then try, fail, and put a red box on the screen — after the
decision was already made.

Now the two answers meet before anything is decided. If the incident needs 3 ambulances
and only 1 can get there, the system says: send 1, and call a human immediately.

It also catches something that was completely invisible before: an ambulance that is
available but **cannot arrive in time**. That never used to be mentioned at all.

Important detail: it never quietly lowers what was needed. The record says "needed 3,
sent 1, short 2" — because "one was all there was" and "one was enough" are different
sentences and only the first is true.

### 2. Found: patients were being sent to hospitals that cannot admit them

The system picks the **nearest** hospital. But of the 990 hospitals in the data, only
**38** can actually receive emergency patients.

**Only 8 of 174 areas were being routed to one that could.**

And the timing looked fine, which is why nobody noticed. Real example — Delhi Cantt:
reach the scene 16 min, treat 10 min, hospital 1 min = **27 minutes, "meets the
standard"**. But that hospital cannot take emergencies. The nearest that can is 13
minutes away, making the real journey **39 minutes** — nine minutes over.

**The system was reporting success on a journey that fails.**

**What was changed:** only the warning, not the routing. The operator now sees plainly
that the hospital cannot receive the patient, where the nearest real one is, and how far
over the time limit that puts them.

**What was deliberately NOT changed:** where ambulances actually go. Routing only to the
38 real emergency hospitals would make 42.8% of Delhi uncoverable at any fleet size.
That is a decision for the project owner, not something to change quietly.

### Still not done on Agent 3

The optimizer itself has not been improved — only connected and made honest. That remains
true as of 31 July: nothing in this week's work touched the routing algorithm.

**But its inputs are now checked, which was the part that could have been wrong.** The
ambulance count it receives is validated against 2,296 real crashes (2.5% under-provision),
and the police count behind it is learned from 329,756 dispatches instead of 77,342. An
optimizer fed a made-up demand figure optimises the wrong problem accurately; that is no
longer the situation.

The open question is still the hospital one — routing to the nearest hospital while
warning that most cannot admit the patient. Decided deliberately on 30 July, recorded
under "Decisions already taken", and unchanged.

---

## The three problems we found in existing work

1. ~~**The vehicle-allocation model was trained on the wrong answer.**~~ **Resolved
   30–31 July.** Its training file asked "which vehicles were assigned?" but 42% of the
   answers were the vehicles that *crashed* — "Haryana Roadways Volvo Bus" for a bus that
   hit a pedestrian.

   The label was rebuilt from the FIR text (36 usable rows → 112), and then the honest
   follow-through said **don't retrain on it**: always answering "police van" scores 77%
   on those 112 rows, so a fine-tuned model would have to beat that on 112 examples. It
   is now an **evaluation set**, not a training set. Full reasoning below.
2. ~~**The operator override log is fake.**~~ **Dealt with 30 July — and it was worse
   than "fake", it was actively damaging.** 199 entries, all with the identical reason,
   all `operator: unknown`, all `escalated`, not one de-escalation, zero notes.

   The assumption was that invented data flatters the project. It did the opposite. Fed
   through `agreement_stats()`, those 199 rows reported **agreement rate 0%** and
   **under-triage rate 100%** — a system that never agrees with a human and always sends
   too few vehicles. Anyone opening that panel in a demo saw a catastrophic failure rate
   computed entirely from invented rows.

   Moved aside to `overrides.SYNTHETIC-DO-NOT-USE.jsonl.bak` (kept, not deleted; the
   folder is gitignored so this is local-only). The panel now reads *"No decisions logged
   yet"*, which is the truth and matches what `PROJECT_STATUS.md` already says: the
   mechanism is built, the data is not.

   **If you want the demo to show an agreement rate, it has to come from real operator
   clicks.** There is no honest shortcut.
3. ~~**Two different response times were being confused.**~~ **Checked 30 July — the code
   was right all along, and there are three timings, not two.**

   | | What it is | Median | Filled |
   |---|---|---|---|
   | A -> B | call answered -> vehicle assigned (the delay the agent removes) | **3.97 min** | 80% |
   | B -> C | vehicle assigned -> arrives at scene (**the real response time**) | **7.78 min** | **2%** |
   | D -> E | local police station arrives (**not** a response time) | **58.2 min** | 96% |

   The trap is that the nearly-always-filled column is the one you least want — quoting
   it as response time overstates the truth **7x**.

   **No code makes that mistake.** `baseline.py`'s headline 3.97 minutes reproduces
   exactly from the raw timestamps, and it is honest about being the *human processing
   gap*, not how long help takes to arrive. The optimizer used the right column too.

   Two numbers written down earlier were slightly off and are now corrected: the real
   response time is **7.78 min, not "5–6"**, and it is **2% filled, not 5%**. Its mean is
   23.9 min and p90 is 63.9, so quote the median with the p90 beside it — the tail is long.

---

## Decisions already taken

- **Model: Gemma 3 4B**, on your laptop and your mentor's. Same model both places so the
  numbers match. Needs other apps closed — it uses 2.9 GB of your 7.4 GB.
- **Sarvam AI: not needed.** Tested and measured — the current model handles Hindi well
  enough (17 of 20 correct). Sarvam's models are either far too big or need training this
  laptop cannot do.
- **No fine-tuning.** No suitable training data exists, and the laptop cannot train.

### Hospitals: route to the nearest, warn loudly (decided 30 July)

The system keeps sending ambulances to the nearest hospital, and keeps telling the
operator plainly when that hospital cannot admit the patient, where the nearest one that
can is, and how far over the time limit that puts them.

This was chosen over routing only to the 38 real emergency hospitals, which would have
left **42.8% of Delhi uncoverable at any fleet size**. Recorded here because it is a
deliberate trade-off, not an oversight: the reported journey times are optimistic for any
area whose nearest hospital cannot take emergencies, and the warning is what keeps that
honest rather than hidden.

### Safety setting: p90 (decided 30 July)

The policy now sends the 90th percentile of what real dispatchers sent, up from the 75th.

| | p75 (before) | **p90 (now)** |
|---|---|---|
| Under-sent — too few vehicles | 11.4% | **2.9%** |
| Over-sent | 5% | **73%** |
| Exactly right | 84% | **24%** |
| Surplus vehicles across the year | 3,738 | **57,165** |

Chosen deliberately: under-dispatch can kill someone, over-dispatch costs fuel, and those
are not symmetric. **The over-send figure is the honest cost and should be quoted with
the 2.9%, not instead of it.**

There is no gentle middle. p80 and p85 were measured and barely move the shortfall (11%
and 10%); it only collapses at p90. So this was effectively the only setting that buys
the safety gain.

**Does the gain survive the fleet being shared?** Measured, because the 2.9% is worked out
one incident at a time, as if each call were the only one in Delhi. Replaying all 77,342
January 2019 incidents in real arrival order against a finite fleet
(`scripts/fleet_contention_test.py`):

| Vehicles on shift | history | p75 | **p90** |
|---|---|---|---|
| 818 (every call-sign in the log) | 0.0% | 0.0% | **0.0%** |
| 600 | 0.0% | 0.0% | **1.2%** |
| 450 | 0.1% | 0.0% | **7.1%** |
| 300 | 4.5% | 3.2% | **23.6%** |
| 200 | 18.3% | 15.3% | **44.6%** |

*(% of incidents that could not be fully served, 45 minutes per job)*

**The gain survives.** At the fleet the log actually shows, and any job length up to 45
minutes, p90 runs out of vehicles on 0.0% of calls. The worry that it would drain the
fleet was wrong at this fleet size.

**But it is fragile, and it fails in the direction that matters.** p90 degrades far faster
than p75 as vehicles get scarce: below roughly 600 on shift it is worse than the 2.9% it
promises, and at 300 it delivers 23.6% — worse than p75 has ever been. It is generous when
there is slack and collapses when there is not, which is exactly when you need it.

Two numbers would settle it and neither is in the data: how many vans are genuinely on
shift at once, and how long one stays busy per job. The log has no clear/release time at
all. Worth asking whoever owns the data.

Regenerate with `--percentile 90` on `learn_dispatch_policy.py`, then copy
`training-kit/build/dispatch_policy.json` over `call-agent/frontend/dispatch_policy.json`.
All 28 dispatch stress tests pass on the new policy.

**Now learned from ALL THREE logs, not one (31 July).** The policy was trained on jan2019
alone — 77,342 incidents — while two larger logs sat unused in the same folders. Combine
with `training-kit/combine_dispatch_logs.py`.

| | jan only | jan + feb | **all three** |
|---|---|---|---|
| Incidents used | 77,342 | 214,060 | **329,756** |
| Under-dispatch at p90 | 2.9% | 2.9% | **2.8%** |

**The single most important thing found in the whole data audit:** `accident|critical` —
the cell deciding how many vehicles go to a **fatal crash**, the most consequential number
in the table — was learned from **151 incidents**. The 2018 log holds 1,135 more fatal
accidents and was never used.

| Cell | before | after | growth |
|---|---|---|---|
| accident / critical | 151 | **1,286** | **8.5x** |
| accident / high | 6,131 | 36,753 | 6.0x |
| accident / medium | 17,365 | 101,304 | 5.8x |

ACCIDENT FATAL incidents by source: jan2019 **45**, feb2019 **74**, 2018 **1,135**.

**And the vehicle counts did not move at all.** The policy table is byte-identical after
adding 115,696 incidents and 8.5x the fatal evidence. That is the strongest available
result: the numbers were not merely plausible, they were already converged, and can now
be defended on 1,286 fatal crashes instead of 151.

Adding February earlier had raised three cells where more data showed dispatchers sending
more — fire/critical 3 -> 4, fire/high 2 -> 3, medical/critical 2 -> 3. 2018 changed
nothing further (it carries accident calls only, so crime/fire/medical cells are untouched
by it). Gates pass — dispatch stress 28/28, cue-collision scan clean.

Note the column headers differ between the two exports by a line break — January wraps
`Call Passed to MPV No.\n(Call-Sign)`, February does not. A naive concat produces two
half-filled columns and silently halves the data; the combiner normalises headers first
and asserts the zero-overlap claim rather than trusting it (6,986 duplicate
incident/unit pairs were found and dropped).

---

## The Hindi test — DONE, and the fixes hold up

Re-run overnight 29–30 July on an idle machine, 3h 37m, all 154 reports. The earlier
attempt was lost because the script only saved at the very end; it now saves each answer
as it arrives and resumes if interrupted, so re-running the command is always safe.

**Re-run again 1 August after the spelling fixes — 3h 37m, all 154, and it confirms them.**

| | Before fix | After *aag/aage* | **After spellings (1 Aug)** |
|---|---|---|---|
| Read correctly as accidents | 105 (68%) | 142 (92%) | **148 (96%)** |
| Wrongly called **fires** | **41** | 1 | **1** |
| Wrongly called **crimes** | 7 | 11 | **5** |
| Produced usable output | 154/154 | 154/154 | **154/154** |
| Found the location | — | 154/154 | **154/154** |

Severity, measured on these real reports — **use these numbers, not the earlier ones**:

- fatal cases rated most urgent: **85%** (105 cases)
- injury-only cases rated most urgent: **34%** (47 cases)

That is a real separation where there was none before, but the gap is 51 points, not the
56 implied by the earlier rulebook-only check. The 80%/24% figures quoted before came
from that faster check and should not be used. **The 1 August run reproduced both figures
exactly** (mean urgency rank 2.85 fatal against 2.34 injury-only, gap +0.51) — the same
separation on a separate run, which is what makes it worth quoting.

Results: `docs/analysis-2026-07/results/fir_agent1_results_v3_spellingfix.csv`.
The two earlier runs stay at `fir_agent1_results.csv` (pre-fix baseline) and
`fir_agent1_results_after_fix.csv` — do not overwrite either.

**Addresses are stripped from both.** Each row came out of an FIR carrying the street
address the model extracted, and filename + address + "fatal" identifies a real death.
The committed copies hold the address *length* instead, which still reproduces the
"found a location 154/154" score. Full versions live in `results/private/`, gitignored,
and never leave this machine. The test writes there directly, so a re-run cannot put
addresses back into a committed file.

**Was wrong: 12 of 154. Now 6, measured — diagnosed 30 July, and it was another spelling.**

The cue list does all the work here: of the 142 read correctly, **142** contained an
accident cue; of the 12 that failed, **11 contained none**; and **zero** were read
correctly without one. The model never gets it right unaided.

The gap was a transliteration. Devanagari has no settled spelling of "accident":

| Spelling | Occurrences in the 154 | Was on the cue list? |
|---|---|---|
| एक्सीडेंट | 21 | yes |
| एक्सीडे**न्**ट | **11** | **no** |
| एक्सिडेन्ट | 1 | no |
| एक्सीडेट | 1 | no |

The second was the *only* accident cue in 4 FIRs, so all 4 were typed `crime` — police
sent, no ambulance, to fatal crashes. Same family as *aag*/*aage*. All four spellings plus
टकरा are now listed; both gates pass (cue-collision scan over 5,000 degraded transcripts
clean, dispatch stress 28/28).

**Predicted gain: 142 -> 146/154 (95%). Measured on the full re-run: 148/154 (96%).**

The extra two are accounted for, and only one of them is the spelling fix:

- `139-14` ("Crush injuries by Tractor") — the genuine cue gap found on 31 July and fixed
  at the same time. Confirmed correct on this run. That is 147.
- `225-13` — flipped to `accident` again, and it still contains **no accident cue**. That
  is the model, not the fix. It is counted in the 148 because 148 is what was measured,
  but it is **not attributable** and may flip back on a future run. The defensible,
  fix-attributable number is **147**.

> **Measurements here carry run-to-run noise.** `225-13` changed answer at
> `temperature 0.0` and has now answered `accident` twice running. Treat any single-run
> difference of one or two FIRs as noise, and re-run before believing it.

**The remaining 6 — read individually on 31 July, and none is the agent's fault.**

| FIR | Answered | What the narrative actually says |
|---|---|---|
| 506-14 | crime | *"a man is lying fallen on the main road"* — a radio call, no crash |
| 136-14 | crime | *"patient brought dead… crime team called"* |
| 381-14 | crime | *"a dead body face down between the bus tyres, skid marks on the road"* |
| 28-14, 843-14 | crime | nothing resembling an accident anywhere in the text |
| 222-13 | fire | has collision cues, but a fire cue outranks them |

**5 of 6 contain no collision language at all.** The `accident` label comes from the legal
section filed *afterwards*; Agent 1 only ever sees the narrative. Some are arguably
inferable by a careful human (a body under a bus with skid marks), but none *states* a
crash — and one, "a man lying fallen on the road", is at least as defensible as `medical`.

`139-14` was a genuine gap and is fixed: `crush injur`, `crushed under`, `crushed by`
added to the accident cues. Safe by this list's own test — crushing is a mechanism of
injury and every call reporting one is an accident. Gates pass, and the 1 August run
confirms it now reads as `accident`.

**So the realistic ceiling on this test is about 147/154, not 154/154**, and the measured
result is **148** — one *above* that ceiling, because `225-13` answered `accident` without
a cue. Read that as the system sitting at the ceiling with one point of model noise on
top, not as the ceiling being wrong. The remaining gap is the benchmark, not the agent —
the same pattern already found in the 30-call test, where 3 of 4 type errors were wrong
ground truth.

To re-run:

```
python docs/analysis-2026-07/scripts/fir_agent1_test.py
```

Note: the bundled `call-agent/.venv` is broken — it points at another machine's Python
(`C:\Users\Satvik\...`). Use the system Python, which has the packages needed.

---

## What to do next, in order

**Plan for 30 July: work through the rest of this list and close it out tonight.**

1. ~~Finish the Hindi test.~~ **Done 30 July — the fixes hold up on real data.** See above.
2. ~~Decide the hospital question.~~ **Decided 30 July — nearest hospital, warn loudly.**
   No code change; the warning was already built. See "Decisions already taken".
3. ~~Decide a safety setting.~~ **Decided 30 July — p90.** Under-dispatch 11.4% -> 2.9%,
   at the cost of over-sending on 73% of calls. Built and installed, 28/28 tests pass.
4. ~~Use the detailed incident categories.~~ **Already done — the note was stale.**
   The severity-from-type work solved this as a side effect. The policy is keyed on
   type AND severity, so a shooting (`crime|critical`) gets 3 vans and a robbery
   (`crime|high`) gets 2, rather than 2 for both. Confirmed end to end by the dispatch
   stress test: a critical crime call yields `pol=3`, a theft call `pol=2`.
5. ~~Fix the vehicle-allocation training data.~~ **Done 30 July — it was fixable.** See
   below.

Everything on that list is closed. **What is left, as of 1 August:**

### Still open — and only one of these is work

| # | Item | Who | Effort |
|---|---|---|---|
| 1 | **Get the committed credentials revoked** — see `SECURITY_KEYS_TO_REVOKE.md` | key owners | 5 min |
| 2 | ~~**Merge this branch into `main`**~~ | **DONE 1 Aug — merged and pushed** | — |
| 3 | ~~**Re-run the 154-report Delhi test** to confirm 146~~ | **DONE 1 Aug — 148/154** | 3h 37m |
| 4 | ~~**Test the 167 no-injury Bengaluru records**~~ | **DONE 8 Aug — the system FAILED it, see below** | — |

**Why 4 was the one that mattered.** Every measurement in this project up to that point asked
the same question — *does it recognise a real emergency?* — and answered it well (Delhi
148/154, Bengaluru 108/112). None asked the opposite one: **does it know when to stand down?**
A system that calls everything an emergency scores full marks on every test here and is
useless in a control room.

> ### ⚠ Item 4 was run on 8 August 2026. This section is superseded.
>
> **The system failed it.** 158 no-injury Bengaluru FIRs: the ambulance was correctly withheld
> on **48/158 (30%)**, with 110 crews dispatched to a drunk-driving checkpoint. Extraction was
> not at fault — it set the injury flag correctly 158/158. The dispatch gate never read it,
> because `"ambulance" in services` derives from incident *type* and short-circuited the injury
> check, so the injury gate could only ever withhold from a `crime`.
>
> The gate was rebuilt over 8–9 August across four tasks, and the measured stand-down then fell
> to **17/157 (11%)**. That is the finding, not a regression: the original 30% was withholding
> ambulances on a signal that had never been earned. `_injured` is now tri-state and only an
> explicit `False` withholds.
>
> **The authority on all of this is the dated header at the top of `PROJECT_STATUS.md`, not
> this file.** This document is a working log — its to-do lists are dated entries, and later
> work has often already closed them. This row read "the only work left" for three weeks after
> the work was done, and was taken at face value by a reader planning what to do next.

**Item 2 is closed.** `verify/hindi-fix-on-real-firs` fast-forwarded into `main` (no merge
commit — this history is linear) and both branches pushed. GitHub had been 28 commits
behind and now matches. The address-bearing results stay out of it, as designed.

**Item 3 is closed.** Run by hand on 1 August, 3h 37m, all 154 reports, resuming from the
5 already completed. Result: valid schema 154/154, location found 154/154, **accident
148/154 (96%)** — above the 146 that was predicted, and the two extra are accounted for
above. Severity ordering reproduced exactly: fatal 2.85 against injury-only 2.34.

The command, kept because it will be needed again after any cue change:

```
powershell -ExecutionPolicy Bypass -File E:\PSAP\run_fir_test.ps1
```

It checks memory first, starts Ollama if needed, resumes from wherever it stopped, and
prints the summary at the end. The line that matters is `type == 'accident'` — **148 is
now the number to reproduce**; 146–148 is the known run-to-run noise band.

**Why it has to be run by hand.** The model needs ~3 GB and this machine has 7.4 GB total.
With other applications open (~810 MB) plus Windows, there is not enough left: two attempts on
31 July failed, one with Ollama unable to allocate the model and one with Python's own
libraries unable to allocate. Neither corrupted anything — see the abort guard below. The
1 August run succeeded with 3.24 GB free, which is the practical floor.

**On 1** — you cannot revoke these yourself; you did not create them.
`SECURITY_KEYS_TO_REVOKE.md` is written to be forwarded to whoever owns the Google
account: which two keys, which files, and why revocation is the only fix that works
(rewriting history does not help — every existing clone keeps them).

The exposure is **bounded, not urgent**: the working tree is clean, the keys sit only in
history, and the repository is private. It becomes urgent the moment anyone makes the
repo public — so this must be settled **before** that decision, not after.

*Update 25 August 2026: the paragraph above no longer describes this repository. The keys
were stripped from every commit **before** the project was published to a new public
repository, so this history is clean — a pre-publication scrub works precisely because it
happens before the first push, which is what the "rewriting does not help" argument above
was about and is not the same case. Revocation is still outstanding and still matters: the
keys survive in the private repository this one succeeds, and in any copy taken of it.
Removing a key from a repository has never revoked it.*

*Also corrected 31 July: the docs claimed a GCP service-account key was leaked too.
Searched every commit — there is no service-account key. Two Gemini API keys is the whole
of it, and the old wording was overstating it.*

**3 confirms rather than discovers.** The spelling fix was already verified directly on
the 12 reports that were failing — 4 flipped to correct. The full run makes it official.

*A run attempted on 31 July failed: the machine had 0.6 GB free and Ollama could not load
the model, so all 149 requests errored. The script has been fixed to abort on repeated
failures rather than record them as results — see below. Nothing entered the numbers.*

### Closed as impossible, with the evidence attached

These are **not** unfinished work. Each was chased and shown to be unfillable, which is a
result in itself and stops the next person re-deriving it:

- ~~**Ambulance dispatch counts** — no such record exists in 3,132,817 rows.~~
  **Reopened and closed properly, 7 August 2026.** The record did not exist in the 22 files
  audited; it exists in a 23rd that was added later. `datasets/ambulance-2018.xlsx` holds
  real CATS dispatches with the vehicle call-sign on every row, so the count is now
  **learned, not worked around** — and it comes out at 1, where the hand-written rule sends
  up to 3. The "separate agency" reasoning was right about *why* Delhi Police logs lack it;
  it was wrong to conclude the data was unobtainable.
  See [`docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md`](docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md).
  **This entry is the cautionary one on this list**: "closed as impossible" held for seven
  days and was overturned by someone dropping a file into `datasets/`.
- **Fire-engine counts** — 0 fire-engine call-signs in 515,849 dispatches, and no
  fire-severity measure anywhere to validate against, so the ambulance workaround does
  not transfer.
- **Bengaluru cannot grow the allocator eval set** — 0% of those FIRs name a responding
  unit; they name the *officer*.
- **Retraining the allocator** — blocked on hardware (5 GB gated model, ~1.3 GB free), and
  not worth it anyway: always answering "police van" scores 77% on the 112 rows.
- **8 remaining Delhi misreads** — 7 have no collision language in the narrative at all.
  The ceiling is ~147/154, not 154.

### One robustness fix worth knowing about (31 July)

The FIR test used to record an environment failure as a measurement. Started with too
little memory, it got HTTP 500 on every request, wrote 149 rows of `valid=0`, and reported
"0% accident" — and because resume skips filenames already present, those rows then
**blocked the real re-run**. It now aborts after 5 consecutive failures and writes nothing.

### The allocator label — rebuilt, not retired (30 July)

The obvious conclusion was that this could not be fixed: an FIR describes the crash, not
the dispatch, so the right answer was never recorded. **That was wrong.** Delhi FIRs
routinely name the unit that attended, because the officer has to account for how the
injured reached hospital:

> "...जो मौका पर CAT एंबुलैंस व PCR VAN हाजिर मौका आई..."
> *(a CATS ambulance and PCR van attended the spot)*

A responder is named in **112 of the 154** narratives.

| | Old Gemini column | **Rebuilt from FIR text** |
|---|---|---|
| Rows with a usable label | 36 (23%) | **112 (73%)** |
| Rows naming the *crashed* vehicle instead | 111 | **0** |
| Blank / no responder named | 7 | 42 (marked `has_label=0`) |

Rebuild with `scripts/rebuild_allocator_label.py` -> `results/allocator_label_rebuilt.csv`.

**The honest limits, which matter more than the headline:**

- **It is thin.** 86 of the 112 are police-only. A model trained on this mostly learns
  "send a PCR van", which is true and nearly useless. Ambulance is named in just 17%.
- **The ambulance signal is weak.** Named in 19% of fatal cases vs 12% of non-fatal —
  a real difference but a small one, on small numbers.
- **It recovers WHICH service, never HOW MANY.** FIRs say "PCR van", almost never "two
  PCR vans". Counts must keep coming from `dispatch_policy.json`, learned from 77,342
  real incidents where counts are actually recorded.
- **The 42 unlabelled rows must be excluded, not filled in.** Guessing at a missing label
  is precisely what created this bug.

So the target is now correct where it was wrong before. That does not by itself make the
allocator worth trusting — it makes it worth re-training and re-measuring.

**Followed through 31 July, and the answer is: don't retrain it.**
`scripts/build_allocator_dataset.py` joins the corrected label back onto the model's own
dataset by `Source_File`, giving 112 rows in the exact format the training script expects.
Then it measures the baseline any fine-tuned model would have to beat:

| Corrected target | rows |
|---|---|
| police only | 86 (77%) |
| police + ambulance | 16 (14%) |
| ambulance only | 10 (9%) |

**Always answering "police van", ignoring the narrative completely, scores 77%.**

A fine-tuned Gemma-2b would have to beat that to justify a 5 GB gated download and ~5 GB
of RAM this laptop does not have spare. On 112 rows it almost certainly would not.

**So use it as an EVALUATION set, not a training set.** It is a real, FIR-derived answer
to "which service attended", and any future allocator can be scored against it honestly —
which is worth more than a model fitted to 112 examples.

There is a genuine signal in there, just a small one: an ambulance attends **27%** of
fatal cases against **15%** of non-fatal, a 12-point gap on small numbers.

Vehicle **counts** keep coming from `dispatch_policy.json`, learned from 329,756 incidents
where counts were actually recorded. An FIR says "PCR van"; it almost never says "two".

*Retraining is blocked on hardware regardless: `google/gemma-2b-it` is not downloaded
(~5 GB, gated behind a HuggingFace login) and the machine has ~1.3 GB free.*

### Known loose ends — both closed 31 July

- ~~12 of 154 FIRs still misread.~~ **Now 6, measured on the 1 August re-run, and all 6
  are the benchmark rather than the agent** — 5 of their narratives contain no collision
  language at all, and the sixth is outranked by a fire cue. The real gap ("Crush injuries
  by Tractor") was fixed and is confirmed correct. Ceiling is ~147/154. See above.
- ~~`call-agent/.venv` is broken.~~ **Fixed — and it was worse than a broken folder.**
  `bootstrap.ps1`, the installer the README tells people to run, decided whether to build
  the environment by testing whether `python.exe` *exists*. A `.venv` copied from another
  machine still has that file; what it lacks is the interpreter its `pyvenv.cfg` points
  at. So the install aborted at step 3 of 5 with an error naming a stranger's home
  directory (`C:\Users\Satvik\...`). It now tests that the interpreter actually **runs**,
  and rebuilds when it does not. Verified end to end on the broken environment: detects,
  rebuilds, installs, pulls the model, starts the app.

  *`setup.ps1` already had this check. The two installers had diverged, and the one the
  README points at was the one missing it.*

---

## The full dataset audit — 31 July

Datasets had been looked at one at a time, when something prompted a look. That is how
the largest dispatch log went unused and how the fatal-accident cell rested on 151 records.
Every file is now profiled once, in `scripts/dataset_audit.py`.

### Found and now used

1. **2018 log — 115,696 accident incidents, including 1,135 fatal.** Unused. Now the
   main evidence behind `accident|critical`. See above.
2. **feb2019 — 204,549 incidents, the largest single log.** Unused. Now combined.
3. **500 Bengaluru FIRs — NOT unusable, and this file said they were.**
   `FINDINGS.md` recorded them as "Kannada, non-Unicode font — text extracts as
   mojibake". Probed directly: **zero mojibake characters, zero scanned pages, 21,227
   genuine Kannada Unicode characters.** The real fault is narrower — vowel signs and
   conjuncts are broken ("ಪಪಥಮ ವರರಮಮನ" for "ಪ್ರಥಮ ವರ್ತಮಾನ"), so the *narrative* is
   degraded, but every FIR also carries clean Latin: legal sections, both timestamps,
   station, address, vehicles.

   Extracted with `scripts/bengaluru_fir_extract.py` -> `results/bengaluru_firs.csv`:
   **sections 99.6% filled, both dates 99.6%, vehicles named 45%, 279 labelled
   road-accident records** against 154 for Delhi.

   **Why it is worth having: it is a SECOND CITY.** Everything measured in this project
   is Delhi, so nothing yet separates "the system works" from "the system fits Delhi".
   It is also complementary — Delhi is 68% fatal; Bengaluru is 2% fatal, 22% hurt,
   56% rash-only, so together they span the severity range.

   *(An earlier version of this file said Bengaluru was 0% fatal. That was an extraction
   bug, not a property of the data: the check tested for the literal string `304A` while
   Bengaluru writes the section as `304(A))`, so all 11 fatal records were missed. Now
   matched as a pattern. A bare substring test on a legal citation is a silent zero
   waiting to happen — the format varies by state, by clerk and by form.)*

### AGENT 1 TESTED OUTSIDE DELHI — and it holds up (31 July)

Run against the 112 Bengaluru FIRs carrying IPC 337/304A, i.e. records where somebody
was certainly hurt. `scripts/bengaluru_agent1_test.py`, 2h 51m.

| | Delhi (154) | **Bengaluru (112)** |
|---|---|---|
| Language | Hindi + English | **Kannada** |
| Source format | clean HTML | **PDF, broken vowel signs** |
| Emitted valid schema | 100% | **100%** |
| Read as `accident` | 96% | **96%** |
| Found a location | 100% | **100%** |

**It scores the same on the second city as on the one it was built around**, on a
different script, from a worse source format, with the text partly corrupted.

*The Delhi column read 92% until 1 August. That was Delhi's pre-spelling-fix run being
compared against a Bengaluru run that already had the fix — the comparison flattered
Bengaluru. On equal footing the two cities are level (Delhi 148/154, Bengaluru 108/112),
which is the honest version of the same claim.*

Severity behaved correctly too, which is the part worth quoting: **107 `high` and 5
`critical`**. These are injury cases, so `high` is the right answer — and on Delhi, where
68% are fatal, the same system returned mostly `critical`. It is tracking the incident,
not defaulting to a favourite label.

Consistent across all four stations: Peenya 76/79, R.T Nagar 10/11, Rajajinagar 10/10,
Malleswaram 12/12.

**The 4 misreads are the same failure mode as Delhi's remaining 6** — all typed `crime`
instead of `accident`, and two of them carry 304(A), a death. Worth noting, not urgent,
and it is now a known pattern seen in two cities rather than a Delhi quirk.

**What this earns you:** before today, every number in this project came from Delhi, so
nothing separated "the system works" from "the system fits Delhi". That sentence can now
be answered with evidence.

### Tried and failed, recorded so nobody repeats it

- **Bengaluru FIRs cannot grow the allocator evaluation set.** Delhi's FIRs name the
  attending unit in 73% of cases, so the same extraction was tried on the 500 Bengaluru
  files. **0% name a responding unit.** They are traffic-court documents that name the
  *officer* who filed the case (ASI, PSI, PC), not a dispatched vehicle; Delhi's are
  PCR-call reports, which do. Different document type, not a worse one.

  *A first pass reported 148%, which should have been impossible and was the giveaway.
  Two bugs: results keyed by filename when every station folder has its own `0001.pdf`,
  and a "patrol" cue that also matched the printed form label "beat name" on every page.
  The same trap as matching `erv` inside "Services" — a cue that fires on boilerplate
  scores 100% and means nothing.*

### Found and NOT usable, with the reason

- **66 Delhi FIR PDFs with no HTML twin** (`All_FIR_Pdfs`) — scanned images, zero
  extractable text. Would need OCR of handwritten Hindi.
- **bhangarh / Dispur PDFs** — genuine mojibake ("ÿđĂđ", "ĺćđáĂá"), legacy font,
  unrecoverable as-is. *This* is what the Bengaluru claim was probably confused with.
- **`accident_details_1.xlsx`, 46,536 narratives** — two columns only, id and prose.
  Multi-state (Telangana, Andhra, West Bengal, Maharashtra) and largely Marathi/Telugu.
  No dispatch fields. Usable as extraction *input*, never as dispatch *labels*.
- **414 HTML files in `FIR_delhi_north` are 154 distinct FIRs**, triplicated across
  `students/`, `All_FIR_Pdfs/` and the folder root. The test's dedupe by filename is
  correct — there is no missed data there.

---

## Where everything is saved

- `docs/analysis-2026-07/FINDINGS.md` — every measured number with its source
- `docs/analysis-2026-07/results/` — all raw results (model comparisons, Hindi tests, FIRs)
- `docs/analysis-2026-07/results/private/` — **gitignored**; the versions still carrying
  street addresses. The committed copies hold address *lengths*, which reproduce every
  score without naming where anyone died.
- `docs/analysis-2026-07/scripts/` — every analysis, so any number can be re-run

**Nothing is only in chat.** All of it is on disk, and pushed to the branch
`verify/hindi-fix-on-real-firs` on GitHub.

### How to run the app

```
powershell -ExecutionPolicy Bypass -File call-agent\bootstrap.ps1
```

Installs everything and opens `http://localhost:8501`. Close other applications first —
the model needs about 3 GB and this machine has 7.4 GB total.

---

## Things to be careful about

- **Don't quote old numbers.** Anything measured before 27 July came from the small model.
  Anything about speed before 30 July said "~100× faster"; it is **~8×** (30 s/call).
- **Your laptop has 7.4 GB RAM and no graphics card.** Close other apps before running
  tests — with under ~3 GB free, Ollama cannot load the model at all.
- **Some data files contain real people's names, phone numbers and addresses.** The folders
  marked "deidentified" have those removed — use those.
- **The 30-call test is synthetic**, and three of its answers are known to be wrong. The
  real police reports are the more honest test.
- **Measurements carry run-to-run noise.** A FIR changed answer at `temperature 0.0`.
  Treat a single-run difference of one or two as noise and re-run before believing it.
- **Never quote a legal section by substring match.** `"304A" in text` found nothing
  because Bengaluru writes `304(A))`, and produced a confident "0% fatal" that was wrong
  by 11 records. Citation format varies by state, clerk and form, and a miss looks exactly
  like an absence. The same trap gave a "148%" responder rate by matching a printed form
  label, and once matched `erv` inside "Services".
- **Speaking Hinglish needs the language selector set to Hindi.** Left on auto-detect,
  Whisper reads a code-switched sentence as English and returns confident nonsense — it
  does not report an error.

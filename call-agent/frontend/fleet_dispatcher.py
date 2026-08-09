"""
Turns an extracted incident into a concrete ambulance assignment.

The call agent's LLM says *what happened* and *how many* units are needed. It never
says which ambulance goes. That decision belongs to the coverage optimizer, which
knows where the fleet is parked, how long each base takes to reach each zone, and
how much time is left for the hospital leg once the ambulance arrives.

This module is the seam between the two. It reads the optimizer's build artifacts
(read-only; nothing here re-solves anything) and answers:

    incident location  ->  which zone
    zone               ->  which base has a free ambulance, and how long it takes
    zone               ->  which hospital receives the patient, and does the whole
                           30-minute chain still close

Every number it reports traces back to coverage-optimizer/build/. If those artifacts
are missing, available() says so rather than inventing a fallback.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

import road_eta   # no cycle: road_eta imports only os, threading, time and requests

# call-agent/frontend/ -> call-agent/ -> repo root
ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "coverage-optimizer" / "build"
HERE = Path(__file__).resolve().parent

# The service standard the optimizer was built against (coverage-optimizer/config.py).
TOTAL_BUDGET_MIN = 30.0
ON_SCENE_MIN = 10.0

# Median pre-travel delay over 170,913 real CATS runs (datasets/ambulance-2018.xlsx,
# "Pre-travel delay (in secs)"), measured by
# coverage-optimizer/recalibrate_on_ambulances.py on 2026-08-07.
#
# The optimizer's own fitted turnout is 0.0 - step3's fit hit the lower bound of its
# [0,5] box and the term does no work - so tt_base_to_zone.npy is pure distance x slope
# and every ETA read straight from it is short by roughly this much.
#
# Added HERE rather than rebuilt into the matrix on purpose: refitting the travel model
# on ambulance data was tested on 2026-08-07 and REFUSED (per-row R2 = -0.017, worse than
# predicting the mean, implied speed 3.3 km/h). Mobilisation is the one quantity in that
# dataset that is cleanly measured, so it is the only one adopted.
# See docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md
TURNOUT_MIN = 2.18

# Below this match score, the caller's location did not clearly name a known zone.
# The dispatch is still computed so the operator has something concrete to correct,
# but it is marked needs_confirmation and must not be acted on unconfirmed — an
# ambulance sent to a guessed address is worse than one held for two seconds.
MATCH_CONFIDENT = 0.60

_REQUIRED = [
    "bases.csv",
    "zones.csv",
    "zone_hospital_time.csv",
    "alloc_static.npy",
    "tt_base_to_zone.npy",
    "time_budget_Ti.npy",
]

# Words that carry no signal when matching a caller's phrasing to a station name.
#
# Two kinds are stripped. Generic Delhi name-components (SECTOR, BLOCK, METRO, MARKET)
# recur everywhere and identify nothing. And ordinary English words a caller would use in
# a sentence — chief among them PLACE — must go too: "place" appears in only two station
# names (CONNAUGHT PLACE, SUBHASH PLACE), so a rarity test alone judges it "distinctive",
# and "some place that does not exist" then matched SUBHASH PLACE *with confidence* and
# would have dispatched an ambulance to it. Rare in the station list is not the same as
# meaningful in a sentence.
_NOISE = {
    "near", "at", "the", "in", "on", "by", "opposite", "opp", "behind", "next",
    "to", "outside", "inside", "front", "of", "road", "rd", "street", "st",
    "delhi", "new", "sector", "block", "metro", "station", "chowk", "market",
    "place", "area", "here", "there", "somewhere", "some", "this", "that",
    "is", "are", "does", "not", "exist", "please", "come", "quickly",
}


def check_requirements() -> tuple[bool, str]:
    """Mirror of local_allocator.check_requirements() — same contract the app expects."""
    if not BUILD.is_dir():
        return False, (
            "Coverage-optimizer build data not found. Run the optimizer first:\n"
            "  cd coverage-optimizer && python step1_build_demand.py … step5_optimize.py"
        )
    missing = [f for f in _REQUIRED if not (BUILD / f).exists()]
    if missing:
        return False, (
            "Coverage-optimizer build data is incomplete — missing "
            + ", ".join(missing)
            + ".\nRe-run coverage-optimizer/step3_traveltime.py … step5_optimize.py."
        )
    return True, "ready"


def available() -> bool:
    return check_requirements()[0]


# ---------------------------------------------------------------------------
# location -> zone
# ---------------------------------------------------------------------------
def _haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle km. Vectorised over the second point so a whole hospital list fits."""
    r = 6371.0
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(np.asarray(lon2) - lon1)
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * r * np.arcsin(np.sqrt(a))


_DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def _latinise(s: str) -> str:
    """Devanagari in, rough Latin out. Anything else passes through untouched.

    WITHOUT THIS, A HINDI CALLER'S ADDRESS CANNOT BE ROUTED AT ALL. `_norm` below strips
    every character outside [A-Za-z0-9 ], so a caller who said "लक्ष्मी नगर" had their
    location normalised to the EMPTY STRING — no zone matched, `question_planner` was told
    the location was still unknown, and the agent asked for it again, and again, and the
    call could never complete. The location was extracted correctly and grounded
    correctly; it simply could not survive being turned into something the zone table
    could be searched with.

    `extract_v2` already had to solve this exact problem for its grounding check and its
    transliterator is reused here rather than a second one being written — two spellings
    of the same word drifting apart is how the earlier alias bug happened.
    """
    if not _DEVANAGARI.search(s or ""):
        return s
    try:
        from extract_v2 import _deva_to_latin   # local import: keeps module load order free
        return _deva_to_latin(s)
    except Exception:                            # noqa: BLE001 - never break routing over this
        return s


_IDENT_SIMILAR = 0.72

# Suffixes that classify a Delhi place rather than name it, in both the table's spelling
# and what transliteration makes of them (NGR from "नगर", PURI from "पुरी").
_PLACE_SUFFIXES = ("PURI", "PURA", "PUR", "NAGAR", "NGR", "VIHAR", "BAGH", "BAG",
                   "GARH", "ABAD", "GANJ", "MANDI", "KHAND", "COLONY", "ENCLAVE")


def _strip_place_suffix(w: str) -> str:
    """"SILMPUR" -> "SILM". Leaves the word alone if that would gut it."""
    for suf in _PLACE_SUFFIXES:
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[: -len(suf)]
    return w


def _idents_agree(q_ident: set, k_ident: set) -> bool:
    """Do these two sets of place-naming words refer to the same place?

    Token-to-token alone is not enough, because THE TWO SIDES DO NOT AGREE ON WHERE THE
    WORD ENDS. The station table writes "JANAK PURI" and "SEELAM PUR"; transliterated
    speech arrives fused — "JANKPURI", "SILMPUR". Compared token-wise those scored 0.62
    and 0.46, so the fix for a wrong-district match quietly became a fix that refused two
    correct ones.

    Comparing the whole strings instead does not work either, and the reason is the whole
    point of this guard: joining the generic half back on makes "LAXMINAGAR" and
    "JAMIANAGAR" look alike again. So the classifying SUFFIX is removed from both sides
    and what NAMES the place is compared:

        SILMPUR   -> SILM  vs SEELAM   0.80   accepted
        JANKPURI  -> JANK  vs JANAK    0.89   accepted
        LAXMI     -> LAXMI vs JAMIA    0.60   still refused
        PITAMPURA -> PITAM vs JAIT     0.44   still refused
    """
    variants = lambda s: {w for w in (s | {_strip_place_suffix(x) for x in s}) if w}
    q, k = variants(q_ident), variants(k_ident)
    if any(SequenceMatcher(None, a, b).ratio() >= _IDENT_SIMILAR for a in q for b in k):
        return True

    # CONSONANTS SURVIVE TRANSLITERATION; VOWELS DO NOT. `_deva_to_latin` is deliberately
    # crude and does not model the inherent schwa, so "सीलमपुर" arrives as SILMPUR where
    # the table holds SEELAM PUR — SILM against SEELAM is 0.60 on letters and the correct
    # zone was refused. On the skeleton they are identical: SLM and SLM.
    #
    # Held to a much higher bar than the letter test, because dropping the vowels drops
    # most of what distinguishes two short words. LAXMI and JAMIA stay apart here too
    # (LXM vs JM), which is what makes this safe to add rather than a way back to the bug.
    skel = lambda w: re.sub(r"[AEIOU]", "", w)
    return any(len(sa) >= 3 and len(sb) >= 3
               and SequenceMatcher(None, sa, sb).ratio() >= 0.85
               for sa in map(skel, q) for sb in map(skel, k))


def _norm(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9 ]+", " ", _latinise(str(s or ""))).upper()
    return re.sub(r"\s+", " ", s).strip()


def _tokens(s: str) -> set[str]:
    return {t for t in _norm(s).split() if t and t.lower() not in _NOISE}


@dataclass
class ZoneMatch:
    zone_id: int
    name: str
    score: float          # 0..1; how confidently the caller's text maps to this zone
    demand_weight: float = 0.0

    @property
    def confident(self) -> bool:
        return self.score >= MATCH_CONFIDENT


@dataclass
class Assignment:
    unit: str             # stable call-sign, e.g. AMB-042-1
    base_id: int
    base_name: str
    travel_min: float     # base -> scene DRIVING only, straight from tt_base_to_zone.npy
    eta_min: float        # travel_min + TURNOUT_MIN: when the vehicle is actually there
    within_budget: bool   # eta <= T_i, i.e. this unit can still close the 30-min chain


@dataclass
class Dispatch:
    zone: ZoneMatch
    assignments: list[Assignment]
    hospital_name: str
    hospital_min: float
    time_budget_min: float          # T_i: minutes available to REACH the scene
    alternatives: list[ZoneMatch] = field(default_factory=list)
    shortfall: int = 0              # ambulances asked for but not available anywhere
    # CAN THE NAMED HOSPITAL ACTUALLY TAKE THE PATIENT?
    #
    # `zone_hospital_time.csv` holds the NEAREST hospital, and nearest is not the same as
    # able to receive. Of 990 hospitals in the build only 38 carry an emergency tag, and
    # only 8 of 174 zones are nearest to one of those — so for 166 zones this dispatcher
    # has been naming a destination that cannot admit an emergency. The 30-minute chain
    # then closes on paper against a hospital that would turn the ambulance away.
    #
    # The coverage consequence was already known and disclosed in PROJECT_STATUS (42.8%
    # of demand uncoverable when only emergency hospitals count). What was never changed
    # is what the OPERATOR is told mid-call. These fields say it plainly.
    hospital_can_receive: bool = False
    ed_name: str = ""               # nearest hospital that IS emergency-capable
    ed_min: float = float("nan")    # minutes to it — routinely much further

    @property
    def lead(self) -> Assignment | None:
        return self.assignments[0] if self.assignments else None

    @property
    def needs_confirmation(self) -> bool:
        """True when the location did not clearly resolve — the operator must pick the zone."""
        return not self.zone.confident

    @property
    def travel_to_scene(self) -> float:
        return self.lead.eta_min if self.lead else float("nan")

    @property
    def driving_only(self) -> float:
        """The base → scene leg without mobilisation, as stored by dispatch()."""
        return self.lead.travel_min if self.lead else float("nan")

    @property
    def total_min(self) -> float:
        return self.travel_to_scene + ON_SCENE_MIN + self.hospital_min

    @property
    def meets_standard(self) -> bool:
        return bool(self.lead) and self.total_min <= TOTAL_BUDGET_MIN

    def chain(self) -> list[tuple[str, float]]:
        """The 30-minute chain, leg by leg — what the operator actually needs to see.

        Mobilise is its own leg rather than being folded into the travel time. Without
        the split the total simply grows by two minutes for no reason a reader can see,
        and the first number on screen would stop being the driving time it is labelled
        as. Consumers must NOT index this positionally — the number of legs has changed
        once already, and the two places that did index it were both silently wrong for
        a while before anyone noticed.
        """
        return [
            ("Mobilise", TURNOUT_MIN),
            ("Base → scene", self.driving_only),
            ("Care on scene", ON_SCENE_MIN),
            ("Scene → hospital", self.hospital_min),
        ]


class FleetDispatcher:
    """Read-only view over the optimizer's static plan."""

    def __init__(self) -> None:
        ok, msg = check_requirements()
        if not ok:
            raise FileNotFoundError(msg)

        self.bases = pd.read_csv(BUILD / "bases.csv")
        self.zones = pd.read_csv(BUILD / "zones.csv")
        self.zh = pd.read_csv(BUILD / "zone_hospital_time.csv").set_index("zone_id")
        self.alloc = np.load(BUILD / "alloc_static.npy")          # (n_bases,) ambulances per base
        self.tt = np.load(BUILD / "tt_base_to_zone.npy")          # (n_bases, n_zones) minutes
        self.Ti = np.load(BUILD / "time_budget_Ti.npy")           # (n_zones,) minutes to reach

        # DELHI PLACE NAMES, WHICH ARE NOT POLICE STATION NAMES.
        #
        # `zones.csv` holds 174 station names and callers say localities — Nehru Place,
        # Chandni Chowk, ITO. For those the fuzzy matcher has no correct answer available
        # and returns whichever station sounds closest. Measured on 1,500 held-out real
        # dispatch addresses: 33% accurate overall, and 54% accurate on the answers it
        # called CONFIDENT.
        #
        # This maps locality -> zone, derived from `incident_addr`/`ps_name` in the real
        # logs by docs/analysis-2026-07/scripts/derive_locality_gazetteer.py. Absent file
        # means absent feature: the matcher behaves exactly as it did before.
        self.gazetteer: dict = {}
        try:
            raw = json.loads((HERE / "locality_gazetteer.json").read_text(encoding="utf-8"))
            self.gazetteer = raw.get("entries", {}) or {}
        except Exception:                              # noqa: BLE001 — never fatal
            self.gazetteer = {}

        # Emergency-capable hospitals, and the travel speed the build itself used.
        # The speed is recovered from the build's own numbers rather than assumed, so the
        # ED distance is quoted on exactly the same basis as every other time on screen.
        self._ed = None
        try:
            h = pd.read_csv(BUILD / "hospitals.csv")
            self._ed = h[h.get("has_emergency_tag") == True].reset_index(drop=True)  # noqa: E712
            hh = h.set_index("hospital_id")
            d, t = [], []
            for _, r in self.zh.reset_index().iterrows():
                hid = r["nearest_hospital_id"]
                if hid in hh.index and r["hospital_time_min"] > 0:
                    d.append(_haversine_km(r["lat"], r["lon"],
                                           hh.loc[hid, "lat"], hh.loc[hid, "lon"]))
                    t.append(r["hospital_time_min"])
            self._kmh = float(np.mean(np.array(d) / (np.array(t) / 60))) if d else 10.4
        except Exception:                       # a missing hospitals.csv must not break dispatch
            self._ed, self._kmh = None, 10.4

        # Match against the pre-normalised key the optimizer already built.
        keys = self.zones["key"] if "key" in self.zones else self.zones["station_name"]
        self._keys = [_norm(k) for k in keys]
        self._toks = [_tokens(k) for k in keys]

        # Which words actually IDENTIFY a station? Measure it, don't guess.
        #
        # Delhi station names are built from a small set of generic components — NAGAR,
        # VIHAR, PURI, BAGH, PLACE, COLONY — that recur across dozens of names and carry
        # no location information whatsoever. Treating any long shared word as evidence
        # made "some place that does not exist" match SUBHASH PLACE with confidence,
        # because both contain "PLACE": nonsense would have dispatched an ambulance
        # without ever asking the operator.
        #
        # So a word counts as identifying only if it is RARE across the 174 stations.
        # This is document frequency, and it needs no hand-written stoplist — the data
        # says which words are generic.
        df: dict[str, int] = {}
        for toks in self._toks:
            for w in toks:
                df[w] = df.get(w, 0) + 1
        self._distinctive = {w for w, n in df.items() if n <= 2 and len(w) >= 4}
        # The complement, and NOT merely "not distinctive": a word absent from the table
        # entirely must count as rare, not as generic. See `_identifying`.
        self._generic = {w for w, n in df.items() if n >= 3}

    # -- coordinates, for anything that wants to route the legs for real ----
    def leg_coords(self, disp: "Dispatch", assignment: "Assignment | None" = None) -> dict:
        """(lat, lon) for the three points of the chain: base, scene, hospital.

        Everything else in this module works in ZONE space, because that is what the
        optimizer solves in and what its travel-time matrices are indexed by. A router
        needs actual points, so they are looked up here — beside the frames they come
        from — rather than in the console, which should not know the shape of these CSVs.

        `assignment` names WHICH ambulance's base to start from. Left None it is the lead,
        which is what every caller wanted while only the lead was ever displayed. Passing
        it matters the moment more than one unit is shown: a dispatch routinely draws from
        several stations — Connaught Place pulls from Kamla Market, South Avenue and Tuglak
        Road — and quoting the lead's drive time beside a unit leaving one of the others is
        a wrong number with the appearance of a measured one.

        Any point that cannot be resolved comes back None instead of a guess. A missing
        hospital coordinate must cost that one leg its real time, not the whole dispatch.
        """
        out = {"base": None, "scene": None, "hospital": None}
        try:
            zid = int(disp.zone.zone_id)
            z = self.zones.loc[self.zones["zone_id"] == zid]
            if len(z):
                out["scene"] = (float(z.iloc[0]["lat"]), float(z.iloc[0]["lon"]))
        except Exception:                              # noqa: BLE001
            pass
        try:
            unit = assignment if assignment is not None else disp.lead
            b = self.bases.loc[self.bases["base_id"] == int(unit.base_id)]
            if len(b):
                out["base"] = (float(b.iloc[0]["lat"]), float(b.iloc[0]["lon"]))
        except Exception:                              # noqa: BLE001
            pass
        try:
            hid = int(self.zh.loc[int(disp.zone.zone_id), "nearest_hospital_id"])
            h = pd.read_csv(BUILD / "hospitals.csv").set_index("hospital_id")
            if hid in h.index:
                out["hospital"] = (float(h.loc[hid, "lat"]), float(h.loc[hid, "lon"]))
        except Exception:                              # noqa: BLE001
            pass
        return out

    def unit_road_times(self, disp: "Dispatch") -> list[dict]:
        """One road annotation per assignment, in `disp.assignments` order.

        Lives here rather than as a loop in each app for the same reason `annotate_legs`
        does: `session.py` and `streamlit_app.py` are mirrored by hand and have drifted
        twice. A three-line loop is exactly the size of thing that gets copied and then
        edited in one place only.

        Every entry describes its own unit leaving its own base. The scene -> hospital leg
        is identical across them — it does not depend on which ambulance attends — and the
        router cache means asking for it once per unit costs one request, not N.
        """
        return [road_eta.annotate_legs(self.leg_coords(disp, a), TURNOUT_MIN)
                for a in disp.assignments]

    # -- fleet facts -------------------------------------------------------
    @property
    def fleet_size(self) -> int:
        return int(self.alloc.sum())

    @property
    def bases_used(self) -> int:
        return int((self.alloc > 0).sum())

    def zone_options(self) -> list[tuple[int, str]]:
        """Every zone, busiest first — for the operator's manual override."""
        z = self.zones.sort_values("demand_weight", ascending=False)
        return [(int(r.zone_id), str(r.station_name)) for r in z.itertuples()]

    # -- location -> zone --------------------------------------------------
    def _score_one(self, q: str, qt: set, key: str, toks: set) -> float:
        """How well one caller phrase matches one station name."""
        if q == key:
            return 1.0
        if key in q or q in key:
            # A station name appearing inside the caller's phrase is strong evidence.
            return 0.90
        fuzzy = SequenceMatcher(None, q, key).ratio()
        overlap = len(qt & toks) / len(qt | toks) if (qt | toks) else 0.0

        # A shared IDENTIFYING word beats character-level similarity, and it is not
        # close. "Rohini Sector 7" matched SAROJINI NAGAR at 0.48 on spelling alone — a
        # station 25 km across Delhi — while NORTH ROHINI and SOUTH ROHINI, which contain
        # the very word the caller said, scored lower. Two places are not the same because
        # their letters are similar; they are the same because they share a NAME.
        #
        # Only rare words qualify (see self._distinctive), so "PLACE" or "NAGAR" cannot
        # carry a match on their own.
        shared = (qt & toks) & self._distinctive
        score = max(fuzzy, overlap, 0.80 if shared else 0.0)

        # THE GENERIC HALF OF A DELHI PLACE NAME IS MOST OF ITS CHARACTERS, and the
        # character score cannot tell that half from the half that identifies the place.
        #
        #     SequenceMatcher("LAXMI NAGAR", "JAMIA NAGAR") = 0.818
        #
        # Six of eleven characters are the shared " NAGAR". Nothing about Laxmi is in
        # Jamia, yet that cleared the 0.60 confidence bar and the console reported a
        # confident match between two places at opposite ends of the city. Measured, not
        # hypothetical — it also sent PITAMPURA to JAITPUR (0.625) and put an ambulance
        # from BADARPUR on a call in north-west Delhi.
        #
        # The guard above already refuses to let a SHARED generic token carry a match.
        # This is the same rule applied to the character score, which was walking straight
        # past it: if neither side's identifying word appears on the other, then whatever
        # the letters agree about is the suffix, and that is not evidence.
        #
        # Capped rather than zeroed, and capped just BELOW the bar rather than far below:
        # the zone is still the best guess available and `_dispatch` still computes it, so
        # the operator gets something concrete to correct. It simply stops being reported
        # as certain, which is the difference between "confirm this address" and an
        # ambulance leaving for the wrong district.
        # `self._distinctive` cannot be used for the CALLER's side of this. It is built
        # from the zone table, so a word is "distinctive" only if it appears in one or two
        # station names — and LAXMI appears in NONE, which makes the caller's one
        # identifying word invisible to it and the check silently vacuous. What matters
        # here is the opposite property: is this word GENERIC, i.e. does it recur across
        # the table like NAGAR and PURI do. A word the table has never seen is rare by
        # definition, and rare is exactly what identifies a place.
        if score >= MATCH_CONFIDENT and not shared:
            q_ident = self._identifying(qt)
            k_ident = self._identifying(toks)
            if q_ident and k_ident and not _idents_agree(q_ident, k_ident):
                return min(score, MATCH_CONFIDENT - 0.01)
        return score

    def _identifying(self, tokens: set) -> set:
        """The words that NAME a place, as opposed to classifying it.

        Generic by frequency rather than by a hand-written list: whatever recurs across
        the station table is a suffix (NAGAR, PURI, VIHAR), and no list would have kept
        pace with transliteration anyway — "लक्ष्मी नगर" normalises to "LKSHMI NGR", and
        `NGR` is in no list of Delhi suffixes ever written.
        """
        return {w for w in tokens if len(w) >= 4 and w not in self._generic}

    def match_zone(self, location: str, top_k: int = 4) -> list[ZoneMatch]:
        """Rank zones against a caller's free-text location.

        Scores the caller's phrase AND each locative segment of it, keeping the best.

        WHY THE SEGMENTS MATTER. Scoring only the whole string punishes a caller for
        being helpful: "Seelampur" matches SEELAM PUR at 0.95, but "Seelampur, near the
        police STATION" matched SHASTRI PARK METRO STATION at 0.54 — the landmark the
        caller added to be useful hijacked the match toward a different zone with
        "station" in its name, and the ambulance would have gone there. More information
        made the answer worse, which is the opposite of how a dispatcher should behave.
        So the place name is allowed to win on its own, and a qualifier can only ever add.

        Returns candidates with scores rather than a single answer — a low top score is a
        real signal that the operator should confirm the zone, not something to paper over.
        """
        if not _norm(location):
            return []

        fuzzy = self._fuzzy_match(location, top_k)
        gz = self._gazetteer_match(location)
        if gz is None:
            return fuzzy

        # WHEN THE TWO AGREE, THE GAZETTEER MUST NOT LOWER THE CONFIDENCE.
        #
        # They are independent: one is character similarity against the station list, the
        # other is what real dispatchers did with that place name. Agreement is stronger
        # evidence than either alone, so the higher score stands. Getting this wrong is not
        # theoretical — the first version pinned every weak-share entry to just under the
        # threshold, and `zone_match_test` caught it downgrading "Seelampur" -> SEELAM PUR
        # from 0.95 confident to 0.59 unsure. Refusing a correct address is not the safe
        # side of this trade: it makes the agent re-ask an address the caller already gave,
        # on a call where seconds count.
        if fuzzy and fuzzy[0].zone_id == gz.zone_id:
            best = fuzzy[0] if fuzzy[0].score >= gz.score else gz
            return [best] + fuzzy[1:top_k]
        return [gz] + [m for m in fuzzy if m.zone_id != gz.zone_id][:max(0, top_k - 1)]

    # The share at which a derived entry may be called CONFIDENT. Calibrated, not chosen:
    # measured on held-out real addresses, accuracy by agreement share runs 62% / 74% / 83%
    # / 87% across the 0.6-0.7 / 0.7-0.8 / 0.8-0.9 / 0.9+ bands. Monotonic, so share is a
    # real signal — but nothing reaches 95%, so no entry is trusted outright. At 0.80 the
    # confident answers are 83% right where the fuzzy matcher's were 54%.
    GAZ_CONFIDENT_SHARE = 0.80

    def _gazetteer_match(self, location: str) -> "ZoneMatch | None":
        """The zone a real Delhi call-taker sent to, for a locality the caller named.

        Returns None when nothing matches, which is the ordinary case for two thirds of
        addresses — the fuzzy matcher then runs exactly as before.

        The longest matching phrase wins, not the most frequent: "NEHRU PLACE" must beat
        "NEHRU", because the two-word form is the one that identifies a place. Frequency
        breaks ties.
        """
        if not self.gazetteer:
            return None
        # TRANSLITERATE FIRST. The keys are Latin, because they were derived from a log a
        # Delhi call-taker typed in Latin. A Hindi caller's words are Devanagari, and the
        # first version of this extracted [a-z]+ from them — which returns NOTHING, so the
        # gazetteer was silently dead for every Hindi call. `_norm` already carries
        # extract_v2's transliterator for exactly this reason; not using it was the bug.
        #
        # Crude transliteration will not reach every key ("करोल बाग" -> "KROL BAG" against
        # a "KAROL BAGH" entry), so this is a partial recovery rather than parity with a
        # Latin caller. It is the difference between some entries matching and none.
        text = " ".join(re.findall(r"[a-z]+", _norm(location or "").lower()))
        if not text:
            return None
        padded = f" {text} "
        best_key = None
        best = None
        for key, entry in self.gazetteer.items():
            k = key.lower()
            if f" {k} " not in padded:
                continue
            if best is None or (len(k), entry["n"]) > (len(best_key), best["n"]):
                best_key, best = k, entry
        if best is None:
            return None
        share = float(best.get("share", 0.0))
        # Below the calibrated bar the ZONE is still the best available answer — it beat
        # fuzzy 74% to 45% head to head — but it must not be presented as certain, so the
        # score is pinned just under the confidence threshold and the operator is asked.
        score = share if share >= self.GAZ_CONFIDENT_SHARE else min(share, MATCH_CONFIDENT - 0.01)
        i = self.zones.index[self.zones["zone_id"] == int(best["zone_id"])]
        if not len(i):
            return None
        row = self.zones.loc[i[0]]
        return ZoneMatch(zone_id=int(best["zone_id"]), name=str(row["station_name"]),
                         score=round(float(score), 3),
                         demand_weight=float(row["demand_weight"]))

    def _fuzzy_match(self, location: str, top_k: int = 4) -> list["ZoneMatch"]:
        """Character/token similarity against the 174 station names. See `match_zone`."""

        # The caller's phrase, plus each part of it. Split on commas and on the locative
        # connectors people actually use — "near the metro", "opposite the bank",
        # "market ke paas" — so the place name is scored free of its landmark.
        # THE DEVANAGARI CONNECTIVES WERE MISSING, AND THAT LOST THE PLACE NAME.
        #
        # The romanised forms were here from the start; their Devanagari equivalents were
        # not, so a Hindi caller's sentence was never split and the place name never got
        # scored on its own. Measured on the live console, 9 August 2026:
        #
        #   "लोटस टेम्पल है करोल बाग के पास।"  -> SHALIMAR BAGH  0.419  not confident
        #   "करोल बाग"                          -> KAROL BAGH     0.889  CONFIDENT
        #
        # The system had the right answer inside the sentence and could not see it: "बाग"
        # transliterates into the same generic "BAG" that SHALIMAR BAGH ends with, and over
        # a whole sentence the generic half outweighs the distinctive one. This is the same
        # failure the docstring above describes for "Seelampur, near the police STATION",
        # arriving in the other script.
        #
        # `है` (is) is included deliberately. It is a verb, not a locative, but Hindi
        # locative sentences are built as "X है Y के पास" and splitting there is what
        # isolates the place name. It cannot cost a correct match: the whole string stays
        # in `candidates` and scoring takes the best.
        #
        # NO \b ON THE DEVANAGARI ALTERNATIVES. `है` ends in the vowel sign ै (category Mn),
        # which is not a word character, so `\bहै\b` can never match — there is no word
        # boundary between ै and the following space. This repository has been bitten by
        # that exact fact three times before (`\bनहीं\b` in the negation list, `दो` in
        # question_planner, the whole Kannada boundary class), and writing `\bहै\b` here
        # made it four: the split silently did nothing and the place name stayed buried.
        parts = re.split(r",|\bnear\b|\bopposite\b|\bbehind\b|\bnext to\b|\bin front of\b|"
                         r"\bke paas\b|\bke samne\b|\bke pass\b|"
                         r"के पास|के सामने|के नज़दीक|के नजदीक|के बगल|के करीब|के क़रीब|"
                         r"पर है|में है|है|।", location, flags=re.I)
        candidates = [location] + [p for p in parts if len(_norm(p)) > 2]
        prepared = [(_norm(c), _tokens(c)) for c in candidates]
        prepared = [(q, qt) for q, qt in prepared if q]

        scored: list[ZoneMatch] = []
        for i, (key, toks) in enumerate(zip(self._keys, self._toks)):
            if not key:
                continue
            s = max(self._score_one(q, qt, key, toks) for q, qt in prepared)
            scored.append(
                ZoneMatch(
                    zone_id=int(self.zones.zone_id.iloc[i]),
                    name=str(self.zones.station_name.iloc[i]),
                    score=round(float(s), 3),
                    demand_weight=float(self.zones.demand_weight.iloc[i]),
                )
            )
        scored.sort(key=lambda m: m.score, reverse=True)
        return scored[:top_k]

    # -- zone -> ambulances ------------------------------------------------
    def dispatch(self, zone_id: int, n_ambulances: int = 1,
                 zone: ZoneMatch | None = None,
                 alternatives: list[ZoneMatch] | None = None) -> Dispatch:
        """Assign the n nearest available ambulances to a zone.

        Nearest by travel time, not by distance, and drawn only from bases the
        optimizer actually parked a vehicle at. A base with 2 ambulances can supply
        both; once its vehicles are committed the next-nearest base supplies the rest.
        """
        zone_id = int(zone_id)
        n = max(1, int(n_ambulances))

        remaining = self.alloc.copy()
        order = np.argsort(self.tt[:, zone_id])        # bases, nearest-first for this zone
        Ti = float(self.Ti[zone_id])

        assignments: list[Assignment] = []
        for base_id in order:
            if len(assignments) >= n:
                break
            base_id = int(base_id)
            while remaining[base_id] > 0 and len(assignments) < n:
                seq = int(self.alloc[base_id] - remaining[base_id]) + 1
                travel = float(self.tt[base_id, zone_id])
                eta = travel + TURNOUT_MIN
                assignments.append(
                    Assignment(
                        unit=f"AMB-{base_id:03d}-{seq}",
                        base_id=base_id,
                        base_name=str(self.bases.station_name.iloc[base_id]),
                        travel_min=travel,
                        eta_min=eta,
                        within_budget=eta <= Ti,
                    )
                )
                remaining[base_id] -= 1

        row = self.zh.loc[zone_id]
        hosp = str(row["nearest_hospital_name"])
        if hosp in ("(unnamed)", "nan", ""):
            hosp = f"Hospital #{int(row['nearest_hospital_id'])} (unnamed in OpenStreetMap)"

        can_receive, ed_name, ed_min = self._emergency_hospital(row)

        return Dispatch(
            zone=zone or ZoneMatch(
                zone_id=zone_id,
                name=str(self.zones.station_name.iloc[zone_id]),
                score=1.0,
                demand_weight=float(self.zones.demand_weight.iloc[zone_id]),
            ),
            assignments=assignments,
            hospital_name=hosp,
            hospital_min=float(row["hospital_time_min"]),
            time_budget_min=Ti,
            alternatives=alternatives or [],
            shortfall=max(0, n - len(assignments)),
            hospital_can_receive=can_receive,
            ed_name=ed_name,
            ed_min=ed_min,
        )

    def _emergency_hospital(self, row) -> tuple[bool, str, float]:
        """Is the nearest hospital emergency-capable, and if not, where is the nearest one?

        Returns (can_receive, ed_name, ed_minutes). On any missing data it returns
        (False, "", nan) — unknown is reported as unknown, never as a reassuring yes.
        """
        if self._ed is None or self._ed.empty:
            return False, "", float("nan")
        try:
            hid = int(row["nearest_hospital_id"])
            can = bool((self._ed["hospital_id"] == hid).any())
            d = _haversine_km(row["lat"], row["lon"],
                              self._ed["lat"].values, self._ed["lon"].values)
            j = int(np.argmin(d))
            name = str(self._ed.iloc[j]["name"])
            if name in ("(unnamed)", "nan", ""):
                name = f"Hospital #{int(self._ed.iloc[j]['hospital_id'])} (unnamed in OSM)"
            return can, name, float(d[j] / self._kmh * 60)
        except Exception:
            return False, "", float("nan")

    def dispatch_for(self, location: str, n_ambulances: int = 1) -> Dispatch | None:
        """Convenience path: free-text location straight through to an assignment."""
        cands = self.match_zone(location)
        if not cands:
            return None
        best = cands[0]
        return self.dispatch(best.zone_id, n_ambulances, zone=best, alternatives=cands[1:])


@lru_cache(maxsize=1)
def get_dispatcher() -> FleetDispatcher:
    return FleetDispatcher()


if __name__ == "__main__":
    import sys

    # The chain labels contain arrows; a cp1252 console would die on them.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ok, msg = check_requirements()
    print(f"artifacts: {msg}")
    if not ok:
        raise SystemExit(1)

    fd = get_dispatcher()
    print(f"fleet: {fd.fleet_size} ambulances across {fd.bases_used} of {len(fd.bases)} bases")

    for loc, n in [("Connaught Place", 1), ("near Vasant Kunj", 2), ("Delhi Cantt", 1),
                   ("some place that does not exist", 1)]:
        d = fd.dispatch_for(loc, n)
        print(f"\n--- {loc!r} (asked for {n})")
        if d is None:
            print("    no zone match")
            continue
        print(f"    zone: {d.zone.name}  (match {d.zone.score})"
              f"{'  << NEEDS OPERATOR CONFIRMATION' if d.needs_confirmation else ''}")
        for a in d.assignments:
            flag = "ok" if a.within_budget else "OVER Ti"
            print(f"    {a.unit}  from {a.base_name}  ETA {a.eta_min:.1f} min  [{flag}]")
        if d.shortfall:
            print(f"    shortfall: {d.shortfall} ambulance(s) unavailable")
        print(f"    hospital: {d.hospital_name} ({d.hospital_min:.1f} min)")
        print(f"    chain: {' + '.join(f'{k} {v:.1f}' for k, v in d.chain())}"
              f" = {d.total_min:.1f} min  (T_i={d.time_budget_min:.1f})")
        print(f"    meets 30-min standard: {d.meets_standard}")

# Real Road Distances, Everywhere the System Quotes One

*Design, 9 August 2026.*

**Goal:** every distance and time this system reports should come from the road network
rather than from a straight line with a fudge factor — in the live console, in the Streamlit
app, and in the optimizer that decides which ambulance goes.

**Explicitly not in scope: live traffic.** OSRM answers from a fixed speed profile per road
class. It knows the Yamuna is in the way; it does not know the jam on the bridge this
minute. Live traffic needs Google, Mapbox or TomTom and a billed API key, and that is a
separate decision with a cost and a privacy consequence attached. Nothing in this document
gets us closer to it, and nothing here should be described as though it does.

---

## Where this starts

Two different things are already true, and conflating them is the first mistake available.

**The live console already has real roads.** `call-agent/frontend/road_eta.py` is an OSRM
client, and `console/session.py:215-238` already calls it for both legs of the chain:

| leg | fields |
|---|---|
| assigned vehicle's base → incident site | `road_eta_min`, `road_travel_min`, `road_km` |
| incident site → hospital | `road_hospital_min`, `road_hospital_km` |

It is off unless `PSAP_ROAD_ETA` is set, so in practice nobody has ever seen it.

**The optimizer has never had them.** `coverage-optimizer/step3_traveltime.py:26`:

```
travel_minutes = overhead + (detour_factor * straight_line_km) / speed_kmh
```

This is the model that picks the base and scores the 30-minute chain. It is a straight line.

And `call-agent/frontend/streamlit_app.py` contains **zero** references to `road_eta` — the
grep is empty. Only `console/session.py` and `console/static/app.js` consume it.

### The size of the optimizer problem

| matrix | shape | pairs |
|---|---|---|
| `build/tt_base_to_zone.npy` | 174 × 174 | 30,276 |
| `build/tt_zone_to_hospital.npy` | 174 × 990 | 172,260 |
| | | **202,536** |

174 zones, 174 candidate bases, 990 hospitals. `road_eta.py`'s docstring says the optimizer
"cannot call a router 30,000 times", and against the `/route` endpoint that is correct. OSRM
also has a `/table` endpoint that returns a whole source × destination block in one request,
which turns 202,536 calls into roughly 120 chunked ones. That is what makes this tractable
at all, and it is the only reason this design exists.

---

## The decision that matters most: re-fit, do not replace

The obvious move — take OSRM's driving time as `travel_minutes` — is wrong, and it is wrong
in the direction that flatters the system.

`step3` does not measure distance. It **fits** travel time to reality: 2,270 georeferenced
Delhi crashes supply a real distribution of "how far is an incident from the unit that serves
it", 5,074 real dispatch-to-on-scene durations supply "how long that trip actually took", and
the two are matched by quantile. Those observed durations contain everything a real dispatch
contains — traffic, turnout, the crew finding the address.

OSRM durations contain none of that. They are free-flow. Substituting them would make every
coverage number better than reality, which is exactly the failure `step3`'s own docstring
cites Schmid & Doerner (EJOR 2010) for: flat average travel times overstate coverage by ~24%
at peak. Replacing a calibrated estimate with an optimistic one, and calling the result "real
roads", would be a worse system that reads as a better one.

**So the fit stays and only the regressor changes.** Same quantile matching, same 5,074
observed durations, same functional form — but the distance axis becomes OSRM road km
instead of haversine km:

```
travel_minutes = overhead + minutes_per_road_km * road_km
```

The straight-line error leaves the model. The calibration to observed Delhi reality stays.
The detour factor, which existed only to approximate road distance from a straight line,
becomes unnecessary in this arm and must not be applied twice.

---

## Components

### A. `road_eta.enabled()` — a three-state default

`.env` is not read by the console. In fact `grep -rn "load_dotenv("` over the whole tree
returns **no calls at all** — the only two hits are comments in
`frontend/run_allocator_server.py` describing a backend that does it. So "put
`PSAP_ROAD_ETA=1` in `.env`" would not have worked anywhere, and the fix is not to start
adding dotenv loading.

The reason the flag is off by default is that the public demo server is a third party, and
the project's headline promise is that everything runs on your machine. That reason does not
apply to a router you host yourself. So:

| condition | road ETAs |
|---|---|
| `PSAP_ROAD_ETA` set explicitly | wins, either direction |
| unset, `PSAP_OSRM_URL` points at a non-default host | **on** |
| unset, no local router configured | off |

Self-hosting is the signal. Nothing leaves the network, so there is no promise left to
protect and no reason to make the operator opt in. Anyone cloning the repository without a
local router still gets today's behaviour and today's guarantee.

`status()` gains a fourth string for the "on because you configured your own router" case.
The operator-facing text must keep saying that this is real roads and not live traffic; that
sentence is the one thing preventing "about 10 minutes" from being quoted in a review as
though a map with traffic produced it.

**Interface:** unchanged. `enabled()`, `status()`, `minutes()`, `base_url()` keep their
signatures. Callers do not change.

### B. `coverage-optimizer/road_matrix.py` — new

A bulk OSRM `/table` client. Nothing else in the repository should know how OSRM paginates.

```
road_matrix.table(sources, destinations) -> (km: np.ndarray, minutes: np.ndarray)
```

- **Chunked.** Table requests cap total coordinates, so sources and destinations are blocked
  and reassembled. The blocking is the part most likely to be wrong and is what the tests
  target.
- **Resumable, cached to disk.** 202,536 pairs is long enough that an interruption must not
  cost the whole run. Same discipline as `bengaluru_standdown_test.py`, which saves after
  every record for the same reason.
- **Refuses the public demo server.** `router.project-osrm.org` is not intended for bulk use
  and sending it 202,536 Delhi coordinates would be rude and slow. A bulk run against the
  default host aborts with an explanation, and no flag in this design overrides that.
- **Fails loudly.** If the router is unreachable the build stops. It must never fall back to
  straight-line and emit numbers that look like road numbers — that is the single worst
  outcome available here, because the result is indistinguishable from success.

Note the failure mode this does NOT share with `road_eta.py`: there, a router timeout
returning `None` is correct, because a modelled time is always computed alongside and a
caller must never lose their dispatch to a slow third party. Here there is no fallback and
silence is corruption. The two modules make opposite choices deliberately.

### C. `step3_traveltime.py` — a road arm, writing to `build/road/`

A second mode that fits on OSRM road km per the decision above, and writes the same set of
artefacts into `coverage-optimizer/build/road/`:

```
build/road/traveltime_params.json     fitted overhead and minutes-per-road-km
build/road/tt_base_to_zone.npy        174 x 174
build/road/tt_zone_to_hospital.npy    174 x 990
build/road/zone_hospital_time.csv
build/road/road_km_*.npy              the raw router output, kept so the fit can be re-derived
```

**`coverage-optimizer/build/` is not written to.** The existing straight-line artefacts stay
exactly as they are until the comparison in E has been read and a decision taken. This also
honours the standing constraint carried by the previous plan.

The raw road-km matrices are kept, not just the fitted times, so anyone can re-derive the fit
without a second four-figure router run.

### D. Streamlit parity

`streamlit_app.py` gains the same two legs and the same operator-facing note about what the
two times are.

These two files carry mirrored logic by hand and have drifted before — the injury gate landed
in one and not the other, and the docstring in `session.py` exists to say so. So this is not
"add the feature to Streamlit too"; it is "add it and assert they agree", in the same shape as
`standdown_gate_test.py`'s second block.

### E. Compare, then document

Re-run steps 4–8 against `build/road/` and report, side by side with the current published
figures: coverage, the 30-minute chain closure, and the response-time distribution.

Then `PROJECT_STATUS.md`, house convention — superseded wording corrected beside itself in
italics, never deleted, every number naming its source file.

**No number in `build/` is replaced as part of this work.** Whether the road-based build
becomes the published one is a decision to take after reading the delta, not before
measuring it.

---

## Testing

| check | why it exists |
|---|---|
| **lat/lon order** | OSRM takes `lon,lat` — the opposite order to every CSV in this repository. `road_eta.py:116` already flags it as the sort of thing that produces a confident answer about the wrong continent. A fixture with a known Delhi leg goes red if the order flips. |
| **road km ≥ haversine km, every pair** | A road route cannot be shorter than the great circle. A violation means swapped coordinates, a wrong OSM extract, or a unit error. It is free, it covers the whole matrix, and no plausible correct build fails it. |
| **chunk reassembly** | Against a stub server, no network: a block split into chunks must reassemble to the same matrix as one unsplit request. This is where an off-by-one silently transposes a matrix. |
| **resumability** | Interrupt mid-run, resume, and the result must equal the uninterrupted one. |
| **public-host refusal** | A bulk run against `router.project-osrm.org` must abort, not proceed. |
| **console ↔ streamlit parity** | The two mirrored gates must produce identical road fields for the same dispatch. |
| **existing suite** | All eleven gates stay green. `turnout_test.py` in particular: `road_eta_min` carries `TURNOUT_MIN` and `road_hospital_min` deliberately does not, and that asymmetry is easy to break. |

The stub-server tests must not need a network. Only C and E may touch a real router.

---

## Risks

**Local OSRM is a hard prerequisite for C and E.** Docker plus a Delhi OSM extract, a few GB
of disk, a one-time setup. If it is not up, C and E cannot run — and must say so rather than
produce something. A and D have no such dependency and land regardless.

**The road build may make coverage look worse.** Real roads are longer than straight lines,
so the fitted minutes-per-km will fall while the distances rise, and the net effect on the
30-minute chain is genuinely unknown until it is measured. That is the point of E. A result
that moves the headline down is a finding, not a failure, and gets published either way.

**Two OSM vintages could disagree.** The router's extract and the zone/base/hospital
coordinates come from different sources and eras. Out of scope to reconcile, worth stating
so a later reader does not mistake it for precision it does not have.

---

## Open questions

None. Live traffic is deferred by decision, not by omission.

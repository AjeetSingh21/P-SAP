# Data contract

What the coverage optimizer needs from your data, what it does without, and how to
check before you spend time on it.

Nothing here requires you to send the data anywhere. Run `validate()` on Kaggle and it
prints exactly which of the four layers you have.

---

## The four layers

The model needs four things. Only the first is truly mandatory.

### 1. INCIDENTS — where and when calls happen (**required**)

One row per emergency call.

| Field | Type | Required? | Notes |
|---|---|---|---|
| `lat`, `lon` | float | **yes*** | WGS84 decimal degrees |
| `call_time` | datetime | **yes** | when the call was received |
| `zone` | string | *alternative* | if you have no coordinates — see below |
| `priority` | string | no | e.g. `fatal` / `injury` / `minor` |
| `dispatch_time` | datetime | no | **highly valuable** — see layer 5 |
| `arrival_time` | datetime | no | **highly valuable** — arrival on scene |

\* **If you have no lat/lon**, supply a `zone` column (a police station, ward, or
locality name) *plus* a second table mapping each zone name to a lat/lon. This is what
the Delhi build does: the dispatch log has no coordinates, but the station names join to
a station-location file. The optimizer works perfectly well on zone centroids — it just
cannot resolve detail finer than a zone.

**If you have neither coordinates nor a zone name, stop.** The whole model is
geographic; free-text addresses need geocoding first, which is a separate project.

### 2. HOSPITALS — where patients can be taken (**required for the 30-min chain**)

| Field | Type | Required? | Notes |
|---|---|---|---|
| `lat`, `lon` | float | **yes** | |
| `name` | string | no | |
| `has_emergency` | bool | **strongly recommended** | can it receive an ambulance case? |

**`has_emergency` is the single most consequential column in the whole dataset.** In the
Delhi build, counting all 990 hospitals gives 0% of demand uncoverable; counting only the
38 with emergency departments gives **42.8% uncoverable**. The answer to "can we hit 30
minutes" flips entirely on it. If you don't have it, the code will fall back to
OpenStreetMap and report both scenarios as a sensitivity band — but real data here is
worth more than any modelling improvement.

*No hospital file?* `fetch_hospitals_osm()` pulls them from OpenStreetMap for your city's
bounding box, free and without an API key.

### 3. AMBULANCE BASES — candidate parking locations (**optional**)

| Field | Type | Notes |
|---|---|---|
| `lat`, `lon` | float | |
| `name` | string | |
| `capacity` | int | max vehicles that can be stationed here |

*No base file?* The code uses your demand zones as candidate bases. They're real, sensibly
distributed facilities, and it avoids inventing locations. Say so explicitly in the thesis.

### 4. FLEET — how many ambulances exist (**optional**)

Just an integer. If you don't know it, **don't guess** — run the fleet sweep instead and
report the curve. "How many ambulances does the city need?" is a better result than
"here is what the fleet I assumed achieves."

---

## 5. The calibration data (this is the one people forget)

If your incidents have **`dispatch_time` and `arrival_time`**, you can compute real
dispatch-to-on-scene durations. That lets the travel-time model be *fitted* to your city
instead of guessed.

Without it, travel times are an assumption, and every coverage number inherits that
assumption. With it, they are measured.

**One trap, and it is a serious one.** Observed response times contain two different
things:

- **travel** — driving to the scene, which scales with distance
- **queueing** — no ambulance was free, which does not

In the Delhi data, minutes-per-km is flat (~5.7) up to the 60th percentile and then
explodes to 15.9 in the tail. That tail is queueing. If you fit travel time to the whole
distribution, you bake unit-unavailability into the travel matrix — and MEXCLP *already*
models unavailability via the busy fraction `q`, so it gets **counted twice**.

`calibrate_travel_time()` fits only the travel-dominated quantiles and reports the split.
Look at the diagnostic plot it produces; don't just take the number.

---

## Column names: you don't have to rename anything

Pass a mapping. Your columns keep whatever names they already have:

```python
INCIDENT_COLUMNS = {
    "lat":        "Latitude",
    "lon":        "Longitude",
    "call_time":  "Call Received at PA-100",
    "zone":       "Police Station",
    "dispatch_time": "Time of Call Dispatched",
    "arrival_time":  "MPV Reach Time",
}
```

Anything you don't have, leave out. `validate()` reports what it found and what it will
fall back to.

---

## Before you touch real data

Run the pipeline on a synthetic city first:

```python
city = make_synthetic_city(seed=0)
```

It produces incidents, hospitals and bases in the right shape. If the pipeline runs
end-to-end on that, then any failure on your real data is a *data* problem, not a *code*
problem — and you'll know which is which immediately.

---

## Sanity checks worth doing on day one

1. **Do the coordinates land in your city?** Plot them. A stray sign or a swapped
   lat/lon puts incidents in the ocean.
2. **Are timestamps monotonic?** In the Delhi log, call→dispatch has *negative* values
   (minimum −17,276 minutes). Filter, and report how many you dropped.
3. **Does your demand join reproduce a known total?** The Delhi build cross-checks its
   reconstructed per-station demand against an independent incident count and gets
   r = 1.0000. If you have any independent total, check against it.
4. **How many rows do you actually lose to the join?** Delhi loses 47% (they carry a
   numeric code, not a station name). Report the loss; never quietly drop it.

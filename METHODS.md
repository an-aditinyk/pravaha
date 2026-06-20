# Pravāha — Methods & Estimates Note

> "Judges trust a team that knows the difference between a measurement and a model."

This note states exactly which numbers are **measured from the data (FACTS)** and which
are **modelled (ESTIMATES)**, with every formula and assumption. The UI marks each number
with a `DATA` or `EST` pill; this is the long form.

---

## FACTS — measured directly from source

| Fact | Value | How |
|---|---|---|
| Total violations (in Bengaluru bbox) | 298,450 | row count after coord/bbox filter |
| Evening (3–9pm) share, city-wide | **0.85%** | rows with IST hour ∈ [15,21] ÷ total |
| Covered-junction evening share | UCO Bank **14.7%**, Madiwala **8.4%** | same calc, per junction |
| Phantom hotspots | **12** | ~270m cells with n≥400 and <35% junction-tagged |
| Repeat-offender plates (≥5) / max | **3,489 / 55** | groupby vehicle_number |
| Repeat plates' share of all violations | **9.1%** | their rows ÷ all rows |
| Breakdowns / median clearance | **4,886 / 40.7 min** | incident rows, closed−start |
| Breakdowns before 6am / in 3–9pm | **43.7% / 3.4%** | IST start hour |
| Hotspot-ranking precision@10 (held-out) | **0.80** | first-half vs second-half top-10 overlap |
| Breakdown-forecast MAE vs naive | **62% lower** | frequency model on held-out 31 days |

Facts do not depend on any assumption beyond the bounding box and IST conversion.

---

## ESTIMATES — modelled, with assumptions

### E1 · Per-violation congestion cost
`cost = severity × vehicle_footprint`
- **severity** (1.0–3.0): double-parking / main-road / near-traffic-light = 3; road-crossing = 2.5;
  footpath / bus-stop-school-hospital = 2; wrong-parking = 1.5; no-parking = 1; else 1.
- **footprint** (0.4–3.0): lorry/HGV/tanker/bus = 3; LGV = 2; car/jeep/maxi-cab/van = 1.5–1.6;
  autos = 1.2–1.4; two-wheelers = 0.4–0.5; else 1.0.
- *Assumption:* a unit of cost is proportional to the lane-blocking impact of a violation.
  Tables are in `src/config.py` and adjustable.

### E2 · Traffic Pressure Index (0–100)
`Pressure = 100 × (0.50·norm(log1p(cost)) + 0.30·blindness + 0.20·norm(log1p(n)))`,
`blindness = 1 − evening_share / max_evening_share`. Weights are **config, re-weightable live** in the UI.

### E3 · Recoverable vehicle-hours / week (junction cards & queue)
`recoverable = Σcost / weeks × 0.90` — a queueing approximation; 0.90 = the share of chronic
load an officer present at the chokepoint can realistically clear. Reproduces the spec's
Appendix-A figures (e.g. Safina ≈ 852 v-hr/wk). **Flow-neutral** (does not weight by hour).

### E4 · Deployment shift model (the "where & when")
Vehicle-hours of delay scale with traffic flow during a blockage (queueing).
- **Latent evening load**: evenings are unenforced, so evening tickets ≈ 0. We estimate the
  *true* evening load as `cost_day × R`, where **R = 0.133** is the evening:day cost ratio at
  the two junctions that *are* watched (a data-grounded ratio).
- **Peak-flow weight**: evening (16–22h) carries heavier flow than midday, so a violation then
  costs more delay. We weight evening recovery **×2.4** (config). Day = ×1.0.
- Used only by the Deployment Console, not the junction ranking.

### E5 · Uncaught evening tickets  ← *the one to reconcile with the deck*
"If the whole city logged evenings at the rate of the junctions that *are* watched, how many
more evening violations would surface?"
`uncaught = covered_rate × total − evening_caught`.
- **Tool value: ~37k**, using the **pooled** covered rate (Σevening ÷ Σtotal at the two watched
  junctions = **13.1%**). This is the statistically correct pooling.
- **Conservative end: ~22k**, if you use only the lower watched junction (Madiwala, 8.4%).
- The team deck's earlier **~16k** is a more conservative placeholder.
- **Recommendation:** present the pooled ~37k (it's defensible and transparent) or state the
  range **~22k–37k**; make the slide and tool agree. All are clearly labelled estimates.

### E6 · Translation to human / money terms
- **Commuter-hours/day** = recoverable v-hr/week ÷ 7 × **1.6** avg occupancy ≈ **1,968/day**.
- **₹/year** = recoverable v-hr/week × 52 × 1.6 × **₹130** value-of-time ≈ **₹9.3 crore/year**.
- *Assumptions:* 1.6 persons/vehicle (mixed 2W/4W/auto fleet); ₹130/commuter-hour
  (conservative urban-India value-of-time). Both in `src/config.py`.

---

## Honest risks (and how we pre-empt them)

| Risk | Mitigation |
|---|---|
| Vehicle-hour figures are estimates | Labelled `EST`; formula shown; weights adjustable live |
| Blind spot could be upload-timing, not reality | Pre-empted: the two watched junctions log 8–15% evenings on the *same* system |
| "You picked the officer count to flatter the result" | Uplift is positive across the whole slider; the evening-coverage gap is structural (0 officers today) |
| Festival angle has no data | We don't pitch it; we forecast breakdowns (4,886 rows) instead |
| Demo depends on the internet | Self-contained HTML, no map tiles; runs fully offline |

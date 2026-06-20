"""Deployment optimiser — the money shot: WHERE *and WHEN*.

Each officer works one shift (day or evening) at one junction. Vehicle-hours of
delay recovered scale with traffic flow during the shift, so an evening-peak
deployment at a chronic chokepoint recovers far more delay per officer than a
midday one.

  * baseline (current practice): officers follow recorded tickets — and 99% of
    tickets are written in daylight, so the plan is DAY-ONLY, ranked by ticket
    count. The evening peak is invisible to it and goes unstaffed.
  * pravaha: allocates the same officers across day AND evening shifts, ranked by
    recoverable vehicle-hours per officer. It buys evening coverage at the blind
    chokepoints — recovering congestion the ticket-count plan never touches.

The % uplift, and the evening vehicle-hours baseline recovers ZERO of, are the
headline.
"""


def _shift_options(junctions, include_evening):
    """Expand junctions into (junction, shift) deployment options."""
    opts = []
    for j in junctions:
        opts.append({"name": j["name"], "shift": "day", "n": j["n"],
                     "rec": j["rec_day_vhr_week"], "off": j["officers_required"]})
        if include_evening:
            opts.append({"name": j["name"], "shift": "evening", "n": j["n"],
                         "rec": j["rec_evening_vhr_week"], "off": j["officers_required"]})
    return opts


def _greedy(options, budget, key):
    ordered = sorted(options, key=key, reverse=True)
    used, rec, eve_rec, picks, eve_off = 0, 0.0, 0.0, [], 0
    for o in ordered:
        if used + o["off"] > budget:
            continue
        used += o["off"]
        rec += o["rec"]
        if o["shift"] == "evening":
            eve_rec += o["rec"]
            eve_off += o["off"]
        picks.append(o)
    return {"officers_used": used, "recovered_vhr": round(rec, 1),
            "evening_vhr": round(eve_rec, 1), "evening_officers": eve_off,
            "junction_count": len(set(p["name"] for p in picks)),
            "shifts": len(picks)}


def allocate(junctions, budget):
    # Current practice: day-only, ranked by ticket count.
    base = _greedy(_shift_options(junctions, include_evening=False),
                   budget, key=lambda o: o["n"])
    # Pravaha: day + evening, ranked by recoverable v-hr per officer.
    prav = _greedy(_shift_options(junctions, include_evening=True),
                   budget, key=lambda o: o["rec"] / max(o["off"], 1))
    uplift = 0.0
    if base["recovered_vhr"] > 0:
        uplift = round((prav["recovered_vhr"] - base["recovered_vhr"])
                       / base["recovered_vhr"] * 100, 1)
    return {"budget": budget, "baseline": base, "pravaha": prav,
            "uplift_pct": uplift,
            "extra_vhr": round(prav["recovered_vhr"] - base["recovered_vhr"], 1)}


def sweep(junctions, max_officers):
    slim = [{"name": j["name"], "n": j["n"],
             "rec_day_vhr_week": j["rec_day_vhr_week"],
             "rec_evening_vhr_week": j["rec_evening_vhr_week"],
             "officers_required": j["officers_required"]} for j in junctions]
    return [allocate(slim, b) for b in range(0, max_officers + 1)]

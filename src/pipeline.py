"""Pravāha pipeline — one command, two CSVs in, all JSON aggregates out.

    python src/pipeline.py

Reads data/raw/{violations,incidents}.csv, cleans + scores, computes the
junction pressure index, phantom hotspots, the 24h blind clock, KPIs, the
deployment sweep and the breakdown forecast, and writes:
    web/data/*.json     (inspectable aggregates)
    web/app_data.js     (window.PRAVAHA = {...}, loads offline from file://)
"""
import json
import os
import sys
from collections import Counter

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C
from pressure import compute_pressure
from optimise import sweep
from forecast import build_forecast
from backtest import build_backtest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
WEB = os.path.join(ROOT, "web")
WEBDATA = os.path.join(WEB, "data")

COVERED_JUNCTION_HINTS = ["UCO BANK", "MADIWALA CHECK"]  # the two watched junctions


def log(msg):
    print(f"  · {msg}", flush=True)


# ---------------------------------------------------------------------------
def parse_violation_list(raw):
    """Robustly parse a stringified list of violation types."""
    if not isinstance(raw, str) or not raw:
        return []
    s = raw.strip()
    try:
        v = json.loads(s)
        if isinstance(v, list):
            return [str(x).strip() for x in v]
    except Exception:
        pass
    try:
        import ast
        v = ast.literal_eval(s)
        if isinstance(v, list):
            return [str(x).strip() for x in v]
        return [str(v).strip()]
    except Exception:
        return [s]


def to_ist_hour(series_utc):
    dt = pd.to_datetime(series_utc, utc=True, errors="coerce")
    ist = dt.dt.tz_convert(C.IST_TZ)
    return dt, ist


# ---------------------------------------------------------------------------
def load_violations():
    cols = ["id", "latitude", "longitude", "vehicle_type", "violation_type",
            "created_datetime", "junction_name", "police_station", "validation_status",
            "vehicle_number"]
    log("reading violations.csv …")
    df = pd.read_csv(os.path.join(RAW, "violations.csv"), usecols=cols, dtype=str)
    n0 = len(df)

    df["latitude"] = pd.to_numeric(df["latitude"], errors="coerce")
    df["longitude"] = pd.to_numeric(df["longitude"], errors="coerce")
    df = df.dropna(subset=["latitude", "longitude"])

    b = C.BBOX
    df = df[(df.latitude.between(b["lat_min"], b["lat_max"]))
            & (df.longitude.between(b["lon_min"], b["lon_max"]))]
    df = df.drop_duplicates(subset=["id"])
    log(f"violations: {n0} -> {len(df)} after coords/bbox/dedup")

    dt_utc, ist = to_ist_hour(df["created_datetime"])
    df["hour_ist"] = ist.dt.hour
    df["date_ist"] = ist.dt.date
    df = df.dropna(subset=["hour_ist"])
    df["hour_ist"] = df["hour_ist"].astype(int)
    df["is_evening"] = df["hour_ist"].isin(list(C.EVENING_HOURS))

    # --- cost = severity x footprint (vectorised via per-unique-string maps)
    df["vehicle_type"] = df["vehicle_type"].fillna("").str.upper()
    fp_map = {v: C.footprint_for(v) for v in df["vehicle_type"].unique()}
    df["footprint"] = df["vehicle_type"].map(fp_map)

    vt_unique = df["violation_type"].dropna().unique()
    sev_map, prim_map = {}, {}
    for raw in vt_unique:
        types = parse_violation_list(raw)
        sev_map[raw] = C.severity_for(types)
        # primary = highest-severity individual type (for "top offence")
        prim = max(types, key=lambda t: C.severity_for([t]), default="UNKNOWN")
        prim_map[raw] = prim.upper() if prim else "UNKNOWN"
    df["severity"] = df["violation_type"].map(sev_map).fillna(C.SEVERITY_DEFAULT)
    df["primary_violation"] = df["violation_type"].map(prim_map).fillna("UNKNOWN")
    df["cost"] = df["severity"] * df["footprint"]

    return df


def aggregate_junctions(df):
    named = df[(df.junction_name.notna()) & (df.junction_name != "No Junction")]
    g = named.groupby("junction_name")
    rows = []
    for name, sub in g:
        if len(sub) < C.MIN_JUNCTION_RECORDS:
            continue
        top_off = sub["primary_violation"].mode()
        # Split "BTP051 - Safina Plaza Junction" into code + clean display name.
        code, _, disp = name.partition(" - ")
        if not disp:
            code, disp = "", name
        cost_evening = float(sub.loc[sub["is_evening"], "cost"].sum())
        cost_day = float(sub.loc[~sub["is_evening"], "cost"].sum())
        rows.append({
            "name": disp.strip(),
            "code": code.strip(),
            "n": int(len(sub)),
            "cost": round(float(sub["cost"].sum()), 1),
            "cost_day": round(cost_day, 1),
            "cost_evening_obs": round(cost_evening, 1),
            "evening_share": float(sub["is_evening"].mean()),
            "distinct_vehicles": int(sub["vehicle_type"].nunique()),
            "top_violation": (top_off.iloc[0] if len(top_off) else "UNKNOWN"),
            "lat": round(float(sub["latitude"].median()), 6),
            "lon": round(float(sub["longitude"].median()), 6),
            "police_station": (sub["police_station"].mode().iloc[0]
                               if sub["police_station"].notna().any() else ""),
        })
    return pd.DataFrame(rows)


def phantom_hotspots(df):
    d = df.copy()
    d["cell_lat"] = (d.latitude / C.GRID_CELL_DEG).round().astype(int)
    d["cell_lon"] = (d.longitude / C.GRID_CELL_DEG).round().astype(int)
    d["named"] = (d.junction_name.notna()) & (d.junction_name != "No Junction")
    g = d.groupby(["cell_lat", "cell_lon"])
    agg = g.agg(n=("id", "size"),
                named_fraction=("named", "mean"),
                evening_share=("is_evening", "mean"),
                lat=("latitude", "median"),
                lon=("longitude", "median")).reset_index()
    ph = agg[(agg.n >= C.PHANTOM_MIN_N) & (agg.named_fraction < C.PHANTOM_MAX_NAMED)]
    ph = ph.sort_values("n", ascending=False).head(C.PHANTOM_TOP_N)
    out = []
    for _, r in ph.iterrows():
        out.append({"lat": round(float(r.lat), 6), "lon": round(float(r.lon), 6),
                    "n": int(r.n), "named_fraction": round(float(r.named_fraction), 3),
                    "evening_share": round(float(r.evening_share), 4)})
    return out


def repeat_offenders(df):
    # vehicle_number is anonymised but still groupable.
    vc = pd.read_csv(os.path.join(RAW, "violations.csv"),
                     usecols=["vehicle_number"], dtype=str)["vehicle_number"]
    vc = vc[vc.notna() & (vc != "NULL")]
    counts = vc.value_counts()
    repeat = counts[counts >= C.REPEAT_OFFENDER_MIN]
    return {"count": int(len(repeat)), "max": int(counts.max()) if len(counts) else 0,
            "threshold": C.REPEAT_OFFENDER_MIN}


def clock(df, junctions_df):
    by_hour = df.groupby("hour_ist").size().reindex(range(24), fill_value=0)
    total = int(by_hour.sum())
    city_evening_share = float(df["is_evening"].mean())

    # Covered junctions: prove evenings ARE catchable where someone watches.
    covered = []
    for _, r in junctions_df.iterrows():
        nm = r["name"].upper()
        if any(h in nm for h in COVERED_JUNCTION_HINTS):
            covered.append({"name": r["name"],
                            "evening_share": round(float(r["evening_share"]) * 100, 1),
                            "n": int(r["n"])})
    return {
        "by_hour": [int(x) for x in by_hour.values],
        "total": total,
        "evening_hours": list(C.EVENING_HOURS),
        "city_evening_share_pct": round(city_evening_share * 100, 2),
        "covered_junctions": covered,
    }


def load_incidents():
    df = pd.read_csv(os.path.join(RAW, "incidents.csv"), dtype=str)
    df["latitude"] = pd.to_numeric(df["latitude"], errors="coerce")
    df["longitude"] = pd.to_numeric(df["longitude"], errors="coerce")
    df = df.dropna(subset=["latitude", "longitude"])
    b = C.BBOX
    df = df[(df.latitude.between(b["lat_min"], b["lat_max"]))
            & (df.longitude.between(b["lon_min"], b["lon_max"]))]

    start_utc = pd.to_datetime(df["start_datetime"], utc=True, errors="coerce")
    ist_start = start_utc.dt.tz_convert(C.IST_TZ)
    df["hour_ist"] = ist_start.dt.hour
    df["date_ist"] = ist_start.dt.date
    closed_utc = pd.to_datetime(df.get("closed_datetime"), utc=True, errors="coerce")
    end_utc = pd.to_datetime(df.get("end_datetime"), utc=True, errors="coerce")
    clearance_end = closed_utc.fillna(end_utc)
    df["clearance_min"] = (clearance_end - start_utc).dt.total_seconds() / 60.0
    df.loc[(df["clearance_min"] <= 0) | (df["clearance_min"] > 24 * 60), "clearance_min"] = np.nan
    df = df.dropna(subset=["hour_ist"])
    df["hour_ist"] = df["hour_ist"].astype(int)
    n_days = max(start_utc.dt.normalize().nunique(), 1)
    return df, n_days


# ---------------------------------------------------------------------------
def main():
    os.makedirs(WEBDATA, exist_ok=True)
    print("Pravāha pipeline — building aggregates")

    df = load_violations()
    span_days = (max(df["date_ist"]) - min(df["date_ist"])).days + 1
    weeks = max(span_days / 7.0, 1.0)
    log(f"window: {min(df['date_ist'])} → {max(df['date_ist'])} ({span_days}d, {weeks:.1f}w)")

    jdf = aggregate_junctions(df)
    log(f"junctions (>= {C.MIN_JUNCTION_RECORDS} records): {len(jdf)}")
    jdf = compute_pressure(jdf, weeks)

    # --- Latent evening load (the invisible congestion ticket-counting misses) ---
    # R = evening:day cost ratio observed at the two WATCHED junctions. We apply it
    # to every junction's daytime load to estimate the evening congestion that would
    # be recorded if someone were watching. This is the bridge between the blind
    # clock (fact) and the deployment money shot (estimate).
    covered_mask = jdf["name"].str.upper().apply(
        lambda nm: any(h in nm for h in COVERED_JUNCTION_HINTS))
    cov = jdf[covered_mask]
    R = float(cov["cost_evening_obs"].sum() / cov["cost_day"].sum()) if cov["cost_day"].sum() > 0 else 0.15
    jdf["latent_evening_cost"] = (jdf["cost_day"] * R).clip(lower=0)

    # Headline junction recovery (cards / queue): validated flow-neutral estimate
    # = sum(cost)/weeks * 0.90  (reproduces Appendix A, e.g. Safina ≈ 852 v-hr/wk).
    jdf["recoverable_vhr_week"] = (jdf["cost"] / weeks * C.RECOVERY_FACTOR).round(1)

    # Deployment shift model: vehicle-hours of delay scale with traffic flow.
    #   day shift     = observed daytime load × day flow
    #   evening shift = LATENT evening load (R × daytime) × peak flow  ← the
    #   congestion ticket-counting never sees, at the hour it hurts most.
    f = C.RECOVERY_FACTOR
    jdf["rec_day_vhr_week"] = (jdf["cost_day"] * C.SHIFT_DAY["flow"] / weeks * f).round(1)
    jdf["rec_evening_vhr_week"] = (
        jdf["latent_evening_cost"] * C.SHIFT_EVENING["flow"] / weeks * f).round(1)
    log(f"latent evening ratio R (from watched junctions) = {R:.3f}; "
        f"evening peak flow ×{C.SHIFT_EVENING['flow']}")

    junctions = []
    for _, r in jdf.iterrows():
        junctions.append({
            "name": r["name"], "code": r.get("code", ""),
            "lat": r["lat"], "lon": r["lon"],
            "n": int(r["n"]), "cost": float(r["cost"]),
            "evening_share": round(float(r["evening_share"]) * 100, 2),
            "evening_share_frac": round(float(r["evening_share"]), 5),
            "distinct_vehicles": int(r["distinct_vehicles"]),
            "top_violation": r["top_violation"],
            "police_station": r["police_station"],
            # normalised components — let the UI re-weight live:
            "norm_cost": round(float(r["norm_cost"]), 4),
            "blindness": round(float(r["blindness"]), 4),
            "norm_volume": round(float(r["norm_volume"]), 4),
            "pressure": float(r["pressure"]),
            "recoverable_vhr_week": float(r["recoverable_vhr_week"]),
            "rec_day_vhr_week": float(r["rec_day_vhr_week"]),
            "rec_evening_vhr_week": float(r["rec_evening_vhr_week"]),
            "officers_required": int(r["officers_required"]),
        })
    log(f"top junction: {junctions[0]['name']} (pressure {junctions[0]['pressure']})")

    phantom = phantom_hotspots(df)
    log(f"phantom hotspots: {len(phantom)}")

    repeat = repeat_offenders(df)
    log(f"repeat offenders (>= {repeat['threshold']}): {repeat['count']} (max {repeat['max']})")

    clk = clock(df, jdf)
    log(f"city evening share: {clk['city_evening_share_pct']}%  "
        f"covered junctions: {len(clk['covered_junctions'])}")

    total_officers = sum(j["officers_required"] for j in junctions)
    deploy_sweep = sweep(junctions, max_officers=min(total_officers, 80))
    demo_budget = min(20, len(deploy_sweep) - 1)
    log(f"deploy sweep 0..{len(deploy_sweep)-1} officers; "
        f"uplift @ {demo_budget} = {deploy_sweep[demo_budget]['uplift_pct']}%")

    inc, n_days = load_incidents()
    fc = build_forecast(inc, n_days)
    log(f"forecast: {fc['total_breakdowns']} breakdowns, "
        f"median clearance {fc['overall_median_clearance_min']} min, "
        f"{len(fc['corridors'])} corridors")

    bt = build_backtest(df, inc)
    p10 = next((x["precision"] for x in bt["hotspot"]["precision_at_k"] if x["k"] == 10), None)
    log(f"backtest: precision@10={p10}, spearman={bt['hotspot']['spearman']}, "
        f"forecast MAE={bt['forecast']['mae_model'] if bt['forecast'] else 'n/a'} "
        f"(vs naive, {bt['forecast']['improvement_pct'] if bt['forecast'] else 'n/a'}% better)")

    # ---- KPIs ----
    evening_total = int(df["is_evening"].sum())
    # ESTIMATE: uncaught evening tickets if the city logged evenings at the rate
    # of the junctions that ARE watched. Pooled rate (sum evening / sum total at
    # covered junctions) — statistically sounder than averaging per-junction rates.
    cj = clk["covered_junctions"]
    if cj:
        ev_at_covered = sum(c["evening_share"] / 100.0 * c["n"] for c in cj)
        n_at_covered = sum(c["n"] for c in cj)
        covered_rate = ev_at_covered / n_at_covered if n_at_covered else 0.13
    else:
        covered_rate = 0.13
    expected_evening = covered_rate * clk["total"]
    uncaught_evening_est = int(max(expected_evening - evening_total, 0))

    kpis = {
        "total_violations": clk["total"],
        "evening_share_pct": clk["city_evening_share_pct"],
        "evening_caught": evening_total,
        "covered_rate_pct": round(covered_rate * 100, 1),
        "uncaught_evening_est": uncaught_evening_est,
        "phantom_count": len(phantom),
        "junction_count": len(junctions),
        "repeat_offenders": repeat["count"],
        "repeat_max": repeat["max"],
        "total_recoverable_vhr_week": round(sum(j["recoverable_vhr_week"] for j in junctions), 1),
        # Evening-peak congestion currently unaddressed (0.85% enforced) — EST.
        "evening_peak_potential_vhr_week": round(sum(j["rec_evening_vhr_week"] for j in junctions), 1),
        "median_clearance_min": fc["overall_median_clearance_min"],
        "total_officers_required": total_officers,
    }

    # --- Translate vehicle-hours into the judges' language (ESTIMATES) ---
    tot_vhr_wk = kpis["total_recoverable_vhr_week"]
    commuter_hr_day = tot_vhr_wk / 7.0 * C.AVG_VEHICLE_OCCUPANCY
    rupees_year = tot_vhr_wk * 52 * C.AVG_VEHICLE_OCCUPANCY * C.VALUE_OF_TIME_PER_HOUR
    kpis["commuter_hours_per_day"] = int(round(commuter_hr_day))
    kpis["rupees_per_year"] = int(round(rupees_year))
    kpis["rupees_crore_year"] = round(rupees_year / 1e7, 1)
    kpis["value_of_time_per_hour"] = C.VALUE_OF_TIME_PER_HOUR
    kpis["avg_occupancy"] = C.AVG_VEHICLE_OCCUPANCY
    log(f"impact translation: {kpis['commuter_hours_per_day']:,} commuter-hr/day, "
        f"₹{kpis['rupees_crore_year']} cr/year (EST)")

    meta = {
        "window_start": str(min(df["date_ist"])),
        "window_end": str(max(df["date_ist"])),
        "span_days": span_days, "weeks": round(weeks, 1),
        "pressure_weights": C.PRESSURE_WEIGHTS,
        "officer_bands": C.OFFICER_BANDS,
        "recovery_factor": C.RECOVERY_FACTOR,
        "evening_window": [min(C.EVENING_HOURS), max(C.EVENING_HOURS)],
        "bbox": C.BBOX,
        "generated_note": "All vehicle-hour figures are MODELLED ESTIMATES.",
    }

    # Faint background scatter to trace the city's road shape (sampled).
    samp = df.sample(n=min(4000, len(df)), random_state=7)
    scatter = [[round(float(la), 4), round(float(lo), 4)]
               for la, lo in zip(samp["latitude"], samp["longitude"])]

    bundle = {
        "meta": meta, "kpis": kpis, "junctions": junctions,
        "phantom": phantom, "clock": clk, "deploy_sweep": deploy_sweep,
        "forecast": fc, "backtest": bt, "scatter": scatter,
    }

    # Write individual JSON files (inspectable) ...
    for key in ["meta", "kpis", "junctions", "phantom", "clock", "deploy_sweep", "forecast", "backtest"]:
        with open(os.path.join(WEBDATA, f"{key}.json"), "w") as f:
            json.dump(bundle[key], f, indent=2)
    # ... and one offline bundle the HTML loads directly from file://.
    with open(os.path.join(WEB, "app_data.js"), "w") as f:
        f.write("window.PRAVAHA = ")
        json.dump(bundle, f, separators=(",", ":"))
        f.write(";\n")

    print("\n✅ done — wrote web/app_data.js and web/data/*.json")
    print(f"   junctions={len(junctions)}  phantom={len(phantom)}  "
          f"evening={kpis['evening_share_pct']}%  "
          f"top={junctions[0]['name']} ({junctions[0]['pressure']})")


if __name__ == "__main__":
    main()

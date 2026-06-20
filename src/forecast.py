"""Engine 3 — Incident Response Intelligence.

We do NOT forecast festivals (the data has <200 true events). We forecast
vehicle BREAKDOWNS, which dominate the incident file and cluster on a handful
of arterial corridors. Model = transparent frequency baseline: expected
breakdowns per corridor per day-part, learned over the data window. Every
output number is an ESTIMATE (expected count from historical frequency).
"""
import numpy as np
import pandas as pd

# Day-part buckets (IST hour -> label).
DAYPARTS = [
    ("Early (00–06)", 0, 6),
    ("Morning peak (06–10)", 6, 10),
    ("Midday (10–15)", 10, 15),
    ("Evening peak (15–21)", 15, 21),
    ("Night (21–24)", 21, 24),
]


def _daypart(hour):
    for label, lo, hi in DAYPARTS:
        if lo <= hour < hi:
            return label
    return DAYPARTS[-1][0]


def build_forecast(inc: pd.DataFrame, n_days: int):
    """inc: incidents already filtered to bbox, with IST start time parsed.
    Expects columns: corridor, hour_ist, event_cause, clearance_min."""
    bd = inc[inc["event_cause"].str.contains("breakdown", case=False, na=False)].copy()
    if bd.empty:
        bd = inc.copy()

    bd["daypart"] = bd["hour_ist"].apply(_daypart)
    bd["corridor"] = bd["corridor"].fillna("").str.strip()
    # Totals / shares / clearance use ALL breakdowns. The corridor ranking uses
    # only named corridors (pre-staging needs a named corridor to act on).
    NON_ACTIONABLE = {"", "non-corridor", "unknown", "null", "none"}
    bd_corr = bd[~bd["corridor"].str.lower().isin(NON_ACTIONABLE)]

    # Expected breakdowns/day per corridor x daypart (frequency baseline).
    grid = (bd_corr.groupby(["corridor", "daypart"]).size()
            .rename("count").reset_index())
    grid["expected_per_day"] = (grid["count"] / n_days).round(3)

    # Corridor totals + median clearance (the 43-min stat the spec cites).
    corr = (bd_corr.groupby("corridor")
            .agg(total=("corridor", "size"),
                 median_clearance_min=("clearance_min", "median"))
            .reset_index().sort_values("total", ascending=False))
    corr["per_day"] = (corr["total"] / n_days).round(3)
    corr["median_clearance_min"] = corr["median_clearance_min"].round(1)

    # Peak day-part per corridor for the top corridors.
    matrix = {}
    top_corridors = corr.head(12)["corridor"].tolist()
    for c in top_corridors:
        row = {dp[0]: 0.0 for dp in DAYPARTS}
        sub = grid[grid["corridor"] == c]
        for _, r in sub.iterrows():
            row[r["daypart"]] = float(r["expected_per_day"])
        matrix[c] = row

    overall_median = float(np.nanmedian(bd["clearance_min"].dropna())) if bd["clearance_min"].notna().any() else None

    # Mirror-image finding: breakdowns peak overnight, collapse in the evening —
    # the opposite shift to the parking blind spot.
    n_bd = len(bd)
    early_share = round(float((bd["hour_ist"] < 6).mean()) * 100, 1) if n_bd else 0.0
    evening_share = round(float(bd["hour_ist"].between(15, 21).mean()) * 100, 1) if n_bd else 0.0

    corridors_out = []
    for _, r in corr.head(12).iterrows():
        c = r["corridor"]
        peak_dp = max(matrix.get(c, {}).items(), key=lambda kv: kv[1], default=("—", 0))
        corridors_out.append({
            "corridor": c,
            "total_breakdowns": int(r["total"]),
            "per_day_est": float(r["per_day"]),
            "median_clearance_min": None if pd.isna(r["median_clearance_min"]) else float(r["median_clearance_min"]),
            "peak_daypart": peak_dp[0],
            "peak_per_day_est": round(peak_dp[1], 3),
        })

    return {
        "dayparts": [d[0] for d in DAYPARTS],
        "n_days": n_days,
        "total_breakdowns": int(len(bd)),
        "early_share_pct": early_share,
        "evening_share_pct": evening_share,
        "overall_median_clearance_min": None if overall_median is None else round(overall_median, 1),
        "corridors": corridors_out,
        "matrix": matrix,
    }

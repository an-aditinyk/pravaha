"""Rigour layer — proves the model isn't hindsight.

Two held-out validations, in the judges' own metric language:

  1. Hotspot-ranking precision@k — split the 5 months in half by date. Rank
     junctions by chronic cost on the FIRST half, then check how many of the
     top-k reappear in the top-k of the (unseen) SECOND half. High persistence =
     the chokepoints are chronic and predictable, so pre-deployment is valid.

  2. Breakdown-forecast MAE — train the corridor × day-part frequency model on
     the first 80% of days, predict held-out days, and compare error against a
     naive "city-average" baseline. Beating naive = the corridor signal is real.
"""
import numpy as np
import pandas as pd

from forecast import _daypart


def _spearman(a, b):
    ra = pd.Series(a).rank()
    rb = pd.Series(b).rank()
    if ra.std() == 0 or rb.std() == 0:
        return 0.0
    return float(np.corrcoef(ra, rb)[0, 1])


def hotspot_precision(df, min_records=80):
    """df needs: junction_name, cost, date_ist. Returns precision@k + rank corr."""
    named = df[(df.junction_name.notna()) & (df.junction_name != "No Junction")].copy()
    dates = np.sort(named["date_ist"].unique())
    split = dates[len(dates) // 2]
    first = named[named["date_ist"] < split]
    second = named[named["date_ist"] >= split]

    c1 = first.groupby("junction_name")["cost"].sum()
    c2 = second.groupby("junction_name")["cost"].sum()
    # Only junctions that clear the bar in the training half.
    n1 = first.groupby("junction_name").size()
    elig = n1[n1 >= min_records / 2].index
    c1 = c1[c1.index.isin(elig)]

    common = c1.index.intersection(c2.index)
    corr = _spearman(c1[common].values, c2[common].values)

    rank1 = c1.sort_values(ascending=False)
    rank2 = c2.sort_values(ascending=False)
    out = []
    for k in (5, 10, 20, 30):
        if len(rank1) < k or len(rank2) < k:
            continue
        top1 = set(rank1.head(k).index)
        top2 = set(rank2.head(k).index)
        out.append({"k": k, "precision": round(len(top1 & top2) / k, 3),
                    "hits": len(top1 & top2)})
    return {"precision_at_k": out, "spearman": round(corr, 3),
            "split_date": str(pd.Timestamp(split).date()),
            "junctions_evaluated": int(len(common))}


def forecast_mae(inc):
    """inc needs: corridor, hour_ist, event_cause, and a parsed start date.
    Frequency model vs naive city-average, on held-out days."""
    bd = inc[inc["event_cause"].str.contains("breakdown", case=False, na=False)].copy()
    bd["corridor"] = bd["corridor"].fillna("").str.strip()
    NON = {"", "non-corridor", "unknown", "null", "none"}
    bd = bd[~bd["corridor"].str.lower().isin(NON)]
    bd["daypart"] = bd["hour_ist"].apply(_daypart)

    days = np.sort(bd["date_ist"].unique())
    if len(days) < 10:
        return None
    cut = days[int(len(days) * 0.8)]
    train = bd[bd["date_ist"] < cut]
    test = bd[bd["date_ist"] >= cut]
    n_test_days = max(len(np.unique(test["date_ist"])), 1)

    # Model: expected breakdowns/day per corridor×daypart from training frequency.
    n_train_days = max(len(np.unique(train["date_ist"])), 1)
    rate = (train.groupby(["corridor", "daypart"]).size() / n_train_days)
    # Naive baseline: every cell predicted at the global mean rate.
    naive_rate = len(train) / n_train_days / max(rate.index.nunique(), 1)

    # Actual test counts/day per cell.
    actual = (test.groupby(["corridor", "daypart"]).size() / n_test_days)
    cells = set(rate.index) | set(actual.index)
    err_model, err_naive = [], []
    for cell in cells:
        a = float(actual.get(cell, 0.0))
        m = float(rate.get(cell, 0.0))
        err_model.append(abs(a - m))
        err_naive.append(abs(a - naive_rate))
    mae_model = float(np.mean(err_model)) if err_model else None
    mae_naive = float(np.mean(err_naive)) if err_naive else None
    improvement = (round((1 - mae_model / mae_naive) * 100, 1)
                   if mae_naive and mae_model is not None else None)
    return {"mae_model": round(mae_model, 4) if mae_model is not None else None,
            "mae_naive": round(mae_naive, 4) if mae_naive is not None else None,
            "improvement_pct": improvement,
            "train_days": int(n_train_days), "test_days": int(n_test_days),
            "split_date": str(pd.Timestamp(cut).date()),
            "cells": len(cells)}


def repeat_offender_signal(df):
    """Descriptive: of the busiest months, is repeat-violation pressure chronic?
    Share of violations attributable to repeat plates (>=5) — shows the load is
    concentrated and persistent, not one-off."""
    vc = df["vehicle_number"].dropna()
    vc = vc[vc != "NULL"]
    counts = vc.value_counts()
    repeat_plates = counts[counts >= 5]
    share = float(counts[counts >= 5].sum() / counts.sum()) if counts.sum() else 0.0
    return {"repeat_plate_violation_share_pct": round(share * 100, 1),
            "repeat_plates": int(len(repeat_plates))}


def build_backtest(df, inc):
    return {
        "hotspot": hotspot_precision(df),
        "forecast": forecast_mae(inc),
        "repeat": repeat_offender_signal(df),
    }

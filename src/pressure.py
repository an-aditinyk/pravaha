"""Traffic Pressure Index — the signature math.

Pressure = 100 * ( w_cost*norm(log1p(cost)) + w_blind*blindness + w_vol*norm(log1p(n)) )
  blindness = 1 - (evening_share / max evening_share across junctions)
  norm = min-max across junctions.

We return the three *normalised components* per junction as well, so the front
end can re-weight live without recomputing from raw data.
"""
import numpy as np
import pandas as pd

from config import PRESSURE_WEIGHTS, RECOVERY_FACTOR, officers_for_pressure


def _minmax(s: pd.Series) -> pd.Series:
    lo, hi = s.min(), s.max()
    if hi - lo < 1e-12:
        return pd.Series(0.0, index=s.index)
    return (s - lo) / (hi - lo)


def compute_pressure(jdf: pd.DataFrame, weeks: float,
                     weights: dict | None = None) -> pd.DataFrame:
    """jdf must carry columns: n, cost, evening_share (fraction 0..1)."""
    w = weights or PRESSURE_WEIGHTS
    out = jdf.copy()

    out["norm_cost"] = _minmax(np.log1p(out["cost"]))
    out["norm_volume"] = _minmax(np.log1p(out["n"]))

    max_evening = out["evening_share"].max()
    if max_evening <= 1e-12:
        out["blindness"] = 1.0
    else:
        out["blindness"] = 1.0 - (out["evening_share"] / max_evening)
    out["blindness"] = out["blindness"].clip(0, 1)

    out["pressure"] = 100.0 * (
        w["cost"] * out["norm_cost"]
        + w["blindness"] * out["blindness"]
        + w["volume"] * out["norm_volume"]
    )
    out["pressure"] = out["pressure"].round(1)
    out["officers_required"] = out["pressure"].apply(officers_for_pressure).astype(int)
    # Recoverable vehicle-hours (incl. latent evening) is computed in the pipeline,
    # which holds the day/evening cost split and the covered-junction ratio R.
    return out.sort_values("pressure", ascending=False).reset_index(drop=True)

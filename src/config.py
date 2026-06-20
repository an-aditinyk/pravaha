"""Pravāha — central config. All knobs live here, NOT hard-coded in logic.

Judges can re-weight the Traffic Pressure Index live in the UI; these are the
defaults the pipeline ships with. Severity / footprint maps are the validated
scoring tables from the build spec.
"""

# --- Geography -------------------------------------------------------------
BBOX = {"lat_min": 12.7, "lat_max": 13.35, "lon_min": 77.3, "lon_max": 77.85}

# --- Time ------------------------------------------------------------------
IST_TZ = "Asia/Kolkata"
EVENING_HOURS = range(15, 22)  # 15:00–21:59  (the "3–9pm blind window")

# --- Aggregation thresholds ------------------------------------------------
MIN_JUNCTION_RECORDS = 80      # a junction must have >=80 records to rank
GRID_CELL_DEG = 0.0025         # ~270m phantom-hotspot grid cell
PHANTOM_MIN_N = 400            # cell needs >=400 records to be a phantom
PHANTOM_MAX_NAMED = 0.35       # ...and <35% of them carry a junction code
PHANTOM_TOP_N = 12
REPEAT_OFFENDER_MIN = 5        # vehicles with >=5 violations

# --- Traffic Pressure Index weights (sum to 1.0) ---------------------------
# Pressure = 100 * ( w_cost*norm(log1p(cost)) + w_blind*blindness + w_vol*norm(log1p(n)) )
PRESSURE_WEIGHTS = {"cost": 0.50, "blindness": 0.30, "volume": 0.20}

# Officer staffing requirement by pressure band.
def officers_for_pressure(p: float) -> int:
    if p >= 85:
        return 3
    if p >= 60:
        return 2
    return 1

OFFICER_BANDS = [(85, 3), (60, 2), (0, 1)]  # exposed to the UI for transparency

# Recoverable vehicle-hours/week estimate = sum(cost)/weeks * RECOVERY_FACTOR
RECOVERY_FACTOR = 0.90

# --- Shift model for the deployment optimiser --------------------------------
# Vehicle-hours of delay from a blockage scale with the traffic FLOW during the
# blockage (queueing approximation). Bengaluru's evening peak (≈16–22h) carries
# far heavier flow than midday, so the same violation costs more delay then.
# These flow weights are ESTIMATES and exposed for re-weighting.
SHIFT_DAY = {"key": "day", "label": "Day shift · 10–16h", "flow": 1.0}
SHIFT_EVENING = {"key": "evening", "label": "Evening peak · 16–22h", "flow": 2.4}

# --- Translation to the judges' language (all ESTIMATES, conservative) --------
AVG_VEHICLE_OCCUPANCY = 1.6     # persons per vehicle (mixed 2W/4W/auto fleet)
VALUE_OF_TIME_PER_HOUR = 130    # ₹ per commuter-hour (urban India value-of-time)

# --- Severity map (violation_type -> congestion severity) ------------------
# Matched by exact key first; substrings let us absorb dataset spelling drift.
SEVERITY_EXACT = {
    "DOUBLE PARKING": 3.0,
    "PARKING IN A MAIN ROAD": 3.0,
    "PARKING NEAR TRAFFIC LIGHT OR ZEBRA CROSS": 3.0,
    "PARKING NEAR ROAD CROSSING": 2.5,
    "PARKING ON FOOTPATH": 2.0,
    "PARKING NEAR BUSTOP/SCHOOL/HOSPITAL ETC": 2.0,
    "WRONG PARKING": 1.5,
    "NO PARKING": 1.0,
}
SEVERITY_SUBSTR = [  # (substring, score) checked in order if no exact match
    ("DOUBLE PARKING", 3.0),
    ("MAIN ROAD", 3.0),
    ("TRAFFIC LIGHT", 3.0),
    ("ZEBRA", 3.0),
    ("ROAD CROSSING", 2.5),
    ("FOOTPATH", 2.0),
    ("BUSTOP", 2.0),
    ("SCHOOL", 2.0),
    ("HOSPITAL", 2.0),
    ("WRONG PARKING", 1.5),
    ("NO PARKING", 1.0),
]
SEVERITY_DEFAULT = 1.0

# --- Vehicle footprint map (vehicle_type -> road footprint) ----------------
FOOTPRINT_EXACT = {
    "LORRY/GOODS VEHICLE": 3.0,
    "HGV": 3.0,
    "TANKER": 3.0,
    "MINI LORRY": 3.0,
    "BUS (BMTC/KSRTC)": 3.0,
    "PRIVATE BUS": 3.0,
    "TOURIST BUS": 3.0,
    "FACTORY BUS": 3.0,
    "SCHOOL VEHICLE": 3.0,
    "LGV": 2.0,
    "CAR": 1.6,
    "JEEP": 1.6,
    "MAXI-CAB": 1.5,
    "TEMPO": 1.5,
    "VAN": 1.5,
    "PASSENGER AUTO": 1.3,
    "GOODS AUTO": 1.4,
    "MOTOR CYCLE": 0.5,
    "SCOOTER": 0.4,
    "MOPED": 0.4,
}
FOOTPRINT_SUBSTR = [
    ("LORRY", 3.0),
    ("HGV", 3.0),
    ("TANKER", 3.0),
    ("BUS", 3.0),
    ("TRACTOR", 2.0),
    ("LGV", 2.0),
    ("CAR", 1.6),
    ("JEEP", 1.6),
    ("MAXI", 1.5),
    ("TEMPO", 1.5),
    ("VAN", 1.5),
    ("AUTO", 1.3),
    ("MOTOR CYCLE", 0.5),
    ("SCOOTER", 0.4),
    ("MOPED", 0.4),
]
FOOTPRINT_DEFAULT = 1.0


def severity_for(vtypes) -> float:
    """Max severity across a row's list of violation types."""
    best = SEVERITY_DEFAULT
    for t in vtypes:
        t = (t or "").strip().upper()
        if t in SEVERITY_EXACT:
            best = max(best, SEVERITY_EXACT[t])
            continue
        for sub, sc in SEVERITY_SUBSTR:
            if sub in t:
                best = max(best, sc)
                break
    return best


def footprint_for(vtype: str) -> float:
    t = (vtype or "").strip().upper()
    if t in FOOTPRINT_EXACT:
        return FOOTPRINT_EXACT[t]
    for sub, sc in FOOTPRINT_SUBSTR:
        if sub in t:
            return sc
    return FOOTPRINT_DEFAULT

"""
Hourly availability of German thermal plants as announced before the day-ahead auction.

Source: ENTSO-E Transparency Platform, "Unavailability of generation units"
(A80, units >= 100 MW, REMIT messages, planned and forced) for the bidding
zone DE-LU, and "Installed capacity per production unit" (A71) for 2025.

What the market knew: for every delivery day D, an outage message counts in
the version that was the latest one published before gate closure of the
day-ahead auction (D-1 12:00 Europe/Berlin). Later revisions (an outage that
ended earlier or later than announced, a trip during D) are ignored, and so
are messages cancelled or withdrawn before gate closure. The same rule holds
for any week of 2025, including the test week.

Output: one row per UTC hour, one column per model carrier, value =
1 - unavailable MW / installed MW of the units >= 100 MW of that type.

    ENTSOE_API_TOKEN=... python workshop/analysis/build_thermal_availability.py [MONDAY ...]
"""

import os
import sys
from pathlib import Path

import pandas as pd
from entsoe import EntsoePandasClient

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data/backcast/thermal_availability_entsoe_2025.csv"
TZ = "Europe/Berlin"
ZONE = "DE_LU"
LEAD_IN_DAYS = 2  # as in config/config.backcast.yaml (backcast: lead_in_days)
WEEKS = ["2025-01-06", "2025-06-23", "2025-09-15"]

# ENTSO-E production type -> model carriers it stands for
TYPES = {
    "Fossil Brown coal/Lignite": ["lignite"],
    "Fossil Hard coal": ["coal"],
    "Fossil Gas": ["CCGT", "OCGT"],
    "Fossil Oil": ["oil"],
    "Biomass": ["biomass"],
    "Waste": ["waste"],
}
GONE = {"Cancelled", "Withdrawn"}


def fetch_versions(client, start, end) -> pd.DataFrame:
    """All versions of all outage messages overlapping [start, end)."""
    latest = client.query_unavailability_of_generation_units(ZONE, start=start, end=end)
    latest = latest.reset_index()
    latest = latest[latest.plant_type.isin(TYPES)]
    parts = [latest]
    # earlier versions exist only where the revision number is above 1
    revised = latest.loc[latest.revision > 1, "mrid"].unique()
    print(f"{latest.mrid.nunique()} messages, {len(revised)} with earlier versions")
    for i, mrid in enumerate(revised):
        try:
            v = client.query_unavailability_of_generation_units(ZONE, start=start, end=end, mRID=mrid)
            parts.append(v.reset_index())
        except Exception as e:  # noqa: BLE001
            print(f"  {mrid}: {e}")
    df = pd.concat(parts, ignore_index=True)
    df = df.drop_duplicates(["mrid", "revision", "production_resource_id", "start", "end"])
    for c in ("created_doc_time", "start", "end"):
        df[c] = pd.to_datetime(df[c], utc=True)
    df["unavailable"] = (df.nominal_power - df.avail_qty.astype(float)).clip(lower=0)
    return df


def unavailable_known_at_gate_closure(df: pd.DataFrame, hours: pd.DatetimeIndex) -> pd.DataFrame:
    """MW unavailable per hour and ENTSO-E type, as announced before each day's auction."""
    local_day = hours.tz_convert(TZ).normalize()
    out = []
    for day in local_day.unique():
        gate = day - pd.Timedelta(days=1) + pd.Timedelta(hours=12)
        h = hours[local_day == day]
        known = df[df.created_doc_time <= gate]
        last_rev = known.groupby("mrid").revision.transform("max")
        known = known[(known.revision == last_rev) & ~known.docstatus.isin(GONE)]
        known = known[(known.start < h[-1] + pd.Timedelta(hours=1)) & (known.end > h[0])]
        # per unit and hour: largest announced reduction (planned and forced may overlap)
        per_unit = pd.DataFrame(0.0, index=h, columns=known.production_resource_id.unique())
        for r in known.itertuples():
            mask = (h >= r.start.floor("h")) & (h < r.end)
            col = per_unit.loc[mask, r.production_resource_id]
            per_unit.loc[mask, r.production_resource_id] = col.clip(lower=min(r.unavailable, r.nominal_power))
        unit_type = known.drop_duplicates("production_resource_id").set_index("production_resource_id").plant_type
        out.append(per_unit.T.groupby(unit_type).sum().T.reindex(columns=list(TYPES), fill_value=0.0))
    return pd.concat(out)


def main(weeks):
    client = EntsoePandasClient(api_key=os.environ["ENTSOE_API_TOKEN"])
    units = client.query_installed_generation_capacity_per_unit(
        ZONE, start=pd.Timestamp("2025-01-01", tz=TZ), end=pd.Timestamp("2025-12-31", tz=TZ))
    installed = units.groupby("Production Type")["Installed Capacity [MW]"].sum().astype(float)
    print("Installed MW of units >= 100 MW (A71):\n", installed.reindex(list(TYPES)).round(0))

    frames = []
    for week in weeks:
        monday = pd.Timestamp(week, tz=TZ)
        start, end = monday - pd.Timedelta(days=LEAD_IN_DAYS), monday + pd.Timedelta(days=7)
        hours = pd.date_range(start, end, freq="h", inclusive="left").tz_convert("UTC")
        df = fetch_versions(client, start, end)
        unav = unavailable_known_at_gate_closure(df, hours)
        avail = (1 - unav / installed.reindex(list(TYPES))).clip(0, 1)
        frames.append(avail)
        print(week, "mean availability:\n", avail.mean().round(3))

    res = pd.concat(frames)
    cols = {c: t for t, cs in TYPES.items() for c in cs}
    res = pd.DataFrame({c: res[t] for c, t in cols.items()})
    res.index = res.index.tz_localize(None)
    res.index.name = "time_utc"
    if OUT.exists():
        old = pd.read_csv(OUT, index_col=0, parse_dates=True)
        res = pd.concat([old[~old.index.isin(res.index)], res]).sort_index()
    res.round(4).to_csv(OUT)
    print("wrote", OUT)


if __name__ == "__main__":
    main(sys.argv[1:] or WEEKS)

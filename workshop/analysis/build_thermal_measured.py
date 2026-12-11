"""
Hourly measured German thermal output and day-ahead price, 2025 without September.

Source: Energy-Charts (Fraunhofer ISE), public_power (public net generation)
and price (DE-LU day-ahead, from SMARD) APIs, downloaded month by month for
2025 with September left out, so that no observed outcome of the test week
(15 to 21 Sep) is read. Used to size the must-run floors in
workshop/calibration.py (see workshop/analysis/fit_must_run.py).

Raw files, one per month MM of 2025 except 09 (END = last day of the month):
    https://api.energy-charts.info/public_power?country=de&start=2025-MM-01&end=END -> pp_MM.json
    https://api.energy-charts.info/price?bzn=DE-LU&start=2025-MM-01&end=END        -> price_MM.json

    python workshop/analysis/build_thermal_measured.py <dir with pp_MM.json, price_MM.json>
"""
import json
import sys
from pathlib import Path

import pandas as pd

raw = Path(sys.argv[1])
ROOT = Path(__file__).resolve().parents[2]
# Energy-Charts production type -> model carrier group
NAMES = {
    "Fossil brown coal / lignite": "lignite",
    "Fossil hard coal": "coal",
    "Fossil coal-derived gas": "coal",
    "Fossil gas": "gas",
    "Fossil oil": "oil",
    "Biomass": "biomass",
    "Waste": "waste",
    "Load": "load",
}


def frame(d: dict, rows: dict) -> pd.DataFrame:
    return pd.DataFrame(rows, index=pd.to_datetime(d["unix_seconds"], unit="s"))


parts = []
for f in sorted(raw.glob("pp_*.json")):
    d = json.loads(f.read_text())
    df = frame(d, {p["name"]: p["data"] for p in d["production_types"] if p["name"] in NAMES})
    parts.append(df.T.groupby(NAMES).sum(min_count=1).T)
gen = pd.concat(parts).sort_index()
gen = gen[~gen.index.duplicated()].astype(float).resample("h").mean()  # MW, hourly UTC

prices = []
for f in sorted(raw.glob("price_*.json")):
    d = json.loads(f.read_text())
    prices.append(frame(d, {"price": d["price"]}))
price = pd.concat(prices).sort_index()
price = price[~price.index.duplicated()].astype(float).resample("h").mean()  # EUR/MWh

out = gen.join(price, how="inner").dropna()
out = out[(out.index.year == 2025) & (out.index.month != 9)]
out.index.name = "time_utc"
assert (out.index.month != 9).all()
fn = ROOT / "data/backcast/thermal_measured_2025_without_september.csv"
out.round(1).to_csv(fn)
print(fn, len(out))
print(out.describe().round(0).T)

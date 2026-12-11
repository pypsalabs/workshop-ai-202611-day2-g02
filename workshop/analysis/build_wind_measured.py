"""
Hourly measured German wind output and capacity factor, 2025 without September.

Source: Energy-Charts (Fraunhofer ISE), public_power and installed_power APIs,
downloaded month by month for 2025 with September left out, so that no
observed outcome of the test week (15 to 21 Sep) is read. Output is
after curtailment.

    python workshop/analysis/build_wind_measured.py <dir with pp_MM.json, inst.json>
"""
import json
import sys
from pathlib import Path

import pandas as pd

raw = Path(sys.argv[1])
ROOT = Path(__file__).resolve().parents[2]
NAMES = {"Wind onshore": "onwind", "Wind offshore": "offwind"}

parts = []
for f in sorted(raw.glob("pp_*.json")):
    d = json.loads(f.read_text())
    idx = pd.to_datetime(d["unix_seconds"], unit="s")
    parts.append(pd.DataFrame({NAMES[p["name"]]: p["data"] for p in d["production_types"]
                               if p["name"] in NAMES}, index=idx))
gen = pd.concat(parts).sort_index()
gen = gen[~gen.index.duplicated()].astype(float).resample("h").mean()  # MW, hourly UTC
gen = gen[(gen.index.year == 2025) & (gen.index.month != 9)]

d = json.loads((raw / "inst.json").read_text())
months = pd.to_datetime(d["time"], format="%m.%Y")
inst = pd.DataFrame({NAMES[p["name"]]: p["data"] for p in d["production_types"] if p["name"] in NAMES},
                    index=months).astype(float) * 1e3  # GW -> MW, capacity at the month's end
inst.index = inst.index + pd.offsets.MonthEnd(0) + pd.Timedelta(hours=23)
inst = inst.reindex(inst.index.union(gen.index)).interpolate("time").reindex(gen.index)

out = pd.concat({"gen_mw": gen, "installed_mw": inst, "cf": gen / inst}, axis=1)
out.columns = [f"{t}_{k}" for k, t in out.columns]
out.index.name = "time_utc"
out = out.dropna()
assert (out.index.month != 9).all()
fn = ROOT / "data/backcast/wind_measured_2025_without_september.csv"
out.round(4).to_csv(fn)
print(fn, len(out))
print(out.describe().round(3).T)

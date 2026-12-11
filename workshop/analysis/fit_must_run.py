"""
Fit the seasonal must-run floors of German thermal plants used in workshop/calibration.py.

Data: measured public net generation per fuel, 2025 without September
(``data/backcast/thermal_measured_2025_without_september.csv``, built by
build_thermal_measured.py). For every fuel group and month, the 5th
percentile of hourly output stands for what ran whatever the price (heat-led
CHP, biogas under the EEG, waste incineration, refinery and industrial
units). In the 429 hours with negative prices the same plants ran at about
these levels. A smooth annual curve, floor(day) = a + b cos(2 pi day/365) +
c sin(2 pi day/365), is fitted through the monthly values, so the floor
depends only on the calendar and is defined for any week of 2025, including
September, which is not in the data. Not fitted to the training weeks.

Lignite is the exception: its monthly minimum follows prices more than heat
(February 2025, cold and expensive, ran above 7 GW), which would push the
winter floor too high. Its floor is a constant 3 GW, close to what lignite
ran on average in the hours with negative prices (printed for reference).

    pixi run python workshop/analysis/fit_must_run.py
Prints the MUST_RUN_FLOOR literal to paste into calibration.py.
"""
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
GROUPS = ["lignite", "coal", "gas", "biomass", "waste", "oil"]
QUANTILE = 0.05
CONSTANT = {"lignite": 3000}  # MW, see docstring

m = pd.read_csv(ROOT / "data/backcast/thermal_measured_2025_without_september.csv",
                index_col="time_utc", parse_dates=True)
assert (m.index.month != 9).all()

month = m.index.month
monthly = m.groupby(month)[GROUPS].quantile(QUANTILE)
doy = m.index.dayofyear.to_series(index=m.index).groupby(month).mean()  # mean day of each month
w = 2 * np.pi * doy.values / 365
X = np.column_stack([np.ones_like(w), np.cos(w), np.sin(w)])

out = {}
neg = m.price < 0
print(f"lignite in the {neg.sum()} hours with negative prices: mean {m.lignite[neg].mean():.0f} MW, "
      f"monthly means {m.lignite[neg].groupby(m.index[neg].month).mean().round(-2).astype(int).tolist()}")
for g in GROUPS:
    if g in CONSTANT:
        out[g] = [CONSTANT[g], 0, 0]
        print(f"{g:8s} a,b,c = {out[g]}  constant")
        continue
    coef, *_ = np.linalg.lstsq(X, monthly[g].values, rcond=None)
    out[g] = [round(float(c)) for c in coef]
    fitted = X @ coef
    print(f"{g:8s} a,b,c = {out[g]}  monthly fit MAE {np.abs(fitted - monthly[g].values).mean():.0f} MW")

days = {"6 Jan": 6, "23 Jun": 174, "15 Sep": 258}
print("\nfloor in MW on")
for label, d in days.items():
    v = {g: round(a + b * np.cos(2 * np.pi * d / 365) + c * np.sin(2 * np.pi * d / 365))
         for g, (a, b, c) in out.items()}
    print(f"  {label:7s}", v, "total", sum(v.values()))

print("\nMUST_RUN_FLOOR = {")
for g, c in out.items():
    print(f'    "{g}": {c},')
print("}")

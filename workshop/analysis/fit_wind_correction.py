"""
Fit the German wind capacity-factor mapping used in workshop/calibration.py.

Model: the composed 2025 network after relocate_offshore(). Target: measured
output (2025 without September), raised by CURTAILMENT_ADDBACK. The two are
matched by quantile over the same hours, never hour by hour, and never
against the observed curtailment or prices of the training weeks.

    pixi run python workshop/analysis/fit_wind_correction.py
Prints the WIND_CF_MAP literal to paste into calibration.py.
"""
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pypsa

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("calibration", ROOT / "workshop/calibration.py")
cal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cal)

n = pypsa.Network(ROOT / "resources/de-backcast-2025/networks/backcast_2025.nc")
cal.relocate_offshore(n)
meas = pd.read_csv(ROOT / "data/backcast/wind_measured_2025_without_september.csv",
                   index_col="time_utc", parse_dates=True)

Q = np.concatenate([np.linspace(0, 0.9, 19), np.linspace(0.92, 1, 5)])
out = {}
for tech in ["onwind", "offwind"]:
    model = cal.aggregate_cf(n, tech).reindex(meas.index)
    measured = meas[f"{tech}_cf"]
    # add back curtailment in proportion to output above the median: it happens in windy hours
    excess = (measured - measured.median()).clip(lower=0)
    addback = cal.CURTAILMENT_ADDBACK[tech] / (1 - cal.CURTAILMENT_ADDBACK[tech]) * measured.sum()
    # no higher than the model's own ceiling (offshore: the flat wake factor 0.8855)
    target = (measured + excess * addback / excess.sum()).clip(upper=model.max())
    # empirical quantile mapping; hours tied at the same model value share the mean target
    mr = model.round(3)
    qm = pd.Series(np.sort(target.values), index=np.sort(mr.values)).groupby(level=0).mean()
    knots = np.unique(np.quantile(mr, Q, method="nearest"))
    x = np.concatenate([[0.0], knots, [1.0]])
    y = np.interp(x, qm.index, qm.values)
    x, y = np.unique(x), np.interp(np.unique(x), x, y)
    out[tech] = {"model": [round(v, 4) for v in x], "target": [round(v, 4) for v in y]}
    assert np.all(np.diff(out[tech]["model"]) > 0)
    mapped = pd.Series(np.interp(model, x, y), index=model.index)
    print(f"{tech}: model mean {model.mean():.3f}, measured {measured.mean():.3f}, "
          f"target {target.mean():.3f}, mapped {mapped.mean():.3f}; "
          f"p90/p99 model {model.quantile(.9):.2f}/{model.quantile(.99):.2f}, "
          f"target {target.quantile(.9):.2f}/{target.quantile(.99):.2f}, "
          f"mapped {mapped.quantile(.9):.2f}/{mapped.quantile(.99):.2f}, "
          f"hourly corr model-measured {model.corr(measured):.3f}, MAE raw {(model-measured).abs().mean():.3f} "
          f"mapped {(mapped-measured).abs().mean():.3f}")
print("WIND_CF_MAP = " + json.dumps(out))

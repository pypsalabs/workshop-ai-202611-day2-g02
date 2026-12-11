"""Daily grid-caused curtailment in Germany: model (by technology) vs observed, training weeks."""
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pypsa

ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents] if (p / "workshop/plotstyle").is_dir())
sys.path.insert(0, str(ROOT / "workshop/plotstyle"))
sys.path.insert(0, str(ROOT))
import studystyle as st
from scripts.backcast.compute_metrics import curtailment

RES = ROOT / "results/de-backcast-2025/backcast/weeks"
CARRIERS = ["onwind", "offwind-ac", "offwind-dc", "offwind-float", "solar", "solar-hsat"]
WEEKS = {"2025-01-06": "6 to 12 January", "2025-06-23": "23 to 29 June"}
TZ = "Europe/Berlin"

st.use()
fig, axes = plt.subplots(1, 2, figsize=(8.4, 3.6), sharey=True)
for ax, (week, label) in zip(axes, WEEKS.items()):
    pred = pd.read_csv(RES / week / "predictions.csv", index_col="time_utc", parse_dates=True)
    grid = pypsa.Network(RES / week / "solved_grid.nc")
    market = pypsa.Network(RES / week / "solved_market.nc")
    # per-technology split of the scored series: grid minus market per group,
    # rescaled each hour so the groups add up to the scored (clipped) total
    parts = {}
    for g in ["Offshore wind", "Onshore wind", "Solar"]:
        cs = [c for c in CARRIERS if st.group(c) == g]
        parts[g] = (curtailment(grid, "DE", cs) - curtailment(market, "DE", cs)).clip(lower=0)
    parts = pd.DataFrame(parts).reindex(pred.index)
    scale = (pred.curtailment_model / parts.sum(axis=1)).fillna(0)
    parts = parts.mul(scale, axis=0)
    day = pred.index.tz_localize("UTC").tz_convert(TZ).date
    model = parts.groupby(day).sum() / 1e3
    obs = pred.curtailment_observed.groupby(day).sum() / 1e3

    x = np.arange(len(model))
    w = 0.38
    bottom = np.zeros(len(x))
    for g in model.columns:
        ax.bar(x - w / 2, model[g], w, bottom=bottom, color=st.GROUPS[g], edgecolor="white", linewidth=0.4)
        bottom += model[g].values
    ax.bar(x + w / 2, obs.values, w, color="#222222")
    for xi, m, o in zip(x, bottom, obs.values):
        ax.text(xi - w / 2, m + 2, f"{m:.0f}", ha="center", va="bottom", fontsize=7, color="#222222")
        ax.text(xi + w / 2, o + 2, f"{o:.0f}", ha="center", va="bottom", fontsize=7, color="#222222")
    ax.set_xticks(x, [pd.Timestamp(d).strftime("%a %-d") for d in model.index])
    mae = (bottom - obs.values).__abs__().mean()
    ax.set_title(f"{label}: model {bottom.sum():.0f}, observed {obs.sum():.0f} GWh, daily MAE {mae:.1f}",
                 loc="left", fontsize=8.5, fontweight="normal")

fig.suptitle("Grid-caused curtailment of wind and solar in Germany, 2025, GWh per day (wind corrected)",
             x=0.01, ha="left", fontweight="bold")
st.legend_squares(axes[0], [(st.GROUPS["Offshore wind"], "Model: offshore wind"),
                            (st.GROUPS["Onshore wind"], "Model: onshore wind"),
                            (st.GROUPS["Solar"], "Model: solar"), ("#222222", "Observed (TSO redispatch)")],
                  loc="upper right")
out = ROOT / "workshop/analysis/curtailment_daily.png"
fig.savefig(out, dpi=300)
print(out)

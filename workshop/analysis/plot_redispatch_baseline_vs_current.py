"""Daily TSO curtailment (redispatch of wind and solar): observed vs. workshop
baseline vs. current model, for both training weeks.

Reads workshop/backcast-baseline/<week>/predictions.csv (start of workshop) and
results/de-backcast-2025/backcast/weeks/<week>/predictions.csv (current state).
"""

import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents] if (p / "workshop/plotstyle").is_dir())
sys.path.insert(0, str(ROOT / "workshop/plotstyle"))
import studystyle as st  # noqa: E402

WEEKS = {"2025-01-06": "6 to 12 January", "2025-06-23": "23 to 29 June"}
OUT = ROOT / "workshop/analysis/figures/redispatch_baseline_vs_current"


def daily(fn):
    df = pd.read_csv(fn)
    day = pd.to_datetime(df.time_local).dt.date
    return df[["curtailment_model", "curtailment_observed"]].groupby(day).sum() / 1e3  # GWh


st.use()
fig, axes = plt.subplots(1, 2, figsize=(8.4, 3.6), sharey=True)
rows = []
for ax, (week, label) in zip(axes, WEEKS.items()):
    base = daily(ROOT / f"workshop/backcast-baseline/{week}/predictions.csv")
    cur = daily(ROOT / f"results/de-backcast-2025/backcast/weeks/{week}/predictions.csv")
    x = np.arange(len(cur))
    w = 0.27
    series = [
        (base.curtailment_model, st.NEUTRAL, "Model, workshop start"),
        (cur.curtailment_model, "#0072B2", "Model, now"),
        (cur.curtailment_observed, "#222222", "Observed (TSO redispatch)"),
    ]
    for i, (s, c, _) in enumerate(series):
        ax.bar(x + (i - 1) * w, s.values, w, color=c, linewidth=0)
    ax.set_xticks(x, [pd.Timestamp(d).strftime("%a %d") for d in cur.index])
    mae_b = (base.curtailment_model - base.curtailment_observed).abs().mean()
    mae_c = (cur.curtailment_model - cur.curtailment_observed).abs().mean()
    ax.set_title(f"{label}", loc="left", fontsize=10)
    ax.text(1.0, 0.98, f"Week total: start {base.curtailment_model.sum():.0f}, now "
            f"{cur.curtailment_model.sum():.0f}, observed {cur.curtailment_observed.sum():.0f} GWh\n"
            f"Daily MAE: start {mae_b:.1f}, now {mae_c:.1f} GWh/day",
            transform=ax.transAxes, va="top", ha="right", fontsize=7.5, color="#444444",
            )
    rows.append(pd.DataFrame({"week": week, "baseline": base.curtailment_model,
                              "current": cur.curtailment_model,
                              "observed": cur.curtailment_observed}))
st.legend_squares(axes[0], [(c, l) for _, c, l in series])
fig.suptitle("Wind and solar curtailment ordered by TSOs in Germany, 2025, GWh per day",
             x=0.01, ha="left", fontweight="bold")
fig.savefig(OUT.with_suffix(".png"), dpi=300)
fig.savefig(OUT.with_suffix(".pdf"))
pd.concat(rows).round(2).to_csv(OUT.with_suffix(".csv"), index_label="day")
print(pd.concat(rows).round(1))

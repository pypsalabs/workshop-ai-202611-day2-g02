"""
Daily availability of German conventional plants from EEX Transparency, via Energy-Charts.

Source: Energy-Charts (Fraunhofer ISE), chart "Available capacity", source
"EEX (24 h)": per day and fuel the available and the non-usable capacity of
all German plants that report to the EEX Transparency Platform (REMIT
disclosure of unavailability, mostly units >= 100 MW). No token needed.

    https://www.energy-charts.info/charts/power_available/chart.htm?l=en&c=DE

Availability of a fuel on a day = available / (available + non-usable) of the
EEX-registered units of that fuel. Plants held in grid or capacity reserve
do not report there; they are not in this share.

Caution on what the market knew: these are the outage messages in their
final version. Planned outages (most of the non-usable capacity) were
announced well before the auction; forced outages that started during a day
were not known at that day's auction. The difference is small at daily
resolution, but it is not strictly ex ante.

Output: data/backcast/thermal_availability_eex_2025.csv, one row per local
day (Europe/Berlin), one column per model carrier.

    python workshop/analysis/build_thermal_availability_eex.py
"""

import json
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data/backcast/thermal_availability_eex_2025.csv"
URL = "https://www.energy-charts.info/charts/power_available/data/de/eex_year_2025.json"

# Energy-Charts series prefix -> model carriers it stands for. Biomass is left
# out (90 MW registered of 9 GW), so is "other non-renewable" (no clear model
# carrier).
FUELS = {
    "braunkohle": ["lignite"],
    "steinkohle": ["coal"],
    "erdgas": ["CCGT", "OCGT"],
    "mineraloel": ["oil"],
}


def main():
    req = urllib.request.Request(URL, headers={"User-Agent": "pypsa-eur-backcast"})
    with urllib.request.urlopen(req, timeout=60) as r:
        series = json.load(r)
    days = pd.to_datetime(series[0]["xAxisValues"], unit="ms", utc=True).tz_convert("Europe/Berlin")
    data = {s["id"]: s["data"] for s in series}
    out = {}
    for fuel, carriers in FUELS.items():
        avail = pd.Series(data[f"{fuel}_available"], index=days, dtype=float)
        nonusable = pd.Series(data[f"{fuel}_nonusable"], index=days, dtype=float)
        share = (avail / (avail + nonusable)).clip(0, 1)
        print(f"{fuel}: registered {(avail + nonusable).mean():.0f} MW, "
              f"availability mean {share.mean():.3f}, min {share.min():.3f}, max {share.max():.3f}")
        for c in carriers:
            out[c] = share
    res = pd.DataFrame(out)
    res.index = res.index.tz_localize(None).normalize()
    res.index.name = "day_local"
    res.round(4).to_csv(OUT)
    print("wrote", OUT)


if __name__ == "__main__":
    main()

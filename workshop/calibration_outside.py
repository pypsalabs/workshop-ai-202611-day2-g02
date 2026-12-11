# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Shared calibration plus the markets outside the model (NO, SE, GB, IT, ES).

The model ends at Germany and its nine land neighbours. In reality Norway,
Sweden, Great Britain, Italy and Spain take or deliver several GW through
interconnectors of the model's countries. Each of them is added here as one
bus with a stepwise, price-responsive net-export curve and linked to the model
buses nearest to the real landing points.

Interconnectors: ``data/backcast/outside_links.csv`` (published capacities or
typical NTCs, per direction). Each is two one-way links so that a small
wheeling charge (``LINK_COST``) can apply in both directions.

Net-export curve of a zone: three "absorb" tranches (negative generators,
the zone buys from the model when the price is below their bid) and three
"supply" tranches (the zone sells into the model above their offer), each a
third of the zone's interconnector capacity. Prices are built from the
model's own fuel and CO2 cost (median fuel + CO2 cost per MWh thermal of
all CCGTs in the network, so they follow whatever fuel prices the model uses):

- thermal zones (GB, IT, ES): short-run cost of the gas plant that imports
  displace or exports start: absorb at efficiency 0.60/0.56/0.52, supply at
  0.48/0.44/0.40;
- hydro zones (NO, SE): water value w = factor x SRMC of a CCGT at 0.58,
  absorb at w x 0.9/0.7/0.5, supply at w x 1.1/1.3/1.5. Factors in
  ``data/backcast/outside_zones.csv``: mean 2024 day-ahead price of NO2 / SE4
  divided by the 2024 cost of that CCGT (2024 TTF and EUA), 2024 data only.

No observed price of any external zone is used. The curves depend only on the
fuel and CO2 prices of the model, so the method is the same for every week.
"""

import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pypsa

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data/backcast"

_spec = importlib.util.spec_from_file_location("calibration_shared", HERE / "calibration.py")
_shared = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_shared)

# Zones added (rows of data/backcast/outside_zones.csv). GB, IT and ES are in
# the data but off: without their own wind and solar they absorb in almost every
# hour (see workshop/notes/outside.md).
ZONES = ["NO", "SE"]

# --- free parameters (all documented in workshop/notes/outside.md) -----------
THERMAL_ABSORB_EFF = [0.60, 0.56, 0.52]  # gas plants displaced by imports
THERMAL_SUPPLY_EFF = [0.48, 0.44, 0.40]  # gas plants started for exports
HYDRO_REF_EFF = 0.58                     # CCGT that sets the value of stored water
HYDRO_ABSORB = [0.9, 0.7, 0.5]           # x water value: water held back
HYDRO_SUPPLY = [1.1, 1.3, 1.5]           # x water value: water released
VOM = 4.0                                # EUR/MWh_el, variable O&M of gas plants
LINK_COST = 0.5                          # EUR/MWh per direction, breaks ties and wheeling loops


def fuel_cost_th(n: pypsa.Network) -> float:
    """Fuel plus CO2 cost per MWh thermal of gas in the model (median over CCGTs)."""
    g = n.generators[(n.generators.carrier == "CCGT") & (n.generators.efficiency > 0)]
    return float(((g.marginal_cost - VOM) * g.efficiency).median())


def nearest_bus(n: pypsa.Network, country: str, lon: float, lat: float) -> str:
    b = n.buses[(n.buses.country == country) & (n.buses.carrier == "AC")]
    d = ((b.x - lon) * np.cos(np.radians(lat))) ** 2 + (b.y - lat) ** 2
    return d.idxmin()


def zone_prices(zone: pd.Series, th: float) -> tuple[list[float], list[float]]:
    """Bids of the absorb tranches and offers of the supply tranches, EUR/MWh."""
    if zone.type == "thermal":
        return [th / e + VOM for e in THERMAL_ABSORB_EFF], [th / e + VOM for e in THERMAL_SUPPLY_EFF]
    w = zone.water_value_factor * (th / HYDRO_REF_EFF + VOM)
    return [w * f for f in HYDRO_ABSORB], [w * f for f in HYDRO_SUPPLY]


def add_outside(n: pypsa.Network) -> None:
    zones = pd.read_csv(DATA / "outside_zones.csv", index_col="zone").loc[ZONES]
    links = pd.read_csv(DATA / "outside_links.csv")
    th = fuel_cost_th(n)
    for c in ("outside supply", "outside demand", "outside link"):
        if c not in n.carriers.index:
            n.add("Carrier", c)

    for z, zone in zones.iterrows():
        bus = f"{z} outside"
        n.add("Bus", bus, x=zone.x, y=zone.y, country=z, carrier="AC")
        zl = links[links.zone == z]
        cap = max(zl.to_model_mw.sum(), zl.from_model_mw.sum())
        absorb, supply = zone_prices(zone, th)
        for i, price in enumerate(absorb):
            n.add("Generator", f"{bus} demand{i}", bus=bus, carrier="outside demand",
                  p_nom=cap / len(absorb), p_min_pu=-1.0, p_max_pu=0.0, marginal_cost=price)
        for i, price in enumerate(supply):
            n.add("Generator", f"{bus} supply{i}", bus=bus, carrier="outside supply",
                  p_nom=cap / len(supply), marginal_cost=price)

        for _, link in zl.iterrows():
            model_bus = nearest_bus(n, link.model_country, link.lon, link.lat)
            n.add("Link", f"{link['name']} to {z}", bus0=model_bus, bus1=bus, carrier="outside link",
                  p_nom=link.from_model_mw, marginal_cost=LINK_COST)
            n.add("Link", f"{link['name']} from {z}", bus0=bus, bus1=model_bus, carrier="outside link",
                  p_nom=link.to_model_mw, marginal_cost=LINK_COST)


def calibrate(n: pypsa.Network, variant: str, config: dict) -> None:
    _shared.calibrate(n, variant, config)
    add_outside(n)

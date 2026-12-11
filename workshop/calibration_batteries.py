# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Shared calibration plus German battery storage.

Runs ``calibrate()`` of ``workshop/calibration.py`` unchanged, then adds the
German batteries in operation at the start of the week's month, per node,
from ``data/backcast/batteries_de_2025.csv`` (Marktstammdatenregister, built
by ``workshop/analysis/build_batteries.py``). Nothing is fitted to observed
series; the parameters below are round assumptions.

Grid-scale (>= 1 MW): one StorageUnit per node with the registered power and
energy, traded by the optimiser like pumped hydro, in both variants. In
reality they follow the market and are not used by TSOs for redispatch, so in
the ``grid`` run they may relieve congestion somewhat more than they did.

Behind the meter (< 1 MW, mostly home batteries next to rooftop PV): they do
not react to prices but run for self-consumption. Each is given a PV system
of ``PV_KWP_PER_KWH`` per kWh of battery with the node's solar profile and a
flat household load of ``OWN_LOAD_KW_PER_KWH``; the battery charges from the
PV surplus until full and discharges when the household load exceeds PV. In
summer this fills the batteries before noon, as observed in practice, so they
take up less of the midday peak than a price-optimised battery would. The
resulting net charging is added to the node's demand as a fixed load
(``home battery``), identical in both variants.

``backcast: home_battery_mode: optimised`` instead dispatches the home
batteries on price like the grid-scale ones; an upper bound for diagnostics
(config/agents/batteries_optimised.yaml), not a description of 2025.
"""

import importlib.util
import logging
from pathlib import Path

import numpy as np
import pandas as pd
import pypsa

logger = logging.getLogger(__name__)

HERE = Path(__file__).resolve().parent
BATTERIES = HERE.parent / "data/backcast/batteries_de_2025.csv"

EFFICIENCY = 0.95  # each way, round trip ~0.90
PV_KWP_PER_KWH = 1.0  # PV system per kWh of home battery (typical: 10 kWp with 10 kWh)
OWN_LOAD_KW_PER_KWH = 0.05  # household mean load per kWh (4000 kWh/a with a 9 kWh battery)
SOC_START = 0.3  # share of energy at the first snapshot (lead-in days absorb it)


def _load_shared_calibrate():
    spec = importlib.util.spec_from_file_location("calibration_shared", HERE / "calibration.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.calibrate


def battery_table(n: pypsa.Network) -> pd.DataFrame:
    bat = pd.read_csv(BATTERIES)
    month = n.snapshots[len(n.snapshots) // 2].strftime("%Y-%m")
    bat = bat[(bat.month == month) & bat.bus.isin(n.buses.index)]
    logger.info("Batteries %s: %s", month,
                (bat.groupby("kind")[["p_mw", "e_mwh"]].sum() / 1e3).round(2).to_dict("index"))
    return bat


def solar_cf_by_bus(n: pypsa.Network, buses: pd.Index) -> pd.DataFrame:
    """Availability of fixed-tilt solar at each bus (national mean where a bus has none)."""
    g = n.generators
    sel = g.index[(g.carrier == "solar") & (g.bus.map(n.buses.country) == "DE")]
    p = n.get_switchable_as_dense("Generator", "p_max_pu")[sel] * g.p_nom[sel]
    cf = p.T.groupby(g.bus[sel]).sum().T / g.p_nom[sel].groupby(g.bus[sel]).sum()
    national = p.sum(axis=1) / g.p_nom[sel].sum()
    return pd.DataFrame({b: cf[b] if b in cf else national for b in buses}, index=n.snapshots)


def home_battery_load(n: pypsa.Network, home: pd.DataFrame) -> pd.DataFrame:
    """Net charging (MW, + charging, - discharging) of behind-the-meter batteries per bus."""
    buses = pd.Index(home.bus)
    p, e = home.p_mw.values, home.e_mwh.values
    pv = solar_cf_by_bus(n, buses).values * PV_KWP_PER_KWH * e
    surplus = pv - OWN_LOAD_KW_PER_KWH * e
    soc = SOC_START * e
    net = np.zeros_like(surplus)
    for t in range(len(n.snapshots)):  # hourly steps
        s = surplus[t]
        charge = np.minimum.reduce([p, np.clip(s, 0, None), (e - soc) / EFFICIENCY])
        discharge = np.minimum.reduce([p, np.clip(-s, 0, None), soc * EFFICIENCY])
        soc = soc + charge * EFFICIENCY - discharge / EFFICIENCY
        net[t] = charge - discharge
    return pd.DataFrame(net, index=n.snapshots, columns=buses)


def add_batteries(n: pypsa.Network, mode: str = "self-consumption") -> None:
    bat = battery_table(n)
    for carrier in ("battery", "home battery"):
        if carrier not in n.carriers.index:
            n.add("Carrier", carrier)

    grid = bat[(bat.kind == "grid") & (bat.p_mw > 0)]
    n.add("StorageUnit", grid.bus + " battery", bus=grid.bus.values, carrier="battery",
          p_nom=grid.p_mw.values, max_hours=(grid.e_mwh / grid.p_mw).values,
          efficiency_store=EFFICIENCY, efficiency_dispatch=EFFICIENCY,
          cyclic_state_of_charge=True, marginal_cost=0.0)

    home = bat[(bat.kind == "home") & (bat.p_mw > 0)]
    if mode == "optimised":  # upper bound for diagnostics: home batteries dispatched on price too
        n.add("StorageUnit", home.bus + " home battery", bus=home.bus.values, carrier="home battery",
              p_nom=home.p_mw.values, max_hours=(home.e_mwh / home.p_mw).values,
              efficiency_store=EFFICIENCY, efficiency_dispatch=EFFICIENCY,
              cyclic_state_of_charge=True, marginal_cost=0.0)
        return
    net = home_battery_load(n, home)
    n.add("Load", net.columns + " home battery", bus=net.columns, carrier="home battery",
          p_set=net.set_axis(net.columns + " home battery", axis=1))
    logger.info("Home batteries: net charging %.1f to %.1f GW, charged %.0f GWh over the solve",
                net.sum(axis=1).min() / 1e3, net.sum(axis=1).max() / 1e3, net.clip(lower=0).sum().sum() / 1e3)


_shared_calibrate = _load_shared_calibrate()


def calibrate(n: pypsa.Network, variant: str, config: dict) -> None:
    _shared_calibrate(n, variant, config)
    add_batteries(n, config.get("backcast", {}).get("home_battery_mode", "self-consumption"))

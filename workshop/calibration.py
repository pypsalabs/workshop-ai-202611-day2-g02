# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Your calibration of the 2025 backcast.

``calibrate`` is called by ``scripts/backcast/solve_week.py`` for every week
and for both variants, after the week has been cut out of the 2025 network and
before it is solved. Change the network ``n`` in place.

Your predictions for the test week (15 to 21 September 2025) are made with
this function too, so write changes that hold for any week of 2025. Changes
tuned to the observed prices or curtailment of the two training weeks fit
those weeks and not the test week.

Changes that need the full workflow (for example another number of nodes) go
into a config file instead; see workshop/BACKCAST.md.

Wind correction (German wind only)
----------------------------------
1. Offshore placement. PyPSA-Eur spreads the German offshore total by
   near-shore potential and puts ~78 % of it at Baltic nodes. In 2025 about
   1.55 GW were in the Baltic (Wikinger, Arkona, Baltic Eagle -> Lubmin;
   Baltic 1+2 -> Bentwisch) and the rest in the North Sea, landing at Buettel
   (HelWin, SylWin) and in western Lower Saxony (DolWin, BorWin, Riffgat ->
   Doerpen West / Diele / Emden). ``OFFSHORE_LANDING`` moves the capacity
   there; each landing node takes the weather profile of its sea area.
2. Capacity factor. Quantile mapping of the model's hourly German capacity
   factor onto measured output (Energy-Charts, 2025 without September,
   ``data/backcast/wind_measured_2025_without_september.csv``), fitted over
   the whole year by ``workshop/analysis/fit_wind_correction.py``, which
   writes ``WIND_CF_MAP`` below. Measured output is after curtailment, so the
   measured curve is raised by an annual curtailment rate
   (``CURTAILMENT_ADDBACK``) before the fit: only wakes, outages and cable
   losses should leave the profile, curtailment is for the grid run to make.
   Every German generator of a technology is scaled by the same hourly ratio,
   so the spatial pattern and the timing of the weather stay as modelled.
"""

import logging
from pathlib import Path

import numpy as np
import pandas as pd
import pypsa

logger = logging.getLogger(__name__)

# --- 1. offshore placement --------------------------------------------------

# landing node -> (share of the German offshore total, node whose weather profile it takes)
OFFSHORE_LANDING = {
    "DE0 56AC": (0.605, "DE0 36AC"),  # Doerpen West, Diele, Emden: DolWin1-3, BorWin1-3, Riffgat, alpha ventus
    "DE0 44AC": (0.220, "DE0 44AC"),  # Buettel: HelWin1-2, SylWin1
    "DE0 36AC": (0.012, "DE0 36AC"),  # Inhausen: Nordergruende
    "DE0 37AC": (0.128, "DE0 37AC"),  # Lubmin: Wikinger, Arkona, Baltic Eagle
    "DE0 62AC": (0.035, "DE0 62AC"),  # Bentwisch: Baltic 1, Baltic 2
}

# --- 2. capacity-factor mapping ---------------------------------------------

# Share of available German wind energy curtailed in a year (all grid levels).
# Approximate values from the Bundesnetzagentur's reports on grid security
# for 2023 and 2024; known before 2025.
CURTAILMENT_ADDBACK = {"onwind": 0.04, "offwind": 0.12}

# Written by workshop/analysis/fit_wind_correction.py: model CF (after step 1) -> target CF
WIND_CF_MAP = {
    "onwind": {
        "model": [0.0, 0.017, 0.029, 0.041, 0.055, 0.066, 0.077, 0.088, 0.1, 0.113, 0.128, 0.144, 0.165, 0.186, 0.21, 0.24, 0.277, 0.327, 0.409, 0.461, 0.526, 0.62, 0.736, 0.94, 1.0],
        "target": [0.0052, 0.0245, 0.0367, 0.0491, 0.0625, 0.0745, 0.0871, 0.1025, 0.1171, 0.1325, 0.149, 0.1663, 0.1853, 0.2108, 0.2373, 0.269, 0.3034, 0.3467, 0.4105, 0.441, 0.4791, 0.5261, 0.591, 0.7534, 0.7534],
    },
    "offwind": {
        "model": [0.0, 0.047, 0.088, 0.133, 0.175, 0.222, 0.274, 0.33, 0.389, 0.453, 0.522, 0.592, 0.663, 0.723, 0.771, 0.815, 0.847, 0.87, 0.881, 0.883, 0.885, 1.0],
        "target": [0.0004, 0.0241, 0.049, 0.0743, 0.0968, 0.1202, 0.1452, 0.1732, 0.2047, 0.2387, 0.2778, 0.3416, 0.4035, 0.4685, 0.5352, 0.5988, 0.658, 0.7172, 0.775, 0.7969, 0.8672, 0.8672],
    },
}

CARRIERS = {"onwind": ["onwind"], "offwind": ["offwind-ac", "offwind-dc", "offwind-float"]}


def german(n: pypsa.Network, tech: str) -> pd.Index:
    g = n.generators
    return g.index[g.carrier.isin(CARRIERS[tech]) & (g.bus.map(n.buses.country) == "DE")]


def relocate_offshore(n: pypsa.Network) -> None:
    """Replace German offshore wind by one generator per real landing node."""
    off = german(n, "offwind")
    total = n.generators.p_nom[off].sum()
    p_max_pu = n.get_switchable_as_dense("Generator", "p_max_pu")[off]
    template = n.generators.loc[n.generators.p_nom[off].idxmax()]
    defaults = n.components.generators.defaults
    static_inputs = defaults.index[defaults.status.str.startswith("Input") & defaults.static]
    keep = [a for a in static_inputs if a in template.index
            and a not in ("name", "bus", "p_nom", "p_nom_min", "p_nom_max", "p_max_pu")]
    for bus, (share, profile_bus) in OFFSHORE_LANDING.items():
        src = off[n.generators.bus[off] == profile_bus]
        w = n.generators.p_nom[src]
        if w.sum() == 0:
            w = pd.Series(1.0, index=src)
        profile = (p_max_pu[src] * w).sum(axis=1) / w.sum()
        p_nom = share * total
        n.add("Generator", f"{bus} offwind-landing", bus=bus, p_nom=p_nom, p_nom_min=p_nom,
              p_nom_max=p_nom, p_max_pu=profile, **template[keep].to_dict())
    n.remove("Generator", off)


def aggregate_cf(n: pypsa.Network, tech: str) -> pd.Series:
    gens = german(n, tech)
    p_nom = n.generators.p_nom[gens]
    p_max_pu = n.get_switchable_as_dense("Generator", "p_max_pu")[gens]
    return (p_max_pu * p_nom).sum(axis=1) / p_nom.sum()


def map_capacity_factor(n: pypsa.Network, tech: str) -> None:
    x, y = np.asarray(WIND_CF_MAP[tech]["model"]), np.asarray(WIND_CF_MAP[tech]["target"])
    gens = german(n, tech)
    cf = aggregate_cf(n, tech)
    target = pd.Series(np.interp(cf.values, x, y), index=cf.index)
    ratio = (target / cf).where(cf > 1e-3, 1.0)
    p_max_pu = n.get_switchable_as_dense("Generator", "p_max_pu")[gens]
    n.generators_t.p_max_pu[gens] = p_max_pu.mul(ratio, axis=0).clip(0, 1)


def correct_wind(n: pypsa.Network) -> None:
    relocate_offshore(n)
    for tech in WIND_CF_MAP:
        map_capacity_factor(n, tech)


# --- 3. thermal availability -------------------------------------------------

# Daily availability per carrier of German conventional plants: available /
# (available + non-usable) capacity of the units that report outages to EEX
# Transparency (REMIT), as published by Energy-Charts. Built by
# workshop/analysis/build_thermal_availability_eex.py. Planned outages in it
# were announced ahead of the auction; forced outages are in their final
# version, so this is close to, not strictly, what the market knew.
# (workshop/analysis/build_thermal_availability.py builds an hourly, strictly
# ex-ante table from ENTSO-E instead, but needs an ENTSO-E API token.)
THERMAL_AVAILABILITY = Path(__file__).resolve().parents[1] / "data/backcast/thermal_availability_eex_2025.csv"


def apply_thermal_availability(n: pypsa.Network) -> None:
    """Scale p_max_pu of German thermal generators by the share of capacity not in outage."""
    daily = pd.read_csv(THERMAL_AVAILABILITY, index_col=0, parse_dates=True)
    local_day = n.snapshots.tz_localize("UTC").tz_convert("Europe/Berlin").normalize().tz_localize(None)
    avail = daily.reindex(local_day).set_axis(n.snapshots)
    if avail.isna().any().any():
        logger.warning("No availability for some days of this week; those stay at 1.")
    avail = avail.fillna(1.0)
    g = n.generators
    de = g.bus.map(n.buses.country) == "DE"
    for carrier in avail.columns:
        gens = g.index[de & (g.carrier == carrier)]
        if gens.empty:
            continue
        p_max_pu = n.get_switchable_as_dense("Generator", "p_max_pu")[gens]
        n.generators_t.p_max_pu[gens] = p_max_pu.mul(avail[carrier], axis=0).clip(0, 1)
        logger.info("Availability %s: %.2f to %.2f", carrier, avail[carrier].min(), avail[carrier].max())


# --- 4. bids of wind and solar -------------------------------------------------

# Wind and solar do not all bid zero: what a plant bids follows from its
# support scheme (fixed tariff: price-insensitive; market premium: -premium
# unless section 51 EEG withdraws it at negative prices; out of support: 0).
# Each wind and solar generator is split into tranches with the same
# availability and carrier and their own marginal cost.
#
# Germany: capacity shares per bid level from the Marktstammdatenregister
# (units in operation on 1 July 2025), built by
# workshop/analysis/build_res_bid_tranches.py, which also documents the rules.
RES_BID_TRANCHES = Path(__file__).resolve().parents[1] / "data/backcast/res_bid_tranches_de_2025.csv"

# Neighbours: MaStR covers Germany only. Rough share of solar capacity in
# small-scale systems (households, net metering, fixed tariffs, micro
# prosumers) that does not react to the price, 2024/25. These are estimates
# from national statistics and not a fit; check them before relying on them.
# The rest of their wind and solar keeps bidding ~0: most of their support
# schemes (SDE++, French CfD, Danish premium, Austrian EAG, Polish CfD)
# pay nothing at negative prices.
NEIGHBOUR_INSENSITIVE_SOLAR = {
    "AT": 0.5, "BE": 0.6, "CH": 0.7, "CZ": 0.45, "DK": 0.25,
    "FR": 0.3, "LU": 0.5, "NL": 0.45, "PL": 0.6,
}
INSENSITIVE_BID = -500.0  # harmonised minimum clearing price of the day-ahead market

RES_CARRIERS = {
    "solar": ["solar", "solar-hsat"],
    "onwind": ["onwind"],
    "offwind": ["offwind-ac", "offwind-dc", "offwind-float"],
}


def split_by_tranches(n: pypsa.Network, gens: pd.Index, tranches: list[tuple[float, float]]) -> None:
    """Replace each generator by one copy per (share, bid) tranche."""
    if gens.empty:
        return
    g = n.generators.loc[gens]
    p_max_pu = n.get_switchable_as_dense("Generator", "p_max_pu")[gens]
    defaults = n.components.generators.defaults
    static_inputs = defaults.index[defaults.status.str.startswith("Input") & defaults.static]
    keep = [a for a in static_inputs if a in g.columns and a not in
            ("name", "p_nom", "p_nom_min", "p_nom_max", "p_max_pu", "marginal_cost")]
    for i, (share, bid) in enumerate(tranches):
        names = gens + f" bid{i}"
        p_nom = (g.p_nom * share).values
        marginal_cost = g.marginal_cost.values if bid >= 0 else bid
        n.add("Generator", names, p_nom=p_nom, p_nom_min=p_nom, p_nom_max=p_nom,
              marginal_cost=marginal_cost, p_max_pu=p_max_pu.set_axis(names, axis=1),
              **{a: g[a].values for a in keep})
    n.remove("Generator", gens)


def apply_res_bids(n: pypsa.Network) -> None:
    g = n.generators
    country = g.bus.map(n.buses.country)
    tranches = pd.read_csv(RES_BID_TRANCHES)
    for tech, carriers in RES_CARRIERS.items():
        t = tranches[tranches.technology == tech]
        split_by_tranches(n, g.index[g.carrier.isin(carriers) & (country == "DE")],
                          list(zip(t.share / t.share.sum(), t.bid_eur_mwh)))
    g = n.generators
    country = g.bus.map(n.buses.country)
    for c, share in NEIGHBOUR_INSENSITIVE_SOLAR.items():
        split_by_tranches(n, g.index[g.carrier.isin(RES_CARRIERS["solar"]) & (country == c)],
                          [(share, INSENSITIVE_BID), (1 - share, 0.0)])


# --- 5. must-run floors ----------------------------------------------------------

# German thermal output that runs whatever the price: heat-led CHP (hard coal,
# gas, part of lignite), biogas under the EEG, waste incineration, refinery and
# industrial units. Floor in MW = a + b cos(2 pi d/365) + c sin(2 pi d/365),
# d = day of year, fitted to the monthly 5th percentile of measured public net
# generation in 2025 without September by workshop/analysis/fit_must_run.py.
# Defined by the calendar alone, so it holds for any week of 2025.
# Lignite is a constant 3 GW instead (about its mean output in the hours with
# negative prices): its monthly minimum follows prices more than heat.
MUST_RUN_FLOOR = {
    "lignite": [3000, 0, 0],
    "coal": [1415, 881, 306],
    "gas": [2417, 1869, 183],
    "biomass": [3626, 397, 116],
    "waste": [803, -28, -151],
    "oil": [198, -35, 40],
}
# floor group -> model carriers that carry it (gas CHP is modelled as CCGT, not OCGT)
MUST_RUN_CARRIERS = {
    "lignite": ["lignite"],
    "coal": ["coal"],
    "gas": ["CCGT"],
    "biomass": ["biomass"],
    "waste": ["waste"],
    "oil": ["oil"],
}


def must_run_floor_mw(snapshots: pd.DatetimeIndex) -> pd.DataFrame:
    w = 2 * np.pi * snapshots.dayofyear.values / 365
    return pd.DataFrame({g: a + b * np.cos(w) + c * np.sin(w) for g, (a, b, c) in MUST_RUN_FLOOR.items()},
                        index=snapshots).clip(lower=0)


def apply_must_run(n: pypsa.Network) -> None:
    """Set p_min_pu of German thermal generators so that each group produces at least its floor."""
    floor = must_run_floor_mw(n.snapshots)
    g = n.generators
    de = g.bus.map(n.buses.country) == "DE"
    p_max_pu = n.get_switchable_as_dense("Generator", "p_max_pu")
    for group, carriers in MUST_RUN_CARRIERS.items():
        gens = g.index[de & g.carrier.isin(carriers)]
        cap = g.p_nom[gens].sum()
        if cap == 0:
            continue
        share = (floor[group] / cap).clip(upper=1)
        # every unit of the group runs at the same share, never above what is available
        p_min_pu = pd.DataFrame({gen: share for gen in gens}, index=n.snapshots)
        n.generators_t.p_min_pu[gens] = p_min_pu.clip(upper=p_max_pu[gens])
        logger.info("Must-run %s: %.0f to %.0f MW of %.0f MW", group, floor[group].min(), floor[group].max(), cap)


def calibrate(n: pypsa.Network, variant: str, config: dict) -> None:
    """
    Adjust the network before it is solved.

    Parameters
    ----------
    n : pypsa.Network
        One week of 2025 plus lead-in days, hourly, fleet and grid fixed.
    variant : str
        "grid" (all line limits) or "market" (Germany and Luxembourg will be
        merged into one price zone right after this function returns).
    config : dict
        The full workflow configuration.
    """
    correct_wind(n)
    apply_thermal_availability(n)
    apply_must_run(n)
    apply_res_bids(n)

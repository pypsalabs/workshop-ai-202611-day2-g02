# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Shared calibration plus a linearised unit commitment of thermal plants.

Runs ``calibrate()`` of ``workshop/calibration.py`` unchanged, then makes
lignite, hard coal, CCGT and OCGT committable (all countries of the model):
minimum stable load, minimum up and down times, ramp limits and start-up
costs from ``data/unit_commitment.csv``, the PyPSA-Eur unit-commitment table
(DIW Discussion Paper 1540, Schill, Pahle and Gerbaulet 2016; IRENA 2019,
Flexibility in conventional power plants; Agora Energiewende 2017,
Flexibility in thermal power plants). Nothing is fitted to observed series.

Needs ``backcast: linearized_unit_commitment: true`` (read by
``scripts/backcast/solve_week.py``), so the commitment status of each
generator is continuous in [0, 1], following Hua et al. (2017).

Aggregated blocks
-----------------
Each generator is all plants of one carrier at one node. With a continuous
status, ``status`` is the share of the block that is online, and

    p_min_pu * p_nom * status <= p <= p_max_pu * p_nom * status.

A start-up of the whole block costs start-up cost per MW times ``p_nom``;
starting a share of it costs that share. Start-up and shut-down cost are each
set to half the literature start-up cost, so one full cycle costs the
literature value and PyPSA can add the tightening constraints of Hua et al.,
which it only does when both are equal.

Outages: ``apply_thermal_availability`` scales ``p_max_pu`` by the share of
capacity not in outage. Units in outage cannot be online, so the minimum load
is scaled by the same share: p_min_pu(t) = p_min_pu_tech * p_max_pu(t), and
status = 1 means every available unit is online.

Must-run: the shared calibration puts the German must-run floor into
``p_min_pu``. For a committable generator ``p_min_pu`` becomes the minimum
stable load of the units that are online, so the floor is moved to
``n._startup_must_run`` and added as p >= floor_pu * p_nom by
``workshop/extra_functionality_startup.py``. Carriers that stay
non-committable (biomass, waste, oil) keep the floor in ``p_min_pu``.
"""

import importlib.util
import logging
from pathlib import Path

import pandas as pd
import pypsa

logger = logging.getLogger(__name__)

HERE = Path(__file__).resolve().parent
UNIT_COMMITMENT = HERE.parent / "data/unit_commitment.csv"

# carriers made committable; nuclear (also in the table) is left out, see notes
COMMITTABLE_CARRIERS = ["lignite", "coal", "CCGT", "OCGT"]
COUNTRIES = None  # None: all countries of the model
MIN_P_NOM = 100.0  # MW; smaller node-carrier blocks (CHP, industry, below one unit) stay non-committable
USE_RAMP_LIMITS = True  # hourly ramp limits of the table
USE_MIN_UP_DOWN = True  # minimum up and down times of the table
TIGHTEN = True  # split start-up cost half/half on start-up and shut-down (Hua et al. tightening)


def _load_shared_calibrate():
    path = HERE / "calibration.py"
    spec = importlib.util.spec_from_file_location("calibration_shared", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.calibrate


def apply_unit_commitment(n: pypsa.Network, carriers: list[str]) -> None:
    uc = pd.read_csv(UNIT_COMMITMENT, index_col=0)
    g = n.generators
    p_max_pu = n.get_switchable_as_dense("Generator", "p_max_pu")
    p_min_pu = n.get_switchable_as_dense("Generator", "p_min_pu")
    must_run = {}
    for carrier in carriers:
        sel = (g.carrier == carrier) & (g.p_nom > max(MIN_P_NOM, 0))
        if COUNTRIES is not None:
            sel &= g.bus.map(n.buses.country).isin(COUNTRIES)
        gens = g.index[sel]
        if gens.empty:
            continue
        par = uc[carrier]
        # keep the must-run floor of the shared calibration as a separate constraint
        floor = p_min_pu[gens]
        floor = floor.loc[:, (floor > 0).any()]
        if not floor.empty:
            must_run[carrier] = floor
        n.generators.loc[gens, "committable"] = True
        for attr in ("ramp_limit_start_up", "ramp_limit_shut_down"):
            n.generators.loc[gens, attr] = par[attr]
        if USE_RAMP_LIMITS:
            for attr in ("ramp_limit_up", "ramp_limit_down"):
                n.generators.loc[gens, attr] = par[attr]
        min_up = int(par.min_up_time) if USE_MIN_UP_DOWN else 0
        n.generators.loc[gens, "min_up_time"] = min_up
        n.generators.loc[gens, "min_down_time"] = int(par.min_down_time) if USE_MIN_UP_DOWN else 0
        # online at the start long enough that no initial must-stay-up is forced
        n.generators.loc[gens, "up_time_before"] = max(min_up, 1)
        n.generators.loc[gens, "down_time_before"] = 0
        cost = par.start_up_cost * g.p_nom[gens]
        n.generators.loc[gens, "start_up_cost"] = 0.5 * cost if TIGHTEN else cost
        n.generators.loc[gens, "shut_down_cost"] = 0.5 * cost if TIGHTEN else 0.0
        n.generators_t.p_min_pu[gens] = p_max_pu[gens] * par.p_min_pu
        logger.info("Committable %s: %d generators, %.0f MW, p_min_pu %.2f, start-up %.0f EUR/MW",
                    carrier, len(gens), g.p_nom[gens].sum(), par.p_min_pu, par.start_up_cost)
    n._startup_must_run = pd.concat(must_run.values(), axis=1) if must_run else pd.DataFrame()


def calibrate(n: pypsa.Network, variant: str, config: dict) -> None:
    _load_shared_calibrate()(n, variant, config)
    apply_unit_commitment(n, COMMITTABLE_CARRIERS)

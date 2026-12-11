# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Extra constraints for the start-up variant (workshop/calibration_startup.py).

Runs the shared workshop hook first, then restores the German must-run floor
of committable thermal generators, which calibration_startup.py moved out of
``p_min_pu`` into ``n._startup_must_run``: p >= floor_pu * p_nom.
"""

import importlib.util
from pathlib import Path

import pandas as pd

SHARED_HOOK = Path(__file__).resolve().parents[1] / "data/custom_extra_functionality.py"


def _shared_hook():
    spec = importlib.util.spec_from_file_location("custom_extra_functionality_shared", SHARED_HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.custom_extra_functionality


def custom_extra_functionality(n, snapshots, snakemake):
    _shared_hook()(n, snapshots, snakemake)

    floor = getattr(n, "_startup_must_run", pd.DataFrame())
    if floor.empty:
        return
    gens = floor.columns.intersection(n.generators.index)
    floor = floor.loc[snapshots, gens]
    rhs = floor * n.generators.p_nom[gens]
    rhs.index.name, rhs.columns.name = "snapshot", "name"
    p = n.model["Generator-p"].sel(name=list(gens))
    n.model.add_constraints(p >= rhs, name="Generator-startup-must-run")
    print(f"Must-run floor on {len(gens)} committable generators, "
          f"{rhs.sum(axis=1).min():.0f} to {rhs.sum(axis=1).max():.0f} MW", flush=True)

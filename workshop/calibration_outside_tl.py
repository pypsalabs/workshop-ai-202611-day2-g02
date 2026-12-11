# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Trade-limit calibration (workshop/calibration_tradelimits.py) plus the NO/SE
outside zones of workshop/calibration_outside.py.

The Nordic maxBex limits DE<->NO2 and DE<->SE4 in
workshop/extra_functionality_tradelimits.py apply to the NordLink and Baltic
Cable links added here: their outside buses have country NO / SE, which that
file maps to NO2 / SE4.
"""

import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_tradelimits = _load("calibration_tradelimits_mod", "calibration_tradelimits.py")
_outside = _load("calibration_outside_mod", "calibration_outside.py")


def calibrate(n, variant, config):
    _tradelimits.calibrate(n, variant, config)
    _outside.add_outside(n)

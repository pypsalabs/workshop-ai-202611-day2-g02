"""
Shared calibrate() plus a note on the network that the day-ahead trade limits
of the DE-LU zone apply (constraints in workshop/extra_functionality_tradelimits.py,
data in data/backcast/tradelimits_2025.csv, fetched by
workshop/analysis/tradelimits_fetch_jao.py).
"""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("calibration_shared", Path(__file__).parent / "calibration.py")
_shared = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_shared)


def calibrate(n, variant, config):
    _shared.calibrate(n, variant, config)
    n.meta = dict(n.meta, tradelimits="data/backcast/tradelimits_2025.csv")

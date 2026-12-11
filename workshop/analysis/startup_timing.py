"""Time one solve of a week with variants of the unit-commitment set-up (start-up agent).

Usage: python workshop/analysis/startup_timing.py WEEK VARIANT OPTIONS_JSON
Mirrors scripts/backcast/solve_week.py without Snakemake; writes nothing.
"""
import importlib.util, json, sys, time
from pathlib import Path

import yaml
import pypsa

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.backcast.solve_week import cut_week, prepare_dispatch, drop_unused, merge_price_zone  # noqa

week, variant, opts = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
config = yaml.safe_load(open(ROOT / "config/config.backcast.yaml"))
b = config["backcast"]

spec = importlib.util.spec_from_file_location("cs", ROOT / "workshop/calibration_startup.py")
cs = importlib.util.module_from_spec(spec); spec.loader.exec_module(cs)
for k, v in opts.items():
    setattr(cs, k, v)
spec = importlib.util.spec_from_file_location("ef", ROOT / "workshop/extra_functionality_startup.py")
ef = importlib.util.module_from_spec(spec); spec.loader.exec_module(ef)

n = pypsa.Network(ROOT / "resources/de-backcast-2025/networks/backcast_2025.nc")
cut_week(n, week, b["lead_in_days"], b["timezone"])
prepare_dispatch(n, b["load_shedding_cost"])
cs.calibrate(n, variant, config)
drop_unused(n)
if variant == "market":
    merge_price_zone(n, b["price_zone"])
s = config["solving"]
t = time.time()
so = dict(s["solver_options"]["copt-backcast"], **json.loads(sys.argv[4] if len(sys.argv) > 4 else "{}"))
status, cond = n.optimize(solver_name="copt", solver_options=so,
                          extra_functionality=lambda n, sns: ef.custom_extra_functionality(n, sns, None),
                          transmission_losses=2, linearized_unit_commitment=True,
                          log_fn=f"/tmp/startup_timing_{week}_{variant}_{abs(hash(sys.argv[3]+str(sys.argv[4:])))}.log")
print("RESULT", opts, status, cond, f"{time.time()-t:.0f}s", n.model.constraints.ncons, flush=True)

# Linearised unit commitment of thermal plants (agent "startup")

## What changed
- `scripts/backcast/solve_week.py`: passes `backcast: linearized_unit_commitment`
  (default False) to `n.optimize`. Without committable generators nothing changes.
- `workshop/calibration_startup.py`: shared `calibrate()`, then lignite, coal,
  CCGT and OCGT blocks (one per node and carrier, all countries, > 100 MW) become
  committable with continuous status (Hua et al. 2017). Status = share of the
  block online; start-up cost = EUR/MW x p_nom, split half on start-up and half
  on shut-down so PyPSA adds the Hua et al. tightening. Minimum load is scaled by
  the EEX availability (`p_min_pu = p_min_tech x p_max_pu`), so units in outage
  cannot be online. The German must-run floor of the shared calibration is kept
  as a separate constraint (`workshop/extra_functionality_startup.py`, which
  calls the shared hook first). Blocks under 100 MW (CHP, industry, smaller than
  one unit) stay non-committable.
- Config: `config/agents/startup.yaml`.

All parameters are technical data and hold for any week.

## Parameters
`data/unit_commitment.csv` (PyPSA-Eur; DIW DP 1540, Schill/Pahle/Gerbaulet 2016;
IRENA 2019; Agora 2017). Only this one set was run, nothing was tuned.

| | OCGT | CCGT | coal | lignite |
|---|---|---|---|---|
| p_min_pu | 0.2 | 0.45 | 0.38 | 0.5 |
| min up / down h | 0/0 | 4/2 | 8/8 | 8/8 |
| ramp h⁻¹ | 1 | 1 | 0.9 | 0.6 |
| start-up EUR/MW | 24 | 60 | 49 | 49 |

## Results
| week | run | price_mae | bias | curt. MAE GWh/d | curt. GWh grid/market | neg. h model/obs |
|---|---|---|---|---|---|---|
| 01-06 | baseline | 21.7 | +2.2 | 20.1 | 192/0 | 0/0 |
| 01-06 | startup | 21.0 | +2.3 | 19.9 | 193/0 | 0/0 |
| 06-23 | baseline | 37.4 | -28.0 | 40.7 | 580/69 | 0/32 |
| 06-23 | startup | 36.8 | -27.4 | 41.2 | 585/70 | 0/32 |

Effect is small. In June, German lignite, coal and CCGT already sit at the
must-run floor (3 GW lignite, about 0.5 GW coal and CCGT) in every low-price
hour, so the floor, not the minimum load, binds there. What the change does
add is cycling cost: coal starts about 60 GW-equivalents per week in the market
run, because with CO2 at 74 EUR/t coal (91 EUR/MWh) is cheaper than lignite
(114) and follows the sun. Still no negative prices.

## Solve time
Not acceptable: 100 to 400 s per solve (baseline about 25 s), about 16 min per
round. The workspace has a quota of 4 CPUs shared with other agents, so these
times are inflated, but even alone the barrier needs several times longer per
iteration (about 2x the rows). Dual simplex and `BarOrder` 1 were not faster.

## Test week
Solves (grid 237 s, market 101 s); 168 hours of predictions written to the run folder. No observed data of that week was used.

## Open issues
- Cost-benefit is poor: little gain, 4 to 15 times the solve time. Not recommended
  for the shared calibration as is.
- Lowering the must-run floor and letting UC carry inflexibility would be the
  real test of the mechanism, but that changes the shared calibration.
- `workshop/analysis/startup_timing.py` times single solves outside Snakemake.

# Markets outside the model: NO, SE, GB, IT, ES

Files: `config/agents/outside.yaml` (run `de-backcast-2025-outside`),
`workshop/calibration_outside.py` (shared `calibrate()` plus `add_outside()`),
`data/backcast/outside_links.csv`, `data/backcast/outside_zones.csv`.

## What was added

One bus per zone. None of these links was in the network before. The only
existing DC links are Kontek, Great Belt, COBRA and ALEGrO. Each interconnector
is added as two one-way links (capacity per direction, 0.5 EUR/MWh wheeling
charge) to the model AC bus nearest the landing point:

| Zone | Links (MW to model / from model) |
|---|---|
| NO | NordLink to DE0 44AC (Wilster/Buettel) 1400/1400, NorNed to NL 700/700, Skagerrak 1-4 to DK-West 1640/1640 |
| SE | Baltic Cable to DE0 54AC (Luebeck) 600/600, Oeresund AC to DK-East 1300/1700, Konti-Skan to DK-West 715/740, SwePol to PL 600/600 |
| GB | Viking to DK-West 1400, BritNed to NL 1000, Nemo to BE 1000, IFA+IFA2+ElecLink to FR 4000 |
| IT | FR-IT 2500/4000, CH-IT 1800/4200, AT-IT 200/300 (typical NTCs) |
| ES | FR-ES 3000 (east 2000, west 1000) |

Sources are in the csv: operator capacities, `data/links_p_nom.csv`, and
typical ENTSO-E NTCs for the AC borders. These are static values. JAO limits are
not used.

## Curves

Each zone has 3 absorb tranches (negative generators that buy below their bid)
and 3 supply tranches, each a third of the zone's link capacity. Prices come from
the model's own gas and CO2 cost: th = median((mc - VOM) x efficiency) of all
CCGTs, which is 58.6 EUR/MWh_th now. They therefore follow any change of fuel
prices in the model, and the method is the same for every week.

- GB, IT, ES (gas-set): absorb at SRMC of CCGTs with efficiency 0.60/0.56/0.52
  (102/109/117 EUR/MWh), supply at 0.48/0.44/0.40 (126/137/150).
- NO, SE (hydro): water value w = f x SRMC(eff 0.58). Absorb at
  w x 0.9/0.7/0.5, supply at w x 1.1/1.3/1.5. f_NO = 0.50 and f_SE = 0.55,
  from the level of 2025 forwards traded in 2024 relative to German baseload
  (approximate, not fitted). This gives NO 26 to 79 and SE 29 to 87 EUR/MWh.

Free parameters: the two efficiency ladders, HYDRO_REF_EFF 0.58, the hydro
multipliers, f_NO and f_SE, VOM 4, LINK_COST 0.5. None was tuned: one round
only. No observed price of any external zone was used, for any week.

## Results (run 1)

| week | variant | price_mae | price_bias | curt. daily MAE GWh | curt. model GWh (grid/market) | neg. price h model/obs | load shedding MWh |
|---|---|---|---|---|---|---|---|
| 2025-01-06 | baseline | 21.7 | +2.2 | 20.1 | 192 (192/0) | 0/0 | 605 |
| 2025-01-06 | outside | 26.1 | +7.9 | 38.3 | 53 (53/0) | 0/0 | 0 |
| 2025-06-23 | baseline | 37.4 | -28.0 | 40.7 | 511 (580/69) | 0/32 | 0 |
| 2025-06-23 | outside | 21.3 | +8.4 | 26.9 | 341 (350/9) | 0/32 | 0 |

Test week 2025-09-15: solves (grid and market), predictions.csv has 168 hours. Not scored here.

Mean over both weeks: price_mae 29.5 -> 23.7, curtailment MAE 30.4 -> 32.6.
The load shedding in DK is gone.

Mean net flow from the model into the zones (MW, market run). Jan: GB +5400,
IT +6700, ES +2400, NO -3600, SE -2700. Jun: GB +7300, IT +8500 (at the limit),
ES +3000 (at the limit), NO -1500, SE -800.

## Reading and open issues

- The gas zones absorb almost all the time, because their bids (102 to
  117 EUR/MWh) are above the model price in nearly every hour. That is
  plausible for IT. It is too much for GB, which has 23 GW of
  transmission-connected wind, and wrong at midday for ES, with its solar
  surplus. As a result the price is biased upwards (+8 in both weeks), and the
  extra export capacity removes German curtailment that the January week did
  have (the model already curtailed too little there). Next step: an hourly
  renewable term for GB (wind) and ES (solar). Either weather from the cutout
  (allowed) or the CF of nearby model nodes as a proxy would lower their
  absorb bids in windy or sunny hours.
- No exchange between external zones (NSL NO-GB, NO-SE, SE-FI and others),
  nor with SI, HU, SK, LT. SE is one zone (SE3/SE4), and NO is NO2 seen
  through a curve. Hydro has no energy limit within the week.
- The zones have no negative prices: the lowest bid is the NO absorb tranche
  at about 26 EUR/MWh. This does not explain the missing negative German prices.

## Data rule

No observed outcome of any week, and no external zone price, was used. The
inputs are interconnector capacities and NTCs (known ahead), plus the model's
own fuel and CO2 cost. Nothing was left out, because nothing mixed was
retrieved.

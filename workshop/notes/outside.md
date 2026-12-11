# Markets outside the model: NO, SE, GB, IT, ES

## Current state (run 2): NO and SE only, 2024-based water values

`ZONES = ["NO", "SE"]` in `workshop/calibration_outside.py`. GB, IT and ES stay
in the data but are off: without their own wind and solar they absorbed in
nearly every hour (run 1 below).

Water-value factors now use 2024 data only. The run-1 factors (0.50/0.55) came
from a recollection of 2025 price levels. A 2025 aggregate includes the test
week, so they were replaced.

- Mean day-ahead price 2024: NO2 50.12 and SE4 49.71 EUR/MWh (for reference,
  DE-LU 78.51). Source: Energy-Charts API (`/price?bzn=...`, 2024-01-01 to
  2024-12-31, 8784 h, CC BY 4.0, Bundesnetzagentur | SMARD.de). No 2025 price
  was opened.
- CCGT cost in 2024 at efficiency 0.58 is 86.2 EUR/MWh: (TTF 34.56 +
  0.198 x EUA 66.11) / 0.58 + 4. TTF is the World Bank CMO "Natural gas,
  Europe" 2024 mean (10.96 USD/MMBtu at 1.0824 USD/EUR). EUA is the 2024 mean
  in `resources/de-backcast-2025/co2_price.csv`.
- The factors are f_NO = 50.12/86.2 = 0.581 and f_SE = 49.71/86.2 = 0.577.
  With the model's gas and CO2 cost this gives water values of about 61 (NO)
  and 60 (SE) EUR/MWh.

Combined with the trade limits: `config/agents/outside_tl.yaml` and
`workshop/calibration_outside_tl.py` (calibrate of calibration_tradelimits.py,
then add_outside). The outside buses have country NO/SE, which
extra_functionality_tradelimits.py maps to NO2/SE4. The DE<->NO2 and DE<->SE4
constraints are therefore built on NordLink and Baltic Cable (the log shows
them in all 4 solves). Their published limits are never below the link
capacities (1400/1444 and 600/615 MW), so the constraints are active but do
not bind. NordLink and Baltic Cable export at their limit in 23 to 131 hours
per solve.

| week | run | price_mae | bias | curt. MAE GWh | curt. GWh (grid/market) | load shedding MWh |
|---|---|---|---|---|---|---|
| Jan | baseline | 21.7 | +2.2 | 20.1 | 192 (192/0) | 605 |
| Jan | tradelimits | 15.5 | -7.7 | 20.4 | 201 (201/0) | 605 |
| Jan | outside NO+SE | 22.3 | +0.1 | 36.3 | 68 (68/0) | 0 |
| Jan | combined | 18.1 | -5.7 | 34.4 | 81 (81/0) | 0 |
| Jun | baseline | 37.4 | -28.0 | 40.7 | 511 (580/69) | 0 |
| Jun | tradelimits | 33.5 | -29.4 | 18.4 | 130 (616/584) | 0 |
| Jun | outside NO+SE | 29.3 | -17.7 | 21.4 | 366 (403/37) | 0 |
| Jun | combined | 27.3 | -22.5 | 25.4 | 54 (458/486) | 0 |

The test week (2025-09-15) solves with both configs.

Reading: NO/SE remove the DK load shedding and raise the June price. They
also lower January curtailment, which was already too low, so the
curtailment MAE gets worse in January (20 to 34-36). In June, combined with
the trade limits, the curtailment MAE is 25.4 against 18.4 for the trade
limits alone.

## Run 1 (all five zones, superseded)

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
  w x 0.9/0.7/0.5, supply at w x 1.1/1.3/1.5. Run 1 used f_NO = 0.50 and
  f_SE = 0.55 from a recollection of 2025 price levels. That broke the data
  rule, and run 2 replaces them with 2024-based factors (see above).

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

Run 2: only 2024 prices of NO2 and SE4 (annual means) are used; no 2025 price was opened. Run 1 relied on a recollection of 2025 levels, which is replaced. The
inputs are interconnector capacities and NTCs (known ahead), plus the model's
own fuel and CO2 cost. Nothing was left out, because nothing mixed was
retrieved.

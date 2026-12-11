# Cross-border trade limits as published for the day-ahead auction

Config: `config/agents/tradelimits.yaml` (run `de-backcast-2025-tradelimits`).
Code: `workshop/extra_functionality_tradelimits.py` (constraints),
`workshop/calibration_tradelimits.py` (calls the shared calibrate() and nothing else).
Data: `data/backcast/tradelimits_2025.csv`, fetched by
`workshop/analysis/tradelimits_fetch_jao.py`.

## How the limits are modelled

For each neighbour zone X (AT, BE, CZ, FR, NL, PL, CH, DK1, DK2) and each hour,
the flows on all model lines and links between the DE-LU zone (DE and LU buses)
and X are added up. The sum must stay below the published limit for export
(DE_X) and for import (X_DE). The Core net position of DE-LU (the sum over the
six Core borders) also stays inside [minDE, maxDE] of the final flow-based
domain. maxBex is the most one border can carry when all other exchanges are
zero, so the box per border is looser than the full flow-based domain. The
net-position bound covers part of that gap. A zonal PTDF domain would need the
net positions of Core zones outside the model, which are not available ex ante.

The limits apply in both runs, market and grid. TSOs redispatch around a
market schedule that already met these limits, and there is little
cross-border countertrading. So the grid run keeps the same exchange limits
and only adds the internal line limits. With the limits in the market run
only, the grid run could export congestion surplus that the market could not,
and the difference between the runs would no longer describe redispatch.

Free choices: the DK1/DK2 split is by bus longitude (11° E), since the model's
DK buses are named DK0/DK1. ALEGrO (the BE-DE DC link) counts towards both the
DE-BE border and the Core net position. The CH values are a proxy (see below).

## Data and the rule for the test week

- JAO Core: `core/api/data/maxExchanges` (only the border_DE_{AT,BE,CZ,FR,NL,PL}
  columns and their reverse) and `core/api/data/maxNetPos` (minDE, maxDE).
  Both come from the final domain, published on D-1 before the auction.
- JAO Nordic: `nordic/api/data/maxExchanges` (border_DE_DK1/DK2 and reverse.
  DE_NO2 and DE_SE4 are stored too but not used, because the model has no NO or SE).
- DE-CH: JAO serves the CH-DE explicit auctions only with an API key, and
  Swissgrid keeps only the current year's D-2 NTC files online. As a proxy I
  use the monthly median of Swissgrid's D-2 NTC for 2026 in the same calendar
  month (Jan: DE->CH 800 / CH->DE 3470 MW, Jun 1000/4000, Sep 800/2412). The
  methodology changed in May and December 2025, so treat these as approximate.
- Not fetched for any week, the test week included: realised net positions
  (`core/api/data/netPos`), scheduled exchanges, flows, shadow prices, price
  spreads, explicit-auction results, prices. Nothing had to be filtered out of
  a mixed endpoint: the endpoints above contain only capacities.
- Windows (UTC, padded by one day): 3-13 Jan, 20-30 Jun, 12-22 Sep 2025. The
  same method and sources are used for every week.

## Results (both training weeks, one round)

| week | variant | price_mae | price_bias | curt. daily MAE GWh | curt. model GWh (grid/market) | neg. price h model/obs |
|---|---|---|---|---|---|---|
| 2025-01-06 | baseline | 21.7 | +2.2 | 20.1 | 192 (192/0) | 0/0 |
| 2025-01-06 | trade limits | 15.5 | -7.7 | 20.4 | 201 (201/0) | 0/0 |
| 2025-06-23 | baseline | 37.4 | -28.0 | 40.7 | 511 (580/69) | 0/32 |
| 2025-06-23 | trade limits | 33.5 | -29.4 | 18.4 | 130 (616/584) | 0/32 |

Observed curtailment was 322 GWh (Jan) and 230 GWh (Jun). Load shedding is
unchanged at 605 MWh in Jan, in DK in both runs, as in the baseline.

In June the market can no longer export the midday solar surplus. The market
run now curtails 584 GWh by itself (zero-price surplus), and the
grid-minus-market difference drops from 511 to 130 GWh. That is below the
observed 230 GWh, but the daily MAE halves. Price MAE gets better in both
weeks. In January the mean price drops by 10 EUR/MWh (bias now -7.7): less
export means less demand for German supply. The model still has no negative
prices. With the limits, June has hours of large surplus at a price of zero,
so that gap is now a bidding question (`apply_res_bids`), not a trade one.

Test week (13-21 Sep): both runs solve (168 hours of predictions, all nine
borders limited); not scored here.

## Open issues

- maxBex per border is looser than the real flow-based domain. It could be
  tightened with the PTDFs of the final domain, which JAO publishes too,
  but that needs a mapping of Core zones outside the model.
- CH is a proxy from 2026 data. With an ENTSO-E token, the 2025 D-2 NTC
  (forecasted day-ahead transfer capacity, article 11.1) could replace it.
- The other agent's NO/SE/GB links: the hook already maps NO to NO2 and SE to
  SE4 and limits them with the Nordic maxBex. It has no GB, IT or ES columns.

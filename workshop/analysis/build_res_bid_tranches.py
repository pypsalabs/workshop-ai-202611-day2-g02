"""
Build the bid tranches of German wind and solar from the Marktstammdatenregister.

Why: in the day-ahead market, wind and solar do not all bid zero. What a plant
bids depends on its support scheme, and that is fixed by its size and
commissioning date, which MaStR records for every unit:

- Fixed feed-in tariff, or post-EEG feed-in through the grid operator: the
  plant is not marketed by itself and does not react to the price. Solar
  units up to 100 kW, and up to 500 kW if commissioned before 2016 (direct
  marketing became mandatory above 500 kW in August 2014 and above 100 kW in
  2016). Modelled at the harmonised minimum clearing price, -500 EUR/MWh.
  A unit the direct marketer can control remotely (``FernsteuerbarkeitDv``)
  is treated as directly marketed whatever its size.
- Direct marketing with a sliding market premium: the plant keeps producing
  as long as price + premium > 0, so it bids -premium, with premium =
  anzulegender Wert - market value. Section 51 EEG withdraws the premium when
  prices are negative for a number of consecutive hours: 6 h for plants
  commissioned 2016-2020, 4 h for 2021-2022, 3 h or less from 2023, and every
  negative quarter-hour for plants commissioned after the Solarspitzengesetz
  (25 Feb 2025). Small plants are exempt (solar < 500 kW to 2022, < 400 kW
  2023-2024; wind < 3 MW to 2020). Rules:
    * no rule (commissioned before 2016) or exempt:   bid = -premium
    * 6 h rule:                                       bid = -premium / 2
      (the premium is lost only on long negative stretches; half is a
      round assumption, not a fit)
    * 4 h rule or stricter:                           bid = 0
- Out of the EEG (20 years plus the commissioning year expired, i.e.
  commissioned up to 2004): sells at the market, bids 0.

The anzulegende Werte below are typical values per commissioning year from
the EEG tariff history and the tender results of the Bundesnetzagentur,
rounded; the market values are the annual values of 2024 (published in
January 2025, so known before every week of 2025). Both are approximations
to be checked, not fitted to anything.

Capacity counted: units in operation on 1 July 2025 (the model's fleet is the
mean of end-2024 and end-2025). Solar: gross module capacity, as in the model.

    python -I workshop/analysis/build_res_bid_tranches.py <dir with MaStR EinheitenSolar_*.xml and EinheitenWind.xml>

Writes data/backcast/res_bid_tranches_de_2025.csv (technology, bid_eur_mwh,
capacity_gw, share) and caches the parsed units next to the MaStR files.
"""

import re
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data/backcast/res_bid_tranches_de_2025.csv"
STICHTAG = pd.Timestamp("2025-07-01")

FIELDS = [
    "Bruttoleistung", "Nettonennleistung", "Inbetriebnahmedatum", "DatumEndgueltigeStilllegung",
    "EinheitBetriebsstatus", "FernsteuerbarkeitDv", "WindAnLandOderAufSee", "Bundesland", "Land",
]
PATTERNS = {f: re.compile(rf"<{f}>([^<]*)</{f}>") for f in FIELDS}

# --- support levels, EUR/MWh (approximate, see docstring) ---------------------

MARKET_VALUE_2024 = {"solar": 46.0, "onwind": 63.0, "offwind": 70.0}

# anzulegender Wert by commissioning year; solar split into statutory
# (<= 750 kW) and tendered (> 750 kW, from 2015 on)
AW_SOLAR_STATUTORY = {
    2005: 430, 2006: 405, 2007: 380, 2008: 350, 2009: 320, 2010: 260, 2011: 220, 2012: 160,
    2013: 115, 2014: 100, 2015: 95, 2016: 105, 2017: 100, 2018: 95, 2019: 90, 2020: 85,
    2021: 80, 2022: 75, 2023: 95, 2024: 90, 2025: 85,
}
AW_SOLAR_TENDERED = {
    2015: 90, 2016: 75, 2017: 65, 2018: 50, 2019: 55, 2020: 52, 2021: 50, 2022: 55,
    2023: 68, 2024: 52, 2025: 47,
}
# onshore: plants of 2005-2008 have mostly left the initial tariff for the
# basic tariff (~50); 2009-2015 still mostly in the (extended) initial tariff
AW_ONWIND = {
    **{y: 55 for y in range(2005, 2009)}, **{y: 90 for y in range(2009, 2016)},
    2016: 84, 2017: 80, 2018: 70, 2019: 62, 2020: 62, 2021: 60, 2022: 59, 2023: 73,
    2024: 73, 2025: 70,
}
# offshore: EEG 2009 tariff with extensions; 2012-2016 past the compressed
# 194 into the 154 extension; 2017-2020 still compressed; tendered from 2021
AW_OFFWIND = {
    **{y: 150 for y in range(2005, 2012)}, **{y: 154 for y in range(2012, 2017)},
    **{y: 184 for y in range(2017, 2021)}, **{y: 30 for y in range(2021, 2026)},
}

INSENSITIVE_BID = -500.0  # harmonised minimum clearing price of SDAC
LEVELS = np.array([-500, -400, -300, -250, -200, -150, -120, -100, -80, -60, -50, -40,
                   -30, -20, -10, -5, 0], dtype=float)


def parse_file(path: str) -> pd.DataFrame:
    tag = "EinheitWind" if "Wind" in Path(path).name else "EinheitSolar"
    rows, buf = [], ""
    with open(path, encoding="utf-16") as f:
        while chunk := f.read(1 << 24):
            parts = (buf + chunk).split(f"</{tag}>")
            buf = parts.pop()
            for rec in parts:
                rows.append({k: (m.group(1) if (m := p.search(rec)) else None)
                             for k, p in PATTERNS.items()})
    df = pd.DataFrame(rows)
    df["tech"] = "solar" if tag == "EinheitSolar" else np.where(
        df.WindAnLandOderAufSee == "889", "offwind", "onwind")
    return df


def load_units(mastr_dir: Path) -> pd.DataFrame:
    cache = mastr_dir / "units_wind_solar.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    files = sorted(map(str, mastr_dir.glob("EinheitenSolar_*.xml"))) + [str(mastr_dir / "EinheitenWind.xml")]
    with Pool(4) as pool:
        df = pd.concat(pool.map(parse_file, files), ignore_index=True)
    for c in ("Bruttoleistung", "Nettonennleistung"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    for c in ("Inbetriebnahmedatum", "DatumEndgueltigeStilllegung"):
        df[c] = pd.to_datetime(df[c], errors="coerce")
    df.to_parquet(cache)
    return df


def in_operation(df: pd.DataFrame, day: pd.Timestamp) -> pd.Series:
    started = df.Inbetriebnahmedatum <= day
    not_closed = df.DatumEndgueltigeStilllegung.isna() | (df.DatumEndgueltigeStilllegung > day)
    # units planned or closed without a closing date are excluded
    status_ok = df.EinheitBetriebsstatus.isin(["35", "37"]) | (
        (df.EinheitBetriebsstatus == "38") & df.DatumEndgueltigeStilllegung.notna())
    return started & not_closed & status_ok


def bid(row_tech: np.ndarray, kw: np.ndarray, year: np.ndarray, dv: np.ndarray) -> np.ndarray:
    """Bid in EUR/MWh per unit, vectorised over arrays."""
    out = np.zeros(len(kw))
    for i in range(len(kw)):
        tech, p, y = row_tech[i], kw[i], int(year[i])
        if tech == "solar":
            fixed_tariff = (p <= 100) or (p <= 500 and y < 2016)
            if fixed_tariff and not dv[i]:
                out[i] = INSENSITIVE_BID
                continue
            if y <= 2004:
                out[i] = 0.0
                continue
            aw = (AW_SOLAR_TENDERED if p > 750 and y >= 2015 else AW_SOLAR_STATUTORY)[min(y, 2025)]
            exempt = (y <= 2022 and p < 500) or (2023 <= y <= 2024 and p < 400)
        else:
            if y <= 2004:
                out[i] = 0.0
                continue
            aw = (AW_ONWIND if tech == "onwind" else AW_OFFWIND)[min(y, 2025)]
            exempt = y <= 2020 and p < 3000
        premium = max(aw - MARKET_VALUE_2024[tech], 0.0)
        if y < 2016 or exempt:
            out[i] = -premium
        elif y <= 2020:
            out[i] = -premium / 2
        else:
            out[i] = 0.0
    return np.maximum(out, INSENSITIVE_BID)


def main(mastr_dir: Path) -> None:
    df = load_units(mastr_dir)
    df = df[(df.Land.isna() | (df.Land == "84")) & in_operation(df, STICHTAG)].copy()
    df["kw"] = df.Bruttoleistung.where(df.tech == "solar", df.Nettonennleistung).fillna(df.Bruttoleistung)
    df["bid"] = bid(df.tech.values, df.kw.values, df.Inbetriebnahmedatum.dt.year.values,
                    (df.FernsteuerbarkeitDv == "1").values)
    df["level"] = LEVELS[np.abs(df.bid.values[:, None] - LEVELS[None, :]).argmin(axis=1)]

    def agg(g: pd.DataFrame) -> pd.Series:
        return pd.Series({"bid_eur_mwh": np.average(g.bid, weights=g.kw), "capacity_gw": g.kw.sum() / 1e6})

    t = df.groupby(["tech", "level"]).apply(agg, include_groups=False).reset_index()
    t["share"] = t.capacity_gw / t.groupby("tech").capacity_gw.transform("sum")
    t = t.rename(columns={"tech": "technology"})[["technology", "bid_eur_mwh", "capacity_gw", "share"]]
    t = t.sort_values(["technology", "bid_eur_mwh"]).round({"bid_eur_mwh": 1, "capacity_gw": 3, "share": 4})
    t.to_csv(OUT, index=False)
    print(t.to_string(index=False))
    print("\nTotal GW in operation on", STICHTAG.date(), (df.groupby("tech").kw.sum() / 1e6).round(1).to_dict())
    print("Units with FernsteuerbarkeitDv=1 among solar <=100 kW:",
          int(((df.tech == "solar") & (df.kw <= 100) & (df.FernsteuerbarkeitDv == "1")).sum()))


if __name__ == "__main__":
    main(Path(sys.argv[1]))

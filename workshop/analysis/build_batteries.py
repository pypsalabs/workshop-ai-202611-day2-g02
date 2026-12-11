"""
Build German battery storage per model node and month of 2025 from the
Marktstammdatenregister (MaStR).

Why: the model has no batteries, but Germany had roughly 20 GWh of them in
2025, most behind the meter next to rooftop solar. They take up solar at
midday and give it back in the evening, which is what the model's midday
curtailment and missing negative prices point to. Installed capacities were
known before every auction of 2025, so they may be used for any week.

What is counted: MaStR units ``EinheitenStromSpeicher`` with technology
battery (524) in operation on the first day of each month of 2025
(commissioned on or before, not finally decommissioned before). Power is the
net rated power (``Nettonennleistung``, kW), energy the usable capacity
(``NutzbareSpeicherkapazitaet``, kWh) of the storage plant the unit belongs to
(``AnlagenStromSpeicher``, linked by ``SpeMastrNummer``); missing or
implausible energy (E/P outside 0.25 to 10 h) is set to the median E/P of
the group. The export used is later than 2025, so units commissioned in 2025
but registered late are included.

Two groups, because they are run differently:

- ``home`` (behind the meter, < 1 MW): run for self-consumption of the PV
  system they sit with, not for the market. Spread over the nodes of their
  state (MaStR ``Bundesland``) in proportion to the model's solar capacity,
  since MaStR gives no coordinates for small units.
- ``grid`` (>= 1 MW): traded on the market. Placed by their coordinates
  where MaStR has them, otherwise like the home group.

    python -I workshop/analysis/build_batteries.py <dir with EinheitenStromSpeicher_*.xml and AnlagenStromSpeicher_*.xml>

Writes data/backcast/batteries_de_2025.csv (month, bus, kind, p_mw, e_mwh)
and caches the parsed units next to the MaStR files.
"""

import re
import sys
from multiprocessing import Pool
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pypsa

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data/backcast/batteries_de_2025.csv"
NETWORK = ROOT / "resources/de-backcast-2025/networks/backcast_2025.nc"
REGIONS = ROOT / "resources/de-backcast-2025/onshore_regions.geojson"
NUTS = ROOT / "resources/de-backcast-2025/nuts3_shapes.geojson"

GRID_THRESHOLD_KW = 1000.0
MONTHS = pd.date_range("2025-01-01", "2025-12-01", freq="MS")

# MaStR Bundesland code -> NUTS 1
STATE_NUTS1 = {
    "1400": "DE4", "1401": "DE3", "1402": "DE1", "1403": "DE2", "1404": "DE5", "1405": "DE7",
    "1406": "DE6", "1407": "DE8", "1408": "DE9", "1409": "DEA", "1410": "DEB", "1411": "DEF",
    "1412": "DEC", "1413": "DED", "1414": "DEE", "1415": "DEG",
}

UNIT_FIELDS = [
    "EinheitMastrNummer", "Land", "Bundesland", "Laengengrad", "Breitengrad", "Inbetriebnahmedatum",
    "DatumEndgueltigeStilllegung", "EinheitBetriebsstatus", "Nettonennleistung", "Technologie",
    "SpeMastrNummer",
]
PLANT_FIELDS = ["MaStRNummer", "NutzbareSpeicherkapazitaet"]


def parse_file(path: str) -> pd.DataFrame:
    unit = "EinheitenStromSpeicher" in Path(path).name
    tag, fields = ("EinheitStromSpeicher", UNIT_FIELDS) if unit else ("AnlageStromSpeicher", PLANT_FIELDS)
    patterns = {f: re.compile(rf"<{f}>([^<]*)</{f}>") for f in fields}
    rows, buf = [], ""
    with open(path, encoding="utf-16") as f:
        while chunk := f.read(1 << 24):
            parts = (buf + chunk).split(f"</{tag}>")
            buf = parts.pop()
            for rec in parts:
                rows.append({k: (m.group(1) if (m := p.search(rec)) else None) for k, p in patterns.items()})
    return pd.DataFrame(rows)


def load_units(mastr_dir: Path) -> pd.DataFrame:
    cache = mastr_dir / "units_batteries.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    unit_files = sorted(map(str, mastr_dir.glob("EinheitenStromSpeicher_*.xml")))
    plant_files = sorted(map(str, mastr_dir.glob("AnlagenStromSpeicher_*.xml")))
    with Pool(4) as pool:
        units = pd.concat(pool.map(parse_file, unit_files), ignore_index=True)
        plants = pd.concat(pool.map(parse_file, plant_files), ignore_index=True)
    units = units[units.Technologie == "524"]
    plants = plants.drop_duplicates("MaStRNummer").set_index("MaStRNummer")
    units["e_kwh"] = pd.to_numeric(units.SpeMastrNummer.map(plants.NutzbareSpeicherkapazitaet), errors="coerce")
    for c in ("Nettonennleistung", "Laengengrad", "Breitengrad"):
        units[c] = pd.to_numeric(units[c], errors="coerce")
    for c in ("Inbetriebnahmedatum", "DatumEndgueltigeStilllegung"):
        units[c] = pd.to_datetime(units[c], errors="coerce")
    units = units.drop(columns=["Technologie", "SpeMastrNummer"]).reset_index(drop=True)
    units.to_parquet(cache)
    return units


def in_operation(df: pd.DataFrame, day: pd.Timestamp) -> pd.Series:
    started = df.Inbetriebnahmedatum <= day
    not_closed = df.DatumEndgueltigeStilllegung.isna() | (df.DatumEndgueltigeStilllegung > day)
    status_ok = df.EinheitBetriebsstatus.isin(["35", "37"]) | (
        (df.EinheitBetriebsstatus == "38") & df.DatumEndgueltigeStilllegung.notna())
    return started & not_closed & status_ok


def state_weights() -> pd.DataFrame:
    """Share of each German node in each state: solar capacity x area overlap."""
    n = pypsa.Network(NETWORK)
    g = n.generators
    solar = g[g.carrier.isin(["solar", "solar-hsat"])].groupby("bus").p_nom.sum()
    regions = gpd.read_file(REGIONS).set_index("name")
    regions = regions[regions.index.map(n.buses.country) == "DE"].to_crs(3035)
    nuts = gpd.read_file(NUTS)
    states = nuts[nuts.country == "DE"].dissolve("level1")[["geometry"]].to_crs(3035)
    ov = gpd.overlay(regions.reset_index(), states.reset_index(), how="intersection")
    ov["frac"] = ov.area / ov.name.map(regions.area)
    ov["w"] = ov.frac * ov.name.map(solar).fillna(0)
    w = ov.pivot_table(index="name", columns="level1", values="w", aggfunc="sum", fill_value=0)
    return w / w.sum()  # columns: NUTS1 state, rows: bus, each column sums to 1


def locate(units: pd.DataFrame, weights: pd.DataFrame) -> pd.DataFrame:
    """Rows (unit index, bus, share) assigning each unit to nodes."""
    regions = gpd.read_file(REGIONS).set_index("name")
    regions = regions[regions.index.isin(weights.index)]
    has_xy = (units.kind == "grid") & units.Laengengrad.notna() & units.Breitengrad.notna()
    pts = gpd.GeoDataFrame(units[has_xy], geometry=gpd.points_from_xy(
        units.Laengengrad[has_xy], units.Breitengrad[has_xy]), crs=4326).to_crs(regions.crs)
    hit = gpd.sjoin(pts, regions.reset_index()[["name", "geometry"]], how="left", predicate="within")
    hit = hit[~hit.index.duplicated()].dropna(subset=["name"])
    by_xy = pd.DataFrame({"unit": hit.index, "bus": hit.name, "share": 1.0})
    rest = units.drop(by_xy.unit)
    state = rest.Bundesland.map(STATE_NUTS1)
    rest = rest[state.notna()]
    long = weights.reset_index().melt(id_vars="name", var_name="state", value_name="share")
    long = long[long.share > 0].rename(columns={"name": "bus"})
    by_state = (pd.DataFrame({"unit": rest.index, "state": state[rest.index]})
                .merge(long, on="state")[["unit", "bus", "share"]])
    return pd.concat([by_xy, by_state], ignore_index=True)


def main(mastr_dir: Path) -> None:
    df = load_units(mastr_dir)
    df = df[(df.Land == "84") & (df.Nettonennleistung > 0)].copy()  # Germany
    df["kind"] = np.where(df.Nettonennleistung >= GRID_THRESHOLD_KW, "grid", "home")
    ep = df.e_kwh / df.Nettonennleistung
    ok = ep.between(0.25, 10)
    df["e_kwh"] = df.e_kwh.where(ok, df.Nettonennleistung * ep[ok].groupby(df.kind[ok]).median().reindex(df.kind).values)
    print("E/P median by group:", ep[ok].groupby(df.kind[ok]).median().round(2).to_dict(),
          "| energy filled for", int((~ok).sum()), "of", len(df), "units")

    assign = locate(df, state_weights())
    rows = []
    for month in MONTHS:
        on = df[in_operation(df, month)]
        a = assign[assign.unit.isin(on.index)]
        a = a.assign(kind=on.kind[a.unit].values,
                     p_mw=a.share * on.Nettonennleistung[a.unit].values / 1e3,
                     e_mwh=a.share * on.e_kwh[a.unit].values / 1e3)
        agg = a.groupby(["bus", "kind"])[["p_mw", "e_mwh"]].sum().reset_index()
        agg.insert(0, "month", month.strftime("%Y-%m"))
        rows.append(agg)
        lost = on.Nettonennleistung.sum() / 1e3 - a.p_mw.sum()
        print(month.strftime("%Y-%m"), (agg.groupby("kind")[["p_mw", "e_mwh"]].sum() / 1e3).round(2).to_dict("index"),
              f"GW/GWh; not located {lost / 1e3:.3f} GW")
    pd.concat(rows).round(3).to_csv(OUT, index=False)
    print("wrote", OUT)


if __name__ == "__main__":
    main(Path(sys.argv[1]))

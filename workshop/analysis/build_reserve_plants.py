"""
German thermal capacity held outside the day-ahead market in 2025, per model node.

Source: Bundesnetzagentur, Kraftwerksliste, Stand 14.05.2025 (Marktstammdaten-
register as of 29.04.2025), the copy archived by the Internet Archive on
7 July 2025. Published before the June and September weeks; the reserve
contracts it lists run for years, so it describes the whole of 2025.

Units counted as outside the market: Netzreserve (§ 13b EnWG, KVBG),
Kapazitaetsreserve (§ 13e EnWG), besonderes netztechnisches Betriebsmittel
and vorlaeufig stillgelegt. They do not bid in the day-ahead market; grid
reserve and the special grid units are called by the transmission operators
for redispatch. The capacity targets of the backcast (Energy-Charts) include
them: hard coal 8.7 GW in the market + 6.7 GW reserve = 15.4 GW.

Placement: units are matched to the model's plant list by their MaStR number
(``resources/<run>/powerplants.csv`` keeps them in ``projectID``), which gives
the node. Units without a match are spread over the nodes of their federal
state in proportion to the model's capacity of that technology there.

    python workshop/analysis/build_reserve_plants.py <downloaded Kraftwerksliste.xlsx>

Writes ``data/backcast/reserve_plants_2025.csv``: bus, carrier, p_nom_mw.
"""

import re
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pypsa

URL = (
    "https://web.archive.org/web/20250707092111id_/https://www.bundesnetzagentur.de/"
    "DE/Fachthemen/ElektrizitaetundGas/Versorgungssicherheit/Erzeugungskapazitaeten/"
    "Kraftwerksliste/_DL/Kraftwerksliste.xlsx?__blob=publicationFile&v=13"
)
ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "resources/de-backcast-2025"
OUT = ROOT / "data/backcast/reserve_plants_2025.csv"

OUTSIDE_MARKET = ("netzreserve", "kapazitätsreserve", "netztechnisches betriebsmittel", "vorläufig stillgelegt")
FUEL = {"Steinkohle": ["coal"], "Erdgas": ["CCGT", "OCGT"], "Mineralölprodukte": ["oil"]}
STATE_NUTS1 = {
    "Baden-Württemberg": "DE1", "Bayern": "DE2", "Berlin": "DE3", "Brandenburg": "DE4",
    "Bremen": "DE5", "Hamburg": "DE6", "Hessen": "DE7", "Mecklenburg-Vorpommern": "DE8",
    "Niedersachsen": "DE9", "Nordrhein-Westfalen": "DEA", "Rheinland-Pfalz": "DEB",
    "Saarland": "DEC", "Sachsen": "DED", "Sachsen-Anhalt": "DEE", "Schleswig-Holstein": "DEF",
    "Thüringen": "DEG",
}


def read_list(fn: Path) -> pd.DataFrame:
    raw = pd.read_excel(fn, sheet_name="Gesamtkraftwerksliste BNetzA", header=None)
    h = raw.index[raw.apply(lambda r: r.astype(str).str.contains("Kraftwerksstatus").any(), axis=1)][0]
    df = raw.loc[h + 1:].copy()
    df.columns = [str(c).replace("\n", " ") for c in raw.loc[h]]
    df = df.rename(columns={
        "MaStR-Nr. der Stromerzeugungseinheit": "mastr",
        "Anzeige-Name der Stromerzeugungseinheit": "name",
        "Kraftwerksstatus der Einheit": "status",
        "Energieträger": "fuel",
        "Technologie der Stromerzeugung": "tech",
        "Bundesland der Einheit": "state",
        "Nettonennleistung (elektrische Wirkleistung) in MW": "mw",
    })
    df = df[df.status.str.lower().str.contains("|".join(OUTSIDE_MARKET)) & df.fuel.isin(FUEL)]
    return df[["mastr", "name", "status", "fuel", "tech", "state", "mw"]].astype({"mw": float})


def main(fn: Path) -> None:
    units = read_list(fn)
    n = pypsa.Network(RES / "networks/backcast_2025.nc")
    g = n.generators[n.generators.bus.map(n.buses.country) == "DE"]
    cap = g.groupby(["bus", "carrier"]).p_nom.sum().sort_index()  # what is left to take

    ppl = pd.read_csv(RES / "powerplants.csv", index_col=0)
    ppl = ppl[ppl.Country == "DE"]
    by_mastr = {s: (r.bus, r.Technology) for _, r in ppl.iterrows()
                for s in re.findall(r"MASTR-(SEE\d+)", str(r.projectID))}

    buses = n.buses[n.buses.country == "DE"]
    nuts = gpd.read_file(RES / "nuts3_shapes.geojson")
    pts = gpd.GeoDataFrame(geometry=gpd.points_from_xy(buses.x, buses.y), index=buses.index, crs=4326)
    bus_state = gpd.sjoin_nearest(pts.to_crs(3035), nuts.to_crs(3035)[["level1", "geometry"]]).level1
    bus_state = bus_state[~bus_state.index.duplicated()]

    rows = []

    def take(bus, carriers, mw):
        for c in carriers:
            k = (bus, c)
            t = min(mw, cap.get(k, 0.0))
            if t > 0:
                cap[k] -= t
                rows.append((bus, c, t))
                mw -= t
        return mw

    for u in units.sort_values("mw", ascending=False).itertuples():
        carriers = FUEL[u.fuel]
        if u.fuel == "Erdgas":  # open-cycle turbines first to OCGT
            if "ohne Abhitzekessel" in str(u.tech):
                carriers = ["OCGT", "CCGT"]
        left = u.mw
        bus, _ = by_mastr.get(u.mastr, (None, None))
        if bus is not None:
            left = take(bus, carriers, left)
        if left > 1e-6:  # unmatched, or more than the node has: spread over the state
            in_state = bus_state.index[bus_state == STATE_NUTS1[u.state]]
            avail = cap[cap.index.get_level_values(0).isin(in_state)
                        & cap.index.get_level_values(1).isin(carriers)]
            if avail.sum() > 0:
                share = avail / avail.sum()
                for (b, c), s in share.items():
                    t = min(left * s, cap[(b, c)])
                    cap[(b, c)] -= t
                    rows.append((b, c, t))
                left -= min(left, avail.sum())
        if left > 1e-6:
            print(f"  {u.name} ({u.state}): {left:.0f} MW not placed")

    out = pd.DataFrame(rows, columns=["bus", "carrier", "p_nom_mw"]).groupby(["bus", "carrier"]).sum()
    out.round(1).to_csv(OUT)
    tot = units.groupby("fuel").mw.sum() / 1e3
    print("Outside the market per BNetzA, GW:\n", tot.round(2))
    print("Placed in the model, GW:\n", out.groupby("carrier").p_nom_mw.sum().div(1e3).round(2))
    print("wrote", OUT)


if __name__ == "__main__":
    main(Path(sys.argv[1]))

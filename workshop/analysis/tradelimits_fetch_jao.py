"""
Fetch the day-ahead trade limits of the DE-LU bidding zone, as published
BEFORE each day-ahead auction, for the solved windows of the backcast weeks.

Writes data/backcast/tradelimits_2025.csv: hourly, UTC, MW, one column per
border and direction ("DE_AT" = export from DE-LU to AT), plus the Core net
position range of DE-LU ("netpos_min_DE", "netpos_max_DE").

Sources and columns kept (everything else in the responses is dropped):

1. JAO Publication Tool, Core CCR (flow-based), final domain published D-1
   before the SDAC auction:
   - https://publicationtool.jao.eu/core/api/data/maxExchanges
     columns border_DE_{AT,BE,CZ,FR,NL,PL} and border_{AT,..}_DE (maxBex).
   - https://publicationtool.jao.eu/core/api/data/maxNetPos
     columns minDE, maxDE (vertices of the final flow-based domain).
2. JAO Publication Tool, Nordic CCR (flow-based with advanced hybrid coupling
   of the borders to DE), final domain published D-1:
   - https://publicationtool.jao.eu/nordic/api/data/maxExchanges
     columns border_DE_DK1, border_DK1_DE, border_DE_DK2, border_DK2_DE
     (also kept for information, unused by the model: DE-NO2, DE-SE4).
3. DE-CH: JAO publishes the CH-DE explicit auctions only behind an API key, and
   Swissgrid keeps only the current year's D-2 NTC files online. As an ex-ante
   proxy, the monthly median of Swissgrid's D-2 NTC values of 2026
   (https://www.swissgrid.ch/en/home/customers/topics/congestion-mgmt/ntc/d-2-ntc.html,
   NTC-YYYYMMDD.xml, series DE_to_CH and CH_to_DE) is used for the same
   calendar month of 2025. These are capacities, not outcomes.

Not requested and not used, for any week (the test week included): realised
net positions (core/api/data/netPos), scheduled exchanges, flows, shadow
prices, price spreads, auction results, and any price series.

Run: pixi run python workshop/analysis/tradelimits_fetch_jao.py
"""

import re
import time
from pathlib import Path

import pandas as pd
import requests

OUT = Path(__file__).parents[2] / "data/backcast/tradelimits_2025.csv"
JAO = "https://publicationtool.jao.eu"
# solved windows incl. lead-in days, padded by one day each side (UTC)
WINDOWS = [("2025-01-03", "2025-01-14"), ("2025-06-20", "2025-07-01"), ("2025-09-12", "2025-09-23")]
CORE = ["AT", "BE", "CZ", "FR", "NL", "PL"]
NORDIC = ["DK1", "DK2", "NO2", "SE4"]


def jao(region: str, endpoint: str, day: pd.Timestamp) -> pd.DataFrame:
    url = f"{JAO}/{region}/api/data/{endpoint}"
    params = {"FromUtc": f"{day:%Y-%m-%d}T00:00:00.000Z",
              "ToUtc": f"{day + pd.Timedelta(days=1):%Y-%m-%d}T00:00:00.000Z"}
    for attempt in range(5):
        r = requests.get(url, params=params, timeout=60)
        if r.ok:
            break
        time.sleep(2 + 3 * attempt)
    r.raise_for_status()
    df = pd.DataFrame(r.json()["data"])
    df.index = pd.to_datetime(df.pop("dateTimeUtc")).dt.tz_localize(None)
    return df


def fetch_jao() -> pd.DataFrame:
    frames = []
    for start, end in WINDOWS:
        for day in pd.date_range(start, end, freq="D", inclusive="left"):
            mx = jao("core", "maxExchanges", day)
            core = pd.DataFrame(
                {f"DE_{c}": mx[f"border_DE_{c}"] for c in CORE}
                | {f"{c}_DE": mx[f"border_{c}_DE"] for c in CORE}
            )
            npos = jao("core", "maxNetPos", day)[["minDE", "maxDE"]]
            npos.columns = ["netpos_min_DE", "netpos_max_DE"]
            nx = jao("nordic", "maxExchanges", day)
            nordic = pd.DataFrame(
                {f"DE_{c}": nx[f"border_DE_{c}"] for c in NORDIC}
                | {f"{c}_DE": nx[f"border_{c}_DE"] for c in NORDIC}
            )
            frames.append(pd.concat([core, npos, nordic], axis=1))
            print(day.date(), flush=True)
    return pd.concat(frames).sort_index()


def fetch_swissgrid_monthly() -> pd.DataFrame:
    """Monthly median of Swissgrid's 2026 D-2 NTC, DE->CH and CH->DE."""
    page = "https://www.swissgrid.ch/en/home/customers/topics/congestion-mgmt/ntc/d-2-ntc.html"
    headers = {"User-Agent": "Mozilla/5.0"}
    html = requests.get(page, headers=headers, timeout=60).text
    links = sorted(set(re.findall(r'href="([^"]*/NTC-2026\d{4}\.xml)"', html)))
    rows = []
    for link in links:
        url = link if link.startswith("http") else "https://www.swissgrid.ch" + link
        xml = requests.get(url, headers=headers, timeout=60).text
        month = int(re.search(r"NTC-2026(\d\d)", link).group(1))
        for ts in re.findall(r"<CapacityTimeSeries>(.*?)</CapacityTimeSeries>", xml, re.S):
            name = re.search(r'TimeSeriesIdentification v="([^"]*)"', ts).group(1)
            if name in ("DE_to_CH", "CH_to_DE"):
                for q in re.findall(r'<Qty v="([^"]*)"', ts):
                    if q.replace(".", "").isdigit():  # skip 'n.y.d.' (not yet determined)
                        rows.append((month, name, float(q)))
    df = pd.DataFrame(rows, columns=["month", "series", "mw"])
    print(f"Swissgrid: {len(links)} daily files of 2026")
    med = df.groupby(["month", "series"]).mw.median().unstack()
    return med.rename(columns={"DE_to_CH": "DE_CH", "CH_to_DE": "CH_DE"})


if __name__ == "__main__":
    df = fetch_jao()
    ch = fetch_swissgrid_monthly()
    for col in ["DE_CH", "CH_DE"]:
        df[col] = ch[col].reindex(df.index.month).values
    df.index.name = "time_utc"
    df.round(0).to_csv(OUT)
    print(df.describe().T.round(0))

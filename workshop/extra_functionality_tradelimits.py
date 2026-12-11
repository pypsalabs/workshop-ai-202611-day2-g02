"""
Day-ahead trade limits of the DE-LU bidding zone, in both runs (market and grid).

For every neighbour zone X and every hour, the summed flow on all model
branches (AC lines and DC links) between the DE-LU zone and X is limited to
the capacity published before the day-ahead auction:

    sum export DE-LU -> X  <=  limit[DE_X]      and   >= -limit[X_DE]

Core borders (AT, BE, CZ, FR, NL, PL) use maxBex of the final flow-based
domain; in addition the Core net position of DE-LU (sum over the Core
borders) stays within [minDE, maxDE] of the final domain. DK1/DK2 use the
Nordic maxBex (DK buses east of 11 deg E are DK2), CH a proxy NTC.
Data: data/backcast/tradelimits_2025.csv (workshop/analysis/tradelimits_fetch_jao.py).

Applied in both runs: TSOs redispatch around a market schedule that already
respected these limits, and cross-border countertrade is small, so the grid
run keeps the same exchange limits and adds only the internal line limits.
"""

import importlib.util
from pathlib import Path

import pandas as pd
import xarray as xr

ROOT = Path(__file__).parents[1]
DATA = ROOT / "data/backcast/tradelimits_2025.csv"
ZONE = ["DE", "LU"]
CORE = ["AT", "BE", "CZ", "FR", "NL", "PL"]
VARIANTS = ["grid", "market"]

_spec = importlib.util.spec_from_file_location("cef_shared", ROOT / "data/custom_extra_functionality.py")
_shared = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_shared)


def bus_zone(n) -> pd.Series:
    z = n.buses.country.copy()
    z[z.isin(ZONE)] = "DE"
    dk = n.buses.country == "DK"
    z[dk] = "DK1"
    z[dk & (n.buses.x >= 11.0)] = "DK2"
    z[z == "NO"] = "NO2"
    z[z == "SE"] = "SE4"
    return z


def border_export(n, m, neighbour: str):
    """Linear expression per snapshot: flow DE-LU -> neighbour summed over branches, or None."""
    z = bus_zone(n)
    terms = []
    for comp, var in (("Line", "Line-s"), ("Link", "Link-p")):
        df = n.static(comp)
        if df.empty or var not in m.variables:
            continue
        z0, z1 = z.reindex(df.bus0).values, z.reindex(df.bus1).values
        sign = pd.Series(0.0, index=df.index)
        sign[(z0 == "DE") & (z1 == neighbour)] = 1.0
        sign[(z0 == neighbour) & (z1 == "DE")] = -1.0
        sign = sign[sign != 0]
        if sign.empty:
            continue
        v = m[var]
        dim = [d for d in v.dims if d != "snapshot"][0]
        coeff = xr.DataArray(sign.values, coords={dim: sign.index.values}, dims=dim)
        terms.append((v.sel({dim: sign.index.values}) * coeff).sum(dim))
    if not terms:
        return None
    expr = terms[0]
    for t in terms[1:]:
        expr = expr + t
    return expr


def custom_extra_functionality(n, snapshots, snakemake):
    _shared.custom_extra_functionality(n, snapshots, snakemake)
    if snakemake is not None and snakemake.wildcards.variant not in VARIANTS:
        return
    m = n.model
    lim = pd.read_csv(DATA, index_col=0, parse_dates=True).reindex(snapshots)
    if lim.isna().any().any():
        missing = lim.index[lim.isna().any(axis=1)]
        raise ValueError(f"Trade limits missing for {len(missing)} snapshots, first {missing[0]}")
    lim.index.name = "snapshot"

    def da(col):
        return xr.DataArray(lim[col].values, coords={"snapshot": snapshots}, dims="snapshot")

    neighbours = sorted({c.split("_")[1] for c in lim.columns if c.startswith("DE_")})
    core = None
    for x in neighbours:
        e = border_export(n, m, x)
        if e is None:
            continue
        m.add_constraints(e <= da(f"DE_{x}"), name=f"tradelimit-export-DE-{x}")
        m.add_constraints(e >= -da(f"{x}_DE"), name=f"tradelimit-import-DE-{x}")
        if x in CORE:
            core = e if core is None else core + e
        print(f"Trade limit DE-LU <-> {x}", flush=True)
    if core is not None:
        m.add_constraints(core <= da("netpos_max_DE"), name="tradelimit-netpos-max-DE")
        m.add_constraints(core >= da("netpos_min_DE"), name="tradelimit-netpos-min-DE")

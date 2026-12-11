# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Cut one week out of the 2025 network and solve its dispatch.

The week (wildcard ``week``, the date of its Monday) runs Monday to Sunday in
local time. A few lead-in days are solved in front of it so that storage
levels at the start of the week are not arbitrary; they are not scored.

Two variants (wildcard ``variant``):

``grid``
    The network as built, with every line limit.
``market``
    The same network, but the countries in ``backcast: price_zone`` are merged
    into one price zone: all lines inside the zone are replaced by links of
    unlimited capacity. This is what the day-ahead market sees.

Before the solve, ``calibrate(n, variant, config)`` from the file named in
``backcast: calibration`` is applied (default ``workshop/calibration.py``).
This is where groups put their changes to the network.

Nothing is built or expanded. Annual constraints (such as a CO2 cap) are
dropped because they have no meaning for a single week; CO2 is priced through
marginal costs instead. Storage is cyclic over the solved window.
"""

import importlib.util
import logging
from pathlib import Path

import pandas as pd
import pypsa

from scripts._helpers import configure_logging, set_scenario_config
from scripts.backcast.common import week_window
from scripts.cluster_network import copperplate_buses

logger = logging.getLogger(__name__)


def cut_week(n: pypsa.Network, week: str, lead_in_days: int, timezone: str) -> None:
    """Keep only the snapshots of the week and its lead-in days."""
    start, _, end = week_window(week, lead_in_days, timezone)
    sns = n.snapshots[(n.snapshots >= start) & (n.snapshots < end)]
    expected = int((end - start) / (n.snapshots[1] - n.snapshots[0]))
    if len(sns) != expected:
        raise ValueError(
            f"Week {week} needs {expected} snapshots from {start} to {end}, "
            f"but the network has only {len(sns)} of them."
        )
    n.set_snapshots(sns)
    n.snapshot_weightings.loc[:, :] = 1.0


def prepare_dispatch(n: pypsa.Network, load_shedding_cost: float) -> None:
    """Dispatch-only set-up for a short window."""
    # no investment
    for c, attr in (
        ("Generator", "p_nom"),
        ("StorageUnit", "p_nom"),
        ("Link", "p_nom"),
        ("Line", "s_nom"),
        ("Store", "e_nom"),
    ):
        df = n.static(c)
        if df[f"{attr}_extendable"].any():
            raise ValueError(f"{c} has extendable units; run adjust_fleet on a frozen network.")

    # annual limits do not apply to one week
    n.remove("GlobalConstraint", n.global_constraints.index)

    # storage ends the window where it started
    n.storage_units["cyclic_state_of_charge"] = True
    n.stores["e_cyclic"] = True

    # keeps every hour feasible; shows up as a price spike if used
    buses = n.loads.bus.unique()
    if "load shedding" not in n.carriers.index:
        n.add("Carrier", "load shedding", color="#dd2e23", nice_name="Load shedding")
    n.add(
        "Generator",
        buses,
        suffix=" load shedding",
        bus=buses,
        carrier="load shedding",
        p_nom=1e6,
        marginal_cost=load_shedding_cost,
    )


def drop_unused(n: pypsa.Network) -> None:
    """Remove components without capacity; they only enlarge the problem."""
    for c, attr in (("Generator", "p_nom"), ("Link", "p_nom"), ("Store", "e_nom")):
        df = n.static(c)
        unused = df.index[df[attr] == 0]
        n.remove(c, unused)
        logger.info(f"Dropped {len(unused)} {c} components without capacity.")
    empty = n.buses.index.difference(
        pd.concat(
            [n.static(c)[col] for c in n.one_port_components for col in ["bus"]]
            + [n.static(c)[col] for c in n.branch_components for col in ["bus0", "bus1"]]
        )
    )
    n.remove("Bus", empty)


def merge_price_zone(n: pypsa.Network, countries: list[str]) -> None:
    """Replace all lines inside the zone by unlimited links (one price zone)."""
    buses = n.buses.index[n.buses.country.isin(countries) & (n.buses.carrier == "AC")]
    lines_before = len(n.lines)
    copperplate_buses(n, [list(buses)])
    logger.info(
        f"Merged {len(buses)} buses of {countries} into one price zone; "
        f"{lines_before - len(n.lines)} lines replaced."
    )


def load_function(path: str, name: str):
    """Load the function `name` from the Python file at `path`."""
    spec = importlib.util.spec_from_file_location(Path(path).stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, name)


if __name__ == "__main__":
    if "snakemake" not in globals():
        from scripts._helpers import mock_snakemake

        snakemake = mock_snakemake("solve_week", week="2025-01-06", variant="grid")
    configure_logging(snakemake)
    set_scenario_config(snakemake)

    params = snakemake.params
    solving = params.solving
    week, variant = snakemake.wildcards.week, snakemake.wildcards.variant

    n = pypsa.Network(snakemake.input.network)
    cut_week(n, week, params.lead_in_days, params.timezone)
    prepare_dispatch(n, params.load_shedding_cost)
    if snakemake.input.calibration:
        calibrate = load_function(snakemake.input.calibration, "calibrate")
        calibrate(n, variant, snakemake.config)
    drop_unused(n)
    if variant == "market":
        merge_price_zone(n, params.price_zone)

    hook = (
        load_function(
            snakemake.input.custom_extra_functionality, "custom_extra_functionality"
        )
        if snakemake.input.custom_extra_functionality
        else None
    )

    def extra_functionality(n, snapshots):
        if hook is not None:
            hook(n, snapshots, snakemake)

    solver_name = solving["solver"]["name"]
    solver_options = solving["solver_options"][solving["solver"]["options"]]
    # relax the commitment of committable generators to continuous status
    # (default False: without committable generators this changes nothing)
    linearized_uc = snakemake.config["backcast"].get("linearized_unit_commitment", False)
    status, condition = n.optimize(
        solver_name=solver_name,
        extra_functionality=extra_functionality,
        transmission_losses=solving["options"]["transmission_losses"],
        linearized_unit_commitment=linearized_uc,
        solver_options=solver_options,
        log_fn=snakemake.log.solver,
    )
    if status != "ok" or condition != "optimal":
        raise RuntimeError(f"Week {week} ({variant}) did not solve: {status}, {condition}")

    n.meta = dict(n.meta, backcast=dict(week=week, variant=variant))
    n.export_to_netcdf(snakemake.output.network)

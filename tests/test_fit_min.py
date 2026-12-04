"""ADR-0018, Part 1: room for a larger frame. A frame fits an account only if
a frame of max(its size, ``fit_min``) bytes would fit it; it is then charged
by its own size."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from smolpy import Cells, Frames, Network, backends
from smolpy.lang.interpreter import interpret_to_scenario
from smolpy.model import Scenario, SwitchNode
from smolpy.model.validate import ScenarioError

from .equivalence.scenarios import FIT_MIN, fit_min

CELL = 256
LARGEST = 1_518  # 6 cells of 256 B


def _engines() -> list[str]:
    return [
        name
        for name in backends.installed()
        if "fit_min" in backends.REGISTRY[name].capabilities().features
    ]


ENGINES = _engines()


def _without(scenario: Scenario) -> Scenario:
    """The same scenario with no fit_min."""
    nodes = tuple(
        dataclasses.replace(n, fit_min=None) if isinstance(n, SwitchNode) else n
        for n in scenario.nodes
    )
    return dataclasses.replace(scenario, nodes=nodes)


# --- the model ---


def test_it_is_a_switch_parameter_in_bytes() -> None:
    sw = Network("t").switch("sw", ports=3, cell=CELL, buffer=Cells(64), fit_min=LARGEST)
    assert sw.to_spec().fit_min == LARGEST
    assert Network("t").switch("sw", ports=2).to_spec().fit_min is None


def test_smol_spells_it(tmp_path: Path) -> None:
    path = tmp_path / "t.smol"
    path.write_text(
        'network "t" {\n'
        "    switch sw ports=5 cell=256 buffer=64cells fit_min=1518\n"
        "    switch sw2 ports=2 buffer=16kB fit_min=1.5kB\n"
        "    simulate duration=10\n}\n"
    )
    nodes = interpret_to_scenario(path).nodes
    assert [n.fit_min for n in nodes if isinstance(n, SwitchNode)] == [1_518, 1_500]


def test_it_is_written_only_when_set() -> None:
    def scenario(**kwargs) -> Scenario:
        net = Network("t")
        net.switch("sw", ports=2, cell=CELL, buffer=Cells(64), **kwargs)
        return net.to_scenario(duration=1)

    assert "fit_min" not in scenario().to_json()
    with_it = scenario(fit_min=LARGEST)
    assert '"fit_min": 1518' in with_it.to_json()
    assert Scenario.from_json(with_it.to_json()) == with_it


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"cell": CELL, "buffer": Cells(64), "fit_min": 0}, "fit_min must be a whole number"),
        ({"cell": CELL, "buffer": Cells(64), "fit_min": -6}, "fit_min must be a whole number"),
        ({"cell": CELL, "buffer": Cells(64), "fit_min": 1518.5}, "fit_min must be a whole number"),
        ({"cell": CELL, "buffer": Cells(64), "fit_min": True}, "fit_min must be a whole number"),
        ({"fit_min": LARGEST}, "fit_min needs a limit"),
        ({"buffer": Frames(10), "fit_min": LARGEST}, "changes nothing on limits in frames"),
        (
            {"pool": Frames(40), "ingress_buffer": Frames(10), "fit_min": LARGEST},
            "changes nothing on limits in frames",
        ),
    ],
)
def test_the_value_is_validated(kwargs: dict, message: str) -> None:
    with pytest.raises(ScenarioError, match=message):
        Network("t").switch("sw", ports=3, **kwargs)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"buffer": 16_000},
        {"cell": CELL, "pool": Cells(64)},
        {"cell": CELL, "ingress_buffer": Cells(20)},
        {"cell": CELL, "buffer": Frames(10), "pool": Cells(64)},  # one limit in cells is enough
        {"cell": CELL, "buffer": Cells(256), "resume": Cells(128)},
    ],
)
def test_valid_switches(kwargs: dict) -> None:
    Network("t").switch("sw", ports=3, fit_min=LARGEST, **kwargs)


def test_a_backend_without_the_feature_rejects_it(monkeypatch: pytest.MonkeyPatch) -> None:
    caps = backends.REGISTRY["simpy"].capabilities()
    reduced = dataclasses.replace(caps, features=caps.features - {"fit_min"})
    monkeypatch.setattr(backends.SimPyBackend, "capabilities", lambda self: reduced)
    with pytest.raises(ScenarioError, match="room for a larger frame"):
        backends.check(FIT_MIN["fit-min-egress"](), "simpy")
    backends.check(_without(FIT_MIN["fit-min-egress"]()), "simpy")


def test_ns3_lowers_it_at_the_end_of_the_switch_line() -> None:
    from smolpy import ns3

    def line(**kwargs) -> str:
        net = Network("t")
        net.switch("sw", ports=2, cell=CELL, buffer=Cells(64), **kwargs)
        text, _ = ns3.lower(net.to_scenario(duration=1))
        assert text.splitlines()[0] == "smol-ns3 10"
        return next(x for x in text.splitlines() if x.startswith("switch "))

    assert line() == "switch 256 64 c -1 0 b -1 0 0 0 0 0 0 0 0 0"
    assert line(fit_min=LARGEST) == "switch 256 64 c -1 0 b -1 0 0 0 0 0 0 0 0 1518"


# --- the rule, on SimPy's accounts ---


def _egress(limit: int = 64, unit: str = "cells", resume: int | None = None, fit=LARGEST):
    from smolpy.sim import engine

    return engine._Account(limit, unit, engine._Environment(), CELL, resume, fit_min=fit)


@pytest.mark.parametrize("free, admitted", [(5, False), (6, True)])
def test_a_one_cell_frame_needs_room_for_six(free: int, admitted: bool) -> None:
    """With cells of 256 B and fit_min=1518, a 1-cell frame needs 6 free."""
    account = _egress()
    account.held = 64 - free
    assert account.admit(64) is admitted
    if admitted:
        account.charge(64)
        assert account.held == 64 - free + 1  # it takes only its own cell


def test_a_frame_larger_than_fit_min_is_tested_by_its_own_size() -> None:
    account = _egress(fit=512)  # 2 cells
    account.held = 60
    assert account.fits(1_000)  # 4 cells, its own
    assert not account.fits(1_100)  # 5 cells


def test_in_bytes_the_room_is_fit_min_bytes() -> None:
    account = _egress(limit=4_000, unit="bytes")
    account.held = 4_000 - LARGEST
    assert account.fits(64)
    account.held += 1
    assert not account.fits(64)


def test_in_frames_it_changes_nothing() -> None:
    account = _egress(limit=10, unit="frames")
    account.held = 9
    assert account.fits(64)


def test_a_refusal_by_the_rule_enters_the_drop_state() -> None:
    """A drop decision with a resume level (ADR-0014) enters its state at a
    refusal by this rule, as at any other."""
    account = _egress(resume=32)
    account.held = 60  # 4 free: a 1-cell frame fits, a 6-cell one does not
    assert not account.admit(64)
    assert account.dropping
    account.release(28 * CELL)
    assert not account.dropping


def _ingress(pool: int = 64, reserve: int = 0, alpha: float | None = None, fit=LARGEST):
    """A switch's ingress accounts in cells of 256 B on a pool, built by
    hand; with *alpha*, a drop state counted net with no mark."""
    from smolpy.sim import engine

    env = engine._Environment()
    ingress = engine._Ingress({}, engine._Pool(pool, reserve, True))
    for port in range(2):
        ingress.accounts[port] = engine._Account(None, "cells", env, CELL, None, ingress, None, fit)
    if alpha is not None:
        ingress.state = engine._Account(None, "cells", env, switch=ingress, drain=8)
        ingress.net = True
        ingress.alpha = alpha
    return ingress


@pytest.mark.parametrize("free, admitted", [(5, False), (6, True)])
def test_the_pool_needs_room_for_six(free: int, admitted: bool) -> None:
    sw = _ingress()
    sw.accounts[0].charge((64 - free) * CELL)
    assert sw.accounts[1].fits(64) is admitted


def test_a_reserve_admits_by_the_larger_frame() -> None:
    """Within its reserve a port is admitted whatever the pool holds, if the
    larger frame is within it."""
    sw = _ingress(pool=10, reserve=8)
    sw.accounts[0].charge(18 * CELL)  # the pool is full
    sw.accounts[1].charge(2 * CELL)
    assert sw.accounts[1].fits(64)  # 2 + 6 <= 8
    sw.accounts[1].charge(1 * CELL)
    assert not sw.accounts[1].fits(64)  # 3 + 6 > 8, and no room in the pool


def test_the_threshold_is_tested_for_the_larger_frame() -> None:
    """α's bound, h + u <= R + α (P - use), with u the larger frame's."""
    sw = _ingress(pool=64, reserve=0, alpha=1.0)
    sw.accounts[0].charge(29 * CELL)  # use 29: bound 35, room 35 - 29 = 6
    assert sw.accounts[0].fits(64)
    sw.accounts[1].charge(1 * CELL)  # use 30: bound 34, room 4
    assert not sw.accounts[0].fits(64)
    plain = _ingress(pool=64, reserve=0, alpha=1.0, fit=None)
    plain.accounts[0].charge(29 * CELL)
    plain.accounts[1].charge(1 * CELL)
    assert plain.accounts[0].fits(64)


def test_in_the_switch_s_drop_state_the_reserve_admits_by_the_own_size() -> None:
    """ADR-0016's admission within a port's reserve is not a fit."""
    sw = _ingress(pool=10, reserve=4, alpha=1.0)
    sw.mark = None
    sw.state.dropping = True
    sw.accounts[0].charge(3 * CELL)
    assert sw.accounts[0].admit(64)  # 3 + 1 <= 4, though 3 + 6 > 4


def test_in_the_switch_s_drop_state_an_unmarked_port_needs_the_room() -> None:
    """ADR-0017's admission of an unmarked port is a fit: fit_min applies."""
    sw = _ingress(pool=64, reserve=0, alpha=4.0)
    sw.mark = 1_000
    sw.state.dropping = True
    sw.accounts[0].charge(60 * CELL)
    assert not sw.accounts[1].admit(64)  # 4 cells free
    assert sw.accounts[1].marked


# --- every engine ---


@pytest.mark.parametrize("engine_name", ENGINES)
@pytest.mark.parametrize("scope", ["egress", "pool"])
def test_with_every_frame_at_least_fit_min_nothing_changes(engine_name: str, scope: str) -> None:
    scenario = fit_min("identity", scope, sizes=(1_518, 1_518), rates=(500, 400))
    with_it = backends.run(scenario, engine_name)
    without = backends.run(_without(scenario), engine_name)
    assert with_it.metrics == without.metrics
    assert with_it.metrics[f"{'egress' if scope == 'egress' else 'ingress'}_drops_total:sw"][-1][1]


@pytest.mark.parametrize("engine_name", ENGINES)
@pytest.mark.parametrize("name", FIT_MIN)
def test_small_frames_lose_more_with_it(engine_name: str, name: str) -> None:
    def received(scenario: Scenario) -> float:
        return backends.run(scenario, engine_name).metrics["frames_received:sink"][-1][1]

    assert received(FIT_MIN[name]()) < received(_without(FIT_MIN[name]()))


# --- against the graft of the testbed's analysis ---


def _graft(monkeypatch: pytest.MonkeyPatch, size: int) -> None:
    """``stanowisko/model/smolpy_faza.py``: every account's fit tested for a
    frame of at least *size*, on SimPy without the parameter."""
    from smolpy.sim import engine

    fits = engine._Account.fits
    monkeypatch.setattr(engine._Account, "fits", lambda self, s: fits(self, max(s, size)))


@pytest.mark.parametrize("seed", [1, 2])
@pytest.mark.parametrize("payload", [82, 554])
def test_the_same_decisions_as_the_graft(
    seed: int, payload: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The XB005's scenario of ADR-0018 §3, a Pi of 1 518 B Poisson frames
    and one of smaller ones, polled with one request in flight."""
    from benchmarks import pool

    xb005 = {"cell": CELL, "buffer": Cells(64)}
    pis = [[(400, 1_518, "poisson")], [(1_200, payload + 46, "constant")]]
    built = pool.testbed(
        {**xb005, "fit_min": LARGEST}, pis, 2_000, seed, 10, 100, 4, True, pi_mbps=100
    )
    grafted = pool.testbed(xb005, pis, 2_000, seed, 10, 100, 4, True, pi_mbps=100)
    want = backends.get("simpy").run(built).metrics
    _graft(monkeypatch, LARGEST)
    assert backends.get("simpy").run(grafted).metrics == want

"""ADR-0018, Part 2: a random phase for periodic sources. A constant flow, a
poll or a publish with ``phase="random"`` starts φ ∈ [0, T) after its delay,
φ drawn from the run's seed and its source id alone."""

from __future__ import annotations

import dataclasses
import hashlib
import math
from pathlib import Path

import pytest

from smolpy import Cells, Network, backends
from smolpy.lang.interpreter import interpret_to_scenario
from smolpy.model import Flow, Poll, Publish, Scenario
from smolpy.model import timebase as tb
from smolpy.model.streams import phase_ns, source_ids, start_ns
from smolpy.model.validate import ScenarioError

from .equivalence import harness
from .equivalence.scenarios import fit_min


def _engines() -> list[str]:
    return [
        name
        for name in backends.installed()
        if "random_phase" in backends.REGISTRY[name].capabilities().features
    ]


ENGINES = _engines()


def _phased(scenario: Scenario, phase: str | None = "random") -> Scenario:
    """Every constant flow, poll and publish of *scenario* with *phase*."""
    traffic = tuple(
        dataclasses.replace(t, phase=phase)
        if isinstance(t, Poll | Publish) or (isinstance(t, Flow) and t.pattern == "constant")
        else t
        for t in scenario.traffic
    )
    return dataclasses.replace(scenario, traffic=traffic)


# --- the phase ---


def test_it_is_a_sha256_prefix_modulo_the_period() -> None:
    digest = hashlib.sha256(b"7:flow:a->b#0:phase").digest()
    period = tb.interval_ns(830)  # 1 204 819.27 ns, rounded to 1 204 819
    assert phase_ns(7, "flow:a->b#0", period) == int.from_bytes(digest[:8], "big") % 1_204_819


def test_the_values_pinned_for_every_engine() -> None:
    # the same values in rust/smol-engine/src/rng.rs
    assert phase_ns(42, "flow:a->b#0", tb.interval_ns(830)) == 20_447
    assert phase_ns(42, "poll:rx->pi#0", tb.interval_ns(10)) == 97_263_249
    assert phase_ns(42, "flow:a->b#0", tb.interval_ns(3)) == 192_574_390
    assert phase_ns(42, "flow:a->b#0", tb.exact(0.5)) == 0  # a period rounded to 0 ns


def test_it_lies_in_the_period_and_is_uniform_over_seeds() -> None:
    """A Kolmogorov-Smirnov test over 1 000 seeds, at the 5 % level."""
    period = tb.interval_ns(830)
    t = tb.round_ns(period)
    phases = sorted(phase_ns(seed, "flow:pi2->rx#0", period) / t for seed in range(1_000))
    assert 0 <= phases[0] and phases[-1] < 1
    n = len(phases)
    d = max(max((i + 1) / n - x, x - i / n) for i, x in enumerate(phases))
    assert d < 1.358 / math.sqrt(n), d


def test_the_start_is_the_delay_plus_the_phase() -> None:
    flow = Flow("a", "b", 830, 1_518, delay_ms=1.5)
    assert start_ns(flow, 3, "flow:a->b#0") == 1_500_000
    assert start_ns(dataclasses.replace(flow, phase="zero"), 3, "flow:a->b#0") == 1_500_000
    phased = dataclasses.replace(flow, phase="random")
    assert start_ns(phased, 3, "flow:a->b#0") == 1_500_000 + phase_ns(
        3, "flow:a->b#0", tb.interval_ns(830)
    )


def test_seeds_give_different_phases() -> None:
    poll = Poll("rx", "pi", 0, 4, rate=10, phase="random")
    starts = {start_ns(poll, seed, "poll:rx->pi#0") for seed in range(20)}
    assert len(starts) == 20 and max(starts) < 100_000_000


# --- the model ---


def _net() -> tuple[Network, object, object, object]:
    net = Network("t")
    sw = net.switch("sw", ports=4)
    a = net.adapter("a", ip="10.0.0.1")
    pi = net.modbus_slave("pi", ip="10.0.0.2", unit_id=1)
    broker = net.mqtt_broker("broker", ip="10.0.0.3")
    for node in (a, pi, broker):
        net.link(node, sw, speed=100, length=2)
    return net, a, pi, broker


def test_it_is_a_field_of_flows_polls_and_publishes() -> None:
    net, a, pi, broker = _net()
    a.sends(pi, rate=100, phase="random")
    a.polls(pi, register=0, count=4, rate=10, phase="random")
    a.publishes(broker, topic="t", rate=5, phase="zero")
    a.sends(pi, rate=100, pattern="poisson")
    phases = {
        (t.kind, getattr(t, "pattern", None)): t.phase for t in net.to_scenario(duration=1).traffic
    }  # type: ignore[union-attr]
    assert phases == {
        ("flow", "constant"): "random",
        ("flow", "poisson"): None,
        ("poll", None): "random",
        ("publish", None): "zero",
    }


def test_smol_spells_it(tmp_path: Path) -> None:
    path = tmp_path / "t.smol"
    path.write_text(
        'network "t" {\n'
        "    switch sw ports=4\n"
        "    adapter rx ip=10.0.0.1\n"
        "    modbus_slave pi ip=10.0.0.2 unit_id=1\n"
        "    mqtt_broker b ip=10.0.0.3\n"
        "    link rx -- sw speed=10 length=2\n"
        "    link pi -- sw speed=100 length=2\n"
        "    link b -- sw speed=100 length=2\n"
        "    flow pi -> rx rate=830 size=1518 pattern=constant phase=random\n"
        "    poll rx -> pi register=0 count=4 rate=10 outstanding=1 timeout=200 phase=random\n"
        "    publish rx -> b topic=t rate=2 phase=zero\n"
        "    simulate duration=10\n}\n"
    )
    traffic = interpret_to_scenario(path).traffic
    assert {t.kind: t.phase for t in traffic} == {  # type: ignore[union-attr]
        "flow": "random",
        "poll": "random",
        "publish": "zero",
    }


def test_it_is_written_only_when_set() -> None:
    net, a, pi, _ = _net()
    a.sends(pi, rate=100)
    assert '"phase"' not in net.to_scenario(duration=1).to_json()
    phased = _phased(net.to_scenario(duration=1))
    assert '"phase": "random"' in phased.to_json()
    assert Scenario.from_json(phased.to_json()) == phased


@pytest.mark.parametrize("pattern", ["poisson", "bursty", "batch"])
def test_a_random_pattern_has_no_phase(pattern: str) -> None:
    net, a, pi, _ = _net()
    with pytest.raises(ScenarioError, match="phase=random needs pattern 'constant'"):
        a.sends(pi, rate=100, pattern=pattern, phase="random")  # type: ignore[arg-type]
    a.sends(pi, rate=100, pattern=pattern, phase="zero")  # type: ignore[arg-type]


def test_an_unknown_phase_is_rejected() -> None:
    net, a, pi, _ = _net()
    with pytest.raises(ScenarioError, match="invalid phase 'late'"):
        a.polls(pi, register=0, count=4, rate=10, phase="late")  # type: ignore[arg-type]


def test_a_backend_without_the_feature_rejects_it(monkeypatch: pytest.MonkeyPatch) -> None:
    net, a, pi, _ = _net()
    a.polls(pi, register=0, count=4, rate=10, phase="zero")
    caps = backends.REGISTRY["simpy"].capabilities()
    reduced = dataclasses.replace(caps, features=caps.features - {"random_phase"})
    monkeypatch.setattr(backends.SimPyBackend, "capabilities", lambda self: reduced)
    with pytest.raises(ScenarioError, match="the phase of a periodic source"):
        backends.check(net.to_scenario(duration=1), "simpy")


def test_ns3_adds_it_to_the_delays() -> None:
    """The phase needs no field in ns-3's input: it is added to the delay of
    the flow, poll and publish lines."""
    from smolpy import ns3

    net, a, pi, broker = _net()
    a.sends(pi, rate=830, size=1_518, delay_ms=2)
    a.polls(pi, register=0, count=4, rate=10)
    a.publishes(broker, topic="t", rate=5)
    scenario = _phased(net.to_scenario(duration=1, seed=9))
    ids = source_ids(scenario)
    text, _ = ns3.lower(scenario)
    column = {"flow": 5, "poll": 4, "publish": 5}  # where each line has its delay
    delays = [
        int(f[column[f[0]]]) for f in (line.split() for line in text.splitlines()) if f[0] in column
    ]
    assert delays == [start_ns(t, 9, i) for t, i in zip(scenario.traffic, ids, strict=True)]
    assert delays[0] > 2_000_000 and delays[1] > 0 and delays[2] > 0


# --- the runs ---


@pytest.mark.parametrize("engine_name", ENGINES)
def test_phase_zero_is_the_same_run_as_no_field(engine_name: str) -> None:
    scenario = fit_min("phase-zero", "egress")
    assert (
        backends.run(_phased(scenario, "zero"), engine_name).metrics
        == backends.run(scenario, engine_name).metrics
    )


@pytest.mark.parametrize("engine_name", [e for e in ENGINES if e != harness.REFERENCE])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_every_engine_runs_the_same_phases(engine_name: str, seed: int) -> None:
    """Bit for bit on Ethernet frames, where the run depends on the seed
    through the phases only."""
    scenario = _phased(fit_min("phased", "egress")).with_run(seed=seed)
    mismatches = harness.compare_runs(
        harness.run_once(scenario, engine_name), harness.run_once(scenario, harness.REFERENCE)
    )
    assert not mismatches, "\n".join(map(str, mismatches))


@pytest.mark.parametrize("engine_name", [e for e in ENGINES if e not in ("simpy", "ns3")])
@pytest.mark.parametrize("seed", [1, 2])
def test_polls_with_a_phase_bit_for_bit(engine_name: str, seed: int) -> None:
    """Polls and publishes, on the engines without TCP (ns-3's differ by its
    transport, ADR-0004)."""
    scenario = _phased(_testbed_c830(1_000, "random", 2_000)).with_run(seed=seed)
    mismatches = harness.compare_runs(
        harness.run_once(scenario, engine_name), harness.run_once(scenario, harness.REFERENCE)
    )
    assert not mismatches, "\n".join(map(str, mismatches))


def test_the_seed_moves_the_run_through_the_phases() -> None:
    runs = [
        backends.run(_phased(fit_min("phased", "egress")).with_run(seed=s), "simpy").metrics
        for s in (1, 2, 3)
    ]
    assert runs[0] != runs[1] or runs[0] != runs[2]


def test_adding_a_source_changes_no_other_phase() -> None:
    net, a, pi, broker = _net()
    a.sends(pi, rate=830, phase="random")
    a.polls(pi, register=0, count=4, rate=10, phase="random")
    before = net.to_scenario(duration=1, seed=4)
    a.sends(pi, rate=500, phase="random")  # a second flow from a to pi
    a.publishes(broker, topic="t", rate=2, phase="random")
    after = net.to_scenario(duration=1, seed=4)

    def starts(scenario: Scenario) -> dict[str, int]:
        ids = source_ids(scenario)
        return {i: start_ns(t, 4, i) for t, i in zip(scenario.traffic, ids, strict=True)}  # type: ignore[arg-type]

    old, new = starts(before), starts(after)
    assert {k: new[k] for k in old} == old and len(new) == len(old) + 2


def test_the_draws_of_a_random_flow_are_unchanged() -> None:
    """The phase takes nothing from any stream: a Poisson flow sends the
    same frames whether a constant one beside it has a phase or not."""
    net = Network("draws")
    sw = net.switch("sw", ports=3)
    sink = net.adapter("sink", ip="10.0.0.9")
    cbr = net.adapter("cbr", ip="10.0.0.1")
    noisy = net.adapter("noisy", ip="10.0.0.2")
    for node in (sink, cbr, noisy):
        net.link(node, sw, speed=1_000, length=2)
    cbr.sends(sink, rate=1_000, size=200)
    noisy.sends(sink, rate=3_000, size=300, pattern="poisson")
    net.observe("frames_sent", on=noisy, every=1)
    scenario = net.to_scenario(duration=100, seed=5)
    plain = backends.run(scenario, "simpy").metrics["frames_sent:noisy"]
    phased = backends.run(_phased(scenario), "simpy").metrics["frames_sent:noisy"]
    assert plain == phased


# --- the testbed's locked phase (ADR-0018 §5) ---


def _testbed_c830(timeout_ms: float, phase: str, duration_ms: float = 10_000) -> Scenario:
    """``jeden/c830`` on the Phoenix: one Pi of 830/s CBR frames of 1 518 B
    into the receiver's 10 Mb/s port, both Pis and the Waveshare polled."""
    from benchmarks import pool

    phoenix = {"cell": 256, "buffer": Cells(256), "resume": Cells(128)}
    pis = [[], [(830, 1_518, "constant")]]
    return pool.testbed(
        phoenix,
        pis,
        duration_ms,
        1,
        10,
        100,
        4,
        True,
        pi_mbps=100,
        timeout_ms=timeout_ms,
        phase=phase,  # type: ignore[arg-type]
    )


def _lost(scenario: Scenario, seed: int) -> tuple[float, ...]:
    m = backends.run(scenario.with_run(seed=seed), "simpy").metrics
    return tuple(m[f"modbus_timeouts:pi{i}"][-1][1] for i in (1, 2))


def test_a_zero_phase_locks_the_polls_to_the_cycle() -> None:
    """With every source at phase 0, every seed is the same run."""
    locked = _testbed_c830(1_000, "zero")
    assert _lost(locked, 1) == _lost(locked, 2) == _lost(locked, 3)
    assert min(_lost(locked, 1)) > 0


def test_a_random_phase_unlocks_them() -> None:
    free = _testbed_c830(200, "random")
    assert len({_lost(free, s) for s in (1, 2, 3)}) > 1

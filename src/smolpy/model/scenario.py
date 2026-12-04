"""Execution-independent Scenario IR (ADR-0007).

A :class:`Scenario` is a complete, declarative description of one simulation:
nodes, links, traffic, observations and the run configuration. It is a plain
tree of frozen dataclasses: nodes are referenced by name, never by object, so
it has no cycles and serialises directly to versioned JSON.

Values keep the units users give: milliseconds, metres, Mb/s, bytes, frames
or messages per second. How they map to simulated time is defined by the
model semantics, not by any engine. Defaults are resolved when the scenario
is built (e.g. a MAC address derived from the IP is stored explicitly), but
quantities that follow from the model, such as wire frame sizes, are not
stored: every engine computes them from the same formulas.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

from smolpy.core.batch import BatchSpec

FORMAT = "smol-ir"
VERSION = 2  # 2: Ethernet frames on the wire (ADR-0010)

# Optional fields that are left out of the JSON while they hold their default,
# so that documents not using them read as before, in older readers too
# (ADR-0011: switch buffers; ADR-0012: one Modbus request in flight;
# ADR-0013: ingress accounts and limits in frames; ADR-0014: cells and
# resume levels).
_OMITTED_WHEN_UNSET = {
    "buffer_bytes",
    "buffer_frames",
    "ingress_buffer_bytes",
    "ingress_buffer_frames",
    # ADR-0014: cells and resume levels
    "cell_bytes",
    "buffer_cells",
    "ingress_buffer_cells",
    "buffer_resume",
    "ingress_buffer_resume",
    # ADR-0015: a shared pool, reserves and drains
    "pool_bytes",
    "pool_frames",
    "pool_cells",
    "ingress_reserve",
    "ingress_drain",
    # ADR-0016: the scope of the ingress drop state
    "ingress_drop",
    # ADR-0017: how the drain of the switch's drop state is counted
    "ingress_drain_count",
    # ADR-0017 Part 2: the protection of a light port
    "ingress_pool_count",
    "ingress_alpha",
    "ingress_mark",
    # ADR-0018: room for a larger frame, and a random phase
    "fit_min",
    "phase",
    "outstanding",
    "timeout_ms",
}

SwitchMode = Literal["store-and-forward", "cut-through"]
SwitchQoS = Literal["strict", "fifo"]
MacTableMode = Literal["learning", "topology"]
DropScope = Literal["port", "switch"]
DrainCount = Literal["freed", "net"]
PoolCount = Literal["excess", "total"]
Phase = Literal["zero", "random"]
TrafficPattern = Literal["constant", "poisson", "bursty", "batch"]
FrameSize = int | Literal["imix"]


# --- nodes ---


@dataclass(frozen=True)
class AdapterNode:
    """End station (NIC) that sources and sinks traffic."""

    kind: ClassVar[str] = "adapter"
    name: str
    ip: str
    mac: str


@dataclass(frozen=True)
class SwitchNode:
    """Layer-2 switch: per-port egress queues and a MAC table.

    Each port can have an egress account, of the frames queued on it
    (ADR-0011), and an ingress account, of the frames that entered on it and
    are still queued on any port (ADR-0013); the frame in transmission is in
    neither. A limit bounds an account in bytes, frames or cells of
    *cell_bytes* (ADR-0014), at most one per account; ``None`` everywhere is
    unbounded. A frame that does not fit is dropped. With a resume level, in
    its limit's unit, the account then drops every frame until a release
    brings it to that level (ADR-0014).

    A *pool* is shared by the ingress ports, for what each holds beyond its
    *ingress_reserve*; with *ingress_drain*, a port's drop state ends once
    the switch has freed that much since it began (ADR-0015). All of the
    ingress scope is in one unit. With *ingress_drop* ``"switch"`` the drop
    state belongs to the whole switch, and in it a frame is admitted only
    within its port's reserve (ADR-0016); ``None`` is ``"port"``. With
    *ingress_drain_count* ``"net"`` that state ends once the switch's ingress
    occupancy is the drain below its value at the entry, not once the switch
    has freed that much (ADR-0017); ``None`` is ``"freed"``.

    With the drain counted net, three more protect a light port (ADR-0017
    Part 2). *ingress_pool_count* ``"total"`` counts the pool's use as the
    switch's whole ingress occupancy less one reserve, not each port's excess
    over its reserve; ``None`` is ``"excess"``. *ingress_alpha* bounds what a
    port holds beyond its reserve by α times the pool's free room, its use
    taken before the frame. *ingress_mark* marks, at the entry of the state,
    the refused port and each port holding more than it, in the ingress
    unit; in the state a marked port is refused, and an unmarked one is
    admitted if its frame fits, or else marked.

    With *fit_min*, in bytes, a frame fits an account only if a frame of
    max(its size, *fit_min*) bytes would fit it: the cap, the reserve, the
    pool and α are tested for the larger frame, which is then charged by its
    own size (ADR-0018)."""

    kind: ClassVar[str] = "switch"
    name: str
    ports: int
    mode: SwitchMode = "store-and-forward"
    qos: SwitchQoS = "strict"
    mac_table: MacTableMode = "learning"
    buffer_bytes: int | None = None
    buffer_frames: int | None = None
    ingress_buffer_bytes: int | None = None
    ingress_buffer_frames: int | None = None
    cell_bytes: int | None = None
    buffer_cells: int | None = None
    ingress_buffer_cells: int | None = None
    buffer_resume: int | None = None
    ingress_buffer_resume: int | None = None
    pool_bytes: int | None = None
    pool_frames: int | None = None
    pool_cells: int | None = None
    ingress_reserve: int | None = None
    ingress_drain: int | None = None
    ingress_drop: DropScope | None = None
    ingress_drain_count: DrainCount | None = None
    ingress_pool_count: PoolCount | None = None
    ingress_alpha: float | None = None
    ingress_mark: int | None = None
    fit_min: int | None = None

    @property
    def bounded(self) -> bool:
        """Whether any account of the switch has a limit."""
        return (
            self.egress_limit is not None
            or self.ingress_limit is not None
            or self.pool_limit is not None
        )

    @property
    def pool_limit(self) -> tuple[int, LimitUnit] | None:
        return _limit(self.pool_bytes, self.pool_frames, self.pool_cells)

    @property
    def ingress_accounted(self) -> bool:
        """Whether the switch keeps ingress accounts: a limit or a pool."""
        return self.ingress_limit is not None or self.pool_limit is not None

    @property
    def ingress_unit(self) -> LimitUnit | None:
        """The unit of the ingress scope: its limit's, or its pool's."""
        limit = self.ingress_limit or self.pool_limit
        return None if limit is None else limit[1]

    @property
    def egress_limit(self) -> tuple[int, LimitUnit] | None:
        return _limit(self.buffer_bytes, self.buffer_frames, self.buffer_cells)

    @property
    def ingress_limit(self) -> tuple[int, LimitUnit] | None:
        return _limit(
            self.ingress_buffer_bytes, self.ingress_buffer_frames, self.ingress_buffer_cells
        )


LimitUnit = Literal["bytes", "frames", "cells"]


def _limit(
    in_bytes: int | None, in_frames: int | None, in_cells: int | None = None
) -> tuple[int, LimitUnit] | None:
    """A limit and its unit; validation allows at most one of the three."""
    if in_bytes is not None:
        return in_bytes, "bytes"
    if in_frames is not None:
        return in_frames, "frames"
    if in_cells is not None:
        return in_cells, "cells"
    return None


@dataclass(frozen=True)
class MqttBrokerNode:
    kind: ClassVar[str] = "mqtt_broker"
    name: str
    ip: str
    mac: str


@dataclass(frozen=True)
class ModbusSlaveNode:
    kind: ClassVar[str] = "modbus_slave"
    name: str
    ip: str
    mac: str
    unit_id: int


@dataclass(frozen=True)
class ProfinetDeviceNode:
    kind: ClassVar[str] = "profinet_device"
    name: str
    ip: str
    mac: str


NodeSpec = AdapterNode | SwitchNode | MqttBrokerNode | ModbusSlaveNode | ProfinetDeviceNode


# --- links ---


@dataclass(frozen=True)
class Link:
    """Cable between nodes *a* and *b*. Port numbers follow link order."""

    a: str
    b: str
    speed_mbps: float
    length_m: float
    duplex: bool = True


# --- traffic ---


@dataclass(frozen=True)
class Flow:
    """Raw Ethernet frames from *source* to *destination*, any two end
    stations (``sends``, ADR-0013).

    *rate* is the long-run average in frames/s, *size* bytes or ``"imix"``;
    *batch* is set only for ``pattern="batch"``. A ``constant`` flow with
    *phase* ``"random"`` starts a phase φ ∈ [0, T) after its delay, drawn
    from the run's seed and its source id (ADR-0018); ``None`` is ``"zero"``.
    """

    kind: ClassVar[str] = "flow"
    source: str
    destination: str
    rate: float
    size: FrameSize = 512
    pattern: TrafficPattern = "constant"
    delay_ms: float = 0.0
    batch: BatchSpec | None = None
    priority: int = 0
    phase: Phase | None = None


@dataclass(frozen=True)
class Publish:
    """MQTT PUBLISH messages to *broker* (``Adapter.publishes``); *rate* in msg/s.

    *phase* as a constant :class:`Flow`'s (ADR-0018)."""

    kind: ClassVar[str] = "publish"
    source: str
    broker: str
    topic: str
    rate: float = 1.0
    payload: int = 20
    qos: int = 0
    delay_ms: float = 0.0
    phase: Phase | None = None


@dataclass(frozen=True)
class Route:
    """Broker fan-out of *topic* to *subscribers* (``MQTTBroker.routes``)."""

    kind: ClassVar[str] = "route"
    broker: str
    topic: str
    subscribers: tuple[str, ...]


@dataclass(frozen=True)
class Poll:
    """Modbus TCP register reads of *slave* (``Adapter.polls``); *rate* in polls/s.

    *outstanding* is the number of requests the master keeps in flight: ``None``
    for any number (open loop) or 1, which skips a poll instant while a request
    is outstanding; *timeout_ms* is its response timeout, ``None`` for none
    (ADR-0012). *phase* as a constant :class:`Flow`'s (ADR-0018)."""

    kind: ClassVar[str] = "poll"
    source: str
    slave: str
    register: int
    count: int
    rate: float = 1.0
    delay_ms: float = 0.0
    outstanding: int | None = None
    timeout_ms: float | None = None
    phase: Phase | None = None


@dataclass(frozen=True)
class ProfinetAR:
    """PROFINET RT application relationship (``Adapter.controls``).

    *inputs* flow device -> controller, *outputs* controller -> device, both in
    bytes per frame; the watchdog is ``hold`` x ``cycle_ms``.
    """

    kind: ClassVar[str] = "profinet_ar"
    controller: str
    device: str
    cycle_ms: int
    inputs: int
    outputs: int
    hold: int = 3
    delay_ms: float = 0.0


TrafficSpec = Flow | Publish | Route | Poll | ProfinetAR


def traffic_owner(t: TrafficSpec) -> str:
    """The node that runs a traffic statement: the source, the PROFINET
    controller, or the broker of a route."""
    if isinstance(t, ProfinetAR):
        return t.controller
    if isinstance(t, Route):
        return t.broker
    return t.source


# --- observations and run ---


@dataclass(frozen=True)
class Observation:
    metric: str
    target: str
    every_ms: float


@dataclass(frozen=True)
class RunConfig:
    duration_ms: float
    seed: int = 42


@dataclass(frozen=True)
class Scenario:
    """A complete simulation scenario.

    Order is significant: *links* define port numbering, and *traffic* lists
    every source's statements in the order the source declared them.
    *run* is ``None`` for a scenario that only describes a network.
    """

    name: str
    nodes: tuple[NodeSpec, ...] = ()
    links: tuple[Link, ...] = ()
    traffic: tuple[TrafficSpec, ...] = ()
    observations: tuple[Observation, ...] = ()
    run: RunConfig | None = None

    def node(self, name: str) -> NodeSpec:
        for n in self.nodes:
            if n.name == name:
                return n
        raise KeyError(name)

    # --- sweep helpers (ADR-0009) ---
    #
    # Each returns a modified copy. A selection that matches nothing is an
    # error, so a misspelt name never gives a sweep in which nothing varies.
    # The changed values are validated when the scenario runs.

    def with_traffic(
        self, kind: str, where: Mapping[str, Any] | None = None, **changes: Any
    ) -> Scenario:
        """Change *changes* in every traffic statement of *kind* (``"flow"``,
        ``"publish"``, ``"route"``, ``"poll"`` or ``"profinet_ar"``) whose
        fields equal *where*, e.g.
        ``sc.with_traffic("poll", {"slave": "s1"}, rate=20)``.

        Random streams are identified by kind and ends (Model Semantics §6),
        so changing other fields keeps every source's stream: the scenarios
        of a sweep share their random draws as far as the model allows.
        """
        cls = _TRAFFIC_KINDS.get(kind)
        if cls is None:
            raise ValueError(
                f"unknown traffic kind {kind!r}, expected one of {', '.join(_TRAFFIC_KINDS)}"
            )
        where = dict(where or {})
        fields = {f.name for f in dataclasses.fields(cls)}
        for what, keys in (("where", where), ("changes", changes)):
            unknown = sorted(set(keys) - fields)
            if unknown:
                raise ValueError(
                    f"{kind} has no field {unknown[0]!r} (in {what});"
                    f" fields: {', '.join(sorted(fields))}"
                )
        if not changes:
            raise ValueError("with_traffic needs at least one field to change")
        matched = 0
        traffic = []
        for t in self.traffic:
            if isinstance(t, cls) and all(getattr(t, k) == v for k, v in where.items()):
                t = dataclasses.replace(t, **changes)
                matched += 1
            traffic.append(t)
        if not matched:
            present = [_describe(t) for t in self.traffic if isinstance(t, cls)]
            raise ValueError(
                f"no {kind} matches {where!r} in scenario {self.name!r}; "
                + (f"there are: {', '.join(present)}" if present else f"it has no {kind}")
            )
        return dataclasses.replace(self, traffic=tuple(traffic))

    def with_flow_rate(
        self, rate: float, *, source: str | None = None, destination: str | None = None
    ) -> Scenario:
        """Set the rate (frames/s) of every flow from *source* to
        *destination*; either end left out matches any node."""
        return self.with_traffic("flow", _where(source=source, destination=destination), rate=rate)

    def with_cycle(
        self, cycle_ms: int, *, controller: str | None = None, device: str | None = None
    ) -> Scenario:
        """Set the cycle time (ms) of every PROFINET AR between *controller*
        and *device*; either end left out matches any node."""
        return self.with_traffic(
            "profinet_ar", _where(controller=controller, device=device), cycle_ms=cycle_ms
        )

    def with_link_speed(
        self, speed_mbps: float, *, between: tuple[str, str] | None = None
    ) -> Scenario:
        """Set the speed (Mb/s) of the link *between* two nodes, in either
        order, or of every link."""
        ends = None if between is None else set(between)
        links, matched = [], 0
        for lk in self.links:
            if ends is None or {lk.a, lk.b} == ends:
                lk = dataclasses.replace(lk, speed_mbps=speed_mbps)
                matched += 1
            links.append(lk)
        if not matched:
            if between is None:
                raise ValueError(f"scenario {self.name!r} has no links")
            a, b = between
            raise ValueError(f"no link between {a!r} and {b!r} in scenario {self.name!r}")
        return dataclasses.replace(self, links=tuple(links))

    def with_run(self, duration_ms: float | None = None, seed: int | None = None) -> Scenario:
        """Set the run duration (ms) and/or seed; the other value is kept."""
        if duration_ms is None and seed is None:
            raise ValueError("with_run needs duration_ms or seed")
        if self.run is None:
            if duration_ms is None:
                raise ValueError(
                    f"scenario {self.name!r} has no run configuration; pass duration_ms"
                )
            run = RunConfig(duration_ms)
        else:
            run = self.run
        if duration_ms is not None:
            run = dataclasses.replace(run, duration_ms=duration_ms)
        if seed is not None:
            run = dataclasses.replace(run, seed=seed)
        return dataclasses.replace(self, run=run)

    # --- serialisation ---

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": FORMAT,
            "version": VERSION,
            "name": self.name,
            "nodes": [_encode(n) for n in self.nodes],
            "links": [_encode(lk) for lk in self.links],
            "traffic": [_encode(t) for t in self.traffic],
            "observations": [_encode(o) for o in self.observations],
            "run": None if self.run is None else _encode(self.run),
        }

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Scenario:
        if not isinstance(data, dict):
            raise ValueError("scenario must be a JSON object")
        if data.get("format") != FORMAT:
            raise ValueError(f"not a {FORMAT} document (format={data.get('format')!r})")
        if data.get("version") == 1:
            raise ValueError(
                f"{FORMAT} version 1 predates the Ethernet wire model (ADR-0010): frame sizes"
                " and link timing mean something else in version 2, so a version 1 scenario"
                " would give different results. Rebuild it from its Network or .smol file."
            )
        if data.get("version") != VERSION:
            raise ValueError(
                f"unsupported {FORMAT} version {data.get('version')!r}, expected {VERSION}"
            )
        body = {k: v for k, v in data.items() if k not in ("format", "version")}
        _check_keys("scenario", body, {f.name for f in dataclasses.fields(cls)})
        if "name" not in body:
            raise ValueError("scenario: missing field 'name'")
        run = body.get("run")
        return cls(
            name=body["name"],
            nodes=tuple(_decode_kind(n, _NODE_KINDS, "node") for n in body.get("nodes", [])),
            links=tuple(_decode(Link, lk, "link") for lk in body.get("links", [])),
            traffic=tuple(
                _decode_kind(t, _TRAFFIC_KINDS, "traffic") for t in body.get("traffic", [])
            ),
            observations=tuple(
                _decode(Observation, o, "observation") for o in body.get("observations", [])
            ),
            run=None if run is None else _decode(RunConfig, run, "run"),
        )

    @classmethod
    def from_json(cls, text: str) -> Scenario:
        return cls.from_dict(json.loads(text))


_NODE_KINDS: dict[str, type] = {
    c.kind: c
    for c in (
        AdapterNode,
        SwitchNode,
        MqttBrokerNode,
        ModbusSlaveNode,
        ProfinetDeviceNode,
    )
}
_TRAFFIC_KINDS: dict[str, type] = {c.kind: c for c in (Flow, Publish, Route, Poll, ProfinetAR)}


def _where(**ends: str | None) -> dict[str, str]:
    return {k: v for k, v in ends.items() if v is not None}


def _describe(t: TrafficSpec) -> str:
    if isinstance(t, ProfinetAR):
        return f"{t.controller} -> {t.device}"
    if isinstance(t, Route):
        return f"{t.broker} {t.topic}"
    if isinstance(t, Publish):
        return f"{t.source} -> {t.broker} {t.topic}"
    if isinstance(t, Poll):
        return f"{t.source} -> {t.slave}"
    return f"{t.source} -> {t.destination}"


def _encode(obj: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    kind = getattr(type(obj), "kind", None)
    if kind is not None:
        out["kind"] = kind
    for f in dataclasses.fields(obj):
        value = getattr(obj, f.name)
        if f.name in _OMITTED_WHEN_UNSET and value is None:
            continue
        if isinstance(value, BatchSpec):
            value = {"kind": value.kind, "param": value.param}
        elif isinstance(value, tuple):
            value = list(value)
        out[f.name] = value
    return out


def _decode_kind(data: Any, kinds: dict[str, type], what: str) -> Any:
    if not isinstance(data, dict):
        raise ValueError(f"{what}: expected an object, got {data!r}")
    kind = data.get("kind")
    cls = kinds.get(kind)  # type: ignore[arg-type]
    if cls is None:
        raise ValueError(f"{what}: unknown kind {kind!r}, expected one of {sorted(kinds)}")
    return _decode(cls, {k: v for k, v in data.items() if k != "kind"}, f"{what} {kind!r}")


def _decode(cls: type, data: Any, what: str) -> Any:
    if not isinstance(data, dict):
        raise ValueError(f"{what}: expected an object, got {data!r}")
    fields = {f.name: f for f in dataclasses.fields(cls)}
    _check_keys(what, data, set(fields))
    kwargs: dict[str, Any] = {}
    for name, value in data.items():
        if name == "batch" and value is not None:
            value = _decode_batch(value, what)
        elif isinstance(value, list):
            value = tuple(value)
        kwargs[name] = value
    missing = [
        n
        for n, f in fields.items()
        if n not in kwargs
        and f.default is dataclasses.MISSING
        and f.default_factory is dataclasses.MISSING
    ]
    if missing:
        raise ValueError(f"{what}: missing field(s) {', '.join(missing)}")
    return cls(**kwargs)


def _decode_batch(value: Any, what: str) -> BatchSpec:
    if not isinstance(value, dict) or set(value) != {"kind", "param"}:
        raise ValueError(f"{what}: batch must be an object with 'kind' and 'param'")
    if value["kind"] not in ("fixed", "geom", "pareto"):
        raise ValueError(f"{what}: unknown batch kind {value['kind']!r}")
    return BatchSpec(value["kind"], float(value["param"]))


def _check_keys(what: str, data: dict[str, Any], allowed: set[str]) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ValueError(f"{what}: unknown field(s) {', '.join(unknown)}")

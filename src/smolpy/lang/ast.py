from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class AdapterDecl:
    name: str
    ip: str
    mac: str | None
    line: int


@dataclass
class SwitchDecl:
    name: str
    ports: int
    mode: str
    line: int
    qos: str = "strict"
    mac_table: str = "learning"
    # bytes, or Frames; suffixes resolved by the transformer (ADR-0011, ADR-0013)
    buffer: Any = None
    ingress_buffer: Any = None
    cell: Any = None  # bytes (ADR-0014)
    resume: Any = None
    ingress_resume: Any = None
    pool: Any = None  # ADR-0015
    ingress_reserve: Any = None
    ingress_drain: Any = None
    ingress_drop: str | None = None  # port | switch (ADR-0016)
    ingress_drain_count: str | None = None  # freed | net (ADR-0017)
    ingress_pool_count: str | None = None  # excess | total (ADR-0017 Part 2)
    ingress_alpha: Any = None
    ingress_mark: Any = None
    fit_min: Any = None  # bytes (ADR-0018)


@dataclass
class MqttBrokerDecl:
    name: str
    ip: str
    line: int


@dataclass
class ModbusSlaveDecl:
    name: str
    ip: str
    unit_id: int
    line: int


@dataclass
class ProfinetDeviceDecl:
    name: str
    ip: str
    line: int


@dataclass
class LinkDecl:
    a: str
    b: str
    speed: float
    length: float
    line: int


@dataclass
class FlowDecl:
    src: str
    dst: str
    rate: float
    size: int | str
    pattern: str
    delay_ms: float
    line: int
    batch: str = "1"
    priority: int = 0
    phase: str | None = None  # zero | random (ADR-0018)


@dataclass
class PublishDecl:
    src: str
    broker: str
    topic: str
    rate: float
    payload: int
    qos: int
    delay_ms: float
    line: int
    phase: str | None = None


@dataclass
class RouteDecl:
    broker: str
    topic: str
    targets: list[str]
    line: int


@dataclass
class PollDecl:
    master: str
    slave: str
    register: int
    count: int
    rate: float
    delay_ms: float
    outstanding: int | float | str | None  # 1, or None for unlimited; validated later
    timeout_ms: int | float | str | None  # ms, or None for no timeout
    line: int
    phase: str | None = None


@dataclass
class ControlDecl:
    controller: str
    device: str
    cycle: int
    inputs: int
    outputs: int
    hold: int
    delay_ms: float
    line: int


@dataclass
class ObserveDecl:
    metric: str
    target: str
    every: float
    line: int


@dataclass
class SimulateDecl:
    duration: float
    mode: str
    line: int
    seed: int = 42
    runs: int = 1


Decl = (
    AdapterDecl
    | SwitchDecl
    | MqttBrokerDecl
    | ModbusSlaveDecl
    | ProfinetDeviceDecl
    | LinkDecl
    | FlowDecl
    | PublishDecl
    | RouteDecl
    | PollDecl
    | ControlDecl
    | ObserveDecl
    | SimulateDecl
)


@dataclass
class NetworkDecl:
    name: str
    declarations: list[Decl]
    line: int

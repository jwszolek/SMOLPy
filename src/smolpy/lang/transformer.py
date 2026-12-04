from __future__ import annotations

from importlib import resources
from typing import Any

from lark import Lark, Token, Transformer, UnexpectedInput, v_args
from lark.exceptions import VisitError

from smolpy.ethernet.switch import Cells, Frames
from smolpy.lang.ast import (
    AdapterDecl,
    ControlDecl,
    Decl,
    FlowDecl,
    LinkDecl,
    ModbusSlaveDecl,
    MqttBrokerDecl,
    NetworkDecl,
    ObserveDecl,
    PollDecl,
    ProfinetDeviceDecl,
    PublishDecl,
    RouteDecl,
    SimulateDecl,
    SwitchDecl,
)
from smolpy.lang.errors import SMOLSemanticError, SMOLSyntaxError

_SIMULATE_ARGS = ("duration", "mode", "seed", "runs")

_GRAMMAR = resources.files(__package__).joinpath("grammar.lark").read_text(encoding="utf-8")


def _coerce(raw: str) -> int | float | str:
    """Bare-word coercion: int, then float, then leave as string."""
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        pass
    return raw


_BYTE_SUFFIXES = {"kB": 10**3, "MB": 10**6, "KiB": 2**10, "MiB": 2**20}


def _bytes(raw: Any) -> Any:
    """A byte count with an optional suffix (``115kB``, ``112KiB``), as an int
    when it is a whole number of bytes. Anything else is returned as it is,
    for validation to reject with the scenario's own message."""
    if isinstance(raw, str):
        for suffix, factor in _BYTE_SUFFIXES.items():
            if raw.endswith(suffix):
                number = _coerce(raw[: -len(suffix)])
                if isinstance(number, (int, float)) and not isinstance(number, bool):
                    value = number * factor
                    return int(value) if value == int(value) else value
    if isinstance(raw, float) and raw == int(raw):
        return int(raw)
    return raw


_UNIT_SUFFIXES = (("frames", Frames), ("frame", Frames), ("cells", Cells), ("cell", Cells))


def _limit(raw: Any) -> Any:
    """A switch buffer limit or resume level (ADR-0011, ADR-0013, ADR-0014):
    ``<n>frames`` is in frames, a :class:`Frames`, and ``<n>cells`` in cells,
    a :class:`Cells`; anything else is bytes, as for :func:`_bytes`. A value
    that is neither is left for validation."""
    if isinstance(raw, str):
        for suffix, unit in _UNIT_SUFFIXES:
            if raw.endswith(suffix):
                number = _coerce(raw[: -len(suffix)])
                if isinstance(number, float) and number == int(number):
                    number = int(number)
                if isinstance(number, (int, float)) and not isinstance(number, bool):
                    return unit(number)  # type: ignore[arg-type]
                return raw
    return _bytes(raw)


def _outstanding(raw: Any) -> Any:
    """``outstanding=unlimited`` is ``None``; anything else is left for
    validation, which accepts only 1 (ADR-0012)."""
    return None if raw == "unlimited" else raw


def _ms(raw: Any) -> Any:
    """A time in ms as a float; anything else is left for validation."""
    return float(raw) if isinstance(raw, int) and not isinstance(raw, bool) else raw


def _phase(kw: dict[str, Any]) -> Any:
    """``phase=zero|random`` (ADR-0018); anything else is left for validation."""
    return str(kw["phase"]) if "phase" in kw else None


def _require(kwargs: dict[str, Any], key: str, *, file: str, line: int, stmt: str) -> Any:
    if key not in kwargs:
        raise SMOLSyntaxError(file, line, f"'{stmt}' is missing required argument '{key}'")
    return kwargs[key]


@v_args(meta=True)
class _SmolTransformer(Transformer):
    def __init__(self, file: str) -> None:
        super().__init__()
        self.file = file

    # --- terminals ---

    def WORD(self, tok: Token) -> int | float | str:
        return _coerce(str(tok))

    def STRING(self, tok: Token) -> str:
        return str(tok)[1:-1]

    # --- shared helper rules ---

    def value(self, meta: Any, children: list) -> Any:
        (v,) = children
        return v

    def node_list(self, meta: Any, children: list) -> list[str]:
        return [str(c) for c in children]

    def arg(self, meta: Any, children: list) -> tuple[str, Any]:
        key, value = children
        return (str(key), value)

    # --- statements ---

    def adapter_decl(self, meta: Any, children: list) -> AdapterDecl:
        name, *pairs = children
        kw = dict(pairs)
        return AdapterDecl(
            name=str(name),
            ip=str(_require(kw, "ip", file=self.file, line=meta.line, stmt="adapter")),
            mac=str(kw["mac"]) if "mac" in kw else None,
            line=meta.line,
        )

    def switch_decl(self, meta: Any, children: list) -> SwitchDecl:
        name, *pairs = children
        kw = dict(pairs)
        return SwitchDecl(
            name=str(name),
            ports=int(_require(kw, "ports", file=self.file, line=meta.line, stmt="switch")),
            mode=str(kw.get("mode", "store-and-forward")),
            line=meta.line,
            qos=str(kw.get("qos", "strict")),
            mac_table=str(kw.get("mac_table", "learning")),
            buffer=_limit(kw["buffer"]) if "buffer" in kw else None,
            ingress_buffer=_limit(kw["ingress_buffer"]) if "ingress_buffer" in kw else None,
            cell=_bytes(kw["cell"]) if "cell" in kw else None,
            resume=_limit(kw["resume"]) if "resume" in kw else None,
            ingress_resume=_limit(kw["ingress_resume"]) if "ingress_resume" in kw else None,
            pool=_limit(kw["pool"]) if "pool" in kw else None,
            ingress_reserve=_limit(kw["ingress_reserve"]) if "ingress_reserve" in kw else None,
            ingress_drain=_limit(kw["ingress_drain"]) if "ingress_drain" in kw else None,
            ingress_drop=str(kw["ingress_drop"]) if "ingress_drop" in kw else None,
            ingress_drain_count=(
                str(kw["ingress_drain_count"]) if "ingress_drain_count" in kw else None
            ),
            ingress_pool_count=(
                str(kw["ingress_pool_count"]) if "ingress_pool_count" in kw else None
            ),
            ingress_alpha=kw.get("ingress_alpha"),
            ingress_mark=_limit(kw["ingress_mark"]) if "ingress_mark" in kw else None,
            fit_min=_bytes(kw["fit_min"]) if "fit_min" in kw else None,
        )

    def mqtt_broker_decl(self, meta: Any, children: list) -> MqttBrokerDecl:
        name, *pairs = children
        kw = dict(pairs)
        return MqttBrokerDecl(
            name=str(name),
            ip=str(_require(kw, "ip", file=self.file, line=meta.line, stmt="mqtt_broker")),
            line=meta.line,
        )

    def modbus_slave_decl(self, meta: Any, children: list) -> ModbusSlaveDecl:
        name, *pairs = children
        kw = dict(pairs)
        return ModbusSlaveDecl(
            name=str(name),
            ip=str(_require(kw, "ip", file=self.file, line=meta.line, stmt="modbus_slave")),
            unit_id=int(
                _require(kw, "unit_id", file=self.file, line=meta.line, stmt="modbus_slave")
            ),
            line=meta.line,
        )

    def profinet_device_decl(self, meta: Any, children: list) -> ProfinetDeviceDecl:
        name, *pairs = children
        kw = dict(pairs)
        return ProfinetDeviceDecl(
            name=str(name),
            ip=str(_require(kw, "ip", file=self.file, line=meta.line, stmt="profinet_device")),
            line=meta.line,
        )

    def link_decl(self, meta: Any, children: list) -> LinkDecl:
        a, b, *pairs = children
        kw = dict(pairs)
        return LinkDecl(
            a=str(a),
            b=str(b),
            speed=float(_require(kw, "speed", file=self.file, line=meta.line, stmt="link")),
            length=float(_require(kw, "length", file=self.file, line=meta.line, stmt="link")),
            line=meta.line,
        )

    def flow_decl(self, meta: Any, children: list) -> FlowDecl:
        src, dst, *pairs = children
        kw = dict(pairs)
        size = kw.get("size", 512)
        return FlowDecl(
            src=str(src),
            dst=str(dst),
            rate=float(_require(kw, "rate", file=self.file, line=meta.line, stmt="flow")),
            size=size if isinstance(size, str) else int(size),
            pattern=str(kw.get("pattern", "constant")),
            delay_ms=float(kw.get("delay", 0.0)),
            line=meta.line,
            batch=str(kw.get("batch", "1")),
            priority=int(kw.get("priority", 0)),
            phase=_phase(kw),
        )

    def publish_decl(self, meta: Any, children: list) -> PublishDecl:
        src, broker, *pairs = children
        kw = dict(pairs)
        return PublishDecl(
            src=str(src),
            broker=str(broker),
            topic=str(_require(kw, "topic", file=self.file, line=meta.line, stmt="publish")),
            rate=float(kw.get("rate", 1.0)),
            payload=int(kw.get("payload", 20)),
            qos=int(kw.get("qos", 0)),
            delay_ms=float(kw.get("delay", 0.0)),
            line=meta.line,
            phase=_phase(kw),
        )

    def route_decl(self, meta: Any, children: list) -> RouteDecl:
        broker = children[0]
        targets = children[-1]
        pairs = children[1:-1]
        kw = dict(pairs)
        return RouteDecl(
            broker=str(broker),
            topic=str(_require(kw, "topic", file=self.file, line=meta.line, stmt="route")),
            targets=targets,
            line=meta.line,
        )

    def poll_decl(self, meta: Any, children: list) -> PollDecl:
        master, slave, *pairs = children
        kw = dict(pairs)
        return PollDecl(
            master=str(master),
            slave=str(slave),
            register=int(_require(kw, "register", file=self.file, line=meta.line, stmt="poll")),
            count=int(_require(kw, "count", file=self.file, line=meta.line, stmt="poll")),
            rate=float(kw.get("rate", 1.0)),
            delay_ms=float(kw.get("delay", 0.0)),
            outstanding=_outstanding(kw["outstanding"]) if "outstanding" in kw else None,
            timeout_ms=_ms(kw["timeout"]) if "timeout" in kw else None,
            line=meta.line,
            phase=_phase(kw),
        )

    def control_decl(self, meta: Any, children: list) -> ControlDecl:
        controller, device, *pairs = children
        kw = dict(pairs)

        def req(key: str) -> Any:
            return _require(kw, key, file=self.file, line=meta.line, stmt="control")

        return ControlDecl(
            controller=str(controller),
            device=str(device),
            cycle=int(req("cycle")),
            inputs=int(req("inputs")),
            outputs=int(req("outputs")),
            hold=int(kw.get("hold", 3)),
            delay_ms=float(kw.get("delay", 0.0)),
            line=meta.line,
        )

    def observe_decl(self, meta: Any, children: list) -> ObserveDecl:
        metric, target, *pairs = children
        kw = dict(pairs)
        return ObserveDecl(
            metric=str(metric),
            target=str(target),
            every=float(_require(kw, "every", file=self.file, line=meta.line, stmt="observe")),
            line=meta.line,
        )

    def simulate_decl(self, meta: Any, children: list) -> SimulateDecl:
        kw = dict(children)
        # A misspelt argument would otherwise be dropped, e.g. run=30 giving one run.
        unknown = sorted(set(kw) - set(_SIMULATE_ARGS))
        if unknown:
            raise SMOLSyntaxError(
                self.file,
                meta.line,
                f"'simulate' has no argument '{unknown[0]}'; expected {', '.join(_SIMULATE_ARGS)}",
            )
        runs = kw.get("runs", 1)
        if not isinstance(runs, int) or runs < 1:
            raise SMOLSemanticError(
                self.file, meta.line, f"runs must be a positive integer, got {runs!r}"
            )
        return SimulateDecl(
            duration=float(
                _require(kw, "duration", file=self.file, line=meta.line, stmt="simulate")
            ),
            mode=str(kw.get("mode", "headless")),
            line=meta.line,
            seed=int(float(kw.get("seed", 42))),
            runs=runs,
        )

    def statement(self, meta: Any, children: list) -> Decl:
        (decl,) = children
        return decl

    def start(self, meta: Any, children: list) -> NetworkDecl:
        name, *decls = children
        return NetworkDecl(name=str(name), declarations=list(decls), line=meta.line)


def parse_smol(text: str, file: str) -> NetworkDecl:
    """Parse .smol source into a NetworkDecl AST. Raises SMOLSyntaxError on malformed input."""
    parser = Lark(_GRAMMAR, parser="lalr", propagate_positions=True)
    try:
        tree = parser.parse(text)
    except UnexpectedInput as exc:
        line = getattr(exc, "line", 1) or 1
        raise SMOLSyntaxError(file, line, str(exc).splitlines()[0]) from exc
    try:
        return _SmolTransformer(file).transform(tree)
    except VisitError as exc:
        if isinstance(exc.orig_exc, (SMOLSyntaxError, SMOLSemanticError)):
            raise exc.orig_exc from exc
        raise

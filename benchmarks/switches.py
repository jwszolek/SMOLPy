"""Three switches' documented parameters on the testbed (ADR-0018 Part 3).

Each switch is one set of parameters, calibrated on its burst tests and
checked blind on stream campaigns (``docs/switch-profiles.md``):

- **TP-Link LS108GP** (ADR-0014 to ADR-0017): the ingress pool with the
  switch's drop state and a light port's protection, ``benchmarks.light_port``'s
  ``LS108GP``. Its Pis are linked at 1 000 Mb/s.
- **Siemens SCALANCE XB005:** ``cell=256 buffer=64cells fit_min=1518``, an
  egress buffer of 64 cells of 256 B with room for the largest frame
  (ADR-0018 §2, §3).
- **Phoenix Contact FL SWITCH SMCS 4TX-PN:** ``cell=256 buffer=256cells
  resume=128cells``, an egress buffer with hysteresis (ADR-0018 §4).

**The scenario** is the testbed's (``benchmarks.pool.testbed``) with
ADR-0018 Part 2's changes: the polls time out after 200 ms, TCP's minimum
RTO, and the polls and constant flows start at a random phase per seed. A
case's Pi 1 sends Poisson frames of 1 518 B, its Pi 2 frames of its
payload + 46 B, constant or Poisson, at the rates of its ``plan.txt``; both
Pis and the Waveshare are polled, every 10 ms for 10 registers at 100 Mb/s
and every 100 ms for 4 at 10 Mb/s, the Waveshare every 20 ms. The XB005's
and the Phoenix's Pis and Waveshare are linked at 100 Mb/s.

**The model's losses** are SimPy's admission decisions at the switch, by
ingress port and frame size: each Pi's UDP stream, and the Modbus responses
of each Pi and the Waveshare, the frames of a response's size. (The
analysis's graft, ``smolpy_faza.py``, counted every frame under 200 B,
which takes in a Pi's UDP frames of a small payload.)

**The hardware's** are computed from each campaign's runs as the testbed's
analysis computes them (``stanowisko/model/phx_ocena.py``): a UDP stream's
loss from its received sequence numbers, over the clean runs, those where
no stream stops for more than 0.5 s, in the window in which Pi 2 sends when
the campaign staggers its senders; a poll is lost if its round trip is
200 ms or more, over every run with at least 1 000 polls.

**The errors** are in percentage points, model less hardware. The
Waveshare, which loses no response on either switch, is reported apart and
left out of the Modbus MAE (ADR-0018 §6). The LS108GP is checked as
``benchmarks.light_port`` checks it, by the light port's loss.

    python -m benchmarks switches [--switch xb005 phoenix ls108gp] [--duration 60000]
    python -m benchmarks switches-summary benchmarks/results/<file>.json
"""

from __future__ import annotations

import array
import contextlib
import csv
import datetime as dt
import json
import statistics
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from benchmarks import light_port, pool
from benchmarks.runner import RESULTS_DIR, environment
from smolpy import Cells, backends
from smolpy.model.frames import modbus_response_frame_size

DATA = pool.DATA
SEEDS = (1, 2, 3)
DURATION_MS = 60_000.0
GAP_S = 0.5  # a run is clean if no stream stops for longer
LOST_US = 200_000  # a poll is lost on the hardware if its round trip is this long
MIN_POLLS = 1_000
PORTS = {"pi1": 0, "pi2": 1, "ws": 2}  # the testbed's ingress ports, in link order


@dataclass(frozen=True)
class Profile:
    """A switch's documented parameters, its Pis' link speed, and its
    campaigns with the receiver's speed in Mb/s."""

    name: str
    kw: dict
    pi_mbps: float
    campaigns: dict[str, int] = field(default_factory=dict)


XB005 = Profile(
    "Siemens SCALANCE XB005",
    {"cell": 256, "buffer": Cells(64), "fit_min": 1_518},
    100,
    {
        # night 1
        "2026-11-29_xb005_dwa": 100,
        "2026-11-29_xb005_jeden": 10,
        "2026-11-29_xb005_skala": 10,
        # night 2
        "2026-11-30_xb005_ciemno": 100,
        "2026-11-30_xb005_dwa2": 100,
        "2026-11-30_xb005_jeden2": 10,
        "2026-11-30_xb005_skala2": 10,
        "2026-11-30_xb005_srednie": 100,
        # small frames, predicted before the measurement
        "2026-12-01_xb005_male": 100,
    },
)
PHOENIX = Profile(
    "Phoenix Contact FL SWITCH SMCS 4TX-PN",
    {"cell": 256, "buffer": Cells(256), "resume": Cells(128)},
    100,
    {
        # night 1
        "2026-12-01_phx_dwa": 100,
        "2026-12-01_phx_jeden": 10,
        "2026-12-01_phx_male": 100,
        "2026-12-01_phx_skala": 10,
        "2026-12-01_phx_srednie": 100,
        # the confirmation night
        "2026-12-03_phx_potw10": 10,
        "2026-12-03_phx_potw100": 100,
    },
)
LS108GP = Profile("TP-Link LS108GP", light_port.LS108GP, 1_000)
PROFILES = {"xb005": XB005, "phoenix": PHOENIX, "ls108gp": LS108GP}


# --- the campaigns and the hardware ---

Case = tuple[int, int, int, str]  # Pi 1/s, Pi 2/s, Pi 2's payload, its pattern


def plan(campaign: str, data: Path = DATA) -> dict[str, Case]:
    """A campaign's stream cases, from its ``plan.txt``."""
    out = {}
    for line in (data / campaign / "plan.txt").read_text().splitlines():
        f = line.split()
        if f and not f[0].startswith("#") and len(f) >= 5 and f[4] in ("const", "poisson"):
            out[f[0]] = (int(f[1]), int(f[2]), int(f[3]), f[4])
    return out


def _load(path: Path) -> array.array:
    a = array.array("Q")
    a.frombytes(path.read_bytes())
    return a


def _stream(prefix: Path, pi: str, window: tuple[int, int] | None) -> dict | None:
    """A Pi's UDP stream in one run: its loss and its longest gap, in s,
    from the sequence numbers received and their arrival times."""
    seq, at = Path(f"{prefix}_{pi}.seq"), Path(f"{prefix}_{pi}.seq.r")
    if not seq.exists() or not at.exists() or seq.stat().st_size < 800:
        return None
    got = dict(zip(_load(seq), _load(at), strict=False))
    if window is not None:
        got = {q: t for q, t in got.items() if window[0] <= t <= window[1]}
    numbers = sorted(got)
    if len(numbers) < 100:
        return None
    times = sorted(got.values())
    return {
        "loss": 1 - len(numbers) / (numbers[-1] - numbers[0] + 1),
        "gap": max(b - a for a, b in zip(times, times[1:], strict=False)) / 1e9,
    }


def _run_streams(directory: Path, prefix: Path, case: Case) -> dict[str, dict | None]:
    r1, r2 = case[0], case[1]
    window = None
    pi2_at = Path(f"{prefix}_pi2.seq.r")
    if (directory / "STAGGER").exists() and r1 > 0 and r2 > 0 and pi2_at.exists():
        t = _load(pi2_at)
        if len(t) > 100:
            window = (min(t), max(t))
    return {pi: _stream(prefix, pi, window) for pi, r in (("pi1", r1), ("pi2", r2)) if r > 0}


def _polls(paths: Iterable[Path]) -> tuple[float | None, int]:
    rtt = [float(row["rtt_us"]) for p in paths for row in csv.DictReader(p.open())]
    return (sum(x >= LOST_US for x in rtt) / len(rtt), len(rtt)) if rtt else (None, 0)


def hardware(campaign: str, data: Path = DATA) -> dict[str, dict]:
    """Each case's losses on the hardware, as fractions: ``pi1`` and ``pi2``
    of UDP, ``mb1``, ``mb2`` and ``ws`` of polls; and its clean runs."""
    directory = data / campaign
    out = {}
    for name, case in plan(campaign, data).items():
        reps = sorted(
            {p.name[len(name) + 1 :].split("_")[0] for p in directory.glob(f"{name}_r*_pi?.seq")}
        )
        losses: dict[str, list[float]] = {"pi1": [], "pi2": []}
        clean = 0
        for rep in reps:
            streams = _run_streams(directory, directory / f"{name}_{rep}", case)
            if not streams or not all(
                s is not None and s["gap"] <= GAP_S for s in streams.values()
            ):
                continue
            clean += 1
            for pi, s in streams.items():
                losses[pi].append(s["loss"])  # type: ignore[index]
        hw: dict = {pi: statistics.fmean(v) for pi, v in losses.items() if v}
        for station, key in (("pi1", "mb1"), ("pi2", "mb2"), ("ws", "ws")):
            share, n = _polls(sorted(directory.glob(f"{name}_r*_{station}.csv")))
            if n >= MIN_POLLS:
                hw[key] = share
        out[name] = {"hw": hw, "clean": f"{clean}/{len(reps)}"}
    return out


# --- the model ---


@contextlib.contextmanager
def decisions() -> Iterator[dict[tuple[str, int, int], list[bool]]]:
    """SimPy's admission decisions, by scope ("ingress" or "egress"), the
    frame's ingress port and its size."""
    from smolpy.sim import engine

    found: dict[tuple[str, int, int], list[bool]] = {}
    admit, enqueue = engine._Account.admit, engine._LinkChannel.enqueue

    def ingress(account, size: int) -> bool:
        ok = admit(account, size)
        sw = account.switch
        if sw is not None:
            port = next(p for p, a in sw.accounts.items() if a is account)
            found.setdefault(("ingress", port, size), []).append(ok)
        return ok

    def egress(channel, frame) -> bool:
        ok = enqueue(channel, frame)
        if channel.egress is not None:
            found.setdefault(("egress", frame.in_port, frame.size_bytes), []).append(ok)
        return ok

    engine._Account.admit = ingress  # type: ignore[method-assign]
    engine._LinkChannel.enqueue = egress  # type: ignore[method-assign]
    try:
        yield found
    finally:
        engine._Account.admit = admit  # type: ignore[method-assign]
        engine._LinkChannel.enqueue = enqueue  # type: ignore[method-assign]


def scenario(profile: Profile, rx_mbps: int, case: Case, seed: int, duration_ms: float):
    """A case on the testbed's scenario, with ADR-0018 Part 2's poll timeout
    and phase."""
    r1, r2, payload, pattern = case
    pis = [
        [(r1, 1_518, "poisson")] if r1 else [],
        [(r2, payload + 46, "constant" if pattern == "const" else pattern)] if r2 else [],
    ]
    poll_ms, registers = _registers(rx_mbps)
    return pool.testbed(
        profile.kw, pis, duration_ms, seed, rx_mbps, poll_ms, registers, True,
        pi_mbps=profile.pi_mbps,
    )  # fmt: skip


def _registers(rx_mbps: int) -> tuple[float, int]:
    """The poll period in ms and the registers read, by the receiver's speed."""
    return (10, 10) if rx_mbps == 100 else (100, 4)


def losses(found: dict, scope: str, case: Case, rx_mbps: int) -> dict[str, float]:
    """A run's losses by the switch's decisions: each Pi's UDP stream, and
    the Modbus responses of each Pi and the Waveshare."""

    def share(port: int, size: int) -> float | None:
        d = found.get((scope, port, size), [])
        return sum(not ok for ok in d) / len(d) if d else None

    udp = {"pi1": 1_518, "pi2": case[2] + 46}
    response = modbus_response_frame_size(_registers(rx_mbps)[1])
    if response == udp["pi2"] and case[1] > 0:
        raise ValueError(f"Pi 2's frames of {response} B are the size of its responses")
    out = {pi: share(PORTS[pi], udp[pi]) for pi, rate in (("pi1", case[0]), ("pi2", case[1]))
           if rate > 0}  # fmt: skip
    out["mb1"] = share(PORTS["pi1"], response)
    out["mb2"] = share(PORTS["pi2"], response)
    out["ws"] = share(PORTS["ws"], modbus_response_frame_size(1))
    return {k: v for k, v in out.items() if v is not None}


def _job(job: tuple) -> dict[str, float]:
    key, rx_mbps, case, seed, duration_ms = job
    profile = PROFILES[key]
    scope = "egress" if "buffer" in profile.kw else "ingress"
    with decisions() as found:
        backends.get("simpy").run(scenario(profile, rx_mbps, case, seed, duration_ms))
    return losses(found, scope, case, rx_mbps)


def validate(
    key: str,
    seeds: Iterable[int] = SEEDS,
    duration_ms: float = DURATION_MS,
    data: Path = DATA,
    campaigns: Iterable[str] | None = None,
    workers: int | None = None,
    log: Callable[[str], None] = print,
) -> list[dict]:
    """Every case of a switch's campaigns against its hardware."""
    profile = PROFILES[key]
    seeds = tuple(seeds)
    jobs, meta = [], []
    for campaign in campaigns or profile.campaigns:
        rx = profile.campaigns[campaign]
        hw = hardware(campaign, data)
        for name, case in plan(campaign, data).items():
            for seed in seeds:
                jobs.append((key, rx, case, seed, duration_ms))
                meta.append((campaign, name, rx, case, hw[name]))
    rows: dict[tuple[str, str], dict] = {}
    with ProcessPoolExecutor(workers) as ex:
        for (campaign, name, rx, case, hw), run in zip(meta, ex.map(_job, jobs), strict=True):
            row = rows.setdefault(
                (campaign, name),
                {"campaign": campaign, "case": name, "rx_mbps": rx, "plan": list(case),
                 "hardware": hw["hw"], "clean": hw["clean"], "runs": []},
            )  # fmt: skip
            row["runs"].append(run)
            if len(row["runs"]) == len(seeds):
                row["model"] = _mean(row["runs"])
                log(f"{key} {campaign} {name:12s} " + _line(row["model"], row["hardware"]))
    return list(rows.values())


def _mean(runs: list[dict[str, float]]) -> dict[str, float]:
    keys = dict.fromkeys(k for r in runs for k in r)
    return {k: statistics.fmean(r[k] for r in runs if k in r) for k in keys}


def _line(model: dict, hw: dict) -> str:
    def pct(x: float | None) -> str:
        return "    –" if x is None else f"{100 * x:5.2f}"

    return "  ".join(
        f"{k} {pct(model.get(k))}/{pct(hw.get(k))}" for k in ("pi1", "pi2", "mb1", "mb2", "ws")
    )


# --- the run and its summary ---


def run_switches(
    keys: Iterable[str] = ("xb005", "phoenix", "ls108gp"),
    duration_ms: float = DURATION_MS,
    seeds: tuple[int, ...] = SEEDS,
    label: str = "switches",
    out: Path | None = None,
    data: Path = DATA,
    log: Callable[[str], None] = print,
) -> Path:
    env = environment()
    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M")
    out = out or RESULTS_DIR / f"{stamp}-simpy-{env['host']}-{label}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    doc: dict = {
        "format": "smolpy-switches",
        "version": 1,
        "label": label,
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "environment": env,
        "timeout_ms": pool.TIMEOUT_MS,
        "phase": "random",
        "duration_ms": duration_ms,
        "seeds": list(seeds),
        "switches": {},
    }
    for key in keys:
        profile = PROFILES[key]
        entry: dict = {
            "name": profile.name,
            "parameters": {k: str(v) for k, v in profile.kw.items()},
            "pi_mbps": profile.pi_mbps,
        }
        doc["switches"][key] = entry
        if key == "ls108gp":
            # ADR-0017's validation, at the rates the Pis sent, in the window
            # in which both send
            entry["validation"] = light_port.validate(
                profile.kw, light_port.CAMPAIGNS, seeds, light_port.DURATION_MS, data, log=log
            )
        else:
            entry["validation"] = validate(key, seeds, duration_ms, data, log=log)
        out.write_text(json.dumps(doc, indent=1))
    return out


def errors(rows: list[dict]) -> dict[str, list[float]]:
    """Model less hardware, in pp: UDP of each Pi that sends, Modbus of each
    Pi, Modbus of each Pi in the cases with a constant stream, and the
    Waveshare."""
    e: dict[str, list[float]] = {"udp": [], "modbus": [], "modbus_cbr": [], "ws": []}
    for r in rows:
        model, hw = r["model"], r["hardware"]
        for key, group in (("pi1", "udp"), ("pi2", "udp"), ("mb1", "modbus"), ("mb2", "modbus"),
                           ("ws", "ws")):  # fmt: skip
            if model.get(key) is None or hw.get(key) is None:
                continue
            err = 100 * (model[key] - hw[key])
            e[group].append(err)
            if group == "modbus" and r["plan"][3] == "const":
                e["modbus_cbr"].append(err)
    return e


def _mae(v: list[float]) -> str:
    if not v:
        return "–"
    return f"{statistics.fmean(abs(x) for x in v):.2f} ({statistics.fmean(v):+.2f})"


def ls108gp_light_loss(rows: list[dict]) -> list[tuple[float, float]]:
    """The LS108GP's light port, (model, hardware) in pp, as
    ``benchmarks.light_port`` counts it."""
    out = []
    for r in rows:
        runs = [x["streams"] for x in r["runs"]]
        li = light_port.light_index(r)
        hw = r["hardware"]["loss"]
        if hw[li] is not None and hw[1 - li] is not None:
            out.append((100 * statistics.fmean(s[li]["loss"] for s in runs), 100 * hw[li]))
    return out


def summarize(path: Path) -> str:
    doc = json.loads(path.read_text())
    lines = [
        f"Polls time out after {doc['timeout_ms']} ms; polls and constant flows start at a"
        f" {doc['phase']} phase; {len(doc['seeds'])} seeds × {doc['duration_ms'] / 1000:g} s.",
        "",
    ]
    for key, entry in doc["switches"].items():
        rows = entry["validation"]
        lines += [f"**{entry['name']}** (`{key}`)", ""]
        if key == "ls108gp":
            for campaign in dict.fromkeys(r["campaign"] for r in rows):
                pairs = ls108gp_light_loss([r for r in rows if r["campaign"] == campaign])
                mae = statistics.fmean(abs(a - b) for a, b in pairs)
                bias = statistics.fmean(a - b for a, b in pairs)
                lines.append(
                    f"- {campaign}: light-loss MAE {mae:.3f} pp (bias {bias:+.3f}),"
                    f" {len(pairs)} cases"
                )
            lines.append("")
            continue
        lines += [
            "| Campaign | cases | UDP MAE (bias) | Modbus Pi MAE (bias) | Modbus, CBR cases"
            " | Waveshare |",
            "|---|---|---|---|---|---|",
        ]
        everything: dict[str, list[float]] = {}
        for campaign in dict.fromkeys(r["campaign"] for r in rows):
            sel = [r for r in rows if r["campaign"] == campaign]
            e = errors(sel)
            for g, v in e.items():
                everything.setdefault(g, []).extend(v)
            lines.append(
                f"| {campaign} | {len(sel)} | {_mae(e['udp'])} | {_mae(e['modbus'])}"
                f" | {_mae(e['modbus_cbr'])} | {_mae(e['ws'])} |"
            )
        e = everything
        lines += [
            f"| **all** | {len(rows)} | {_mae(e['udp'])} (n = {len(e['udp'])})"
            f" | {_mae(e['modbus'])} (n = {len(e['modbus'])})"
            f" | {_mae(e['modbus_cbr'])} (n = {len(e['modbus_cbr'])}) | {_mae(e['ws'])} |",
            "",
        ]
    return "\n".join(lines)

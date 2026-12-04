# SMOLPy

[![CI](https://github.com/jwszolek/SMOLPy/actions/workflows/ci.yml/badge.svg)](https://github.com/jwszolek/SMOLPy/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/smolpy)](https://pypi.org/project/smolpy/)
[![Dev build](https://img.shields.io/github/v/release/jwszolek/SMOLPy?include_prereleases&filter=Development%2A&display_name=release&label=main)](https://github.com/jwszolek/SMOLPy/releases/tag/dev)
[![Python](https://img.shields.io/pypi/pyversions/smolpy)](https://pypi.org/project/smolpy/)
[![License](https://img.shields.io/github/license/jwszolek/SMOLPy)](LICENSE)
[![Docs](https://img.shields.io/badge/docs-mkdocs--material-blue)](https://jwszolek.github.io/SMOLPy/)

Python rewrite of SMOL — a Network Description Language and Discrete-Event Simulator for industrial Measurement-Diagnostics-Control (MDC) networks.

SMOLPy lets you describe a network topology in pure Python, define traffic flows, and run a discrete-event simulation that produces real metric time-series.  A built-in Dear PyGui desktop dashboard shows the topology and live metric charts as the simulation runs.

> **Three simulation engines, one model.** A scenario, written in Python or in a `.smol` file, becomes one execution-independent model, and it runs on any of three engines:
>
> - **SimPy** (Python): the reference implementation. It is always installed, runs the whole model and drives the dashboards.
> - **Rust** (`smol-engine`): a native engine that gives **SimPy's results bit for bit** and runs about **40× faster**. B1 at 10 M frames takes 4.9 s, against 200.8 s on SimPy.
> - **ns-3**: the same scenario on **[ns-3](https://www.nsnam.org/)**, the established network simulator, with its real IPv4, UDP and **TCP** stack. Modbus TCP and MQTT run over ns-3's TCP, with its handshake, acknowledgements, and flow and congestion control. Ethernet and PROFINET RT give SimPy's results bit for bit.
>
> ```python
> result = net.simulate(duration=60_000, backend="rust")   # or "ns3"
> ```
>
> Every engine runs the whole model: Ethernet, Modbus TCP, MQTT and PROFINET RT. Only the live and text dashboards need SimPy. See [Simulation engine](#simulation-engine), [Running on ns-3](#running-on-ns-3) and [Execution backends](https://jwszolek.github.io/SMOLPy/backends/).

📖 **Full documentation:** [jwszolek.github.io/SMOLPy](https://jwszolek.github.io/SMOLPy/)

---

## Supported protocols

| Protocol | Runs over | Communication pattern | Nodes / API | `.smol` statements | Key metrics |
|---|---|---|---|---|---|
| **Ethernet** (generic traffic) | Layer 2 frames | One-way flows: constant, Poisson, bursty, batch | `Adapter.sends()` | `flow` | `throughput`, `latency`, `bytes_sent`, `bytes_received` |
| **MQTT** | TCP/IP | Publish / subscribe through a broker, QoS 0 and 1 | `MQTTBroker`, `Adapter.publishes()`, `MQTTBroker.routes()` | `mqtt_broker`, `publish`, `route` | `broker_queue`, `latency` |
| **Modbus TCP** | TCP/IP | Request / response polling (Read Holding Registers, FC 03) | `ModbusSlave`, `Adapter.polls()` | `modbus_slave`, `poll` | `modbus_latency`, `modbus_unanswered`, `modbus_timeouts`, `modbus_skipped` |
| **PROFINET RT** | Layer 2 (EtherType 0x8892), 802.1Q priority 6 | Cyclic producer / consumer exchange with watchdog | `ProfinetDevice`, `Adapter.controls()` | `profinet_device`, `control` | `pn_latency`, `pn_jitter`, `pn_watchdog_expiries` |

Infrastructure: MAC-learning **switches** with 802.1Q strict-priority egress queues (`qos="strict"`, or `qos="fifo"` to disable prioritisation), unbounded or bounded with tail drop per egress or ingress port (`buffer=`, `ingress_buffer=`, in bytes, `Frames(n)` or `Cells(n)`, with optional resume levels). Every end station can send flows, so a Modbus server can also stream data on its one port. One `Adapter` can act in several roles at once — e.g. a PLC that is a Modbus master, an MQTT publisher and a PROFINET controller.

**Not supported (yet):** PROFINET IRT, PROFIBUS, EtherNet/IP, EtherCAT, OPC UA, Modbus RTU (serial), and Modbus write function codes. See the [Architecture Decision Records](https://jwszolek.github.io/SMOLPy/adr/0001-protocol-package-structure/) for what is planned.

---

## Install

```bash
pip install smolpy               # SimPy engine, dashboards, CLI
pip install "smolpy[rust]"       # plus the native Rust engine, about 40x faster
pip install --pre "smolpy[rust]" # the latest development build of main
```

**Release channels.** The versions below are read live from PyPI and GitHub, so this table is always current:

| Channel | smolpy | smolpy-engine-rs | Install |
|---|---|---|---|
| **Stable**, released by hand | [![smolpy](https://img.shields.io/pypi/v/smolpy?label=)](https://pypi.org/project/smolpy/) | [![smolpy-engine-rs](https://img.shields.io/pypi/v/smolpy-engine-rs?label=)](https://pypi.org/project/smolpy-engine-rs/) | `pip install "smolpy[rust]"` |
| **Development**, every merge to `main` | [![dev](https://img.shields.io/github/v/release/jwszolek/SMOLPy?include_prereleases&filter=Development%2A&display_name=release&label=)](https://github.com/jwszolek/SMOLPy/releases/tag/dev) | same version | `pip install --pre "smolpy[rust]"` |

- **What a development build is.** Every merge to `main` that changes the package publishes one, as `X.Y.(Z+1).devN`, N commits after the latest release.
- **How to get it.** It is a pre-release on PyPI, so `pip` installs it only with `--pre`.
- **Where it is on GitHub.** The [Development build](https://github.com/jwszolek/SMOLPy/releases/tag/dev) pre-release points to its commit.
- **Releases proper** are made by hand.

**Without Python,** from the Docker image of each release, which has SMOLPy and the Rust engine for `linux/amd64` and `linux/arm64`:

```bash
docker run --rm -v "$PWD:/work" ghcr.io/jwszolek/smolpy run plant.smol --backend rust -o results.csv
```

- The image runs headless: the live dashboard needs a display, so a `.smol` file needs `mode=headless` or `mode=text`.
- It runs as uid 1000. To own the files it writes as yourself, add `--user "$(id -u):$(id -g)"`.
- A version is pinned as `ghcr.io/jwszolek/smolpy:<version>`; `latest` is the latest release.

**With ns-3,** from the image `<version>-ns3` or `latest-ns3`, published from 1.10.0 on, for `linux/amd64` and, from the release after 1.10.1, `linux/arm64`. It adds the pinned ns-3 build and the ns-3 backend, ready to run:

```bash
docker run --rm -v "$PWD:/work" ghcr.io/jwszolek/smolpy:latest-ns3 run plant.smol --backend ns3 -o results.csv
```

- It is about 1.3 GB (300 MB to download), because it holds ns-3's build and a C++ toolchain.
- It contains ns-3, so it is distributed under GPLv2's terms. SMOLPy itself stays MIT.

From a clone, for development:

```bash
uv sync          # installs all runtime + dev dependencies
```

---

## Quick start

```python
from smolpy import Network

net    = Network("office-net")
host_a = net.adapter("host-A", ip="10.0.0.1")
server = net.adapter("server",  ip="10.0.0.10")
sw1    = net.switch("sw1", ports=8, mode="store-and-forward")

net.link(host_a, sw1, speed=1_000,  length=5)   # speed in Mb/s, length in metres
net.link(server, sw1, speed=10_000, length=2)

host_a.sends(to=server, rate=8_000, size=1_518, pattern="constant")

net.observe("throughput",  on=server, every=100)   # sample every 100 ms
net.observe("queue_depth", on=sw1,    every=50)

result = net.simulate(duration=30_000, live=True)  # 30 s simulation with live dashboard
result.report()                                     # print summary table to terminal
```

Run it:

```bash
uv run smolpy run my_script.py
```

---

## Dashboard

When `live=True` the simulation runs in a background thread while a full-screen Dear PyGui window opens immediately.

### Topology panel (left)

Each node is drawn as a coloured circle:

| Colour | Node type |
|---|---|
| Blue | Adapter (host / server / NIC / PLC) |
| Green | Switch |
| Purple | MQTTBroker |
| Coral red | ModbusSlave |
| Teal | ProfinetDevice |

Node fill changes dynamically during the simulation:

| Appearance | Meaning |
|---|---|
| Dim (faded) | Node idle — no traffic yet |
| Pulsing bright fill | Node actively **transmitting** (`bytes_sent > 0`) |
| Solid bright fill | Node forwarding traffic (switch) |
| Pulsing amber outer ring | Node actively **receiving** data (`bytes_received > 0`) |

Animated particles flow along every link to show live traffic direction.

### Metrics panel (right)

One chart per observed metric.  All series update in real time.  Axes auto-scale to fit the data.

### Simulation controls

Three controls appear in the title bar during a live simulation:

| Control | Effect |
|---|---|
| **⏸ Pause** | Freezes simulation time; dashboard stays interactive.  Click again to resume. |
| **▶ Resume** | Continues from the exact pause point. |
| **⏹ Stop** | Ends the simulation early; plots freeze at the last collected sample. |

Status indicator:
- **● Simulating…** — running
- **● Paused** — paused by user
- **● Done** — completed normally
- **● Stopped** — ended by user

---

## DSL reference

### Topology builders

```python
adapter = net.adapter("name", ip="10.0.0.1")          # NIC / host / server
switch  = net.switch("name",  ports=16, mode="store-and-forward")   # qos="strict" (default) or "fifo"
broker  = net.mqtt_broker("name", ip="10.0.2.1")       # MQTT message broker
slave   = net.modbus_slave("name", ip="10.0.0.10", unit_id=1)  # Modbus TCP slave
device  = net.profinet_device("name", ip="10.0.4.1")   # PROFINET IO device
net.link(a, b, speed=1_000, length=10)                 # Mb/s and metres
```

Multiple switches can be chained to model hierarchical topologies:

```python
core_sw = net.switch("core-sw", ports=16, mode="store-and-forward")
edge_sw = net.switch("edge-sw", ports=8,  mode="store-and-forward")
net.link(edge_sw, core_sw, speed=1_000, length=5)      # inter-switch uplink
```

### Traffic

```python
# Basic Ethernet send
src.sends(to=dst, rate=8_000, size=1_518, pattern="constant")

# Delayed start (useful for staggered scenarios)
src.sends(to=dst, rate=8_000, size=1_518, pattern="constant", delay_ms=5_000)

# MQTT publish (sensor-style, constant-rate)
sensor.publishes(to=broker, topic="plant/temp", rate=1.0, payload=20, qos=1)
sensor.publishes(to=broker, topic="plant/temp", rate=1.0, payload=20, qos=0, delay_ms=2_000)

# Broker topic routing — must be called before simulate()
broker.routes("plant/temp", to=[server])

# Any end station sends flows: a Modbus server that also streams data
pi.sends(to=laptop, rate=8_100, size=1_518, pattern="poisson")

# Modbus TCP poll (master → slave, Read Holding Registers)
plc.polls(slave, register=40001, count=10, rate=1.0)
plc.polls(slave, register=30001, count=5, rate=2.0, delay_ms=500)
# ...waiting for each response, with a timeout of 1 s
plc.polls(meter, register=0, count=10, rate=100, outstanding=1, timeout_ms=1_000)

# PROFINET RT cyclic I/O (controller ↔ device), 4 ms update time
plc.controls(device, cycle=4, inputs=32, outputs=16, hold=3)
```

| Parameter | Type | Description |
|---|---|---|
| `to` | Adapter | Destination adapter |
| `rate` | float | Frames per second |
| `size` | int \| `"imix"` | Ethernet frame size in bytes, FCS included, at least 64; or Internet Mix distribution |
| `pattern` | str | `"constant"`, `"poisson"`, `"bursty"`, or `"batch"` |
| `delay_ms` | float | Simulation time before this flow starts (default 0) |
| `priority` | int | 802.1Q priority (PCP) 0–7 (default 0) |

**`publishes()` parameters**

| Parameter | Type | Description |
|---|---|---|
| `to` | MQTTBroker | Target broker |
| `topic` | str | MQTT topic string |
| `rate` | float | Messages per second (default 1.0) |
| `payload` | int | Payload bytes (default 20) |
| `qos` | int | 0 = fire-and-forget, 1 = PUBACK acknowledgement |
| `delay_ms` | float | Simulation time before publishing starts (default 0) |

**`polls()` parameters**

| Parameter | Type | Description |
|---|---|---|
| `slave` | ModbusSlave | Target slave to poll |
| `register` | int | Starting holding-register address |
| `count` | int | Number of registers to read |
| `rate` | float | Polls per second (default 1.0) |
| `delay_ms` | float | Simulation time before polling starts (default 0) |
| `outstanding` | int \| None | `1`: at most one request of the pair awaits a response; `None`: unlimited (default) |
| `timeout_ms` | float \| None | Response timeout, with `outstanding=1` (default `None`: no timeout) |

**`controls()` parameters**

| Parameter | Type | Description |
|---|---|---|
| `device` | ProfinetDevice | Target IO device |
| `cycle` | int | Update time in ms: 1, 2, 4, … 512 |
| `inputs` | int | Input data bytes per frame (device → controller), 1–1440 |
| `outputs` | int | Output data bytes per frame (controller → device), 1–1440 |
| `hold` | int | Data hold factor: watchdog = `hold × cycle` (default 3) |
| `delay_ms` | float | Simulation time before cyclic exchange starts (default 0) |

**Traffic patterns**

| Pattern | Description |
|---|---|
| `"constant"` | Fixed inter-frame gap — models a saturated link |
| `"poisson"` | Exponentially distributed gaps — models random/bursty traffic |
| `"bursty"` | Pareto-distributed burst lengths — models ON/OFF sources |

**Frame sizes**

| Value | Description |
|---|---|
| integer | Fixed size in bytes (e.g. `512`, `1_518`), at least 64 |
| `"imix"` | 40 % × 64 B, 57 % × 594 B, 3 % × 1 518 B |

Sizes are Ethernet frames, FCS included. On the link each frame also takes a preamble and SFD (8 B) and an inter-frame gap (12 B), so links carry what real Ethernet carries.

### Observations

```python
net.observe(metric, on=node, every=interval_ms)
```

| Metric | Unit | Observed on |
|---|---|---|
| `throughput` | Mb/s | Adapter |
| `latency` | µs | Adapter |
| `bytes_sent` | MB | any end station (sender) |
| `bytes_received` | MB | Adapter (receiver) |
| `queue_depth` | frames | Switch |
| `utilization` | % | Any node |
| `broker_queue` | msgs | MQTTBroker |
| `modbus_latency` | µs | Adapter (master), ModbusSlave (its polls) |
| `pn_latency` | µs | Adapter (controller), ProfinetDevice |
| `pn_jitter` | µs | Adapter (controller), ProfinetDevice |
| `pn_watchdog_expiries` | count | Adapter (controller), ProfinetDevice |
| `drops` | frames | Switch: dropped by its buffers in the window, ingress and egress |
| `drops_total` | frames | Switch: dropped by its buffers so far |
| `frames_sent` | frames | any end station (sender) |
| `frames_received` | frames | Adapter (receiver) |
| `modbus_unanswered` | polls | Adapter (master), ModbusSlave (its polls): polls without a response so far, lost or in flight |
| `modbus_timeouts` | polls | Adapter (master), ModbusSlave (its polls): requests that timed out so far, with `outstanding=1` |
| `modbus_skipped` | polls | Adapter (master), ModbusSlave (its polls): poll instants skipped so far, because a request was outstanding |
| `ingress_drops_total` | frames | Switch: dropped by its ingress accounts so far |
| `egress_drops_total` | frames | Switch: dropped by its egress accounts so far |
| `ingress_drop_episodes_total` | episodes | Switch: runs of drops by its ingress accounts so far |
| `egress_drop_episodes_total` | episodes | Switch: runs of drops by its egress accounts so far |
| `ingress_drop_time_total` | ms | Switch: time its ingress accounts spent in the drop state so far |
| `egress_drop_time_total` | ms | Switch: time its egress accounts spent in the drop state so far |
| `pool_occupancy` | pool's unit | Switch: what its ingress ports hold beyond their reserves, in its shared pool |

### Simulation

```python
result = net.simulate(duration=30_000)              # headless — silent, fastest
result = net.simulate(duration=30_000, text=True)   # rich text dashboard in terminal
result = net.simulate(duration=30_000, live=True)   # full Dear PyGui desktop window

result.report()   # print summary table (avg / min / max per metric)
result.plot()     # open static dashboard for a completed result

# Export metric time-series (format inferred from extension)
result.export("results.csv")    # long CSV: time_ms, metric, value
result.export("results.json")   # JSON dict of lists-of-pairs
result.export("out.csv", format="csv")   # explicit format override
```

**Text mode** (`text=True`) displays a live updating table in the terminal — no display server or GUI toolkit required.  Ideal for headless servers, SSH sessions, and CI environments.

### Many runs

```python
from smolpy import run_many

batch = run_many(net, runs=30, duration=10_000)   # seeds 42 … 71, on all CPU cores
batch.raise_on_failure()
results = batch.results()                         # one SimulationResult per run
summary = batch.summary()                         # per window: mean, std, 95 % CI
batch.report()                                    # per metric: mean ± CI across runs
batch.export("runs.csv")                          # every run, with its seed

base = net.to_scenario(duration=10_000)           # a sweep: one scenario per rate
sweep = run_many([base.with_flow_rate(r, source="bulk") for r in (1_000, 4_000)], runs=10)
```

A `.smol` file does the same with `simulate ... runs=30`, or with `smolpy run plant.smol --runs 30 --workers 8 -o runs.csv`.

Replications and parameter sweeps run in parallel worker processes; see the [DSL Reference](https://jwszolek.github.io/SMOLPy/dsl-reference/#many-runs).

### Quick demo

```bash
smolpy demo          # built-in 3-client scenario, text mode, no script needed
```

---

## SMOL external DSL

Network topologies can also be described in a standalone `.smol` file — no Python required. `smolpy run` executes `.smol` files directly, using the same simulation engine underneath.

```
network "office-net" {
    adapter host-A ip=10.0.0.1
    adapter server ip=10.0.0.10
    switch  sw1    ports=8 mode=store-and-forward

    link host-A -- sw1 speed=1000  length=5
    link server -- sw1 speed=10000 length=2

    flow host-A -> server rate=8000 size=1518 pattern=constant

    observe throughput  on server every=100
    observe queue_depth on sw1    every=50

    simulate duration=30000 mode=text
}
```

```bash
uv run smolpy run topology.smol
```

Malformed or semantically invalid `.smol` files (undeclared node references, wrong node type for a statement, an unsupported metric, ...) produce a clean `file:line: message` error — no Python traceback. See the [SMOL Language Reference](https://jwszolek.github.io/SMOLPy/language-reference/) for the complete syntax.

---

## MQTT publish-subscribe

SMOLPy models application-layer MQTT traffic on top of the standard Ethernet/IP/TCP wire model.

### What is modelled

- **Publisher adapters** call `publishes()` to emit periodic MQTT PUBLISH frames at a fixed rate toward an `MQTTBroker` node.
- **The broker** receives PUBLISH frames and fans out one copy to each registered subscriber per topic (`routes()`).  QoS 0 delivers silently; QoS 1 additionally sends a PUBACK frame (64 bytes, the Ethernet minimum) back toward the publisher.
- **Subscriber adapters** receive forwarded copies just like normal Ethernet frames; all standard metrics (`throughput`, `latency`, `bytes_received`) apply.
- **`broker_queue`** samples the broker's inbound store depth — unprocessed PUBLISH frames waiting to be forwarded.  A non-zero and rising queue indicates the broker or its downstream link is becoming a bottleneck.

### Frame size formula

```
frame_size = 58 (Ethernet+IPv4+TCP+FCS) + 2 (MQTT fixed header) + 2 (topic-length field) + len(topic) + (2 if qos > 0 else 0) + payload_bytes, at least 64
```

A typical small sensor message (`topic="plant/temperature"`, `payload=20`, `qos=1`) produces a 101-byte frame, roughly 15× smaller than a maximum-size bulk frame (1 518 B).

### Dashboard

`MQTTBroker` nodes appear as **purple** circles in the topology panel.

---

## Modbus TCP master/slave polling

SMOLPy also models Modbus TCP — a request/response protocol, unlike MQTT's fire-and-forget publish/subscribe. Because Modbus TCP already wraps its PDU in a standard Ethernet/IP/TCP frame (no serial bus, no gateway required), a `ModbusSlave` is a first-class network node wired into the same switch fabric as any `Adapter`.

### What is modelled

- **The master** is a regular `Adapter` — it calls `polls()` to periodically send Read Holding Registers (FC 03) requests toward a `ModbusSlave`.
- **Each slave** is addressed by its own `unit_id` (1–247); it replies only to requests matching its `unit_id` and ignores everything else. Multiple sensors can share one switch, each polled independently by the same master.
- **Every poll is a request/response round trip** — both frames traverse the network and contend for bandwidth, unlike MQTT where only the publisher-to-broker leg carries the payload.
- **`modbus_latency`** measures poll round-trip time (RTT): the time from when the master sends a request to when the matching response arrives back. This is the key metric for judging whether a polling interval is achievable on a given network.
- **One request in flight.** By default a poll is open loop: a request goes out at every instant of its schedule. With `outstanding=1` the master waits for each response, as a usual Modbus TCP master does: an instant that comes while a request is outstanding is skipped (`modbus_skipped`), and `timeout_ms` sets a response timeout (`modbus_timeouts`). On ns-3, with Linux's minimum RTO, a lost response then comes back about 210 ms after its request, as on real hardware ([ADR-0012](https://jwszolek.github.io/SMOLPy/adr/0012-modbus-one-request-in-flight/), [Modbus TCP](https://jwszolek.github.io/SMOLPy/modbus/)).

### Frame size formula

```
request_size  = 69 bytes                                  (constant — Ethernet/IP/TCP/FCS + MBAP + FC + address + quantity)
response_size = 66 + 2 × register_count bytes              (grows with the number of registers read; at least 64)
```

### Dashboard

`ModbusSlave` nodes appear as **coral red** circles in the topology panel.

---

## PROFINET RT cyclic I/O

PROFINET RT is the third industrial pattern SMOLPy models: **cyclic producer–consumer exchange**. Controller and device each send their process data every update time, unprompted, and each supervises the other's frames with a watchdog. RT frames are plain Layer-2 Ethernet frames (EtherType `0x8892`, no IP/TCP) tagged with 802.1Q priority 6.

```python
plc = net.adapter("plc", ip="10.0.0.1")
io1 = net.profinet_device("io1", ip="10.0.4.1")
plc.controls(io1, cycle=4, inputs=32, outputs=16, hold=3)

net.observe("pn_jitter",            on=plc, every=100)
net.observe("pn_watchdog_expiries", on=plc, every=100)
```

### What is modelled

- **The controller** is a regular `Adapter`; `controls()` sets up one Application Relationship (AR) with a `ProfinetDevice`.
- **Both directions are cyclic and independent** — the controller sends output frames, the device sends input frames, each every `cycle` ms.
- **Watchdog** — a consumer that receives no frame for `hold × cycle` counts an expiry (`pn_watchdog_expiries`). Real devices would drop the AR at that point; SMOLPy counts it and keeps exchanging, so the whole run stays measurable.
- **`pn_jitter`** — the largest deviation of the frame inter-arrival time from the cycle, per sampling window. **`pn_latency`** — mean send → receive time.
- **Prioritisation matters** — every egress queue serves 802.1Q priorities strictly, so RT frames (priority 6) overtake ordinary traffic (priority 0). Build the switch with `qos="fifo"` to see what happens without it: under bursty load the cyclic data is delayed by whole bursts and watchdogs start to expire.

### Frame size formula

```
frame_size = max(64, 14 (Ethernet) + 4 (802.1Q tag) + 2 (FrameID) + io_bytes + 4 (APDU status) + 4 (FCS))
```

### Not modelled

IRT (isochronous, scheduled) traffic, AR establishment (DCP / RPC connect), acyclic record data, alarms, media redundancy (MRP). Switch buffers are unbounded unless a switch sets `buffer`. With it, a full port drops RT frames too, and the watchdog expires on the gap.

### Dashboard

`ProfinetDevice` nodes appear as **teal** circles in the topology panel.

---

## Simulation engine

Every simulation goes through the same path. The Python API and `.smol` files build a **Scenario IR**, an execution-independent model ([ADR-0007](https://jwszolek.github.io/SMOLPy/adr/0007-execution-independent-scenario-model/)), and a **backend** runs it. Every engine follows the same written contract, [Model Semantics](https://jwszolek.github.io/SMOLPy/model-semantics/):
- simulated time is integer nanoseconds;
- frames are modelled on the wire as real Ethernet, with preamble, FCS and inter-frame gap.

| Backend | Language | What it runs | Speed | Install |
|---|---|---|---|---|
| `simpy` (default) | Python, SimPy | the whole model, the live and text dashboards | reference | included |
| `rust` | Rust, through PyO3 | the whole model, headless: Ethernet, Modbus TCP, MQTT and PROFINET RT, every metric | about **40× faster**: B1 at 10 M frames in 4.9 s, not 200.8 s | `pip install smolpy[rust]` (since v1.8.0) |
| `ns3` | ns-3's IPv4 stack, from C++ | the whole model, headless. Ethernet over UDP and PROFINET RT on layer 2, bit-exact with SimPy. Modbus TCP and MQTT over ns-3's TCP, which adds connection setup and acknowledgements | faster than SimPy on small scenarios (L1, 20 s: 0.6 s, not 3.9 s); each run is one process | the image `ghcr.io/jwszolek/smolpy:latest-ns3`, or an ns-3 3.49 build in `NS3_HOME` |

```python
result = net.simulate(duration=60_000, backend="rust")       # one run
batch = run_many(net, runs=30, duration=60_000, backend="rust")
```

```bash
smolpy run plant.smol --backend rust
```

- **The same numbers.** On deterministic scenarios the Rust engine reproduces SimPy's results bit for bit, down to the event count. Random traffic uses its own generator, so there the results agree statistically. ns-3 draws random traffic from SimPy's streams, so its Ethernet and PROFINET RT results are bit for bit with the same seed, random traffic included. CI checks both on every pull request ([ADR-0009](https://jwszolek.github.io/SMOLPy/adr/0009-batch-execution-and-cross-backend-validation/)).
- **ns-3 adds TCP.** Ethernet and PROFINET on ns-3 also give SimPy's results bit for bit. Modbus and MQTT run over ns-3's TCP, so their results differ by what TCP does: under heavy load by up to +44 % in latency, and under loss by TCP's retransmissions. [Execution backends](https://jwszolek.github.io/SMOLPy/backends/) has the details and measurements.
- **Nothing is skipped silently.** A scenario that uses something a backend does not support is rejected before the run with a message naming the element. Asking the Rust engine for a dashboard is an error too.

The model every engine implements:

- **MAC-learning switch** — each switch pre-seeds its forwarding table from the topology wiring, eliminating spurious flooding toward silent endpoints (e.g. a server that only receives).  Dynamic learning still operates for traffic through intermediate switches.
- **Store-and-forward model** — transmission delay + propagation delay per hop.
- **Queuing** — each link direction has its own egress queue with 8 strict 802.1Q priority classes (FIFO within a class, non-preemptive); `qos="fifo"` on a switch ignores priorities. `queue_depth` reports buffered frames at the switch's outbound ports.
- **Bounded buffers** — a switch with `buffer` (per egress port) or `ingress_buffer` (per ingress port), in bytes, frames or cells, drops a frame that does not fit, with tail drop or with a resume threshold ([ADR-0014](https://jwszolek.github.io/SMOLPy/adr/0014-buffer-cells-and-hysteresis/)), and can share one pool among its ports, with a reserve each ([ADR-0015](https://jwszolek.github.io/SMOLPy/adr/0015-shared-pool-and-drain-resume/)), and one drop state for the whole switch ([ADR-0016](https://jwszolek.github.io/SMOLPy/adr/0016-switch-wide-drop-state/)), ended by its drain counted net and protecting a light port ([ADR-0017](https://jwszolek.github.io/SMOLPy/adr/0017-drain-counted-net/)), and can admit a frame only with room for the largest (`fit_min`, [ADR-0018](https://jwszolek.github.io/SMOLPy/adr/0018-three-switches/)); three switches calibrated on a testbed are documented in [Switch profiles](https://jwszolek.github.io/SMOLPy/switch-profiles/): delay is capped and loss appears, as on real switches near saturation ([ADR-0011](https://jwszolek.github.io/SMOLPy/adr/0011-bounded-switch-buffers/), [ADR-0013](https://jwszolek.github.io/SMOLPy/adr/0013-ingress-buffer-accounting/)). Without them queues are unbounded.
- **Traffic shaping** — constant, Poisson, Pareto-burst and batch patterns; IMIX frame-size distribution; `phase="random"` starts a periodic source at a phase per seed ([ADR-0018](https://jwszolek.github.io/SMOLPy/adr/0018-three-switches/)).
- **Live mode** (SimPy only) — simulation runs in 200 chunks (~8 s total wall time); the dashboard reads shared metric arrays between chunks via Python's GIL.

---

## Running on ns-3

The `ns3` backend runs a SMOL scenario on [ns-3](https://www.nsnam.org/) 3.49, the open-source network simulator used widely in networking research. The same `.smol` file or `Network` that runs on SimPy runs there too, unchanged:

```bash
docker run --rm -v "$PWD:/work" ghcr.io/jwszolek/smolpy:latest-ns3 run plant.smol --backend ns3 -o results.csv
```

```python
result = net.simulate(duration=60_000, backend="ns3")
```

**What it is for.**
- **A real TCP.** SMOL sizes Modbus TCP and MQTT frames as TCP segments, but SimPy and Rust do not model TCP's behaviour. On ns-3 every Modbus master–slave and MQTT client–broker pair has one persistent connection over ns-3's TCP: the handshake, delayed acknowledgements, CUBIC congestion control, the receiver's window and retransmission. Its minimum RTO, delayed-ACK and SYN timeouts are Linux's (`smolpy.ns3.TcpSettings`).
- **A cross-check against an established simulator.** Below the TCP layer, ns-3 runs SMOL's own full-duplex Ethernet device and switch. So Ethernet over UDP and PROFINET RT on layer 2 give SimPy's results **bit for bit**, watchdog expiries and stochastic traffic included. That ties SMOL's reference model to ns-3's event scheduler and IP stack.
- **Where TCP matters.** `python -m benchmarks load` runs a plant cell whose Modbus and MQTT traffic shares a 10 Mb/s uplink with a UDP camera, from 50 % to 150 % offered load:

| Offered load | Modbus RTT, SimPy → ns-3 | MQTT latency, SimPy → ns-3 | Delivered to the HMI |
|---|---|---|---|
| 0.50 – 0.95 | within 0.4 % | within 0.4 % | the same |
| 1.00 | +18 % | +25 % | the same |
| 1.50 | 3.2 → 3.4 s (+6 %) | 3.2 → 4.6 s (+44 %) | −40 % |

Below saturation the engines agree. At saturation, TCP's own acknowledgements tip the link over. Heavily overloaded, TCP's windows hold MQTT back while the UDP stream, which does not back off, takes the link. [Execution backends](https://jwszolek.github.io/SMOLPy/backends/#modbus-and-mqtt-over-tcp) has the full table and the mechanism.

**Getting it.** ns-3 cannot be installed with `pip`, so the simplest way is the image `ghcr.io/jwszolek/smolpy:latest-ns3` ([Install](#install)). It holds the ns-3 build, SMOLPy, the Rust engine and `smol-ns3`, the C++ program that runs scenarios on ns-3, compiled in. With your own ns-3 3.49 build instead, set `NS3_HOME` to it: the first run compiles `smol-ns3` in about 8 s and caches it.

---

## Examples

See [`examples/README.md`](examples/README.md) for thirteen ready-to-run scenarios covering single-switch saturation, oversubscription, two-tier access bottlenecks, MQTT publish-subscribe, Modbus TCP polling, PROFINET RT cyclic I/O, a bounded switch buffer, a Modbus master that waits for each response, and ingress buffer accounting.

```bash
uv run smolpy run examples/example.py
uv run smolpy run examples/example_two_tier.py
```

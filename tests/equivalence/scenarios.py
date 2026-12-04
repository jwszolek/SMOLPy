"""Reference scenarios of the equivalence suite.

Together they use every node kind, traffic kind and metric. *DETERMINISTIC*
scenarios have no random draws (constant patterns, fixed sizes), so any two
correct backends agree window by window. *STOCHASTIC* ones use every random
pattern and IMIX sizes, so they are compared statistically. Durations are
short so the suite runs in seconds.

Stochastic scenarios observe only metrics whose per-run mean varies little
between runs: with 30 replications its standard error must stay well below
the 2 % limit, or two correct backends would fail the comparison by chance
(``test_stochastic_metrics_are_precise_enough``). Instantaneous samples such
as ``queue_depth`` are therefore checked in the deterministic scenarios.
"""

from __future__ import annotations

from collections.abc import Callable

from smolpy import Cells, Frames, Network
from smolpy.model import Scenario


def line() -> Scenario:
    """Two adapters on one switch, at a third of the link rate."""
    net = Network("line")
    sw = net.switch("sw", ports=2)
    a = net.adapter("a", ip="10.0.0.1")
    b = net.adapter("b", ip="10.0.0.2")
    net.link(a, sw, speed=100, length=30)
    net.link(b, sw, speed=100, length=5)
    a.sends(b, rate=2_500, size=1_500, delay_ms=1.5)
    for metric in ("throughput", "latency", "bytes_received"):
        net.observe(metric, on=b, every=5)
    net.observe("bytes_sent", on=a, every=5)
    net.observe("utilization", on=sw, every=5)
    return net.to_scenario(duration=60)


def priorities() -> Scenario:
    """PROFINET next to bulk traffic that saturates the uplink of a
    two-tier network with 802.1Q priorities; a watchdog that expires."""
    net = Network("priorities")
    core = net.switch("core", ports=3)
    edge = net.switch("edge", ports=4, mode="cut-through", mac_table="topology")
    plc = net.adapter("plc", ip="10.0.0.1")
    io = net.profinet_device("io", ip="10.0.0.2")
    slow_io = net.profinet_device("slow-io", ip="10.0.0.3")
    bulk = net.adapter("bulk", ip="10.0.0.4")
    srv = net.adapter("srv", ip="10.0.0.5")
    net.link(plc, core, speed=100, length=10)
    net.link(srv, core, speed=100, length=10)
    net.link(core, edge, speed=100, length=50)
    net.link(io, edge, speed=100, length=10)
    net.link(slow_io, edge, speed=10, length=10)
    net.link(bulk, edge, speed=100, length=10)
    plc.controls(io, cycle=2, inputs=40, outputs=40)
    plc.controls(slow_io, cycle=1, inputs=1_400, outputs=1_400, hold=1)
    bulk.sends(srv, rate=9_000, size=1_500, priority=0)
    bulk.sends(plc, rate=200, size=300, priority=5, delay_ms=0.25)
    for metric in ("pn_latency", "pn_jitter", "pn_watchdog_expiries"):
        net.observe(metric, on=plc, every=4)
    net.observe("pn_latency", on=io, every=4)
    net.observe("pn_watchdog_expiries", on=slow_io, every=4)
    net.observe("queue_depth", on=edge, every=2)
    net.observe("latency", on=srv, every=4)
    return net.to_scenario(duration=60)


def switching() -> Scenario:
    """Ethernet only, within the Rust MVP: a learning core that floods until
    it has learnt every station, a converged FIFO access switch, priorities,
    a hairpin-free mesh of flows that start at different instants, and every
    instant on a 1 ns grid that coincides with samples."""
    net = Network("switching")
    core = net.switch("core", ports=4)  # learning: floods unknown destinations
    acc = net.switch("acc", ports=4, qos="fifo", mac_table="topology")
    a = net.adapter("a", ip="10.0.0.1")
    b = net.adapter("b", ip="10.0.0.2")
    c = net.adapter("c", ip="10.0.0.3")
    d = net.adapter("d", ip="10.0.0.4")
    net.link(a, core, speed=100, length=10)
    net.link(b, core, speed=1_000, length=3)
    net.link(core, acc, speed=100, length=50)
    net.link(c, acc, speed=100, length=10)
    net.link(d, acc, speed=10, length=1)
    a.sends(c, rate=4_000, size=1_200, priority=0)  # crosses the core and the access switch
    b.sends(c, rate=2_000, size=200, priority=6, delay_ms=0.5)
    c.sends(a, rate=1_000, size=64, delay_ms=1)  # lets the core learn c late
    d.sends(b, rate=500, size=1_518, priority=3, delay_ms=0.25)
    b.sends(d, rate=250, size=128)
    for metric in ("throughput", "latency", "bytes_received"):
        net.observe(metric, on=c, every=1)
    net.observe("latency", on=a, every=2)
    net.observe("bytes_sent", on=b, every=1)
    net.observe("queue_depth", on=acc, every=0.5)
    net.observe("queue_depth", on=core, every=0.5)
    net.observe("utilization", on=acc, every=1)
    net.observe("utilization", on=d, every=2)
    return net.to_scenario(duration=40)


def bridging() -> Scenario:
    """Ethernet without 802.1Q priorities, within the ns-3 backend's scope:
    three switches, mixed link speeds, a silent station whose frames the
    learning core floods for the whole run, so the converged edge switch
    receives them on the port they belong to and drops them (a hairpin),
    jumbo frames, and a 10 Mb/s link loaded close to saturation."""
    net = Network("bridging")
    core = net.switch("core", ports=4)  # learning
    edge = net.switch("edge", ports=3, qos="fifo", mac_table="topology")
    far = net.switch("far", ports=3)  # learning
    x = net.adapter("x", ip="10.0.0.1")
    y = net.adapter("y", ip="10.0.1.1")
    z = net.adapter("z", ip="10.0.1.2")
    d = net.adapter("d", ip="10.0.2.1")
    e = net.adapter("e", ip="10.0.2.2")
    net.link(x, core, speed=100, length=10)
    net.link(core, edge, speed=1000, length=100)
    net.link(core, far, speed=100, length=30)
    net.link(y, edge, speed=10, length=5)
    net.link(z, edge, speed=100, length=5)
    net.link(d, far, speed=100, length=5)
    net.link(e, far, speed=1000, length=5)
    x.sends(d, rate=2_000, size=1_200)  # d never sends: flooded, a hairpin at edge
    y.sends(x, rate=500, size=64)
    z.sends(e, rate=3_000, size=9_000, delay_ms=0.3)  # jumbo frames
    e.sends(y, rate=800, size=1_518)  # 9.7 Mb/s into a 10 Mb/s link
    x.sends(z, rate=4_000, size=512, delay_ms=1)
    for node in (d, x, y):
        net.observe("throughput", on=node, every=2)
        net.observe("latency", on=node, every=2)
    net.observe("bytes_sent", on=z, every=4)
    net.observe("bytes_received", on=e, every=4)
    net.observe("queue_depth", on=edge, every=0.5)
    net.observe("queue_depth", on=core, every=0.5)
    net.observe("utilization", on=far, every=4)
    net.observe("utilization", on=y, every=4)
    return net.to_scenario(duration=40)


def polling() -> Scenario:
    """Modbus TCP only: two masters poll three slaves, one behind a second
    switch. The learning core floods requests until it learns a slave, so
    slaves also receive requests for others, and drop them. Bulk traffic
    shares the uplink."""
    net = Network("polling")
    core = net.switch("core", ports=5)  # learning
    edge = net.switch("edge", ports=3)
    scada = net.adapter("scada", ip="10.0.0.1")
    plc = net.adapter("plc", ip="10.0.0.2")
    meter = net.modbus_slave("meter", ip="10.0.0.10", unit_id=1)
    drive = net.modbus_slave("drive", ip="10.0.0.11", unit_id=7)
    valve = net.modbus_slave("valve", ip="10.0.0.12", unit_id=3)
    net.link(scada, core, speed=100, length=10)
    net.link(plc, core, speed=100, length=10)
    net.link(meter, core, speed=10, length=5)
    net.link(core, edge, speed=100, length=80)
    net.link(drive, edge, speed=100, length=5)
    net.link(valve, edge, speed=100, length=5)
    scada.polls(meter, register=0, count=2, rate=250)
    scada.polls(drive, register=100, count=60, rate=125, delay_ms=0.3)
    plc.polls(valve, register=10, count=1, rate=500, delay_ms=1)
    plc.polls(drive, register=0, count=125, rate=100)
    plc.sends(scada, rate=3_000, size=1_200, delay_ms=0.5)  # shares the core with responses
    for master in (scada, plc):
        net.observe("modbus_latency", on=master, every=2)
        net.observe("bytes_received", on=master, every=2)
    net.observe("latency", on=scada, every=4)
    net.observe("queue_depth", on=core, every=1)
    net.observe("utilization", on=edge, every=4)
    return net.to_scenario(duration=40)


def messaging() -> Scenario:
    """MQTT only: two brokers, one behind a FIFO edge switch, with QoS 0 and
    1, one topic on both brokers, a topic nobody subscribes to and non-ASCII
    topic names (their length counts characters). Tagged bulk traffic shares
    the uplink."""
    net = Network("messaging")
    core = net.switch("core", ports=5, mac_table="topology")
    edge = net.switch("edge", ports=4, qos="fifo")  # learning
    plant = net.mqtt_broker("plant", ip="10.0.1.1")
    line = net.mqtt_broker("line", ip="10.0.2.1")
    hall = net.adapter("hall", ip="10.0.1.10")
    hmi = net.adapter("hmi", ip="10.0.1.20")
    scada = net.adapter("scada", ip="10.0.1.21")
    cell = net.adapter("cell", ip="10.0.2.10")
    historian = net.adapter("historian", ip="10.0.2.20")
    for node in (plant, hall, hmi, scada):
        net.link(node, core, speed=100, length=10)
    net.link(core, edge, speed=100, length=120)
    for node in (cell, historian, line):
        net.link(node, edge, speed=100, length=10)
    hall.publishes(plant, topic="hala/temp°C", rate=400, payload=32, qos=1)
    hall.publishes(plant, topic="hala/ciśnienie", rate=250, payload=200, delay_ms=0.4)
    cell.publishes(plant, topic="linia/stan", rate=200, payload=0, qos=1)
    cell.publishes(line, topic="linia/stan", rate=150, payload=900, delay_ms=1.1)
    cell.publishes(line, topic="debug", rate=100, payload=50, qos=1)  # routed nowhere
    plant.routes("hala/temp°C", to=[hmi, historian])
    plant.routes("hala/ciśnienie", to=[scada])
    plant.routes("linia/stan", to=[hmi])
    line.routes("linia/stan", to=[historian, hmi, scada])
    historian.sends(hmi, rate=2_000, size=1_400, priority=2, delay_ms=0.2)
    for sub in (hmi, scada, historian):
        net.observe("latency", on=sub, every=2)
    for pub in (hall, cell):
        net.observe("bytes_received", on=pub, every=4)  # their PUBACKs
    net.observe("throughput", on=historian, every=4)
    for broker in (plant, line):
        net.observe("broker_queue", on=broker, every=1)
    net.observe("utilization", on=plant, every=4)
    net.observe("queue_depth", on=edge, every=0.05)  # fan-out copies queue briefly
    return net.to_scenario(duration=40)


def cyclic() -> Scenario:
    """PROFINET RT only: two controllers with three ARs of different cycles,
    holds and start delays, one device behind a FIFO edge switch whose
    uplink a camera loads, so its frames jitter and its watchdog of one
    cycle expires in some cycles and not in others."""
    net = Network("cyclic")
    core = net.switch("core", ports=5, mac_table="topology")
    edge = net.switch("edge", ports=3, qos="fifo")  # learning
    plc = net.adapter("plc", ip="10.0.0.1")
    robot = net.adapter("robot", ip="10.0.0.2")
    drive = net.profinet_device("drive", ip="10.0.1.1")
    valves = net.profinet_device("valves", ip="10.0.1.2")
    axis = net.profinet_device("axis", ip="10.0.2.1")
    cam = net.adapter("cam", ip="10.0.2.2")
    for node in (plc, robot, drive, valves):
        net.link(node, core, speed=100, length=10)
    net.link(core, edge, speed=100, length=60)
    net.link(axis, edge, speed=100, length=5)
    net.link(cam, edge, speed=100, length=5)
    plc.controls(drive, cycle=1, inputs=100, outputs=40, delay_ms=0.25)
    plc.controls(valves, cycle=4, inputs=8, outputs=8, hold=2, delay_ms=1.5)
    robot.controls(axis, cycle=2, inputs=200, outputs=200, hold=1)
    cam.sends(robot, rate=2_900, size=1_500, delay_ms=0.1)  # shares the uplink with axis
    for node in (plc, robot, axis):
        net.observe("pn_latency", on=node, every=4)
        net.observe("pn_jitter", on=node, every=4)
        net.observe("pn_watchdog_expiries", on=node, every=4)
    net.observe("pn_latency", on=valves, every=8)
    net.observe("latency", on=robot, every=4)
    return net.to_scenario(duration=60)


def protocols() -> Scenario:
    """Modbus polling and MQTT publish/subscribe across a switch, with a
    FIFO switch."""
    net = Network("protocols")
    sw = net.switch("sw", ports=5, qos="fifo")
    scada = net.adapter("scada", ip="10.0.0.1")
    meter = net.modbus_slave("meter", ip="10.0.0.2", unit_id=3)
    sensor = net.adapter("sensor", ip="10.0.0.3")
    broker = net.mqtt_broker("broker", ip="10.0.0.4")
    hmi = net.adapter("hmi", ip="10.0.0.5")
    for node in (scada, meter, sensor, broker, hmi):
        net.link(node, sw, speed=100, length=20)
    scada.polls(meter, register=0, count=60, rate=400)
    broker.routes("plant/temp", to=[hmi, scada])
    sensor.publishes(broker, topic="plant/temp", rate=300, payload=64, qos=1)
    sensor.publishes(broker, topic="plant/other", rate=100, payload=16, delay_ms=0.7)
    net.observe("modbus_latency", on=scada, every=5)
    net.observe("latency", on=hmi, every=5)
    net.observe("bytes_received", on=scada, every=5)
    net.observe("broker_queue", on=broker, every=1)
    return net.to_scenario(duration=60)


def tail_drop() -> Scenario:
    """Ethernet and PROFINET through bounded switch buffers (ADR-0011): a
    learning core that floods to a bounded port, a FIFO edge switch, two
    sources whose frames reach a full queue at the same instants, priority
    frames dropped by tail drop, and a watchdog that expires on loss."""
    net = Network("tail-drop")
    core = net.switch("core", ports=4, buffer=8 * 1_500)
    # 5 frames of 1 500 B leave 50 B: too little for a 92 B PROFINET frame
    edge = net.switch("edge", ports=5, qos="fifo", buffer=5 * 1_500 + 50)
    plc = net.adapter("plc", ip="10.0.0.1")
    io = net.profinet_device("io", ip="10.0.0.2")
    left = net.adapter("left", ip="10.0.0.3")
    right = net.adapter("right", ip="10.0.0.4")
    srv = net.adapter("srv", ip="10.0.0.5")
    quiet = net.adapter("quiet", ip="10.0.0.6")
    cam = net.adapter("cam", ip="10.0.0.7")
    net.link(left, core, speed=1_000, length=5)
    net.link(right, core, speed=1_000, length=5)
    net.link(srv, core, speed=100, length=10)
    net.link(core, edge, speed=100, length=50)
    net.link(plc, edge, speed=100, length=10)
    net.link(io, edge, speed=100, length=10)
    net.link(quiet, edge, speed=100, length=10)
    net.link(cam, edge, speed=1_000, length=10)
    plc.controls(io, cycle=1, inputs=64, outputs=64, hold=2)
    # the same rate and start: their frames reach core's port to srv together
    left.sends(srv, rate=5_000, size=1_500)
    right.sends(srv, rate=5_000, size=1_500)
    right.sends(srv, rate=2_000, size=200, priority=5, delay_ms=0.05)
    # to quiet, which never sends: core floods these, to srv's port as well
    left.sends(quiet, rate=3_000, size=1_200, delay_ms=0.3)
    left.sends(plc, rate=2_000, size=1_500, delay_ms=0.1)
    # with left's, 129 % of plc's port: PROFINET inputs are dropped there
    cam.sends(plc, rate=8_500, size=1_500, delay_ms=0.02)
    net.observe("drops", on=core, every=2)
    net.observe("drops_total", on=core, every=2)
    net.observe("drops_total", on=edge, every=2)
    net.observe("queue_depth", on=core, every=1)
    net.observe("frames_sent", on=left, every=2)
    net.observe("frames_received", on=srv, every=2)
    net.observe("frames_received", on=quiet, every=2)
    net.observe("latency", on=srv, every=2)
    net.observe("pn_watchdog_expiries", on=plc, every=2)
    net.observe("pn_latency", on=plc, every=2)
    return net.to_scenario(duration=40)


def lossy_protocols() -> Scenario:
    """Modbus polls and MQTT messages through a bounded port overloaded by
    a constant flow: lost requests, responses and PUBLISH copies."""
    net = Network("lossy-protocols")
    sw = net.switch("sw", ports=5, buffer=6 * 1_500 + 40)
    scada = net.adapter("scada", ip="10.0.0.1")
    meter = net.modbus_slave("meter", ip="10.0.0.2", unit_id=3)
    broker = net.mqtt_broker("broker", ip="10.0.0.3")
    sensor = net.adapter("sensor", ip="10.0.0.4")
    cam = net.adapter("cam", ip="10.0.0.5")
    net.link(scada, sw, speed=100, length=20)
    for node in (meter, broker, sensor, cam):
        net.link(node, sw, speed=1_000, length=20)
    cam.sends(scada, rate=9_000, size=1_500)  # 110 % of scada's port
    scada.polls(meter, register=0, count=20, rate=500)
    sensor.publishes(broker, topic="cell/temp", rate=400, payload=40, qos=1)
    broker.routes("cell/temp", to=[scada])
    net.observe("modbus_unanswered", on=scada, every=2)
    net.observe("modbus_latency", on=scada, every=2)
    net.observe("latency", on=scada, every=2)
    net.observe("frames_received", on=scada, every=2)
    net.observe("drops_total", on=sw, every=2)
    return net.to_scenario(duration=40)


def poll_timeouts() -> Scenario:
    """Polls with one request in flight (ADR-0012) through a bounded port
    overloaded by a constant flow: lost responses time out, late ones are
    discarded, and poll instants are skipped."""
    net = Network("poll-timeouts")
    sw = net.switch("sw", ports=5, buffer=6 * 1_500 + 40)
    scada = net.adapter("scada", ip="10.0.0.1")
    meter = net.modbus_slave("meter", ip="10.0.0.2", unit_id=3)
    gauge = net.modbus_slave("gauge", ip="10.0.0.3", unit_id=4)
    valve = net.modbus_slave("valve", ip="10.0.0.4", unit_id=5)
    cam = net.adapter("cam", ip="10.0.0.5")
    net.link(scada, sw, speed=100, length=20)
    for node in (meter, gauge, valve, cam):
        net.link(node, sw, speed=1_000, length=20)
    cam.sends(scada, rate=12_000, size=1_500)  # 146 % of scada's port
    scada.polls(meter, register=0, count=20, rate=500, outstanding=1, timeout_ms=3)
    # under the queueing delay: some responses are late
    scada.polls(gauge, register=0, count=8, rate=1_000, outstanding=1, timeout_ms=0.3)
    scada.polls(valve, register=0, count=2, rate=400)  # open loop, for contrast
    net.observe("modbus_timeouts", on=scada, every=2)
    net.observe("modbus_skipped", on=scada, every=2)
    net.observe("modbus_unanswered", on=scada, every=2)
    net.observe("modbus_latency", on=scada, every=2)
    net.observe("drops_total", on=sw, every=2)
    return net.to_scenario(duration=40)


def poll_tie() -> Scenario:
    """Round trips of exactly one poll period: each response arrives at the
    instant of the next poll, which it does not free; and a timeout of
    exactly the round trip, at which the response is late (ADR-0012)."""
    net = Network("poll-tie")
    sw = net.switch("sw", ports=4)
    hmi = net.adapter("hmi", ip="10.0.0.1")
    plc = net.adapter("plc", ip="10.0.0.2")
    drive = net.modbus_slave("drive", ip="10.0.0.3", unit_id=1)
    pump = net.modbus_slave("pump", ip="10.0.0.4", unit_id=2)
    # 632 m at 100 Mb/s: a request and a 10-register response take 40 us
    for node in (hmi, plc, drive, pump):
        net.link(node, sw, speed=100, length=632)
    hmi.polls(drive, register=0, count=10, rate=25_000, outstanding=1)
    plc.polls(pump, register=0, count=10, rate=25_000, outstanding=1, timeout_ms=0.04)
    net.observe("modbus_latency", on=hmi, every=0.1)
    net.observe("modbus_skipped", on=hmi, every=0.1)
    net.observe("modbus_unanswered", on=hmi, every=0.1)
    net.observe("modbus_timeouts", on=plc, every=0.1)
    net.observe("modbus_skipped", on=plc, every=0.1)
    net.observe("frames_received", on=plc, every=0.1)
    return net.to_scenario(duration=2)


def ingress_drops() -> Scenario:
    """Ingress accounts and limits in frames (ADR-0013): a switch whose
    ingress ports hold 3 frames each and whose egress ports hold 5 frames;
    two constant sources whose frames reach the full port at the same
    instants; frames flooded to a station behind a second switch, at a full
    ingress account; and an edge switch with an ingress limit in bytes next
    to an egress limit in frames, where a local camera overloads the PROFINET
    device's port."""
    net = Network("ingress-drops")
    core = net.switch("core", ports=5, ingress_buffer=Frames(3), buffer=Frames(5))
    edge = net.switch("edge", ports=4, qos="fifo", ingress_buffer=3 * 1_000, buffer=Frames(4))
    left = net.adapter("left", ip="10.0.0.1")
    right = net.adapter("right", ip="10.0.0.2")
    srv = net.adapter("srv", ip="10.0.0.3")
    plc = net.adapter("plc", ip="10.0.0.4")
    io = net.profinet_device("io", ip="10.0.0.5")
    quiet = net.adapter("quiet", ip="10.0.0.6")
    cam = net.adapter("cam", ip="10.0.0.7")
    net.link(left, core, speed=1_000, length=5)
    net.link(right, core, speed=1_000, length=5)
    net.link(srv, core, speed=100, length=10)
    net.link(plc, core, speed=100, length=10)
    net.link(core, edge, speed=100, length=50)
    net.link(io, edge, speed=100, length=10)
    net.link(quiet, edge, speed=100, length=10)
    net.link(cam, edge, speed=1_000, length=10)
    plc.controls(io, cycle=1, inputs=64, outputs=64, hold=2)
    # the same rate and start: their frames reach core's port to srv together
    left.sends(srv, rate=5_000, size=1_500)
    right.sends(srv, rate=5_000, size=1_500)
    right.sends(srv, rate=3_000, size=64, priority=5, delay_ms=0.05)
    # to quiet, which never sends: core floods these to every other port
    left.sends(quiet, rate=4_000, size=1_200, delay_ms=0.3)
    right.sends(io, rate=6_000, size=1_000, delay_ms=0.1)
    cam.sends(io, rate=7_000, size=1_000, delay_ms=0.02)  # with right's: 104 % of io's port
    net.observe("drops", on=core, every=2)
    net.observe("ingress_drops_total", on=core, every=2)
    net.observe("egress_drops_total", on=core, every=2)
    net.observe("ingress_drops_total", on=edge, every=2)
    net.observe("egress_drops_total", on=edge, every=2)
    net.observe("queue_depth", on=core, every=1)
    net.observe("frames_received", on=srv, every=2)
    net.observe("frames_received", on=quiet, every=2)
    net.observe("latency", on=srv, every=2)
    net.observe("pn_watchdog_expiries", on=plc, every=2)
    return net.to_scenario(duration=40)


def ingress_tie() -> Scenario:
    """Frames of 1242 B every 100 us into one frame of ingress: each takes
    960 ns of gap more than its interval, so arrivals fall on the instants
    the transmitter takes a frame, where they fit only because that frame
    has left the account (ADR-0013)."""
    net = Network("ingress-tie")
    sw = net.switch("sw", ports=3, ingress_buffer=Frames(1))
    a = net.adapter("a", ip="10.0.0.1")
    b = net.adapter("b", ip="10.0.0.2")
    c = net.adapter("c", ip="10.0.0.3")
    net.link(a, sw, speed=1_000, length=5)
    net.link(b, sw, speed=100, length=5)
    net.link(c, sw, speed=100, length=5)
    a.sends(b, rate=10_000, size=1_242)
    c.sends(b, rate=500, size=300)
    net.observe("ingress_drops_total", on=sw, every=1)
    net.observe("frames_received", on=b, every=1)
    net.observe("latency", on=b, every=1)
    return net.to_scenario(duration=200)


def station_flows() -> Scenario:
    """Flows from and to stations other than adapters (ADR-0013): a Modbus
    slave that also sends UDP on its one port, through an ingress limit in
    frames, a second slave beside it, and the Modbus metrics of each."""
    net = Network("station-flows")
    sw = net.switch("sw", ports=5, ingress_buffer=Frames(6))
    pi = net.modbus_slave("pi", ip="10.0.0.1", unit_id=1)
    relay = net.modbus_slave("relay", ip="10.0.0.3", unit_id=2)
    laptop = net.adapter("laptop", ip="10.0.0.2")
    broker = net.mqtt_broker("broker", ip="10.0.0.4")
    device = net.profinet_device("device", ip="10.0.0.5")
    net.link(pi, sw, speed=1_000, length=2)
    net.link(relay, sw, speed=1_000, length=2)
    net.link(laptop, sw, speed=100, length=2)
    net.link(broker, sw, speed=100, length=2)
    net.link(device, sw, speed=100, length=2)
    pi.sends(laptop, rate=9_500, size=1_500)  # 116 % of the laptop's port
    broker.sends(device, rate=1_000, size=200)
    device.sends(relay, rate=500, size=100)
    laptop.polls(pi, register=0, count=10, rate=1_000, outstanding=1, timeout_ms=2)
    laptop.polls(relay, register=0, count=10, rate=500, outstanding=1, timeout_ms=2)
    for slave in (pi, relay):
        for metric in ("modbus_latency", "modbus_unanswered", "modbus_timeouts", "modbus_skipped"):
            net.observe(metric, on=slave, every=2)
    net.observe("frames_sent", on=pi, every=2)
    net.observe("bytes_sent", on=device, every=2)
    net.observe("modbus_latency", on=laptop, every=2)
    net.observe("ingress_drops_total", on=sw, every=2)
    return net.to_scenario(duration=40)


def cells_mixed() -> Scenario:
    """Limits in cells and resume levels (ADR-0014): mixed frame sizes into
    a switch whose ingress ports hold 24 cells of 128 B and resume at 16,
    and whose egress ports hold 40 cells and resume at 30; PROFINET frames
    beside them; and a FIFO edge switch with a resume level in bytes, which
    a local camera overloads."""
    net = Network("cells-mixed")
    core = net.switch(
        "core",
        ports=4,
        cell=128,
        ingress_buffer=Cells(24),
        ingress_resume=Cells(16),
        buffer=Cells(40),
        resume=Cells(30),
    )
    edge = net.switch("edge", ports=4, qos="fifo", buffer=6_000, resume=3_000)
    left = net.adapter("left", ip="10.0.0.1")
    right = net.adapter("right", ip="10.0.0.2")
    srv = net.adapter("srv", ip="10.0.0.3")
    plc = net.adapter("plc", ip="10.0.0.4")
    io = net.profinet_device("io", ip="10.0.0.5")
    cam = net.adapter("cam", ip="10.0.0.6")
    net.link(left, core, speed=1_000, length=5)
    net.link(right, core, speed=1_000, length=5)
    net.link(srv, core, speed=100, length=10)
    net.link(core, edge, speed=100, length=20)
    net.link(plc, edge, speed=100, length=10)
    net.link(io, edge, speed=100, length=10)
    net.link(cam, edge, speed=1_000, length=10)
    plc.controls(io, cycle=1, inputs=64, outputs=64, hold=2)
    cam.sends(plc, rate=7_000, size=1_200, pattern="constant", delay_ms=0.01)
    left.sends(srv, rate=6_000, size=1_500)
    left.sends(srv, rate=8_000, size=200, priority=4, delay_ms=0.05)
    right.sends(srv, rate=3_000, size=600)
    right.sends(plc, rate=9_000, size=1_200, delay_ms=0.02)
    for scope in ("ingress", "egress"):
        for metric in ("drops_total", "drop_episodes_total", "drop_time_total"):
            net.observe(f"{scope}_{metric}", on=core, every=2)
    net.observe("egress_drops_total", on=edge, every=2)
    net.observe("egress_drop_episodes_total", on=edge, every=2)
    net.observe("egress_drop_time_total", on=edge, every=2)
    net.observe("queue_depth", on=core, every=1)
    net.observe("frames_received", on=srv, every=2)
    net.observe("latency", on=srv, every=2)
    net.observe("pn_watchdog_expiries", on=plc, every=2)
    return net.to_scenario(duration=40)


def hysteresis_tie() -> Scenario:
    """A drop state entered and left at the instants of arrivals (ADR-0014):
    two constant sources of 1230 B frames into one 100 Mb/s port, which
    takes a frame every 100 us, B's link long enough (99 050 ns) that its
    frames arrive exactly when the port takes one."""
    net = Network("hysteresis-tie")
    sw = net.switch(
        "sw", ports=3, ingress_buffer=Frames(3), ingress_resume=Frames(1), mac_table="topology"
    )
    a = net.adapter("a", ip="10.0.0.1")
    b = net.adapter("b", ip="10.0.0.2")
    sink = net.adapter("sink", ip="10.0.0.3")
    net.link(a, sw, speed=1_000, length=2)
    net.link(b, sw, speed=1_000, length=19_810)
    net.link(sink, sw, speed=100, length=2)
    a.sends(sink, rate=10_000, size=1_230)
    b.sends(sink, rate=10_000, size=1_230)
    for metric in ("ingress_drops_total", "ingress_drop_episodes_total", "ingress_drop_time_total"):
        net.observe(metric, on=sw, every=1)
    net.observe("frames_received", on=sink, every=1)
    net.observe("latency", on=sink, every=1)
    return net.to_scenario(duration=20)


def flood_drop_state() -> Scenario:
    """Flooding during a drop state (ADR-0014): frames to a station behind a
    second switch are flooded, while one egress port is in its drop state and
    an ingress port in its own: the copy for that port is dropped, the others
    are not, and an ingress drop state drops every copy."""
    net = Network("flood-drop-state")
    sw = net.switch(
        "sw",
        ports=4,
        buffer=Frames(6),
        resume=Frames(2),
        ingress_buffer=Frames(5),
        ingress_resume=Frames(2),
    )
    far = net.switch("far", ports=2)
    a = net.adapter("a", ip="10.0.0.1")
    c = net.adapter("c", ip="10.0.0.3")
    d = net.adapter("d", ip="10.0.0.4")
    b = net.adapter("b", ip="10.0.0.2")
    net.link(a, sw, speed=1_000, length=5)
    net.link(c, sw, speed=100, length=5)
    net.link(d, sw, speed=1_000, length=5)
    net.link(sw, far, speed=100, length=5)
    net.link(b, far, speed=100, length=5)
    a.sends(b, rate=9_000, size=1_500)
    d.sends(c, rate=9_000, size=1_400, delay_ms=0.03)
    for scope in ("ingress", "egress"):
        for metric in ("drops_total", "drop_episodes_total", "drop_time_total"):
            net.observe(f"{scope}_{metric}", on=sw, every=2)
    net.observe("frames_received", on=b, every=2)
    net.observe("frames_received", on=c, every=2)
    return net.to_scenario(duration=40)


def pool_two_sources(drop: str | None = None, count: str | None = None) -> Scenario:
    """A shared pool (ADR-0015): two constant sources fill a pool of 60
    cells of 128 B beyond reserves of 6, with drop states ended by a drain
    of 36 cells; a light port of small frames is admitted in its reserve
    while the pool is full; PROFINET beside them. With *drop* "switch", the
    drop state is the switch's (ADR-0016): both sources are refused in one
    episode, and the light port is admitted in its reserve in it. With
    *count* "net", the light port's frames admitted in it delay its end
    (ADR-0017)."""
    name = "pool-two-sources" if drop is None else "switch-drop-two-ports"
    net = Network(name if count is None else "drain-net-two-ports")
    sw = net.switch(
        "sw",
        ports=6,
        cell=128,
        pool=Cells(60),
        ingress_reserve=Cells(6),
        ingress_drain=Cells(36),
        ingress_drop=drop,  # type: ignore[arg-type]
        ingress_drain_count=count,  # type: ignore[arg-type]
    )
    left = net.adapter("left", ip="10.0.0.1")
    right = net.adapter("right", ip="10.0.0.2")
    light = net.adapter("light", ip="10.0.0.3")
    srv = net.adapter("srv", ip="10.0.0.4")
    plc = net.adapter("plc", ip="10.0.0.5")
    io = net.profinet_device("io", ip="10.0.0.6")
    net.link(left, sw, speed=1_000, length=5)
    net.link(right, sw, speed=1_000, length=7)
    net.link(light, sw, speed=1_000, length=9)
    net.link(srv, sw, speed=100, length=10)
    net.link(plc, sw, speed=100, length=10)
    net.link(io, sw, speed=100, length=10)
    plc.controls(io, cycle=1, inputs=64, outputs=64, hold=2)
    left.sends(srv, rate=5_000, size=1_500)
    right.sends(srv, rate=4_500, size=1_400, delay_ms=0.03)
    light.sends(srv, rate=2_000, size=64, delay_ms=0.01)
    net.observe("ingress_drops_total", on=sw, every=2)
    net.observe("ingress_drop_episodes_total", on=sw, every=2)
    net.observe("ingress_drop_time_total", on=sw, every=2)
    net.observe("pool_occupancy", on=sw, every=0.5)
    net.observe("frames_received", on=srv, every=2)
    net.observe("latency", on=srv, every=2)
    net.observe("pn_watchdog_expiries", on=plc, every=2)
    return net.to_scenario(duration=40)


def drain_tie(drop: str | None = None) -> Scenario:
    """Drop states ended by a drain at the instants of arrivals (ADR-0015):
    two constant sources of 1230 B frames into one 100 Mb/s port, which takes
    a frame every 100 us, B's link long enough (99 050 ns) that its frames
    arrive exactly when the port takes one. With *drop* "switch", the
    switch's state ends there (ADR-0016)."""
    net = Network("drain-tie" if drop is None else "switch-drop-tie")
    sw = net.switch(
        "sw",
        ports=3,
        pool=Frames(4),
        ingress_reserve=Frames(1),
        ingress_drain=Frames(2),
        ingress_drop=drop,  # type: ignore[arg-type]
        mac_table="topology",
    )
    a = net.adapter("a", ip="10.0.0.1")
    b = net.adapter("b", ip="10.0.0.2")
    sink = net.adapter("sink", ip="10.0.0.3")
    net.link(a, sw, speed=1_000, length=2)
    net.link(b, sw, speed=1_000, length=19_810)
    net.link(sink, sw, speed=100, length=2)
    a.sends(sink, rate=10_000, size=1_230)
    b.sends(sink, rate=10_000, size=1_230)
    for metric in ("ingress_drops_total", "ingress_drop_episodes_total", "pool_occupancy"):
        net.observe(metric, on=sw, every=1)
    net.observe("frames_received", on=sink, every=1)
    net.observe("latency", on=sink, every=1)
    return net.to_scenario(duration=20)


def drain_net_tie(count: str | None = "net") -> Scenario:
    """The drain counted net at the instants of arrivals (ADR-0017):
    drain-tie's grid, a port taking a 1230 B frame every 100 us, with A at
    10 000/s and B a light source at 2 500/s whose frames arrive exactly
    when the port takes one and always fit in B's reserve. B's frames
    admitted in the state delay its end, so one of them arrives at the
    release at which the switch has freed the drain: with "freed" it finds
    the state ended, with "net" it is admitted in it."""
    net = Network("drain-net-tie")
    sw = net.switch(
        "sw",
        ports=3,
        pool=Frames(6),
        ingress_reserve=Frames(4),
        ingress_drain=Frames(6),
        ingress_drop="switch",
        ingress_drain_count=count,  # type: ignore[arg-type]
        mac_table="topology",
    )
    a = net.adapter("a", ip="10.0.0.1")
    b = net.adapter("b", ip="10.0.0.2")
    sink = net.adapter("sink", ip="10.0.0.3")
    net.link(a, sw, speed=1_000, length=2)
    net.link(b, sw, speed=1_000, length=19_810)
    net.link(sink, sw, speed=100, length=2)
    a.sends(sink, rate=10_000, size=1_230)
    b.sends(sink, rate=2_500, size=1_230)
    for metric in (
        "ingress_drops_total",
        "ingress_drop_episodes_total",
        "ingress_drop_time_total",
        "pool_occupancy",
    ):
        net.observe(metric, on=sw, every=1)
    net.observe("frames_received", on=sink, every=1)
    net.observe("latency", on=sink, every=1)
    return net.to_scenario(duration=20)


def flood_full_pool(drop: str | None = None, count: str | None = None) -> Scenario:
    """Flooding with a full pool (ADR-0015): frames to a station behind a
    second switch are flooded while another source keeps the pool full; a
    flooded frame is charged once, to its port's reserve and the pool, and
    an egress limit in bytes stands beside the pool. With *drop* "switch",
    flooded frames are decided in the switch's state (ADR-0016). With
    *count* "net", a flooded frame admitted in it counts once against its
    drain (ADR-0017)."""
    name = "flood-full-pool" if drop is None else "switch-drop-flood"
    net = Network(name if count is None else "drain-net-flood")
    sw = net.switch(
        "sw",
        ports=4,
        pool=Frames(8),
        ingress_reserve=Frames(2),
        ingress_drain=Frames(4),
        ingress_drop=drop,  # type: ignore[arg-type]
        ingress_drain_count=count,  # type: ignore[arg-type]
        buffer=14 * 1_500,
    )
    far = net.switch("far", ports=2)
    a = net.adapter("a", ip="10.0.0.1")
    c = net.adapter("c", ip="10.0.0.3")
    d = net.adapter("d", ip="10.0.0.4")
    b = net.adapter("b", ip="10.0.0.2")
    net.link(a, sw, speed=1_000, length=5)
    net.link(c, sw, speed=100, length=5)
    net.link(d, sw, speed=1_000, length=5)
    net.link(sw, far, speed=100, length=5)
    net.link(b, far, speed=100, length=5)
    a.sends(b, rate=6_000, size=1_500)
    d.sends(c, rate=9_000, size=1_400, delay_ms=0.03)
    for metric in ("ingress_drops_total", "egress_drops_total", "ingress_drop_episodes_total"):
        net.observe(metric, on=sw, every=2)
    net.observe("pool_occupancy", on=sw, every=1)
    net.observe("frames_received", on=b, every=2)
    net.observe("frames_received", on=c, every=2)
    return net.to_scenario(duration=40)


def random_drops() -> Scenario:
    """Poisson traffic into a bounded port at 150 % of its link: the buffer
    is nearly always full, so delay is capped and its mean is precise."""
    net = Network("random-drops")
    sw = net.switch("sw", ports=3, buffer=12 * 1_518)
    srv = net.adapter("srv", ip="10.0.0.1")
    net.link(srv, sw, speed=100, length=5)
    for i in (2, 3):
        host = net.adapter(f"h{i}", ip=f"10.0.0.{i}")
        net.link(host, sw, speed=1_000, length=10)
        host.sends(srv, rate=0.75 * 100e6 / (1_538 * 8), size=1_518, pattern="poisson")
    for metric in ("throughput", "latency", "frames_received"):
        net.observe(metric, on=srv, every=20)
    return net.to_scenario(duration=1_000, seed=23)


def light_port(
    name: str,
    rates: tuple[float, float, float],
    *,
    alpha: float | None,
    mark: int,
    drain: int,
    count: str = "total",
    sizes: tuple[int, int, int] = (1_518, 1_518, 1_518),
    lengths: tuple[float, float, float] = (2, 17, 331),
    duration: float = 40,
) -> Scenario:
    """The protection of a light port (ADR-0017 Part 2): three constant
    sources at 1 Gb/s into one 100 Mb/s port, cells of 128 B, a pool of 120
    cells beside reserves of 24, the switch's drop state counted net, its
    pool's use counted by *count*, a dynamic threshold *alpha* and a mark at
    *mark* cells. The link lengths set the sources' phases."""
    net = Network(name)
    sw = net.switch(
        "sw",
        ports=4,
        cell=128,
        pool=Cells(120),
        ingress_reserve=Cells(24),
        ingress_drain=Cells(drain),
        ingress_drop="switch",
        ingress_drain_count="net",
        ingress_pool_count=count,  # type: ignore[arg-type]
        ingress_alpha=alpha,
        ingress_mark=Cells(mark),
        mac_table="topology",
    )
    sink = net.adapter("sink", ip="10.0.0.99")
    for i, (rate, size, length) in enumerate(zip(rates, sizes, lengths, strict=True)):
        source = net.adapter(f"s{i}", ip=f"10.0.0.{i + 1}")
        net.link(source, sw, speed=1_000, length=length)
        source.sends(sink, rate=rate, size=size)
    net.link(sink, sw, speed=100, length=2)
    for metric in (
        "ingress_drops_total",
        "ingress_drop_episodes_total",
        "ingress_drop_time_total",
        "pool_occupancy",
    ):
        net.observe(metric, on=sw, every=1)
    net.observe("frames_received", on=sink, every=1)
    net.observe("latency", on=sink, every=1)
    return net.to_scenario(duration=duration)


LIGHT_PORT: dict[str, Callable[[], Scenario]] = {
    # a port above the level marked at the entry, though not refused, and a
    # marked port refused within its reserve
    "light-port-mark": lambda: light_port(
        "light-port-mark", (4_000, 3_500, 1_200), alpha=0.5, mark=36, drain=72, duration=60
    ),
    # an unmarked light port admitted in the state beyond its reserve
    "light-port-admitted": lambda: light_port(
        "light-port-admitted", (5_000, 2_500, 2_000), alpha=1.0, mark=72, drain=72
    ),
    # two near-equal heavy ports below the level: the one not refused at the
    # entry is unmarked, and marked at its misfit against the threshold
    "light-port-misfit": lambda: light_port(
        "light-port-misfit",
        (4_500, 4_000, 800),
        alpha=1.0,
        mark=96,
        drain=36,
        lengths=(2, 191, 57),
    ),
    # the pool's use counted by each port's excess, no threshold: a misfit
    # against the pool's room
    "light-port-excess": lambda: light_port(
        "light-port-excess",
        (5_000, 3_500, 2_000),
        alpha=None,
        mark=48,
        drain=72,
        count="excess",
        lengths=(2, 332, 334),
    ),
}


def fit_min(
    name: str,
    scope: str,
    *,
    resume: int | None = None,
    sizes: tuple[int, int] = (1_518, 200),
    rates: tuple[float, float] = (700, 2_000),
    duration: float = 200,
) -> Scenario:
    """Room for the largest frame (ADR-0018 Part 1): a heavy constant source
    of large frames and a light one of small frames into one 10 Mb/s port,
    cells of 256 B and ``fit_min=1518``. *scope* ``"egress"`` bounds the
    port's queue at 64 cells, as the XB005's, with an optional *resume*
    level, as the Phoenix's; ``"pool"`` bounds an ingress pool of 64 cells.
    A small frame is refused while fewer than 6 cells are free."""
    net = Network(name)
    limits: dict = (
        {"buffer": Cells(64), "resume": None if resume is None else Cells(resume)}
        if scope == "egress"
        else {"pool": Cells(64)}
    )
    sw = net.switch("sw", ports=3, cell=256, fit_min=1_518, mac_table="topology", **limits)
    sink = net.adapter("sink", ip="10.0.0.99")
    for i, (rate, size, length) in enumerate(zip(rates, sizes, (2, 77), strict=True)):
        source = net.adapter(f"s{i}", ip=f"10.0.0.{i + 1}")
        net.link(source, sw, speed=100, length=length)
        source.sends(sink, rate=rate, size=size)
    net.link(sink, sw, speed=10, length=2)
    kind = "egress" if scope == "egress" else "ingress"
    for metric in (f"{kind}_drops_total", f"{kind}_drop_episodes_total", "queue_depth"):
        net.observe(metric, on=sw, every=1)
    net.observe("frames_received", on=sink, every=1)
    net.observe("latency", on=sink, every=1)
    return net.to_scenario(duration=duration)


FIT_MIN: dict[str, Callable[[], Scenario]] = {
    # a small frame refused for lack of room for a large one, at the egress
    "fit-min-egress": lambda: fit_min("fit-min-egress", "egress"),
    # the same on an ingress pool
    "fit-min-pool": lambda: fit_min("fit-min-pool", "pool"),
    # and with a resume level: a refusal by the rule enters the drop state
    "fit-min-resume": lambda: fit_min("fit-min-resume", "egress", resume=32),
}


def random_load() -> Scenario:
    """Poisson and bursty traffic with IMIX sizes into one server port, at
    about 40 % of its link."""
    net = Network("random-load")
    sw = net.switch("sw", ports=4)
    srv = net.adapter("srv", ip="10.0.0.1")
    net.link(srv, sw, speed=100, length=5)
    for i, (pattern, rate) in enumerate(
        (("poisson", 4_000), ("bursty", 1_500), ("poisson", 4_000)), start=2
    ):
        host = net.adapter(f"h{i}", ip=f"10.0.0.{i}")
        net.link(host, sw, speed=100, length=10)
        host.sends(srv, rate=rate, size="imix", pattern=pattern)  # type: ignore[arg-type]
    for metric in ("throughput", "latency", "bytes_received"):
        net.observe(metric, on=srv, every=20)
    return net.to_scenario(duration=400, seed=11)


def batches() -> Scenario:
    """Batch arrivals with fixed and heavy-tailed group sizes, next to
    PROFINET traffic."""
    net = Network("batches")
    sw = net.switch("sw", ports=4)
    srv = net.adapter("srv", ip="10.0.0.1")
    plc = net.adapter("plc", ip="10.0.0.2")
    io = net.profinet_device("io", ip="10.0.0.3")
    cam = net.adapter("cam", ip="10.0.0.4")
    for node in (srv, plc, io, cam):
        net.link(node, sw, speed=100, length=10)
    plc.controls(io, cycle=4, inputs=20, outputs=20)
    cam.sends(srv, rate=4_000, size=1_200, pattern="batch", batch=4)
    cam.sends(plc, rate=1_000, size="imix", pattern="batch", batch="pareto:2.5")
    net.observe("latency", on=srv, every=20)
    net.observe("throughput", on=srv, every=20)
    net.observe("pn_latency", on=plc, every=20)
    net.observe("utilization", on=sw, every=20)
    return net.to_scenario(duration=1_000, seed=5)


def groups() -> Scenario:
    """Ethernet only, within the Rust MVP: batch arrivals with fixed,
    geometric and heavy-tailed group sizes, IMIX, and priorities."""
    net = Network("groups")
    sw = net.switch("sw", ports=4)
    srv = net.adapter("srv", ip="10.0.0.1")
    cam = net.adapter("cam", ip="10.0.0.2")
    log = net.adapter("log", ip="10.0.0.3")
    hmi = net.adapter("hmi", ip="10.0.0.4")
    for node in (srv, cam, log, hmi):
        net.link(node, sw, speed=100, length=10)
    cam.sends(srv, rate=3_000, size=1_000, pattern="batch", batch=4)
    log.sends(srv, rate=2_000, size="imix", pattern="batch", batch="geom:3", priority=2)
    hmi.sends(srv, rate=1_000, size=300, pattern="batch", batch="pareto:2.5", priority=5)
    net.observe("latency", on=srv, every=20)
    net.observe("throughput", on=srv, every=20)
    net.observe("bytes_received", on=srv, every=20)
    net.observe("utilization", on=sw, every=20)
    return net.to_scenario(duration=800, seed=17)


DETERMINISTIC: dict[str, Callable[[], Scenario]] = {
    "line": line,
    "priorities": priorities,
    "switching": switching,
    "bridging": bridging,
    "polling": polling,
    "messaging": messaging,
    "cyclic": cyclic,
    "protocols": protocols,
    "tail-drop": tail_drop,
    "lossy-protocols": lossy_protocols,
    "poll-timeouts": poll_timeouts,
    "poll-tie": poll_tie,
    "ingress-drops": ingress_drops,
    "ingress-tie": ingress_tie,
    "station-flows": station_flows,
    "cells-mixed": cells_mixed,
    "hysteresis-tie": hysteresis_tie,
    "flood-drop-state": flood_drop_state,
    "pool-two-sources": pool_two_sources,
    "drain-tie": drain_tie,
    "flood-full-pool": flood_full_pool,
    # ADR-0016: a drop state for the whole switch
    "switch-drop-two-ports": lambda: pool_two_sources("switch"),
    "switch-drop-tie": lambda: drain_tie("switch"),
    "switch-drop-flood": lambda: flood_full_pool("switch"),
    # ADR-0017: the drain of the switch's drop state counted net
    "drain-net-tie": drain_net_tie,
    "drain-net-two-ports": lambda: pool_two_sources("switch", "net"),
    "drain-net-flood": lambda: flood_full_pool("switch", "net"),
    # ADR-0017 Part 2: the protection of a light port
    **LIGHT_PORT,
    # ADR-0018 Part 1: room for the largest frame
    **FIT_MIN,
}
STOCHASTIC: dict[str, Callable[[], Scenario]] = {
    "random-load": random_load,
    "batches": batches,
    "groups": groups,
    "random-drops": random_drops,
}

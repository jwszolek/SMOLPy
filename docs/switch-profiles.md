# Switch Profiles

Three switches have been calibrated on one testbed and checked blind against it ([ADR-0014](adr/0014-buffer-cells-and-hysteresis.md) to [ADR-0018](adr/0018-three-switches.md)). Each profile is a set of ordinary switch parameters, not a keyword of the language. It describes **one unit, with one firmware and its default configuration, measured on one testbed**, not the vendor's specification.

| Switch | Parameters | Calibrated on | Blind check |
|---|---|---|---|
| TP-Link LS108GP | `cell=128 pool=740cells ingress_reserve=60cells ingress_drain=72cells ingress_drop=switch ingress_drain_count=net ingress_pool_count=total ingress_alpha=24 ingress_mark=204cells` | burst tests and loss runs (ADR-0014 to ADR-0016); the quick model's five campaigns (ADR-0017) | the light port's loss within 0.12 pp over 21 cases (ADR-0017) |
| Siemens SCALANCE XB005 | `cell=256 buffer=64cells fit_min=1518` | burst tests S1 and S2; the rule from the quick model (ADR-0018 §2, §3) | UDP of 1 518 B within 0.12 pp over 77 streams (tail drop); every stream within 0.28 pp with `fit_min` |
| Phoenix Contact FL SWITCH SMCS 4TX-PN | `cell=256 buffer=256cells resume=128cells` | burst tests S1, S1b and S2 (ADR-0018 §4) | UDP within 0.12 pp on night 1, 0.15 pp on a confirmation night |

**No switch's model carries over to another.** The LS108GP's parameters on the XB005 err by 4.3 points and give the opposite picture of a light stream, and the XB005's on the Phoenix err by 3 points.

## The testbed

The switch connects two Raspberry Pis, a Waveshare Modbus TCP module and a receiver:
- **Each Pi** is a Modbus TCP server and sends UDP streams to the receiver: Pi 1 Poisson frames of 1 518 B, Pi 2 frames of 64–1 518 B, constant or Poisson.
- **The receiver** polls the Pis and the Waveshare with one request in flight: every 10 ms for 10 registers on a 100 Mb/s port, every 100 ms for 4 on a 10 Mb/s port, and the Waveshare every 20 ms.
- **The links:** the Pis at 1 000 Mb/s on the LS108GP and at 100 Mb/s on the XB005 and the Phoenix; the receiver at 100 or 10 Mb/s, the bottleneck.
- **The loss** of a UDP stream is counted from its sequence numbers, and a poll is lost if its round trip is 200 ms or more: TCP retransmitted its request or response.

**The scenario** is `benchmarks.pool.testbed`. Its polls use `outstanding=1 timeout=200 phase=random` and its constant flows `phase=random` ([ADR-0018](adr/0018-three-switches.md) Part 2):
- **`timeout=200`** stands in for TCP's retransmission after its minimum RTO, as SimPy and Rust have no transport layer. A longer timeout silences a pair for longer than the hardware does.
- **`phase=random`** samples the sources' phases over the seeds, where at phase 0 a constant stream and periodic polls lock to each other.

## TP-Link LS108GP

```
switch sw ports=8 cell=128 pool=740cells ingress_reserve=60cells ingress_drain=72cells ingress_drop=switch ingress_drain_count=net ingress_pool_count=total ingress_alpha=24 ingress_mark=204cells
```

```python
sw = net.switch(
    "sw", ports=8, cell=128,
    pool=Cells(740), ingress_reserve=Cells(60), ingress_drain=Cells(72),
    ingress_drop="switch", ingress_drain_count="net",
    ingress_pool_count="total", ingress_alpha=24, ingress_mark=Cells(204),
)
```

- **The buffer** is one pool of cells of 128 B shared by the ports, with a reserve each ([ADR-0015](adr/0015-shared-pool-and-drain-resume.md)).
- **The drop state is the whole switch's** ([ADR-0016](adr/0016-switch-wide-drop-state.md)): two senders' loss runs overlap 96–97 %. It ends once the occupancy has fallen by 72 cells ([ADR-0017](adr/0017-drain-counted-net.md)).
- **A light port is protected** far beyond its reserve while a heavy one is refused (ADR-0017 Part 2).
- **Blind:** the light port's loss within 0.120 pp over the 21 cases of `2026-11-26_ciemno_mac`, the heavy port's within 0.086 pp; no Waveshare poll lost.
- **On the testbed's scenario with `timeout=200`** (below) the light port's loss is within 0.157 pp, 0.037 pp worse, while its Modbus polls improve from 0.65 to 0.54 pp. The timeout alone moves it; the phase does not. The timeout stays 200 ms on this switch, with no refit: the hardware's slow polls are TCP retransmissions at about 220 ms, and none waits 1 s ([ADR-0018](adr/0018-three-switches.md), Validation).
- **Known errors:** light frames of 5–6 cells in overload have loss runs that are too long (3.16 against 2.38); the largest error is 4.03 % against 3.33 %.

## Siemens SCALANCE XB005

```
switch sw ports=5 cell=256 buffer=64cells fit_min=1518
```

```python
sw = net.switch("sw", ports=5, cell=256, buffer=Cells(64), fit_min=1_518)
```

- **The buffer** is 16 KiB, 64 cells of 256 B: every frame size of a burst test gives about 62 cells. It has no hysteresis and no port reserve.
- **It is an egress buffer.** Modelled as an ingress pool it refuses the receiver's requests to the idle Pi ports, which the hardware does not.
- **A frame is admitted only with room for one of 1 518 B** (`fit_min`, [ADR-0018](adr/0018-three-switches.md) Part 1). On the hardware a light stream's loss hardly depends on its frame size, 9.7–11.6 % in overload from 128 B to 1 518 B. Under tail drop small frames slip into freed cells and lose several times less: 3.3 points of error, and up to 10.
- **Blind:** the streams of 1 518 B within 0.12 pp over 77 streams in four campaigns, with the parameters fitted to the burst tests alone. The small frames of `2026-12-01_xb005_male`, predicted before the measurement, within 0.98 pp, against 4.19 pp under tail drop.
- **A light stream loses more than the heavy one** here, 14.3 % against 3.4 % in one case, where the LS108GP protects it. The model reproduces this without assuming it: a heavy stream arriving near the egress's rate into a small tail-drop buffer takes every freed place.
- **Known errors:**
    - Modbus responses among dense UDP are lost too often: about 6 points with two senders, and most with one CBR sender just above the port's rate. At 830/s on a 10 Mb/s port the model loses 33–55 % of the responses where the hardware loses 13–18 %. No rule of the buffer tried removes it.
    - With 802.3x PAUSE on the hosts the XB005 drops nothing: it pauses the port that holds more, and the loss moves to the sender's own queue. PAUSE is not modelled; the profile is for PAUSE off.

## Phoenix Contact FL SWITCH SMCS 4TX-PN

```
switch sw ports=4 cell=256 buffer=256cells resume=128cells
```

```python
sw = net.switch("sw", ports=4, cell=256, buffer=Cells(256), resume=Cells(128))
```

- **The buffer** is 64 KiB, 256 cells of 256 B, four times the XB005's.
- **After an overflow it drops every frame until its queue has fallen to 128 cells.** A long burst arrives with a gap of about 217 frames of 1 518 B, so a longer burst gets more through: 48 frames for up to 256 sent, 144 for 1 024.
- **It is an egress buffer** ([Model Semantics §4](model-semantics.md#4-switches)). The switch loses no request to the Pis, 1.00 frame per poll on the receiver's port, so the hysteresis is the congested port's, not the switch's.
- **Blind:** night 1's 78 cases within 0.12 pp of UDP loss, and a confirmation night's 20 new cases within 0.15 pp, both from the burst tests alone, with criteria saved before the runs.
- **Firmware 2.20,** default configuration. It counts no drops in SNMP, but counts frames per port.

## Known exceptions on every switch

- **The Waveshare** never loses a Modbus response on the XB005 or the Phoenix: 0 of about 400 000, and 0 of 197 014 on the confirmation night. Every model loses its responses as the Pis': on the Phoenix 2.5 % on average and up to 9 %, on the XB005 9 % on average. Its port, its link speed, priority marks, TCP retransmission and its response time were ruled out: it is the module's own hardware. It is left out of the Modbus errors.
- **One unit each,** with its firmware and default configuration, on one testbed.

## Checking a profile

`python -m benchmarks switches` runs every case of each switch's campaigns on the testbed's scenario, 3 seeds × 60 s on SimPy, and compares each UDP stream and each Pi's Modbus polls with the hardware (`benchmarks/switches.py`):
- **the model's losses** are the switch's admission decisions, by ingress port and frame size: a Modbus response is a frame of a response's exact size;
- **the hardware's** are computed from the campaigns' runs as the testbed's analysis computes them: UDP from the clean runs' sequence numbers, a poll lost if its round trip is 200 ms or more;
- **the LS108GP** is checked as `benchmarks.light_port` checks it, by the light port's loss.

`python -m benchmarks switches-summary <file>` prints the tables. The results of 2026-12-04, with no refitting (`benchmarks/results/2026-12-04-0741-simpy-jaws-zbook-switches.json`), MAE in pp with the mean error in brackets:

| Switch | Cases | UDP | Modbus Pi | Modbus, CBR cases | Waveshare (hardware 0) |
|---|---|---|---|---|---|
| XB005 | 121 | 0.26 (−0.06), n = 226 | 4.17 (+3.98), n = 242 | 7.73 (+7.32), n = 46 | 9.04 |
| Phoenix | 98 | 0.09 (−0.01), n = 185 | 0.23 (−0.09), n = 196 | 0.31 (−0.10), n = 34 | 2.45 |

| LS108GP | Cases | Light port's loss | Modbus Pi |
|---|---|---|---|
| `2026-11-26_ciemno_mac`, blind | 21 | 0.157 (+0.101) | 0.54 (+0.54) |
| `2026-11-25_noc2_mac`, in the fit | 44 | 0.131 (+0.062) | 0.41 (+0.41) |

- **The XB005's UDP** per campaign: 0.55–0.58 pp on the smaller frames of `srednie` and `male`, 0.07–0.30 pp on the other campaigns.
- **The Phoenix's** per campaign: UDP 0.06–0.15 pp, Modbus 0.10–0.37 pp.

## Choosing the account

A congested egress port is modelled the same way by an egress buffer and by an ingress pool. The two differ for the frames to the other ports ([ADR-0018](adr/0018-three-switches.md) Part 4):
- **an egress buffer** refuses only what is queued to the congested port. The XB005 and the Phoenix behave so.
- **a drop state for the whole switch** refuses whatever enters beyond the reserves, towards any port. The LS108GP behaves so.

The test on a testbed is whether the frames towards an idle port, such as a master's requests, are lost while the congested port drops.

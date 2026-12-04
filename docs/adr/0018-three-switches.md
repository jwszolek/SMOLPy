# ADR-0018: Two More Switches: Room for the Largest Frame, a Random Phase for Periodic Sources, and Calibrated Switch Profiles

**Status:** Accepted (2026-12-04). Parts 1 and 2 are built on the three backends; Parts 3 and 4 are written. The XB005 and the Phoenix are validated against the hardware with no refitting. The LS108GP's light-port loss moves by 0.037 pp with the poll timeout, outside its sampling error (As built).  
**Date:** 2026-12-03  
**Amends:**
- ADR-0011, ADR-0013, ADR-0014: a frame's fit may test room for a larger frame than itself (`fit_min`), on every account of the switch.
- ADR-0012: the poll timeout of the testbed's scenarios, which stands in for TCP's retransmission timeout on SimPy and Rust.
- ADR-0007: new optional IR fields: `fit_min` on a switch, `phase` on a flow, a poll and a publish. The IR stays version 2.
- ADR-0004: the `smol-ns3` line format becomes version 10 (`fit_min`). The phase is resolved before the ns-3 input is written, so it needs no field there.
- [Model Semantics](../model-semantics.md) §4 (which account a switch's buffer is), §6 (the phase of periodic sources) and the open issues.

**Roadmap:** ADR-0011 to ADR-0017 were fitted and checked on one switch, the TP-Link LS108GP. This ADR adds two more, from other vendors, calibrated and checked blind in the same way.

---

## Context

### 1. Why two more switches

**One consumer switch is not a basis for a switch model.** ADR-0017's validation used the LS108GP only. Two industrial switches were put in its place on the same testbed:
- **Siemens SCALANCE XB005:** unmanaged, 5 ports, 10/100 Mb/s; from 2026-11-29 to 2026-12-01.
- **Phoenix Contact FL SWITCH SMCS 4TX-PN:** managed, PROFINET, 4 ports, 10/100 Mb/s; from 2026-12-01. It counts no drops in SNMP, but counts frames per port.

**The testbed is ADR-0017's,** with three changes:
- the Pis' links run at 100 Mb/s;
- EEE is off on every host (it made the Pis' links flap on the XB005);
- the receiver is the Mac mini, at 100 or 10 Mb/s.

The directories are under `stanowisko/pomiary/wyniki/`. The notes are `stanowisko/NOCE_XB005.md`, `stanowisko/NOCE_PHOENIX.md` and the `ANALIZA_XB005_*.md` files.

**The procedure is the same for each switch.**
1. **Burst tests,** before any stream is looked at:
   - S1: bursts of N frames of one size, for the capacity and its unit;
   - S1b: frames of 300–1 280 B;
   - S2: a burst from one port while another port overloads the egress, for a port reserve.
2. **A model fitted to the bursts only.**
3. **Stream campaigns predicted blind.** The predictions were saved before each campaign, with SHA-256 sums in `SHA256_przed_pomiarem.txt` (or `SHA256_kalibracja_przed_analiza.txt` when the campaign was measured before the calibration was done).

**The quick model.** The rules were searched in a quick event-driven simulator (`stanowisko/model/xb005_reguly.py`), not in SMOLPy:
- the receiver's port is store-and-forward with a pool of cells;
- each Pi's link serializes its UDP frames and its Modbus responses one after the other;
- the responses come at Poisson instants, at the poll rate.

### 2. The XB005: 64 cells of 256 B, tail drop

**S1.** Every frame size gives about 62 cells of 256 B. The buffer is 16 KiB: 64 × 256 B.

| Frame | Capacity [frames] | Cells of 256 B |
|---|---|---|
| 128 B | 62.3 | 62 |
| 256 B | 61.6 | 62 |
| 512 B | 31.2 | 62 |
| 1 024 B | 15.4 | 62 |
| 1 518 B | 10.2 | 61 |

**The XB005 has no hysteresis.** Once the buffer is full, the switch admits every tenth frame of a burst, at the rate the 10 Mb/s port drains it.

**S2: no port reserve.** Under overload from the other port, a burst of 2 frames of 1 518 B gets a median of 0 through with a CBR background, and 1 with a Poisson background.

**1 518 B streams, blind.** The model was SMOLPy 1.17: `pool=64cells cell=256`, no reserve, no drop state, so tail drop. It was taken from S1 and S2 only.

| Campaign | Streams | MAE | Largest error |
|---|---|---|---|
| `2026-11-30_xb005_ciemno` (new rates and totals) | 28 | 0.14 pp | 0.41 pp |
| `dwa2` (a repeat of night 1) | 24 | 0.13 pp | 0.23 pp |
| `jeden2` (one sender, 10 Mb/s) | 8 | 0.08 pp | 0.16 pp |
| `skala2` (10 Mb/s) | 18 | 0.08 pp | 0.36 pp |
| **All** | **77** | **0.12 pp** | all within 0.5 pp |

- **The model reproduces the hardware's penalty of a light stream.** On the XB005 a light stream loses several times more than the heavy one (o1500: 14.3 % against 3.4 %). The LS108GP protects it instead (0.25 % against 4.2 %).
    - The model does not assume this penalty.
    - It comes from a heavy stream arriving almost at the egress's rate into a very small tail-drop buffer, where it takes every freed place: the phase effect of tail-drop gateways (Floyd and Jacobson, 1992).
- **The LS108GP's model, carried over, was wrong** by 4.3 pp, and gave the opposite picture.

**Frames smaller than the largest are where tail drop fails.**
- The campaign `2026-11-30_xb005_srednie` has Pi 2's frames from 128 to 1 518 B, at the byte rate of 2 400/s (overload) or 4 040/s (ρ = 0.995) of 1 518 B.
- On the hardware, the light stream's loss hardly depends on its frame size: 9.7–11.6 % in overload, and 3.1–4.1 % at ρ = 0.995.
- In the model, small frames slip into freed cells and lose several times less: 1.3 % for 128 B frames in overload.
- Tail drop's MAE over the 32 streams is 3.34 pp, with a largest error of 10.4 pp.

### 3. The rule: a frame is admitted only if the largest frame would fit

**The family.** In the quick model, a frame is admitted if the buffer has at least max(H, its cells) free, for H = 1 to 6. H = 1 is tail drop. H = 6 means "room for a frame of 1 518 B". The rest was varied too:
- when the decision is taken: at the end of reception, or at its start with a reservation;
- when the cells are freed: at the start of transmission, at its end, or cell by cell;
- other rules: hysteresis, a drain, a threshold that depends on the other ports' presence, and a port reserve.

**The result** (`stanowisko/pomiary/wyniki/2026-11-30_xb005_reguly/ocena_bez_ws.txt`):
- targets from every XB005 stream campaign: 118 UDP streams, and the share of each Pi's Modbus polls answered late, at an RTT of 200 ms or more;
- 3 seeds × 60 s each;
- MAE in pp.

| Rule | UDP, all | UDP, 1 518 B | UDP, smaller frames | Modbus Pi |
|---|---|---|---|---|
| **H = 6, cells freed at the start of transmission (`H6_start`)** | **0.31** | **0.10** | **0.58** | 4.22 |
| H = 6 and a port reserve of 1 frame | 0.34 | 0.12 | 0.61 | 3.79 |
| H = 6, cells freed one by one | 0.34 | 0.14 | 0.59 | 5.40 |
| tail drop (H = 1) | 1.73–1.78 | 0.10–0.37 | 3.45–3.90 | 8.0–8.3 |

- **A reservation at the start of reception** improves nothing for Modbus (MAE about 5 pp) and makes UDP worse.
- **Hysteresis and a drain fail.** A dense stream of small frames takes cells as soon as the state ends, so it is never penalized. With mixed frames the MAE is at least 2.3 pp.
- **Small frames were checked blind.**
    - The campaign `2026-12-01_xb005_male` has Pi 2's frames of 64–192 B, predicted at 09:47 before the measurement.
    - H = 6 was best: MAE 0.98 pp, against 3.28 for H = 4 and 4.19 for tail drop.
    - The loss changes smoothly with the size, with no step at 128 B.
    - A Pi's Modbus responses are lost as often as its UDP frames: of96 loses 10.68 % against 10.64 %.

**`H6_start` is SMOLPy's accounting plus one rule.**
- SMOLPy already frees a frame's cells when its transmission starts (ADR-0013, ADR-0015: the frame being sent is not counted).
- The one difference is the fit: room for 6 cells, a frame of 1 518 B, whatever the frame's own size. The frame then takes only its own cells.
- A plausible mechanism is a switch that allocates its buffer before it knows the frame's length.

**The port reserve is withdrawn.**
- It was added after the fact, mainly to explain why the Waveshare never loses a response (§6).
- §6 shows that this is the module's own property, not the switch's.
- S2 does not tell the two apart: the mean error is 6.3 % of the burst without the reserve and 6.1 % with it.
- Without the Waveshare, UDP is slightly better without the reserve.

**What is left:**
- **Modbus responses among dense UDP from the same Pi** are lost about 6 pp too often with two senders (100 Mb/s: +6.0; 10 Mb/s: +6.4).
    - The model is pessimistic there.
    - No rule of the buffer tried removes the error, and the Phoenix does not have it (§4).
- **With 802.3x PAUSE on the hosts, the XB005 drops nothing.** It pauses the port that holds more, and the loss moves to the sender's own `fq_codel` queue. This is not modelled.

**SMOLPy has no such rule.** `stanowisko/model/smolpy_stanowisko.py` and `smolpy_faza.py` graft it on by replacing `engine._Account.fits`.

**SMOLPy with the graft, on every XB005 stream campaign:**
- night 1, night 2 and `male`: 121 cases, 226 UDP streams;
- 3 seeds × 60 s each, Part 2's phase and timeout (§5);
- `2026-12-02_phx_ocena/faza/ocena_xb005*.txt`.

The Modbus column is the share of polls lost, as the hardware measures it: the request or the response refused (`--z-zapytaniami`).

| SMOLPy, `cell=256`, `fit_min=1518` | UDP MAE (bias) | Modbus Pi MAE (bias) | Mac's requests refused |
|---|---|---|---|
| **egress buffer of the receiver's port, `buffer=64cells`** | **0.28 (−0.09)** | **4.35 (+4.15)** | 0 |
| an ingress pool for the whole switch, `pool=64cells` | 0.28 (−0.09) | 5.41 (+5.34) | 8.8 % on average, up to 44 % |

- **UDP fits whichever the scope,** within 0.28 pp over 226 streams. The quick model's `H6_start` gave 0.31 pp on its 118.
- **The scope shows in the Modbus polls.**
    - The pool refuses the receiver's requests to the idle Pi ports whenever it lacks room for a large frame.
    - The share of responses lost then understates the polls lost: 3.09 pp of MAE, with a bias of −2.64, because fewer responses are sent.
    - Counted per poll, the pool is worse than the egress buffer.
- **So the XB005, like the Phoenix, is an egress buffer** (Part 4).
- **Its Modbus error is the quick model's:** +4.15 pp of bias against +4.2 (the quick model's MAE, 4.22, is on its own 118 streams). It is larger in the cases with a CBR stream: 8.5 pp over their 46 comparisons. That is the XB005's pessimism for responses among dense UDP, above.

### 4. The Phoenix: 256 cells of 256 B, hysteresis to 128, on the egress port

**S1.** The frames received from a long burst:

| Frame | Frames received from a long burst |
|---|---|
| 64–256 B | 284 |
| 300–512 B | 142 |
| 580–768 B | 95 |
| 996–1 024 B | 71 |
| 1 280 B | 57 |
| 1 518 B | 48 |

- Each count is 256/k cells, plus what the 10 Mb/s port sent while the burst filled the buffer.
- **The XB005's cells, 4 times as many:** 64 KiB.

**After an overflow, the Phoenix drops every frame until its queue has fallen to 128 cells.**
- The sequence numbers received from a long burst show a continuous start, then a gap of about 217 frames of 1 518 B, then another continuous stretch.
- So a longer burst gets more through: 48 frames of 1 518 B for N ≤ 256, 72 for 384, and 144 for 1 024.
- The quick model with this hysteresis (U = 128) reproduces the bursts with a mean relative error of 0.8–0.9 %. Tail drop at 256 cells has 5.4 %.

**S2: no port reserve.** A burst from Pi 2 under overload from Pi 1 gets either a continuous start or nothing. That is one buffer with hysteresis: the burst arrives in the admitting phase or in the dropping one.

**Night 1, blind.** Models saved on 2026-12-02 at 07:35, before the streams were analysed.
- 78 cases in 5 campaigns, 234 clean runs out of 234.
- The LS108GP's and XB005's models were saved before the night, as predictions carried over from another switch.
- `stanowisko/pomiary/wyniki/2026-12-02_phx_ocena/`.

| Prediction | UDP MAE [pp] (n = 148) | Modbus Pi MAE [pp] (n = 156) |
|---|---|---|
| **Quick model: 256 cells, hysteresis to 128 (`phx_hist128`)** | **0.09** | **0.26–0.28** |
| Quick model: 256 cells, tail drop | 1.15 | 2.45 |
| Quick model: the XB005's rules, carried over | 2.9–3.0 | 2.4–11.2 (up to 58) |
| SMOLPy 1.17: the LS108GP's parameters | 0.99 | – |
| SMOLPy 1.17: the XB005's parameters | 2.97 | – |

- **The bursts alone are enough.** The streams are predicted within 0.1 pp, and the error has no sign bias.
- **Hysteresis is needed.** Without it the model loses almost no Modbus response. On the hardware the responses are lost as often as UDP.
- **No switch's model carries over to another.**

**The scope is the egress port, not the switch.** SMOLPy 1.17 can express the hysteresis in two ways. Both give UDP 0.12 pp on night 1.

| | Parameters | What it does in the state |
|---|---|---|
| **ADR-0014: the egress port's buffer, with a resume level** | `cell=256 buffer=256cells resume=128cells` | drops only the frames queued towards the receiver |
| ADR-0016/0017: a drop state for the whole switch | `pool=256cells ingress_drain=128cells ingress_drop=switch ingress_drain_count=net` | also drops the receiver's requests to the Pis and the Waveshare, 5 % of them at p870 |

- **The Phoenix loses no request.**
    - Its SNMP counters show 1.00 frame per poll on the receiver's port.
    - The Waveshare loses nothing.
- **So the scope is the egress port, and SMOLPy 1.17 expresses the Phoenix with no new code.**
    - The egress buffer gives Modbus MAE 0.82 pp, and 0.32 pp without the case `jeden/c830` (§5).
    - It differs from the quick model by 0.03 pp on UDP.

**The confirmation night,** 2026-12-03 (`2026-12-03_phx_potw10`, `_potw100`):
- 20 new cases (60 runs) of new loads, sender shares, Pi 2 frame sizes (64–1 246 B) and CBR totals;
- the quick model frozen on 2026-12-02;
- SMOLPy at commit f78baf7, with the egress buffer;
- predictions and criteria saved at 15:03:59, before the first run.

| Criterion, saved before | Result | |
|---|---|---|
| Quick model: UDP MAE ≤ 0.25, bias ≤ 0.2, Modbus MAE ≤ 0.6 | 0.09, −0.01, 0.29 | met |
| SMOLPy, egress buffer: UDP MAE ≤ 0.3 | 0.15 (Modbus 0.35) | met |
| Tail drop at 256 cells: Modbus worse than with hysteresis | 2.42 against 0.29 | met |
| Waveshare: no response lost | 0 of 197 014 | met |

### 5. Periodic sources lock in phase, and the poll timeout is too long

**`jeden/c830`:**
- one Pi sends CBR at 830/s, frames of 1 518 B, to a 10 Mb/s port (overload 1.02);
- the receiver polls both Pis every 100 ms;
- in SMOLPy, both Pis' responses are lost in 41.9 % in all three seeds, and the Waveshare's in 19 %;
- on the hardware: Pi 1 2.4–2.6 %, Pi 2 1.7–1.9 %, in each of the three runs of 180 s.

**On the hardware, the loss is a share of time.**
- The CBR's lost sequence numbers give a hysteresis cycle of 890 ± 19 frames, 1.07 s ± 23 ms, and a dropping window of 21.1 frames, 25 ms.
- The window is 2.4 % of the time, against UDP's 2.35 % and the polls' 1.7–2.6 %.
- The polls sample the cycle at random.

**In SMOLPy nothing is random.**
- A CBR flow and periodic polls start at their `delay`.
- The three seeds give the same run, and both Pis are polled at the same instants.

**And the poll timeout of the testbed's scenarios is 1 s, where the hardware recovers in about 215 ms.**
- On the hardware, Linux TCP retransmits a lost response after its RTO ≥ SRTT + 200 ms (ADR-0012), and the next polls follow.
- SimPy and Rust have no transport layer (ADR-0011).
- With `outstanding=1 timeout=1000`, a lost response silences its pair for 1 s: 10 poll instants at 10 Mb/s, 100 at 100 Mb/s.
- A cycle of 1.07 s against a silence of 1 s puts the next polls at a predictable phase of the next window.
- The skipped instants also shrink the count the loss is divided by.

**Tried on `c830`** (`stanowisko/model/smolpy_faza.py`):
- the Phoenix's egress buffer;
- 8–12 seeds × 60 s each;
- the response loss of each Pi, % (the hardware's 1.7–2.6).

| Variant | Mean | Per seed |
|---|---|---|
| phase 0, timeout 1 s (SMOLPy 1.17) | 41.9 | 41.9 every seed |
| random phase, timeout 1 s | 7.8 | 0.7–33 |
| random phase, each periodic instant jittered by up to 50 / 100 / 250 µs | 12.6 / 9.6 / 5.0 | 0–56 |
| random phase, the CBR's clock off by up to ±20 / 50 / 100 ppm | 6.2 / 5.1 / 4.3 | 0.2–22 |
| phase 0, timeout 200 ms | 3.77 | 3.77 every seed |
| no timeout, open-loop polls, random phase | 1.58 | 0–5.8 |
| **random phase, timeout 200 ms** | **2.40** | 0.7–6.8 |

- **The jitter is the Pis' own.**
    - A Pi's Modbus RTT at rest has a spread of 25 µs.
    - The Waveshare's response time is 7.8 ± 0.4 ms.
    - The Pi's send latency has a p90 of 250 µs (ADR-0017 §2).
    - None of this unlocks the phase.
- **What unlocks it is the timeout,** with the phase random per seed.

**Every Phoenix campaign,** the same way:
- the 98 cases of night 1 and of the confirmation night;
- the egress buffer, 3 seeds × 60 s each;
- the phase drawn per seed;
- the results in `2026-12-02_phx_ocena/faza/ocena_phx.txt`;
- MAE in pp, with the signed mean error in brackets.

| Variant | UDP (n = 185) | Modbus Pi (n = 196) | Modbus, CBR cases (n = 34) | Modbus, per campaign |
|---|---|---|---|---|
| phase 0, timeout 1 s (SMOLPy 1.17) | 0.13 (−0.07) | 0.72 (+0.22) | 2.73 | 0.19–0.61, and 5.41 in `jeden` |
| random phase, timeout 1 s | 0.12 (−0.07) | 0.33 (−0.06) | 0.55 | 0.21–0.90 |
| **random phase, timeout 200 ms** | **0.11 (−0.03)** | **0.22 (−0.08)** | **0.23** | 0.12–0.37 |

- **Both changes help, and the timeout most.** With both, every campaign improves, UDP included.
- **SMOLPy reaches the quick model,** whose Modbus MAE is 0.26–0.29 on the same cases.
- **On the confirmation night at 10 Mb/s,** the Modbus MAE falls from 0.61 to 0.37, and its bias from −0.40 to −0.14.
- **The Waveshare is unchanged,** at about 2.4 % of predicted loss, against 0 (§6).

### 6. The Waveshare is not a switch's property

**The Waveshare never loses a response on either switch:**
- the XB005: 0 of about 400 000;
- the Phoenix: 0 in every run, 197 014 polls on the confirmation night alone.

**Every model loses its responses like UDP's,** up to 7.7 % at the worst. The cause was sought on the Phoenix (`NOCE_PHOENIX.md`):

| Candidate | Test | Result |
|---|---|---|
| its port | the Waveshare's and Pi 1's cables swapped | the Waveshare 0 on its new port; the Pi on its old port loses as before |
| its 10 Mb/s link | Pi 2 forced to 10 Mb/s | Pi 2 loses as before |
| an 802.1p or DSCP mark | its frames mirrored to Pi 2 and captured | untagged, TOS 0 |
| TCP retransmissions masking the loss | SNMP frames per poll on its port | 1.00 (Pi 2: 1.18) |
| a queue of its own | its RTT under load | the same as the Pis' |
| its response time, about 7 ms | a dummy server on Pi 2 with the Waveshare's distribution of delays | loses 0.42–1.00 × UDP, median 0.81 |

**So it is the module's own hardware,** its TCP/IP stack or its PHY.
- It is not modelled.
- It is the stated exception of every switch's model.
- The Waveshare is left out of the Modbus MAE.

### Options considered

**For the XB005:**
- **A: no change; the XB005 by replacing `fits` from outside.** It cannot be used by others, nor on Rust or ns-3.
- **B: a switch parameter `fit_min`, room for a frame of that size.** **Chosen.**
- **C: a reservation at the start of reception.** Tried in the quick model (§3): no better for Modbus, and worse for UDP.
- **D: a threshold that depends on the other ports' presence.**
    - It reconciles the bursts with the streams: 0.35 frames of error against 1.29.
    - But it is a second parameter, found after the fact, and never checked blind.
- **E: a port reserve.** Withdrawn (§3).

**For the locked phase:**
- **F: jitter on every periodic instant.** It does not unlock the phase at the Pis' magnitudes (§5).
- **G: a clock offset per node.** The same.
- **H: TCP retransmission for Modbus on SimPy and Rust.**
    - It is the real mechanism.
    - But it is a transport layer in a model that has none (ADR-0011). The timeout stands in for it.
- **I: a random phase per seed, and the testbed's poll timeout at TCP's minimum RTO.** **Chosen.**

**For the switches' parameters:**
- **J: a `profile=` keyword with vendor names.**
    - A profile is one unit, with one firmware, measured on one testbed.
    - A name in the language would present it as the vendor's specification.
- **K: documented parameter sets, with their evidence and errors.** **Chosen.**

---

## Decision

### Part 1: `fit_min`, room for a frame of that size

One new optional switch parameter:

```
switch sw ports=5 cell=256 buffer=64cells fit_min=1518
```

```python
net.switch("sw", ports=5, cell=256, buffer=Cells(64), fit_min=1518)
```

- **The rule.** A frame of s bytes fits an account only if a frame of max(s, `fit_min`) bytes would fit it.
    - The test covers everything a fit tests: the account's cap, its reserve and the pool (ADR-0015), and α (ADR-0017).
    - If the frame is admitted, it is charged and released by its own size, as now.
- **On every account of the switch:** the egress accounts (ADR-0011, ADR-0014) and the ingress accounts (ADR-0013, ADR-0015).
- **In the switch's drop state:**
    - ADR-0016's admission within a port's reserve is not a fit, and does not change;
    - ADR-0017's admission of an unmarked port is a fit, so `fit_min` applies to it.
- **Units.** `fit_min` is in bytes, a whole number of at least 1.
    - In cells it is ⌈`fit_min` / cell⌉ cells.
    - In bytes it is `fit_min`.
    - In frames it changes nothing, so the validator rejects it on a switch whose every limit is in frames.
- **Without the parameter nothing changes.**
- **The identity.** With every frame at least `fit_min` bytes, nothing changes either: on the XB005, the 1 518 B streams.
- **A drop decision with a resume level** (ADR-0014) enters its state at a refusal by this rule, as at any other refusal.

**Metrics, capabilities, IR, ns-3:**
- **Metrics:** unchanged.
- **Capability:** `"fit_min"`, without which the parameter is rejected.
- **IR:** `SwitchNode.fit_min: int | None`, written only when set. The IR stays version 2.
- **ns-3:** the `switch` line gains `<fit_min>`, with 0 meaning unset. The format is `smol-ns3 10`.
- **Where it goes:**
    - SimPy: `_Account.fits()`, with the unit count u of the test taken from max(s, `fit_min`);
    - Rust: `Account::fits()` and `Switch::fits_ingress()`;
    - ns-3: `Account::Fits()` and `SmolSwitch::FitsIngress()`.

**Tests:**
- **Boundary unit tests,** with a cell of 256 and `fit_min=1518`, so 6 cells:
    - with 5 cells free, a 1-cell frame is refused;
    - with 6 cells free, it is admitted, and takes 1 cell.
- **The same at the pool and at α's bound,** on egress and ingress accounts.
- **The identities, on every engine:**
    - no parameter;
    - every frame ≥ `fit_min`.
- **Bit for bit on SimPy, Rust and ns-3:**
    - a small frame refused for lack of room for a large one;
    - the same on an ingress pool;
    - the same with a resume level.
- **Against the graft in `stanowisko/model/smolpy_faza.py`** (which applies it to every account, where `smolpy_stanowisko.py` applied it to ingress accounts only): the same seeds give the same decisions on SimPy.

### Part 2: a random phase for periodic sources, and the testbed's poll timeout

One new optional field on constant-rate flows, polls and publishes:

```
flow pi2 -> rx rate=830 size=1518 pattern=constant phase=random
poll rx -> pi1 register=0 count=4 rate=10 outstanding=1 timeout=200 phase=random
```

- **`phase=random`:** the source runs as if its `delay` were `delay + φ`, with φ in [0, T).
    - φ = SHA-256(`"<run.seed>:<source id>:phase"`) read as Model Semantics §6 reads a stream seed (the first 8 bytes, big-endian), modulo T in ns.
    - T is the source's interval, rounded to ns as §1 rounds it.
- **φ is the same on every engine, bit for bit,** because it is a function of the seed and the source id only.
    - It takes nothing from the source's random stream.
    - So no other draw moves, and adding a source changes no other source's φ.
- **`phase=zero` is the default:** the schedule of today.
- **Where it applies:** `constant` flows, polls and publishes.
    - It is rejected on random patterns, which have no phase.
    - It is rejected on PROFINET ARs, whose controller and device share their cycle.

**Metrics, capabilities, IR, ns-3:**
- **Metrics:** unchanged.
- **Capability:** `"random_phase"`.
- **IR:** `phase: "zero" | "random" | None` on `Flow`, `Poll` and `Publish`, written only when set. The IR stays version 2.
- **ns-3:** φ is added to the delay written to its input, so the format does not change for it.

**Tests:**
- φ lies in [0, T), and is uniform over seeds (a Kolmogorov–Smirnov test over 1 000 seeds);
- φ is the same on every engine;
- `phase=zero` is the same run as no field;
- adding a source changes no other source's φ;
- the stream draws of a random flow are unchanged.

**The testbed's scenarios (no code):**
- Polls get `timeout=200` and `phase=random`, and CBR flows get `phase=random`. 200 ms is Linux's `TCP_RTO_MIN`, and the hardware's retransmitted response comes at about 215 ms (ADR-0012).
- `benchmarks/pool.py:testbed()` changes from `timeout_ms=1_000`, and gains the Pis' link speed (1 000 Mb/s on the LS108GP, 100 on the XB005 and the Phoenix).
- ADR-0017's LS108GP results are re-run with no refitting, as a check.

### Part 3: the switches' parameters, documented

**A new page, `docs/switch-profiles.md`, with the three switches.** For each:
- the parameters, in `.smol` and Python;
- what they were calibrated on;
- the blind errors;
- the known exceptions.

| Switch | Parameters | Calibrated on | Blind check |
|---|---|---|---|
| TP-Link LS108GP | `cell=128 pool=740cells ingress_reserve=60cells ingress_drain=72cells ingress_drop=switch ingress_drain_count=net ingress_pool_count=total ingress_alpha=24 ingress_mark=204cells` | ADR-0014 to ADR-0017 | ADR-0017: light-loss MAE 0.12 pp |
| Siemens SCALANCE XB005 | `cell=256 buffer=64cells fit_min=1518` | S1, S2; the rule from §3 | 1 518 B streams 0.12 pp (blind, tail drop); all streams 0.28 pp with `fit_min` (§3) |
| Phoenix FL SWITCH SMCS 4TX-PN | `cell=256 buffer=256cells resume=128cells` | S1, S1b, S2 | night 1 UDP 0.12 pp; confirmation night UDP 0.15 pp |

**`benchmarks/switches.py`** holds the same sets, and runs a campaign's cases on the testbed's scenario (Part 2) against a results file, as `benchmarks/light_port.py` does.

**The known exceptions, stated on the page:**
- **The Waveshare** (§6).
- **The XB005:**
    - Modbus among dense UDP, +6 pp;
    - PAUSE (§3).
- **Every switch:** measured with one unit, with its firmware (the Phoenix's is 2.20) and its default configuration.

### Part 4: which account a switch's buffer is (documentation)

**Model Semantics §4 gains a rule for choosing the scope.** A congested egress port is modelled the same way by either kind of account. The two kinds differ for the frames to the other ports:
- **an egress account** (ADR-0011, ADR-0014) refuses only what is queued to its port: the Phoenix, with its resume level, and the XB005, with `fit_min` (§3, §4);
- **a drop state for the whole switch** (ADR-0016) drops everything that enters: the LS108GP, whose two ports' loss runs overlap 96–97 % (ADR-0017 §2).

**The test on a testbed:** whether the frames towards an idle port, such as a master's requests, are lost while the congested port is in its state. The SNMP frame counts per poll on the master's port show it.

---

## Validation (after the build)

- **Part 1, against the graft:** the same decisions on SimPy, same seeds. The results then equal `2026-12-02_phx_ocena/faza/*xb005*` exactly.
- **Part 2, against `smolpy_faza.py`:** the phase is drawn differently (SHA-256 against `random.Random`). So the comparison is the MAE over every campaign, within its sampling error.
- **All three switches,** with the documented sets and the testbed's scenario:
    - LS108GP: ADR-0017's `ciemno_mac` and `noc2_mac`;
    - XB005: night 1, night 2, `male`;
    - Phoenix: night 1 and the confirmation night.

  Each against the hardware and against the quick model, with no refitting.
- **The LS108GP must keep ADR-0017's blind result,** a light-loss MAE of 0.120 pp, within its sampling error, with the timeout and the phase changed.

---

*As built (2026-12-04):*
- **Part 1, `fit_min`:**
    - the switch parameter in Python and `.smol`, in bytes, a whole number of at least 1;
    - the validator wants a limit, and rejects it where every limit is in frames;
    - one optional IR field, written only when set; the IR stays version 2;
    - the capability `"fit_min"`;
    - `smol-ns3` format 10, with `<fit_min>` at the end of the `switch` line, 0 when unset.
- **Where it went:**
    - SimPy: `_Account.fits()`, on the egress and the ingress accounts;
    - Rust: `Account::fits()` and `Switch::fits_ingress()`;
    - ns-3: `Account::Fits()` and `SmolSwitch::FitsIngress()`.
- **Part 2, `phase`:**
    - `phase=zero|random` on flows, polls and publishes, in Python and `.smol`;
    - `random` is rejected on a flow whose pattern is not `constant`;
    - optional IR fields, written only when set; the capability `"random_phase"`;
    - φ is computed by `smolpy.model.streams.phase_ns` and by `rng::phase_ns` in Rust. ns-3 receives it in the delays its input is given.
- **The pinned values,** the same on every engine:
    - φ(42, `flow:a->b#0`, 830/s) = 20 447 ns, with T = 1 204 819 ns;
    - φ(42, `poll:rx->pi#0`, 10/s) = 97 263 249 ns;
    - φ(42, `flow:a->b#0`, 3/s) = 192 574 390 ns.
- **The testbed:** `benchmarks/pool.py:testbed()` takes `pi_mbps` (default 1 000), `timeout_ms` (default 200) and `phase` (default `random`).
- **Part 3:** `docs/switch-profiles.md`, and `benchmarks/switches.py` with `python -m benchmarks switches` and `switches-summary`.
- **Part 4:** Model Semantics §4.
- **Tests:**
    - `tests/test_fit_min.py`: the boundaries at the cap, the pool, a reserve and α; the drop state's two admissions; the identities; the graft's decisions;
    - `tests/test_phase.py`: the pinned values, a Kolmogorov–Smirnov test over 1 000 seeds, the identities, the stream draws unchanged, and `c830` locked at phase 0 and unlocked by a random one;
    - three scenarios in the cross-backend suite: `fit-min-egress`, `fit-min-pool`, `fit-min-resume`.
- **Bit for bit:**
    - `fit_min`: SimPy, Rust and ns-3, with SimPy's and Rust's event counts equal;
    - phased constant flows on Ethernet: on all three;
    - phased polls: SimPy and Rust.
- **Nothing changes without the parameters.** B1–B4's output hashes and event counts equal `main`'s on SimPy, and Rust's equal SimPy's.
- **The suite:** 1 051 passed and 10 skipped. ruff, mypy (73, as before), `cargo fmt`, clippy, Rust's tests and the docs build are clean.

*Validation (2026-12-04):*
- **Part 1, against the graft:** `smolpy_faza.py`'s scenario, with its seeds and phases and the built `fit_min` in place of the graft, gives the stored results exactly. That holds in all 26 cases of `2026-11-30_xb005_srednie` and `2026-12-01_xb005_male`.
- **Part 2, against `smolpy_faza.py`:** both models counted the same way, by `benchmarks/switches.py`, with Modbus responses at their exact size. MAE in pp, with the mean error in brackets:

| | Built: UDP | Graft: UDP | Built: Modbus Pi | Graft: Modbus Pi |
|---|---|---|---|---|
| XB005, 121 cases | 0.26 (−0.06) | 0.28 (−0.09) | 4.17 (+3.98) | 4.34 (+4.16) |
| Phoenix, 98 cases | 0.09 (−0.01) | 0.11 (−0.03) | 0.23 (−0.09) | 0.22 (−0.08) |

  Per campaign the two differ by at most 0.12 pp in UDP and 0.41 pp in Modbus. The built phase's UDP is as good or better on 15 of the 16 campaigns.
- **All three switches,** with the documented sets, the testbed's scenario and no refitting, 3 seeds × 60 s (`benchmarks/results/2026-12-04-0741-simpy-jaws-zbook-switches.json`; the tables are in [Switch Profiles](../switch-profiles.md)):
    - **XB005:** UDP 0.26 pp over 226 streams; Modbus 4.17 pp (+3.98), and 7.73 pp in the cases with a CBR stream.
    - **Phoenix:** UDP 0.09 pp over 185 streams; Modbus 0.23 pp, per campaign 0.10–0.37.
    - **LS108GP:** light-port loss 0.157 pp (+0.101) blind on `ciemno_mac`, and 0.131 pp on `noc2_mac`.
- **The LS108GP misses its criterion.** ADR-0017's blind result was 0.120 pp; the sampling error of the difference is about 0.016 pp, so it moved by 2.3 of them.
    - **The timeout moves it, not the phase.** On the seven cases that moved most, `timeout=1000` with phase 0 gives ADR-0017's numbers exactly, a random phase alone changes them by at most 0.05 pp, and `timeout=200` alone gives the new ones.
    - With 200 ms a pair's polls resume sooner after a loss, so more responses enter the light port's account during overload. The largest moves are on light CBR streams: `vc2400` 2.74 → 3.20 %, against 2.16 % on the hardware.
    - **The Modbus polls improve:** the Pis' MAE falls from 0.65 to 0.54 pp on `ciemno_mac` and from 0.57 to 0.41 pp on `noc2_mac`.
- **The XB005's Modbus error is larger than §3's "+6 pp with two senders" where one CBR sender runs just above the port's rate.** At `c830`, 830/s at 10 Mb/s, the model loses 33–55 % of the responses where the hardware loses 13–18 %. The graft gives the same; the phase does not remove it.
- **The Waveshare:** the model loses 9.0 % of its responses on the XB005, up to 54 % at `c830`, and 2.5 % on the Phoenix, against 0 on the hardware (§6).

*The LS108GP's timeout, decided (2026-12-04):* **200 ms on this switch too, with no refit.**
- **The hardware never waits 1 s on the LS108GP.** The table counts the Pis' Modbus polls on the testbed with a round trip of at least 200 ms, by its length in ms:

| Campaign | Polls | ≥ 200 ms | 200–260 | 400–600 | 600–1 000 | ≥ 1 000 |
|---|---|---|---|---|---|---|
| LS108GP, `ciemno_mac` | 411 723 | 2.57 % | 10 055 | 459 | 47 | 0 |
| LS108GP, `noc2_mac` | 4 419 834 | 1.69 % | 71 785 | 2 803 | 260 | 0 |
| XB005, `jeden2` | 75 170 | 3.88 % | 2 502 | 324 | 85 | 0 |

- **The cause is TCP's retransmission, as on the XB005.**
    - The median of these polls is 221 ms on the LS108GP: TCP's first retransmission after its minimum RTO.
    - Fewer than 5 % take longer than 260 ms, and none takes 1 s.
    - In the same campaigns no Waveshare poll takes 200 ms.
- **ADR-0017's 0.120 pp was fitted with `timeout=1000`.** That timeout silences a pair after a loss for longer than the hardware ever does, so part of that fit made up for it. A refit on `ciemno_mac` would end its use as a blind set.
- **So the LS108GP keeps ADR-0017's parameters and gets `timeout=200`.**
    - Its light-port loss of 0.157 pp is the stated cost of removing the error.
    - The Pis' Modbus polls improve at the same time, from 0.65 to 0.54 pp and from 0.57 to 0.41 pp.

---

## Remaining (2026-12-04)

- ~~**Build Parts 1 and 2** in SimPy, Rust and ns-3, with the tests above; write Parts 3 and 4.~~ Done (As built).
- ~~**The LS108GP under `timeout=200`:** its light-port loss is 0.037 pp worse than ADR-0017's, and its Modbus polls better. Whether to accept it, refit, or keep 1 000 ms for that switch is open.~~ Decided: 200 ms with no refit, since the hardware's slow polls are TCP retransmissions at about 220 ms and none waits 1 s (above).
- **The XB005's Modbus error** stays as the model's stated error: +4 pp on average, +6 pp with two senders and up to +38 pp with one CBR sender just above the port's rate. No rule of the buffer tried removes it.
- **PAUSE (802.3x)** and the sender's queue (`fq_codel`) are a candidate for a later ADR. With PAUSE the XB005 drops nothing, and the heavy sender loses its excess in its own queue.
- **TCP retransmission on SimPy and Rust** is a candidate too. The poll timeout stands in for it.
- **The Waveshare's immunity** is not modelled (§6).
- ~~**The `smolpy-engine-rs` floor** moves to the release that carries Parts 1 and 2.~~ Done: `>=1.18.0`. 1.17 refuses `fit_min` and `phase` by its capabilities.

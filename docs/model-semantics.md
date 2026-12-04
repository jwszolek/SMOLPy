# Model Semantics

This is the normative meaning of a [Scenario](scenario-model.md), independent of any engine ([ADR-0007](adr/0007-execution-independent-scenario-model.md)). A second engine, such as the Rust engine of ADR-0008, is correct when it produces what this page describes. The SimPy engine is the **reference implementation**. Where it and this page disagree, that is a bug in one of them, and it is fixed explicitly. Known disagreements are listed under [Open issues](#open-issues).

`tests/test_semantics.py` checks the statements on this page against the SimPy engine. Every section names the tests that cover it.

## 1. Time and units

**Simulated time is an integer number of nanoseconds** in every engine ([ADR-0007, revision of 2026-11-14](adr/0007-execution-independent-scenario-model.md#simulated-time-integer-nanoseconds)). That is the same clock as ns-3's default resolution and the Rust engine. The rules are implemented in `smolpy.model.timebase`, and the SimPy engine uses them for every timeout and timestamp.

The scenario keeps the units users give. Engines convert them as follows:

| Quantity | Scenario unit | Simulated time, ns |
|---|---|---|
| durations, delays, cycles | ms | `round(ms × 10⁶)` |
| sampling period `every` | ms | `ms × 10⁶`, exact; each instant is rounded |
| propagation delay | m | `round(length × 5)`, at 2 · 10⁸ m/s |
| transmission time of `bytes` | bytes, Mb/s | `round(bytes × 8 000 / speed)`, for preamble, SFD and frame, and for the gap ([§3](#3-links-and-egress-queues)) |
| interval of a rate | per second | `10⁹ / rate`, exact; each instant is rounded |
| random draws | — | each draw is rounded when it becomes a delay |

**How rounding works:**
- **The value of a number.** A scenario number is taken at its shortest decimal value, as written in the scenario JSON. For example, `0.1` ms is exactly 1/10 ms, not the nearest binary float.
- **Exact, then rounded once.** Every quantity is computed exactly from those values, then rounded once to the nearest nanosecond, with **ties to even**. This is `round()` in Python and `round_ties_even` in Rust.
- **Transmission times are exact** at 10 Mb/s, 100 Mb/s and 1 Gb/s. At 10 Gb/s they are exact for sizes divisible by 5 B, and otherwise rounded by at most 0.5 ns, e.g. 57.6 ns becomes 58 ns for a 64 B frame with its preamble and SFD. That rounding is part of the model.
- **No drift.** A periodic source's *k*-th instant is `start + round(k · period)`, with the period exact. It is therefore within 0.5 ns of its exact schedule however long the run. This covers constant flows, publishes, polls, PROFINET cycles and metric samples.

**Other rules:**
- **Simulated time starts at 0 and the run covers `[0, duration)`.** Nothing scheduled at exactly `t = duration` happens, neither a frame event nor a metric sample.
- **Range.** A run lasts at most 2⁶³ − 1 ns, about 292 years. `every` is at least 1 ns, so no two samples of one observation fall on the same instant. Both are checked by validation.
- **Metric sample times are reported in ms**, as `t_ns / 10⁶` rounded to a float once.

*Tests: `test_run_covers_half_open_interval`, `test_samples_fall_on_multiples_of_every`, `test_time_is_integer_nanoseconds`, `test_periodic_sources_do_not_drift`; the rules themselves in `tests/test_timebase.py`.*

## 2. Frames

A frame carries its source and destination MAC, its size in bytes, an **origin time**, and a priority (802.1Q PCP 0–7).

**A frame's size is the Ethernet frame from the destination MAC to the FCS inclusive** ([ADR-0010](adr/0010-ethernet-frames-on-the-wire.md)), as switch counters count it:
- header (14 B);
- an 802.1Q tag (4 B) on every frame with a priority above 0;
- the payload;
- the FCS (4 B);
- at least 64 B.

On the wire it is preceded by a preamble and SFD and followed by an inter-frame gap ([§3](#3-links-and-egress-queues)).

| Frame | Size (B) | Priority |
|---|---|---|
| `Flow` | `size`, or IMIX per frame: 64 B with p = 0.40, 594 B with p = 0.57, 1 518 B with p = 0.03; + 4 B tag when `priority` > 0 | `priority` |
| MQTT PUBLISH | max(64, 58 + 2 + 2 + len(topic) + (2 if qos > 0) + payload) | 0 |
| MQTT PUBLISH forwarded by the broker | same size as the PUBLISH received | 0 |
| MQTT PUBACK | 64 (62, padded) | 0 |
| Modbus request (FC 03) | 69 | 0 |
| Modbus response | max(64, 66 + 2 × count) | 0 |
| PROFINET RT cyclic frame | max(64, 28 + io_bytes) | 6 |

- **58 B is the Ethernet header, IPv4, TCP and FCS** (14 + 20 + 20 + 4). PROFINET's 28 B are the header, tag, FrameID, APDU status and FCS (14 + 4 + 2 + 4 + 4).
- **`Flow.size` is the untagged frame, FCS included.** It must be at least 64 B. A smaller size is a validation error, not padded. There is no upper limit, so jumbo frames are possible.
- **Formulas:** all are implemented in `smolpy.model.frames`.

**The origin time** is the instant the data was created:
- A frame a station generates gets the instant it is generated.
- A frame forwarded by an MQTT broker keeps the origin time of the PUBLISH it copies.
- A Modbus response keeps the origin time of its request.
- A PUBACK gets the instant the broker sends it.

*Tests: `test_frame_sizes`, existing frame-size tests in `test_simulation.py` and `test_profinet.py`.*

## 3. Links and egress queues

- **A link is full duplex.** Each direction is an independent channel with its own egress queue and transmitter at the sending node. Half-duplex links are valid in the model but not supported by the SimPy backend, which rejects them.
- **Transmitter:**
    - it takes the next frame from its queue: at once when it has sent the previous frame's FCS, or, when it is idle, at the instant a frame is queued, after the events already scheduled for that instant ([§9](#9-simultaneous-events));
    - it sends the preamble and SFD (8 B) and the frame: `tx = tx(8 + size)`;
    - it then keeps the wire idle for the inter-frame gap (12 B): `gap = tx(12)`. The next frame starts no earlier than the end of the gap.
    - Both are rounded as in [§1](#1-time-and-units). A link therefore carries at most `speed / ((size + 20) × 8)` frames per second, as real Ethernet does: 148 809 frames of 64 B per second at 100 Mb/s.
- **Propagation does not occupy the wire.** The next transmission starts as soon as the previous frame's gap has ended.
- **Arrival time.** A frame whose preamble starts at `t` arrives at the far end, FCS included, at `t + tx + prop`. The gap does not delay it.
- **Each egress queue has 8 strict priority classes:**
    - a higher class is always served first;
    - frames within a class are served first in, first out;
    - service is non-preemptive: a frame in transmission is never interrupted.
- **`qos="fifo"`** on a switch puts every frame into one class on that switch's egress queues. All other nodes, including end stations, use the 8 classes.
- **Queues are unbounded unless a switch sets `buffer` or `ingress_buffer`** ([ADR-0011](adr/0011-bounded-switch-buffers.md), [ADR-0013](adr/0013-ingress-buffer-accounting.md)). Without them no frame is ever dropped for lack of buffer.

**Switch buffer accounts.** A switch can have two limits, each applying to each of its ports and each in bytes, in frames or in cells:
- **`buffer`, the egress account of a port:** the frames queued on that port.
- **`ingress_buffer`, the ingress account of a port:** the frames that entered the switch on that port and are still queued on any of its ports.

The rules:
- **What an account holds.** A frame is queued from its admission until its port's transmitter takes it: these are the frames `queue_depth` counts. The frame in transmission is in neither account.
- **Units.** In bytes, a frame counts its frame bytes ([§2](#2-frames)); in frames, a frame of any size counts 1; in cells of the switch's `cell` bytes, a frame counts ⌈frame bytes / `cell`⌉ ([ADR-0014](adr/0014-buffer-cells-and-hysteresis.md)). At `cell=128`, 64 B, 512 B and 1 518 B frames count 1, 4 and 12.
- **Room.** An account with limit `L` holding `q` has room for a frame that counts `u` if `q + u ≤ L`.
- **Admission, at the instant the switch forwards a frame ([§4](#4-switches)):**
    1. **Ingress check.** If the frame's ingress port's account has no room, the frame is dropped, as one ingress drop. No egress account is looked at.
    2. **Egress check.** Each copy is queued if its egress port's account has room, and is otherwise dropped, as one egress drop. A unicast frame is one copy, and a flooded frame has one per other port, in port order.
    3. **Charge.** If at least one copy was queued, the ingress account is charged once for the frame.
- **Tail drop.** A dropped frame or copy is never queued, displaces nothing and schedules nothing.
- **The drop state** ([ADR-0014](adr/0014-buffer-cells-and-hysteresis.md)). An account with a resume level `R` (`resume`, `ingress_resume`), in its limit's unit and below the limit:
    - **enters** the drop state when it refuses a frame for lack of room while it holds more than `R`;
    - **in the drop state refuses every frame it decides,** whatever its size, even one that fits;
    - **leaves** it at the release that brings what it holds to `R` or below.

  Without a resume level an account never enters the drop state, which is tail drop. In frames, `R = L − 1` is tail drop too: the account refuses only when full and leaves at the next release.
- **Episodes.** A drop episode of an account is a maximal run of consecutive refusals among the frames it decides, with no admission between them. With a resume level it is one drop state; under tail drop, one run of refusals.

**A shared pool** ([ADR-0015](adr/0015-shared-pool-and-drain-resume.md)). A switch with `pool` shares one buffer among its ingress ports, for what each holds beyond its `ingress_reserve`:
- **The pool's use** is `Σ_p max(0, occ_p − reserve)`, with `occ_p` what ingress port p holds (its ingress account above). So a frame fills its port's reserve first, and the pool beyond it.
- **Admission of a frame of u units from port p**, after the drop state and the port's own cap (`ingress_buffer`, if set):
    - it is admitted if `occ_p + u ≤ reserve`;
    - or else if the pool has room for the part beyond the reserve: `pool_use + max(0, occ_p + u − reserve) − max(0, occ_p − reserve) ≤ pool`.

  Otherwise it is refused, as one ingress drop. Egress limits then decide each copy, as above.
- **Release** updates the pool when the frame leaves its ingress account.
- **The ingress scope has one unit:** `ingress_buffer`, `pool`, `ingress_reserve`, `ingress_resume` and `ingress_drain` share it.
- **A drop state ended by a drain.** With `ingress_drain=D`:
    - a port enters its drop state on any refusal;
    - it leaves at the release at which the switch has freed at least D since then. Freed means the units of every frame released from any ingress account of the switch, at the take of its last copy.

  `ingress_drain` excludes `ingress_resume`. In the drop state the port's frames are refused even if they would fit in its reserve.
- **A drop state for the whole switch** ([ADR-0016](adr/0016-switch-wide-drop-state.md)). With `ingress_drop=switch` the drop state is the switch's, not each port's:
    - **it enters** at any ingress refusal for lack of room, by a port's cap or by the reserve and the pool, when it is not in it already;
    - **in it,** a frame of u units from port p is admitted exactly when `occ_p + u ≤ reserve`, and refused otherwise, even if the pool has room. Without `ingress_reserve` nothing is admitted;
    - **it leaves** at the release at which the switch has freed at least `ingress_drain` since it entered. A refusal in the state does not restart the count.

  `ingress_drop=port`, the default, is the drop state per ingress port above. **With one sender the two are the same** if `L − R ≥ D + u_max − u_min − 1`, where L is the sender's limit, `min(ingress_buffer, reserve + pool)`, and u_min and u_max its smallest and largest frame. Then its port stays beyond its reserve for the whole drain, so the switch's state admits nothing, as the port's does. Other ports may send too, if each of their frames fits in its reserve.
- **The drain counted net** ([ADR-0017](adr/0017-drain-counted-net.md)). With `ingress_drain_count=net` the switch's state leaves at the release at which its ingress occupancy, `Σ_p occ_p`, is at least `ingress_drain` below its value at the entry: what it has freed since the entry, less what it has admitted in the state. A frame admitted within its reserve in the state delays the end by its units, and a refusal does not restart the count. `ingress_drain_count=freed`, the default, is the rule above.

  **With one sender `net` is `freed`** under the same condition, since nothing is admitted in the state. A light port's frames admitted in it lengthen it: with one heavy sender, a light Poisson port of rate λ_l and frames of u_l units, all admitted, and the egress busy, the state's mean duration is `T₀ / (1 − λ_l·u_l·τ)`, where τ is the egress time per unit and T₀ the duration with nothing admitted.
- **The protection of a light port** ([ADR-0017](adr/0017-drain-counted-net.md), Part 2), with the drain counted net:
    - **The pool's use.** With `ingress_pool_count=total` it is `max(0, Σ_p occ_p − R)`, the whole occupancy less one reserve. With `excess`, the default, it is `Σ_p max(0, occ_p − R)`. A frame fits the pool if it is within its reserve, `occ_p + u ≤ R`, or if the use after it is at most P.
    - **The dynamic threshold.** With `ingress_alpha=α`, a frame beyond its reserve fits only if also `occ_p + u ≤ R + α·(P − use)`, with the use before the frame.
    - **The mark.** With `ingress_mark=X`, at the entry of the switch's state the refused port and every port with `occ_q > X` are marked. In the state a marked port's frame is refused, and an unmarked port's frame is admitted if it fits by the two rules above, its cap included; if it does not, its port is marked and it is refused. Each entry takes the marks afresh. Without a mark, the state admits a frame only within its reserve.
    - **With one sender and no α** the results are ADR-0016's: the counts agree, and the sender is the refused port, beyond its reserve for the whole state. With α its limit is `⌊(α(P + R) + R − u)/(1 + α)⌋` before a frame of u, not P + R − u.
- **Room for a larger frame** ([ADR-0018](adr/0018-three-switches.md), Part 1). With `fit_min=F` bytes, a frame of s bytes fits an account only if a frame of `max(s, F)` bytes would: the room `q + u ≤ L` is tested with u the larger frame's units, and so are the reserve, the pool and α. An admitted frame is charged, and released, by its own units.
    - **On every account:** the egress accounts and the ingress accounts of the switch.
    - **In the switch's drop state**, the admission within a reserve (ADR-0016) is not a fit, and takes the frame's own units. The admission of an unmarked port (ADR-0017) is a fit, and takes the larger frame's.
    - **A refusal by the rule** is a refusal for lack of room: it enters a drop state as any other.
    - **With every frame at least F bytes,** nothing changes.
- **Release.** When a transmitter takes a copy, the copy leaves its egress account. When it takes the frame's last queued copy, the frame leaves its ingress account, at the same instant.
- **A flooded frame** counts once on its ingress port while any of its copies is queued, and each copy counts on its own egress port.
- **Ports between switches.** A frame from another switch is accounted on the inter-switch port it arrived on. The upstream switch released it when it took it onto that link.
- **One account per port and scope,** shared by the 8 priority classes. A frame is dropped whatever its priority, under `qos="fifo"` as under `"strict"`.
- **The delay is bounded.** With an egress limit in bytes, a frame admitted with `n` frames of `q` bytes ahead of it starts its preamble at most `tx(q + 20·n) + tx(8 + m) + tx(12)` after it is queued, where `m` is the largest frame of the scenario.
- **End stations are unbounded.** Adapters, brokers, Modbus slaves and PROFINET devices never drop a frame.
- **Validation.**
    - A limit in bytes is a whole number of bytes, at least 1 522 B (one maximum frame with a tag) and at least the largest frame of the scenario.
    - A limit in frames is a whole number of at least 1.
    - A limit in cells is a whole number of at least the cells of the largest frame of the scenario, and needs `cell`, a whole number of bytes of at least 1; `cell` without a limit in cells is an error.
    - An account has one unit: bytes, frames or cells.
    - A resume level needs its scope's limit, and is a whole number from 0 to less than it.
    - `pool` is a whole number of at least 1. `ingress_reserve` needs `pool` and is at most `ingress_buffer`. `ingress_drain` needs `pool` or `ingress_buffer` and excludes `ingress_resume`. Reserve and pool together hold the largest frame.
    - `ingress_drop` is `port` or `switch`; `switch` needs `ingress_drain`.
    - `ingress_drain_count` is `freed` or `net`, and needs `ingress_drop=switch`.
    - `ingress_pool_count` is `excess` or `total`, `ingress_alpha` a positive number and `ingress_mark` a whole number of at least 1. Each needs `ingress_drain_count=net`; the first two need `pool`.
    - `fit_min` is a whole number of bytes of at least 1, on a switch with a limit in bytes or cells.

*Tests: `test_single_hop_latency_is_tx_plus_prop_per_link`, `test_propagation_does_not_hold_the_link`, `test_priority_frames_carry_a_tag`, `test_saturated_link_reaches_nominal_capacity` in `test_simulation.py`, existing priority tests in `test_profinet.py`; bounded queues in `test_buffers.py`: `test_a_frame_is_dropped_exactly_when_it_would_exceed_the_buffer`, `test_the_queue_never_holds_more_than_its_buffer`, `test_queueing_delay_is_bounded_by_the_buffer`, `test_a_buffer_that_is_never_full_changes_nothing`, `test_one_port_is_an_md1k_queue`; ingress accounts and limits in frames in `test_ingress.py`: `test_a_frame_is_dropped_exactly_when_its_ingress_account_is_full`, `test_a_frame_limit_counts_a_small_frame_as_a_large_one`, `test_the_account_is_released_when_the_transmitter_takes_the_frame`, `test_a_flooded_frame_is_held_once_until_its_last_copy_is_taken`, `test_one_ingress_port_is_its_egress_port`, `test_an_ingress_limit_isolates_a_light_source`, `test_a_frame_limit_is_an_mg1k_queue`; cells and the drop state in `test_hysteresis.py`: `test_a_frame_takes_its_cells_rounded_up`, `test_the_drop_state_follows_its_rules`, `test_an_arrival_at_the_release_that_ends_the_drop_state_is_admitted`, `test_in_frames_a_resume_level_one_below_the_limit_is_tail_drop`, `test_cells_of_the_only_frame_size_are_frames`, `test_a_port_with_hysteresis_is_the_exact_chain`; the pool and the drain in `test_pool.py`: `test_the_pool_follows_its_rules`, `test_one_source_with_a_pool_and_reserve_is_an_ingress_buffer`, `test_in_frames_a_drain_is_a_resume_level`, `test_a_drained_drop_state_ends_at_the_instant_of_an_arrival`, `test_two_sources_have_runs_of_one_plus_their_arrivals_while_draining`; the switch's drop state in `test_switch_drop.py`: `test_the_switch_follows_its_rules`, `test_a_light_port_is_admitted_in_its_reserve`, `test_a_refusal_by_the_cap_enters_the_state`, `test_the_state_ends_at_the_instant_of_an_arrival`, `test_one_sender_is_adr_0015`, `test_the_identity_needs_its_condition`, `test_two_senders_lose_their_arrivals_while_the_switch_drains`; the drain counted net in `test_drain_net.py`: `test_the_state_ends_when_the_occupancy_has_fallen_by_the_drain`, `test_a_frame_admitted_in_the_state_delays_the_end_by_its_units`, `test_a_refusal_in_the_state_does_not_restart_the_count`, `test_a_light_frame_is_admitted_at_the_release_that_ends_freed`, `test_freed_is_the_default`, `test_one_sender_net_is_freed`, `test_the_state_lasts_t0_over_one_less_the_light_load`; the protection of a light port in `test_light_port.py`: `test_total_counts_the_whole_occupancy_less_one_reserve`, `test_the_threshold_at_its_boundary`, `test_the_marks_at_the_entry_at_the_level_and_one_above`, `test_a_marked_port_is_refused_within_its_reserve`, `test_an_unmarked_port_is_admitted_while_it_fits_and_marked_at_its_misfit`, `test_the_marks_end_with_the_state`, `test_every_decision_follows_the_rule`, `test_one_sender_without_alpha_is_adr_0016`, `test_one_sender_with_alpha_stops_at_its_bound`; room for a larger frame in `test_fit_min.py`: `test_a_one_cell_frame_needs_room_for_six`, `test_the_pool_needs_room_for_six`, `test_the_threshold_is_tested_for_the_larger_frame`, `test_in_the_switch_s_drop_state_the_reserve_admits_by_the_own_size`, `test_in_the_switch_s_drop_state_an_unmarked_port_needs_the_room`, `test_a_refusal_by_the_rule_enters_the_drop_state`, `test_with_every_frame_at_least_fit_min_nothing_changes`, `test_the_same_decisions_as_the_graft`.*

## 4. Switches

**Switches** are store-and-forward with zero processing time:
1. A frame is forwarded at the instant it has fully arrived.
2. The switch learns the frame's source MAC on its ingress port.
3. It looks up the destination MAC:
    - unknown destination: a copy goes to every other port (flooding);
    - known destination on the ingress port: the frame is dropped (hairpin);
    - otherwise: the frame is queued on the destination's port.

**The initial MAC table** depends on `mac_table`:
- **`learning`:** the table starts with the end stations linked directly to the switch.
- **`topology`:** the table additionally holds the port towards every reachable end station.
    - The port is found by breadth-first search through switches. End stations are not traversed.
    - The first port to reach a station wins, which means the shortest path, with ties going to the lowest port index.
    - Learning continues on top of this table.

**Ports** are numbered per node from 0, in the order the node's links appear in the scenario.

**Which account a switch's buffer is** ([ADR-0018](adr/0018-three-switches.md), Part 4). A congested egress port is modelled the same way by an egress account and by the ingress scope; the two differ for the frames to the other ports:
- **an egress account** (`buffer`, with `resume` for hysteresis) refuses only what is queued to its port. Frames towards an idle port, such as a master's requests, pass while the congested port drops. The Phoenix FL SWITCH SMCS 4TX-PN and the Siemens SCALANCE XB005 are modelled so.
- **a drop state for the whole switch** (`pool` with `ingress_drop=switch`) refuses what enters on the ports beyond their reserves, whatever port it is queued to. The TP-Link LS108GP is modelled so: two senders' loss runs overlap 96–97 % on it.

The test on a testbed is whether the frames towards an idle port are lost while the congested port drops, for example from the frame counts per poll on the master's port. The calibrated sets are in [Switch profiles](switch-profiles.md).

**There are no hubs.** A shared-medium segment (half-duplex, CSMA/CD) is not modelled. A scenario with a `hub` node or a `collision_rate` observation is rejected (open issue 3).

*Tests: `test_cut_through_behaves_as_store_and_forward`, existing MAC tests in `test_simulation.py` (`TestNicFiltering`, `TestTopologyMacTables`).*

## 5. End stations

**NIC filtering.** Adapters, MQTT brokers, Modbus slaves and PROFINET devices accept only frames addressed to their own MAC. All other frames, flooded by a switch, are dropped without being counted.

**Each kind of end station handles accepted frames with zero processing time:**

| Station | On an accepted frame |
|---|---|
| Adapter | counts it for its metrics (any frame kind); PROFINET frames also go to its PROFINET consumer |
| MQTT broker | for a PUBLISH: one copy to every subscriber of its topic, in subscriber order, then a PUBACK to the publisher if `qos = 1`. A topic without a route is not forwarded. Other frames are ignored. |
| Modbus slave | for a request with its `unit_id`: one response to the requester, with the request's MBAP transaction id |
| PROFINET device | passes cyclic frames of its ARs to its PROFINET consumer |

An end station sends everything over its single link, in the egress queue order of [§3](#3-links-and-egress-queues): its own frames, and those of its flows ([§6](#6-traffic-sources)). Its egress queue is unbounded.

**Any end station can send and receive flows** ([ADR-0013](adr/0013-ingress-buffer-accounting.md)). A Modbus slave can be a traffic source too, as a host that serves Modbus and streams data on one port. A station other than an adapter accepts a flow's frames at its NIC and otherwise ignores them.

**When a frame is lost** at a bounded switch, nothing is retransmitted: the model has no transport layer ([ADR-0011](adr/0011-bounded-switch-buffers.md)).
- **Modbus:** a lost request or response leaves its poll without a response, and the master does not retry. An open-loop poll sends its next requests on schedule. A poll with `outstanding=1` waits for its timeout ([§6](#6-traffic-sources)), or forever without one.
- **MQTT:** a lost PUBLISH is neither forwarded nor acknowledged. A lost copy is lost to its subscriber. A lost PUBACK changes nothing.
- **PROFINET RT:** a lost cyclic frame leaves a gap, and the watchdog expires if it exceeds `hold × cycle` ([§7](#7-profinet-consumer)).

The ns-3 backend runs Modbus and MQTT over ns-3's TCP, which retransmits lost segments ([Execution backends](backends.md)).

*Tests: `test_a_lost_poll_stays_unanswered`, `test_a_lost_profinet_frame_expires_the_watchdog` in `test_buffers.py`; `test_without_a_timeout_a_lost_response_stops_the_pair` in `test_outstanding.py`.*

## 6. Traffic sources

- **Start time.** Every source starts at `t = delay_ms`, plus its phase with `phase=random`.
- **The phase** ([ADR-0018](adr/0018-three-switches.md), Part 2). A `constant` flow, a publish or a poll with `phase=random` runs as if its delay were `delay + φ`:
    - φ is the first 8 bytes, big-endian, of SHA-256 of `"<run.seed>:<source id>:phase"` (UTF-8), modulo T, the source's interval rounded to ns as in [§1](#1-time-and-units). For seed 42, `flow:a->b#0` and a rate of 830/s, T = 1 204 819 ns and φ = 20 447 ns.
    - **It is the same on every engine,** a function of the seed and the source id only. It takes nothing from the source's random stream, so no draw moves, and adding a source changes no other source's φ.
    - **`phase=zero`,** the default, is φ = 0. A random pattern has no phase, so `phase=random` needs `pattern=constant` on a flow. A PROFINET AR has none: its controller and device share their cycle.
- **Interval.** `T = 1 / rate` is the mean interval.
- **Random draws.** Each traffic statement has its own random stream. Random patterns and IMIX sizes of a flow draw only from the flow's stream, in the order the flow needs the numbers. Adding, removing or reordering another statement does not change them.
    - **Source id:** `"<kind>:<from>-><to>#<k>"`, where `<from>` is the node that runs the statement, `<to>` the node it is aimed at (a route's topic), and `k` the number of earlier statements of the same kind between the same two ends. Example: the second flow from `plc` to `host` is `flow:plc->host#1`.
    - **Stream seed:** the first 8 bytes of SHA-256 of `"<run.seed>:<source id>"` (UTF-8), read as a big-endian unsigned integer. For seed 42 and `flow:a->b#0` it is `5297917812165586412`.
    - **Generator:** each engine seeds its own generator from the stream seed. SimPy uses `random.Random`, and the Rust engine xoshiro256** seeded through SplitMix64. Engines are not required to produce the same draws, only the same distributions (ADR-0007, cross-engine equivalence). Both use the formulas of Python's `random` module for the exponential, Pareto and uniform draws, and the same IMIX and batch-size draws.

| Source | Frames |
|---|---|
| `Flow`, from any end station to another, `constant` | one frame at `delay + T`, `delay + 2T`, …, each instant rounded as in [§1](#1-time-and-units) |
| `Flow`, `poisson` | one frame after each exponential gap with mean `T`, the first gap starting at `delay`. Each gap is rounded to ns. |
| `Flow`, `batch` | groups at Poisson instants with mean gap `T · E[X]`. Each group is X frames queued at the same instant, X drawn per group from the batch distribution. The long-run rate is `rate`. |
| `Flow`, `bursty` | repeated ON/OFF cycles: L = max(1, ⌊Pareto(1.5)⌋) frames spaced `T/4` (the first one `T/4` after the cycle starts), then a silence of `T · L · U(0.3, 1.2)`. A cycle lasts `T · L` on average, so the long-run rate is `rate`. Frame *j* of a cycle is at `round(j · T/4)` after the cycle starts, and the silence is rounded to ns. |
| `Publish` | one PUBLISH at `delay + T`, `delay + 2T`, … |
| `Poll` | one request at `delay + T`, `delay + 2T`, …; with `outstanding=1`, only at the instants when the pair is free (below) |
| `ProfinetAR` | the controller sends an output frame, and the device an input frame, at `delay`, `delay + cycle`, `delay + 2·cycle`, … Note that the first frame goes out at `delay`, not one cycle later. |

**One request in flight** ([ADR-0012](adr/0012-modbus-one-request-in-flight.md)). A poll with `outstanding=1` keeps at most one request of its master–slave pair **outstanding**: sent, and neither answered nor timed out.
- **Poll instants.** At each instant of its schedule, the request is sent if no request is outstanding and the previous one did not complete at that same instant. Otherwise the instant is **skipped** and counted. The schedule itself does not change, so it does not drift.
- **Transaction ids.** The requests of a pair carry consecutive MBAP transaction ids from 0, and a response carries its request's id.
- **A response is accepted** if it carries the outstanding id and arrives at `a < s + τ`, where `s` is when the request was sent and `τ` the timeout, rounded to ns. It completes the transaction at `a`.
- **A timeout** fires at `s + τ` if the request is still outstanding: it counts as timed out and completes the transaction at `s + τ`.
- **Any other response is late and discarded:** it has a stale id or arrived at or after `s + τ`. Like every frame, it counts as accepted by the NIC (`frames_received`, `bytes_received`, `throughput`, `latency`). It is not a response for `modbus_latency` or `modbus_unanswered`.
- **Without `timeout`** an outstanding request is waited for forever.
- **One poll per pair.** A pair with `outstanding=1` has one poll statement (validation).

*Tests: `test_constant_flow_first_frame_after_one_interval`, `test_profinet_first_frame_at_delay`, `test_bursty_long_run_rate`, `test_source_ids`, `test_stream_seed_is_a_sha256_prefix`, `test_adding_a_source_does_not_change_the_others`, `test_run_seed_selects_the_draws`; the phase in `test_phase.py`: `test_it_is_a_sha256_prefix_modulo_the_period`, `test_it_lies_in_the_period_and_is_uniform_over_seeds`, `test_phase_zero_is_the_same_run_as_no_field`, `test_every_engine_runs_the_same_phases`, `test_adding_a_source_changes_no_other_phase`, `test_the_draws_of_a_random_flow_are_unchanged`, `test_a_zero_phase_locks_the_polls_to_the_cycle`; one request in flight in `test_outstanding.py`: `test_an_instant_is_skipped_while_a_request_is_outstanding`, `test_a_timeout_fires_exactly_after_its_time`, `test_a_response_at_the_timeout_is_late`, `test_without_loss_and_under_the_period_nothing_changes`.*

## 7. PROFINET consumer

- **Exchanges per AR.** Each AR has two data directions: outputs to the device, inputs to the controller. Each receiving side supervises its own direction.
- **Latency** of a cyclic frame is its arrival time minus its origin time.
- **Jitter** is `|Δ − cycle|`, where Δ is the time since the previous frame of the same AR and direction. It is defined from the second frame on.
- **Watchdog:**
    - it starts with the first frame of a direction;
    - it expires when no frame arrives within `hold × cycle` of the previous one;
    - each gap counts as at most one expiry, and supervision restarts with the next frame;
    - the exchange is not aborted (ADR-0005).

## 8. Metrics

**Sampling:**
- Each observation samples at `t = k · every`, for k = 1, 2, … and every `t < duration`.
- A **window** is the interval since the previous sample.
- **Window metrics** take no sample when their window is empty.
- All other metrics take a sample every time.

| Metric | Value at a sample | Unit |
|---|---|---|
| `throughput` | frame bytes the adapter accepted in the window × 8 / window length | Mb/s |
| `latency` | mean of (arrival − origin time) over frames the adapter accepted in the window, of any kind. *Window metric.* | µs |
| `bytes_received` | total frame bytes the adapter accepted so far / 10⁶ | MB |
| `bytes_sent` | total frame bytes whose transmission on the end station's link has completed so far / 10⁶ | MB |
| `modbus_latency` | mean of (arrival − origin time) over Modbus responses the adapter accepted in the window: the round-trip time from sending the request. A late response is not counted ([§6](#6-traffic-sources)). *Window metric.* | µs |
| `queue_depth` | frames waiting in all egress queues of the switch, not counting frames being transmitted | frames |
| `utilization` | wire bits, frame + 20 B per frame, of the frames whose transmission completed on the links *into* the node in the window, as a share of those links' combined capacity over the window. A saturated link shows 100 %. | % |
| `broker_queue` | frames delivered to the broker and not yet processed. The broker has no service time, so this is non-zero only for frames arriving at the sample instant itself. | frames |
| `pn_latency` | mean PROFINET latency over cyclic frames received in the window. *Window metric.* | µs |
| `pn_jitter` | maximum jitter over the window. *Window metric.* | µs |
| `pn_watchdog_expiries` | total expiries so far, over all ARs of the node | count |
| `drops` | frames and copies the switch dropped for lack of buffer in the window: ingress and egress drops ([§3](#3-links-and-egress-queues)). Sampled every time, 0 included. | frames |
| `drops_total` | the same, so far | frames |
| `ingress_drops_total` | frames the switch's ingress accounts dropped so far | frames |
| `egress_drops_total` | frames and copies the switch's egress accounts dropped so far | frames |
| `ingress_drop_episodes_total` | drop episodes of the switch's ingress accounts so far ([§3](#3-links-and-egress-queues)). With `ingress_drop=switch`, the switch's entries into its drop state | episodes |
| `egress_drop_episodes_total` | drop episodes of its egress accounts so far | episodes |
| `ingress_drop_time_total` | time its ingress accounts have spent in the drop state so far, summed over its ports, up to the sample; 0 without resume levels. With `ingress_drop=switch`, the switch's time in its drop state | ms |
| `egress_drop_time_total` | the same, for its egress accounts | ms |
| `pool_occupancy` | the switch's pool use, `Σ_p max(0, occ_p − reserve)`, in the pool's unit; 0 without a pool ([§3](#3-links-and-egress-queues)) | the pool's unit |
| `frames_sent` | frames whose transmission on the end station's link has completed so far | frames |
| `frames_received` | frames the adapter accepted so far | frames |
| `modbus_unanswered` | Modbus requests the adapter's polls have sent so far, less the responses it has accepted so far: lost polls plus polls in flight. With `outstanding=1`, requests that timed out plus those outstanding. | polls |
| `modbus_timeouts` | requests of the adapter's polls that have timed out so far | polls |
| `modbus_skipped` | poll instants the adapter's polls have skipped so far, because a request was outstanding | polls |

**On a Modbus slave** ([ADR-0013](adr/0013-ingress-buffer-accounting.md)), `modbus_latency`, `modbus_unanswered`, `modbus_timeouts` and `modbus_skipped` have the definitions above, over the polls of that slave from every master. They are measured at the masters. `frames_sent` and `bytes_sent` are observable on every end station; every other station metric only on the node types of the [language reference](language-reference.md#observe-register-a-metric-to-sample).

A metric's result key is `"<metric>:<node>"`. Its samples are `(time_ms, value)` pairs in time order.

**Exact values.** Counters and sums are integers: bytes, bits, frames, and nanoseconds of latency and jitter. A value is their exact quotient, rounded to a float once, so it does not depend on the order in which an engine adds things up. Here `W` is the window length in ns, which can differ by 1 ns between windows because instants are rounded:

- **`throughput`:** `bytes × 8 000 / W` Mb/s.
- **`latency`, `modbus_latency`, `pn_latency`:** `Σ latency_ns / (count × 1 000)` µs.
- **`pn_jitter`:** `max jitter_ns / 1 000` µs.
- **`bytes_sent`, `bytes_received`:** `bytes / 10⁶` MB.
- **`utilization`:** `wire_bits × 10⁵ / (Σ speed × W)` %, where `speed` is in Mb/s.

**Frame bytes, not wire bytes.** The byte metrics count frames, header to FCS, without the preamble, SFD and gap, as switch and NIC counters do. So a saturated 100 Mb/s link carrying 64 B frames shows 76.2 Mb/s of `throughput` and 100 % `utilization`.
- **Counts** (`queue_depth`, `broker_queue`, `pn_watchdog_expiries`, `drops`, `drops_total`, `ingress_drops_total`, `egress_drops_total`, `ingress_drop_episodes_total`, `egress_drop_episodes_total`, `frames_sent`, `frames_received`, `modbus_unanswered`, `modbus_timeouts`, `modbus_skipped`) as they are.
- **Drop time:** `ns / 10⁶` ms, rounded once.
- **The mean drop run** of a scope is its drops over its episodes, e.g. `ingress_drops_total / ingress_drop_episodes_total`. With `ingress_drop=switch` that is not one port's run: an episode holds the runs of every port refused in it. A port's runs need per-port metrics, which are not yet observable.
- **Polls with one request in flight.** For an adapter whose polls all have `outstanding=1`, `modbus_unanswered` is `modbus_timeouts` plus its pairs with a request outstanding, and its poll instants so far are its requests sent plus `modbus_skipped`.
- **Loss of a flow** `a → b`, when `a` sends nothing else: `frames_sent:a − frames_received:b` is the frames dropped plus the frames in flight, which are at most the buffers on the path and a frame per link.

*Tests: `test_metric_definitions`, `test_window_metrics_skip_empty_windows`, `test_modbus_latency_is_round_trip`, `test_mqtt_latency_is_end_to_end`, `test_watchdog_expiries_are_cumulative`; `test_loss_is_frames_sent_less_frames_received` in `test_buffers.py`; `test_the_counts_are_consistent` in `test_outstanding.py`.*

## 9. Simultaneous events

**Events at the same simulated instant are processed in the order they were scheduled** (first in, first out). These cases are observable:

- **A frame arriving at exactly a sample instant** belongs to the window that ends there if its arrival was scheduled before the sample, and to the next window otherwise.
- **Frames queued at the same instant on one egress queue** are served by priority, then in the order they were queued:
    - a batch group in draw order;
    - broker copies in subscriber order, then the PUBACK.
    - This holds on an idle port too: its transmitter takes a frame after the events already scheduled for the instant, so it takes the highest-priority frame queued by then.
- **A poll with one request in flight** at the instant its previous request completes, by a response or a timeout, skips that instant, whichever event comes first. A response arriving at exactly its timeout is late, whichever comes first ([§6](#6-traffic-sources)). Neither rule depends on the order of events.
- **Admissions to a switch's accounts** at the same instant are decided in the order the switch forwards the frames, each against what the accounts hold at that moment ([§3](#3-links-and-egress-queues)). Copies of a flooded frame are decided in port order. A frame the transmitter has taken no longer counts, in its egress account or, if it was its last copy, in its ingress account.
- **The drop state** is part of that moment's state: a frame decided before the release that ends a drop state is refused, and one decided after it is admitted if it fits. That holds for a drain too: the release that completes it comes before a forward at the same instant, or after it, in event order. With `ingress_drop=switch` the same holds for the switch's state: a frame decided before that release can be admitted only within its reserve. With `ingress_drain_count=net` that release is the one at which the occupancy has fallen by the drain, so a frame admitted at the instant of an earlier release, after it, delays the end. The marks of `ingress_mark` are taken at the refusal that enters the state, from the occupancies at that moment.

**Start-up order** decides the scheduling order of the first events:
- link transmitters are started first, in link order, a then b direction;
- node processes are started in scenario node order;
- each adapter starts its sources in this order: PROFINET ARs, flows, publishes, polls;
- metric samplers start after all nodes, in observation order.

**Effect on cross-engine equivalence.** Every engine uses the same integer clock and the same rounding rules ([§1](#1-time-and-units)). So two events coincide in one engine exactly when they coincide in all of them, and the rules above order them the same way. Deterministic scenarios therefore give the same samples in every engine, with no tolerance (ADR-0007, ADR-0009).

## Open issues

Every disagreement between this page and the intended model is listed here, with its resolution once decided.

| # | Issue | Current behaviour (reference engine) | Status |
|---|---|---|---|
| 1 | `bursty` does not keep `rate` as its long-run average | The mean ON/OFF cycle per frame was `1.5 T`, so the long-run rate was `rate / 1.5`. | resolved in ADR-0007 step 5: the silence is `T · L · U(0.3, 1.2)` |
| 2 | `mode="cut-through"` is not modelled | Accepted and ignored. Every switch is store-and-forward. | accepted: ignored until needed |
| 3 | Hubs were not a shared medium | They had per-port queues with strict priority, and collisions were approximated as simultaneous arrivals, so `collision_rate` almost never counted any. | resolved: hubs and `collision_rate` removed. A shared segment would come back as a new node kind with half-duplex links and CSMA/CD. |
| 4 | Wire overhead was not counted | Preamble, SFD and inter-frame gap were not on the wire, protocol sizes left the FCS out, frames could be shorter than 64 B, and flows with a priority had no tag. A link carried 31 % more 64 B frames than real Ethernet. | resolved in ADR-0010: frames on the wire as real Ethernet |
| 5 | One random stream for all sources | Adding or reordering one source changed the draws of all others. | resolved in ADR-0007 step 5: one stream per traffic statement |
| 6 | SimPy did not use integer nanoseconds | Time was float µs. Periodic sources added the interval to the clock, and metrics were float sums. | resolved in ADR-0007 step 7: SimPy runs on integer nanoseconds |
| 7 | Queues were unbounded | No frame was ever dropped, so at and above saturation delay grew without limit, where a real switch caps it and drops frames. A testbed measured a capped RTT and 0.09 % loss at ρ = 0.996, where the model predicted a p99 of 79 ms. | resolved in ADR-0011: a switch's `buffer` bounds its egress queues, with tail drop |
| 8 | Buffers were one egress limit in bytes | A testbed switch dropped the frames of the port that congested it, small ones as often as large ones, and none of another port's frames to the same egress port. One egress limit in bytes cannot do either. | resolved in ADR-0013: ingress accounts per port, and limits in frames |
| 9 | Only adapters sent flows | A host that is a traffic source and a Modbus server on one port needed two nodes on two links, which puts its responses on their own ingress port. | resolved in ADR-0013: flows between any two end stations |
| 10 | Limits counted frames, and dropped only what did not fit | The testbed switch holds about 740 small frames, 190 of 512 B and 60 of 1 518 B: 128 B cells. Its losses come in runs of 6.4–6.7 frames, never one, and take small frames with them, which tail drop in cells cannot do. | resolved in ADR-0014: limits in cells, and a resume level |
| 11 | Each ingress port had a buffer of its own | Two senders to one port lost twice the frames, in runs half as long, with the delay capped as by one shared limit, and no port's loss episode overlapped the other's (an analysis error, two unaligned sender clocks: corrected by ADR-0016); ADR-0014's own-occupancy resume gives runs of 6.6. | resolved in ADR-0015: a shared pool, a reserve per port, and a drop state ended by a drain |
| 12 | Each ingress port had a drop state of its own | Measured on one clock, 96–97 % of two Pis' loss runs overlap one of the other's, with runs of 3.2–3.4 and 12–15 % single; per-port drop states overlap 45–51 % of runs, with runs of 3.6–3.9 and 5–6 % single. | resolved in ADR-0016: `ingress_drop=switch`, a drop state for the whole switch, with the reserve exempt |
| 13 | The switch's drop state lasted its drain whatever it admitted | With a light port beside a heavy one, the hardware's state lasts `T₀ / (1 − λ_light/μ)` within 1 %, and the heavy port's runs are up to 20 % longer than ADR-0016's; a light port is also protected far beyond its reserve. | resolved in ADR-0017: the duration by Part 1, `ingress_drain_count=net`; the protection by Part 2, `ingress_pool_count=total`, `ingress_alpha` and `ingress_mark`, with a blind light-loss MAE of 0.12 points over 21 cases |
| 14 | A frame fits if its own cells are free | The Siemens SCALANCE XB005 admits a frame only with room for one of 1 518 B. Tail drop errs by 3.3 pp, and up to 10 pp, on streams of smaller frames, where the hardware's loss hardly depends on the frame's size. | resolved in ADR-0018 Part 1: `fit_min=1518`, room for the largest frame on every account |
| 15 | Periodic sources start at their delay, whatever the seed | A CBR flow and periodic polls lock in phase. With the testbed's poll timeout of 1 s, which TCP's retransmission after about 215 ms does not have, the Modbus responses of one case are lost in 41.9 % of every seed, against 2 % on the hardware. | resolved in ADR-0018 Part 2: `phase=random`, and the testbed's polls with `timeout=200` |

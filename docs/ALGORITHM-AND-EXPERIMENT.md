# Allocation and route stability experiment

## Allocation and routing algorithms

The recommender assigns one of four synthetic severity classes using a random forest. A new dispatch filters out busy or out-of-service units and requires advanced life support for Critical incidents. It filters hospitals by free beds and required facilities, then ranks options by predicted ETA with distance and capacity tie-breakers as applicable.

For a snapshot with revision `r`, confirmation computes resource eligibility and constructs the new incident. The write executes `UPDATE ... WHERE id=1 AND revision=r`, atomically incrementing the revision. Only an active incident consumes a unit and a bed. Every writer that changes the dispatch snapshot follows the same revision check, including resource edits, patient edits, rerouting, advancement and cancellation. A losing write returns a conflict and the operator must retry on current data. The application deliberately avoids automatic selection of a different unit or hospital without operator confirmation.

The offline graph uses Dijkstra with segment length × 1.7 min/km × traffic multiplier. An explicit closure removes a segment. Remaining route geometry includes the simulated current position. The current and candidate routes are compared using weighted time under the same profile. Keep the current path when the saving is below the larger of **0.75 minutes** and **10%** of its recosted duration. Switch if the current path uses the blocked edge. Route acceptance updates the displayed ETA, leg and reason. The ETA random forest predicts the displayed estimate for supported inputs. The stability decision itself uses graph-weighted time. Optional OSRM legs refresh without applying the internal graph comparison.

## Reproduce the benchmark

From the project root, run `python -m backend.benchmark`. The benchmark uses temporary local SQLite files and a deterministic simulation graph.

- **Allocation baseline** — Two workers read the same free capacity and each unconditionally writes its intended claim. A barrier ensures both observe the same revision. The baseline records false success when the last write overwrites the earlier successful response.
- **Atomic allocation** — Same workload and resources with the production version predicate. Both resource claims are represented by one record. Twenty rounds, each with two workers.
- **Routing baseline** — Adopt the lowest weighted-time Dijkstra route on each update. Compare with the same candidate sequence and stability layer for 47 fixed origin/destination pairs. Each pair sees traffic oscillations, a closure on the stable path and reopening. Travel-time comparisons reprice both paths under the same profile.

| Metric | Baseline | Prototype |
|---|---:|---:|
| Duplicate same-resource acknowledgments | 20 | 0 |
| Acknowledged reservations missing from final state | 20 | 0 |
| Consistent forced race rounds | 0 / 20 | 20 / 20 |
| Mean simulated allocation-attempt latency | 25.891 ms | 22.106 ms |
| Route switches across 329 updates | 138 | 61 |
| Mean increase in weighted duration per update | 0 min | 0.080 min |
| Largest increase in weighted duration | 0 min | 2.912 min |
| Mean routing compute time per update | 0.521 ms | 0.538 ms |
| Selected paths using the simulated closed edge | 0 | 0 |
| Mean weighted minutes to scene in moving replay | 14.442 min | 13.800 min |
| Completed moving pickup scenarios | 47 / 47 | 47 / 47 |

Timings are from one Windows run and include local SQLite I/O and thread synchronization in the allocation experiment. They do not establish a speed advantage. The fixed-position replay measures geometry changes. The separate moving replay advances 650 m per step and applies the same traffic sequence at three-step intervals to both policies. It uses a fixed simulated closure at nodes 25–26 and sums weighted duration along the traversed geometry. A candidate may include backtracking to reach its graph anchor. Holding a route may avoid such movement in this replay. Neither replay estimates patient outcomes or actual travel times. The captured machine-readable output is in benchmark-results.json. The worst additional weighted time should be evaluated alongside the mean. The existing API integration test drives the simulated unit through scene arrival and hospital handoff separately. The report measures elapsed demo time from the stored dispatch and arrival events.

The held-out synthetic set yielded **100% severity-label agreement** and **1.705 minutes ETA mean absolute error** over 280 rows, after training on 1,120 rows. Severity agreement is measured against the rules used to generate the labels. It does not establish clinical accuracy.

## Research gap and next experiments

Existing work already models hospital choice based on bed availability and travel factors. Existing navigation patents disclose minimum time-savings thresholds. See [bed availability simulation study](https://pmc.ncbi.nlm.nih.gov/articles/PMC11607951/) and [US8700327B2](https://patents.google.com/patent/US8700327B2/en). The prototype tests the narrower engineering question of whether a shared revision can enforce paired allocation while a bounded route-change policy limits churn in the same incident lifecycle.

A stronger comparison would add a transactionally correct allocation baseline, time-based moving-vehicle replays, calibrated closure and congestion traces, several fleet sizes and PostgreSQL multiworker runs. Report throughput and tail latency, actual simulated pickup and handoff durations, the worst detour, and sensitivity to each threshold. Test priority-aware bounds for Critical incidents and compare separate versus integrated route and allocation state changes.

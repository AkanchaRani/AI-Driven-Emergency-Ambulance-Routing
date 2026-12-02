# Technical invention disclosure for initial LPU IPR Cell discussion

## Conflict-safe emergency resource allocation with stability-aware dynamic ambulance routing

**Stage** — Implemented academic simulation with a reproducible benchmark. Record the actual individual contributions, conception dates, any prior demonstrations or public disclosures, and institutional ownership details with the project team and the LPU IPR Cell.

**Technical problem** — Concurrent recommendations can select the same ambulance and hospital capacity from a stale state. Traffic updates can also alternate between nearly equal routes, repeatedly changing the route displayed to a crew. The system needs one consistent record of the accepted assignment and its current route.

**Prototype mechanism**

1. Read a database snapshot and revision. Identify eligible units and hospitals using unit availability and capability, hospital facilities and remaining capacity, and current simulated travel estimates.
2. At confirmation, recompute eligibility. Attach the selected unit and hospital, initial route and activity event to one incident. Commit only if the database revision still matches. Reject a stale confirmation without reserving either resource. Completion, cancellation and resource editing use the same versioned state.
3. Upon a traffic update, compute a candidate route and recost the remaining incumbent under the same profile. Retain the incumbent unless the candidate saves at least 0.75 minutes and 10% of the incumbent's weighted duration. Replace an incumbent that traverses a closed edge regardless of the saving. Update the selected route, traffic state and reason together, without changing the existing allocation.
4. Use the persisted incident as the source for the dispatch map, activity log, crew view and notification history.

**Technical effect observed** — Twenty forced same-resource races produced twenty duplicate acknowledgments with the unguarded baseline and zero with the versioned commit. In 329 fixed-position graph updates, the stability rule reduced route switches from 138 to 61, with a mean weighted-duration increase of 0.080 minutes. See [algorithm and experiment](ALGORITHM-AND-EXPERIMENT.md) for the workload, peak delay and reproducibility limits.

## Prior-art comparison

| Publication and relevant claims | Overlap | Possible implementation distinction to investigate |
|---|---|---|
| [US7395151B2](https://patents.google.com/patent/US7395151B2/en), claims 1 and 3–4 | Emergency route design, selected route modification, location tracking, and updating a route when conditions change. | PulseRoute attaches a stability decision and its audit event to one versioned incident that also governs paired resource reservations. |
| [US20190197438A1](https://patents.google.com/patent/US20190197438A1/en), claims 1, 6 and 8 | Patient and vehicle location, a care center, weighted transport times and changes to routing instructions after monitoring. | The prototype focuses on revision-checked reservation of a vehicle and bed together, followed by a same-profile comparison of the current and candidate legs. |
| [US10832579B2](https://patents.google.com/patent/US10832579B2/en), claims 1, 3–5 and 14 | Available ambulance selection, hospital scoring, routing and ETA notifications. | The comparison to investigate is joint commit semantics under contention and retention of a feasible route while the resource assignment stays fixed. |
| [US20260082195A1](https://patents.google.com/patent/US20260082195A1/en), claims 1, 3, 6, 8 and 12 | Facility choice using patient, facility and traffic data, plus recommendations to reserve facility resources. | The prototype performs an enforced unit-and-bed reservation in the simulator. The publication also addresses communications-network routing of medical-device data, a different route domain. |
| [US8700327B2](https://patents.google.com/patent/US8700327B2/en), threshold embodiments | Replacing a navigation route based on minimum travel-time savings, including proportional thresholds. | A travel-time threshold alone has clear overlap. Evaluate the precise change and failure semantics of the integrated emergency lifecycle. |
| [US9360335B1](https://patents.google.com/patent/US9360335B1/en), dynamic rerouting disclosure | Recommending alternate navigation routes conditional on projected time savings and additional route criteria. | A closure-based bypass and version-checked incident commit are the specific behaviors to compare in a broader search. |

The four requested publications and two additional navigation patents are a preliminary screen. The distinctions in the last column are hypotheses drawn from reading the disclosed subject matter, not findings about claim scope. The reservation primitive is ordinary optimistic concurrency control. The threshold is closely related to published navigation methods. Their combination may be considered an expected integration, particularly because a threshold decision and reservation rule operate at distinct lifecycle stages.

For the IPR Cell discussion, bring the source, dated experiment output, contribution records, and known disclosures. The open technical question is whether coordinating route and allocation changes through a shared revision yields a measurable benefit over a transactional dispatcher with a separate rerouting service under realistic conditions. Separate claim, patentability and freedom-to-operate assessments require qualified review and broader searches.

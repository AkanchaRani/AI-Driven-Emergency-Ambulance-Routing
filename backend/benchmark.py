"""Run the controlled allocation race and traffic replay with python -m backend.benchmark."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from threading import Barrier
from time import perf_counter

from . import store
from .models import METRICS
from .routing import NODES, advance_position, distance, simulated_route
from .stability import connect, recost, stabilize

ALLOC_ROUNDS = 20
START_END_PAIRS = [(start, end) for start in (6, 10, 18, 25, 26, 31, 43, 50)
                   for end in (6, 23, 33, 47, 53, 54) if start != end]
PROFILES = ["Moderate", "Heavy", "Moderate", "Heavy", "Clear", "Road closure", "Clear"]


def allocations(use_revision):
    times = []
    accepts = []
    lost = 0
    with TemporaryDirectory() as folder, ThreadPoolExecutor(max_workers=2) as workers:
        store.DB_PATH = Path(folder) / "benchmark.sqlite3"
        store.DATABASE_URL = None
        store.initialize()
        for _ in range(ALLOC_ROUNDS):
            revision, snapshot = store.read()
            store.write(revision, {**snapshot, "missions": []})
            barrier = Barrier(2, timeout=10)

            def reserve(index):
                started = perf_counter()
                revision, view = store.read()
                assert not view["missions"]
                barrier.wait()
                view["missions"] = [{"id": index, "unit_id": "AMB-01", "hospital_id": "H-01"}]
                if use_revision:
                    accepted = store.write(revision, view)
                else:
                    with store.connection() as (conn, placeholder):
                        conn.execute(f"UPDATE dispatch_state SET payload={placeholder} WHERE id=1",
                                     (json.dumps(view),))
                    accepted = True
                return accepted, (perf_counter() - started) * 1000

            results = list(workers.map(reserve, range(2)))
            accepted = sum(success for success, _ in results)
            accepts.append(accepted)
            lost += accepted - len(store.read()[1]["missions"])
            times.extend(elapsed for _, elapsed in results)

    return {"rounds": ALLOC_ROUNDS, "duplicate_acknowledgments": sum(count - 1 for count in accepts),
            "lost_acknowledged_reservations": lost,
            "consistent_rounds": sum(count == 1 for count in accepts),
            "mean_attempt_latency_ms": round(mean(times), 3)}


def route_replay():
    counts = {"baseline_switches": 0, "stability_switches": 0,
              "stability_retained_different_path": 0, "closure_violations": 0}
    delays = []
    baseline_times = []
    stable_times = []
    for start, end in START_END_PAIRS:
        baseline = stable = simulated_route(start, end, "Clear")
        for profile in PROFILES:
            closed = None
            if profile == "Road closure":
                nodes = stable["nodes"]
                position = (len(nodes) - 2) // 2
                closed = tuple(sorted(nodes[position:position + 2]))
            started = perf_counter()
            new_route = simulated_route(start, end, profile, closed)
            computed = perf_counter()
            chosen, _ = stabilize(stable, new_route, profile, closed)
            baseline_times.append((computed - started) * 1000)
            stable_times.append((perf_counter() - started) * 1000)
            counts["baseline_switches"] += new_route["nodes"] != baseline["nodes"]
            counts["stability_switches"] += chosen["nodes"] != stable["nodes"]
            counts["stability_retained_different_path"] += chosen["nodes"] != new_route["nodes"]
            edges = zip(chosen["nodes"], chosen["nodes"][1:])
            counts["closure_violations"] += any(tuple(sorted(edge)) == closed for edge in edges)
            delays.append(chosen["base"] * chosen["congestion"] - new_route["base"] * new_route["congestion"])
            baseline, stable = new_route, chosen
    return {**counts, "origin_destination_pairs": len(START_END_PAIRS), "updates": len(delays),
            "mean_extra_weighted_minutes": round(mean(delays), 3),
            "max_extra_weighted_minutes": round(max(delays), 3),
            "mean_baseline_compute_ms": round(mean(baseline_times), 3),
            "mean_stability_compute_ms": round(mean(stable_times), 3)}


def moving_pickups(use_stability):
    times = []
    for start, end in START_END_PAIRS:
        leg = simulated_route(start, end, "Clear")
        profile = "Clear"
        elapsed = 0
        for step in range(150):
            if step % 3 == 0:
                profile = PROFILES[(step // 3) % len(PROFILES)]
                closure = (25, 26) if profile == "Road closure" else None
                position = leg["points"][0]
                nearest = min(NODES, key=lambda node: distance(position, NODES[node]))
                candidate = connect(simulated_route(nearest, end, profile, closure), position, profile)
                leg = stabilize(leg, candidate, profile, closure)[0] if use_stability else candidate
            before = recost(leg, profile)
            leg = recost({**leg, "points": advance_position(leg["points"])}, profile)
            elapsed += before["base"] * before["congestion"] - leg["base"] * leg["congestion"]
            if len(leg["points"]) == 1:
                times.append(elapsed)
                break
    return {"completed_pickups": len(times), "scenarios": len(START_END_PAIRS),
            "mean_weighted_minutes_to_scene": round(mean(times), 3) if times else None}


if __name__ == "__main__":
    print(json.dumps({"baseline_allocation": allocations(False), "atomic_allocation": allocations(True),
                      "route_replay": route_replay(), "moving_baseline": moving_pickups(False),
                      "moving_stability": moving_pickups(True), "model_evaluation": METRICS}, indent=2))

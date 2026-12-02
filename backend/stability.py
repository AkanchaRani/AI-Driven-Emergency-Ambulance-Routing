"""Compare candidate and remaining paths under the same traffic profile."""
from .routing import distance, factor, TRAFFIC

MIN_SAVING_MINUTES = 0.75
MIN_SAVING_FRACTION = 0.10


def remaining_nodes(leg):
    if leg["source"] != "Simulation":
        return []
    return leg["nodes"][-len(leg["points"]):]


def connect(leg, position, traffic):
    """Include the simulated connector from a vehicle position to the route origin."""
    km = distance(position, leg["points"][0])
    if km <= .001:
        return leg
    base = leg["base"] + km * 1.7
    weighted = leg["base"] * leg["congestion"] + km * 1.7 * TRAFFIC[traffic]
    return {**leg, "points": [position, *leg["points"]], "km": leg["km"] + km,
            "base": base, "congestion": weighted / base}


def recost(leg, traffic):
    nodes = remaining_nodes(leg)
    points = leg["points"]
    distances = [distance(a, b) for a, b in zip(points, points[1:])]
    multipliers = [factor(a, b, traffic) for a, b in zip(nodes, nodes[1:])]
    # A reroute can add a short connector from a mid-edge position to a graph node.
    if len(distances) > len(multipliers):
        multipliers.insert(0, TRAFFIC[traffic])
    km = sum(distances)
    base = km * 1.7
    weighted = sum(length * 1.7 * multiplier for length, multiplier in zip(distances, multipliers))
    return {**leg, "km": km, "base": base, "congestion": weighted / base if base else 1}


def stabilize(incumbent, candidate, traffic, closure):
    """Return the chosen remaining leg and an auditable decision."""
    if incumbent["source"] != "Simulation" or candidate["source"] != "Simulation":
        return candidate, "provider route refreshed"

    nodes = remaining_nodes(incumbent)
    if closure and any(tuple(sorted(edge)) == closure for edge in zip(nodes, nodes[1:])):
        return candidate, "closed segment bypassed"

    retained = recost(incumbent, traffic)
    weighted = retained["base"] * retained["congestion"]
    saving = weighted - candidate["base"] * candidate["congestion"]
    if candidate["points"] != incumbent["points"] and saving >= max(MIN_SAVING_MINUTES, weighted * MIN_SAVING_FRACTION):
        return candidate, "material travel-time saving"
    return retained, "existing route retained"

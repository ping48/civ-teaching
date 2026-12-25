"""Hex-grid maths: axial (q, r) coordinates, pointy-top hexes."""

from collections.abc import Callable
from heapq import heappop, heappush

Hex = tuple[int, int]

# E, NE, NW, W, SW, SE
_DIRECTIONS: tuple[Hex, ...] = ((1, 0), (1, -1), (0, -1), (-1, 0), (-1, 1), (0, 1))


def neighbors(h: Hex) -> list[Hex]:
    q, r = h
    return [(q + dq, r + dr) for dq, dr in _DIRECTIONS]


def distance(a: Hex, b: Hex) -> int:
    dq = a[0] - b[0]
    dr = a[1] - b[1]
    return (abs(dq) + abs(dr) + abs(dq + dr)) // 2


def offset_to_axial(col: int, row: int) -> Hex:
    """Convert odd-r offset coordinates (odd rows shifted right) to axial."""
    return col - (row - (row & 1)) // 2, row


def axial_to_offset(h: Hex) -> tuple[int, int]:
    q, r = h
    return q + (r - (r & 1)) // 2, r


def find_path(
    start: Hex, goal: Hex, cost: Callable[[Hex, Hex], float | None]
) -> list[Hex] | None:
    """A* from start to goal; the path excludes start and includes goal.

    cost(a, b) is the price of stepping from a to its neighbour b, or None if
    that step is impassable. Every price must be at least 1, or the path found
    may not be the cheapest. The grid has no edges of its own, so cost must
    return None off the map, or a search for an unreachable goal never ends.
    """
    frontier = [(distance(start, goal), 0, start)]
    best = {start: 0}
    came_from: dict[Hex, Hex] = {}
    while frontier:
        _, spent, here = heappop(frontier)
        if here == goal:
            path = []
            while here != start:
                path.append(here)
                here = came_from[here]
            return path[::-1]
        if spent > best[here]:
            continue  # stale entry: a cheaper way here was found later
        for step in neighbors(here):
            price = cost(here, step)
            if price is None:
                continue
            total = spent + price
            if step not in best or total < best[step]:
                best[step] = total
                came_from[step] = here
                heappush(frontier, (total + distance(step, goal), total, step))
    return None

"""Hex-grid maths: axial (q, r) coordinates, pointy-top hexes."""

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

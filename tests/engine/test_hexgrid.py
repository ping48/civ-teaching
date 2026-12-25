from obc.engine.hexgrid import (
    axial_to_offset,
    distance,
    find_path,
    neighbors,
    offset_to_axial,
)


def test_distance_and_neighbors():
    assert distance((0, 0), (3, -1)) == 3
    assert len(set(neighbors((2, 2)))) == 6
    assert all(distance((2, 2), n) == 1 for n in neighbors((2, 2)))


def test_neighbor_order():
    # E, NE, NW, W, SW, SE
    assert neighbors((0, 0)) == [(1, 0), (1, -1), (0, -1), (-1, 0), (-1, 1), (0, 1)]


def test_offset_round_trip():
    for col in range(6):
        for row in range(6):
            assert axial_to_offset(offset_to_axial(col, row)) == (col, row)


def test_offset_is_odd_r():
    # Odd rows are shoved half a hex to the right.
    assert offset_to_axial(0, 1) == (0, 1)
    assert offset_to_axial(0, 2) == (-1, 2)
    assert offset_to_axial(2, 3) == (1, 3)


def test_path_avoids_impassable():
    wall = {(1, 0), (1, -1), (0, 1)}
    cost = lambda a, b: None if b in wall else 1
    path = find_path((0, 0), (2, 0), cost)
    assert path[-1] == (2, 0) and not wall & set(path)
    assert find_path((0, 0), (2, 0), lambda a, b: None) is None


def test_path_prefers_cheaper_longer_route():
    cost = lambda a, b: 10 if b == (1, 0) else 1
    path = find_path((0, 0), (2, 0), cost)
    assert (1, 0) not in path and len(path) == 3


def test_path_to_own_hex_is_empty():
    assert find_path((0, 0), (0, 0), lambda a, b: 1) == []

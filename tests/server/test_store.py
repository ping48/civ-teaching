import pytest

from obc.engine import turn
from obc.server.store import Store


def test_store_round_trip_and_missing_game(tmp_path):
    path = str(tmp_path / "saves.db")
    state = turn.new_game("france", 7)
    game_id = Store(path).create(state)

    store = Store(path)
    assert store.load(game_id) == state
    state.us_entry = 12
    store.save(game_id, state)
    assert Store(path).load(game_id).us_entry == 12
    [entry] = store.list()
    assert entry.keys() == {"id", "player", "date", "phase", "updated"}
    assert (entry["id"], entry["player"], entry["date"], entry["phase"]) == (
        game_id, "france", "1914-07", "crisis")
    with pytest.raises(KeyError):
        store.load("nothing")
    with pytest.raises(KeyError):
        store.save("nothing", state)

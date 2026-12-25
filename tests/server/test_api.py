import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from obc.bots.bot import crisis_choice, take_bot_turn
from obc.engine import crisis, turn
from obc.engine.actions import apply_action, parse_action
from obc.engine.fog import visible_hexes
from obc.server.app import create_app
from obc.server.store import Store
from obc.server.view import game_view

POWERS = {"germany", "austria", "ottoman", "france", "britain", "russia", "italy"}


@pytest.fixture
def store(tmp_path):
    return Store(str(tmp_path / "saves.db"))


@pytest.fixture
def client(store):
    return TestClient(create_app(store))


def new_game(client, player="germany", seed=5) -> str:
    response = client.post("/api/games", json={"player": player, "seed": seed})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def historical(state) -> dict:
    return {"type": "crisis_choice",
            "option_id": crisis.historical_choice(state, state.player)}


def to_war(client, store, game_id) -> dict:
    while store.load(game_id).phase == "crisis":
        response = client.post(f"/api/games/{game_id}/actions",
                               json=historical(store.load(game_id)))
        assert response.status_code == 200, response.text
    return client.get(f"/api/games/{game_id}").json()


def test_countries_are_the_seven_playable_with_briefings(client):
    countries = client.get("/api/countries").json()
    assert {c["id"] for c in countries} == POWERS
    assert all(c["name"] and c["briefing"].count(". ") >= 1 for c in countries)


def test_create_then_view_is_crisis_for_chosen_country(client):
    game_id = new_game(client, "france")
    view = client.get(f"/api/games/{game_id}").json()
    assert (view["phase"], view["country"], view["turn"]) == ("crisis", "france", 0)
    assert view["crisis"]["options"] and view["crisis"]["chosen"] is None
    assert view["letters"] == [] and view["realwar"] is None
    assert view["events"] == [] and view["decisions"] == [] and view["proposals"] == []
    assert [g["id"] for g in client.get("/api/games").json()] == [game_id]


def test_only_a_playable_country_can_be_chosen(client):
    for player in ("serbia", "narnia"):
        response = client.post("/api/games", json={"player": player})
        assert response.status_code == 400 and response.json()["error"]
    assert client.get("/api/games").json() == []


def test_crisis_choice_goes_on_to_the_next_step(client, store):
    game_id = new_game(client)
    response = client.post(f"/api/games/{game_id}/actions", json=historical(store.load(game_id)))
    body = response.json()
    assert body["view"]["crisis"]["step"] == "ultimatum"
    assert any(e["kind"] == "crisis_move" for e in body["events"])


def test_illegal_action_is_400_with_reason_and_not_saved(client, store):
    game_id = new_game(client)
    before = store.load(game_id)
    for action in ({"type": "stop"}, {"type": "nonsense"},
                   {"type": "crisis_choice", "option_id": "no_such"}):
        response = client.post(f"/api/games/{game_id}/actions", json=action)
        assert response.status_code == 400, action
        assert response.json()["error"]
    assert store.load(game_id) == before

    to_war(client, store, game_id)
    before = store.load(game_id)
    response = client.post(f"/api/games/{game_id}/actions",
                           json={"type": "entrench", "unit_id": "france_1"})
    assert response.status_code == 400
    assert response.json() == {"error": "You have no such army."}
    assert store.load(game_id) == before


@pytest.mark.parametrize("body", [
    b"", b"{broken", b"[]", b"5", b"null", b"[" * 100_000, b"\xff\xfe",
    b"{}", b'{"player": 5, "turn": "soon"}', b'{"player": "france", "seed": "x", "turn": null}'])
def test_a_request_that_makes_no_sense_is_400_with_a_reason(client, body):
    game_id = new_game(client)
    for path in ("", f"/{game_id}/actions", f"/{game_id}/end-turn"):
        response = client.post(f"/api/games{path}", content=body)
        assert response.status_code == 400, path
        assert response.json().keys() == {"error"} and response.json()["error"]


def test_the_reason_names_the_field_that_is_wrong(client):
    response = client.post("/api/games", json={"player": "france", "seed": "x"})
    assert "seed" in response.json()["error"]


def test_a_wrong_address_or_method_is_answered_in_the_same_form(client):
    for response, status in ((client.get("/api/nothing"), 404),
                             (client.delete("/api/games"), 405)):
        assert response.status_code == status
        assert response.json().keys() == {"error"} and response.json()["error"]


def test_end_turn_in_the_crisis_is_refused(client):
    game_id = new_game(client)
    response = client.post(f"/api/games/{game_id}/end-turn", json={"turn": 0})
    assert response.status_code == 400 and "Crisis" in response.json()["error"]


def test_double_end_turn_is_409(client, store):
    game_id = new_game(client)
    to_war(client, store, game_id)
    first = client.post(f"/api/games/{game_id}/end-turn", json={"turn": 1})
    assert first.status_code == 200 and first.json()["view"]["turn"] == 2
    again = client.post(f"/api/games/{game_id}/end-turn", json={"turn": 1})
    assert again.status_code == 409 and again.json()["error"]
    assert store.load(game_id).turn == 2


def test_overlapping_end_turns_play_only_one_month(client, store):
    game_id = new_game(client)
    to_war(client, store, game_id)
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(
            lambda _: client.post(f"/api/games/{game_id}/end-turn", json={"turn": 1}).status_code,
            range(2)))
    assert codes == [200, 409]
    assert store.load(game_id).turn == 2


def test_unknown_game_is_404(client):
    for response in (client.get("/api/games/nothing"),
                     client.get("/api/games/nothing/reachable/germany_1"),
                     client.post("/api/games/nothing/actions", json={"type": "stop"}),
                     client.post("/api/games/nothing/end-turn", json={"turn": 1})):
        assert response.status_code == 404 and response.json()["error"]


def test_reachable_is_only_for_the_players_own_armies(client, store):
    game_id = new_game(client)
    view = to_war(client, store, game_id)
    own = next(u for u in view["units"].values() if u["owner"] == "germany")
    hexes = client.get(f"/api/games/{game_id}/reachable/{own['id']}").json()
    assert hexes and all(len(h) == 2 for h in hexes)
    for unit_id in ("france_1", "no_such"):
        response = client.get(f"/api/games/{game_id}/reachable/{unit_id}")
        assert response.status_code == 404
        assert response.json() == {"error": "You have no such army."}


def test_view_holds_what_the_panels_need(client, store):
    game_id = new_game(client)
    view = to_war(client, store, game_id)
    berlin = view["cities"]["berlin"]
    assert {"queue", "progress", "effort", "options"} <= berlin.keys()
    army = next(o for o in berlin["options"] if o["item"] == "army")
    assert army["name"] and army["months"] >= 1
    assert "options" not in view["cities"]["paris"]
    techs = {t["id"]: t for t in view["research"]["techs"]}
    assert techs["heavy_artillery"]["status"] == "available"
    assert {"name", "cost", "progress", "earliest"} <= techs["heavy_artillery"].keys()
    rationing = view["policy_options"]["rationing"]
    assert rationing["current"] == "none"
    assert {o["value"] for o in rationing["options"]} == {"none", "moderate", "strict"}
    france = view["countries"]["france"]
    assert (france["relation"], view["countries"]["austria"]["relation"]) == ("war", "ally")
    assert view["can_stop"] is False


def test_trust_is_a_word_in_both_directions(client, store):
    game_id = new_game(client)
    state = store.load(game_id)
    state.countries["france"].trust["germany"] = 24
    state.countries["germany"].trust |= {"france": 25, "austria": 100}
    store.save(game_id, state)
    view = client.get(f"/api/games/{game_id}").json()
    assert view["countries"]["france"]["trust"] == "hostile"
    assert (view["you"]["trust"]["france"], view["you"]["trust"]["austria"]) == (
        "wary", "trusting")
    assert view["you"]["trust"].keys() == view["countries"].keys() - {"germany"}
    assert all(isinstance(word, str) for word in view["you"]["trust"].values())


def test_crisis_options_say_which_way_trust_goes_but_not_how_far(client, store):
    game_id = new_game(client)
    options = client.get(f"/api/games/{game_id}").json()["crisis"]["options"]
    real = {o["id"]: o["trust"]
            for o in crisis.crisis_view(store.load(game_id), "germany")["options"]}
    changes = [(real[o["id"]][c], way) for o in options for c, way in o["trust"].items()]
    assert {way for _, way in changes} == {"rises", "falls"}
    assert all((change > 0) == (way == "rises") for change, way in changes)


def test_the_view_offers_to_stop_exactly_when_stopping_is_allowed(client, store):
    game_id = new_game(client)
    to_war(client, store, game_id)
    state = store.load(game_id)
    for enemy in list(state.countries["germany"].at_war_with):
        state.stop_fighting("germany", enemy)
    store.save(game_id, state)
    assert client.get(f"/api/games/{game_id}").json()["can_stop"] is True
    response = client.post(f"/api/games/{game_id}/actions", json={"type": "stop"})
    assert response.status_code == 200
    assert response.json()["view"]["can_stop"] is False


def test_a_changed_policy_says_it_is_cooling_down(client, store):
    game_id = new_game(client)
    to_war(client, store, game_id)
    view = client.post(f"/api/games/{game_id}/actions", json={
        "type": "set_policy", "name": "rationing", "value": "moderate"}).json()["view"]
    strict = view["policy_options"]["rationing"]["options"][2]
    assert strict["allowed"] is False and "Months to wait" in strict["reason"]


def test_verdict_absent_until_ended_and_rank_value_never_sent(client, store):
    game_id = new_game(client)
    to_war(client, store, game_id)
    for response in (client.get(f"/api/games/{game_id}"),
                     client.post(f"/api/games/{game_id}/end-turn", json={"turn": 1})):
        assert "verdict" not in response.text and "rank_value" not in response.text
        assert "aggressor\":" not in response.text

    state = store.load(game_id)
    state.phase, state.ending = "ended", "armistice_1918"
    store.save(game_id, state)
    response = client.get(f"/api/games/{game_id}")
    verdict = response.json()["verdict"]
    assert [m["key"] for m in verdict["measures"]] == ["dead", "hunger", "territory", "government"]
    assert verdict["summary"] and "rank_value" not in response.text


def test_view_never_contains_unseen_enemy_units(client, store):
    game_id = new_game(client)
    view = to_war(client, store, game_id)
    for _ in range(3):
        state = store.load(game_id)
        seen = visible_hexes(state, "germany")
        assert set(view["units"]) == {u.id for u in state.units.values() if u.hex in seen}
        assert set(view["units"]) < set(state.units)
        assert all({"*", "germany"} & set(e["visible_to"]) for e in view["events"])
        assert all(e["turn"] >= view["turn"] - 1 for e in view["events"])
        body = client.post(f"/api/games/{game_id}/end-turn", json={"turn": view["turn"]}).json()
        assert all({"*", "germany"} & set(e["visible_to"]) for e in body["events"])
        view = body["view"]


def test_secret_alliance_does_not_reach_the_client(client, store):
    game_id = new_game(client, "france")
    view = to_war(client, store, game_id)
    assert view["countries"]["ottoman"]["allies"] == []


def test_static_files_are_served_at_the_root(client):
    assert "not built yet" in client.get("/").text


class Uninterrupted:
    """The game played in memory, by the engine alone, never saved or reloaded."""

    def __init__(self, player, seed):
        self.state = turn.new_game(player, seed)

    def view(self):
        return json.loads(json.dumps(game_view(self.state)))

    def act(self, action):
        apply_action(self.state, self.state.player, parse_action(action))
        if self.state.phase == "crisis":
            turn.continue_crisis(self.state, crisis_choice)

    def end_turn(self):
        turn.end_turn(self.state, take_bot_turn)


class Resumed:
    """The game over HTTP, with a new store and app from the file for every request."""

    def __init__(self, path, player, seed):
        self.path = path
        self.game_id = new_game(self.client(), player, seed)

    def client(self):
        return TestClient(create_app(Store(self.path)))

    def request(self, method, suffix="", **kwargs):
        response = self.client().request(method, f"/api/games/{self.game_id}{suffix}", **kwargs)
        assert response.status_code == 200, response.text
        return response.json()

    def view(self):
        return self.request("GET")

    def act(self, action):
        self.request("POST", "/actions", json=action)

    def end_turn(self):
        self.request("POST", "/end-turn", json={"turn": self.view()["turn"]})


def some_orders(game: Resumed, view: dict) -> list[dict]:
    """Research, a queue, a move and an entrenchment, chosen from what the player sees."""
    own = sorted(uid for uid, u in view["units"].items() if u["owner"] == view["country"])
    orders = [{"type": "set_queue", "city_id": "berlin", "items": ["army", "factory"]}]
    if view["research"]["current"] is None:
        tech = next(t for t in view["research"]["techs"] if t["status"] == "available")
        orders.append({"type": "set_research", "tech_id": tech["id"]})
    for unit_id in own:
        hexes = game.request("GET", f"/reachable/{unit_id}")
        if hexes:
            orders.append({"type": "move", "unit_id": unit_id, "to": hexes[0]})
            break
    return orders


def test_resume_mid_crisis_and_mid_turn_matches_uninterrupted_play(tmp_path):
    a = Uninterrupted("germany", 11)
    b = Resumed(str(tmp_path / "resume.db"), "germany", 11)
    while a.state.phase == "crisis":
        assert b.view() == a.view()
        choice = historical(a.state)
        a.act(choice)
        b.act(choice)
    moved = 0
    for _ in range(3):
        assert b.view() == a.view()
        for order in some_orders(b, b.view()):
            a.act(order)
            b.act(order)
            moved += order["type"] == "move"
            assert b.view() == a.view()
        a.end_turn()
        b.end_turn()
    assert b.view() == a.view()
    assert moved and a.state.turn == 4
    assert Store(b.path).load(b.game_id).to_dict() == a.state.to_dict()

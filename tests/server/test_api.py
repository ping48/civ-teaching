import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
import uvicorn

from obc.bots.bot import crisis_choice, take_bot_turn
from obc.__main__ import main
from obc.engine import crisis, economy, homefront, letters, movement, naval, realwar, turn
from obc.engine.actions import apply_action, parse_action
from obc.engine.fog import visible_hexes
from obc.engine.hexgrid import neighbors
from obc.engine.letters import people
from obc.engine.state import Event
from obc.server.app import create_app
from obc.server.store import Store
from obc.server.view import consequences, game_view
from tests.helpers import POWERS, browser_at


@pytest.fixture
def store(tmp_path):
    return Store(str(tmp_path / "saves.db"))


@pytest.fixture
def client(store):
    return browser_at(create_app(store))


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
    assert {c["id"] for c in countries} == set(POWERS)
    assert all(c["name"] and c["briefing"].count(". ") >= 1 for c in countries)


def test_create_then_view_is_crisis_for_chosen_country(client):
    game_id = new_game(client, "france")
    view = client.get(f"/api/games/{game_id}").json()
    assert (view["phase"], view["country"], view["turn"]) == ("crisis", "france", 0)
    assert view["crisis"]["options"] and view["crisis"]["chosen"] is None
    assert view["letters"] == view["letters_received"] == view["people"] == []
    assert view["realwar"]["label"] == "28 June to 4 July 1914"  # what came before the first step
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
        shown = sorted((u["owner"], u["hex"]) for u in view["units"].values())
        assert shown == sorted((u.owner, list(u.hex)) for u in state.units.values()
                               if u.hex in seen)
        assert len(shown) < len(state.units)
        told = {e.text for e in state.events if {"*", "germany"} & set(e.visible_to)}
        assert {e["text"] for e in view["events"]} <= told
        assert all(e["turn"] >= view["turn"] - 1 for e in view["events"])
        body = client.post(f"/api/games/{game_id}/end-turn", json={"turn": view["turn"]}).json()
        assert body["events"] == body["view"]["events"]
        view = body["view"]


def test_an_event_does_not_say_who_else_was_told(client, store):
    game_id = new_game(client)
    state = store.load(game_id)
    state.events.append(Event("warning", 0, ["germany", "france"], "Britain warns you.", {}))
    store.save(game_id, state)
    response = client.get(f"/api/games/{game_id}")
    [event] = response.json()["events"]
    assert event["text"] == "Britain warns you."
    assert "visible_to" not in response.text


def test_the_id_of_a_foreign_army_gives_nothing_away_and_stays_the_same(client, store):
    game_id = new_game(client)
    to_war(client, store, game_id)
    state = store.load(game_id)
    seen = visible_hexes(state, "germany")
    place = next(h for h, t in state.tiles.items() if h in seen and t.terrain == "p"
                 and t.owner == "france" and not any(u.hex == h for u in state.units.values()))
    raised = economy.raise_unit(state, "france", "army", place)
    store.save(game_id, state)

    units = client.get(f"/api/games/{game_id}").json()["units"]
    assert units == client.get(f"/api/games/{game_id}").json()["units"]
    assert raised.id not in units
    by_hex = {tuple(u["hex"]): (key, u["id"]) for key, u in units.items()}
    for unit in state.units.values():
        if unit.hex not in seen:
            continue
        key, uid = by_hex[unit.hex]
        assert key == uid
        assert (uid == unit.id) == (unit.owner == "germany")
        if unit.owner != "germany":
            assert re.fullmatch("[0-9a-f]{12}", uid)
    # Nor does the order in which they come tell the old from the new.
    foreign = [uid for uid, u in units.items() if u["owner"] != "germany"]
    assert foreign == sorted(foreign)


def test_a_foreign_army_takes_no_orders_by_either_id_but_can_be_attacked(client, store):
    game_id = new_game(client)
    to_war(client, store, game_id)
    state = store.load(game_id)
    ours = next(u for u in state.units.values() if u.owner == "germany" and u.kind == "army")
    enemy = next(u for u in state.units.values() if u.owner == "france")
    enemy.hex = next(h for h in neighbors(ours.hex) if h in state.tiles
                     and state.tiles[h].terrain != "."
                     and not any(u.hex == h for u in state.units.values()))
    store.save(game_id, state)
    units = client.get(f"/api/games/{game_id}").json()["units"]
    shown = next(uid for uid, u in units.items() if tuple(u["hex"]) == enemy.hex)
    for uid in (shown, enemy.id):
        assert client.get(f"/api/games/{game_id}/reachable/{uid}").status_code == 404
        response = client.post(f"/api/games/{game_id}/actions",
                               json={"type": "entrench", "unit_id": uid})
        assert (response.status_code, response.json()["error"]) == (
            400, "You have no such army.")
    response = client.post(f"/api/games/{game_id}/actions", json={
        "type": "attack", "unit_id": ours.id, "target": list(enemy.hex), "commitment": "probe"})
    assert response.status_code == 200
    assert "battle" in {e["kind"] for e in response.json()["events"]}


@pytest.mark.parametrize("player", [p for p in POWERS if p not in ("germany", "ottoman")])
def test_secret_alliance_does_not_reach_the_client(client, store, player):
    game_id = new_game(client, player)
    bodies = [client.get(f"/api/games/{game_id}").text]
    while (state := store.load(game_id)).phase == "crisis":
        bodies.append(client.post(f"/api/games/{game_id}/actions", json=historical(state)).text)
        bodies.append(client.get(f"/api/games/{game_id}").text)
    assert state.secret_alliances == ["germany|ottoman"]  # it was signed
    for body in bodies:
        assert "secret_alliance" not in body and "secret alliance" not in body.lower()
        told = json.loads(body)
        view = told.get("view", told)
        assert "ottoman" not in view["countries"]["germany"]["allies"]
        assert view["countries"]["ottoman"]["allies"] == []
        for event in [*view["events"], *told.get("events", [])]:
            assert not ("Ottoman" in event["text"] and "allian" in event["text"].lower())
            if event["kind"] == "crisis_move":
                assert event["data"].keys() == {"country", "step"}


def test_an_event_of_an_unlisted_kind_sends_no_data(client, store):
    game_id = new_game(client)
    state = store.load(game_id)
    state.events.append(Event("something_new", 0, ["*"], "News.", {"secret": 1}))
    store.save(game_id, state)
    [event] = client.get(f"/api/games/{game_id}").json()["events"]
    assert event["data"] == {}


@pytest.mark.parametrize("player", ["germany", "britain"])
def test_the_submarine_report_holds_no_british_number(client, store, player):
    game_id = new_game(client, player)
    state = store.load(game_id)
    state.phase, state.turn = "war", 1
    state.countries["germany"].policies["submarines"] = "restricted"
    state.countries["germany"].at_war_with.add("britain")
    state.countries["britain"].at_war_with.add("germany")
    state.events += naval.month_end_naval(state)
    store.save(game_id, state)
    events = client.get(f"/api/games/{game_id}").json()["events"]
    [report] = [e for e in events if e["kind"] == "submarines"]
    assert report["data"] == {}


def test_the_feed_holds_last_month_with_the_players_own_deeds_and_this_one_so_far(client, store):
    def told(view):
        return [event["text"] for event in view["events"]]

    def do(**action):
        response = client.post(f"/api/games/{game_id}/actions", json=action)
        assert response.status_code == 200, response.text
        return [event["text"] for event in response.json()["events"]]

    game_id = new_game(client, "france")
    began = told(to_war(client, store, game_id))
    state = store.load(game_id)
    ours = next(u for u in state.units.values() if u.owner == "france")
    enemy = next(u for u in state.units.values() if u.owner == "germany")
    enemy.hex = next(h for h in neighbors(ours.hex) if h in state.tiles
                     and state.tiles[h].terrain != "." and not movement.unit_at(state, h))
    store.save(game_id, state)
    mine = [*do(type="attack", unit_id=ours.id, target=list(enemy.hex), commitment="probe"),
            *do(type="propose", to="bulgaria", kind="alliance", terms={}),
            *do(type="declare_war", target="greece")]
    assert "France attacked near" in mine[0] and "Bulgaria has turned down" in mine[1]
    assert "France has declared war on Greece." in mine
    assert told(client.get(f"/api/games/{game_id}").json()) == began + mine  # as they happen

    body = client.post(f"/api/games/{game_id}/end-turn", json={"turn": 1}).json()
    after = told(body["view"])
    assert after[:len(mine)] == mine  # and beside what the others did
    assert not set(after) & set(began)
    assert after[len(mine):] == [event["text"] for event in body["events"]
                                 if event["text"] in after[len(mine):]]
    assert told(client.get(f"/api/games/{game_id}").json()) == after
    view = client.post(f"/api/games/{game_id}/end-turn", json={"turn": 2}).json()["view"]
    assert not set(mine) & set(told(view))  # old news


def positions_of_the_historical_options(client, store) -> list[int]:
    """Where the real choice stands in every crisis step of every power and in
    every decision, checking that each order holds on a second fetch."""
    positions = []
    for player in POWERS:
        game_id = new_game(client, player)
        while (state := store.load(game_id)).phase == "crisis":
            options = client.get(f"/api/games/{game_id}").json()["crisis"]["options"]
            assert client.get(f"/api/games/{game_id}").json()["crisis"]["options"] == options
            positions.append([o["id"] for o in options].index(
                crisis.historical_choice(state, player)))
            client.post(f"/api/games/{game_id}/actions", json=historical(state))
        mine = [d for d in homefront.decisions().values() if d["country"] == player]
        state.phase = "war"
        state.pending_decisions = [{"id": d["id"], "country": player} for d in mine]
        store.save(game_id, state)
        shown = client.get(f"/api/games/{game_id}").json()["decisions"]
        assert client.get(f"/api/games/{game_id}").json()["decisions"] == shown
        for decision, entry in zip(shown, mine, strict=True):
            real = next(o["id"] for o in entry["options"] if o.get("historical"))
            positions.append([o["id"] for o in decision["options"]].index(real))
    return positions


def test_the_real_choice_is_not_always_in_one_place(client, store, tmp_path):
    positions = positions_of_the_historical_options(client, store)
    assert {0, 1, 2} <= set(positions)
    assert positions.count(0) < len(positions) / 2
    again = browser_at(create_app(Store(store.path)))  # reloaded, with the same seed
    assert positions_of_the_historical_options(again, store) == positions


def test_the_order_of_options_differs_between_games(client):
    orders = {tuple(o["id"] for o in client.get(
        f"/api/games/{new_game(client, seed=seed)}").json()["crisis"]["options"])
        for seed in range(12)}
    assert len(orders) > 1


def test_an_army_that_cannot_be_manned_is_marked_blocked(client, store):
    game_id = new_game(client)
    to_war(client, store, game_id)
    state = store.load(game_id)
    state.countries["germany"].manpower = 0
    store.save(game_id, state)
    options = client.get(f"/api/games/{game_id}").json()["cities"]["berlin"]["options"]
    army = next(o for o in options if o["item"] == "army")
    assert (army["months"], army["blocked"]) == (None, "manpower")
    factory = next(o for o in options if o["item"] == "factory")
    assert factory["months"] >= 1 and "blocked" not in factory


def test_reachable_does_not_show_where_unseen_armies_are(client, store):
    game_id = new_game(client)
    to_war(client, store, game_id)
    state = store.load(game_id)
    seen = visible_hexes(state, "germany")
    armies = [u.id for u in state.units.values() if u.owner == "germany"]
    ask = lambda uid: client.get(f"/api/games/{game_id}/reachable/{uid}").json()
    for army in armies:
        state.units[army].moves_left = 3
    store.save(game_id, state)
    before = {army: ask(army) for army in armies}
    for uid in [u.id for u in state.units.values() if u.hex not in seen]:
        del state.units[uid]
    store.save(game_id, state)
    assert {army: ask(army) for army in armies} == before


def test_a_lock_is_made_only_for_a_game_that_exists(store):
    app = create_app(store)
    client = browser_at(app)
    for n in range(3):
        client.get(f"/api/games/nothing{n}")
        client.post(f"/api/games/nothing{n}/actions", json={"type": "stop"})
    assert app.state.locks == {}
    game_id = new_game(client)
    client.get(f"/api/games/{game_id}")
    assert list(app.state.locks) == [game_id]


@pytest.mark.parametrize("argv, port", [([], 8000), (["--port", "8123"], 8123)])
def test_the_port_can_be_chosen_but_not_the_host(monkeypatch, tmp_path, argv, port):
    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: calls.append(kwargs))
    main(argv)
    assert calls == [{"host": "127.0.0.1", "port": port}]


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_there_are_no_api_pages(client, path):
    """They would load scripts from the internet."""
    assert client.get(path).status_code == 404


@pytest.mark.parametrize("host, status", [
    ("127.0.0.1:8000", 200), ("localhost:8123", 200), ("localhost", 200),
    ("evil.example", 400), ("evil.example:8000", 400), ("localhost.evil.example", 400)])
def test_only_requests_to_this_computer_by_name_are_answered(client, host, status):
    """A web page elsewhere can point a name of its own at 127.0.0.1."""
    for path in ("/", "/api/countries"):
        assert client.get(path, headers={"Host": host}).status_code == status


@pytest.mark.parametrize("damaged", [
    lambda saved: saved[:len(saved) // 2], lambda saved: "{}", lambda saved: "[]",
    lambda saved: "null", lambda saved: saved.replace('"will"', '"wil"')])
def test_a_damaged_save_says_so_and_leaves_the_others_alone(client, store, damaged):
    sound, broken = new_game(client, "france"), new_game(client, "italy")
    with closing(sqlite3.connect(store.path)) as db, db:
        [saved] = db.execute("SELECT state FROM games WHERE id = ?", (broken,)).fetchone()
        db.execute("UPDATE games SET state = ? WHERE id = ?", (damaged(saved), broken))
    answers = [client.get(f"/api/games/{broken}"),
               client.post(f"/api/games/{broken}/actions", json={"type": "stop"}),
               client.post(f"/api/games/{broken}/end-turn", json={"turn": 0})]
    for answer in answers:
        assert (answer.status_code, answer.json()) == (
            500, {"error": "This saved game is damaged and cannot be opened."})
    assert {game["id"] for game in client.get("/api/games").json()} == {sound, broken}
    assert client.get(f"/api/games/{sound}").status_code == 200


def test_britain_is_briefed_as_a_guarantor_of_belgium(client):
    briefings = {c["id"]: c["briefing"] for c in client.get("/api/countries").json()}
    assert "1839" in briefings["britain"] and "no alliance" in briefings["britain"]
    assert "1908" in briefings["austria"]


def test_static_files_are_served_at_the_root(client):
    assert "js/main.js" in client.get("/").text
    for module in ("api", "hex", "map", "main", "panels", "panels/city", "crisis", "ending"):
        assert client.get(f"/js/{module}.js").status_code == 200


def test_the_browser_checks_the_clients_files_every_time(client):
    for path in ("/", "/style.css", "/js/main.js"):
        response = client.get(path)
        assert response.headers["cache-control"] == "no-cache"
        again = client.get(path, headers={"If-None-Match": response.headers["etag"]})
        assert again.status_code == 304 and again.headers["cache-control"] == "no-cache"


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
        return browser_at(create_app(Store(self.path)))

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


def test_every_decision_says_what_its_options_do_in_words_only(client, store):
    seen = {}
    for player in POWERS:
        game_id = new_game(client, player)
        state = store.load(game_id)
        state.phase = "war"
        state.pending_decisions = [{"id": d["id"], "country": player}
                                   for d in homefront.decisions().values()
                                   if d["country"] == player]
        store.save(game_id, state)
        for decision in client.get(f"/api/games/{game_id}").json()["decisions"]:
            for option in decision["options"]:
                assert option.keys() == {"id", "label", "consequences"}
                assert not any(ch.isdigit() or ch in "_+%"
                               for words in option["consequences"]
                               for ch in words)
                seen[decision["id"], option["id"]] = option["consequences"]
    assert seen["germany_bread_cards", "ration"] == [
        "sets rationing to moderate", "food rises", "will at home falls"]
    assert "sets submarine warfare to unrestricted" in seen["germany_liner", "no_limits"]
    for words in seen.values():
        assert not any("regulars" in word for word in words)
    # France starts with general conscription, and Germany without rationing.
    assert "keeps rationing at none" in seen["germany_bread_cards", "price_limits"]
    assert "calms the United States" in seen["germany_liner", "spare_liners"]
    assert "angers the United States" in seen["germany_liner", "no_limits"]


def test_consequences_name_each_kind_of_effect():
    policies = {"rationing": "none"}
    effects = {"munitions": -3, "army_morale": 2, "stability": -1, "manpower": 50, "food": 0,
               "trust": {"austria": -12, "britain": 3}, "set_policy": {"rationing": "strict"}}
    assert consequences(effects, policies) == [
        "munitions fall", "army morale rises", "government stability falls", "manpower rises",
        "Austria-Hungary trusts you less", "Britain trusts you more", "sets rationing to strict"]


def test_the_view_says_what_shells_each_attack_uses(client):
    view = client.get(f"/api/games/{new_game(client)}").json()
    assert view["attack_shells"].keys() == {"probe", "assault", "all_out"}
    assert view["attack_shells"]["probe"] < view["attack_shells"]["all_out"]


def test_the_industry_of_foreign_cities_is_public_but_their_factories_are_not(client, store):
    game_id = new_game(client, "france")
    state = store.load(game_id)
    state.cities["essen"].buildings.append("factory")
    store.save(game_id, state)
    essen = client.get(f"/api/games/{game_id}").json()["cities"]["essen"]
    assert essen["industry"] == state.cities["essen"].industry
    assert "buildings" not in essen


def test_fast_forward_does_not_exist_without_the_debug_setting(client, store, monkeypatch):
    game_id = new_game(client)
    to_war(client, store, game_id)
    before = store.load(game_id)
    for setting in (None, "0", ""):
        if setting is None:
            monkeypatch.delenv("OBC_DEBUG", raising=False)
        else:
            monkeypatch.setenv("OBC_DEBUG", setting)
        for months in (0, 3):
            response = client.post(f"/api/games/{game_id}/end-turn?fast={months}",
                                   json={"turn": 1})
            assert response.status_code == 404 and response.json()["error"]
    assert store.load(game_id) == before


def test_fast_forward_is_the_same_as_ending_the_months_one_by_one(client, store, monkeypatch):
    monkeypatch.setenv("OBC_DEBUG", "1")
    fast, slow = new_game(client), new_game(client)
    for game_id in (fast, slow):
        to_war(client, store, game_id)
    body = client.post(f"/api/games/{fast}/end-turn?fast=3", json={"turn": 1}).json()
    for month in (1, 2, 3):
        client.post(f"/api/games/{slow}/end-turn", json={"turn": month})
    assert body["view"]["turn"] == 4
    assert store.load(fast) == store.load(slow)
    assert client.post(f"/api/games/{fast}/end-turn?fast=3",
                       json={"turn": 1}).status_code == 409
    assert client.post(f"/api/games/{fast}/end-turn?fast=0",
                       json={"turn": 4}).status_code == 400


def test_fast_forward_stops_when_the_game_ends(client, store, monkeypatch):
    monkeypatch.setenv("OBC_DEBUG", "1")
    game_id = new_game(client)
    to_war(client, store, game_id)
    state = store.load(game_id)
    state.date = "1918-10"
    store.save(game_id, state)
    body = client.post(f"/api/games/{game_id}/end-turn?fast=9", json={"turn": 1}).json()
    assert body["view"]["phase"] == "ended" and body["view"]["date"] == "1918-11"
    assert body["view"]["verdict"]["summary"]


def test_the_view_leaves_out_the_newspapers_on_a_war_of_ones_own(client, store):
    game_id = new_game(client)
    state = store.load(game_id)
    for pair in (["germany", "france"], ["russia", "austria"]):
        state.events.append(Event("war_news", 0, ["*"], "News.", {"countries": pair}))
    store.save(game_id, state)
    events = client.get(f"/api/games/{game_id}").json()["events"]
    assert [e["data"] for e in events] == [{"countries": ["russia", "austria"]}]


def test_a_player_reads_of_the_wars_of_others_and_no_number_in_them(client, store):
    game_id = new_game(client, "italy")
    view = to_war(client, store, game_id)
    assert len({e["data"]["step"] for e in view["events"] if e["kind"] == "crisis_move"}) == 1
    news = []
    for month in (1, 2):
        body = client.post(f"/api/games/{game_id}/end-turn", json={"turn": month}).json()
        assert not any(e["kind"] == "battle" for e in body["events"])
        news += [e for e in body["events"] if e["kind"] == "war_news"]
    assert news and all(e["data"].keys() == {"countries"} for e in news)
    assert not any(ch.isdigit() for e in news for ch in e["text"])


def test_a_city_won_back_for_an_ally_does_not_tell_whose_army_did_it(client, store):
    game_id = new_game(client, "italy")
    to_war(client, store, game_id)
    state = store.load(game_id)
    lille = state.cities["lille"]
    lille.controller = state.tiles[lille.hex].controller = "germany"
    army = next(u for u in state.units.values() if u.owner == "britain")
    for unit in [u for u in state.units.values() if u is not army]:
        del state.units[unit.id]
    army.hex = next(h for h in neighbors(lille.hex) if state.tiles[h].terrain != ".")
    state.tiles[army.hex].controller = "france"
    events = apply_action(state, "britain", parse_action(
        {"type": "move", "unit_id": army.id, "to": list(lille.hex)}))
    assert len(events) == 2
    store.save(game_id, state)
    [heard] = [e for e in client.get(f"/api/games/{game_id}").json()["events"]
               if e["kind"] == "city_taken"]
    assert heard["text"] == "Lille is back in the hands of France."
    assert heard["data"] == {"city": "lille", "from": "germany", "holder": "france"}


def test_rail_destinations_and_a_journey(client, store):
    game_id = new_game(client, "russia")
    to_war(client, store, game_id)
    state = store.load(game_id)
    petrograd = state.cities["petrograd"]
    unit = next(u for u in state.units.values() if u.owner == "russia")
    others = [u for u in state.units.values() if u.hex == petrograd.hex and u is not unit]
    for other in others:
        del state.units[other.id]
    unit.hex = petrograd.hex
    store.save(game_id, state)
    places = client.get(f"/api/games/{game_id}/rail/{unit.id}").json()
    assert places and all(state.tiles[tuple(p)].city for p in places)
    assert client.get(f"/api/games/{game_id}/rail/france_1").status_code == 404
    body = client.post(f"/api/games/{game_id}/actions",
                       json={"type": "rail", "unit_id": unit.id, "to": places[0]}).json()
    assert body["view"]["units"][unit.id]["hex"] == places[0]
    assert client.get(f"/api/games/{game_id}/rail/{unit.id}").json() == []


def test_the_view_says_which_armies_can_dig_in(client, store):
    game_id = new_game(client)
    to_war(client, store, game_id)
    state = store.load(game_id)
    fresh, done, moved = [u for u in state.units.values() if u.owner == "germany"][:3]
    done.entrench, moved.has_moved = 3, True
    store.save(game_id, state)
    units = client.get(f"/api/games/{game_id}").json()["units"]
    assert [units[u.id]["can_entrench"] for u in (fresh, done, moved)] == [True, False, False]
    assert not any("can_entrench" in u for u in units.values() if u["owner"] != "germany")


def test_research_says_how_long_and_what_is_far_off(client, store):
    game_id = new_game(client)
    techs = {t["id"]: t for t in to_war(client, store, game_id)["research"]["techs"]}
    assert techs["heavy_artillery"]["months"] >= 1 and not techs["heavy_artillery"]["far_off"]
    assert techs["defence_in_depth"]["far_off"]
    assert all((t["months"] is None) == (t["status"] != "available") for t in techs.values())


def test_every_figure_says_what_it_is_counted_in(client):
    view = client.get(f"/api/games/{new_game(client)}").json()
    assert view["measured_in"]["manpower"] == "thousand men"
    assert {"manpower", "industry", "munitions", "food", "army_morale", "will",
            "stability", "strength", "work"} == view["measured_in"].keys()


def test_a_refused_offer_tells_the_player_why(client, store):
    game_id = new_game(client, "italy")
    to_war(client, store, game_id)
    body = client.post(f"/api/games/{game_id}/actions", json={
        "type": "propose", "to": "romania", "kind": "alliance", "terms": {}}).json()
    [event] = body["events"]
    assert event["kind"] == "proposal_declined" and ": it " in event["text"]
    response = client.post(f"/api/games/{game_id}/actions", json={
        "type": "propose", "to": "france", "kind": "territory_promise",
        "terms": {"cede": ["trieste"]}})
    assert response.status_code == 400
    assert response.json()["error"] == "You cannot promise Trieste: it is held by Austria-Hungary."


@pytest.mark.parametrize("player, months", [
    ("italy", ["1914-10", "1914-12", "1915-03", "1915-04"]),
    ("ottoman", ["1914-08", "1914-09", "1914-10"])])
def test_a_neutral_player_has_decisions_to_take(player, months):
    state = turn.new_game(player, 1)
    while state.phase == "crisis":
        apply_action(state, player, parse_action(historical(state)))
        turn.continue_crisis(state, crisis_choice)
    due = []
    while state.date <= months[-1]:
        for event in game_view(state)["events"]:
            if event["kind"] == "decision_due":
                due.append(state.date)
        turn.end_turn(state, take_bot_turn)
    assert due == months


def test_a_sentence_names_the_empire_with_its_article():
    assert consequences({"trust": {"ottoman": 3, "usa": -2}}, {}) == [
        "the Ottoman Empire trusts you more", "the United States trusts you less"]


def test_letters_come_with_the_month_and_stay_to_be_read(client, store):
    game_id = new_game(client, "germany")
    view = to_war(client, store, game_id)
    assert view["letters"] == view["letters_received"] == []
    assert [(p["name"], p["alive"]) for p in view["people"]] == [
        ("Paul Hentschel", True), ("Martha Hentschel", True)]
    soldier = view["people"][0]
    assert view["units"][soldier["unit"]]["owner"] == "germany"

    received = []
    for _ in range(3):
        body = client.post(f"/api/games/{game_id}/end-turn", json={"turn": view["turn"]}).json()
        view = body["view"]
        received += view["letters"]
        told = [e["data"] for e in body["events"] if e["kind"] in ("letter", "death_notice")]
        assert sorted((d["person"], d["letter"]) for d in told) == sorted(
            (one["person"], one["letter"]) for one in view["letters"])
    assert received and view["letters_received"] == received
    names = {p["name"] for p in view["people"]}
    for one in received:
        assert one["name"] in names and one["text"]
        assert one["place"] and one["date"] and "{" not in one["text"]


def test_nothing_is_said_of_the_people_of_other_countries(client, store):
    game_id = new_game(client, "france")
    to_war(client, store, game_id)
    text = client.get(f"/api/games/{game_id}").text
    for turn_number in range(4):
        view = client.get(f"/api/games/{game_id}").json()
        answer = client.post(f"/api/games/{game_id}/end-turn", json={"turn": view["turn"]})
        assert answer.status_code == 200
        text += answer.text
    others = [p for p in people().values() if p["country"] != "france"]
    assert len(others) == 12
    for person in others:
        assert person["name"] not in text and person["id"] not in text


def test_a_soldier_is_not_reported_dead_before_the_notice_comes(client, store):
    game_id = new_game(client, "germany")
    to_war(client, store, game_id)
    state = store.load(game_id)
    del state.units[state.people["paul_hentschel"]["unit"]]  # lost in the player's own turn
    store.save(game_id, state)
    view = client.get(f"/api/games/{game_id}").json()
    assert view["people"][0]["alive"] is True and view["letters"] == []
    view = client.post(f"/api/games/{game_id}/end-turn", json={"turn": view["turn"]}).json()["view"]
    assert view["people"][0]["alive"] is False
    assert view["letters"][-1]["kind"] == "notice"


# In the real war


def real_months(client, game_id, *dates) -> list:
    return [client.get(f"/api/games/{game_id}/realwar/{date}") for date in dates]


def test_the_view_tells_of_the_month_just_past_and_at_the_end_of_the_whole_war(client, store):
    game_id = new_game(client, "ottoman")
    view = to_war(client, store, game_id)
    assert view["realwar"]["month"] is None
    assert view["realwar"]["label"].startswith("How the war began")
    view = client.post(f"/api/games/{game_id}/end-turn", json={"turn": 1}).json()["view"]
    account = realwar.realwar_for("1914-08", "ottoman")
    assert view["date"] == "1914-09" and view["realwar"].items() >= account.items()
    state = store.load(game_id)
    state.phase, state.ending = "ended", "player_stopped"
    assert game_view(state)["realwar"]["label"] == "How the real war ended"
    assert game_view(state)["realwar"]["month"] == "1914-08"
    state.ending = "peace_1914"
    ended = game_view(state)["realwar"]
    assert "28 July" in ended["general"]["summary"] and ended["divergences"] == []


def test_the_differences_are_those_at_the_end_of_the_month_just_past(client, store):
    """What the player does now is compared with history only when this month is over too."""
    game_id = new_game(client)
    to_war(client, store, game_id)
    client.post(f"/api/games/{game_id}/end-turn", json={"turn": 1})
    before = client.get(f"/api/games/{game_id}").json()["realwar"]["divergences"]
    assert before == realwar.divergences(store.load(game_id), "germany")
    view = client.post(f"/api/games/{game_id}/actions",
                       json={"type": "declare_war", "target": "italy"}).json()["view"]
    assert view["realwar"]["divergences"] == before
    view = client.post(f"/api/games/{game_id}/end-turn", json={"turn": 2}).json()["view"]
    assert any("Italy is already in the war" in text for text in view["realwar"]["divergences"])
    old = store.load(game_id)
    old.divergences = None  # as in a game saved before they were kept
    assert game_view(old)["realwar"]["divergences"] == view["realwar"]["divergences"]


@pytest.mark.parametrize("decision", homefront.decisions().values(), ids=lambda one: one["id"])
def test_no_real_choice_can_be_read_while_the_decision_is_open(client, store, decision):
    """Whatever the player opens tells of months before the one in which he decides."""
    game_id = new_game(client, decision["country"])
    to_war(client, store, game_id)
    state = store.load(game_id)
    months = realwar.months()
    for date in months[months.index(decision["from"]):months.index(decision["until"]) + 1]:
        state.date, state.turn = date, months.index(date) + 1
        state.pending_decisions = [{"id": decision["id"], "country": state.player}]
        store.save(game_id, state)
        view = client.get(f"/api/games/{game_id}").json()
        assert [one["id"] for one in view["decisions"]] == [decision["id"]]
        assert (view["realwar"]["month"] or "") < date
        answers = real_months(client, game_id, *months[months.index(date) - 1:][:3])
        if date != months[0]:
            assert answers.pop(0).status_code == 200
        assert all(answer.status_code == 404 for answer in answers)


def test_each_step_of_the_crisis_brings_its_own_real_history(client, store):
    game_id = new_game(client)
    labels = []
    while store.load(game_id).phase == "crisis":
        labels.append(client.get(f"/api/games/{game_id}").json()["realwar"]["label"])
        client.post(f"/api/games/{game_id}/actions", json=historical(store.load(game_id)))
    assert len(set(labels)) == 4


def test_a_past_month_can_be_read_and_the_one_being_played_cannot(client, store):
    game_id = new_game(client, "ottoman")
    assert real_months(client, game_id, "1914-08")[0].status_code == 404  # not begun yet
    to_war(client, store, game_id)
    state = store.load(game_id)
    state.date = "1914-10"
    store.save(game_id, state)
    past, last, now, before, nonsense = real_months(
        client, game_id, "1914-08", "1914-09", "1914-10", "1914-07", "..%2Fprologue")
    assert past.json() == realwar.realwar_for("1914-08", "ottoman") | {
        "month": "1914-08", "divergences": []}
    assert last.status_code == 200
    for refused in (now, before, nonsense):
        assert refused.status_code == 404
    assert "is not over yet" in now.json()["error"]


def test_a_letter_of_1917_leads_to_the_real_august_of_1915(client, store):
    """The pointer on a page of Salma's diary, from the store to the text."""
    game_id = new_game(client, "ottoman")
    to_war(client, store, game_id)
    state = store.load(game_id)
    state.date, state.turn = "1917-10", 39
    letters._send(state, letters.people()["salma_nahhas"], [], "salma_nahhas_any6", "letter", "A page.")
    store.save(game_id, state)
    received = client.get(f"/api/games/{game_id}").json()["letters_received"]
    pointer = next(one["see_realwar"] for one in received if one["letter"] == "salma_nahhas_any6")
    [account] = real_months(client, game_id, pointer)
    assert account.status_code == 200 and account.json()["label"] == "August 1915"
    told = account.json()
    assert "Armenian" in told["general"]["summary"] and "Damascus" in told["yours"]["summary"]
    assert any("Armenian" in note for note in told["atrocity_notes"])

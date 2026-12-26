"""The whole game, for each of the seven countries, through the HTTP API alone.

The player's seat is run by the computer power that would otherwise hold it: it draws
up its orders on a copy of the saved game, and the orders are then sent as a browser
would send them. The copy is a bot's, which sees every army; the server holds the player
to what the player can see, so it may turn some of the orders down. It has to say why.
"""

import copy
import re
from collections import Counter
from dataclasses import asdict
from unittest.mock import patch

import pytest

from obc.bots.bot import crisis_choice, respond_to_proposal, take_bot_turn
from obc.engine import realwar
from obc.engine.actions import Action, apply_action, parse_action
from obc.engine.content import load_json
from obc.engine.dates import month_in_words
from obc.engine.state import GameState
from obc.server.app import create_app
from obc.server.store import Store
from tests.helpers import POWERS, assert_valid, browser_at

VIEW_KEYS = {
    "country", "you", "countries", "tiles", "cities", "units", "visible", "phase", "date", "turn",
    "events", "letters", "letters_received", "people", "realwar", "decisions", "proposals",
    "research", "policy_options", "attack_shells", "measured_in", "can_stop"}
FEWEST_LETTERS = 12
# Of a game's orders. With seed 1 it was one order each for France (of 188) and Britain (of
# 186), and none for the others: 2 in some 1,900.
MOST_REFUSED = 0.02
# What those two were. The scripts promise Italy land still to be conquered, as the real
# governments did; a player may promise only what he holds. In the French
# game it is the only offer tried.
PROMISE_OF_CONQUEST = ("propose", "You cannot promise Trieste: it is held by Austria-Hungary.")


@pytest.mark.slow
@pytest.mark.parametrize("country", POWERS)
def test_a_whole_game_through_the_api(country, tmp_path):
    game = Player(Store(str(tmp_path / "saves.db")), country, seed=1)
    for _ in load_json("crisis.json")["steps"]:
        assert game.view["phase"] == "crisis"
        choice = crisis_choice(game.saved(), country)
        assert game.order({"type": "crisis_choice", "option_id": choice})

    letters = []
    for month in realwar.months():  # with this seed every game lasts to November 1918
        assert (game.view["phase"], game.view["date"]) == ("war", month)
        assert_tells_the_real_month(game.view)
        game.play_month()
        letters += game.view["letters"]

    view = game.view
    print(f"\n{country}: {view['date']}, {game.accepted.total()} orders carried out, "
          f"refused: {dict(game.refused)}, {len(letters)} letters")
    assert (view["phase"], view["date"]) == ("ended", "1918-11")
    assert view["events"][-1]["kind"] == "armistice_1918"
    assert view["realwar"]["general"]["summary"] and view["realwar"]["yours"]["summary"]
    assert view["realwar"]["month"] == "1918-11"
    assert [m["key"] for m in view["verdict"]["measures"]] == ["dead", "hunger", "territory",
                                                               "government"]
    assert view["verdict"]["summary"]
    assert letters == view["letters_received"]
    assert len(view["people"]) == 2
    assert len(letters) >= FEWEST_LETTERS or not any(p["alive"] for p in view["people"])
    tried = game.accepted.total() + game.refused.total()
    assert tried > len(realwar.months())  # the seat was played, not only watched
    assert game.refused.total() <= MOST_REFUSED * tried
    # No type of order is refused every time it is tried.
    assert {kind for kind, _ in game.refused.keys() - {PROMISE_OF_CONQUEST}} <= game.accepted.keys()
    assert game.get() == view  # what was sent last is what was saved
    assert_valid(game.saved())


def test_the_orders_that_no_bot_gives(tmp_path):
    """Trains, idle cities, notice to end a ceasefire, and stopping the game."""
    game = Player(Store(str(tmp_path / "saves.db")), "austria", seed=1)
    while game.view["phase"] == "crisis":
        game.order({"type": "crisis_choice", "option_id": crisis_choice(game.saved(), "austria")})

    trains = ((army, to) for army, unit in game.view["units"].items() if unit["owner"] == "austria"
              for to in game.client.get(f"/api/games/{game.id}/rail/{army}").json())
    army, to = next(trains)
    assert game.order({"type": "rail", "unit_id": army, "to": to})
    assert game.view["units"][army]["hex"] == to

    assert game.order({"type": "set_idle_cities", "item": "food"})
    assert all(city["queue"] for city in game.view["cities"].values()
               if city["controller"] == "austria")
    assert not game.order({"type": "set_idle_cities", "item": "food"})  # none is idle now

    assert not game.order({"type": "stop"})  # still at war
    state = game.saved()
    for nation in state.countries.values():
        nation.will = 5  # tired of it all
    game.store.save(game.id, state)
    enemies = game.view["countries"]["austria"]["at_war_with"]
    for enemy in enemies:
        assert game.order({"type": "propose", "to": enemy, "kind": "ceasefire", "terms": {}})
    assert game.get()["countries"]["austria"]["ceasefires"] == enemies
    assert game.order({"type": "end_ceasefire", "target": "russia"})
    assert game.view["events"][-1]["kind"] == "ceasefire_ending"
    assert game.order({"type": "stop"})
    assert (game.view["phase"], game.view["events"][-1]["kind"]) == ("ended", "player_stopped")


class Player:
    """Someone at a browser. Every answer of the server is checked."""

    def __init__(self, store: Store, country: str, seed: int):
        self.store, self.country = store, country
        self.client = browser_at(create_app(store))
        created = self.client.post("/api/games", json={"player": country, "seed": seed})
        assert created.status_code == 200, created.text
        self.id = created.json()["id"]
        self.accepted = Counter()  # by type of action
        self.refused = Counter()  # by type and reason
        self.view = self.get()

    def saved(self) -> GameState:
        return self.store.load(self.id)

    def get(self) -> dict:
        response = self.client.get(f"/api/games/{self.id}")
        assert response.status_code == 200, response.text
        return checked_view(response.json())

    def play_month(self) -> None:
        for offer in [p for p in self.view["proposals"] if p["to"] == self.country]:
            accept = respond_to_proposal(self.saved(), self.country, offer)
            self.order({"type": "respond", "proposal_id": offer["id"], "accept": accept})
        for order in orders_of_the_bot(self.saved(), self.country):
            self.order(order)
        assert self.view["decisions"] == []
        ended = self.client.post(f"/api/games/{self.id}/end-turn", json={"turn": self.view["turn"]})
        assert ended.status_code == 200, ended.text
        self._take(ended.json())

    def order(self, action: dict) -> bool:
        """Whether the order was carried out. A refusal must be one a player can read."""
        response = self.client.post(f"/api/games/{self.id}/actions", json=action)
        body = response.json()
        if response.status_code == 400:
            assert body.keys() == {"error"}, action
            assert re.fullmatch(r"[A-Z].* .*\.", body["error"]), body
            self.refused[action["type"], body["error"]] += 1
            return False
        assert response.status_code == 200, (action, response.text)
        self._take(body)
        self.accepted[action["type"]] += 1
        return True

    def _take(self, body: dict) -> None:
        assert body.keys() == {"events", "view"}
        for event in body["events"]:
            assert event.keys() == {"kind", "turn", "text", "data"} and event["text"]
        self.view = checked_view(body["view"])


def checked_view(view: dict) -> dict:
    only_now = {"crisis": {"crisis"}, "war": set(), "ended": {"verdict"}}[view["phase"]]
    assert view.keys() == VIEW_KEYS | only_now
    return view


def assert_tells_the_real_month(view: dict) -> None:
    """That is, the one just past; and in the first month, how the war began."""
    panel, months = view["realwar"], realwar.months()
    last = months.index(view["date"]) - 1
    assert panel["month"] == (months[last] if last >= 0 else None)
    if last >= 0:
        assert panel["label"] == month_in_words(months[last])
    for part in (panel["general"], panel["yours"]):
        assert part["summary"] and part["why"], view["date"]


def orders_of_the_bot(state: GameState, country: str) -> list[dict]:
    """What the computer would do this month in the player's place, in the API's form.
    The state is left as it is."""
    draft = copy.deepcopy(state)
    draft.countries[country].controller = "bot"
    orders = []

    def noted(on: GameState, by: str, action: Action):
        events = apply_action(on, by, action)
        if by == country:
            orders.append(as_json(action))
        return events

    with patch("obc.bots.bot.apply_action", noted):
        take_bot_turn(draft, country)
    return orders


def as_json(action: Action) -> dict:
    kind = re.sub(r"(?<!^)(?=[A-Z])", "_", type(action).__name__).lower()
    order = {"type": kind, **asdict(action)}
    assert parse_action(order) == action
    return order

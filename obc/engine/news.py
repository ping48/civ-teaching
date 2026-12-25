"""What the newspapers everywhere write at the end of a month: who has fought whom and
what came of it, and who has stopped fighting.

The two sides know their own battles in full. This is for all the others, and so it holds
no numbers and no more of where the armies are than the nearest city. The rest of the
public news, such as a declaration of war, a peace or the fall of a city, is told where it
happens. The weight of the fighting is in rules.json -> news.
"""

from collections import Counter, defaultdict

from obc.engine.combat import nearest_city
from obc.engine.content import load_rules
from obc.engine.state import Event, GameState, pair_key

PLACES = 2  # cities named in one line


def month_end_news(state: GameState) -> list[Event]:
    """The events are returned, not added to state.events: the month loop does that."""
    month = [event for event in state.events if event.turn == state.turn]
    battles = defaultdict(list)
    for event in month:
        if event.kind == "battle":
            battles[pair_key(event.data["attacker"], event.data["defender"])].append(event.data)
    return [_front(state, fought, month) for fought in battles.values()] + _left_war(state, month)


def _front(state: GameState, battles: list[dict], month: list[Event]) -> Event:
    """One line for two countries that have fought. The one that attacked more comes first."""
    attacks = Counter(battle["attacker"] for battle in battles)
    first = attacks.most_common(1)[0][0]
    other = next(c for c in (battles[0]["attacker"], battles[0]["defender"]) if c != first)
    a, b = state.countries[first], state.countries[other]
    text = (f"{a.in_text(True)} attacked {b.in_text()}" if len(attacks) == 1
            else f"{a.in_text(True)} and {b.in_text()} attacked each other")
    text += f" near {_places(state, battles)}"

    taken = {one: _cities_taken(state, month, one, two) for one, two in ((first, other),
                                                                         (other, first))}
    if len(attacks) == 1 and taken[first]:
        text += f" and took {_listed(taken[first])}"
        rest = [f"{b.in_text(True)} took {_listed(taken[other])}"] if taken[other] else []
    elif any(taken.values()):
        rest = [f"{state.countries[one].in_text(True)} took {_listed(cities)}"
                for one, cities in taken.items() if cities]
    elif any(battle["took_hex"] for battle in battles):
        if len(attacks) == 1:
            text, rest = f"{text} and gained some ground in {_weight(battles)}", []
        else:
            rest = [f"{_weight(battles)}, some ground changed hands"]
    else:
        rest = [f"{_weight(battles)}, little ground changed hands"]
    return Event("war_news", state.turn, ["*"], "; ".join([text, *rest]) + ".",
                 {"countries": [first, other]})


def _places(state: GameState, battles: list[dict]) -> str:
    """The cities nearest to the costliest fighting."""
    lost = Counter()
    for battle in battles:
        city = nearest_city(state, tuple(battle["target"])).name
        lost[city] += _cost(battle)
    return _listed([city for city, _ in lost.most_common(PLACES)])


def _cities_taken(state: GameState, month: list[Event], taker: str, loser: str) -> list[str]:
    """The cities the one has taken from the other this month and still holds. One it won
    for an ally is not named: who did that is not public."""
    last = {event.data["city"]: event.data for event in month if event.kind == "city_taken"}
    return [state.cities[city].name for city, data in last.items()
            if (data["holder"], data["from"]) == (taker, loser)
            and state.cities[city].controller == taker]


def _cost(battle: dict) -> int:
    return battle["attacker_loss"] + battle["defender_loss"]


def _weight(battles: list[dict]) -> str:
    rules, lost = load_rules()["news"], sum(map(_cost, battles))
    if lost >= rules["very_heavy_fighting"]:
        return "very heavy fighting"
    return "heavy fighting" if lost >= rules["heavy_fighting"] else "limited fighting"


def _listed(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _left_war(state: GameState, month: list[Event]) -> list[Event]:
    """The countries that were fighting when the month began and now fight no one. A
    revolution has said so already."""
    fell = {event.data["country"] for event in month if event.kind == "revolution"}
    return [Event("left_war", state.turn, ["*"],
                  f"{nation.in_text(True)} is no longer fighting anyone.", {"country": nation.id})
            for nation in state.countries.values()
            if nation.fighting_at_month_start and not nation.at_war_with and nation.id not in fell]

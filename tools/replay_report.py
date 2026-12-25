"""Plays the whole war with all seven powers run by the computer, and reports on it.

    .venv/bin/python tools/replay_report.py [seed]

Prints a table of the powers for every six months, the cities that are in other
hands than in 1914, and a line of the main events for each country. This is the
instrument for tuning the balance; tests/test_history_replay.py uses run_all_bots.
"""

import sys

from obc.bots.bot import crisis_choice, respond_to_proposal, take_bot_turn
from obc.engine import diplomacy
from obc.engine.content import load_json, load_lines
from obc.engine.hexgrid import Hex, offset_to_axial
from obc.engine.state import GameState
from obc.engine.turn import continue_crisis, end_turn, new_game

CENTRAL = {"germany", "austria", "ottoman", "bulgaria"}
WEST_LAND = "GFL"  # letters of map_owners.txt: Germany, France, Belgium
WEST_LAST_COL = 17  # of the map; German land further east is not the western front


def great_powers() -> list[str]:
    countries = load_json("countries.json")["countries"]
    return [cid for cid, entry in countries.items() if entry["playable"]]


def august_1914(seed: int) -> GameState:
    """The war as it began, with every great power run by the computer."""
    powers = great_powers()
    state = new_game(powers[0], seed)
    for country in powers:
        state.countries[country].controller = "bot"
    while state.phase == "crisis":
        continue_crisis(state, crisis_choice)
    return state


def run_all_bots(seed: int) -> tuple[GameState, dict]:
    """The finished game and how things stood at the end of each month: date -> summary."""
    before = diplomacy.set_responder(respond_to_proposal)
    try:
        state = august_1914(seed)
        months = {}
        while state.phase == "war":
            date = state.date
            end_turn(state, take_bot_turn)
            months[date] = summarize(state)
        return state, months
    finally:
        diplomacy.set_responder(before)


def west_land() -> list[Hex]:
    """The land of 1914 on which the western front could run, whoever owns it later."""
    return [offset_to_axial(col, row) for row, letters in enumerate(load_lines("map_owners.txt"))
            for col, letter in enumerate(letters) if letter in WEST_LAND and col <= WEST_LAST_COL]


def summarize(state: GameState) -> dict:
    """What the report and the test look at."""
    nations = state.countries.values()
    armies = {c.id: [u.strength for u in state.units.values() if u.owner == c.id] for c in nations}
    return {
        "cities": {city.id: city.controller for city in state.cities.values()},
        "west": {place: state.tiles[place].controller in CENTRAL for place in west_land()},
        "units": {cid: len(strengths) for cid, strengths in armies.items()},
        "strength": {cid: sum(strengths) for cid, strengths in armies.items()},
        "enemies": {c.id: sorted(c.at_war_with) for c in nations},
        "government": {c.id: c.government for c in nations},
        **{key: {c.id: getattr(c, key) for c in nations}
           for key in ("dead_military", "food", "will", "stability", "army_morale", "manpower",
                       "munitions", "belligerent")},
    }


# The report


def table(date: str, now: dict) -> str:
    lines = [f"{date}  units strength dead(k) food will stab morale    men shells  at war with"]
    for c in great_powers():
        enemies = " ".join(e[:3] for e in now["enemies"][c]) or "-"
        lines.append(
            f"  {c:8}{now['units'][c]:5}{now['strength'][c]:9}{now['dead_military'][c] // 1000:8}"
            f"{now['food'][c]:5}{now['will'][c]:5}{now['stability'][c]:5}{now['army_morale'][c]:7}"
            f"{now['manpower'][c]:7}{now['munitions'][c]:7}  {enemies}")
    held: dict[str, list[str]] = {}
    for city in load_json("cities.json")["cities"]:
        if (holder := now["cities"][city["id"]]) != city["owner"]:
            held.setdefault(holder, []).append(city["id"])
    lines += [f"  held by {holder}: {', '.join(cities)}" for holder, cities in sorted(held.items())]
    return "\n".join(lines)


def timeline(country: str, months: dict) -> str:
    """The months in which the country entered or left the war, had a revolution, or
    lost its capital or won it back."""
    capital = next((c["id"] for c in load_json("cities.json")["cities"]
                    if c["owner"] == country and c["capital"]), None)
    said, before = [], None
    for date, now in months.items():
        def changed(key: str, first) -> bool:
            return now[key][country] != (before[key][country] if before else first)
        if changed("belligerent", False):
            said.append(f"{date} {'enters' if now['belligerent'][country] else 'leaves'} the war")
        if changed("government", "original"):
            said.append(f"{date} revolution")
        if capital:
            holder = now["cities"][capital]
            if holder != (before["cities"][capital] if before else country):
                said.append(f"{date} {capital} {'won back' if holder == country else 'falls'}")
        before = now
    return f"{country}: {'; '.join(said) or 'at peace throughout'}"


def main() -> None:
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    state, months = run_all_bots(seed)
    dates = list(months)
    for number, date in enumerate(dates, 1):
        if date.endswith(("-06", "-12")) or number == len(dates):
            print(table(date, months[date]), end="\n\n")
    for country in state.countries:
        print(timeline(country, months))
    print(f"seed {seed}: {state.ending} in {state.date}")


if __name__ == "__main__":
    main()

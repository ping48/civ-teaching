"""Loads and checks the files in obc/data, and builds the opening state from them."""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from obc.engine.hexgrid import Hex, neighbors, offset_to_axial
from obc.engine.state import City, Country, GameState, Tile, Unit

DATA_DIR = Path(__file__).parent.parent / "data"
MAP_COLS = 50
MAP_ROWS = 36
SEA = "."
TERRAINS = frozenset(".pfhmsd")
NEUTRAL = "neutral"  # owns land that no one may enter; not a country
MONTH = re.compile(r"19\d\d-(0[1-9]|1[0-2])")
TECH_EFFECTS = frozenset({  # numbers; besides these, unlock_unit names a unit kind
    "offensive_modifier", "defensive_modifier", "sub_effect", "blockade_resist",
    "food_efficiency", "industry_bonus"})
POLICIES = {  # the loosest value of each first
    "rationing": ["none", "moderate", "strict"],
    "conscription": ["regulars", "general", "total"],
    "censorship": ["light", "heavy"],
    "blockade": ["off", "on"],
    "submarines": ["none", "restricted", "unrestricted"],
}
POLICY_COUNTRY = {"blockade": "britain", "submarines": "germany"}  # the others are for all

# What an option of a decision may do. Changes to these Country fields:
DECISION_RATINGS = frozenset({"food", "army_morale", "will", "stability"})  # stay in 0..100
DECISION_STOCKS = frozenset({"manpower", "munitions"})  # stay at 0 or more
# and three named effects:
#   "us_entry": n             added to GameState.us_entry
#   "trust": {country: n}     added to how far that country trusts the one deciding
#   "set_policy": {name: value} sets the deciding country's own policies, at no
#                             cost but the other effects of the option

# What a decision may ask before it comes up; all of it must hold.
DECISION_CONDITIONS = {
    "at_war": bool,            # at war with anyone, or with no one
    "at_war_with": str,        # a country
    "not_at_war_with": str,
    "allied_with": str,
    "government": str,         # "original" or "successor"
    "policies": dict,          # {name: [the values it may have now]}
    "army_morale_below": int,
    "food_below": int,
    "city_lost": str,          # one of the country's own cities, held by another
}

# What an option of crisis.json may do to the country that chooses it, besides
# whole-number changes to these (tension is the common one, not the country's):
CRISIS_NUMBERS = frozenset({"tension", "aggressor", "stability", "readiness"})
#   "trust": {country: n}  as in a decision
#   "mobilize": "1914-07-30" the day the order was given, in reality or in the game's
#                          assumption for options not taken; the earlier, the readier
#   "back": [countries]    promise them support
#   "declare": [{"on": country, "aggressor": n, "when": ...}] declare war. "when" is
#                          optional: {"at_war": [a, b]}, these two are at war.
#                          Only the last step may use "when".
#   "honour": bool         whether it answers an ally's call; last step only, always there
#   "ally": country        sign a secret alliance with it; last step only
# "restraint": true marks backing down, which must cost stability and trust.
# "news" is what the others hear of the choice; "known_to" limits who hears it.
CRISIS_DAY = re.compile(r"1914-0[78]-[0-3]\d")

# What a rule of minors.json may check (name -> its arguments) and do. All of a
# rule's checks must hold. A list is always a list of countries.
MINOR_CHECKS = {
    "date_at_least": {"date": str},          # the month has come
    "at_peace": {},                          # neither at war nor in a ceasefire
    "invaded": {},                           # at war; for countries that never start one
    "at_war_with": {"country": str},
    "anyone_at_war": {"countries": list},
    # The side holds more land of those it is against than they hold of its land.
    "side_advancing_in": {"side": list, "against": list},
    # The share of a country's land that the countries in "by" control.
    "country_occupied_share": {"country": str, "by": list, "at_least": float},
}
MINOR_EFFECTS = {
    "outrage": {},                 # invaders: British pressure to join, and lost US trust
    "join": {"allies": list},      # ally with these and go to war with their enemies
    "news": {"text": str},
}


class ContentError(Exception):
    """A data file is wrong, or something was asked for that it does not hold."""


@dataclass
class Rules:
    raw: dict

    def __getitem__(self, key: str) -> Any:
        return self.raw[key]


@cache
def load_json(name: str) -> Any:
    """The parsed file. Shared between callers: copy before changing anything."""
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


@cache
def load_lines(name: str) -> tuple[str, ...]:
    return tuple((DATA_DIR / name).read_text(encoding="utf-8").splitlines())


@cache
def load_rules() -> Rules:
    return Rules(load_json("rules.json"))


def policies_of(country: str) -> dict[str, list[str]]:
    """The policies the country has, with the values each may take."""
    return {name: values for name, values in POLICIES.items()
            if POLICY_COUNTRY.get(name, country) == country}


def build_start_state(player: str, seed: int) -> GameState:
    """July 1914, before the first choice of the crisis."""
    start = load_rules()["start"]
    countries = _build_countries(player, start)
    tiles = _build_tiles(countries)
    cities = _build_cities(tiles, countries)
    _check_production()
    _check_research()
    _check_decisions(countries, cities)
    _check_minors(countries)
    _check_crisis(countries)
    _check_outcomes(countries, cities)
    return GameState(
        seed=seed,
        rng_calls=0,
        turn=0,
        date=start["date"],
        phase="crisis",
        ending=None,
        player=player,
        tiles=tiles,
        cities=cities,
        units=_build_units(tiles, countries, start),
        countries=countries,
        us_entry=start["us_entry"],
        crisis={"step": 0, "choices": {}, "tension": load_rules()["crisis"]["starting_tension"],
                "mobilized": [], "backing": [], "declared": [], "readiness": {},
                "british_pressure": 0},
        proposals=[],
        pending_decisions=[],
        people={},
        events=[],
    )


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ContentError(message)


def _entries(file: str, key: str, fields: dict[str, type]) -> Any:
    """The file's list or dict of entries under key, each holding these fields."""
    entries = load_json(file)[key]
    named = entries.items() if isinstance(entries, dict) else enumerate(entries, 1)
    for name, entry in named:
        _require(isinstance(entry, dict), f"{file}, {key} entry {name}: must be an object")
        where = f"{file}, {key} entry {entry.get('id', name)}"
        for field, kind in fields.items():
            _require(field in entry, f"{where}: {field} is missing")
            _require(type(entry[field]) is kind, f"{where}: {field} must be of type {kind.__name__}")
    return entries


def _build_countries(player: str, start: dict) -> dict[str, Country]:
    entries = _entries("countries.json", "countries", {
        "name": str, "playable": bool, "allies": list, "manpower": int, "munitions": int,
        "food": int, "army_morale": int, "will": int, "stability": int,
        "manpower_growth": int, "farm_base": int, "population_thousands": int, "policies": dict})
    _require(player in entries and entries[player]["playable"], f"{player} is not playable")
    for cid, entry in entries.items():
        for ally in entry["allies"]:
            _require(isinstance(ally, str) and ally in entries and cid in entries[ally]["allies"],
                     f"countries.json, {cid}: allies must be known and mutual, but {ally} is not")
        _require(entry["population_thousands"] > 0,
                 f"countries.json, {cid}: population_thousands must be above 0")
        _require(set(entry["policies"]) == set(policies_of(cid)),
                 f"countries.json, {cid}: policies must be {', '.join(policies_of(cid))}")
        _check_policy_values(f"countries.json, {cid}", cid, entry["policies"])
    return {
        cid: _build_country(cid, entry, player, entries, start)
        for cid, entry in entries.items()
    }


def _build_country(
    cid: str, entry: dict, player: str, others: Iterable[str], start: dict
) -> Country:
    if cid == player:
        controller = "human"
    else:
        controller = "bot" if entry["playable"] else "rules"
    return Country(
        id=cid,
        name=entry["name"],
        playable=entry["playable"],
        controller=controller,
        at_war_with=set(),
        allies=set(entry["allies"]),
        belligerent=False,
        manpower=entry["manpower"],
        munitions=entry["munitions"],
        food=entry["food"],
        army_morale=entry["army_morale"],
        will=entry["will"],
        stability=entry["stability"],
        policies=dict(entry["policies"]),
        research_current=None,
        research_progress=0,
        research_done=set(),
        trust={
            other: start["trust_ally" if other in entry["allies"] else "trust_other"]
            for other in others if other != cid
        },
        dead_military=0,
        dead_civilian=0,
        hunger_months=0,
        government="original",
        readiness=0,
        aggressor=0,
    )


def _build_tiles(countries: dict[str, Country]) -> dict[Hex, Tile]:
    terrain_rows = _load_grid("map.txt")
    owner_rows = _load_grid("map_owners.txt")
    owners = load_json("countries.json")["owner_letters"]
    for owner in owners.values():
        _require(owner == NEUTRAL or owner in countries, f"owner_letters: no country {owner}")
    tiles = {}
    for row, (terrain_row, owner_row) in enumerate(zip(terrain_rows, owner_rows)):
        for col, (terrain, letter) in enumerate(zip(terrain_row, owner_row)):
            where = f"col {col}, row {row}"
            _require(terrain in TERRAINS, f"{where}: unknown terrain {terrain!r}")
            _require(letter == " " or letter in owners, f"{where}: unknown owner letter {letter!r}")
            _require((terrain == SEA) == (letter == " "),
                     f"{where}: sea must have no owner and land must have one")
            owner = owners.get(letter)
            tiles[offset_to_axial(col, row)] = Tile(terrain, owner, owner, None)
    return tiles


def _load_grid(name: str) -> tuple[str, ...]:
    rows = load_lines(name)
    _require(len(rows) == MAP_ROWS, f"{name}: must have {MAP_ROWS} lines")
    for number, row in enumerate(rows):
        _require(len(row) == MAP_COLS, f"{name} row {number}: must have {MAP_COLS} characters")
    return rows


def _build_cities(tiles: dict[Hex, Tile], countries: dict[str, Country]) -> dict[str, City]:
    """Also marks each city on its tile."""
    cities = {}
    entries = _entries("cities.json", "cities", {
        "id": str, "name": str, "col": int, "row": int, "owner": str, "industry": int,
        "port": bool, "capital": bool})
    for entry in entries:
        cid, owner = entry["id"], entry["owner"]
        place = offset_to_axial(entry["col"], entry["row"])
        _require(cid not in cities, f"duplicate city id {cid}")
        _require(owner in countries and place in tiles and tiles[place].owner == owner,
                 f"{cid}: must stand on land of {owner}")
        _require(tiles[place].city is None, f"{cid}: shares a hex with {tiles[place].city}")
        _require(not entry["port"] or _is_coastal(place, tiles), f"{cid}: a port must touch the sea")
        tiles[place].city = cid
        cities[cid] = City(
            id=cid,
            name=entry["name"],
            hex=place,
            owner=owner,
            controller=owner,
            industry=entry["industry"],
            port=entry["port"],
            capital=entry["capital"],
            buildings=[],
            queue=[],
            progress=0,
        )
    capitals = [city.owner for city in cities.values() if city.capital]
    for owner in {tile.owner for tile in tiles.values()} & set(countries):
        _require(capitals.count(owner) == 1, f"{owner}: must have exactly one capital")
    return cities


def _is_coastal(place: Hex, tiles: dict[Hex, Tile]) -> bool:
    return any(n in tiles and tiles[n].terrain == SEA for n in neighbors(place))


def _build_units(
    tiles: dict[Hex, Tile], countries: dict[str, Country], start: dict
) -> dict[str, Unit]:
    kinds = _unit_kinds()
    entries = _entries("start_units.json", "units", {
        "id": str, "owner": str, "kind": str, "col": int, "row": int})
    units: dict[str, Unit] = {}
    taken: set[Hex] = set()
    for entry in entries:
        uid, owner, kind = entry["id"], entry["owner"], entry["kind"]
        place = offset_to_axial(entry["col"], entry["row"])
        _require(uid not in units, f"duplicate unit id {uid}")
        _require(kind in kinds, f"{uid}: unknown kind {kind}")
        _require(owner in countries, f"{uid}: owner {owner} is not a known country")
        _require(place in tiles and tiles[place].owner == owner, f"{uid}: must start on its own land")
        _require(place not in taken, f"{uid}: another unit already holds its hex")
        full = start["unit_strength"]
        strength = entry.get("strength", full)  # optional: some armies began the war small
        _require(type(strength) is int and 0 < strength <= full,
                 f"{uid}: strength must be a whole number from 1 to {full}")
        taken.add(place)
        units[uid] = Unit(
            id=uid,
            owner=owner,
            kind=kind,
            hex=place,
            strength=strength,
            entrench=0,
            experience=0,
            moves_left=kinds[kind]["moves"],
            supplied=True,
            has_attacked=False,
        )
    return units


def _unit_kinds() -> dict[str, dict]:
    return _entries("units.json", "kinds", {"name": str, "moves": int})


def _check_production() -> None:
    """Everything a city can make has a price."""
    costs = load_rules()["economy"]["costs"]
    buildings = _entries("buildings.json", "buildings", {"name": str})
    for file, items in (("units.json", _unit_kinds()), ("buildings.json", buildings)):
        for item in items:
            _require(item in costs, f"{file}, {item}: has no cost in rules.json")


def _check_research() -> None:
    entries = _entries("research.json", "technologies", {
        "id": str, "name": str, "cost": int, "requires": list, "earliest": str,
        "effects": dict, "blurb": str})
    needs = {entry["id"]: entry["requires"] for entry in entries}
    kinds = _unit_kinds()
    for number, entry in enumerate(entries):
        where = f"research.json, {entry['id']}"
        _require(all(entry["id"] != other["id"] for other in entries[:number]),
                 f"research.json: duplicate technology id {entry['id']}")
        _require(MONTH.fullmatch(entry["earliest"]) is not None,
                 f"{where}: earliest must be a month like 1916-09")
        for need in entry["requires"]:
            _require(need in needs, f"{where}: requires unknown technology {need}")
        for effect, value in entry["effects"].items():
            if effect == "unlock_unit":
                _require(value in kinds, f"{where}: unlocks unknown unit kind {value}")
                continue
            _require(effect in TECH_EFFECTS, f"{where}: unknown effect {effect}")
            _require(type(value) in (int, float), f"{where}: {effect} must be a number")
    for tech in needs:
        before = list(needs[tech])
        for need in before:  # grows as it is read
            before.extend(n for n in needs[need] if n not in before)
        _require(tech not in before, f"research.json, {tech}: requires itself")


def _check_policy_values(where: str, country: str, policies: dict[str, str]) -> None:
    allowed = policies_of(country)
    for name, value in policies.items():
        _require(name in allowed, f"{where}: {country} has no policy {name}")
        _require(value in allowed[name], f"{where}: {name} cannot be {value}")


def _check_decisions(countries: dict[str, Country], cities: dict[str, City]) -> None:
    entries = _entries("decisions.json", "decisions", {
        "id": str, "country": str, "from": str, "until": str, "title": str, "text": str,
        "default": str, "options": list, "review": str, "sources": list})
    ids = [entry["id"] for entry in entries]
    for entry in entries:
        where = f"decisions.json, {entry['id']}"
        country = entry["country"]
        _require(ids.count(entry["id"]) == 1, f"{where}: duplicate decision id")
        _require(country in countries, f"{where}: unknown country {country}")
        _require(all(MONTH.fullmatch(entry[key]) for key in ("from", "until"))
                 and entry["from"] <= entry["until"],
                 f"{where}: from and until must be months in order")
        _check_reviewed(where, entry)
        _check_condition(where, entry, countries, cities)
        for option in entry["options"]:
            _require(isinstance(option, dict) and isinstance(option.get("id"), str)
                     and isinstance(option.get("label"), str)
                     and isinstance(option.get("effects"), dict),
                     f"{where}: each option needs an id, a label and effects")
            _check_effects(f"{where}, option {option['id']}", country, option["effects"], countries)
        options = [option["id"] for option in entry["options"]]
        _require(len(options) == len(set(options)), f"{where}: duplicate option id")
        _require(entry["default"] in options, f"{where}: default is not one of its options")
        _require(sum(option.get("historical") is True for option in entry["options"]) == 1,
                 f"{where}: exactly one option must be historical")


def _check_condition(where: str, entry: dict, countries: dict[str, Country],
                     cities: dict[str, City]) -> None:
    condition = entry.get("condition", {})
    for key, value in condition.items():
        _require(key in DECISION_CONDITIONS, f"{where}: unknown condition {key}")
        kind = DECISION_CONDITIONS[key]
        _require(type(value) is kind, f"{where}: {key} must be of type {kind.__name__}")
        if key in ("at_war_with", "not_at_war_with", "allied_with"):
            _require(value in countries, f"{where}: {key}: unknown country {value}")
    _require(condition.get("government", "original") in ("original", "successor"),
             f"{where}: government must be original or successor")
    lost = condition.get("city_lost")
    _require(lost is None or (lost in cities and cities[lost].owner == entry["country"]),
             f"{where}: city_lost must be a city of {entry['country']}")
    for name, values in condition.get("policies", {}).items():
        for value in values:
            _check_policy_values(where, entry["country"], {name: value})


def _check_effects(where: str, country: str, effects: dict,
                   countries: dict[str, Country]) -> None:
    for name, value in effects.items():
        if name == "set_policy":
            _require(isinstance(value, dict), f"{where}: set_policy must be an object")
            _check_policy_values(where, country, value)
        elif name == "trust":
            _require(isinstance(value, dict) and all(
                other in countries and other != country and type(change) is int
                for other, change in value.items()),
                f"{where}: trust must give whole numbers for other countries")
        else:
            _require(name in DECISION_RATINGS | DECISION_STOCKS | {"us_entry"},
                     f"{where}: unknown effect {name}")
            _require(type(value) is int, f"{where}: {name} must be a whole number")


def _check_minors(countries: dict[str, Country]) -> None:
    entries = _entries("minors.json", "rules", {
        "id": str, "country": str, "when": dict, "then": dict, "review": str, "sources": list})
    ids = [entry["id"] for entry in entries]
    for entry in entries:
        where = f"minors.json, {entry['id']}"
        _require(ids.count(entry["id"]) == 1, f"{where}: duplicate rule id")
        _require(entry["country"] in countries and countries[entry["country"]].controller == "rules",
                 f"{where}: country must be one that follows rules")
        _check_reviewed(where, entry)
        for part, vocabulary in (("when", MINOR_CHECKS), ("then", MINOR_EFFECTS)):
            _require(bool(entry[part]), f"{where}: {part} is empty")
            for name, args in entry[part].items():
                _require(name in vocabulary, f"{where}: unknown {name} in {part}")
                _check_arguments(f"{where}: {name}", vocabulary[name], args, countries)


def _check_arguments(where: str, fields: dict[str, type], args: Any,
                     countries: dict[str, Country]) -> None:
    _require(isinstance(args, dict) and set(args) == set(fields),
             f"{where}: needs exactly the arguments {', '.join(fields) or '(none)'}")
    for name, kind in fields.items():
        value = args[name]
        _require(type(value) is kind, f"{where}: {name} must be of type {kind.__name__}")
        if kind is list:
            _require(bool(value) and all(isinstance(c, str) and c in countries for c in value),
                     f"{where}: {name} must list known countries")
        elif name == "country":
            _require(value in countries, f"{where}: unknown country {value}")
        elif name == "date":
            _require(MONTH.fullmatch(value) is not None, f"{where}: date must be a month")


def _check_crisis(countries: dict[str, Country]) -> None:
    powers = {c.id for c in countries.values() if c.playable}
    rules = load_rules()["crisis"]
    _require(sorted(rules["order"]) == sorted(powers),
             "rules.json, crisis: order must name each great power once")
    neighbours = rules["neighbours"]
    _require(set(neighbours) == powers and all(
        other in powers and cid in neighbours[other] for cid in powers for other in neighbours[cid]),
        "rules.json, crisis: neighbours must be great powers and mutual")
    steps = _entries("crisis.json", "steps", {
        "id": str, "date": str, "title": str, "narrative": str, "options": dict,
        "review": str, "sources": list})
    for step in steps:
        where = f"crisis.json, {step['id']}"
        _check_reviewed(where, step)
        _require(set(step["options"]) == powers, f"{where}: every great power needs options")
        for country, options in step["options"].items():
            _require(2 <= len(options) <= 4, f"{where}, {country}: must have 2 to 4 options")
            ids = [option.get("id") for option in options]
            _require(len(ids) == len(set(ids)), f"{where}, {country}: duplicate option id")
            _require(sum(option.get("historical") is True for option in options) == 1,
                     f"{where}, {country}: exactly one option must be historical")
            for option in options:
                _check_crisis_option(f"{where}, {country}, {option.get('id')}", country, option,
                                     countries, last=step is steps[-1])


def _check_crisis_option(where: str, country: str, option: dict, countries: dict[str, Country],
                         last: bool) -> None:
    for field, kind in {"id": str, "label": str, "description": str, "news": str,
                        "effects": dict, "review": str, "sources": list}.items():
        _require(type(option.get(field)) is kind, f"{where}: {field} must be a {kind.__name__}")
    _check_reviewed(where, option)
    effects = option["effects"]
    _require(all(c in countries for c in [*option.get("known_to", []), *effects.get("back", [])]),
             f"{where}: known_to and back must name known countries")
    _require(("honour" in effects) == last, f"{where}: honour belongs in the last step only")
    for name, value in effects.items():
        if name == "trust":
            _check_effects(where, country, {name: value}, countries)
        elif name in CRISIS_NUMBERS:
            _require(type(value) is int, f"{where}: {name} must be a whole number")
        elif name == "mobilize":
            _require(CRISIS_DAY.fullmatch(value) is not None, f"{where}: mobilize must be a day")
        elif name == "declare":
            for declaration in value:
                pair = declaration.get("when", {}).get("at_war", [])
                _require(declaration.get("on") in countries
                         and type(declaration.get("aggressor")) is int
                         and ("when" not in declaration
                              or last and set(declaration["when"]) == {"at_war"}
                              and len(pair) == 2 and all(c in countries for c in pair)),
                         f"{where}: a declaration is wrong")
        elif name == "ally":
            _require(last and value in countries, f"{where}: ally is wrong")
        else:
            _require(name in ("back", "honour"), f"{where}: unknown effect {name}")
    if option.get("restraint"):
        _require(effects.get("stability", 0) < 0 and min(effects.get("trust", {}).values(),
                                                         default=0) < 0,
                 f"{where}: restraint must cost stability and trust")


def _check_outcomes(countries: dict[str, Country], cities: dict[str, City]) -> None:
    """What really happened to each great power, for the judgement at the end."""
    entries = _entries("outcomes.json", "countries", {
        "military_dead": int, "military_range": list, "civilian_dead": int,
        "civilian_range": list, "civilian_text": str, "hunger_dead": int, "hunger_text": str,
        "hunger_range": list, "cities_lost": list, "cities_gained": list, "territory_text": str,
        "government_survived": bool, "government_text": str, "review": str, "sources": list})
    _require(set(entries) == {c.id for c in countries.values() if c.playable},
             "outcomes.json: must cover each great power and no one else")
    for country, entry in entries.items():
        where = f"outcomes.json, {country}"
        _check_reviewed(where, entry)
        for who in ("military", "civilian", "hunger"):
            limits = entry[f"{who}_range"]
            _require(len(limits) == 2 and all(type(limit) is int for limit in limits),
                     f"{where}: {who}_range must be two whole numbers")
            _require(0 < limits[0] <= entry[f"{who}_dead"] <= limits[1],
                     f"{where}: {who}_dead must lie within {who}_range")
        _require(all(c in cities and cities[c].owner == country for c in entry["cities_lost"]),
                 f"{where}: cities_lost must be its own cities")
        _require(all(c in cities and cities[c].owner != country for c in entry["cities_gained"]),
                 f"{where}: cities_gained must be cities of others")


def _check_reviewed(where: str, item: dict) -> None:
    _require(item["review"] in ("unreviewed", "checked"),
             f"{where}: review must be unreviewed or checked")
    _require(bool(item["sources"]), f"{where}: sources are missing")

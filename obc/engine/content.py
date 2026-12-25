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


def build_start_state(player: str, seed: int) -> GameState:
    """July 1914, before the first choice of the crisis."""
    start = load_rules()["start"]
    countries = _build_countries(player, start)
    tiles = _build_tiles(countries)
    cities = _build_cities(tiles, countries)
    _check_production()
    _check_research()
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
        crisis={},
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
        "manpower_growth": int, "farm_base": int})
    _require(player in entries and entries[player]["playable"], f"{player} is not playable")
    for cid, entry in entries.items():
        for ally in entry["allies"]:
            _require(isinstance(ally, str) and ally in entries and cid in entries[ally]["allies"],
                     f"countries.json, {cid}: allies must be known and mutual, but {ally} is not")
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
        policies={},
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
        taken.add(place)
        units[uid] = Unit(
            id=uid,
            owner=owner,
            kind=kind,
            hex=place,
            strength=start["unit_strength"],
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

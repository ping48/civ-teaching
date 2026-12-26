"""The whole state of one game, and its JSON form."""

import copy
import random
from dataclasses import asdict, dataclass, field

from obc.engine.hexgrid import Hex


def in_text(name: str, at_start: bool = False) -> str:
    """A country's name as it stands in a sentence, or at the start of one: plain
    "Germany", but "the Ottoman Empire". Every text about a country goes by this."""
    if not name.endswith(("Empire", "States")):
        return name
    return f"{'The' if at_start else 'the'} {name}"


def listed(names: list[str]) -> str:
    """\"A\", \"A and B\" or \"A, B and C\"."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


@dataclass
class Tile:
    terrain: str  # a letter of map.txt: . sea, p plain, f forest, h hills, m mountain, s marsh, d desert
    owner: str | None  # country id, "neutral" for land no one may enter, None for sea
    controller: str | None
    city: str | None


@dataclass
class City:
    id: str
    name: str
    hex: Hex
    owner: str
    controller: str
    industry: int
    port: bool
    capital: bool
    buildings: list[str]
    queue: list[str]
    progress: int


@dataclass
class Unit:
    id: str
    owner: str
    kind: str
    hex: Hex
    strength: int  # 0..100
    entrench: int  # 0..3
    experience: int
    moves_left: int
    supplied: bool
    has_attacked: bool
    has_moved: bool = False  # this turn; moves_left cannot say, with a rail depot's extra move


@dataclass
class Country:
    id: str
    name: str
    playable: bool
    controller: str  # "human" | "bot" | "rules"
    at_war_with: set[str]
    allies: set[str]
    belligerent: bool
    manpower: int
    munitions: int
    food: int  # 0..100
    army_morale: int  # 0..100
    will: int  # 0..100
    stability: int  # 0..100
    policies: dict[str, str]
    research_current: str | None
    research_progress: int
    research_done: set[str]
    trust: dict[str, int]  # toward each other country, 0..100
    dead_military: int
    dead_civilian: int
    hunger_months: int
    government: str  # "original" | "successor"
    readiness: int  # set by the crisis
    aggressor: int  # set by the crisis
    ceasefires: set[str] = field(default_factory=set)  # wars that have stopped; mutual, like at_war_with
    decisions: dict[str, str] = field(default_factory=dict)  # decision id -> the option taken
    policies_changed: dict[str, int] = field(default_factory=dict)  # policy -> turn it was last set
    will_fraction: float = 0.0  # change in will not yet amounting to a whole point
    stability_fraction: float = 0.0
    dead_military_at_month_start: int = 0
    cities_lost: set[str] = field(default_factory=set)  # own, in other hands at the last month end
    cities_taken: set[str] = field(default_factory=set)  # others', held at the last month end
    blockaded_months: int = 0  # without a break
    has_fought: bool = False  # has been belligerent at some time in this game
    fighting_at_month_start: bool = False
    # Everyone it has been at war with at some time in this month.
    enemies_this_month: set[str] = field(default_factory=set)

    def in_text(self, at_start: bool = False) -> str:
        return in_text(self.name, at_start)

    def change(self, rating: str, by: int) -> None:
        """Move one of the ratings that run from 0 to 100."""
        setattr(self, rating, in_range(getattr(self, rating) + by))

    def change_trust(self, toward: str, by: int) -> None:
        self.trust[toward] = in_range(self.trust[toward] + by)


@dataclass
class Event:
    kind: str
    turn: int
    visible_to: list[str]  # ["*"] = public
    text: str
    data: dict


@dataclass
class GameState:
    seed: int
    rng_calls: int
    turn: int
    date: str  # "1914-08"
    phase: str  # "crisis" | "war" | "ended"
    ending: str | None  # "peace_1914" | "general_peace" | "armistice_1918" | "player_stopped"
    player: str
    tiles: dict[Hex, Tile]
    cities: dict[str, City]
    units: dict[str, Unit]
    countries: dict[str, Country]
    us_entry: int  # 0..100
    # "step": index in crisis.json; "choices": country -> option id, in this step;
    # "tension": 0..100; "mobilized": countries, the first first; "backing": [who, whom];
    # "declared": [attacker, target]; "readiness": country -> change to its readiness;
    # "british_pressure": how dear it is for Britain to stay out; a computer-run Britain
    # that is still neutral during the war goes by it too
    crisis: dict
    proposals: list[dict]
    pending_decisions: list[dict]  # {"id": of decisions.json, "country": who must answer}
    people: dict[str, dict]
    events: list[Event]
    unrestricted_since: int | None = None  # turn unrestricted submarine warfare first began
    us_war_since: int | None = None  # turn the United States and Germany went to war
    proposals_made: int = 0  # numbers the proposals
    ceasefire_notices: dict[str, int] = field(default_factory=dict)  # "a|b" -> turn notice was given
    ceasefire_notices_by: dict[str, str] = field(default_factory=dict)  # "a|b" -> who gave it
    # "a|b" -> whose revolution stopped the war, or None if the two agreed to stop
    ceasefire_causes: dict[str, str | None] = field(default_factory=dict)
    # "country|enemy|ally" -> month ends in a row the ally has fought on during the ceasefire
    deserted_months: dict[str, int] = field(default_factory=dict)
    minor_rules_fired: list[str] = field(default_factory=list)  # ids of minors.json rules
    secret_alliances: list[str] = field(default_factory=list)  # "a|b" of allies who hide it
    # For each month of the war that is over, what the player's country did in it: "at_war" and
    # "attacked", and "beside": country that fought beside it -> men it lost in that month
    months_of_war: list[dict] = field(default_factory=list)
    # How the war stood differently from the real one as this month opened (realwar.py)
    divergences: list[str] | None = None
    # Length of events when End Turn was last pressed, or before the last step of the
    # crisis: letters that came since are new.
    events_at_end_turn: int = 0
    # Length of events when this month was opened for orders, and when the last one was.
    # None if there was none, or in a game saved before they were kept.
    events_at_opening: int | None = None
    events_at_last_opening: int | None = None

    def rng(self) -> random.Random:
        """A fresh generator for one use; the next call gives a different one."""
        generator = random.Random(f"{self.seed}:{self.rng_calls}")
        self.rng_calls += 1
        return generator

    def side(self, country_id: str) -> set[str]:
        """Who is friendly to the country: itself, its allies and its
        co-belligerents (anyone at war with a country it is at war with), but
        never a country it is itself at war or in a ceasefire with."""
        country = self.countries[country_id]
        co_belligerents = {other.id for other in self.countries.values()
                           if other.at_war_with & country.at_war_with}
        return (({country_id} | country.allies | co_belligerents)
                - country.at_war_with - country.ceasefires)

    def stop_fighting(self, a: str, b: str, *, revolution_in: str | None = None) -> None:
        """Turn the war between the two into a ceasefire: agreed, unless a revolution
        in one of them made it."""
        self.ceasefire_causes[pair_key(a, b)] = revolution_in
        for one, other in ((a, b), (b, a)):
            country = self.countries[one]
            country.at_war_with.discard(other)
            country.ceasefires.add(other)
            country.belligerent = bool(country.at_war_with)

    def to_dict(self) -> dict:
        """A copy made only of JSON types."""
        d = asdict(self)
        d["tiles"] = {f"{q},{r}": tile for (q, r), tile in d["tiles"].items()}
        for placed in (*d["cities"].values(), *d["units"].values()):
            placed["hex"] = list(placed["hex"])
        for country in d["countries"].values():
            for name in _COUNTRY_SETS:
                country[name] = sorted(country[name])
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "GameState":
        d = copy.deepcopy(d)
        d["tiles"] = {_parse_hex(key): Tile(**tile) for key, tile in d["tiles"].items()}
        for name, kind in (("cities", City), ("units", Unit)):
            d[name] = {i: kind(**v | {"hex": tuple(v["hex"])}) for i, v in d[name].items()}
        d["countries"] = {
            i: Country(**v | {name: set(v.get(name, ())) for name in _COUNTRY_SETS})
            for i, v in d["countries"].items()
        }
        d["events"] = [Event(**e) for e in d["events"]]
        return cls(**d)


_COUNTRY_SETS = ("at_war_with", "allies", "research_done", "ceasefires",
                 "cities_lost", "cities_taken", "enemies_this_month")


def pair_key(a: str, b: str) -> str:
    """The name of a pair of countries, whichever comes first."""
    return "|".join(sorted((a, b)))


def in_range(value: int) -> int:
    return min(max(value, 0), 100)


def _parse_hex(key: str) -> Hex:
    q, r = key.split(",")
    return int(q), int(r)

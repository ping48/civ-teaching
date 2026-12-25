"""The judgement at the end: the player's nation beside what really happened to it.

The real figures are in outcomes.json, the weights in rules.json -> judgement.
The player hears of all this only when the game is over.
"""

from calendar import month_name
from dataclasses import dataclass

from obc.engine.content import load_json, load_rules
from obc.engine.state import GameState

_HUNGER = ["always had enough to eat", "went short of food at times",
           "went short of food, and the weakest suffered most", "suffered severe hunger",
           "suffered a famine"]
_SUMMARY = {  # measure -> what to say of it when it went better, worse, or the same
    "dead": ("fewer men were lost", "more men were lost", "as many men were lost"),
    "hunger": ("people went less hungry", "people went hungrier", "people went as hungry"),
    "territory": ("the country held more land", "the country held less land",
                  "the country held as much land"),
    "government": ("the government survived", "the government fell",
                   "the fate of the government"),
}


@dataclass
class Verdict:
    country: str
    # "dead", "hunger", "territory" and "government", in that order. Each has "key",
    # "label", "yours", "real", "better" (than in the real war; False if the same)
    # and "sentence". The values: men lost; hunger from 0 to 4; cities held, more or
    # fewer than in 1914; whether the government survived.
    measures: list[dict]
    summary: str
    rank_value: float  # hidden, for comparing games later; never shown


def judge(state: GameState, country: str) -> Verdict:
    """What the country's war came to. Only once the game has ended."""
    if state.phase != "ended":
        raise ValueError("there is no verdict before the game has ended")
    real = load_json("outcomes.json")["countries"][country]
    measures = [_dead(state, country, real), _hunger(state, country, real),
                _territory(state, country, real), _government(state, country, real)]
    return Verdict(country, measures, _summarize(state, measures),
                   _rank_value(country, *measures))


def _measure(key: str, label: str, yours: int, real: int, better: bool, sentence: str) -> dict:
    return {"key": key, "label": label, "yours": yours, "real": real, "better": better,
            "sentence": sentence}


def _dead(state: GameState, country: str, real: dict) -> dict:
    lost, died = state.countries[country].dead_military, real["military_dead"]
    low, high = real["military_range"]
    caveat = ("That counts some who in reality would have been wounded or captured, not killed. "
              if lost else "")
    larger = ("The two numbers are the same." if lost == died
              else "Your number is larger." if lost > died else "The real number is larger.")
    return _measure(
        "dead", "Men lost", lost, died, lost < died,
        f"Your armies lost {lost:,} men. {caveat}In the real war about {died:,} of the country's "
        f"soldiers died; historians' figures run from {low:,} to {high:,}. {larger} "
        f"In the real war, {real['civilian_text']}")


def _hunger(state: GameState, country: str, real: dict) -> dict:
    nation = state.countries[country]
    level, really = (_hunger_level(country, nation.dead_civilian),
                     _hunger_level(country, real["hunger_dead"]))
    sentence = f"Your people {_HUNGER[level]}."
    if level:
        months = "1 month" if nation.hunger_months == 1 else f"{nation.hunger_months} months"
        sentence += (f" Food was short for {months}, and hunger and the illnesses it brings "
                     f"killed about {nation.dead_civilian:,} people.")
    return _measure("hunger", "Hunger at home", level, really, level < really,
                    f"{sentence} In the real war, {real['hunger_text']}")


def _hunger_level(country: str, dead: int) -> int:
    """0 for no hunger, to 4 for famine, by how many in each thousand it killed. The
    same measure serves the game, where all civilian dead die of hunger, and history."""
    if not dead:
        return 0
    people = load_json("countries.json")["countries"][country]["population_thousands"]
    return 1 + sum(dead / people >= level
                   for level in load_rules()["judgement"]["hunger_levels"])


def _territory(state: GameState, country: str, real: dict) -> dict:
    """Whoever holds a city at the end counts as having it, treaty or no treaty."""
    before = _cities_in_1914(country)
    now = sum(city.controller == country for city in state.cities.values())
    yours, really = now - before, len(real["cities_gained"]) - len(real["cities_lost"])
    return _measure(
        "territory", "Cities held, compared with 1914", yours, really, yours > really,
        f"On the map of this game, your country held {before} cities in 1914 and {now} at the end. "
        f"In the real war, {real['territory_text']}")


def _cities_in_1914(country: str) -> int:
    return sum(city["owner"] == country for city in load_json("cities.json")["cities"])


def _government(state: GameState, country: str, real: dict) -> dict:
    survived, really = (state.countries[country].government == "original",
                        real["government_survived"])
    if survived:
        sentence = ("The government that led your country into these years was still there "
                    "at the end.")
    else:
        sentence = "Your government was overthrown by its own people."
        if really:
            sentence += " The real one was not, and no government can do worse than that."
    return _measure("government", "The government", survived, really, survived and not really,
                    f"{sentence} In the real war, {real['government_text']}")


def _summarize(state: GameState, measures: list[dict]) -> str:
    year, month = state.date.split("-")
    date = f"{month_name[int(month)]} {year}"
    parts = [{
        "peace_1914": "The great powers stepped back in the summer of 1914, and the great war "
                      "did not come.",
        "general_peace": f"The fighting ended everywhere in {date}.",
        "armistice_1918": f"The game ended with the armistice of {date}.",
        "player_stopped": f"You stopped in {date}, with your country out of the war.",
    }[state.ending]]
    better, worse, same = [], [], []
    for m in measures:
        went_better, went_worse, went_the_same = _SUMMARY[m["key"]]
        if m["better"]:
            better.append(went_better)
        elif m["yours"] == m["real"]:
            same.append(went_the_same)
        else:
            worse.append(went_worse)
    for opening, phrases in (("Better than", better), ("Worse than", worse), ("The same as", same)):
        if phrases:
            parts.append(f"{opening} in the real war: {', '.join(phrases)}.")
    return " ".join(parts)


def _rank_value(country: str, dead: dict, hunger: dict, territory: dict,
                government: dict) -> float:
    """Each of the first three is worth its weight at most, for better or worse. The
    weights must let half the dead and a standing government outrank any conquest."""
    weights = load_rules()["judgement"]["weights"]
    value = (weights["dead"] * max(1 - dead["yours"] / dead["real"], -1)
             + weights["hunger"] * (hunger["real"] - hunger["yours"]) / (len(_HUNGER) - 1)
             + weights["territory"] * min(max(
                 (territory["yours"] - territory["real"]) / _cities_in_1914(country), -1), 1))
    if not government["yours"]:
        value -= weights["government_fell"]
        if government["real"]:
            value -= weights["only_yours_fell"]
    return value

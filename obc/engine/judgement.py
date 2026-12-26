"""The judgement at the end: the player's nation beside what really happened to it.

The real figures are in outcomes.json, the weights in rules.json -> judgement.
The player hears of all this only when the game is over.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from obc.engine.content import load_json, load_rules
from obc.engine.dates import month_in_words
from obc.engine.state import GameState

_HUNGER = [  # each level as a value, and as what "your people" did
    ("Always enough to eat", "always had enough to eat"),
    ("Short of food at times", "went short of food at times"),
    ("Short of food, the weakest suffering most",
     "went short of food, and the weakest suffered most"),
    ("Severe hunger", "suffered severe hunger"),
    ("Famine", "suffered a famine"),
]
# The game tells of the genocide only as real history. The player's own figures must not
# seem to say that no one was murdered.
_GENOCIDE_SINCE = "1915-08"
_NOT_COUNTED = ("This figure does not count the Armenians and other Christians whom the government "
                "deported and killed. The game gives you no order that could have caused or "
                "prevented it.")


@dataclass
class Verdict:
    country: str
    # "dead", "hunger", "territory" and "government", in that order. Each has "key",
    # "label", "yours", "real", "better" (than in the real war; False if the same),
    # "yours_text" and "real_text" (the values as a reader would put them) and
    # "sentence". The values: men lost; hunger from 0 to 4; cities held, more or
    # fewer than in 1914; whether the government survived.
    measures: list[dict]
    how_it_fought: str | None  # beside those it fought with; None if there is nothing to say
    summary: str
    rank_value: float  # hidden, for comparing games later; never shown


def judge(state: GameState, country: str) -> Verdict:
    """What the country's war came to. Only once the game has ended."""
    if state.phase != "ended":
        raise ValueError("there is no verdict before the game has ended")
    real = load_json("outcomes.json")["countries"][country]
    measures = [_dead(state, country, real), _hunger(state, country, real),
                _territory(state, country, real), _government(state, country, real)]
    return Verdict(country, measures, _how_it_fought(state, country), _summarize(state, country, measures),
                   _rank_value(country, *measures))


def record_month(state: GameState) -> None:
    """Note what the player's country has done in this month. To be called when the month's
    fighting is over, before the losses of the next are counted from here."""
    enemies = state.countries[state.player].enemies_this_month
    state.months_of_war.append({
        "at_war": bool(enemies),
        "attacked": any(event.kind == "battle" and event.turn == state.turn
                        and event.data["attacker"] == state.player for event in state.events),
        "beside": {other.id: other.dead_military - other.dead_military_at_month_start
                   for other in state.countries.values()
                   if other.id not in enemies | {state.player}
                   and other.enemies_this_month & enemies}})


def _how_it_fought(state: GameState, country: str) -> str | None:
    """How often the country's armies attacked while it was at war, and what those who fought
    beside it lost. It describes and does not judge."""
    months = state.months_of_war
    # A game saved before this was recorded has gaps, of which nothing true can be said.
    if state.ending == "peace_1914" or country != state.player or len(months) != state.turn:
        return None
    at_war = sum(month["at_war"] for month in months)
    attacked = sum(month["attacked"] for month in months)
    if not at_war:
        return f"Your country was not at war in any of the {_months(len(months))} of this game."
    if at_war == 1:
        text = ("Your country was at war for 1 month, and its armies "
                f"{'attacked' if attacked else 'made no attack'}.")
    else:
        how_often = ("made no attack in the" if not attacked
                     else "attacked in every one of the" if attacked == at_war
                     else f"attacked in {attacked} of the")
        text = f"Your armies {how_often} {at_war} months your country was at war."

    beside = Counter()
    for month in months:
        beside.update(month["beside"])
    own = _about(state.countries[country].dead_military)
    if not beside:
        return f"{text} No other country fought beside it. It lost {own}."
    [(most, its_dead)] = beside.most_common(1)
    name = state.countries[most].in_text()
    if len(beside) == 1:
        others = f"{name}, fighting beside you, lost {_about(its_dead)}"
    else:
        others = f"the countries fighting beside you lost {_about(beside.total())}"
        if its_dead:
            others += f", {name} the most with {_about(its_dead).removesuffix(' men')}"
    return f"{text} In that time {others}; your own country lost {own}."


def _months(count: int) -> str:
    return "1 month" if count == 1 else f"{count} months"


def _about(men: int) -> str:
    if not men:
        return "no men"
    rounded = round(men, -3)
    return (f"about {rounded / 1_000_000:.1f} million men" if rounded >= 1_000_000
            else f"about {rounded:,} men")


def _measure(key: str, label: str, yours: int, real: int, better: bool,
             in_words: Callable[[int], str], sentence: str) -> dict:
    return {"key": key, "label": label, "yours": yours, "real": real, "better": better,
            "yours_text": in_words(yours), "real_text": in_words(real), "sentence": sentence}


def _dead(state: GameState, country: str, real: dict) -> dict:
    lost, died = state.countries[country].dead_military, real["military_dead"]
    low, high = real["military_range"]
    caveat = ("That counts some who in reality would have been wounded or captured, not killed. "
              if lost else "")
    larger = ("The two numbers are the same." if lost == died
              else "Your number is larger." if lost > died else "The real number is larger.")
    return _measure(
        "dead", "Men lost", lost, died, lost < died, "{:,}".format,
        f"Your armies lost {lost:,} men. {caveat}In the real war about {died:,} of the country's "
        f"soldiers died; historians' figures run from {low:,} to {high:,}. {larger} "
        f"In the real war, {real['civilian_text']}")


def _hunger(state: GameState, country: str, real: dict) -> dict:
    nation = state.countries[country]
    level, really = (_hunger_level(country, nation.dead_civilian),
                     _hunger_level(country, real["hunger_dead"]))
    sentence = f"Your people {_HUNGER[level][1]}."
    if level:
        sentence += (f" Food was short for {_months(nation.hunger_months)}, and hunger and the illnesses it brings "
                     f"killed about {nation.dead_civilian:,} people.")
    if country == "ottoman" and state.ending != "peace_1914" and state.date >= _GENOCIDE_SINCE:
        sentence += f" {_NOT_COUNTED}"
    return _measure("hunger", "Hunger at home", level, really, level < really,
                    lambda value: _HUNGER[value][0],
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
        _cities_against_1914,
        f"On the map of this game, your country held {before} cities in 1914 and {now} at the end. "
        f"In the real war, {real['territory_text']}")


def _cities_against_1914(change: int) -> str:
    if not change:
        return "As many as in 1914"
    return f"{abs(change)} {'more' if change > 0 else 'fewer'}"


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
            sentence += " The real one was not."
    return _measure("government", "The government", survived, really, survived and not really,
                    lambda stood: "Survived" if stood else "Did not survive",
                    f"{sentence} In the real war, {real['government_text']}")


def _summarize(state: GameState, country: str, measures: list[dict]) -> str:
    """Only the dead and the hunger are called better or worse than in the real war. The
    cities held and the government's fate are told without a grade."""
    date = month_in_words(state.date)
    parts = [{
        "peace_1914": "The great powers stepped back in the summer of 1914, and the great war "
                      "did not come.",
        "general_peace": f"The fighting ended everywhere in {date}.",
        "armistice_1918": f"The game ended with the armistice of {date}.",
        "player_stopped": f"You stopped in {date}, with your country out of the war.",
    }[state.ending]]
    dead, hunger, territory, government = measures
    death_toll = _hunger_toll(state, country) if hunger["yours"] == hunger["real"] else ""
    phrases_of = [(dead, _by_sign(dead["yours"] - dead["real"], "fewer men were lost",
                                  "as many men were lost", "more men were lost"))]
    if not death_toll:  # else the hunger gets a sentence of its own
        phrases_of.append((hunger, _by_sign(
            hunger["yours"] - hunger["real"], "people went less hungry", "people went as hungry",
            "people went hungrier")))
    better, worse, same = [], [], []
    for m, phrase in phrases_of:
        (better if m["better"] else same if m["yours"] == m["real"] else worse).append(phrase)
    for opening, phrases in (("Better than", better), ("Worse than", worse), ("The same as", same)):
        if phrases:
            parts.append(f"{opening} in the real war: {', '.join(phrases)}.")
    if death_toll:
        parts.append(death_toll)
    cities = _by_sign(territory["yours"] - territory["real"], "fewer cities than",
                      "as many cities as", "more cities than")
    parts.append(f"At the end your country held {cities} the real one did, and your government "
                 f"{'survived' if government['yours'] else 'had fallen'}.")
    return " ".join(parts)


def _by_sign(difference: int, below: str, same: str, above: str) -> str:
    return below if difference < 0 else above if difference else same


def _hunger_toll(state: GameState, country: str) -> str:
    """What to say if hunger killed clearly more or fewer people than in reality, though
    the level is the same; "" if the numbers are close."""
    real = load_json("outcomes.json")["countries"][country]["hunger_dead"]
    difference = state.countries[country].dead_civilian - real
    if abs(difference) <= load_rules()["judgement"]["same_hunger_margin"] * real:
        return ""
    return ("People went about as hungry as in the real war, though "
            f"{'more' if difference > 0 else 'fewer'} of them died of it.")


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

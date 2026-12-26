import pytest

from obc.engine.actions import Attack, Stop, apply_action
from obc.engine.content import build_start_state, load_json, load_rules
from obc.engine.diplomacy import start_war
from obc.engine.judgement import judge, record_month
from obc.engine.turn import end_turn
from tests.helpers import tiny_state, war_start

OUTCOMES = load_json("outcomes.json")["countries"]
POWERS = list(OUTCOMES)


def ended(player="germany", ending="armistice_1918", date="1918-11"):
    state = build_start_state(player, 1)
    state.phase, state.ending, state.date = "ended", ending, date
    return state


def like_history(country):
    """An ending that repeats what really happened to the country."""
    state, real = ended(country), OUTCOMES[country]
    nation = state.countries[country]
    nation.dead_military = real["military_dead"]
    nation.government = "original" if real["government_survived"] else "successor"
    nation.dead_civilian, nation.hunger_months = real["hunger_dead"], 30
    for city in real["cities_lost"]:
        state.cities[city].controller = "serbia"
    for city in real["cities_gained"]:
        state.cities[city].controller = country
    return state


def starve(nation, index):
    """Give the country the hunger of this level."""
    people = load_json("countries.json")["countries"][nation.id]["population_thousands"]
    nation.hunger_months = 10 if index else 0
    per_thousand = [0, 0, *load_rules()["judgement"]["hunger_levels"]][index]
    nation.dead_civilian = round(per_thousand * people) or min(index, 1)


def measure(verdict, key):
    return next(m for m in verdict.measures if m["key"] == key)


def all_text(verdict):
    return " ".join([verdict.summary, *(m["label"] + " " + m["sentence"]
                                        for m in verdict.measures)])


def test_outcomes_content_valid():
    build_start_state("germany", 1)  # the loader checks countries, ranges and cities
    assert all(len(real["sources"]) >= 3 for real in OUTCOMES.values())
    assert {c for c, real in OUTCOMES.items() if not real["government_survived"]} == {
        "germany", "austria", "russia", "ottoman"}


@pytest.mark.parametrize("country", POWERS)
def test_real_hunger_deaths_are_chosen_alike_and_told_to_the_player(country):
    """The middle of what historians have estimated, for every country."""
    real = OUTCOMES[country]
    assert abs(real["hunger_dead"] - sum(real["hunger_range"]) / 2) <= 5_000
    assert f"{real['hunger_dead']:,}" in real["hunger_text"]
    assert f"{real['civilian_dead']:,}" in real["civilian_text"]
    assert real["civilian_dead"] >= real["hunger_dead"]


def test_real_hunger_was_worst_in_the_central_powers():
    level = {c: measure(judge(ended(c), c), "hunger")["real"] for c in POWERS}
    assert level["ottoman"] == 4
    assert level["germany"] == level["austria"] == 3 > max(
        level["france"], level["britain"], level["russia"])
    assert level["italy"] == 3  # its extra deaths, per head, were as many as Austria-Hungary's


def test_british_dead_are_those_of_the_united_kingdom_only():
    low, high = OUTCOMES["britain"]["military_range"]
    assert high <= 750_000
    assert "empire" in OUTCOMES["britain"]["civilian_text"]


def test_what_one_power_gained_another_lost():
    lost = {city for real in OUTCOMES.values() for city in real["cities_lost"]}
    for real in OUTCOMES.values():
        assert set(real["cities_gained"]) <= lost


@pytest.mark.parametrize("country", POWERS)
def test_repeating_history_is_neither_better_nor_worse(country):
    verdict = judge(like_history(country), country)
    assert [m["key"] for m in verdict.measures] == ["dead", "hunger", "territory", "government"]
    for m in verdict.measures:
        assert set(m) == {"key", "label", "yours", "real", "better", "yours_text",
                          "real_text", "sentence"}
        assert m["yours"] == m["real"] and m["better"] is False
    assert "Better" not in verdict.summary and "Worse" not in verdict.summary


def test_men_lost_are_compared_in_plain_words():
    state = ended()
    state.countries["germany"].dead_military = 1_000_000
    fewer = measure(judge(state, "germany"), "dead")
    assert fewer["better"] and "1,000,000" in fewer["sentence"] and "2,037,000" in fewer["sentence"]
    assert "The real number is larger" in fewer["sentence"]
    state.countries["germany"].dead_military = 3_000_000
    more = measure(judge(state, "germany"), "dead")
    assert not more["better"] and "Your number is larger" in more["sentence"]


def test_hunger_grows_with_the_dead():
    state = ended()
    germany = state.countries["germany"]
    seen = []
    for index in range(5):
        starve(germany, index)
        seen.append(measure(judge(state, "germany"), "hunger"))
    assert [m["yours"] for m in seen] == [0, 1, 2, 3, 4]
    assert [m["better"] for m in seen] == [True, True, True, False, False]


def test_the_values_are_put_as_a_reader_would():
    state = ended()
    state.countries["germany"].dead_military = 1_398_000
    def row(key):
        m = measure(judge(state, "germany"), key)
        return m["yours_text"], m["real_text"]
    assert row("dead") == ("1,398,000", "2,037,000")
    assert row("territory") == ("As many as in 1914", "4 fewer")
    assert row("government") == ("Survived", "Did not survive")
    seen = []
    for index in range(5):
        starve(state.countries["germany"], index)
        seen.append(row("hunger")[0])
    assert seen == ["Always enough to eat", "Short of food at times",
                    "Short of food, the weakest suffering most", "Severe hunger", "Famine"]


@pytest.mark.parametrize("dead, says", [
    (530_000, "The same as in the real war: people went as hungry."),
    (570_000, "The same as in the real war: people went as hungry."),
    (750_400, "People went about as hungry as in the real war, though more of them died of it."),
    (445_000, None),  # a lower level: less hungry
])
def test_hunger_is_called_the_same_only_if_as_many_died_of_it(dead, says):
    state = ended()
    state.countries["germany"].dead_civilian = dead
    summary = judge(state, "germany").summary
    if says:
        assert says in summary
    else:
        assert "people went less hungry" in summary
    assert ("as hungry" in summary) == bool(says)


def test_hunger_that_killed_clearly_fewer_says_so():
    state = ended("austria")  # really 467,000, of 52,000,000
    state.countries["austria"].dead_civilian = 400_000
    verdict = judge(state, "austria")
    assert measure(verdict, "hunger")["yours"] == measure(verdict, "hunger")["real"]
    assert "though fewer of them died of it" in verdict.summary


@pytest.mark.parametrize("country, change, says", [
    ("germany", -1, "Better than in the real war: fewer men were lost, people went less hungry, "
                    "the country lost fewer cities"),
    ("germany", 0, "the country held as many cities as in 1914"),
    ("germany", 2, "the country gained cities"),
    ("germany", -4, "The same as in the real war: the country lost as many cities"),
    ("germany", -5, "Worse than in the real war: the country lost more cities"),
    ("france", -1, "Worse than in the real war: the country lost cities"),
    ("france", 0, "Worse than in the real war: the country held no more cities than in 1914"),
    ("france", 1, "Worse than in the real war: the country gained fewer cities"),
    ("france", 5, "the country gained as many cities"),
    ("france", 6, "the country gained more cities"),
])
def test_the_summary_agrees_with_the_cities_held(country, change, says):
    state = ended(country)
    from_, to = (country, "serbia") if change < 0 else ("russia", country)
    moved = [c for c in state.cities.values() if c.owner == from_][:abs(change)]
    for city in moved:
        city.controller = to
    verdict = judge(state, country)
    assert measure(verdict, "territory")["yours"] == change
    assert says in verdict.summary


def test_the_summary_says_what_became_of_a_government_as_in_reality():
    assert judge(like_history("germany"), "germany").summary.endswith("the government fell.")
    assert judge(like_history("france"), "france").summary.endswith("the government survived.")


def test_territory_is_what_the_country_holds_against_1914():
    state = ended("france")
    state.cities["metz"].controller = "france"
    state.cities["lille"].controller = state.cities["lyon"].controller = "germany"
    land = measure(judge(state, "france"), "territory")
    assert (land["yours"], land["real"]) == (-1, 5)
    assert "13 cities in 1914 and 12 at the end" in land["sentence"]
    # A ceded city has a new owner, but it was still the country's in 1914.
    state.cities["lille"].owner = "germany"
    assert measure(judge(state, "france"), "territory")["yours"] == -1


@pytest.mark.parametrize("country", POWERS)
def test_a_fallen_government_counts_heavily(country):
    state = ended(country)
    stood = judge(state, country)
    state.countries[country].government = "successor"
    fell = judge(state, country)
    weights = load_rules()["judgement"]["weights"]
    # More than all that land and hunger together can make up for.
    assert stood.rank_value - fell.rank_value > 2 * weights["territory"] + weights["hunger"]
    assert not measure(fell, "government")["better"]
    assert measure(stood, "government")["better"] is not OUTCOMES[country]["government_survived"]


def test_losing_a_government_that_really_survived_is_the_worst():
    def cost(country):
        state = ended(country)
        stood = judge(state, country).rank_value
        state.countries[country].government = "successor"
        return stood - judge(state, country).rank_value
    assert cost("britain") > cost("germany")


@pytest.mark.parametrize("country", POWERS)
def test_ruinous_victory_ranks_below_early_compromise(country):
    ruin = ended(country)
    winner = ruin.countries[country]
    winner.dead_military = OUTCOMES[country]["military_dead"]
    winner.government = "successor"
    for city in ruin.cities.values():
        city.controller = country  # it won everything there was to win

    compromise = ended(country, "general_peace", "1916-06")
    nation = compromise.countries[country]
    nation.dead_military = OUTCOMES[country]["military_dead"] // 2
    nation.dead_civilian, nation.hunger_months = OUTCOMES[country]["hunger_dead"], 30
    given_up = next(c for c in compromise.cities.values() if c.owner == country and not c.capital)
    given_up.controller = given_up.owner = "serbia"

    assert judge(ruin, country).rank_value < judge(compromise, country).rank_value


@pytest.mark.parametrize("country", POWERS)
@pytest.mark.parametrize("ending", ["peace_1914", "general_peace", "armistice_1918",
                                    "player_stopped"])
def test_verdict_has_no_score_word(country, ending):
    v = judge(ended(country, ending), country)
    for word in ("score", "victory", "defeat", "you won", "you lost", "rank", "points"):
        assert word not in all_text(v).lower()


@pytest.mark.parametrize("country", POWERS)
def test_real_history_is_labelled(country):
    for m in judge(ended(country), country).measures:
        assert "In the real war" in m["sentence"]


def test_the_armenian_genocide_is_named():
    assert "genocide" in measure(judge(ended("ottoman"), "ottoman"), "dead")["sentence"]


def test_no_verdict_before_the_end_and_judging_changes_nothing():
    with pytest.raises(ValueError):
        judge(build_start_state("germany", 1), "germany")
    state = ended()
    before = state.to_dict()
    judge(state, "germany")
    assert state.to_dict() == before


# How the country fought


def fought(*months, player="britain", dead=0, ending="armistice_1918"):
    """A game that has ended after these months, each (attacked, {beside: men lost}) or None
    for a month of peace; and what is said of them."""
    state = ended(player, ending)
    state.turn = len(months)
    state.months_of_war = [
        {"at_war": month is not None, "attacked": bool(month and month[0]),
         "beside": month[1] if month else {}} for month in months]
    state.countries[player].dead_military = dead
    return judge(state, player).how_it_fought


def test_how_the_country_fought_beside_one_other():
    assert fought(*[(True, {"france": 100_000})] * 3, *[(False, {"france": 200_000})] * 8,
                  dead=40_000) == (
        "Your armies attacked in 3 of the 11 months your country was at war. In that time "
        "France, fighting beside you, lost about 1.9 million men; your own country lost about "
        "40,000 men.")


def test_how_the_country_fought_beside_several():
    text = fought((False, {"ottoman": 900_000, "austria": 412_400}),
                  (False, {"ottoman": 100_000}), player="germany")
    assert text == (
        "Your armies made no attack in the 2 months your country was at war. In that time the "
        "countries fighting beside you lost about 1.4 million men, the Ottoman Empire the most "
        "with about 1.0 million men; your own country lost no men.")


def test_how_a_country_fought_alone():
    assert fought((True, {}), (True, {}), dead=12_000) == (
        "Your armies attacked in every one of the 2 months your country was at war. No other "
        "country fought beside it. It lost about 12,000 men.")


def test_a_country_that_left_the_war_is_told_only_of_its_own_part():
    text = fought((True, {"france": 5_000}), None, None, dead=3_000, ending="player_stopped")
    assert text.startswith("Your country was at war for 1 month, and its armies attacked. ")
    assert "France, fighting beside you, lost about 5,000 men" in text


def test_a_country_that_never_fought():
    assert fought(None, None, None) == (
        "Your country was not at war in any of the 3 months of this game.")


def test_nothing_is_said_of_a_peace_of_1914_or_of_an_older_saved_game():
    assert fought(ending="peace_1914") is None
    state = ended("britain")
    state.turn = 52
    assert judge(state, "britain").how_it_fought is None


def test_the_months_of_war_are_recorded_as_they_are_played():
    """Germany and Austria-Hungary against France. Germany attacks in the first month and
    stops fighting in the second; the player then ends the game in the third."""
    state = tiny_state(["pppp"], ["GGFF"], [("g", "germany", 1, 0), ("f", "france", 2, 0)],
                       cities=[("a", 0, 0), ("b", 3, 0)])
    start_war(state, "germany", "france")
    start_war(state, "austria", "france")
    apply_action(state, "germany", Attack("g", state.units["f"].hex, "probe"))
    record_month(state)
    lost = state.countries["germany"].dead_military
    assert state.months_of_war == [{"at_war": True, "attacked": True, "beside": {"austria": 0}}]
    state.turn = 2
    state.stop_fighting("germany", "france")
    record_month(state)
    assert state.months_of_war[1] == {"at_war": True, "attacked": False, "beside": {"austria": 0}}
    state.turn = 3
    state.countries["germany"].enemies_this_month = set()
    apply_action(state, "germany", Stop())
    assert state.months_of_war[2] == {"at_war": False, "attacked": False, "beside": {}}
    assert len(state.months_of_war) == state.turn and lost


def test_a_month_that_ends_is_recorded_with_the_losses_of_that_month_alone():
    state = war_start("britain", 1)
    state.date, state.turn = "1914-08", 1
    start_war(state, "britain", "germany")
    start_war(state, "france", "germany")
    state.countries["france"].dead_military = 7_000
    end_turn(state, lambda state, country: None)
    end_turn(state, lambda state, country: None)
    first, second = state.months_of_war
    assert first["at_war"] and second["at_war"] and not first["attacked"]
    assert (first["beside"]["france"], second["beside"]["france"]) == (7_000, 0)

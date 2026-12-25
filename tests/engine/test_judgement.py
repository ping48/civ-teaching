import pytest

from obc.engine.content import build_start_state, load_json, load_rules
from obc.engine.judgement import judge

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
    countries = load_json("countries.json")["countries"]
    owners = {c["id"]: c["owner"] for c in load_json("cities.json")["cities"]}
    assert set(OUTCOMES) == {c for c, entry in countries.items() if entry["playable"]}
    for country, real in OUTCOMES.items():
        assert real["review"] in ("unreviewed", "checked") and len(real["sources"]) >= 3
        for key in ("military", "civilian", "hunger"):
            low, high = real[f"{key}_range"]
            assert low <= real[f"{key}_dead"] <= high
        assert all(owners[c] == country for c in real["cities_lost"])
        assert all(owners[c] != country for c in real["cities_gained"])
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
        assert set(m) == {"key", "label", "yours", "real", "better", "sentence"}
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
    assert "score" not in (v.summary + " ".join(m["sentence"] for m in v.measures)).lower()
    for word in ("victory", "defeat", "you won", "you lost", "rank", "points"):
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

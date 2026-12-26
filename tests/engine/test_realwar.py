"""The texts on what really happened, and the comparison of a game with them."""

import json
import re

import pytest

from obc.bots.bot import respond_to_proposal, take_bot_turn
from obc.bots.script import SIDES
from obc.engine import diplomacy, realwar
from obc.engine.content import DATA_DIR, load_json
from obc.engine.letters import letters_of, people
from obc.engine.state import Event, GameState
from obc.engine.turn import end_turn, new_game
from tests.helpers import POWERS, war_start
from tools.replay_report import august_1914

STEPS = [step["id"] for step in load_json("crisis.json")["steps"]]
MONTHS = realwar.months()
PROLOGUE = load_json("realwar/prologue.json")
ENDING = load_json("realwar/ending.json")
FILES = {"prologue": PROLOGUE, "ending": ENDING,
         **{date: load_json(f"realwar/{date}.json") for date in MONTHS}}
COUNTRIES = load_json("countries.json")["countries"]
CITIES = {city["id"]: city for city in load_json("cities.json")["cities"]}
WITH_FACTS = ["prologue", *MONTHS]


def sentences(text: str) -> int:
    """How many sentences, by a full stop, question mark or bracket before a capital."""
    for abbreviation in ("U.S.", "a.m.", "p.m.", "St."):
        text = text.replace(abbreviation, abbreviation.replace(".", ""))
    ends = [i for i, letter in enumerate(text) if letter in ".?!"
            and (i + 1 == len(text) or text[i + 1] == " ")]
    return len(ends)


# The texts


def test_every_month_and_prologue_present_with_all_seven_countries():
    assert len(MONTHS) == 52
    assert set(PROLOGUE["steps"]) == set(STEPS)
    for step in PROLOGUE["steps"].values():
        assert set(step["by_country"]) == set(POWERS)
    assert set(ENDING["war"]["by_country"]) == set(POWERS)
    for date in MONTHS:
        assert set(FILES[date]["by_country"]) == set(POWERS), date
        assert FILES[date]["date"] == date


@pytest.mark.parametrize("date", MONTHS)
def test_text_lengths_and_review_fields(date):
    entry = FILES[date]
    assert 2 <= sentences(entry["general"]["summary"]) <= 3, entry["general"]["summary"]
    assert 3 <= sentences(entry["general"]["why"]) <= 6, entry["general"]["why"]
    for country, text in entry["by_country"].items():
        assert set(text) == {"summary", "why"}
        assert 1 <= sentences(text["summary"]) <= 2, (country, text["summary"])
        assert 1 <= sentences(text["why"]) <= 5, (country, text["why"])
    for note in entry["atrocity_notes"]:
        assert set(note) - {"genocide"} == {"countries", "text"} and note["text"].endswith(".")
        assert note["countries"] and set(note["countries"]) <= set(COUNTRIES)


@pytest.mark.parametrize("name", FILES)
def test_every_file_is_reviewed_or_says_that_it_is_not_and_has_sources(name):
    assert FILES[name]["review"] in ("unreviewed", "checked")
    assert len(FILES[name]["sources"]) >= 2
    for source in FILES[name]["sources"]:
        assert set(source) == {"title", "url", "seen", "for"}
        assert source["seen"] in ("page read", "passages read", "search summary only")
        assert source["title"] and source["for"] and source["url"].startswith("https://")


@pytest.mark.parametrize("name", WITH_FACTS)
def test_facts_reference_real_ids(name):
    facts = FILES[name]["facts"]
    for key in ("belligerents", "truces", "governments_fallen"):
        assert set(facts[key]) <= set(COUNTRIES) and len(set(facts[key])) == len(facts[key])
    assert set(facts["controllers"]) == set(PROLOGUE["facts"]["controllers"]) <= set(CITIES)
    assert len(facts["controllers"]) >= 25
    assert set(facts["controllers"].values()) <= {*COUNTRIES, None}
    assert facts["us_at_war"] == ("usa" in facts["belligerents"])
    for key, reason in FILES[name]["because"].items():
        kind, about = key.split(":")
        assert about in (CITIES if kind == "city" else COUNTRIES)
        assert kind in ("city", "war", "fighting", "government")
        assert not reason.endswith(".") and not reason.startswith("because")


def test_a_change_in_the_facts_comes_with_its_reason():
    def standing(facts):
        return ({f"war:{c}": c in facts["belligerents"] for c in COUNTRIES}
                | {f"government:{c}": c in facts["governments_fallen"] for c in POWERS}
                | {f"city:{c}": holder for c, holder in facts["controllers"].items()})

    for before, after in zip(WITH_FACTS, WITH_FACTS[1:]):
        was, now = standing(FILES[before]["facts"]), standing(FILES[after]["facts"])
        changed = {key for key in now if now[key] not in (was[key], None)}
        assert changed <= set(FILES[after]["because"]), after


def test_there_is_always_a_reason_why_a_city_was_held():
    given = set()
    for name in WITH_FACTS:
        given |= set(FILES[name]["because"])
        held = {f"city:{c}" for c, holder in FILES[name]["facts"]["controllers"].items() if holder}
        assert held <= given, name


def test_facts_agree_with_scripts():
    """A country whose script joins the war in a month is in it from that month on."""
    for country in POWERS:
        months = load_json(f"scripts/{country}.json")["months"]
        for date, intents in months.items():
            for intent in intents:
                if intent["kind"] == "join_war":
                    assert country in FILES[date]["facts"]["belligerents"], (country, date)
                    earlier = MONTHS[:MONTHS.index(date)]
                    assert intent["side"] in SIDES
                    if date == min(d for d, i in months.items()
                                   if any(x["kind"] == "join_war" for x in i)):
                        assert not any(country in FILES[d]["facts"]["belligerents"]
                                       for d in earlier), (country, date)


def test_atrocity_terms_absent_from_decisions_scripts_and_rules():
    # Letters are another matter, and outcomes.json is real history: the ending shows it
    # as what happened in the real war.
    files = [path for path in DATA_DIR.rglob("*.json")
             if path.parent.name not in ("realwar", "letters") and path.name != "outcomes.json"]
    assert {"decisions.json", "rules.json", "crisis.json", "russia.json"} <= {p.name for p in files}
    for path in files:
        text = path.read_text(encoding="utf-8").lower()
        for word in ("genocide", "massacre", "deportation"):
            assert word not in text, (path.name, word)


def test_no_letter_points_to_a_month_after_its_own():
    """That would tell the player what is still to come."""
    for person in people().values():
        for letter in letters_of(person):
            if letter.get("see_realwar"):
                assert MONTHS[0] <= letter["see_realwar"] <= letter["earliest"], letter["id"]


# What a reader is given


def test_a_reader_gets_the_world_and_the_own_country():
    entry = FILES["1914-08"]
    account = realwar.realwar_for("1914-08", "france")
    assert account["label"] == "August 1914"
    assert account["general"] == entry["general"] and account["yours"] == entry["by_country"]["france"]


@pytest.mark.parametrize("date", MONTHS)
def test_every_atrocity_of_the_month_reaches_every_reader(date):
    texts = [note["text"] for note in FILES[date]["atrocity_notes"]]
    for country in POWERS:
        assert realwar.realwar_for(date, country)["atrocity_notes"] == texts


def test_the_genocide_is_named_in_every_month_that_tells_of_it():
    """A note that tells of the killing or deportation of Armenians, Assyrians or Ottoman
    Greeks as a part of it says so in the data, and no such note may be left unmarked."""
    of_it = re.compile("Armenian|Assyrian|Greeks|Greek communities")
    marked = set()
    for date in MONTHS:
        notes = FILES[date]["atrocity_notes"]
        for note in notes:
            if "ottoman" in note["countries"] and of_it.search(note["text"]):
                assert note.get("genocide") is True, (date, note["text"])
        texts = [note["text"] for note in notes if note.get("genocide")]
        if texts:
            marked.add(date)
            open_texts = [*texts, FILES[date]["general"]["summary"],
                          FILES[date]["by_country"]["ottoman"]["summary"]]
            assert any("genocide" in text for text in open_texts), date
    height = {date for date in MONTHS if "1915-02" <= date <= "1916-09"}
    assert marked >= height
    assert marked >= {"1916-12", "1917-01", "1917-03", "1918-02", "1918-03", "1918-04",
                      "1918-05", "1918-07", "1918-09", "1918-10", "1918-11"}


def test_the_scale_of_the_genocide_is_given_in_the_open():
    for date in ("1915-04", "1915-05", "1915-06", "1915-07", "1915-08", "1916-07", "1918-11"):
        notes = " ".join(note["text"] for note in FILES[date]["atrocity_notes"])
        assert "600,000 and 1.5 million" in notes and "Ottoman" in notes, date
    assert "genocide" in ENDING["war"]["general"]["summary"]


def test_the_charge_of_rebellion_is_answered_where_it_is_made():
    """The headman repeats it to Salma in August 1915; the card and the month it leads to
    must both say what it was, and not under "Why?"."""
    [page] = [one for one in letters_of(people()["salma_nahhas"])
              if one["id"] == "salma_nahhas_road1"]
    assert "risen against the government" in page["text"]
    assert "There was no general rising of the Armenians." in page["reader_note"]
    notes = realwar.realwar_for(page["see_realwar"], "ottoman")["atrocity_notes"]
    assert any("accusing the Armenians of rebellion and of helping Russia" in note
               and "There was no general rising" in note
               and "outside Turkey say that this was a pretext" in note for note in notes)


def test_no_sentence_is_too_long_for_a_reader_of_fifteen():
    def texts(entry):
        if isinstance(entry, str):
            yield entry
        elif isinstance(entry, dict):
            for key, value in entry.items():
                if key not in ("sources", "facts"):
                    yield from texts(value)
        elif isinstance(entry, list):
            for value in entry:
                yield from texts(value)

    for name, file in FILES.items():
        for text in texts(file):
            for sentence in re.split(r"(?<=[.?!]) (?=[A-Z'])", text):
                assert len(sentence.split()) <= 40, (name, sentence)


def test_what_had_not_changed_until_the_last_weeks_is_not_explained_by_old_reasons():
    """At the end of October 1918 Austria-Hungary had asked for an armistice."""
    given = FILES["1918-10"]["because"]
    for country in ("germany", "austria"):
        assert {f"fighting:{country}", f"government:{country}"} <= set(given)


def test_whoever_was_in_the_war_has_a_reason_for_fighting_on():
    given = set()
    for name in WITH_FACTS:
        given |= set(FILES[name]["because"])
        facts = FILES[name]["facts"]
        fighting = set(facts["belligerents"]) - set(facts["truces"])
        assert {f"fighting:{country}" for country in fighting} <= given, name


def test_whom_an_atrocity_concerns_is_said_in_the_data():
    assert realwar.has_atrocity_concerning("1914-08", "germany")
    assert not realwar.has_atrocity_concerning("1914-08", "italy")
    assert not realwar.has_atrocity_concerning("1919-01", "germany")


def test_a_month_without_an_account_says_so():
    assert realwar.realwar_for("1919-01", "france") == {
        "label": "January 1919", "general": None, "yours": None, "atrocity_notes": []}


# What the real choice of each step was, in the words that would give it away.
GIVES_AWAY = {
    "blank_cheque": {
        "germany": ["support", "blank cheque"], "austria": ["berlin", "ask for"],
        "russia": ["warn", "too far"], "france": ["state visit"], "britain": ["all sides"],
        "italy": ["receive", "in return"], "ottoman": ["alliance"]},
    "ultimatum": {
        "germany": ["ultimatum", "keep out"], "austria": ["ultimatum", "48 hours"],
        "russia": ["prepare for war", "mobiliz"], "france": ["assured russia"],
        "britain": ["four powers", "conference"], "italy": ["not bound"],
        "ottoman": ["germany an alliance", "enver"]},
    "mobilization": {
        "germany": ["danger of war", "ultimatums"], "austria": ["declared war", "declare war"],
        "russia": ["general mobilization", "whole army", "begin early"], "france": ["kilometres"],
        "britain": ["fleet", "warned germany"], "italy": ["bargain"], "ottoman": ["draft", "treaty"]},
    "declarations": {
        "germany": ["belgium", "belgian"], "austria": ["stand by germany", "stood by germany"],
        "russia": ["abandon"], "france": ["general mobilization of france", "france mobilized"],
        "britain": ["belgium", "belgian"], "italy": ["neutral"], "ottoman": ["secret", "signed"]},
}


@pytest.mark.parametrize("country", POWERS)
def test_the_prologue_never_tells_ahead_of_its_step(country):
    """The step's own text is what had happened, and been said, before it."""
    state = new_game(country, 1)
    assert set(GIVES_AWAY) == set(STEPS)
    for number, step in enumerate(STEPS):
        state.crisis["step"] = number
        account = realwar.prologue_for(state, country)
        assert account["general"] == PROLOGUE["steps"][step]["general"]
        for phrase in GIVES_AWAY[step][country]:
            assert phrase not in json.dumps(account).lower(), (step, phrase)


def test_the_ending_tells_how_the_war_ended_or_how_it_had_begun():
    state = war_start("italy", 1)
    state.phase, state.ending = "ended", "armistice_1918"
    assert realwar.ending_for(state, "italy")["yours"] == ENDING["war"]["by_country"]["italy"]
    state.ending = "peace_1914"
    peace = realwar.ending_for(state, "italy")
    assert peace["yours"] is None and "1914" in peace["general"]["summary"]


@pytest.mark.parametrize("country", POWERS)
def test_in_the_first_month_the_player_reads_how_the_war_began(country):
    """And not what the month will bring, such as the choice about two German warships."""
    account = realwar.account_for(war_start(country, 1), country)
    assert account["month"] is None and account["label"].startswith("How the war began")
    assert account["general"] == PROLOGUE["closing"]["general"]
    assert account["yours"] == PROLOGUE["closing"]["by_country"][country]
    assert not re.search("Goeben|vodka|Tannenberg|Marne|1915|1918", json.dumps(account))


def test_an_account_is_of_the_last_month_that_is_over():
    state = war_start("italy", 1)
    state.date = "1915-03"
    account = realwar.account_for(state, "italy")
    assert (account["month"], account["label"]) == ("1915-02", "February 1915")
    assert realwar.months_over(state)[-1] == "1915-02"
    state.phase, state.ending = "ended", "player_stopped"
    assert realwar.account_for(state, "italy")["month"] == "1915-02"
    state.ending = "general_peace"
    account = realwar.account_for(state, "italy")
    assert (account["month"], account["label"]) == ("1915-03", ENDING["war"]["label"])
    state.ending = "peace_1914"
    assert realwar.account_for(state, "italy")["month"] is None


# Where the game differs


def as_it_was(date: str, player: str = "germany") -> GameState:
    """A game in which, as this month begins, everything stands as it really did."""
    state = august_1914(1)
    state.player, state.date = player, date
    before = MONTHS.index(date)
    facts = (FILES[MONTHS[before - 1]] if before else PROLOGUE)["facts"]
    for cid, nation in state.countries.items():
        nation.belligerent = cid in facts["belligerents"] and cid not in facts["truces"]
        nation.has_fought = cid in facts["belligerents"] or cid in facts["truces"]
        nation.at_war_with = {c for c in facts["belligerents"]
                              if nation.belligerent
                              and (c in realwar.CENTRAL) != (cid in realwar.CENTRAL)}
        nation.government = "successor" if cid in facts["governments_fallen"] else "original"
    for cid, holder in facts["controllers"].items():
        state.cities[cid].controller = holder
    return state


def test_a_game_that_stands_as_the_war_did_has_no_differences():
    for player in POWERS:
        for date in MONTHS:
            assert realwar.divergences(as_it_was(date, player), player) == [], date
    assert realwar.divergences(august_1914(1), "france") == []


def test_the_differences_of_a_real_game_are_true_of_it():
    """Fourteen months played by the computer: each city named is held by whom the text
    says, really was held by another, and those named are the ones that changed last."""
    before = diplomacy.set_responder(respond_to_proposal)
    try:
        state = august_1914(1)
        named = set()
        for _ in range(14):
            end_turn(state, take_bot_turn)
            facts = FILES[MONTHS[MONTHS.index(state.date) - 1]]["facts"]
            texts = realwar.divergences(state, "france")
            assert len(texts) <= 3
            by_name = {city.name: city for city in state.cities.values()}
            for text in texts:
                name = text.removeprefix("In your game ").split(" is in the hands of ")[0]
                city = by_name[name]  # the scripts bring everyone into the war on time
                holder = facts["controllers"][city.id]
                assert state.countries[city.controller].name in text
                assert state.countries[holder].name in text and city.controller != holder
                assert ", because " in text
                named.add(city.id)
    finally:
        diplomacy.set_responder(before)
    assert state.date == "1915-10"
    # Warsaw, lost in August 1915, has pushed out what differed in the first winter.
    assert "warsaw" in named and named & {"brussels", "antwerp", "reims", "ypres"}


def test_divergence_reported_when_italy_still_neutral_in_1916():
    state = as_it_was("1916-01")
    italy = state.countries["italy"]
    italy.belligerent = italy.has_fought = False
    italy.at_war_with = set()
    [text] = realwar.divergences(state, "germany")
    assert text.startswith("In your game Italy is still neutral. In reality it entered the war in "
                           "May 1915, because ")


def test_a_country_already_in_the_war_or_already_out_of_it_is_reported():
    state = as_it_was("1914-09")
    state.countries["italy"].belligerent = state.countries["italy"].has_fought = True
    state.countries["italy"].at_war_with = {"france"}
    state.countries["britain"].belligerent = False
    britain, italy = realwar.divergences(state, "britain")
    assert britain.startswith("In your game Britain has stopped fighting. In reality it was still "
                              "in the war at the end of August 1914, because ")
    assert italy.startswith("In your game Italy is already in the war. In reality it was still "
                            "neutral at the end of August 1914, because ")


def test_fighting_ones_real_allies_is_reported():
    state = as_it_was("1914-09")
    state.countries["russia"].at_war_with = {"france", "britain"}
    [text] = realwar.divergences(state, "france")
    assert text.startswith("In your game Russia is at war with Britain and France. In reality they "
                           "were on the same side, because ")


def test_a_government_that_fell_is_reported():
    state = as_it_was("1914-09")
    state.countries["russia"].government = "successor"
    [text] = realwar.divergences(state, "france")
    assert "revolution has overthrown the government of Russia" in text and ", because " in text


def test_a_city_counts_only_if_the_other_side_holds_it():
    state = as_it_was("1914-09")
    state.cities["paris"].controller = "germany"
    state.cities["warsaw"].controller = "austria"
    assert [text.split(" is ")[0] for text in realwar.divergences(state, "russia")] == [
        "In your game Warsaw", "In your game Paris"]  # the reader's own first
    state.cities["paris"].controller = "britain"
    assert len(realwar.divergences(state, "russia")) == 1


def test_wars_come_first_and_three_is_the_most():
    state = as_it_was("1914-09")
    for city in ("paris", "calais", "warsaw", "vilna"):
        state.cities[city].controller = "germany"
    state.countries["russia"].belligerent = False
    texts = realwar.divergences(state, "france")
    assert len(texts) == 3 and "Russia has stopped" in texts[0]
    assert not any(word in text for text in texts for word in ("should", "better", "worse"))


def test_a_game_is_compared_with_the_month_that_is_over():
    """Italy enters during May 1915: that it is neutral as the month begins is no difference."""
    state = as_it_was("1914-10")
    assert realwar.divergences(state, "germany") == []
    state.cities["lemberg"].controller = "austria"  # lost in September
    [text] = realwar.divergences(state, "germany")
    assert "since September 1914, because " in text
    # The Ottoman Empire came in at the end of October. The player who gives up in the middle
    # of the month cannot be told so; a war that ends does so with the end of the month.
    state.phase, state.ending = "ended", "player_stopped"
    assert not any("still neutral" in t for t in realwar.divergences(state, "italy"))
    state.ending = "general_peace"
    assert any("Ottoman Empire is still neutral" in t for t in realwar.divergences(state, "italy"))


def test_the_reason_is_that_of_the_month_the_sentence_names(monkeypatch):
    """A reason given after the change is about how things stood later."""
    later = {**FILES["1914-10"], "because": {**FILES["1914-10"]["because"],
                                             "city:lemberg": "of something else"}}
    month = realwar._month
    monkeypatch.setattr(realwar, "_month", lambda date: later if date == "1914-10" else month(date))
    state = as_it_was("1914-11")
    state.cities["lemberg"].controller = "austria"
    [text] = realwar.divergences(state, "germany")
    assert "since September 1914, because " in text and "something else" not in text
    past = realwar._facts_so_far(state)
    assert realwar._because(past, "city:lemberg") == ", because of something else."


def test_countries_neutral_in_reality_were_on_no_ones_side():
    """The Ottoman Empire and Italy were both neutral in August 1914: that they fight each
    other is told as their being in the war, not as a quarrel among allies."""
    facts = FILES["1914-08"]["facts"]
    assert realwar._same_side("france", "russia", facts)
    assert not realwar._same_side("italy", "france", facts)
    assert not realwar._same_side("germany", "ottoman", facts)
    assert realwar._same_side("italy", "italy", facts)


def test_the_latest_change_of_a_city_comes_first():
    state = as_it_was("1914-12")
    for turn, city in ((1, "paris"), (3, "nancy"), (2, "calais"), (4, "warsaw")):
        state.cities[city].controller = "germany"
        state.events.append(Event("city_taken", turn, ["*"], "", {"city": city}))
    state.turn = 5
    assert [text.split(" is ")[0].split("game ")[1]
            for text in realwar.divergences(state, "france")] == ["Warsaw", "Nancy", "Calais"]


def test_the_first_month_is_compared_with_the_beginning_of_the_war():
    state = as_it_was("1914-08")
    ottoman = state.countries["ottoman"]
    ottoman.belligerent = ottoman.has_fought = True
    ottoman.at_war_with = {"russia"}
    [text] = realwar.divergences(state, "ottoman")
    assert "In reality it was still neutral when the war began, because " in text


def test_a_peace_of_1914_is_not_compared_with_the_war():
    state = as_it_was("1914-08")
    state.phase, state.ending = "ended", "peace_1914"
    assert realwar.divergences(state, "france") == []
    assert realwar.divergences(new_game("france", 1), "france") == []


def test_nothing_is_compared_with_what_is_not_written(monkeypatch):
    state = as_it_was("1914-09")
    state.cities["paris"].controller = "germany"
    monkeypatch.setattr(realwar, "_written", lambda: frozenset())
    assert realwar.divergences(state, "france") == []

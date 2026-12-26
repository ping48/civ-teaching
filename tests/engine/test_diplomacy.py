import re

import pytest

from obc.bots.bot import respond_to_proposal
from obc.engine import crisis, diplomacy
from obc.engine.actions import (Attack, BreakAlliance, CrisisChoice, DeclareWar, EndCeasefire,
                                IllegalAction, Propose, Respond, apply_action, parse_action)
from obc.engine.content import load_rules
from obc.engine.diplomacy import (all_at_peace, break_alliance, declare_war, make_peace,
                                  month_end_diplomacy, start_war)
from obc.engine.hexgrid import offset_to_axial as at
from obc.engine.homefront import cost_of_peace, month_end_homefront
from obc.engine.minors import month_end_minors
from obc.engine.turn import continue_crisis, new_game
from tests.helpers import refused, tiny_state, war_start

RULES = load_rules()["diplomacy"]


@pytest.fixture(autouse=True)
def default_responder():
    before = diplomacy.set_responder(None)
    yield
    diplomacy.set_responder(before)


def says(answer):
    diplomacy.set_responder(lambda state, country, proposal: answer)


def trust_in(state, country):
    return {c.id: c.trust[country] for c in state.countries.values() if c.id != country}


def front(**kwargs):
    """Germany (west) and France (east) on a strip of plain."""
    return tiny_state(["pppppppp"], ["GGGGFFFF"], [("g", "germany", 3, 0), ("f", "france", 4, 0)],
                      **kwargs)


def test_declaring_war_calls_in_allies():
    s = war_start("britain", 1)
    events = apply_action(s, "germany", DeclareWar("russia"))
    germany, russia, france = (s.countries[c] for c in ("germany", "russia", "france"))
    assert germany.at_war_with == {"russia", "france"}
    assert france.at_war_with == {"germany"}
    assert germany.belligerent and russia.belligerent and france.belligerent
    # Alliances are defensive: the attacker's own allies are not called.
    assert not s.countries["austria"].at_war_with and not s.countries["italy"].at_war_with
    assert [e.kind for e in events] == ["war_declared", "war_declared"]
    assert s.events == events


def test_an_offer_to_a_human_is_told_as_an_offer():
    s = war_start("france", 1)
    [event] = apply_action(s, "britain", Propose("france", "alliance", {}))
    assert event.text == "Britain has made France an offer: an alliance."
    assert event.visible_to == ["britain", "france"]


def test_human_ally_is_asked_and_stays_at_peace_until_answering():
    s = war_start("france", 1)
    apply_action(s, "germany", DeclareWar("russia"))
    [call] = s.proposals
    assert (call["kind"], call["from"], call["to"]) == ("alliance_call", "russia", "france")
    assert call["terms"] == {"against": "germany"}
    assert not s.countries["france"].at_war_with
    apply_action(s, "france", Respond(call["id"], True))
    assert s.countries["france"].at_war_with == {"germany"}
    assert s.proposals == []


def test_refusing_the_call_costs_stability_and_everyones_trust():
    s = war_start("france", 1)
    apply_action(s, "germany", DeclareWar("russia"))
    stability, trust = s.countries["france"].stability, trust_in(s, "france")
    apply_action(s, "france", Respond(s.proposals[0]["id"], False))
    assert "russia" not in s.countries["france"].allies
    assert "france" not in s.countries["russia"].allies
    assert s.countries["france"].stability == stability - RULES["betrayal_stability"]
    assert trust_in(s, "france") == {c: max(t - RULES["betrayal_trust"], 0)
                                     for c, t in trust.items()}


def test_a_call_to_arms_cannot_be_dodged_by_an_alliance_with_the_attacker():
    s = war_start("france", 1)
    apply_action(s, "germany", DeclareWar("russia"))
    says(True)
    assert "both sides" in refused(s, "france", Propose("germany", "alliance", {}))
    apply_action(s, "france", Respond(s.proposals[0]["id"], False))
    apply_action(s, "france", Propose("germany", "alliance", {}))  # now it has left Russia
    assert s.countries["france"].allies == {"germany"}


def test_a_bot_ally_may_refuse():
    s = war_start("germany", 1)
    says(False)
    apply_action(s, "germany", DeclareWar("russia"))
    assert not s.countries["france"].at_war_with
    assert "russia" not in s.countries["france"].allies


def test_an_unanswered_call_lapses_into_a_refusal_after_a_full_turn():
    s = war_start("france", 1)
    declare_war(s, "germany", "russia")
    assert month_end_diplomacy(s) == [] and s.proposals
    s.turn += 1
    kinds = [e.kind for e in month_end_diplomacy(s)]
    assert "alliance_broken" in kinds and s.proposals == []
    assert "russia" not in s.countries["france"].allies


def test_declaring_war_on_an_ally_breaks_the_alliance_first():
    s = war_start("italy", 1)
    stability = s.countries["italy"].stability
    apply_action(s, "italy", DeclareWar("austria"))
    assert s.countries["italy"].allies == set()
    assert s.countries["italy"].stability == stability - RULES["betrayal_stability"]
    # Germany is Italy's ally and Austria's: it takes neither side.
    assert not s.countries["germany"].at_war_with


def lapsed(state):
    return [e for e in state.events if e.kind == "alliance_lapsed"]


def test_an_alliance_with_the_friend_of_a_new_enemy_lapses_at_no_cost():
    # May 1915: Germany fights beside Austria-Hungary, Italy is allied to both.
    s = war_start("italy", 1)
    for one, other in (("germany", "france"), ("austria", "france")):
        start_war(s, one, other)
    stability, trust = s.countries["italy"].stability, trust_in(s, "italy")
    apply_action(s, "italy", DeclareWar("austria"))
    assert s.countries["italy"].allies == set()
    assert "italy" not in s.countries["germany"].allies
    assert "austria" in s.countries["germany"].allies
    # Attacking an ally costs what it did; the alliance that lapses adds nothing.
    assert s.countries["italy"].stability == stability - RULES["betrayal_stability"]
    assert trust_in(s, "italy") == {c: t - RULES["betrayal_trust"] for c, t in trust.items()}
    [event] = lapsed(s)
    assert (event.visible_to, event.data) == (["*"], {"countries": ["italy", "germany"]})
    assert event.text == ("The alliance between Italy and Germany is over, now that Italy and "
                          "Austria-Hungary are at war.")


def test_a_common_ally_keeps_faith_with_the_one_it_fights_beside():
    # The other way round: Austria-Hungary attacks Italy, and Germany stays with it.
    s = war_start("italy", 1)
    for one, other in (("germany", "france"), ("austria", "france")):
        start_war(s, one, other)
    apply_action(s, "austria", DeclareWar("italy"))
    assert "germany" in s.countries["austria"].allies
    assert "germany" not in s.countries["italy"].allies


def test_no_alliance_lapses_that_no_new_enemy_shares():
    s = front(war=[("france", "austria")], allies=[("germany", "austria"), ("france", "russia")])
    apply_action(s, "germany", DeclareWar("france"))
    assert s.countries["germany"].allies == {"austria"}
    assert not lapsed(s)


def test_the_end_of_a_secret_alliance_is_told_only_to_the_two():
    s = front(allies=[("germany", "russia"), ("france", "russia")])
    s.secret_alliances = ["germany|russia"]
    apply_action(s, "germany", DeclareWar("france"))
    [event] = lapsed(s)
    assert sorted(event.visible_to) == ["germany", "russia"]
    assert s.secret_alliances == []


def test_the_breaking_of_a_secret_alliance_is_told_only_to_the_two():
    for secret in (True, False):
        s = front(allies=[("germany", "russia")])
        s.secret_alliances = ["germany|russia"] if secret else []
        [event] = apply_action(s, "germany", BreakAlliance("russia"))
        assert event.kind == "alliance_broken"
        assert event.visible_to == (["germany", "russia"] if secret else ["*"])
        assert s.secret_alliances == []


# The ally of both sides of a war

BOTH_SIDES = " You cannot be the ally of both sides of a war."


def italy_in_august_1914(player="italy"):
    """The real July Crisis: Italy is neutral, and still allied to the Central Powers."""
    s = new_game(player, 1)
    while s.phase == "crisis":
        apply_action(s, player, CrisisChoice(crisis.historical_choice(s, player)))
        continue_crisis(s, crisis.historical_choice)
    assert s.countries["italy"].allies == {"germany", "austria"}
    return s


def test_italy_must_leave_the_triple_alliance_before_it_can_ally_with_france():
    says(True)
    s = italy_in_august_1914()
    offer = Propose("france", "alliance", {})
    assert refused(s, "italy", offer) == (
        "You are allied to a country at war with France." + BOTH_SIDES)
    apply_action(s, "italy", BreakAlliance("germany"))
    refused(s, "italy", offer)  # Austria-Hungary is at war with France too
    apply_action(s, "italy", BreakAlliance("austria"))
    apply_action(s, "italy", offer)
    assert s.countries["italy"].allies == {"france"}


def test_france_accepts_an_italy_that_has_left_its_enemies():
    diplomacy.set_responder(respond_to_proposal)
    s = italy_in_august_1914()
    stability = s.countries["italy"].stability
    for old in ("germany", "austria"):
        apply_action(s, "italy", BreakAlliance(old))
    [event] = apply_action(s, "italy", Propose("france", "alliance", {}))
    assert event.text == "Italy and France are now allies."
    assert s.countries["italy"].stability == stability - 2 * RULES["betrayal_stability"]


def test_no_one_can_ally_with_the_ally_of_an_enemy():
    s = italy_in_august_1914("france")
    assert refused(s, "france", Propose("italy", "alliance", {})) == (
        "Italy is allied to a country at war with you." + BOTH_SIDES)


def test_a_secret_ally_of_the_other_side_is_not_named_but_still_binds():
    says(True)
    s = front(war=[("germany", "austria")], allies=[("france", "austria")])
    s.secret_alliances = ["austria|france"]
    [event] = apply_action(s, "germany", Propose("france", "alliance", {}))
    assert event.kind == "proposal_declined"
    assert "ustria" not in event.text and "secret" not in event.text
    assert "france" not in s.countries["germany"].allies


def test_an_offer_cannot_be_accepted_by_a_friend_of_the_enemy():
    s = front(allies=[("germany", "austria")])
    apply_action(s, "france", Propose("germany", "alliance", {}))
    [offer] = s.proposals
    start_war(s, "austria", "france")
    assert refused(s, "germany", Respond(offer["id"], True)) == (
        "You are allied to a country at war with France." + BOTH_SIDES)
    s.countries["germany"].allies.clear()
    apply_action(s, "germany", Respond(offer["id"], True))
    assert s.countries["germany"].allies == {"france"}


def test_an_ally_of_two_countries_keeps_only_one_when_they_go_to_war():
    for attacker, target in (("germany", "france"), ("france", "germany")):
        s = war_start("italy", 1)
        for friend in ("germany", "france"):
            s.countries["italy"].allies.add(friend)
            s.countries[friend].allies.add("italy")
        apply_action(s, attacker, DeclareWar(target))
        assert target in s.countries["italy"].allies  # the one attacked
        assert attacker not in s.countries["italy"].allies
        assert not s.countries["italy"].at_war_with


def test_an_alliance_that_lapses_sends_guest_armies_home():
    s = tiny_state(["pppp"], ["GRFF"], [("g", "germany", 1, 0)],
                   allies=[("germany", "russia"), ("france", "russia")])
    apply_action(s, "germany", DeclareWar("france"))
    assert s.units["g"].hex == at(0, 0)


def test_declarations_that_are_refused():
    s = front(war=[("germany", "france")])
    assert "already at war" in refused(s, "germany", DeclareWar("france"))
    refused(s, "germany", DeclareWar("germany"))
    refused(s, "germany", DeclareWar("narnia"))
    s.countries["germany"].ceasefires.add("russia")
    assert "ceasefire" in refused(s, "germany", DeclareWar("russia"))


def test_separate_peace_counts_as_betrayal():
    s = front(war=[("germany", "france"), ("russia", "france")], allies=[("germany", "russia")])
    events = make_peace(s, "germany", "france", {})
    assert "alliance_broken" in [e.kind for e in events]
    assert "russia" not in s.countries["germany"].allies
    assert s.countries["germany"].stability == (
        80 - RULES["betrayal_stability"] - cost_of_peace(s, "germany", {}))
    assert s.countries["france"].at_war_with == {"russia"}


def test_peace_after_the_ally_has_stopped_is_no_betrayal():
    s = front(war=[("germany", "france")], allies=[("germany", "russia")])
    make_peace(s, "germany", "france", {})
    assert s.countries["germany"].allies == {"russia"}


def test_peace_transfers_ceded_city_and_charges_cost_of_peace():
    s = front(war=[("germany", "france")], cities=[("metz", 1, 0), ("lyon", 6, 0)])
    s.units["f"].hex = at(2, 0)  # a French army on the land that is to become French
    s.countries["france"].dead_military = 300_000
    for col in (4, 5):  # French land that Germany occupies
        s.tiles[at(col, 0)].controller = "germany"
    del s.units["g"]
    costs = {"france": cost_of_peace(s, "france", {"gain": ["metz"]}),
             "germany": cost_of_peace(s, "germany", {"cede": ["metz"]})}
    # Germany cedes Metz to France.
    make_peace(s, "germany", "france", {"cede": ["metz"]})
    metz = s.cities["metz"]
    assert (metz.owner, metz.controller) == ("france", "france")
    radius = RULES["cede_radius"]
    for col in range(0, 4):
        tile = s.tiles[at(col, 0)]
        expected = "france" if abs(col - 1) <= radius else "germany"
        assert (tile.owner, tile.controller) == (expected, expected), col
    # Occupied land that was not ceded goes back to its owner.
    assert s.tiles[at(4, 0)].controller == "france"
    assert {c: 80 - s.countries[c].stability for c in costs} == costs
    assert not s.countries["germany"].at_war_with and not s.countries["france"].belligerent


@pytest.mark.parametrize("held_by", ["germany", "france"])
def test_ceding_a_city_brings_no_swing_in_will_from_old_counts(held_by):
    s = front(war=[("germany", "france")], cities=[("lyon", 6, 0), ("lille", 7, 0)])
    s.cities["lyon"].controller = s.tiles[at(6, 0)].controller = held_by
    for country in ("france", "germany"):
        month_end_homefront(s, country)  # the home front takes note of who holds what
    will = {c: s.countries[c].will for c in ("france", "germany")}
    make_peace(s, "france", "germany", {"cede": ["lyon"]})
    for country in ("france", "germany"):
        assert not s.countries[country].cities_lost and not s.countries[country].cities_taken
        month_end_homefront(s, country)
    assert {c: s.countries[c].will for c in will} == will


def test_ceding_one_occupied_city_leaves_the_others_counted():
    s = front(war=[("germany", "france")], cities=[("lyon", 6, 0), ("lille", 7, 0)])
    s.cities["lyon"].controller = "germany"
    month_end_homefront(s, "france")
    s.cities["lille"].controller = "russia"  # taken since, by someone outside this peace
    make_peace(s, "france", "germany", {"cede": ["lyon"]})
    will = s.countries["france"].will
    month_end_homefront(s, "france")
    assert s.countries["france"].cities_lost == {"lille"}
    assert s.countries["france"].will == will - load_rules()["homefront"]["will_per_city_lost"]


def test_units_on_ceded_land_move_to_the_nearest_hex_their_country_holds():
    s = tiny_state(["pppppppp"], ["GGGGGGFF"], [("g", "germany", 1, 0), ("f", "france", 6, 0)],
                   war=[("germany", "france")], cities=[("metz", 1, 0)])
    make_peace(s, "germany", "france", {"cede": ["metz"]})
    # Metz and the hexes within two of it are French now.
    assert s.units["g"].hex == at(4, 0)
    assert s.units["f"].hex == at(6, 0)


def test_units_with_nowhere_to_go_are_removed():
    s = tiny_state(["pp"], ["GF"], [("g", "germany", 0, 0)], war=[("germany", "france")],
                   cities=[("metz", 0, 0)])
    events = make_peace(s, "germany", "france", {"cede": ["metz"]})
    assert "g" not in s.units
    assert "unit_disbanded" in [e.kind for e in events]


def test_ceasefire_blocks_attacks_both_ways():
    s = front(war=[("germany", "france")])
    says(True)
    apply_action(s, "germany", Propose("france", "ceasefire", {}))
    assert "france" in s.countries["germany"].ceasefires
    assert "germany" in s.countries["france"].ceasefires
    for country, unit, target in (("germany", "g", at(4, 0)), ("france", "f", at(3, 0))):
        with pytest.raises(IllegalAction, match="ceasefire"):
            apply_action(s, country, Attack(unit, target, "assault"))


def test_ending_a_ceasefire_takes_a_months_notice():
    s = front()
    for a, b in (("germany", "france"), ("france", "germany")):
        s.countries[a].ceasefires.add(b)
    apply_action(s, "france", EndCeasefire("germany"))
    assert "already" in refused(s, "germany", EndCeasefire("france"))
    assert month_end_diplomacy(s) == []
    assert not s.countries["germany"].at_war_with
    s.turn += 1
    assert [e.kind for e in month_end_diplomacy(s)] == ["war_resumed"]
    assert s.countries["germany"].at_war_with == {"france"}
    assert not s.countries["germany"].ceasefires and s.countries["france"].belligerent
    assert s.ceasefire_notices == {}


def coalition():
    """Germany and Russia, allies, both at war with France."""
    s = front(war=[("germany", "france"), ("russia", "france")], allies=[("germany", "russia")])
    says(True)
    return s


def months(state, count):
    """Close this many months; returns the kinds of the events."""
    kinds = []
    for _ in range(count):
        kinds += [e.kind for e in month_end_diplomacy(state)]
        state.turn += 1
    return kinds


def test_a_ceasefire_without_an_ally_becomes_a_separate_peace_after_the_grace():
    s = coalition()
    apply_action(s, "germany", Propose("france", "ceasefire", {}))
    assert months(s, RULES["ceasefire_grace"]) == []
    assert s.countries["germany"].allies == {"russia"}
    stability, trust = s.countries["germany"].stability, trust_in(s, "germany")
    assert months(s, 3) == ["alliance_broken"]
    assert not s.countries["germany"].allies
    assert s.countries["germany"].stability == stability - RULES["betrayal_stability"]
    assert s.countries["france"].stability == 80
    assert trust_in(s, "germany") == {c: max(t - RULES["betrayal_trust"], 0)
                                      for c, t in trust.items()}


def test_no_betrayal_when_the_ally_stops_within_the_grace():
    s = coalition()
    apply_action(s, "germany", Propose("france", "ceasefire", {}))
    months(s, 1)
    apply_action(s, "russia", Propose("france", "ceasefire", {}))
    assert months(s, 5) == []
    assert s.countries["germany"].allies == {"russia"}


def test_an_ally_going_to_war_after_a_long_ceasefire_gives_time_to_react():
    s = front(allies=[("germany", "russia")])
    declare_war(s, "germany", "france")
    says(True)
    apply_action(s, "germany", Propose("france", "ceasefire", {}))
    assert months(s, 6) == []
    declare_war(s, "france", "russia")
    assert months(s, RULES["ceasefire_grace"]) == []
    assert s.countries["germany"].allies == {"russia"}
    assert months(s, 1) == ["alliance_broken"]


@pytest.mark.parametrize("months_waited", range(RULES["ceasefire_grace"] + 1))
def test_ending_the_ceasefire_within_the_grace_avoids_betrayal(months_waited):
    s = coalition()
    apply_action(s, "germany", Propose("france", "ceasefire", {}))
    assert months(s, months_waited) == []
    apply_action(s, "germany", EndCeasefire("france"))
    assert months(s, 4) == ["war_resumed"]
    assert s.countries["germany"].allies == {"russia"}


def test_the_grace_starts_again_when_the_ally_has_stopped_in_between():
    s = coalition()
    apply_action(s, "germany", Propose("france", "ceasefire", {}))
    months(s, RULES["ceasefire_grace"])
    apply_action(s, "russia", Propose("france", "ceasefire", {}))
    months(s, 1)
    declare_war(s, "france", "britain")  # nothing to do with Germany's allies
    apply_action(s, "russia", EndCeasefire("france"))
    assert months(s, 2) == ["war_resumed"]
    assert months(s, RULES["ceasefire_grace"] - 1) == []
    assert s.countries["germany"].allies == {"russia"}
    assert months(s, 1) == ["alliance_broken"]


def test_a_ceasefire_made_by_revolution_is_never_a_betrayal():
    s = coalition()
    s.countries["germany"].stability = 0
    month_end_homefront(s, "germany")
    assert s.countries["germany"].ceasefires == {"france"}
    assert months(s, RULES["ceasefire_grace"] + 3) == []
    assert s.countries["germany"].allies == {"russia"}


def test_a_new_government_may_turn_its_ceasefire_into_peace():
    s = coalition()
    s.countries["germany"].stability = 0
    month_end_homefront(s, "germany")
    make_peace(s, "germany", "france", {})
    assert s.countries["germany"].allies == {"russia"}


def test_the_revolution_of_an_enemy_excuses_no_one_else():
    s = coalition()
    s.countries["germany"].government = "successor"  # since before this ceasefire
    s.countries["france"].stability = 0
    month_end_homefront(s, "france")
    declare_war(s, "russia", "france")
    make_peace(s, "germany", "france", {})
    assert not s.countries["germany"].allies


def test_a_new_government_answers_for_the_ceasefires_it_agrees_itself():
    s = coalition()
    s.countries["germany"].government = "successor"
    apply_action(s, "germany", Propose("france", "ceasefire", {}))
    make_peace(s, "germany", "france", {})
    assert not s.countries["germany"].allies


def test_declaring_war_after_the_crisis_marks_the_aggressor():
    s = war_start("germany", 1)
    before = s.countries["italy"].aggressor
    apply_action(s, "italy", DeclareWar("austria"))
    assert s.countries["italy"].aggressor == before + RULES["declare_aggressor"]
    assert s.countries["italy"].aggressor >= load_rules()["homefront"]["defender_aggressor_below"]
    assert s.countries["austria"].aggressor == 0


def test_a_guarantor_who_answers_an_invasion_is_no_aggressor():
    """Britain had guaranteed Belgium in the treaty of 1839; Italy had not."""
    s = war_start("germany", 1)
    for enemy in ("germany", "austria"):
        start_war(s, enemy, "belgium")
    apply_action(s, "britain", DeclareWar("germany"))
    apply_action(s, "italy", DeclareWar("austria"))
    assert s.countries["britain"].aggressor == 0
    assert s.countries["italy"].aggressor == RULES["declare_aggressor"]


def test_a_guarantor_that_attacks_a_country_which_invaded_no_one_is_an_aggressor():
    s = war_start("germany", 1)
    apply_action(s, "britain", DeclareWar("germany"))
    assert s.countries["britain"].aggressor == RULES["declare_aggressor"]


# Armies left on land that is closed to them


def guest_army(**kwargs):
    """A German army as a guest in Russia, which lies between Germany and France."""
    return tiny_state(["pppppppp"], ["GGGRRRFF"],
                      [("g", "germany", 4, 0), ("r", "russia", 5, 0)], **kwargs)


def assert_sent_home(state, events):
    assert state.units["g"].hex == at(2, 0)
    [event] = [e for e in events if e.kind == "unit_withdrawn"]
    assert event.visible_to == ["germany"] and event.data["unit"] == "g"
    assert state.units["r"].hex == at(5, 0)


def test_a_broken_alliance_sends_guest_armies_home():
    s = guest_army(allies=[("germany", "russia")])
    assert_sent_home(s, break_alliance(s, "russia", "germany"))


def test_a_ceasefire_sends_home_the_armies_of_former_comrades():
    s = guest_army(war=[("germany", "france"), ("russia", "france")])
    says(True)
    assert_sent_home(s, apply_action(s, "russia", Propose("france", "ceasefire", {})))


def test_a_peace_sends_home_the_armies_of_former_comrades():
    s = guest_army(war=[("germany", "france"), ("russia", "france")])
    assert_sent_home(s, make_peace(s, "russia", "france", {}))


def test_a_revolution_sends_home_the_armies_of_former_comrades():
    s = guest_army(war=[("germany", "france"), ("russia", "france")])
    s.countries["russia"].stability = 0
    assert_sent_home(s, month_end_homefront(s, "russia"))


def test_a_ceasefire_leaves_armies_on_the_land_they_have_taken():
    s = front(war=[("germany", "france")])
    s.units["g"].hex = at(5, 0)
    s.tiles[at(5, 0)].controller = "germany"
    says(True)
    apply_action(s, "germany", Propose("france", "ceasefire", {}))
    assert s.units["g"].hex == at(5, 0)


def test_bot_proposal_waits_for_player_and_lapses():
    s = front(war=[("germany", "france")])
    events = apply_action(s, "france", Propose("germany", "ceasefire", {}))
    [waiting] = s.proposals
    assert [e.kind for e in events] == ["proposal"]
    assert s.countries["germany"].at_war_with == {"france"}
    month_end_diplomacy(s)
    assert s.proposals == [waiting]  # the player still has a turn to answer
    s.turn += 1
    [lapsed] = month_end_diplomacy(s)
    assert lapsed.text == "Germany has let an offer from France lapse: a ceasefire."
    assert s.proposals == []
    assert s.countries["germany"].at_war_with == {"france"}
    refused(s, "germany", Respond(waiting["id"], True))


def test_accepting_and_declining_a_proposal():
    s = front(war=[("germany", "france")])
    apply_action(s, "france", Propose("germany", "ceasefire", {}))
    apply_action(s, "germany", Respond(s.proposals[0]["id"], False))
    assert s.proposals == [] and s.countries["germany"].at_war_with
    apply_action(s, "france", Propose("germany", "peace", {}))
    refused(s, "france", Respond(s.proposals[0]["id"], True))  # not France's to answer
    apply_action(s, "germany", Respond(s.proposals[0]["id"], True))
    assert not s.countries["germany"].at_war_with


def test_an_offer_overtaken_by_events_cannot_be_accepted():
    s = front(war=[("germany", "france")])
    apply_action(s, "france", Propose("germany", "ceasefire", {}))
    make_peace(s, "germany", "france", {})
    assert "no longer" in refused(s, "germany", Respond(s.proposals[0]["id"], True))


def test_proposal_ids_are_the_same_every_time():
    ids = []
    for _ in range(2):
        s = front(war=[("germany", "france")])
        apply_action(s, "france", Propose("germany", "ceasefire", {}))
        apply_action(s, "russia", Propose("germany", "alliance", {}))
        ids.append([p["id"] for p in s.proposals])
    assert ids[0] == ids[1] and len(set(ids[0])) == 2


def test_the_id_of_a_proposal_does_not_count_the_offers_others_have_made():
    ids = []
    for others in range(3):
        s = front()
        for _ in range(others):
            apply_action(s, "russia", Propose("austria", "alliance", {}))
        apply_action(s, "russia", Propose("germany", "alliance", {}))
        ids.append(s.proposals[0]["id"])
    assert all(re.fullmatch("[0-9a-f]{12}", pid) for pid in ids) and len(set(ids)) == 3


def test_a_human_is_told_why_an_offer_is_turned_down(monkeypatch):
    monkeypatch.setattr(diplomacy, "refusal_reason_hook",
                        lambda state, country, offer: "does not trust you enough")
    s = front()
    [event] = apply_action(s, "germany", Propose("russia", "alliance", {}))
    assert event.text == ("Russia has turned down an alliance from Germany: "
                          "it does not trust you enough.")
    [event] = apply_action(s, "france", Propose("russia", "alliance", {}))
    assert event.text == "Russia has turned down an alliance from France."


def test_the_player_deals_only_in_cities_the_two_hold():
    s = tiny_state(["pppppp"], ["GGRRFF"], [], war=[("germany", "france")],
                   cities=[("metz", 0, 0), ("posen", 1, 0), ("riga", 2, 0), ("lyon", 4, 0)])
    s.cities["posen"].controller = "france"
    assert "held by France" in refused(
        s, "germany", Propose("russia", "territory_promise", {"cede": ["posen"]}))
    assert "held by France" in refused(
        s, "germany", Propose("russia", "territory_promise", {"cede": ["lyon"]}))
    assert "held by France" in refused(
        s, "germany", Propose("russia", "territory_promise", {"gain": ["lyon"]}))
    apply_action(s, "germany", Propose(
        "russia", "territory_promise", {"cede": ["metz"], "gain": ["riga"]}))
    # In a peace, what the enemy has taken may be given up, but not what a third holds.
    apply_action(s, "germany", Propose("france", "peace", {"cede": ["posen"]}))
    s.cities["posen"].controller = "russia"
    assert "held by Russia" in refused(
        s, "germany", Propose("france", "peace", {"cede": ["posen"]}))


def test_a_computer_power_may_promise_what_it_has_yet_to_win():
    s = tiny_state(["pppp"], ["GGFF"], [], cities=[("metz", 0, 0), ("lyon", 2, 0)])
    [event] = apply_action(s, "russia", Propose("germany", "territory_promise", {"cede": ["lyon"]}))
    assert event.kind == "proposal"


def test_the_default_responder_declines_offers():
    s = front()
    events = apply_action(s, "germany", Propose("russia", "alliance", {}))
    assert [e.kind for e in events] == ["proposal_declined"]
    assert not s.countries["germany"].allies
    says(True)
    apply_action(s, "germany", Propose("russia", "alliance", {}))
    assert s.countries["germany"].allies == {"russia"}


@pytest.mark.parametrize("to,kind,terms", [
    ("germany", "alliance", {}),
    ("narnia", "alliance", {}),
    ("russia", "marriage", {}),
    ("russia", "alliance_call", {"against": "france"}),
    ("russia", "ceasefire", {}),            # not at war
    ("russia", "peace", {}),
    ("france", "alliance", {}),             # at war
    ("france", "peace", {"cede": ["lyon"]}),   # not Germany's
    ("france", "peace", {"gain": ["metz"]}),   # not France's
    ("france", "peace", {"gain": ["lyon", "lyon"]}),
    ("france", "peace", {"gain": "lyon"}),
    ("france", "peace", {"gold": 1}),
    ("russia", "help_request", {}),
    ("russia", "help_request", {"front_city": "atlantis"}),
    ("russia", "territory_promise", {}),
])
def test_proposals_that_are_refused(to, kind, terms):
    s = front(war=[("germany", "france")], cities=[("metz", 1, 0), ("lyon", 6, 0)])
    refused(s, "germany", Propose(to, kind, terms))


def test_all_at_peace_true_only_when_no_wars_remain():
    s = front()
    assert all_at_peace(s)
    declare_war(s, "germany", "france")
    assert not all_at_peace(s)
    make_peace(s, "germany", "france", {})
    assert all_at_peace(s)


def test_invading_belgium_makes_it_fight_and_raises_british_pressure():
    s = war_start("germany", 1)
    standing = s.countries["usa"].trust["germany"]
    apply_action(s, "germany", DeclareWar("belgium"))
    assert s.countries["belgium"].at_war_with == {"germany"}
    assert s.countries["belgium"].belligerent
    events = month_end_minors(s)
    assert s.crisis["british_pressure"] == RULES["belgium_outrage"]
    assert s.countries["usa"].trust["germany"] == standing - RULES["belgium_usa_standing"]
    assert "outrage" in [e.kind for e in events]
    assert not any(e in s.events for e in events)
    assert month_end_minors(s) == []  # once only
    assert s.crisis["british_pressure"] == RULES["belgium_outrage"]


def test_break_alliance_keeps_ratings_in_range():
    s = war_start("germany", 1)
    s.countries["germany"].stability = 1
    s.countries["france"].trust["germany"] = 1
    break_alliance(s, "germany", "austria")
    assert s.countries["germany"].stability == 0
    assert s.countries["france"].trust["germany"] == 0


def test_actions_parse():
    assert parse_action({"type": "declare_war", "target": "france"}) == DeclareWar("france")
    assert parse_action({"type": "propose", "to": "france", "kind": "peace",
                         "terms": {}}) == Propose("france", "peace", {})
    assert parse_action({"type": "respond", "proposal_id": "p1",
                         "accept": True}) == Respond("p1", True)
    assert parse_action({"type": "end_ceasefire", "target": "france"}) == EndCeasefire("france")
    with pytest.raises(IllegalAction):
        parse_action({"type": "respond", "proposal_id": "p1", "accept": "yes"})


@pytest.mark.parametrize("giver, other", [("germany", "france"), ("france", "germany")])
def test_the_side_that_ended_the_ceasefire_loses_the_ally_of_both(giver, other):
    s = front(war=[("germany", "france")], allies=[("germany", "russia"), ("france", "russia")])
    s.stop_fighting("germany", "france")
    apply_action(s, giver, EndCeasefire(other))
    s.turn += RULES["ceasefire_notice_months"]
    events = month_end_diplomacy(s)
    assert [e.data["countries"] for e in events if e.kind == "alliance_lapsed"] == [
        [giver, "russia"]]
    assert "russia" in s.countries[other].allies
    assert s.ceasefire_notices == {} and s.ceasefire_notices_by == {}


def test_the_ottoman_empire_and_the_united_states_have_their_article_in_every_event():
    s = war_start("ottoman", 1)
    texts = []

    def act(country, action):
        texts.extend(e.text for e in apply_action(s, country, action))

    act("ottoman", Propose("usa", "alliance", {}))
    act("usa", Propose("ottoman", "alliance", {}))
    act("ottoman", Respond(s.proposals[0]["id"], True))
    act("germany", DeclareWar("usa"))
    act("ottoman", Respond(s.proposals[0]["id"], True))
    says(True)
    act("ottoman", Propose("germany", "ceasefire", {}))
    act("ottoman", EndCeasefire("germany"))
    act("ottoman", Propose("germany", "peace", {}))
    act("ottoman", Propose("russia", "help_request", {"front_city": "kars"}))
    act("usa", Propose("ottoman", "help_request", {"front_city": "kars"}))
    s.turn += 1
    texts.extend(e.text for e in month_end_diplomacy(s))
    act("ottoman", DeclareWar("serbia"))
    joined = " | ".join(texts)
    for name in ("Ottoman Empire", "United States"):
        assert name in joined
        assert not re.search(rf"(?<![Tt]he ){name}", joined)
        assert not re.search(rf"(?<!^)(?<![.:|] )The {name}", joined)
    assert "let an offer from the United States lapse" in joined

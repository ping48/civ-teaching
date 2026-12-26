import pytest

from obc.engine.actions import Attack, Entrench, IllegalAction, apply_action, parse_action
from obc.engine.combat import resolve_attack
from obc.engine.content import load_rules
from obc.engine.hexgrid import offset_to_axial as at
from tests.helpers import refused, tiny_state

WAR = [("germany", "france")]
COMMITMENTS = ("probe", "assault", "all_out")


def duel(attacker=80, defender=80, entrench=0, seed=1, terrain="ppp", owners="GFF", **kwargs):
    """g1 attacks f1 next door; f1 has a free French hex behind it."""
    s = tiny_state([terrain], [owners], [("g1", "germany", 0, 0), ("f1", "france", 1, 0)],
                   **{"war": WAR, "cities": [("koeln", 0, 0)]} | kwargs)
    s.seed = seed
    s.units["g1"].strength = attacker
    s.units["f1"].strength = defender
    s.units["f1"].entrench = entrench
    return s


def fight(s, commitment="assault"):
    return resolve_attack(s, s.units["g1"], s.units["f1"], commitment)


@pytest.mark.parametrize("commitment", COMMITMENTS)
@pytest.mark.parametrize("spirit", [0, 80, 100])
def test_entrenched_defence_is_murderous_in_1914(commitment, spirit):
    for seed in range(20):
        s = duel(entrench=3, seed=seed)
        s.countries["germany"].army_morale = s.countries["germany"].readiness = spirit
        result = fight(s, commitment)
        assert result.attacker_loss >= 3 * result.defender_loss > 0
        assert not result.took_hex
        assert s.units["f1"].hex == at(1, 0)


def test_not_even_veterans_break_a_fresh_trench_in_1914():
    for seed in range(40):
        for strength in (80, 100):
            s = duel(attacker=strength, defender=strength, entrench=3, seed=seed)
            s.countries["germany"].army_morale = s.countries["germany"].readiness = 100
            s.units["g1"].experience = load_rules()["combat"]["max_experience"]
            result = fight(s, "all_out")
            assert result.attacker_loss >= 3 * result.defender_loss > 0
            assert not result.took_hex


OFFENSIVE_1918 = {"heavy_artillery", "air_reconnaissance", "poison_gas", "creeping_barrage",
                  "tanks", "infiltration_tactics", "combined_arms"}


def attack_of_1918(**defender):
    """All-out, with everything learned in the war, on a trench that is as well dug as
    ever. defender: what is wrong with those who hold it."""
    s = duel(attacker=100, defender=defender.get("strength", 100), entrench=3)
    s.countries["germany"].research_done = set(OFFENSIVE_1918)
    s.countries["germany"].army_morale = s.countries["germany"].readiness = 80
    s.countries["france"].army_morale = defender.get("morale", 80)
    s.countries["france"].munitions = defender.get("munitions", 100)
    s.units["f1"].supplied = defender.get("supplied", True)
    return fight(s, "all_out").took_hex


def test_in_1918_a_fresh_army_still_holds_but_a_worn_out_one_gives_way():
    assert not attack_of_1918()
    assert not attack_of_1918(strength=80)
    assert attack_of_1918(morale=0)
    assert attack_of_1918(strength=70, morale=20)
    assert attack_of_1918(strength=70, munitions=0)
    assert attack_of_1918(strength=70, supplied=False)


def test_defenders_without_shells_or_heart_do_more_poorly():
    steady = load_rules()["combat"]["steady_morale"]
    assert 30 <= steady <= 60

    def losses(morale=80, munitions=100):
        s = duel(entrench=2)
        s.countries["france"].army_morale, s.countries["france"].munitions = morale, munitions
        result = fight(s)
        assert s.countries["france"].munitions == munitions  # defending costs no stock
        return result.attacker_loss, result.defender_loss
    fresh = losses()
    assert losses(morale=steady) == fresh  # grumbling is not breaking
    assert losses(morale=0)[0] < fresh[0] and losses(morale=0)[1] > fresh[1]
    assert losses(munitions=0)[0] < fresh[0] and losses(munitions=0)[1] > fresh[1]


def test_overwhelming_attack_on_open_ground_takes_the_hex():
    for seed in range(20):
        s = duel(attacker=100, defender=20, seed=seed)
        result = fight(s)
        assert result.took_hex
        assert s.units["g1"].hex == at(1, 0)
        assert s.tiles[at(1, 0)].controller == "germany"


def test_all_out_costs_more_than_probe_for_both_sides():
    for entrench in (0, 3):
        probe = fight(duel(entrench=entrench), "probe")
        all_out = fight(duel(entrench=entrench), "all_out")
        assert all_out.attacker_loss > probe.attacker_loss
        assert all_out.defender_loss > probe.defender_loss


def test_no_munitions_is_worse_for_the_attacker():
    stocked, empty = duel(), duel()
    empty.countries["germany"].munitions = 0
    with_shells, without = fight(stocked), fight(empty)
    assert without.attacker_loss > with_shells.attacker_loss
    assert without.defender_loss < with_shells.defender_loss
    assert stocked.countries["germany"].munitions < 100
    assert empty.countries["germany"].munitions == 0


@pytest.mark.parametrize("commitment", COMMITMENTS)
def test_too_few_munitions_for_the_attack_are_spent_and_count_as_none(commitment):
    price = load_rules()["combat"]["commitment"][commitment]["munitions"]
    enough, short, empty = duel(), duel(), duel()
    enough.countries["germany"].munitions = price
    short.countries["germany"].munitions = price - 1
    empty.countries["germany"].munitions = 0

    full, weak, bare = (fight(s, commitment) for s in (enough, short, empty))

    assert weak == bare != full
    assert short.countries["germany"].munitions == enough.countries["germany"].munitions == 0


def test_an_unsupplied_attacker_is_as_weak_as_an_unsupplied_defender():
    # Half the attack against half the defence is an even fight again.
    assert load_rules()["combat"]["unsupplied"] == 0.5
    supplied, starved, both = duel(), duel(), duel()
    starved.units["g1"].supplied = both.units["g1"].supplied = both.units["f1"].supplied = False

    normal, weak, even = fight(supplied), fight(starved), fight(both)

    assert weak.attacker_loss > normal.attacker_loss
    assert weak.defender_loss < normal.defender_loss
    assert even == normal


def test_late_war_research_reduces_the_entrenchment_edge():
    early = fight(duel(entrench=3))
    s = duel(entrench=3)
    s.countries["germany"].research_done = {"creeping_barrage", "tanks", "infiltration_tactics"}
    late = fight(s)
    assert late.attacker_loss / late.defender_loss < early.attacker_loss / early.defender_loss


def test_weak_or_unsupplied_or_rough_ground_change_the_defence():
    open_ground = fight(duel(entrench=1))
    assert fight(duel(entrench=1, terrain="pmp")).defender_loss < open_ground.defender_loss
    starved = duel(entrench=1)
    starved.units["f1"].supplied = False
    assert fight(starved).defender_loss > open_ground.defender_loss


def test_losses_are_counted_as_dead():
    s = duel()
    manpower = {c: s.countries[c].manpower for c in ("germany", "france")}
    result = fight(s)
    men = load_rules()["combat"]["men_per_strength"]
    assert s.units["g1"].strength == 80 - result.attacker_loss
    assert s.units["f1"].strength == 80 - result.defender_loss
    assert s.countries["germany"].dead_military == result.attacker_loss * men
    assert s.countries["france"].dead_military == result.defender_loss * men
    assert {c: s.countries[c].manpower for c in manpower} == manpower


def test_survivors_gain_experience_up_to_the_cap():
    s = duel()
    s.units["f1"].experience = 5
    fight(s)
    assert (s.units["g1"].experience, s.units["f1"].experience) == (1, 5)


def test_a_beaten_defender_falls_back_to_land_it_controls():
    s = duel(attacker=100, defender=30)
    result = fight(s)
    assert result.took_hex and not result.defender_destroyed
    assert s.units["f1"].hex == at(2, 0)
    assert s.units["f1"].entrench == 0


def test_retreat_or_destroy_when_surrounded():
    s = duel(attacker=100, defender=30, owners="GFG")
    result = fight(s)
    assert result.defender_destroyed and result.took_hex
    assert "f1" not in s.units
    assert result.defender_loss == 30
    men = load_rules()["combat"]["men_per_strength"]
    assert s.countries["france"].dead_military == 30 * men


def test_an_attacker_that_is_wiped_out_leaves_the_field():
    s = duel(attacker=3, entrench=3)
    result = fight(s)
    assert "g1" not in s.units
    assert result.attacker_loss == 3 and not result.took_hex


def test_taking_a_city_takes_control_of_it():
    s = duel(attacker=100, defender=20, cities=[("lille", 1, 0)])
    fight(s)
    assert s.cities["lille"].controller == "germany"


def test_attack_action_reports_the_battle_and_ends_the_units_turn():
    s = duel(entrench=3)
    events = apply_action(s, "germany", Attack("g1", at(1, 0), "assault"))
    [event] = events
    assert event.kind == "battle"
    assert event.visible_to == ["germany", "france"]
    assert event.data["attacker_loss"] == 80 - s.units["g1"].strength
    assert event.data["defender_loss"] == 80 - s.units["f1"].strength
    assert event.data["took_hex"] is False
    assert event.text.endswith(".") and "Germany" in event.text and "France" in event.text
    assert s.units["g1"].has_attacked
    assert s.units["g1"].moves_left == 0
    with pytest.raises(IllegalAction):
        apply_action(s, "germany", Entrench("g1"))


def test_the_report_tells_of_the_lost_and_keeps_no_score():
    s = tiny_state(["ppp"], ["GFF"], [("g", "germany", 0, 0), ("f", "france", 1, 0)],
                   cities=[("lille", 2, 0)], war=[("germany", "france")])
    [event] = apply_action(s, "germany", Attack("g", at(1, 0), "assault"))
    men = load_rules()["combat"]["men_per_strength"]
    assert event.text.startswith("Germany attacked near Lille and ")
    assert " an army of France" in event.text
    assert (f". About {event.data['attacker_loss'] * men:,} of the attackers and "
            f"{event.data['defender_loss'] * men:,} of the defenders were lost.") in event.text


def test_the_report_of_a_battle_names_the_city_nearest_to_it():
    s = duel(cities=[("koeln", 0, 0), ("lille", 2, 0), ("metz", 1, 0)])
    [event] = apply_action(s, "germany", Attack("g1", at(1, 0), "probe"))
    assert event.text.startswith(f"Germany attacked near {s.cities['metz'].name} and ")


def test_cannot_attack_ally_neutral_or_twice():
    east = Attack("g1", at(1, 0), "assault")
    refused(duel(war=[], allies=WAR), "germany", east)
    refused(duel(war=[]), "germany", east)
    refused(duel(), "germany", Attack("g1", at(2, 0), "assault"))  # empty, and not adjacent
    refused(duel(), "germany", Attack("g1", at(0, 0), "assault"))
    refused(duel(), "germany", Attack("g1", at(1, 0), "reckless"))
    refused(duel(), "germany", Attack("f1", at(0, 0), "assault"))  # not your army
    spent = duel()
    spent.units["g1"].moves_left = 0
    refused(spent, "germany", east)
    twice = duel(entrench=3)
    apply_action(twice, "germany", east)
    twice.units["g1"].moves_left = 2
    assert "already attacked" in refused(twice, "germany", east)


def test_cannot_attack_an_enemy_that_is_not_adjacent():
    s = tiny_state(["ppp"], ["GFF"], [("g1", "germany", 0, 0), ("f1", "france", 2, 0)], war=WAR)
    refused(s, "germany", Attack("g1", at(2, 0), "assault"))


def test_same_seed_same_result():
    a, b = duel(seed=5), duel(seed=5)
    assert fight(a) == fight(b)
    assert a.to_dict() == b.to_dict()
    assert a.rng_calls == 1
    assert len({fight(duel(seed=seed)).attacker_loss for seed in range(20)}) > 1


def test_parse_action_reads_attack():
    data = {"type": "attack", "unit_id": "g1", "target": [1, 0], "commitment": "probe"}
    assert parse_action(data) == Attack("g1", (1, 0), "probe")
    with pytest.raises(IllegalAction):
        parse_action(data | {"commitment": 2})


def test_no_advance_onto_land_the_attacker_may_not_enter():
    s = duel(attacker=100, defender=20)
    s.tiles[at(1, 0)].controller = "britain"  # neither friend nor enemy of germany
    assert not fight(s).took_hex
    assert s.units["g1"].hex == at(0, 0)


def british_in_france(owners):
    """A weak British army on French land, attacked from the west by Germany."""
    s = tiny_state(["ppp", "ppp"], owners, [("g1", "germany", 0, 0), ("b1", "britain", 1, 0)],
                   war=[("germany", "britain"), ("germany", "france")])
    s.units["b1"].strength = 30
    return s


def test_a_beaten_army_falls_back_onto_friendly_land():
    s = british_in_france(["GFF", "GGG"])
    result = resolve_attack(s, s.units["g1"], s.units["b1"], "assault")
    assert result.took_hex and not result.defender_destroyed
    assert s.units["b1"].hex == at(2, 0)
    assert s.tiles[at(2, 0)].controller == "france"


def test_retreat_prefers_its_own_land_to_a_friends_farther_off():
    s = british_in_france(["GFF", "GBG"])
    s.tiles[at(1, 1)].controller = "britain"  # nearer the attacker than the French hex
    resolve_attack(s, s.units["g1"], s.units["b1"], "assault")
    assert s.units["b1"].hex == at(1, 1)


def test_the_event_log_records_battles_and_nothing_for_a_refused_attack():
    s = duel()
    refused(s, "germany", Attack("g1", at(2, 0), "assault"))
    events = apply_action(s, "germany", Attack("g1", at(1, 0), "assault"))
    assert s.events == events and s.events[0].kind == "battle"

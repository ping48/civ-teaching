// The drawer's account of what is picked on the map: one's own army with its
// orders, the choice of how hard to attack, or any other place.

import { button, element, facts } from "./dom.js";
import { canAct } from "./map.js";
import { TERRAINS, holderOf, placeName, tileAt, unitAt } from "./places.js";

const HARD_GROUND = "fhms"; // the ground that shelters a defender
const UNIT_KINDS = { army: "Army", heavy_artillery: "Heavy artillery", tank_corps: "Tank corps" };
const COMMITMENTS = [
  ["probe", "Probe", "A small attack to test their line. It costs the fewest men and shells, "
    + "and seldom takes any ground."],
  ["assault", "Assault", "A full attack. Expect thousands of dead and wounded, even if it works."],
  ["all_out", "All-out attack", "Everything you have, and by far the most men and shells lost. "
    + "Against a dug-in enemy it will usually cost many times what it gains."],
];

/**
 * picked: {unit, target, lookedAt, busy, enemies}: the selected army, the hex it may
 * attack, the hex looked at if no army is selected, whether an order is under way, and
 * how many enemies are in reach.
 * orders: {attack(commitment), cancelAttack(), entrench(), deselect()}.
 */
export function describeSelection(view, picked, orders) {
  const { unit, target, lookedAt } = picked;
  if (unit && target) return commitmentChooser(view, picked, orders);
  if (unit) return ownArmy(view, picked, orders);
  if (lookedAt) return place(view, lookedAt);
  return [element("h2", {}, "Map"), element("p", { className: "hint" },
    "Drag to move the map and scroll to zoom."
    + (view.phase === "war" ? " Click one of your armies to give it orders; a pale dot marks "
      + "those that can still act this month." : ""))];
}

function ownArmy(view, { unit, busy, enemies }, { entrench, deselect }) {
  const able = canAct(unit, view);
  let hint = "This army has no moves left this month.";
  if (able) {
    hint = "Click a marked hex to move there."
      + (enemies ? " Click an enemy army ringed in red to attack it." : "");
  } else if (view.phase !== "war") hint = "";
  return [
    element("h2", {}, UNIT_KINDS[unit.kind]),
    facts([...armyFacts(unit), ["Moves left", unit.moves_left],
      ["Where", placeName(view, unit.hex)]]),
    unit.supplied ? "" : element("p", { className: "warning" },
      "Cut off from supply. It fights far worse until your side holds land all the way to it."),
    element("p", { className: "hint" }, hint),
    element("div", { className: "buttons" },
      button("Dig in (E)", entrench, { disabled: !able || busy }),
      button("Deselect (Esc)", deselect)),
  ];
}

function place(view, hex) {
  const unit = unitAt(view, hex);
  return [
    element("h2", {}, placeName(view, hex)),
    element("p", {}, holderOf(view, hex)),
    ...(unit ? [element("h3", {}, `${UNIT_KINDS[unit.kind]} of ${view.countries[unit.owner].name}`),
      facts(armyFacts(unit))] : []),
  ];
}

/** How hard to attack, with an honest word on the cost. The server makes no
 *  forecast, so there are no figures but those of the enemy that can be seen. */
function commitmentChooser(view, { unit, target, busy }, { attack, cancelAttack }) {
  const enemy = unitAt(view, target);
  const tile = tileAt(view, target);
  const warnings = [enemy.entrench
    ? "This enemy is dug in. Men attacking trenches are cut down in the open: expect to lose "
      + "many more men than you kill, and probably to gain no ground."
    : "This enemy is not dug in, but attacking is still costly: expect to lose about as many men "
      + "as you kill, or more."];
  if (HARD_GROUND.includes(tile.terrain)) {
    warnings.push(`The ground (${TERRAINS[tile.terrain].toLowerCase()}) shelters the defender.`);
  }
  if (tile.city) {
    warnings.push(`If ${view.cities[tile.city].name} has a fortress, its walls protect the `
      + "defender too.");
  }
  return [
    element("h2", {}, `Attack the army of ${view.countries[enemy.owner].name}?`),
    facts([["Enemy strength", enemy.strength], ["Dug in", digging(enemy)],
      ["Your strength", unit.strength], ["Your munitions", view.you.munitions]]),
    element("p", { className: "warning" }, warnings.join(" ")),
    element("ul", { className: "commitments" }, ...COMMITMENTS.map(([id, name, meaning]) =>
      element("li", {}, button([element("strong", {}, name), element("span", {}, meaning)],
        () => attack(id), { disabled: busy })))),
    button("Do not attack (Esc)", cancelAttack),
  ];
}

function armyFacts(unit) {
  return [["Strength", unit.strength], ["Dug in", digging(unit)]];
}

function digging(unit) {
  return unit.entrench ? `Yes, level ${unit.entrench}` : "No";
}

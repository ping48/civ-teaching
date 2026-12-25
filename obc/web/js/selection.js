// The drawer's account of what is picked on the map: one's own army with its
// orders, the choice of how hard to attack, or any other place.

import { button, element, facts } from "./dom.js";
import { TERRAINS, UNIT_KINDS, canAct, holderOf, inText, placeName, tileAt, unitAt } from "./places.js";

const HARD_GROUND = "fhms"; // the ground that shelters a defender
const MUCH_WEAKER = 0.5; // the enemy's strength as a share of one's own
const STRONGER = 1.25;

/**
 * picked: {unit, target, lookedAt, busy, enemies, stations}: the selected army, the hex it may
 * attack, the hex looked at if no army is selected, whether an order is under way, and
 * how many enemies are in reach and how many cities only by rail.
 * orders: {attack(commitment), cancelAttack(), entrench(), deselect(), openCity(id)}.
 */
export function describeSelection(view, picked, orders) {
  const { unit, target, lookedAt } = picked;
  if (unit && target) return commitmentChooser(view, picked, orders);
  if (unit) return ownArmy(view, picked, orders);
  if (lookedAt) return place(view, lookedAt, orders);
  return [element("h2", {}, "Map"), element("p", { className: "hint" },
    "Drag to move the map and scroll to zoom."
    + (view.phase === "war" ? " Click one of your armies to give it orders; a pale dot marks "
      + "those that can still act this month." : ""))];
}

function ownArmy(view, { unit, busy, enemies, stations }, { entrench, deselect, openCity }) {
  const able = canAct(unit, view);
  let hint = "This army has no moves left this month.";
  if (able) {
    hint = "Click a marked hex to move there. Next to an enemy army it has to stop, and can attack "
      + "from there next month."
      + (enemies ? " Click an enemy army ringed in red to attack it now." : "")
      + (stations ? " It can go by rail to a city marked with a blue ring and track. The journey "
        + "takes the whole month." : "");
  } else if (view.phase !== "war") hint = "";
  return [
    element("h2", {}, UNIT_KINDS[unit.kind]),
    ...view.people.filter((person) => person.unit === unit.id).map((person) =>
      element("p", { className: "followed" }, `${person.name} serves in this army.`)),
    facts([...armyFacts(view, unit), ["Moves left", unit.moves_left],
      ["Where", placeName(view, unit.hex)]]),
    unit.supplied ? "" : element("p", { className: "warning" },
      "Cut off from supply. It fights far worse until your side holds land all the way to it."),
    element("p", { className: "hint" }, hint),
    element("div", { className: "buttons" },
      unit.can_entrench ? button("Dig in (E)", entrench, { disabled: busy }) : "",
      button("Deselect (Esc)", deselect), cityButton(view, unit.hex, openCity)),
  ];
}

function place(view, hex, { openCity }) {
  const unit = unitAt(view, hex);
  return [
    element("h2", {}, placeName(view, hex)),
    element("p", {}, holderOf(view, hex)),
    ...(unit ? [element("h3", {}, `${UNIT_KINDS[unit.kind]} of ${inText(view.countries[unit.owner].name)}`),
      facts(armyFacts(view, unit))] : []),
    cityButton(view, hex, openCity),
  ];
}

function cityButton(view, hex, openCity) {
  const city = view.cities[tileAt(view, hex).city];
  return city?.controller === view.country
    ? button(`Orders for ${city.name}`, () => openCity(city.id)) : "";
}

/** How hard to attack, with an honest word on the cost. */
function commitmentChooser(view, { unit, target, busy }, { attack, cancelAttack }) {
  const enemy = unitAt(view, target);
  const { terrain, city } = tileAt(view, target);
  const cityName = city && view.cities[city].name;
  return [
    element("h2", {}, `Attack the army of ${inText(view.countries[enemy.owner].name)}?`),
    facts([["Enemy strength", strength(view, enemy)], ["Dug in", digging(enemy)],
      ["Your strength", strength(view, unit)],
      ["Your munitions", `${view.you.munitions} ${view.measured_in.munitions}`]]),
    ...view.people.filter((person) => person.unit === unit.id).map((person) =>
      element("p", { className: "followed" }, `${person.name} will go with it.`)),
    element("p", { className: "warning" }, attackWarning({ unit, enemy, terrain, cityName })),
    element("ul", { className: "commitments" }, ...commitmentsAgainst(unit, enemy, view).map(
      ({ id, name, meaning, warning }) => element("li", {}, button([
        element("strong", {}, name), element("span", {}, meaning),
        warning ? element("span", { className: "error" }, warning) : ""],
        () => attack(id), { disabled: busy })))),
    button("Do not attack (Esc)", cancelAttack),
  ];
}

/** What attacking this enemy is likely to be like, from what can be seen of it. The
 *  server makes no forecast, so this gives no figures, and it hedges: research, morale
 *  and guns, which count too, change with the years. */
export function attackWarning({ unit, enemy, terrain, cityName }) {
  const parts = [bargain(unit, enemy)];
  if (HARD_GROUND.includes(terrain)) {
    parts.push(`The ground (${TERRAINS[terrain].toLowerCase()}) shelters the defender.`);
  }
  if (cityName) parts.push(`If ${cityName} has a fortress, its walls protect the defender too.`);
  if (!unit.supplied) parts.push("Your army is cut off from supply and will fight far worse.");
  return parts.join(" ");
}

function bargain(unit, enemy) {
  const share = enemy.strength / unit.strength;
  const weak = share <= MUCH_WEAKER;
  const strong = share >= STRONGER;
  if (enemy.entrench >= 2) {
    return weak
      ? "This enemy is much weaker than your army, but well dug in. Its trenches make up for much "
        + "of that: attackers often lose more men than they kill."
      : `This enemy is ${strong ? "stronger than your army and " : ""}well dug in. Men attacking `
        + "trenches usually lose many more men than they kill, often for no ground at all. New "
        + "weapons and methods can change that, but seldom make it cheap.";
  }
  if (enemy.entrench) {
    return weak
      ? "This enemy is much weaker than your army, but has begun to dig in. You can often drive "
        + "such an enemy back, though it may cost you as many men as it costs them."
      : `This enemy is ${strong ? "stronger than your army and " : ""}beginning to dig in. Even `
        + "shallow trenches help: attackers often lose clearly more men than they kill.";
  }
  if (weak) {
    return "This enemy is much weaker than your army and not dug in. A full attack can often drive "
      + "it back and hurt it more than you, but it will still cost lives.";
  }
  return strong
    ? "This enemy is not dug in, but it is stronger than your army. You will often lose more men "
      + "than you kill."
    : "This enemy is about as strong as your army and not dug in. Losses on both sides are often "
      + "similar, and seldom small.";
}

/** The ways to attack, what each means against this enemy, and a warning if there are too
 *  few shells for it: [{id, name, meaning, warning}]. */
export function commitmentsAgainst(unit, enemy, { you, attack_shells: uses }) {
  const costly = enemy.entrench >= 2 && enemy.strength > unit.strength * MUCH_WEAKER;
  return [
    { id: "probe", name: "Probe", meaning: "A small attack to test their line. It costs the "
      + "fewest men and shells, and seldom takes any ground." },
    { id: "assault", name: "Assault", meaning: "A full attack. Expect thousands of dead and "
      + "wounded, even if it works." },
    { id: "all_out", name: "All-out attack", meaning: "Everything you have. It hits hardest, and "
      + "costs the most men and shells."
      + (costly ? " Against trenches like these it often costs many times what it gains." : "") },
  ].map((way) => ({ ...way, warning: you.munitions < uses[way.id]
    ? "You have too few shells for this. It will be weaker, and cost you more men." : "" }));
}

function armyFacts(view, unit) {
  return [["Strength", strength(view, unit)], ["Dug in", digging(unit)]];
}

function strength(view, unit) {
  return `${unit.strength} ${view.measured_in.strength}`;
}

function digging(unit) {
  return unit.entrench ? `Yes, level ${unit.entrench}` : "No";
}

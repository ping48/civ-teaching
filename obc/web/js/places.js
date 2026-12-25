// What is where in a view, and what to call it.

export const TERRAINS = { ".": "Sea", p: "Plain", f: "Forest", h: "Hills", m: "Mountains",
  s: "Marsh", d: "Desert" };

export const UNIT_KINDS = { army: "Army", heavy_artillery: "Heavy artillery",
  tank_corps: "Tank corps" };

export function tileAt(view, hex) {
  return view.tiles[hex.join(",")];
}

export function unitAt(view, hex) {
  return Object.values(view.units).find((unit) => sameHex(unit.hex, hex));
}

export function sameHex([aq, ar], [bq, br]) {
  return aq === bq && ar === br;
}

export function placeName(view, hex) {
  const { city, terrain } = tileAt(view, hex);
  return city ? `${view.cities[city].name} (${TERRAINS[terrain].toLowerCase()})` : TERRAINS[terrain];
}

export function holderOf(view, hex) {
  const { owner, controller, terrain } = tileAt(view, hex);
  if (terrain === ".") return "";
  if (owner === "neutral") return "Neutral country, closed to all armies";
  const name = view.countries[owner].name;
  return controller === owner ? name : `${name}, held by ${view.countries[controller].name}`;
}

/** Whether an army is the player's and still has moves this month. */
export function canAct(unit, view) {
  return view.phase === "war" && unit.owner === view.country && unit.moves_left > 0;
}

/** An army as anyone who sees it knows it. */
export function describeArmy(view, { kind, owner, strength, entrench }) {
  const dugIn = entrench ? `dug in to level ${entrench}` : "not dug in";
  return `${UNIT_KINDS[kind]} of ${inText(view.countries[owner].name)}, strength ${strength} `
    + `${view.measured_in.strength}, ${dugIn}`;
}

/** The hex [q, r] to open the map at: the player's capital, or if that has been given
 *  up a city or an army that is left, or else the middle of the map. */
export function homeOf({ country, cities, units, tiles }) {
  const all = Object.values(cities);
  const home = all.find((city) => city.capital && city.owner === country)
    ?? all.find((city) => city.controller === country)
    ?? Object.values(units).find((unit) => unit.owner === country);
  if (home) return home.hex;
  const hexes = Object.keys(tiles).map((key) => key.split(",").map(Number));
  return [0, 1].map((axis) => hexes.reduce((sum, hex) => sum + hex[axis], 0) / hexes.length);
}

/** A country's name within a sentence, or at the start of one: "the Ottoman Empire". */
export function inText(name, atStart = false) {
  const article = /Empire|States/.test(name) ? (atStart ? "The " : "the ") : "";
  return article + name;
}

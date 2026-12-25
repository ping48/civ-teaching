// What is where in a view, and what to call it.

export const TERRAINS = { ".": "Sea", p: "Plain", f: "Forest", h: "Hills", m: "Mountains",
  s: "Marsh", d: "Desert" };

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

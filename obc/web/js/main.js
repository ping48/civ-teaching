// The page: the start screen, and around the map the top bar, the drawer and the
// keys. The game itself is always the last view the server sent. The only things
// kept here are what the player has picked and whether an order is under way.

import * as api from "./api.js";
import { distance } from "./hex.js";
import { COUNTRY_COLOURS, canAct, createMap } from "./map.js";

const FIGURES = [
  ["manpower", "Manpower", "Men who can still be called up, in thousands"],
  ["industry", "Industry", "What the cities and factories can make in a month"],
  ["munitions", "Munitions", "Shells in store. Every attack uses some"],
  ["food", "Food", "Food in store"],
  ["army_morale", "Army morale", "How willing the soldiers are to go on"],
  ["will", "Will at home", "How willing the people at home are to go on"],
  ["stability", "Government stability", "How firmly the government holds on to power"],
];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
  "September", "October", "November", "December"];
const TERRAINS = { ".": "Sea", p: "Plain", f: "Forest", h: "Hills", m: "Mountains", s: "Marsh",
  d: "Desert" };
const HARD_GROUND = "fhms"; // the ground that shelters a defender
const UNIT_KINDS = { army: "Army", heavy_artillery: "Heavy artillery", tank_corps: "Tank corps" };
const COMMITMENTS = [
  ["probe", "Probe", "A small attack to test their line. It costs the fewest men and shells, "
    + "and seldom takes any ground."],
  ["assault", "Assault", "A full attack. Expect thousands of dead and wounded, even if it works."],
  ["all_out", "All-out attack", "Everything you have, and by far the most men and shells lost. "
    + "Against a dug-in enemy it will usually cost many times what it gains."],
];

const byId = (id) => document.getElementById(id);

let gameId = null; // null on the start screen
let view = null;
let busy = false; // an order is with the server
let unitId = null; // the player's army that is selected
let target = null; // the hex of the enemy army it may attack, while the player decides how
let lookedAt = null; // the hex shown in the drawer when no army is selected

const map = createMap(byId("map"), {
  onSelectUnit: (unit) => selectUnit(unit.id),
  onHexClick: clickHex,
  onHover: showTooltip,
});
let destinations = new Set(); // where the selected army can go, as "q,r"

// ---- Opening a game. Its id is in the address, so reloading the page resumes it.

window.addEventListener("hashchange", openFromAddress);
openFromAddress();

async function openFromAddress() {
  const id = location.hash.slice(1);
  gameId = id || null;
  view = null;
  clearNotice();
  showTooltip(null);
  byId("game").hidden = true;
  byId("start").hidden = true;
  if (!id) {
    await openStart();
    return;
  }
  try {
    const opened = await api.getView(id);
    if (gameId !== id) return; // the player has gone elsewhere meanwhile
    byId("game").hidden = false;
    pick({});
    show(opened);
    map.centreOn(homeOf(view));
  } catch (error) {
    if (gameId !== id) return;
    gameId = null;
    await openStart(error);
  }
}

function homeOf({ country, cities }) {
  const all = Object.values(cities);
  return all.find((city) => city.capital && city.owner === country).hex;
}

async function openStart(problem = null) {
  byId("start").hidden = false;
  showStartError(problem);
  try {
    const [countries, games] = await Promise.all([api.listCountries(), api.listGames()]);
    const names = Object.fromEntries(countries.map(({ id, name }) => [id, name]));
    byId("countries").replaceChildren(...countries.map(countryCard));
    byId("saved").hidden = !games.length;
    byId("saved-games").replaceChildren(...games.map((game) => element("li", {},
      element("a", { href: `#${game.id}` }, `${names[game.player]}, ${monthName(game.date)}`),
      element("span", { className: "hint" },
        ` last played ${new Date(game.updated).toLocaleString("en-GB",
          { dateStyle: "medium", timeStyle: "short" })}`))));
  } catch (error) {
    showStartError(error);
  }
}

function countryCard({ id, name, briefing }) {
  const card = element("li", {},
    element("h3", {}, name),
    element("p", {}, briefing),
    button(`Choose ${name}`, () => startGame(id)));
  card.style.setProperty("--country", COUNTRY_COLOURS[id]);
  return card;
}

async function startGame(country) {
  if (busy) return;
  busy = true;
  try {
    location.hash = (await api.createGame(country)).id;
  } catch (error) {
    showStartError(error);
  } finally {
    busy = false;
  }
}

function showStartError(error) {
  byId("start-error").hidden = !error;
  byId("start-error").textContent = error?.message ?? "";
}

// ---- Orders

/** Send an order, and show what came of it. */
async function order(send) {
  if (busy || !view) return;
  const id = gameId;
  busy = true;
  target = null;
  clearNotice();
  showEndTurn();
  try {
    const { events, view: changed } = await send(id);
    if (gameId !== id) return;
    const sameMonth = view.phase === "war" && changed.turn === view.turn;
    show(changed, events.length);
    // After an order in the field, the report belongs next to the map.
    if (sameMonth && events.length) notify(events.map((event) => event.text).join(" "));
  } catch (error) {
    if (gameId !== id) return;
    notify(error.message, true);
    // 409: this page is behind the game, which was played on somewhere else.
    if (error.status === 409) await catchUp(id);
  } finally {
    busy = false;
    if (gameId === id && view) {
      showEndTurn();
      showSelection();
    }
  }
}

async function catchUp(id) {
  try {
    const current = await api.getView(id);
    if (gameId === id) show(current);
  } catch (error) {
    if (gameId === id) notify(error.message, true);
  }
}

function giveOrder(action) {
  return order((id) => api.act(id, action));
}

function endTurn() {
  if (view?.phase !== "war") return;
  const { turn } = view;
  order((id) => api.endTurn(id, turn));
}

function entrench() {
  if (unitId && view.phase === "war") giveOrder({ type: "entrench", unit_id: unitId });
}

function attack(commitment) {
  giveOrder({ type: "attack", unit_id: unitId, target, commitment });
}

// ---- What the player has picked on the map

function clickHex({ q, r }) {
  if (busy) return;
  const hex = [q, r];
  if (destinations.has(hex.join(","))) {
    giveOrder({ type: "move", unit_id: unitId, to: hex });
  } else if (attackable().some((enemy) => sameHex(enemy.hex, hex))) {
    target = hex;
    showSelection();
  } else {
    pick({ hex });
  }
}

function selectUnit(id) {
  if (!busy) pick({ unit: id });
}

/** Select an army, or look at a hex, or neither. */
function pick({ unit = null, hex = null }) {
  unitId = unit;
  lookedAt = hex;
  target = null;
  if (view) showPicked();
}

/** The enemies that the selected army could attack now. */
function attackable() {
  const unit = view.units[unitId];
  if (!unit || !canAct(unit, view) || unit.has_attacked) return [];
  return Object.values(view.units).filter((other) => distance(unit.hex, other.hex) === 1
    && view.countries[other.owner].relation === "war");
}

/** Mark on the map what the selected army can do, and describe it in the drawer. */
async function showPicked() {
  if (!view.units[unitId]) unitId = null;
  const unit = view.units[unitId];
  const shown = view;
  destinations = new Set();
  const marks = { attack: attackable().map((enemy) => enemy.hex), from: unit?.hex ?? null };
  map.setHighlights([], marks);
  showSelection();
  if (!unit || !canAct(unit, view)) return;
  try {
    const hexes = await api.reachable(gameId, unit.id);
    if (view !== shown || unitId !== unit.id) return; // no longer what is asked
    destinations = new Set(hexes.map((hex) => hex.join(",")));
    map.setHighlights(hexes, marks);
  } catch (error) {
    if (view === shown) notify(error.message, true);
  }
}

// ---- Showing the view

/** Show a new view, whose last newEvents events have only just happened. */
function show(newView, newEvents = 0) {
  view = newView;
  map.render(view);
  showTopBar();
  showOverlay();
  showEvents(newEvents);
  showEndTurn();
  showPicked();
}

function showTopBar() {
  byId("date").textContent = monthName(view.date);
  byId("country").textContent = view.you.name;
  byId("country").style.setProperty("--country", COUNTRY_COLOURS[view.country]);
  byId("figures").replaceChildren(...FIGURES.map(([key, label, meaning]) =>
    element("div", { title: meaning },
      element("dt", {}, label), element("dd", {}, view.you[key]))));
}

function showEvents(newEvents) {
  const firstNew = view.events.length - newEvents;
  const items = view.events.map((event, i) =>
    element("li", { className: i >= firstNew ? "new" : "" }, event.text));
  const list = byId("events");
  list.replaceChildren(...(items.length ? items
    : [element("li", { className: "hint" }, "Nothing to report yet.")]));
  list.scrollTop = 0;
  if (newEvents) {
    list.scrollTop = items[firstNew].getBoundingClientRect().top - list.getBoundingClientRect().top;
  }
}

function showEndTurn() {
  const endButton = byId("end-turn");
  endButton.hidden = view.phase !== "war";
  endButton.disabled = busy;
  endButton.textContent = busy ? "Please wait" : `End ${monthName(view.date)} (Enter)`;
}

/** The crisis or the ending, plainly for now: Task 21 gives them screens of their own. */
function showOverlay() {
  const overlay = byId("overlay");
  overlay.hidden = view.phase === "war";
  if (view.phase === "crisis") overlay.replaceChildren(...crisisStep(view.crisis));
  if (view.phase === "ended") overlay.replaceChildren(...ending(view.verdict));
  overlay.scrollTop = 0;
}

function crisisStep({ date, title, narrative, options }) {
  return [
    element("p", { className: "hint" }, date),
    element("h2", {}, title),
    element("p", {}, narrative),
    element("h3", {}, "What will your government do?"),
    element("ul", {}, ...options.map((option) => element("li", {},
      button([
        element("strong", {}, option.label),
        element("span", {}, option.description),
        ...Object.entries(option.trust).map(([country, change]) => element("span",
          { className: "hint" }, `${view.countries[country].name}: trust ${change}`)),
      ], () => giveOrder({ type: "crisis_choice", option_id: option.id }))))),
  ];
}

function ending({ summary, measures }) {
  return [
    element("h2", {}, "The war is over"),
    element("p", {}, summary),
    ...measures.map((measure) => element("p", {}, measure.sentence)),
  ];
}

// ---- The drawer's account of what is picked

function showSelection() {
  const unit = view.units[unitId];
  let content;
  if (unit && target) content = commitmentChooser(unit, unitAt(target));
  else if (unit) content = ownArmy(unit);
  else if (lookedAt) content = place(lookedAt);
  else {
    content = [element("h2", {}, "Map"), element("p", { className: "hint" },
      "Drag to move the map and scroll to zoom."
      + (view.phase === "war" ? " Click one of your armies to give it orders; a pale dot marks "
        + "those that can still act this month." : ""))];
  }
  byId("selection").replaceChildren(...content);
  byId("feed").hidden = Boolean(target); // so that all three commitments fit on a small screen
}

function ownArmy(unit) {
  const able = canAct(unit, view);
  const enemies = attackable().length;
  let hint = "This army has no moves left this month.";
  if (able) {
    hint = "Click a marked hex to move there."
      + (enemies ? " Click an enemy army ringed in red to attack it." : "");
  } else if (view.phase !== "war") hint = "";
  return [
    element("h2", {}, UNIT_KINDS[unit.kind]),
    facts([...armyFacts(unit), ["Moves left", unit.moves_left], ["Where", placeName(unit.hex)]]),
    unit.supplied ? "" : element("p", { className: "warning" },
      "Cut off from supply. It fights far worse until your side holds land all the way to it."),
    element("p", { className: "hint" }, hint),
    element("div", { className: "buttons" },
      button("Dig in (E)", entrench, { disabled: !able || busy }),
      button("Deselect (Esc)", () => pick({}))),
  ];
}

function place(hex) {
  const unit = unitAt(hex);
  return [
    element("h2", {}, placeName(hex)),
    element("p", {}, holderOf(hex)),
    ...(unit ? [element("h3", {}, `${UNIT_KINDS[unit.kind]} of ${view.countries[unit.owner].name}`),
      facts(armyFacts(unit))] : []),
  ];
}

/** How hard to attack, with an honest word on the cost. The server makes no
 *  forecast, so there are no figures but those of the enemy that can be seen. */
function commitmentChooser(unit, enemy) {
  const tile = tileAt(enemy.hex);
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

function cancelAttack() {
  target = null;
  showSelection();
}

function armyFacts(unit) {
  return [["Strength", unit.strength], ["Dug in", digging(unit)]];
}

function digging(unit) {
  return unit.entrench ? `Yes, level ${unit.entrench}` : "No";
}

// ---- Places and names

function tileAt(hex) {
  return view.tiles[hex.join(",")];
}

function unitAt(hex) {
  return Object.values(view.units).find((unit) => sameHex(unit.hex, hex));
}

function sameHex([aq, ar], [bq, br]) {
  return aq === bq && ar === br;
}

function placeName(hex) {
  const { city, terrain } = tileAt(hex);
  return city ? `${view.cities[city].name} (${TERRAINS[terrain].toLowerCase()})` : TERRAINS[terrain];
}

function holderOf(hex) {
  const { owner, controller, terrain } = tileAt(hex);
  if (terrain === ".") return "";
  if (owner === "neutral") return "Neutral country, closed to all armies";
  const name = view.countries[owner].name;
  return controller === owner ? name : `${name}, held by ${view.countries[controller].name}`;
}

function monthName(date) {
  const [year, month] = date.split("-");
  return `${MONTHS[month - 1]} ${year}`;
}

function showTooltip(hex, at) {
  const tooltip = byId("tooltip");
  tooltip.hidden = !hex || !view;
  if (tooltip.hidden) return;
  const spot = [hex.q, hex.r];
  tooltip.textContent = [holderOf(spot), placeName(spot)].filter(Boolean).join(" \u2013 ");
  // Keep it clear of the pointer and inside the window.
  const { width, height } = tooltip.getBoundingClientRect();
  tooltip.style.left = `${Math.min(at.x + 16, innerWidth - width - 4)}px`;
  tooltip.style.top = `${Math.min(at.y + 18, innerHeight - height - 4)}px`;
}

// ---- The line of news or trouble above the map

function notify(text, isError = false) {
  const notice = byId("notice");
  notice.className = isError ? "error" : "";
  notice.replaceChildren(element("span", {}, text), button("Dismiss", clearNotice));
  notice.hidden = false;
}

function clearNotice() {
  byId("notice").hidden = true;
}

// ---- Keys and buttons

byId("end-turn").addEventListener("click", endTurn);

document.addEventListener("keydown", (event) => {
  if (!view || event.ctrlKey || event.altKey || event.metaKey) return;
  if (event.repeat) {
    // A key held down must not end month after month.
    if (event.key === "Enter") event.preventDefault();
    return;
  }
  if (event.key === "Escape") {
    if (target) cancelAttack();
    else pick({});
  } else if (event.key.toLowerCase() === "e") {
    entrench();
  } else if (event.key === "Enter" && !target && !event.target.closest("button, a")) {
    endTurn();
  }
});

// ---- Building the page

/** An element with these properties, holding these elements or texts. */
function element(tag, properties = {}, ...children) {
  const made = Object.assign(document.createElement(tag), properties);
  made.append(...children.map((child) => (child instanceof Node ? child : String(child))));
  return made;
}

function button(label, onClick, properties = {}) {
  const made = element("button", { type: "button", ...properties }, ...[label].flat());
  made.addEventListener("click", onClick);
  return made;
}

function facts(entries) {
  return element("dl", { className: "facts" }, ...entries.flatMap(([name, value]) =>
    [element("dt", {}, name), element("dd", {}, value)]));
}

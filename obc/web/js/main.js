// The page: the start screen, and around the map the top bar, the drawer and the
// keys. The game itself is always the last view the server sent. The only things
// kept here are what the player has picked and whether an order is under way.

import * as api from "./api.js";
import { byId, button, element, monthName } from "./dom.js";
import { distance } from "./hex.js";
import { COUNTRY_COLOURS, canAct, createMap } from "./map.js";
import { describeArmy, holderOf, homeOf, placeName, sameHex, unitAt } from "./places.js";
import { describeSelection } from "./selection.js";
import { openStart } from "./start.js";

const FIGURES = [
  ["manpower", "Manpower", "Men who can still be called up, in thousands"],
  ["industry", "Industry", "What the cities and factories can make in a month"],
  ["munitions", "Munitions", "Shells in store. Every attack uses some"],
  ["food", "Food", "Food in store"],
  ["army_morale", "Army morale", "How willing the soldiers are to go on"],
  ["will", "Will at home", "How willing the people at home are to go on"],
  ["stability", "Government stability", "How firmly the government holds on to power"],
];

let gameId = null; // null on the start screen
let view = null;
let underWay = null; // the order that is with the server: a token of its own, or null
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
  underWay = null; // an order for a game that was left is no longer waited for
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

// ---- Orders

/** Send an order, and show what came of it. */
async function order(send) {
  if (underWay || !view) return;
  const id = gameId;
  const mine = {};
  underWay = mine;
  target = null;
  clearNotice();
  showEndTurn();
  showSelection();
  try {
    const { events, view: changed } = await send(id);
    if (underWay !== mine) return;
    const sameMonth = view.phase === "war" && changed.turn === view.turn;
    show(changed, events.length);
    // After an order in the field, the report belongs next to the map.
    if (sameMonth && events.length) notify(events.map((event) => event.text).join(" "));
  } catch (error) {
    if (underWay !== mine) return;
    notify(error.message, true);
    // 409: this page is behind the game, which was played on somewhere else.
    if (error.status === 409) await catchUp(id);
  } finally {
    if (underWay === mine) {
      underWay = null;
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
  if (underWay) return;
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
  if (!underWay) pick({ unit: id });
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
  endButton.disabled = Boolean(underWay);
  endButton.textContent = underWay ? "Please wait" : `End ${monthName(view.date)} (Enter)`;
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

/** Describe in the drawer what is picked. */
function showSelection() {
  const picked = { unit: view.units[unitId], target, lookedAt, busy: Boolean(underWay),
    enemies: attackable().length };
  byId("selection").replaceChildren(...describeSelection(view, picked,
    { attack, cancelAttack, entrench, deselect: () => pick({}) }));
  byId("feed").hidden = Boolean(target); // so that all three commitments fit on a small screen
}

function cancelAttack() {
  target = null;
  showSelection();
}

// ---- What is under the pointer

function showTooltip(hex, at) {
  const tooltip = byId("tooltip");
  tooltip.hidden = !hex || !view;
  if (tooltip.hidden) return;
  const spot = [hex.q, hex.r];
  const unit = unitAt(view, spot);
  tooltip.replaceChildren(
    element("div", {},
      [holderOf(view, spot), placeName(view, spot)].filter(Boolean).join(" \u2013 ")),
    unit ? element("strong", {}, describeArmy(view, unit)) : "");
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

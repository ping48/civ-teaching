// The page: the start screen, and around the map the top bar, the drawer and the
// keys. The game itself is always the last view the server sent. The only things
// kept here are what the player has picked and whether an order is under way.

import * as api from "./api.js";
import { beginningPage, crisisPage } from "./crisis.js";
import { byId, button, element, monthName, questionOpen, takeBackQuestion } from "./dom.js";
import { endingPage } from "./ending.js";
import { distance } from "./hex.js";
import { keyAction } from "./keys.js";
import { closeLetters, isReading, openLetters } from "./letters.js";
import { COUNTRY_COLOURS, createMap } from "./map.js";
import { canAct, describeArmy, holderOf, homeOf, placeName, sameHex, unitAt } from "./places.js";
import { describeSelection } from "./selection.js";
import { createPanels } from "./panels.js";
import { awaitsOrders } from "./panels/strip.js";
import { closeRealWar, isReadingRealWar, openRealWar, READ_REAL_WAR, realWarButton,
  realWarPanel } from "./realwar.js";
import { openStart } from "./start.js";

const FIGURES = [
  ["manpower", "Manpower", "Men who can still be called up"],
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
let warHasBegun = false; // the crisis has just ended in war, and the player reads how
let unitId = null; // the player's army that is selected
let target = null; // the hex of the enemy army it may attack, while the player decides how
let lookedAt = null; // the hex shown in the drawer when no army is selected

const map = createMap(byId("map"), {
  onSelectUnit: (unit) => selectUnit(unit.id),
  onHexClick: clickHex,
  onHover: showTooltip,
});
let destinations = new Set(); // where the selected army can march or sail, as "q,r"
let stations = new Set(); // and where only the railway takes it
const panels = createPanels({ giveOrder, nextArmy, showArmy, endTurn });

// ---- Opening a game. Its id is in the address, so reloading the page resumes it.

window.addEventListener("hashchange", openFromAddress);
openFromAddress();

async function openFromAddress() {
  const id = location.hash.slice(1);
  gameId = id || null;
  view = null;
  underWay = null; // an order for a game that was left is no longer waited for
  clearNotice();
  closeLetters();
  closeRealWar();
  showTooltip(null);
  byId("game").hidden = true;
  byId("page").hidden = true;
  byId("start").hidden = true;
  if (!id) {
    await openStart();
    return;
  }
  try {
    const opened = await api.getView(id);
    if (gameId !== id) return; // the player has gone elsewhere meanwhile
    warHasBegun = false;
    panels.reset();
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

/** Send an order, and show what came of it. report(text, isError) is told of it in words.
 *  monthEnded: the order is to end the month, which brings letters. */
async function order(send, report = notify, monthEnded = false) {
  if (underWay || !view) return;
  const id = gameId;
  const mine = {};
  underWay = mine;
  target = null;
  clearNotice();
  showDrawer();
  try {
    const { events, view: changed } = await send(id);
    if (underWay !== mine) return;
    const sameMonth = view.phase === "war" && changed.phase === "war"
      && changed.turn === view.turn; // else a page or the feed tells the news
    show(changed);
    if (monthEnded) openLetters(view.letters);
    if (!sameMonth && view.phase === "war") panels.open("month");
    else if (sameMonth && events.length) report(events.map(({ text }) => text).join(" "), false);
  } catch (error) {
    if (underWay !== mine) return;
    report(error.message, true);
    // 409: this page is behind the game, which was played on somewhere else.
    if (error.status === 409) await catchUp(id);
  } finally {
    if (underWay === mine) {
      underWay = null;
      showDrawer();
      if (!byId("page").hidden) focusHeading(); // the page could not hold it while inert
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

function giveOrder(action, report) {
  return order((id) => api.act(id, action), report);
}

function endTurn() {
  if (view?.phase !== "war") return;
  const { turn } = view;
  order((id) => api.endTurn(id, turn), notify, true);
}

function entrench() {
  if (view.units[unitId]?.can_entrench) giveOrder({ type: "entrench", unit_id: unitId });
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
  } else if (stations.has(hex.join(","))) {
    giveOrder({ type: "rail", unit_id: unitId, to: hex });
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

/** Select an army that waits for orders: the one after the selected one, and round again. */
function nextArmy() {
  const able = Object.values(view.units).filter((unit) => awaitsOrders(unit, view));
  const next = able[(able.findIndex((unit) => unit.id === unitId) + 1) % able.length];
  if (!next || underWay) return;
  map.lookAt(next.hex);
  pick({ unit: next.id });
}

function showArmy(id) {
  if (underWay || !view.units[id]) return;
  map.lookAt(view.units[id].hex);
  pick({ unit: id });
}

/** Select an army, or look at a hex, or neither. */
function pick({ unit = null, hex = null }) {
  unitId = unit;
  lookedAt = hex;
  target = null;
  if (!view) return;
  panels.open("map");
  showPicked();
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
  stations = new Set();
  const marks = { attack: attackable().map((enemy) => enemy.hex), from: unit?.hex ?? null };
  map.setHighlights([], marks);
  showSelection();
  if (!unit || !canAct(unit, view)) return;
  try {
    const [hexes, cities] = await Promise.all(
      [api.reachable(gameId, unit.id), api.railway(gameId, unit.id)]);
    if (view !== shown || unitId !== unit.id) return; // no longer what is asked
    destinations = new Set(hexes.map((hex) => hex.join(",")));
    const rail = cities.filter((hex) => !destinations.has(hex.join(",")));
    stations = new Set(rail.map((hex) => hex.join(",")));
    map.setHighlights(hexes, { ...marks, rail });
    showSelection(); // which now knows of the railway
  } catch (error) {
    if (view === shown) notify(error.message, true);
  }
}

// ---- Showing the view

function show(newView) {
  if (view?.phase === "crisis" && newView.phase === "war") warHasBegun = true;
  view = newView;
  map.render(view);
  showTopBar();
  showPage();
  showDrawer();
  showPicked();
}

function showTopBar() {
  byId("date").textContent = monthName(view.date);
  byId("country").textContent = view.you.name;
  byId("country").style.setProperty("--country", COUNTRY_COLOURS[view.country]);
  byId("figures").replaceChildren(...FIGURES.map(([key, label, meaning]) =>
    element("div", { title: meaning },
      element("dt", {}, label), element("dd", {}, view.you[key].toLocaleString("en"),
        element("small", {}, ` ${view.measured_in[key]}`)))));
}

/** The page for this part of the game: the crisis, how the war began, the map or the ending. */
function showPage() {
  let story = null;
  if (view.phase === "crisis") {
    story = crisisPage(view, (id) => giveOrder({ type: "crisis_choice", option_id: id }));
  } else if (view.phase === "ended") {
    story = endingPage(view, () => { location.hash = ""; });
  } else if (warHasBegun) {
    story = beginningPage(view, () => {
      warHasBegun = false;
      showPage();
    });
  }
  byId("game").hidden = Boolean(story);
  byId("page").hidden = !story;
  if (!story) return;
  byId("page-country").textContent = view.you.name;
  byId("page-country").style.setProperty("--country", COUNTRY_COLOURS[view.country]);
  byId("story").replaceChildren(...story);
  byId("page").scrollTop = 0;
  focusHeading();
}

function focusHeading() {
  byId("story").querySelector("h1").focus({ preventScroll: true });
}

function showDrawer() {
  panels.render(view, Boolean(underWay));
  showRealWar();
  byId("page").inert = Boolean(underWay);
  showSelection();
}

/** Draw it again only when it has changed, so as not to fold up what is being read. */
function showRealWar() {
  const box = byId("real-war");
  const account = view.phase === "war" ? JSON.stringify([gameId, view.realwar]) : "";
  if (box.dataset.account === account) return;
  box.dataset.account = account;
  box.replaceChildren(...(account ? [realWarPanel(view.realwar, view.you.name),
    realWarButton("Read larger", view.date)] : []));
}

/** Open the account of any month so far, over a letter if one is open. */
async function readRealWar(month) {
  if (view.phase === "war" && month === view.date) {
    openRealWar(realWarPanel(view.realwar, view.you.name));
    return;
  }
  const id = gameId;
  try {
    const account = await api.getRealMonth(id, month);
    if (gameId === id) openRealWar(realWarPanel(account, view.you.name));
  } catch (error) {
    if (gameId === id) openRealWar(element("p", { className: "error" }, error.message));
  }
}

/** Describe in the drawer what is picked. */
function showSelection() {
  const picked = { unit: view.units[unitId], target, lookedAt, busy: Boolean(underWay),
    enemies: attackable().length, stations: stations.size };
  byId("selection").replaceChildren(...describeSelection(view, picked,
    { attack, cancelAttack, entrench, deselect: () => pick({}), openCity: panels.openCity }));
  byId("drawer").classList.toggle("deciding", Boolean(target));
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

document.addEventListener(READ_REAL_WAR, ({ detail }) => readRealWar(detail));
byId("end-turn").addEventListener("click", (event) => panels.askToEnd({ clicks: event.detail }));

document.addEventListener("keydown", (event) => {
  if (!view || isReading() || isReadingRealWar()) return;
  const control = event.target.closest("button, a, input, select");
  const action = keyAction({
    key: event.key,
    repeat: event.repeat,
    modified: event.ctrlKey || event.altKey || event.metaKey,
    playing: view.phase === "war" && !warHasBegun,
    control: Boolean(control),
    mapControl: Boolean(control?.closest("#selection")),
    question: questionOpen() || panels.isAsking(),
    choosingAttack: Boolean(target),
  });
  if (!action) return;
  event.preventDefault(); // or Enter would also press the button that comes into focus
  if (action === "end-month") panels.askToEnd();
  else if (action === "entrench") entrench();
  else if (action === "cancel-attack") cancelAttack();
  else if (action === "deselect") pick({});
  else if (action === "take-back" && !panels.stopAsking()) takeBackQuestion();
});

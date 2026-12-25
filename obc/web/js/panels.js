// The drawer beside the map: its tabs, the panel that is open, and at the foot what
// still needs attention before the month ends.

import { byId, button, confirmButton, element, monthName } from "./dom.js";
import { cityPanel } from "./panels/city.js";
import { diplomacyPanel } from "./panels/diplomacy.js";
import { feedPanel } from "./panels/feed.js";
import { homefrontPanel } from "./panels/homefront.js";
import { researchPanel } from "./panels/research.js";
import { endOfMonth, outstanding } from "./panels/strip.js";

// "map" is the account of what is picked on the map, which main.js fills in.
const TABS = [["map", "Map"], ["cities", "Cities", cityPanel],
  ["research", "Research", researchPanel], ["home", "Home front", homefrontPanel],
  ["diplomacy", "Diplomacy", diplomacyPanel], ["month", "This month", feedPanel]];
// Where each thing that needs attention is dealt with. Armies are on the map.
const PLACES = { decisions: "home", proposals: "diplomacy", cities: "cities",
  research: "research" };

/**
 * giveOrder(action, report): send an order; report(text, isError) is called with what
 * came of it, if there is anything to say.
 * nextArmy(): select an army that is waiting for orders.
 * endTurn(): end the month, whatever is outstanding.
 */
export function createPanels({ giveOrder, nextArmy, endTurn }) {
  let view = null;
  let busy = false;
  let tab = "map";
  let asking = false; // whether to end the month with things outstanding
  let message = null; // what came of the last order given in a panel: {at, text, isError}
  let ui = freshUi();
  let drawn = null; // the panel on the page, to know whether to keep its place
  let focused = null; // the button that the keyboard was on before it was drawn again

  /** What each panel remembers of what the player has opened in it. */
  function freshUi() {
    return Object.fromEntries(TABS.map(([id]) => [id, {}]));
  }

  /** Forget another game. */
  function reset() {
    tab = "map";
    asking = false;
    message = null;
    ui = freshUi();
  }

  function render(newView, isBusy) {
    view = newView;
    busy = isBusy;
    draw();
  }

  function open(newTab) {
    if (newTab !== tab) message = null;
    tab = newTab;
    asking = false;
    if (view) draw();
  }

  function isAsking() {
    return asking;
  }

  function openCity(id) {
    ui.cities.city = id;
    open("cities");
  }

  /** End the month, but ask first, once, if anything is outstanding. */
  function askToEnd({ clicks = 0, confirmed = false } = {}) {
    const next = endOfMonth({ waiting: outstanding(view), asking, clicks, confirmed });
    if (next === "ignore") return;
    asking = next === "ask";
    if (asking) {
      draw();
      byId("attention").querySelector(".no").focus();
    } else {
      message = null;
      endTurn();
    }
  }

  /** Take back the question. Returns whether there was one. */
  function stopAsking() {
    const was = asking;
    asking = false;
    if (was) draw();
    return was;
  }

  /** Draw the panel again after the player has opened something in it, and bring what
   *  this selector finds to the top. */
  function refresh(show) {
    draw();
    byId("panels").querySelector(show)?.scrollIntoView({ block: "start" });
  }

  async function send(action, at) {
    message = null;
    asking = false;
    await giveOrder(action, (text, isError) => {
      message = { at, text, isError };
    });
  }

  // ---- Drawing

  function draw() {
    const waiting = outstanding(view);
    asking &&= waiting.length > 0; // the last of it may have been dealt with on the map
    drawTabs(waiting);
    drawPanel();
    drawAttention(waiting);
  }

  function drawTabs(waiting) {
    const urgent = new Set(waiting.map(({ about }) => about)
      .filter((about) => about === "decisions" || about === "proposals")
      .map((about) => PLACES[about]));
    byId("tabs").replaceChildren(...TABS.map(([id, name]) => button(name, () => open(id),
      { className: urgent.has(id) ? "urgent" : "", ariaPressed: String(id === tab) })));
  }

  function drawPanel() {
    const body = byId("panels");
    byId("selection").hidden = tab !== "map";
    body.hidden = tab === "map";
    const build = TABS.find(([id]) => id === tab)[2];
    if (!build) {
      drawn = null;
      body.replaceChildren(); // a question left open in it would still hold back the keys
      return;
    }
    const now = document.activeElement;
    if (body.contains(now) && now.matches(":focus-visible")) focused = label(now);
    const place = [tab, ui.cities.city].join();
    const scrolled = place === drawn ? body.scrollTop : 0;
    body.replaceChildren(...build({ view, locked: busy || view.phase !== "war", send, messageAt,
      refresh }, ui[tab]));
    drawn = place;
    body.scrollTop = scrolled;
    if (focused && document.activeElement === document.body) {
      const again = [...body.querySelectorAll("button")].find((b) => label(b) === focused);
      if (!again?.disabled) focused = null; // else once the order is through
      again?.focus({ focusVisible: true });
    }
  }

  function label(control) {
    return control.ariaLabel ?? control.textContent;
  }

  /** What came of the last order, if it was given at this place in the panel. */
  function messageAt(at) {
    if (message?.at !== at) return "";
    return element("p", { className: `message${message.isError ? " error" : ""}`, role: "status" },
      message.text);
  }

  function drawAttention(waiting) {
    const strip = byId("attention");
    const endButton = byId("end-turn");
    strip.hidden = !waiting.length;
    endButton.hidden = view.phase !== "war" || asking;
    endButton.disabled = busy;
    endButton.textContent = busy ? "Please wait" : `End ${monthName(view.date)} (Enter)`;
    byId("stop").replaceChildren(view.can_stop ? confirmButton("End the game here",
      `${view.you.name} is out of the war. If you stop, the game ends for good and shows what `
      + "came of it.", "Yes, end the game", () => giveOrder({ type: "stop" }),
      { disabled: busy }) : "");
    strip.replaceChildren(
      element("p", {}, asking ? "Some things are not settled yet:" : "Still to do:"),
      element("ul", {}, ...waiting.map(({ about, text }) => element("li", {},
        button(text, () => attendTo(about))))),
      // "Go back" stands where the button to end the month was, for whoever clicks twice.
      ...(asking ? [
        button(`End ${monthName(view.date)} anyway`,
          (event) => askToEnd({ clicks: event.detail, confirmed: true }), { className: "go" }),
        button("Go back", (event) => event.detail > 1 || stopAsking(), { className: "no" }),
      ] : []));
  }

  function attendTo(about) {
    if (about === "armies") {
      asking = false;
      nextArmy();
      return;
    }
    if (about === "cities") {
      ui.cities.city = Object.values(view.cities)
        .find((city) => city.controller === view.country && !city.queue.length).id;
    }
    open(PLACES[about]);
  }

  return { render, open, openCity, reset, askToEnd, isAsking, stopAsking };
}

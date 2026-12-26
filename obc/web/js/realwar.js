// "In the real war": what really happened. It always looks different from the game's
// own news, so that no one takes the one for the other.

import { button, byId, element } from "./dom.js";

export const NOT_WRITTEN = "No account has been written for this month yet.";
export const READ_REAL_WAR = "read-real-war"; // an event whose detail is a month like "1915-08"

/** The account that the server sends as view.realwar, or for a single month. name: the
 *  player's country. more: what else belongs at its end. */
export function realWarPanel(account, name, ...more) {
  const { label, general, yours, atrocity_notes: notes, divergences } = account;
  return element("section", { className: "real-war" },
    element("h2", { tabIndex: -1 }, "In the real war: ", element("span", {}, label)),
    ...(general ? told(general) : [element("p", {}, NOT_WRITTEN)]),
    ...(yours ? [element("h3", {}, `The real ${name}`), ...told(yours)] : []),
    ...listUnder("Atrocities and civilian suffering", notes),
    ...listUnder("Where your war differs", divergences),
    ...more);
}

function told({ summary, why }) {
  return [element("p", {}, summary),
    element("details", {}, element("summary", {}, "Why?"), element("p", {}, why))];
}

function listUnder(heading, texts) {
  return texts.length ? [element("h3", {}, heading),
    element("ul", {}, ...texts.map((text) => element("li", {}, text)))] : [];
}

/** The account for the box beside the map, headed as what it is: beside the results of the
 *  month just past, what that month was really like. */
export function lastMonth(view) {
  const { realwar } = view;
  return realwar.month ? { ...realwar, label: `${realwar.label}, the month just past` } : realwar;
}

/** What the box on the main screen shows, as text to compare with what it showed before;
 *  "" for nothing. The box is drawn again only when this changes, so as not to fold up
 *  what is being read. */
export function shownInTheBox(gameId, view) {
  return view.phase === "war" ? JSON.stringify([gameId, view.realwar]) : "";
}

/** The account of the month if the view already has it, or null: then the server is asked. */
export function accountAtHand(view, month) {
  return view.phase === "war" && month === view.realwar.month ? lastMonth(view) : null;
}

/** A button that opens the account of a month over the page; main.js answers it. */
export function realWarButton(label, month) {
  return button(label, (event) => event.target.dispatchEvent(
    new CustomEvent(READ_REAL_WAR, { bubbles: true, detail: month })));
}

/** Show this over the page, letters included. */
export function openRealWar(...content) {
  const card = byId("real-war-card");
  card.replaceChildren(...content, element("div", { className: "buttons" },
    button("Close", closeRealWar)));
  if (!card.open) card.showModal();
  card.scrollTop = 0;
  card.querySelector("h2")?.focus({ preventScroll: true });
}

export function closeRealWar() {
  byId("real-war-card").close();
}

/** Whether the player is reading it. The game's own keys then do nothing. */
export function isReadingRealWar() {
  return byId("real-war-card").open;
}

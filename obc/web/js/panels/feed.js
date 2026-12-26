// "This month": the news of last month, the player's own deeds among it, and of this one so far.

import { button, element } from "../dom.js";
import { letterOf, openLetters } from "../letters.js";

// Only offers made to the player are told as such.
const TO_DECIDE = new Set(["decision_due", "proposal"]);
const LETTERS = new Set(["letter", "death_notice"]);
const BATTLES = new Set(["battle", "move_stopped", "unit_lost",
  "unit_disbanded", "unit_withdrawn"]);
// The server tells only the country itself of these.
const HOME = new Set(["building_built", "unit_built", "research_done", "decision", "hunger",
  "strike", "mutiny"]);
// And these it tells others too.
const HOME_IF_OURS = new Set(["revolution", "blockade", "crisis_move"]);

/** [{name, events}], without empty groups. A kind that is not known is news from abroad. */
export function groupEvents(events, country) {
  const groups = { "For you to decide": [], Letters: [], "Battles and armies": [], "At home": [], Abroad: [] };
  const groupOf = ({ kind, data }) => {
    if (TO_DECIDE.has(kind)) return "For you to decide";
    if (LETTERS.has(kind)) return "Letters";
    const ourCity = kind === "city_taken" && [data.from, data.holder].includes(country);
    if (BATTLES.has(kind) || ourCity) return "Battles and armies";
    return HOME.has(kind) || (HOME_IF_OURS.has(kind) && data.country === country) ? "At home"
      : "Abroad";
  };
  for (const event of events) groups[groupOf(event)].push(event);
  return Object.entries(groups).filter(([, own]) => own.length)
    .map(([name, own]) => ({ name, events: own }));
}

export function feedPanel({ view }) {
  const groups = groupEvents(view.events, view.country);
  return [
    element("h2", {}, "This month"),
    element("p", { className: "hint" }, "What you ordered last month and what came of it, and what has happened since."),
    ...(groups.length ? groups.flatMap(({ name, events }) => [
      element("h3", {}, name),
      element("ul", { className: "events" }, ...events.map((event) =>
        element("li", {}, LETTERS.has(event.kind)
          ? button(event.text, () => openLetters([letterOf(event, view)])) : event.text))),
    ]) : [element("p", {}, "Nothing to report yet.")]),
  ];
}

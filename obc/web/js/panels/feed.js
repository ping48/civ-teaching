// "This month": what has happened since the player last ended a month.

import { element } from "../dom.js";

const BATTLES = new Set(["battle", "city_taken", "move_stopped", "unit_lost",
  "unit_disbanded", "unit_withdrawn"]);
// The server tells only the country itself of these.
const HOME = new Set(["building_built", "unit_built", "research_done", "decision", "hunger",
  "strike", "mutiny"]);
// And these it tells others too.
const HOME_IF_OURS = new Set(["revolution", "blockade", "crisis_move"]);

/** [{name, events}], without empty groups. A kind that is not known is news from abroad. */
export function groupEvents(events, country) {
  const groups = { "Battles and armies": [], "At home": [], Abroad: [] };
  for (const event of events) {
    const { kind, data } = event;
    const isHome = HOME.has(kind) || (HOME_IF_OURS.has(kind) && data.country === country);
    groups[BATTLES.has(kind) ? "Battles and armies" : isHome ? "At home" : "Abroad"].push(event);
  }
  return Object.entries(groups).filter(([, own]) => own.length)
    .map(([name, own]) => ({ name, events: own }));
}

export function feedPanel({ view }) {
  const groups = groupEvents(view.events, view.country);
  return [
    element("h2", {}, "This month"),
    element("p", { className: "hint" }, "What has happened since you last ended a month."),
    ...(groups.length ? groups.flatMap(({ name, events }) => [
      element("h3", {}, name),
      element("ul", { className: "events" }, ...events.map(({ text }) => element("li", {}, text))),
    ]) : [element("p", {}, "Nothing to report yet.")]),
  ];
}

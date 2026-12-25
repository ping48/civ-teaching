// What still needs the player's attention before the month ends.

import { counted } from "../dom.js";
import { canAct } from "../map.js";

/** Whether an army of the player's may be waiting to be told what to do. One that is dug
 *  in and has stayed there this month is doing its work. */
export function awaitsOrders(unit, view) {
  return canAct(unit, view) && (!unit.entrench || unit.has_moved);
}

/** What to do when the player wants to end the month: "end" it, "ask" first, or "ignore"
 *  the click. waiting: what is outstanding. asking: the question is on the page already.
 *  clicks: how many came in quick succession, 0 for a key. confirmed: this is the answer. */
export function endOfMonth({ waiting, asking, clicks, confirmed = false }) {
  if (clicks > 1) return "ignore"; // the first of a double-click has been dealt with
  if (confirmed || (!waiting.length && !asking)) return "end";
  return asking ? "ignore" : "ask";
}

/** [{about, text}], first what will be settled without the player if left alone. */
export function outstanding(view) {
  if (view.phase !== "war") return [];
  const { country, research } = view;
  const offers = view.proposals.filter((proposal) => proposal.to === country).length;
  const armies = Object.values(view.units).filter((unit) => awaitsOrders(unit, view)).length;
  const cities = Object.values(view.cities)
    .filter((city) => city.controller === country && !city.queue.length).length;
  const canResearch = !research.current && research.techs.some((t) => t.status === "available");
  return [
    { about: "decisions", count: view.decisions.length,
      text: `${counted(view.decisions.length, "decision")} to take` },
    { about: "proposals", count: offers, text: `${counted(offers, "offer")} to answer` },
    { about: "armies", count: armies, text: `${counted(armies, "army", "armies")} ${armies === 1 ? "is" : "are"} waiting for orders` },
    { about: "cities", count: cities,
      text: `${counted(cities, "city", "cities")} ${cities === 1 ? "has" : "have"} no orders` },
    { about: "research", count: Number(canResearch), text: "No research chosen" },
  ].filter(({ count }) => count).map(({ about, text }) => ({ about, text }));
}

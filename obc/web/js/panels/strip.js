// What still needs the player's attention before the month ends.

import { counted } from "../dom.js";
import { canAct } from "../map.js";

/** [{about, text}], first what will be settled without the player if left alone. */
export function outstanding(view) {
  if (view.phase !== "war") return [];
  const { country, research } = view;
  const offers = view.proposals.filter((proposal) => proposal.to === country).length;
  const armies = Object.values(view.units).filter((unit) => canAct(unit, view)).length;
  const cities = Object.values(view.cities)
    .filter((city) => city.controller === country && !city.queue.length).length;
  const canResearch = !research.current && research.techs.some((t) => t.status === "available");
  return [
    { about: "decisions", count: view.decisions.length,
      text: `${counted(view.decisions.length, "decision")} to take` },
    { about: "proposals", count: offers, text: `${counted(offers, "offer")} to answer` },
    { about: "armies", count: armies, text: `${counted(armies, "army", "armies")} can still act` },
    { about: "cities", count: cities,
      text: `${counted(cities, "city", "cities")} ${cities === 1 ? "has" : "have"} no orders` },
    { about: "research", count: Number(canResearch), text: "No research chosen" },
  ].filter(({ count }) => count).map(({ about, text }) => ({ about, text }));
}

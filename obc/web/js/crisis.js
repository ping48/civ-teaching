// The July Crisis: a page for each step, and one on how the war has begun.

import { button, element, listed, monthName, onFirstClick } from "./dom.js";
import { inText } from "./places.js";
import { realWarPanel } from "./realwar.js";

/** What the other powers did in the step before this one, as far as the player heard. */
export function newsOfTheLastStep({ country, events }) {
  const moves = events.filter((event) => event.kind === "crisis_move");
  const last = moves.at(-1)?.data.step;
  return moves.filter(({ data }) => data.step === last && data.country !== country)
    .map((event) => event.text);
}

/** What an option is sure to do, in words. */
export function optionConsequences(option, countries) {
  const words = [];
  if (option.mobilizes) words.push("Your armies mobilize");
  if (option.stability) {
    words.push(`Your government's stability ${option.stability > 0 ? "rises" : "falls"}`);
  }
  for (const [id, change] of Object.entries(option.trust)) {
    words.push(`${inText(countries[id].name, true)} trusts you ${change === "rises" ? "more" : "less"}`);
  }
  if (option.readiness) {
    words.push(`Your armies will be ${option.readiness > 0 ? "readier" : "less ready"} if war comes`);
  }
  if (option.unmobilized_cost) {
    words.push("Your government loses stability for each neighbour that mobilizes now while you "
      + "do not");
  }
  return words;
}

/** Two or three sentences on who is at war as the map opens. */
export function howItBegan({ country, countries }) {
  const { name, at_war_with: enemies, allies } = countries[country];
  const names = (some) => listed(some.map((other) => inText(other.name)));
  const all = Object.values(countries).filter((other) => other.id !== country);
  const isAre = (some) => (some.length === 1 ? "is" : "are");
  const start = (text) => text[0].toUpperCase() + text.slice(1);

  const fighting = all.filter((other) => other.at_war_with.length);
  const foes = all.filter((other) => enemies.includes(other.id));
  const friends = all.filter((other) => allies.includes(other.id));
  const beside = fighting.filter((other) => !allies.includes(other.id)
    && !enemies.includes(other.id) && other.at_war_with.some((id) => enemies.includes(id)));
  const out = all.filter((other) => other.playable && !other.at_war_with.length);

  const sentences = [foes.length ? `${inText(name, true)} is at war with ${names(foes)}.`
    : `${inText(name, true)} is not at war. ${start(names(fighting))} ${isAre(fighting)}.`];
  const side = friends.length
    ? `Its ${friends.length === 1 ? "ally is" : "allies are"} ${names(friends)}.`
    : "It has no allies.";
  const shareAll = beside.every((other) => enemies.every((id) => other.at_war_with.includes(id)));
  const common = enemies.length === 1 ? "the same enemy"
    : `${shareAll ? "" : "some of "}the same enemies`;
  sentences.push(beside.length
    ? `${side} ${start(names(beside))} ${isAre(beside)} fighting ${common}.` : side);
  if (out.length) {
    sentences.push(`Of the ${enemies.length ? "" : "other "}great powers, ${names(out)} `
      + `${out.length === 1 ? "has" : "have"} stayed out so far.`);
  }
  return sentences;
}

/** choose(optionId): the player has decided. */
export function crisisPage(view, choose) {
  const { date, title, narrative, options } = view.crisis;
  const news = newsOfTheLastStep(view);
  return [
    element("p", { className: "dateline" }, date),
    element("h1", { tabIndex: -1 }, title),
    ...(news.length ? [
      element("h2", {}, "What the other powers have just done"),
      element("ul", { className: "news" }, ...news.map((text) => element("li", {}, text))),
      element("h2", {}, "Now"),
    ] : []),
    element("p", { className: "narrative" }, narrative),
    element("h2", {}, `What will ${inText(view.you.name)} do?`),
    element("ul", { className: "options" }, ...options.map((option) => {
      const consequences = optionConsequences(option, view.countries);
      return element("li", {}, button([
        element("strong", {}, option.label),
        element("span", {}, option.description),
        consequences.length ? element("span", { className: "consequences" },
          `${consequences.join(". ")}.`) : "",
      ], onFirstClick(() => choose(option.id))));
    })),
    realWarPanel(view.realwar, view.you.name, element("p", { className: "hint" },
      "This is what had really happened before this step. In your game it may have gone another "
      + "way.")),
  ];
}

/** openMap(): the player has read it. */
export function beginningPage(view, openMap) {
  return [
    element("p", { className: "dateline" }, monthName(view.date)),
    element("h1", { tabIndex: -1 }, "The war has begun"),
    ...howItBegan(view).map((sentence) => element("p", { className: "narrative" }, sentence)),
    button("Open the map", onFirstClick(openMap), { className: "main" }),
  ];
}

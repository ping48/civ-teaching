// The research tree: what the country's researchers work on, and what they could.

import { button, confirmButton, counted, element, listed, monthName } from "../dom.js";

/** The technologies by how things stand with them, each group in the server's order. */
export function sortTechs({ current, techs }) {
  const those = (status) => techs.filter((t) => t.status === status && t.id !== current);
  return {
    current: techs.filter((t) => t.id === current),
    available: those("available").filter((t) => !t.far_off),
    farOff: those("available").filter((t) => t.far_off),
    locked: those("locked"),
    done: those("done"),
  };
}

/** What a technology waits for, in words. names: the name of each technology by id. */
export function techNote(tech, { current, date, names }) {
  if (tech.status === "done") return "";
  const early = tech.earliest > date; // both like "1916-09"
  if (tech.id === current && tech.progress >= tech.cost && early) {
    return "The work is done, but it is too early to put to use. It will not be ready before "
      + `${monthName(tech.earliest)}.`;
  }
  if (tech.far_off && tech.status === "available" && tech.id !== current) {
    return `Cannot be finished before ${monthName(tech.earliest)}`;
  }
  const parts = [];
  if (tech.id === current) parts.push(`${tech.progress} of ${tech.cost} done`);
  if (tech.months) {
    parts.push(`${tech.id === current ? "Ready" : "Would be ready"} in `
      + counted(tech.months, "month"));
  }
  if (tech.status === "locked") {
    parts.push(`Needs ${listed(tech.requires.map((id) => names[id].toLowerCase()))} first`);
  }
  if (early) parts.push(`Not before ${monthName(tech.earliest)}`);
  return parts.join(". ");
}

export function researchPanel({ view, locked, send, messageAt }) {
  const { research, date } = view;
  const names = Object.fromEntries(research.techs.map(({ id, name }) => [id, name]));
  const groups = sortTechs(research);
  const [current] = groups.current;

  const item = (tech, ...more) => element("li", { className: tech.far_off ? "far-off" : "" },
    element("strong", {}, tech.name),
    element("p", {}, tech.blurb),
    element("p", { className: "hint" },
      techNote(tech, { current: research.current, date, names })),
    ...more);
  const start = (tech) => {
    const go = () => send({ type: "set_research", tech_id: tech.id }, "research");
    const settings = { disabled: locked, ariaLabel: `Start work on ${tech.name}` };
    if (!current?.progress) return button("Start work", go, settings);
    return confirmButton("Start work instead",
      `This loses the work already done on ${current.name.toLowerCase()}.`,
      "Yes, lose the work", go, settings);
  };
  const group = (title, techs, build) => (techs.length ? [element("h3", {}, title),
    element("ul", { className: "cards" }, ...techs.map(build))] : []);

  return [
    element("h2", {}, "Research"),
    messageAt("research"),
    ...(current ? group("Under way", [current], (tech) => item(tech))
      : [element("p", {}, "Your researchers have nothing to work on.")]),
    ...group("Can be started", groups.available, (tech) => item(tech, start(tech))),
    ...group("Too early for now", groups.farOff, (tech) => item(tech, start(tech))),
    ...group("Not possible yet", groups.locked, (tech) => item(tech)),
    ...group("Finished", groups.done, (tech) => item(tech)),
  ];
}

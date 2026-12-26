// Dealing with the other governments: their offers, and one row for each country.

import { button, confirmButton, element, listed } from "../dom.js";
import { inText } from "../places.js";

const BREAKING = "Your government loses stability, every other country will trust you less, and "
  + "your armies in that country's land are sent home.";
const RELATIONS = { war: "At war with you", ceasefire: "Ceasefire", ally: "Your ally",
  neutral: "Neutral towards you" };

/** How a country stands to the player, in words. */
export function standing(view, { relation, at_war_with: enemies }) {
  const shared = enemies.some((id) => view.countries[id]?.relation === "war");
  return relation === "neutral" && shared ? "Not your ally, but fighting an enemy of yours"
    : RELATIONS[relation];
}

/** The offers that make sense to a country that stands like this to the player. */
export function offersTo(relation) {
  return {
    war: ["ceasefire", "peace"],
    ceasefire: ["peace"],
    ally: ["help_request", "territory_promise"],
    neutral: ["alliance", "territory_promise"],
  }[relation];
}

/** The cities that can be named in an offer of this kind, by name: {cede, gain}. Only what
 *  the two hold can change hands, and in a peace only what belongs to one of them. */
export function citiesToPick({ country, cities }, other, kind) {
  const heldBy = (...holders) => ({ controller }) => holders.includes(controller);
  const those = (own, holds) => Object.values(cities).filter((city) => own(city) && holds(city))
    .sort((a, b) => a.name.localeCompare(b.name, "en"));
  const all = () => true;
  if (kind === "peace") {
    const either = heldBy(country, other);
    return { cede: those(({ owner }) => owner === country, either),
      gain: those(({ owner }) => owner === other, either) };
  }
  return { cede: those(all, heldBy(country)), gain: those(all, heldBy(other)) };
}

/** What it means to stop fighting this enemy while an ally fights on, or "". */
function betrayal(view, enemy, isPeace) {
  const allies = view.you.allies.filter((ally) => view.countries[ally].at_war_with.includes(enemy))
    .map((ally) => inText(view.countries[ally].name));
  if (!allies.length) return "";
  const many = allies.length > 1;
  const names = listed(allies);
  const still = `${names[0].toUpperCase()}${names.slice(1)} still ${many ? "fight" : "fights"} `
    + `${inText(view.countries[enemy].name)}.`;
  // A government that a revolution brought in may be let off: the old one has paid.
  const can = view.you.government === "successor" ? "can break" : "breaks";
  const breaks = `${can} your alliance with ${names}, which costs your government `
    + "stability and other countries' trust.";
  return isPeace ? `${still} Making peace alone ${breaks}`
    : `${still} A ceasefire that lasts some months while ${many ? "they do" : "it does"} ${breaks}`;
}

const PEACE_AT_HOME = "The more men your country has lost, the more a peace that gains nothing "
  + "costs your government.";
const CEDED_LAND = "With a city goes the land around it.";

/** An offer made to the player, in words: {title, terms, accept, decline, deadline}, and
 *  askAccept or askDecline if that answer has to be confirmed. The terms are the
 *  sender's: "cede" is what it gives up, "gain" what it wants. */
export function describeProposal(view, { kind, from, terms, turn }) {
  const name = inText(view.countries[from].name);
  const starting = inText(view.countries[from].name, true);
  const places = (ids) => listed(ids.map((id) => view.cities[id].name));
  const { cede = [], gain = [] } = terms;
  const lapses = turn < view.turn;
  const deadline = lapses ? "It lapses if you do not answer this month." : "";
  const answers = { accept: "Accept", decline: "Decline", deadline };
  switch (kind) {
    case "alliance":
      return { title: `${starting} offers you an alliance`,
        terms: "If either of you is attacked, the other is called on to join the war.", ...answers };
    case "ceasefire":
      return { title: `${starting} offers you a ceasefire`,
        terms: ["The fighting between you stops, and each side keeps the land it holds for now.",
          betrayal(view, from, false)].filter(Boolean).join(" "),
        ...answers, askAccept: `Stop fighting ${name}?` };
    case "peace":
      return { title: `${starting} offers you peace`,
        terms: [
          cede.length ? `${starting} would give you ${places(cede)}.` : "",
          gain.length ? `You would give ${name} ${places(gain)}.` : "",
          cede.length || gain.length ? CEDED_LAND : "No city changes owner.",
          "Other occupied land goes back to its owner.",
          PEACE_AT_HOME,
          betrayal(view, from, true),
        ].filter(Boolean).join(" "),
        ...answers, askAccept: `Make peace with ${name} on these terms?` };
    case "territory_promise":
      return { title: `${starting} makes a promise of territory`,
        terms: [
          cede.length ? `It promises you ${places(cede)}.` : "",
          gain.length ? `It wants ${places(gain)} for itself.` : "",
          "This is only a promise: no land changes hands now.",
        ].filter(Boolean).join(" "), ...answers };
    case "help_request":
      return { title: `${starting} asks for your help`,
        terms: `It asks you to send armies to the front near ${places([terms.front_city])}. Saying `
          + "yes is a promise. The armies stay yours to command.", ...answers };
    case "alliance_call": {
      const enemy = inText(view.countries[terms.against].name);
      return { title: `${starting} calls on you to honour your alliance`,
        terms: `${starting} has been attacked by ${enemy}. Refusing costs your government stability, `
          + "and every other country will trust you less.",
        accept: `Stand by ${name}: war with ${enemy}`, decline: "Refuse, and break the alliance",
        askAccept: `This puts your country at war with ${enemy}.`,
        askDecline: `This ends your alliance with ${name}. ${BREAKING}`,
        deadline: `Not answering${lapses ? " this month" : ""} counts as refusing.` };
    }
    default:
      return { title: `${starting} makes you an offer`, terms: "", ...answers };
  }
}

/** ui: {country, offer, cede, gain}: the row and the offer that are open, and the ids
 *  of the cities ticked in it. */
export function diplomacyPanel(context, ui) {
  const { view, messageAt } = context;
  const waiting = view.proposals.filter((proposal) => proposal.to === view.country);
  return [
    element("h2", {}, "Diplomacy"),
    messageAt("proposals"),
    ...waiting.map((proposal) => offerToAnswer(context, proposal)),
    element("p", { className: "hint" }, "Choose a country to deal with its government."),
    element("ul", { className: "rows countries" }, ...Object.values(view.countries)
      .filter(({ id }) => id !== view.country)
      .map((country) => countryRow(context, ui, country))),
  ];
}

function offerToAnswer({ view, locked, send }, proposal) {
  const { title, terms, accept, decline, deadline, askAccept, askDecline } = describeProposal(
    view, proposal);
  const answer = (label, question, accepted) => {
    const go = () => send(
      { type: "respond", proposal_id: proposal.id, accept: accepted }, "proposals");
    const settings = { disabled: locked };
    return question ? confirmButton(label, question, "Yes", go, settings)
      : button(label, go, settings);
  };
  return element("section", { className: "waiting" },
    element("h3", {}, title),
    element("p", {}, terms),
    element("div", { className: "buttons" },
      answer(accept, askAccept, true), answer(decline, askDecline, false)),
    element("p", { className: "hint" }, deadline));
}

function countryRow(context, ui, country) {
  const { view } = context;
  const isOpen = ui.country === country.id;
  return element("li", {},
    button([
      element("strong", {}, country.name),
      element("span", {}, `${standing(view, country)}. Its trust in you: ${country.trust}`),
    ], () => {
      Object.assign(ui, { country: isOpen ? null : country.id, offer: null, cede: new Set(),
        gain: new Set() });
      context.refresh(".countries > li > [aria-expanded=true]");
    }, { ariaExpanded: String(isOpen) }),
    isOpen ? dealings(context, ui, country) : "");
}

function dealings(context, ui, country) {
  const { view, locked, send, messageAt } = context;
  const { id, relation } = country;
  const name = inText(country.name);
  const names = (ids) => listed(ids.map((other) => inText(view.countries[other].name))) || "no one";
  const act = (action) => () => send(action, id);
  const settings = { disabled: locked };
  return element("div", { className: "dealings" },
    messageAt(id),
    element("p", {}, `Allied with ${names(country.allies)}. At war with `
      + `${names(country.at_war_with)}.`
      + (country.government === "successor" ? " A revolution has brought in a new government."
        : "")),
    ...offersTo(relation).map((kind) => offerForm(context, ui, country, kind)),
    relation === "ceasefire" ? confirmButton("End the ceasefire",
      `You give a month's notice, and then the fighting with ${name} starts again.`,
      "Yes, give notice", act({ type: "end_ceasefire", target: id }), settings) : "",
    relation === "ally" ? confirmButton("Break the alliance",
      BREAKING,
      "Yes, break it", act({ type: "break_alliance", ally: id }), settings) : "",
    relation === "neutral" || relation === "ally" ? confirmButton("Declare war",
      `${inText(country.name, true)}'s allies may join the war against you, and your own allies `
      + "do not have to follow you: an alliance binds them only if you are attacked."
      + (relation === "ally" ? " It also breaks your alliance, which costs stability and trust."
        : ""),
      `Yes, go to war with ${name}`, act({ type: "declare_war", target: id }), settings) : "");
}

/** One kind of offer: a button, or a button that opens the terms to fill in. */
function offerForm({ view, locked, send, refresh }, ui, country, kind) {
  const { id } = country;
  const name = inText(country.name);
  const propose = (terms) => send({ type: "propose", to: id, kind, terms }, id);
  const settings = { disabled: locked };
  if (kind === "alliance") return button("Offer an alliance", () => propose({}), settings);
  if (kind === "ceasefire") {
    return confirmButton("Offer a ceasefire", "The fighting stops, and each side keeps the land it "
      + `holds for now. ${betrayal(view, id, false)}`,
    "Yes, offer it", () => propose({}), settings);
  }
  const label = { peace: "Offer peace", territory_promise: "Promise territory",
    help_request: "Ask for help" }[kind];
  const open = button(label, () => {
    Object.assign(ui, { offer: ui.offer === kind ? null : kind, cede: new Set(), gain: new Set() });
    refresh(".terms");
  }, { ...settings, ariaExpanded: String(ui.offer === kind) });
  if (ui.offer !== kind) return open;

  const { cede, gain } = citiesToPick(view, id, kind);
  const terms = () => ({ cede: [...ui.cede], gain: [...ui.gain] });
  if (kind === "help_request") {
    const fronts = Object.values(view.cities).filter((city) => city.controller === view.country);
    const choice = element("select", { ariaLabel: "The city whose front needs help" },
      ...fronts.map((city) => element("option", { value: city.id }, city.name)));
    return element("div", { className: "terms" }, open,
      element("p", {}, `Ask ${name} to send armies to the front near:`), choice,
      button("Send the request", () => propose({ front_city: choice.value }), settings));
  }
  if (kind === "peace") {
    return element("div", { className: "terms" }, open,
      cityPicker(`You give ${name}`, cede, ui.cede),
      cityPicker(`${inText(country.name, true)} gives you`, gain, ui.gain),
      element("p", { className: "hint" }, `${CEDED_LAND} Other occupied land goes back to `
        + `its owner. ${PEACE_AT_HOME} ${betrayal(view, id, true)}`),
      confirmButton("Send the offer", `If ${name} accepts, there is peace at once, on these terms.`,
        "Yes, send it", () => propose(terms()), settings));
  }
  return element("div", { className: "terms" }, open,
    element("p", { className: "hint" }, "A promise is about the future: no land changes hands now."),
    cityPicker(`Your cities, promised to ${name}`, cede, ui.cede),
    cityPicker(`Cities of ${name}, wanted for your country`, gain, ui.gain),
    button("Send the promise", () => propose(terms()), settings));
}

/** Cities to tick, with a box to search them by name. What is ticked is said above the
 *  list, for it may be out of sight in it. */
function cityPicker(title, cities, picked) {
  const chosen = element("p", { className: "hint", role: "status" });
  const sayChosen = () => {
    chosen.textContent = `Chosen: ${listed(cities.filter(({ id }) => picked.has(id))
      .map(({ name }) => name)) || "none"}`;
  };
  const rows = cities.map((city) => {
    const tick = element("input", { type: "checkbox", checked: picked.has(city.id) });
    tick.addEventListener("change", () => {
      if (tick.checked) picked.add(city.id);
      else picked.delete(city.id);
      sayChosen();
    });
    return element("label", {}, tick, ` ${city.name}`);
  });
  const search = element("input", { type: "search", placeholder: "Search by name",
    ariaLabel: `Search: ${title}` });
  search.addEventListener("input", () => {
    const wanted = plain(search.value);
    rows.forEach((row, i) => { row.hidden = !plain(cities[i].name).includes(wanted); });
  });
  sayChosen();
  return element("fieldset", {}, element("legend", {}, title),
    ...(cities.length ? [chosen, cities.length > 8 ? search : "",
      element("div", { className: "cities" }, ...rows)] : ["No cities"]));
}

/** For searching: "konig" finds Königsberg. */
function plain(name) {
  return name.trim().toLowerCase().normalize("NFD").replace(/\p{M}/gu, "");
}

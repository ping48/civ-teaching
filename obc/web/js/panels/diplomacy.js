// Dealing with the other governments: their offers, and one row for each country.

import { button, confirmButton, element, listed } from "../dom.js";

const BREAKING = "Your government loses stability, every other country will trust you less, and "
  + "your armies in that country's land are sent home.";
const RELATIONS = { war: "At war with you", ceasefire: "Ceasefire", ally: "Your ally",
  neutral: "Neutral towards you" };

/** The offers that make sense to a country that stands like this to the player. */
export function offersTo(relation) {
  return {
    war: ["ceasefire", "peace"],
    ceasefire: ["peace"],
    ally: ["help_request", "territory_promise"],
    neutral: ["alliance", "territory_promise"],
  }[relation];
}

/** What it means to stop fighting this enemy while an ally fights on, or "". */
function betrayal(view, enemy, isPeace) {
  const allies = view.you.allies.filter((ally) => view.countries[ally].at_war_with.includes(enemy))
    .map((ally) => view.countries[ally].name);
  if (!allies.length) return "";
  const many = allies.length > 1;
  const still = `${listed(allies)} still ${many ? "fight" : "fights"} ${view.countries[enemy].name}.`;
  // A government that a revolution brought in may be let off: the old one has paid.
  const can = view.you.government === "successor" ? "can break" : "breaks";
  const breaks = `${can} your alliance with ${listed(allies)}, which costs your government `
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
  const name = view.countries[from].name;
  const places = (ids) => listed(ids.map((id) => view.cities[id].name));
  const { cede = [], gain = [] } = terms;
  const lapses = turn < view.turn;
  const deadline = lapses ? "It lapses if you do not answer this month." : "";
  const answers = { accept: "Accept", decline: "Decline", deadline };
  switch (kind) {
    case "alliance":
      return { title: `${name} offers you an alliance`,
        terms: "If either of you is attacked, the other is called on to join the war.", ...answers };
    case "ceasefire":
      return { title: `${name} offers you a ceasefire`,
        terms: ["The fighting between you stops, and each side keeps the land it holds for now.",
          betrayal(view, from, false)].filter(Boolean).join(" "),
        ...answers, askAccept: `Stop fighting ${name}?` };
    case "peace":
      return { title: `${name} offers you peace`,
        terms: [
          cede.length ? `${name} would give you ${places(cede)}.` : "",
          gain.length ? `You would give ${name} ${places(gain)}.` : "",
          cede.length || gain.length ? CEDED_LAND : "No city changes owner.",
          "Other occupied land goes back to its owner.",
          PEACE_AT_HOME,
          betrayal(view, from, true),
        ].filter(Boolean).join(" "),
        ...answers, askAccept: `Make peace with ${name} on these terms?` };
    case "territory_promise":
      return { title: `${name} makes a promise of territory`,
        terms: [
          cede.length ? `It promises you ${places(cede)}.` : "",
          gain.length ? `It wants ${places(gain)} for itself.` : "",
          "This is only a promise: no land changes hands now.",
        ].filter(Boolean).join(" "), ...answers };
    case "help_request":
      return { title: `${name} asks for your help`,
        terms: `It asks you to send armies to the front near ${places([terms.front_city])}. Saying `
          + "yes is a promise. The armies stay yours to command.", ...answers };
    case "alliance_call": {
      const enemy = view.countries[terms.against].name;
      return { title: `${name} calls on you to honour your alliance`,
        terms: `${name} has been attacked by ${enemy}. Refusing costs your government stability, `
          + "and every other country will trust you less.",
        accept: `Stand by ${name}: war with ${enemy}`, decline: "Refuse, and break the alliance",
        askAccept: `This puts your country at war with ${enemy}.`,
        askDecline: `This ends your alliance with ${name}. ${BREAKING}`,
        deadline: `Not answering${lapses ? " this month" : ""} counts as refusing.` };
    }
    default:
      return { title: `${name} makes you an offer`, terms: "", ...answers };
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
  const isOpen = ui.country === country.id;
  return element("li", {},
    button([
      element("strong", {}, country.name),
      element("span", {}, `${RELATIONS[country.relation]}. Its trust in you: ${country.trust}`),
    ], () => {
      Object.assign(ui, { country: isOpen ? null : country.id, offer: null, cede: new Set(),
        gain: new Set() });
      context.refresh(".countries > li > [aria-expanded=true]");
    }, { ariaExpanded: String(isOpen) }),
    isOpen ? dealings(context, ui, country) : "");
}

function dealings(context, ui, country) {
  const { view, locked, send, messageAt } = context;
  const { id, name, relation } = country;
  const names = (ids) => listed(ids.map((other) => view.countries[other].name)) || "no one";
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
      `${name}'s allies may join the war against you, and others will see you as the attacker.`
      + (relation === "ally" ? " It also breaks your alliance, which costs stability and trust."
        : ""),
      `Yes, go to war with ${name}`, act({ type: "declare_war", target: id }), settings) : "");
}

/** One kind of offer: a button, or a button that opens the terms to fill in. */
function offerForm({ view, locked, send, refresh }, ui, { id, name }, kind) {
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

  const all = Object.values(view.cities);
  const terms = () => ({ cede: [...ui.cede], gain: [...ui.gain] });
  if (kind === "help_request") {
    const fronts = all.filter((city) => city.controller === view.country);
    const choice = element("select", { ariaLabel: "The city whose front needs help" },
      ...fronts.map((city) => element("option", { value: city.id }, city.name)));
    return element("div", { className: "terms" }, open,
      element("p", {}, `Ask ${name} to send armies to the front near:`), choice,
      button("Send the request", () => propose({ front_city: choice.value }), settings));
  }
  if (kind === "peace") {
    return element("div", { className: "terms" }, open,
      cityPicker(view, `You give ${name}`, all.filter((city) => city.owner === view.country),
        ui.cede),
      cityPicker(view, `${name} gives you`, all.filter((city) => city.owner === id), ui.gain),
      element("p", { className: "hint" }, `${CEDED_LAND} Other occupied land goes back to `
        + `its owner. ${PEACE_AT_HOME} ${betrayal(view, id, true)}`),
      confirmButton("Send the offer", `If ${name} accepts, there is peace at once, on these terms.`,
        "Yes, send it", () => propose(terms()), settings));
  }
  return element("div", { className: "terms" }, open,
    element("p", { className: "hint" }, "A promise is about the future: no land changes hands now."),
    cityPicker(view, `Promised to ${name}`, all.filter((city) => city.owner !== id), ui.cede),
    cityPicker(view, "Wanted for your own country",
      all.filter((city) => city.owner !== view.country), ui.gain),
    button("Send the promise", () => propose(terms()), settings));
}

/** Cities to tick, under the names of their owners if there are several. */
function cityPicker(view, title, cities, picked) {
  const owners = [...new Set(cities.map((city) => city.owner))];
  const box = (city) => {
    const tick = element("input", { type: "checkbox", checked: picked.has(city.id) });
    tick.addEventListener("change", () => {
      if (tick.checked) picked.add(city.id);
      else picked.delete(city.id);
    });
    return element("label", {}, tick, ` ${city.name}`);
  };
  return element("fieldset", {}, element("legend", {}, title),
    element("div", { className: "cities" }, ...(cities.length ? owners.flatMap((owner) => [
      owners.length > 1 ? element("strong", {}, view.countries[owner].name) : "",
      ...cities.filter((city) => city.owner === owner).map(box),
    ]) : ["No cities"])));
}

// The home front: decisions that wait for the government, and its standing policies.

import { button, element, monthName } from "../dom.js";

// The values are in the server's order, the loosest first.
const POLICIES = {
  rationing: {
    name: "Rationing",
    cost: "Each step to stricter rationing costs some will at home at once, and rationing goes "
      + "on wearing at it for as long as it lasts.",
    values: {
      none: ["None", "People buy what they can find and afford."],
      moderate: ["Moderate", "Some food is shared out on ration cards. When food runs short, the "
        + "stores last a little longer."],
      strict: ["Strict", "Most food is shared out on ration cards. The stores last longer still."],
    },
  },
  conscription: {
    name: "Calling up men",
    cost: "Each step to calling up more men costs will at home and some government stability.",
    values: {
      regulars: ["Regulars and volunteers", "Few new men join the army each month."],
      general: ["General", "Men of military age are called up."],
      total: ["Total", "Almost every man who can serve is called up. More new men each month, "
        + "but fewer hands in the factories."],
    },
  },
  censorship: {
    name: "Censorship",
    cost: "Tightening censorship costs government stability at once, and heavy censorship goes on "
      + "wearing at it slowly.",
    values: {
      light: ["Light", "Newspapers print most of the news."],
      heavy: ["Heavy", "Newspapers may not say how many men are lost, so losses hurt will at home "
        + "less."],
    },
  },
  blockade: {
    name: "Blockade",
    cost: "A blockade takes food from civilians as well as soldiers.",
    values: {
      off: ["Off", "Ships may carry food to your enemies."],
      on: ["On", "The navy stops ships that carry food to your enemies."],
    },
  },
  submarines: {
    name: "Submarines",
    cost: "Sinking ships kills sailors and passengers, and angers the United States. The fewer "
      + "limits, the greater the anger, and it can bring that country into the war.",
    values: {
      none: ["None", "Submarines leave merchant ships alone."],
      restricted: ["With limits", "Submarines sink some of the ships that supply Britain."],
      unrestricted: ["Without limits", "Submarines sink ships around Britain without warning."],
    },
  },
};

export function homefrontPanel(context) {
  const { view } = context;
  return [
    element("h2", {}, "Home front"),
    context.messageAt("decisions"),
    ...view.decisions.flatMap((decision) => decisionToTake(context, decision)),
    element("h3", {}, "Policies"),
    element("p", { className: "hint" },
      "Once changed, a policy has to stay as it is for some months."),
    ...Object.entries(view.policy_options).map(([id, policy]) => policyChoice(context, id, policy)),
  ];
}

function decisionToTake({ view, locked, send }, { id, title, text, options }) {
  return [
    element("section", { className: "waiting" },
      element("h3", {}, title),
      element("p", {}, text),
      element("ul", { className: "rows" }, ...options.map((option) => element("li", {},
        button(option.label, () => send(
          { type: "answer_decision", decision_id: id, option_id: option.id }, "decisions"),
        { disabled: locked })))),
      element("p", { className: "hint" }, `If you do not decide before the end of `
        + `${monthName(view.date)}, your officials will decide for you.`)),
  ];
}

function policyChoice({ locked, send, messageAt }, id, { current, options }) {
  const { name, cost, values } = POLICIES[id];
  const now = options.findIndex(({ value }) => value === current);
  // The server gives the same reason for every value it does not allow now.
  const reason = options.find(({ allowed }) => !allowed)?.reason;
  return element("section", { className: "policy" },
    element("h4", {}, name),
    element("p", { className: "hint" }, cost),
    messageAt(id),
    element("ul", { className: "rows" }, ...options.map(({ value, allowed }, i) => {
      const [label, meaning] = values[value];
      return element("li", {}, button([
        element("strong", {}, i === now ? `${label} (now)` : label),
        element("span", {}, meaning),
      ], () => send({ type: "set_policy", name: id, value }, id),
      { disabled: locked || !allowed || i === now, ariaPressed: String(i === now) }));
    })),
    reason ? element("p", { className: "warning" }, reason) : "");
}

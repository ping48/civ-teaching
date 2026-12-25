// "In the real war": what really happened. It always looks different from the game's
// own news, so that no one takes the one for the other.

import { element } from "./dom.js";

/** The panel for what the server sends as view.realwar, or "" while it sends nothing.
 *  A later task writes the texts and may well show them better than this. */
export function realWarPanel(realwar) {
  if (!realwar) return "";
  return element("section", { className: "real-war" },
    element("h2", {}, "In the real war"),
    ...[realwar.general, realwar.yours].filter(Boolean).flatMap(({ summary, why }) =>
      [summary, why].filter(Boolean).map((text) => element("p", {}, text))));
}

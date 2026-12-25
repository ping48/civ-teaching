// What a key pressed on the game's page means, given where the player is.

/**
 * Returns "end-month", "entrench", "take-back" (the open question), "cancel-attack",
 * "deselect", "swallow" (nothing, not even what the browser would do) or null (nothing
 * of the game's).
 *
 * playing: the map is open and the war is on. control: the focus is on a button, a
 * link or a form control, and mapControl: on one that belongs to the map. question: the
 * page is asking whether something is meant. choosingAttack: or how hard to attack.
 */
export function keyAction({ key, repeat, modified, playing, control, mapControl, question,
  choosingAttack }) {
  if (modified) return null;
  if (key === "Enter") {
    if (repeat) return "swallow"; // held down, it must not answer one thing after another
    return playing && !control && !question && !choosingAttack ? "end-month" : null;
  }
  if (repeat || !playing) return null;
  if (key === "Escape") {
    if (question) return "take-back";
    return choosingAttack ? "cancel-attack" : "deselect";
  }
  if (key.toLowerCase() === "e" && !question && (!control || mapControl)) return "entrench";
  return null;
}

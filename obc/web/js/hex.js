// Hex-grid geometry: axial (q, r) coordinates, pointy-top hexes, as on the server.
// size is the distance from a hex's centre to its corners.

const SQRT3 = Math.sqrt(3);

/** The centre of a hex. */
export function hexToPixel(q, r, size) {
  return { x: size * SQRT3 * (q + r / 2), y: size * 1.5 * r };
}

/** The hex that a point lies in. */
export function pixelToHex(x, y, size) {
  const r = y / (size * 1.5);
  const q = x / (size * SQRT3) - r / 2;
  return round(q, r);
}

/** The number of steps from one [q, r] to another. */
export function distance([aq, ar], [bq, br]) {
  const dq = aq - bq;
  const dr = ar - br;
  return (Math.abs(dq) + Math.abs(dr) + Math.abs(dq + dr)) / 2;
}

/** The nearest whole hex. Rounding q, r and s apart can break q + r + s = 0, so
 *  the one that was rounded furthest is worked out from the other two. */
function round(q, r) {
  const s = -q - r;
  let wholeQ = Math.round(q);
  let wholeR = Math.round(r);
  const wholeS = Math.round(s);
  const offQ = Math.abs(wholeQ - q);
  const offR = Math.abs(wholeR - r);
  const offS = Math.abs(wholeS - s);
  if (offQ > offR && offQ > offS) wholeQ = -wholeR - wholeS;
  else if (offR > offS) wholeR = -wholeQ - wholeS;
  return { q: wholeQ + 0, r: wholeR + 0 }; // + 0 turns -0 into 0
}

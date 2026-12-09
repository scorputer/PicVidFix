/**
 * PicVidFix Web: touch, mouse and pen interaction math for the photo viewer.
 *
 * The viewer supports several gestures that can overlap:
 *   - drag the before/after divider (the "split")
 *   - drag to pan a zoomed-in photo
 *   - pinch with two fingers to zoom
 *   - double-tap or double-click to zoom in and back out
 *   - drag gradient handles, draw an analysis box, or sample a white patch
 *
 * Deciding WHICH of those a drag should start is the tricky part, so that
 * decision lives here in chooseDragAction(), where it can be unit tested
 * without a browser (see tests/interaction.test.mjs). app.js then simply
 * performs whichever action this module picks.
 *
 * All functions are pure: no DOM access and no side effects.
 */

/** How close (in CSS pixels) a finger must be to the divider to grab it. */
export const SPLIT_GRAB_DISTANCE = 28;

/** How close (in CSS pixels) a finger must be to a gradient handle. */
export const HANDLE_GRAB_DISTANCE = 32;

/** The actions a drag on the photo can perform. */
export const DRAG_ACTIONS = Object.freeze({
  NONE: "none",
  PINCH: "pinch",
  PAN: "pan",
  SPLIT: "split",
  GRADIENT: "gradient",
  REGION: "region",
  PATCH: "patch"
});

/** The comparison views offered by the viewer. */
export const COMPARE_MODES = Object.freeze({
  SPLIT: "split",
  BEFORE: "before",
  AFTER: "after"
});

/**
 * Decide what a new pointer press on the photo should do.
 *
 * Rules are checked in priority order, top to bottom:
 *  1. Two or more fingers always mean pinch-zoom.
 *  2. Holding Space or pressing the middle mouse button forces panning.
 *  3. An active tool (white-balance patch or analysis box) gets the drag.
 *  4. Grabbing a gradient handle moves that handle.
 *  5. Grabbing near the divider moves the divider.
 *  6. If the photo is zoomed in beyond the screen, the drag pans.
 *  7. Otherwise, in split view, dragging anywhere moves the divider. This
 *     is what makes the comparison easy to use with one thumb on a phone.
 *
 * @param {object} options
 * @param {number}  options.pointerCount     Fingers or pointers currently down.
 * @param {boolean} [options.forcePan]       Space held or middle button used.
 * @param {string|null} [options.tool]       "patch", "region" or null.
 * @param {boolean} [options.onGradientHandle] Pointer is on a gradient handle.
 * @param {string}  [options.compareMode]    One of COMPARE_MODES.
 * @param {boolean} [options.nearSplit]      Pointer is near the divider.
 * @param {boolean} [options.canPan]         The zoomed photo overflows the view.
 * @returns {string} One of DRAG_ACTIONS.
 */
export function chooseDragAction({
  pointerCount,
  forcePan = false,
  tool = null,
  onGradientHandle = false,
  compareMode = COMPARE_MODES.SPLIT,
  nearSplit = false,
  canPan = false
}) {
  if (pointerCount >= 2) return DRAG_ACTIONS.PINCH;
  if (pointerCount < 1) return DRAG_ACTIONS.NONE;
  if (forcePan) return canPan ? DRAG_ACTIONS.PAN : DRAG_ACTIONS.NONE;
  if (tool === "patch") return DRAG_ACTIONS.PATCH;
  if (tool === "region") return DRAG_ACTIONS.REGION;
  if (onGradientHandle) return DRAG_ACTIONS.GRADIENT;
  const splitView = compareMode === COMPARE_MODES.SPLIT;
  if (splitView && nearSplit) return DRAG_ACTIONS.SPLIT;
  if (canPan) return DRAG_ACTIONS.PAN;
  if (splitView) return DRAG_ACTIONS.SPLIT;
  return DRAG_ACTIONS.NONE;
}

/**
 * Convert a horizontal pointer position into a divider position (0..100%).
 *
 * @param {number} clientX  Pointer X in viewport coordinates.
 * @param {{left: number, width: number}} rect  The photo's on-screen box.
 * @returns {number|null} Percentage, or null for an unusable rectangle.
 */
export function splitPercentFromPointer(clientX, rect) {
  if (!rect || !Number.isFinite(clientX) || !Number.isFinite(rect.left)
      || !Number.isFinite(rect.width) || rect.width <= 0) return null;
  const percent = ((clientX - rect.left) / rect.width) * 100;
  return Math.min(100, Math.max(0, percent));
}

/**
 * Keyboard support for the divider, which is exposed to assistive
 * technology as a slider. Returns the new position, or null when the key
 * is not one the divider responds to (so the browser can handle it).
 *
 *   Left/Down  -> 1% left  (10% with Shift)
 *   Right/Up   -> 1% right (10% with Shift)
 *   Page Up/Down -> 10%
 *   Home / End -> 0% / 100%
 *
 * @param {number} value Current position, 0..100.
 * @param {string} key   KeyboardEvent.key, e.g. "ArrowLeft".
 * @param {boolean} [shift] Whether Shift is held.
 * @returns {number|null}
 */
export function splitKeyStep(value, key, shift = false) {
  const step = shift ? 10 : 1;
  const clamp = (n) => Math.min(100, Math.max(0, n));
  switch (key) {
    case "ArrowLeft":
    case "ArrowDown": return clamp(value - step);
    case "ArrowRight":
    case "ArrowUp": return clamp(value + step);
    case "PageDown": return clamp(value - 10);
    case "PageUp": return clamp(value + 10);
    case "Home": return 0;
    case "End": return 100;
    default: return null;
  }
}

/**
 * Straight-line distance between two points.
 * @param {{x: number, y: number}} a
 * @param {{x: number, y: number}} b
 */
export function distance(a, b) {
  return Math.hypot(b.x - a.x, b.y - a.y);
}

/**
 * The point halfway between two points (the center of a pinch).
 * @param {{x: number, y: number}} a
 * @param {{x: number, y: number}} b
 */
export function midpoint(a, b) {
  return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
}

/**
 * New zoom level during a pinch. Spreading fingers to twice their starting
 * distance doubles the zoom; pinching to half the distance halves it.
 *
 * @param {number} startScale     Zoom when the pinch began.
 * @param {number} startDistance  Finger distance when the pinch began.
 * @param {number} currentDistance Finger distance now.
 * @returns {number|null} null when the inputs cannot produce a zoom.
 */
export function pinchZoom(startScale, startDistance, currentDistance) {
  if (![startScale, startDistance, currentDistance].every(Number.isFinite)
      || startScale <= 0 || startDistance <= 0 || currentDistance <= 0) {
    return null;
  }
  return startScale * (currentDistance / startDistance);
}

/**
 * Decide whether a tap is the second half of a double-tap.
 *
 * @param {{x: number, y: number, time: number}|null} previous Earlier tap.
 * @param {{x: number, y: number, time: number}} current This tap.
 * @param {{maxDelay?: number, maxDistance?: number}} [limits]
 *   maxDelay in milliseconds, maxDistance in CSS pixels.
 * @returns {boolean}
 */
export function isDoubleTap(previous, current,
  { maxDelay = 320, maxDistance = 30 } = {}) {
  if (!previous || !current) return false;
  const elapsed = current.time - previous.time;
  if (!(elapsed >= 0 && elapsed <= maxDelay)) return false;
  return distance(previous, current) <= maxDistance;
}

/**
 * Was a press short and still enough to count as a tap (not a drag)?
 *
 * @param {{x: number, y: number, time: number}} down  Where/when it started.
 * @param {{x: number, y: number, time: number}} up    Where/when it ended.
 * @returns {boolean}
 */
export function isTap(down, up, { maxDuration = 300, maxMovement = 10 } = {}) {
  if (!down || !up) return false;
  return up.time - down.time <= maxDuration && distance(down, up) <= maxMovement;
}

/**
 * Pick the zoom level a double-tap should switch to.
 *
 * If the photo is currently shown to fit the screen, zoom in (to 100%, or
 * to 2.5× the fit level for small photos so the jump is noticeable).
 * If it is already zoomed in, go back to fit.
 *
 * @param {number|null} zoomScale Current manual zoom, or null for "Fit".
 * @param {number} fitScale       The zoom that fits the photo on screen.
 * @returns {number|null} The new manual zoom, or null meaning "Fit".
 */
export function doubleTapZoomTarget(zoomScale, fitScale) {
  if (zoomScale !== null && zoomScale > fitScale * 1.05) return null;
  return Math.max(1, fitScale * 2.5);
}

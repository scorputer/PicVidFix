/**
 * PicVidFix Web: small helpers for showing and typing slider values.
 *
 * Everything here is a "pure function": it only looks at its arguments and
 * returns a result, without reading or changing the web page. Pure functions
 * are easy to understand and easy to unit test (see
 * tests/control-values.test.mjs).
 */

/**
 * Two numbers closer than this are treated as equal. Floating point math
 * can produce values such as 0.30000000000000004, so exact comparison of
 * slider values would be unreliable.
 */
const EPSILON = 1e-9;

/**
 * Convert a value to its position along a slider, from 0 to 100 percent.
 *
 * Example: percentOf(1, 0, 3) -> 33.33 (one third of the way along).
 *
 * @param {number} value
 * @param {number} min   Left end of the slider.
 * @param {number} max   Right end of the slider.
 * @returns {number} A percentage clamped to the 0..100 range.
 */
export function percentOf(value, min, max) {
  if (![value, min, max].every(Number.isFinite) || max <= min) return 0;
  const percent = ((value - min) / (max - min)) * 100;
  return Math.min(100, Math.max(0, percent));
}

/**
 * Work out which part of a slider track to highlight.
 *
 * The colored part runs from the control's DEFAULT value to its CURRENT
 * value. That way "Exposure +1" fills to the right of center, "Exposure -1"
 * fills to the left, and an untouched slider shows no fill at all. This
 * makes edited controls easy to spot at a glance.
 *
 * @returns {{start: number, end: number}} Percentages with start <= end.
 */
export function trackFill(value, defaultValue, min, max) {
  const a = percentOf(value, min, max);
  const b = percentOf(defaultValue, min, max);
  return { start: Math.min(a, b), end: Math.max(a, b) };
}

/**
 * Has the user changed this control away from its default?
 * @returns {boolean}
 */
export function isModified(value, defaultValue) {
  if (typeof value !== "number" || typeof defaultValue !== "number") {
    return value !== defaultValue;
  }
  return Math.abs(value - defaultValue) > EPSILON;
}

/**
 * Format a number for display beside a slider.
 *
 * @param {number} value
 * @param {{decimals?: number, signed?: boolean, suffix?: string, scale?: number}} format
 *        `scale` multiplies the value for display (100 shows 0.35 as "35%").
 * @returns {string} For example "+0.35 EV", "1.20×", "-2.5°" or "0".
 *
 * Notes:
 *  - A typographic minus sign (U+2212 "−") is used because it is the same
 *    width as "+", so numbers do not jump around as you drag.
 *  - Zero never shows a sign, and "-0" is shown as "0".
 *  - Degree and multiplication signs attach directly to the number; word
 *    units such as "EV" get a space in front.
 */
export function formatControlValue(value, format = {}) {
  if (!Number.isFinite(value)) return "—";
  const decimals = Number.isInteger(format.decimals) ? format.decimals : 2;
  const scaled = value * displayScale(format);
  let text = Math.abs(scaled).toFixed(decimals);
  // Values that round to zero (such as -0.001 with 2 decimals) display as 0.
  const roundsToZero = Number(text) === 0;
  if (!roundsToZero && scaled < 0) text = "−" + text;
  else if (!roundsToZero && scaled > 0 && format.signed) text = "+" + text;

  const suffix = format.suffix || "";
  if (!suffix) return text;
  const attached = suffix === "°" || suffix === "×" || suffix === "%";
  return attached ? text + suffix : text + " " + suffix;
}

/**
 * The display multiplier of a format: 1 unless format.scale is a positive
 * number. Typed values are divided by it before being stored.
 * @param {{scale?: number}} [format]
 * @returns {number}
 */
export function displayScale(format = {}) {
  return Number.isFinite(format.scale) && format.scale > 0 ? format.scale : 1;
}

/**
 * Turn text typed by a person into a number, or null if it is not valid.
 *
 * Accepts friendly variations so phone keyboards work well:
 *   "1,5"  (comma decimal separator used in many countries) -> 1.5
 *   "−2"   (typographic minus copied from the display)      -> -2
 *   " 3 "  (extra spaces)                                   -> 3
 *   "+0.5" (explicit plus sign)                             -> 0.5
 *
 * @param {string} text
 * @param {number} min Smallest allowed value.
 * @param {number} max Largest allowed value.
 * @returns {number|null}
 */
export function parseNumericInput(text, min, max) {
  if (typeof text !== "string") return null;
  const cleaned = text.trim().replace(/−/g, "-").replace(",", ".");
  // Only plain decimal numbers are accepted: no "1e3", "0x10" or "Infinity".
  if (!/^[+-]?(\d+\.?\d*|\.\d+)$/.test(cleaned)) return null;
  const value = Number(cleaned);
  if (!Number.isFinite(value) || value < min || value > max) return null;
  return value;
}

/**
 * Convert a stored hex color such as "FF8800" into the "#ff8800" form that
 * an HTML <input type="color"> requires. Invalid input gives a safe default.
 *
 * @param {string} hex
 * @param {string} fallback Used when hex is not six hexadecimal digits.
 * @returns {string}
 */
export function toColorInputValue(hex, fallback = "#ffffff") {
  const value = String(hex ?? "").trim().replace(/^#/, "");
  return /^[0-9a-f]{6}$/i.test(value) ? "#" + value.toLowerCase() : fallback;
}

/**
 * Convert an <input type="color"> value such as "#ff8800" back into the
 * upper-case "FF8800" form the color engine and presets use.
 *
 * @param {string} value
 * @returns {string|null} null when the value is not a valid color.
 */
export function fromColorInputValue(value) {
  const hex = String(value ?? "").trim().replace(/^#/, "");
  return /^[0-9a-f]{6}$/i.test(hex) ? hex.toUpperCase() : null;
}

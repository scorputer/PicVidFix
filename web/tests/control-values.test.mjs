/**
 * Tests for control-values.js: slider display, fill and typed-input parsing.
 * Run with:  cd web && npm test
 */
import test from "node:test";
import assert from "node:assert/strict";

import {
  percentOf,
  trackFill,
  isModified,
  formatControlValue,
  parseNumericInput,
  toColorInputValue,
  fromColorInputValue
} from "../control-values.js";

const MINUS = "−"; // The typographic minus sign used for display.

test("percentOf maps a value onto 0..100 and clamps out-of-range values", () => {
  assert.equal(percentOf(0, -3, 3), 50);
  assert.equal(percentOf(-3, -3, 3), 0);
  assert.equal(percentOf(3, -3, 3), 100);
  assert.equal(percentOf(10, -3, 3), 100);
  assert.equal(percentOf(-10, -3, 3), 0);
});

test("percentOf returns 0 for unusable ranges instead of NaN", () => {
  assert.equal(percentOf(1, 5, 5), 0);
  assert.equal(percentOf(Number.NaN, 0, 1), 0);
});

test("trackFill runs from the default value toward the current value", () => {
  // Exposure: default 0 in -3..3 sits at the 50% mark.
  assert.deepEqual(trackFill(1.5, 0, -3, 3), { start: 50, end: 75 });
  assert.deepEqual(trackFill(-1.5, 0, -3, 3), { start: 25, end: 50 });
  // Untouched control: no visible fill.
  assert.deepEqual(trackFill(0, 0, -3, 3), { start: 50, end: 50 });
  // Contrast: default 1 in 0..3 is one third along, not the middle.
  const fill = trackFill(3, 1, 0, 3);
  assert.ok(Math.abs(fill.start - 33.333) < 0.01);
  assert.equal(fill.end, 100);
});

test("isModified ignores floating point noise but sees real edits", () => {
  assert.equal(isModified(0.1 + 0.2, 0.3), false);
  assert.equal(isModified(1.01, 1), true);
  assert.equal(isModified(true, false), true);
  assert.equal(isModified("linear", "linear"), false);
});

test("formatControlValue adds signs, units and fixed decimals", () => {
  const ev = { decimals: 2, signed: true, suffix: "EV" };
  assert.equal(formatControlValue(0.35, ev), "+0.35 EV");
  assert.equal(formatControlValue(-1, ev), MINUS + "1.00 EV");
  assert.equal(formatControlValue(0, ev), "0.00 EV");
  assert.equal(formatControlValue(1.2, { decimals: 2, signed: false, suffix: "×" }), "1.20×");
  assert.equal(formatControlValue(-2.5, { decimals: 1, signed: true, suffix: "°" }), MINUS + "2.5°");
  assert.equal(formatControlValue(12, { decimals: 0, signed: true, suffix: "" }), "+12");
});

test("formatControlValue never shows a sign on values that round to zero", () => {
  const format = { decimals: 2, signed: true, suffix: "" };
  assert.equal(formatControlValue(-0.001, format), "0.00");
  assert.equal(formatControlValue(0.004, format), "0.00");
  assert.equal(formatControlValue(-0, format), "0.00");
});

test("formatControlValue shows a dash for missing numbers", () => {
  assert.equal(formatControlValue(Number.NaN), "—");
  assert.equal(formatControlValue(undefined), "—");
});

test("parseNumericInput accepts friendly phone-keyboard input", () => {
  assert.equal(parseNumericInput("1,5", -3, 3), 1.5);
  assert.equal(parseNumericInput(MINUS + "2", -3, 3), -2);
  assert.equal(parseNumericInput("  0.25 ", -3, 3), 0.25);
  assert.equal(parseNumericInput("+1", -3, 3), 1);
  assert.equal(parseNumericInput(".5", -3, 3), 0.5);
  assert.equal(parseNumericInput("2.", -3, 3), 2);
});

test("parseNumericInput rejects text, partial input and out-of-range values", () => {
  for (const text of ["", "-", ".", "abc", "1e3", "0x10", "Infinity", "1.2.3"]) {
    assert.equal(parseNumericInput(text, -1000, 1000), null, JSON.stringify(text));
  }
  assert.equal(parseNumericInput("4", -3, 3), null);
  assert.equal(parseNumericInput("-3.01", -3, 3), null);
  assert.equal(parseNumericInput(undefined, 0, 1), null);
});

test("hex colors convert between preset format and color-picker format", () => {
  assert.equal(toColorInputValue("FF8800"), "#ff8800");
  assert.equal(toColorInputValue("#ABCDEF"), "#abcdef");
  assert.equal(toColorInputValue("nope"), "#ffffff");
  assert.equal(toColorInputValue(null, "#000000"), "#000000");
  assert.equal(fromColorInputValue("#ff8800"), "FF8800");
  assert.equal(fromColorInputValue("12345"), null);
});

test("a display scale shows 0..1 values as percentages", async () => {
  const { displayScale } = await import("../control-values.js");
  const percent = { decimals: 0, signed: false, suffix: "%", scale: 100 };
  assert.equal(formatControlValue(0.35, percent), "35%");
  assert.equal(formatControlValue(1, percent), "100%");
  assert.equal(displayScale(percent), 100);
  assert.equal(displayScale({}), 1);
  assert.equal(displayScale({ scale: -5 }), 1, "nonsense scales are ignored");
});

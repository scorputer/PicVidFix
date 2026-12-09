/**
 * Tests for mask-engine.js: mask shapes, feathered edges, blending,
 * handle dragging and conversion of old gradient presets.
 * Run with:  cd web && npm test
 */
import test from "node:test";
import assert from "node:assert/strict";

import {
  ADJUSTMENT_IDS,
  MASK_CONTROLS,
  MASK_CONTROL_DEFAULTS,
  MAX_MASKS,
  applyMasks,
  createMask,
  isMaskNeutral,
  maskColorSettings,
  maskFromLegacyGradient,
  maskHandles,
  maskWeight,
  maskWeightMap,
  moveMaskHandle,
  validatedMask,
  validatedMasks
} from "../mask-engine.js";
import { SPATIAL_DEFAULTS, validatedSpatial } from "../spatial-engine.js";

/** A solid-color RGBA test image. */
function image(width, height, rgba = [80, 80, 80, 255]) {
  const pixels = new Uint8ClampedArray(width * height * 4);
  for (let i = 0; i < pixels.length; i += 4) pixels.set(rgba, i);
  return pixels;
}

const near = (actual, expected, tolerance = 1e-6) =>
  assert.ok(Math.abs(actual - expected) <= tolerance, actual + " is not close to " + expected);

/* ------------------------------ Creation ------------------------------- */

test("createMask gives a complete, valid mask for every shape", () => {
  for (const shape of ["rectangle", "ellipse", "linear"]) {
    const mask = createMask(shape, "m1");
    assert.deepEqual(validatedMask(mask), mask);
    assert.equal(mask.enabled, true);
    assert.equal(mask.invert, false);
    assert.equal(isMaskNeutral(mask), true, "a new mask changes nothing yet");
  }
  assert.throws(() => createMask("triangle", "m1"), /Unknown mask shape/);
});

test("every mask control has a default inside its range", () => {
  for (const control of MASK_CONTROLS) {
    const value = MASK_CONTROL_DEFAULTS[control.id];
    assert.ok(value >= control.min && value <= control.max, control.id);
  }
  assert.ok(ADJUSTMENT_IDS.includes("exposure"));
  assert.ok(!ADJUSTMENT_IDS.includes("feather"), "feather shapes the mask; it is not an adjustment");
});

/* ----------------------------- Validation ------------------------------ */

test("validation fills defaults and rejects out-of-range values", () => {
  const mask = validatedMask({ shape: "ellipse", exposure: 1.5 });
  assert.equal(mask.exposure, 1.5);
  assert.equal(mask.feather, MASK_CONTROL_DEFAULTS.feather);
  assert.throws(() => validatedMask({ shape: "ellipse", exposure: 9 }), /exposure/);
  assert.throws(() => validatedMask({ shape: "ellipse", x: 1.5 }), /between 0 and 1/);
  assert.throws(() => validatedMask({ shape: "ellipse", width: 0 }), /width/);
  assert.throws(() => validatedMask({ shape: "blob" }), /shape/);
  assert.throws(() => validatedMask(null), /Invalid mask/);
});

test("mask lists are limited and get unique ids", () => {
  const list = validatedMasks([{ shape: "linear", id: "a" }, { shape: "ellipse", id: "a" }]);
  assert.notEqual(list[0].id, list[1].id);
  const tooMany = Array.from({ length: MAX_MASKS + 1 }, () => ({ shape: "linear" }));
  assert.throws(() => validatedMasks(tooMany), /At most/);
  assert.throws(() => validatedMasks("nope"), /list/);
});

/* --------------------------- Shape weights ----------------------------- */

test("rectangle: full inside, zero outside, smooth feather band", () => {
  // 100 × 100 image, rectangle covering the middle 60 × 60 pixels.
  const mask = { ...createMask("rectangle", "r"), width: 0.6, height: 0.6, feather: 0.5 };
  // Half-size is 30 px, so the feather band is 15 px wide inside the edge.
  assert.equal(maskWeight(mask, 0.5, 0.5, 100, 100), 1, "center");
  assert.equal(maskWeight(mask, 0.05, 0.5, 100, 100), 0, "outside");
  assert.equal(maskWeight(mask, 0.2, 0.5, 100, 100), 0, "exactly on the outline");
  near(maskWeight(mask, 0.275, 0.5, 100, 100), 0.5, 1e-9); // middle of the band
  assert.equal(maskWeight(mask, 0.35, 0.5, 100, 100), 1, "inner edge of the band");
});

test("rectangle feather band is the same width on every side", () => {
  // A wide rectangle on a 200 × 100 image: 160 px wide, 40 px tall.
  const mask = { ...createMask("rectangle", "r"), width: 0.8, height: 0.4, feather: 0.5 };
  // Band = 0.5 × min(80, 20) = 10 px, on the left and the top alike.
  const left = maskWeight(mask, (20 + 5) / 200, 0.5, 200, 100);  // 5 px inside left edge
  const top = maskWeight(mask, 0.5, (30 + 5) / 100, 200, 100);   // 5 px inside top edge
  near(left, top, 1e-9);
  near(left, 0.5, 1e-9);
});

test("zero feather gives a hard edge", () => {
  // Default width 0.45: the left edge is at 0.5 - 0.225 = 0.275.
  const mask = { ...createMask("rectangle", "r"), feather: 0 };
  assert.equal(maskWeight(mask, 0.5, 0.5, 50, 50), 1);
  assert.equal(maskWeight(mask, 0.29, 0.5, 50, 50), 1, "just inside");
  assert.equal(maskWeight(mask, 0.26, 0.5, 50, 50), 0, "just outside");
});

test("ellipse: circle weights match the exact distance from the edge", () => {
  // Circle of radius 40 px on a square 100 px image, feather band 20 px.
  const mask = { ...createMask("ellipse", "e"), width: 0.8, height: 0.8, feather: 0.5 };
  assert.equal(maskWeight(mask, 0.5, 0.5, 100, 100), 1);
  assert.equal(maskWeight(mask, 0.95, 0.5, 100, 100), 0, "outside");
  // 10 px inside the edge = half way through the 20 px band.
  near(maskWeight(mask, 0.8, 0.5, 100, 100), 0.5, 1e-9);
  // The same distance on a diagonal gives the same weight.
  const d = (40 - 10) / Math.SQRT2 / 100;
  near(maskWeight(mask, 0.5 + d, 0.5 + d, 100, 100), 0.5, 1e-9);
});

test("ellipse: corners of the bounding box are outside the shape", () => {
  const mask = { ...createMask("ellipse", "e"), width: 0.6, height: 0.6 };
  assert.equal(maskWeight(mask, 0.2 + 0.02, 0.2 + 0.02, 100, 100), 0);
});

test("linear: full at the Full handle, zero at the Fade handle", () => {
  const mask = { ...createMask("linear", "l"), x1: 0.5, y1: 1, x2: 0.5, y2: 0 };
  assert.equal(maskWeight(mask, 0.5, 1, 100, 100), 1);
  assert.equal(maskWeight(mask, 0.5, 0, 100, 100), 0);
  near(maskWeight(mask, 0.5, 0.5, 100, 100), 0.5, 1e-9);
  assert.equal(maskWeight(mask, 0.5, -0.5, 100, 100), 0, "beyond the fade end");
});

test("invert and amount reshape the weight", () => {
  const base = { ...createMask("rectangle", "r"), feather: 0 };
  assert.equal(maskWeight({ ...base, invert: true }, 0.5, 0.5, 50, 50), 0);
  assert.equal(maskWeight({ ...base, invert: true }, 0.02, 0.02, 50, 50), 1);
  assert.equal(maskWeight({ ...base, amount: 0.25 }, 0.5, 0.5, 50, 50), 0.25);
});

test("the weight map covers every pixel", () => {
  const map = maskWeightMap(createMask("ellipse", "e"), 9, 7);
  assert.equal(map.length, 63);
  assert.ok(map.every((w) => w >= 0 && w <= 1));
  assert.equal(map[3 * 9 + 4], 1, "center pixel");
  assert.equal(map[0], 0, "corner pixel");
});

/* ------------------------------ Blending ------------------------------- */

test("applyMasks brightens inside the mask only and keeps the source", () => {
  const width = 20;
  const height = 20;
  const source = image(width, height);
  const mask = { ...createMask("rectangle", "r"), width: 0.5, height: 0.5, feather: 0, exposure: 1 };
  const result = applyMasks(source, width, height, [mask]);
  const at = (x, y) => result[(y * width + x) * 4];
  assert.ok(at(10, 10) > 80, "center brightened");
  assert.equal(at(1, 1), 80, "corner untouched");
  assert.equal(result[(10 * width + 10) * 4 + 3], 255, "alpha kept");
  assert.deepEqual(Array.from(source), Array.from(image(width, height)), "source unchanged");
  assert.notStrictEqual(result, source);
});

test("neutral, disabled and zero-amount masks leave the image unchanged", () => {
  const source = image(6, 6);
  const adjusted = { ...createMask("ellipse", "e"), exposure: 1 };
  for (const mask of [
    createMask("ellipse", "e"),
    { ...adjusted, enabled: false },
    { ...adjusted, amount: 0 }
  ]) {
    assert.deepEqual(Array.from(applyMasks(source, 6, 6, [mask])), Array.from(source));
  }
});

test("transparent pixels stay untouched", () => {
  const source = image(4, 4, [80, 80, 80, 0]);
  const mask = { ...createMask("rectangle", "r"), width: 2, height: 2, exposure: 2 };
  assert.deepEqual(Array.from(applyMasks(source, 4, 4, [mask])), Array.from(source));
});

test("masks stack: two half-amount masks differ from one full mask", () => {
  const source = image(4, 4);
  const full = { ...createMask("rectangle", "a"), width: 2, height: 2, exposure: 1 };
  const once = applyMasks(source, 4, 4, [full]);
  const twice = applyMasks(source, 4, 4, [full, { ...full, id: "b" }]);
  assert.ok(twice[0] > once[0], "the second mask works on the first mask's result");
});

test("temperature warms (more red, less blue) and tint shifts green", () => {
  const warm = maskColorSettings({ ...createMask("ellipse", "e"), temperature: 1 });
  assert.ok(warm.red_gain > 1 && warm.blue_gain < 1);
  assert.equal(warm.green_gain, 1);
  const magenta = maskColorSettings({ ...createMask("ellipse", "e"), tint: 1 });
  assert.ok(magenta.green_gain < 1);

  const source = image(4, 4, [100, 100, 100, 255]);
  const mask = { ...createMask("rectangle", "r"), width: 2, height: 2, temperature: 1 };
  const result = applyMasks(source, 4, 4, [mask]);
  assert.ok(result[0] > 100 && result[2] < 100, "red up, blue down");
});

/* ------------------------------ Handles -------------------------------- */

test("handles: rectangles have center and corner, linear masks two ends", () => {
  assert.deepEqual(maskHandles(createMask("rectangle", "r")).map((h) => h.id), ["center", "corner"]);
  assert.deepEqual(maskHandles(createMask("linear", "l")).map((h) => h.id), ["full", "fade"]);
  const corner = maskHandles({ ...createMask("ellipse", "e"), x: 0.5, width: 0.4 })[1];
  near(corner.x, 0.7);
});

test("dragging handles moves, resizes and clamps", () => {
  const mask = createMask("ellipse", "e");
  const moved = moveMaskHandle(mask, "center", 0.2, 1.4);
  assert.equal(moved.x, 0.2);
  assert.equal(moved.y, 1, "clamped to the image");
  assert.equal(mask.x, 0.5, "the original mask is not modified");

  const resized = moveMaskHandle(mask, "corner", 0.8, 0.6);
  near(resized.width, 0.6);
  near(resized.height, 0.2);
  const tiny = moveMaskHandle(mask, "corner", 0.5, 0.5);
  assert.ok(tiny.width > 0 && tiny.height > 0, "never shrinks to nothing");

  const linear = moveMaskHandle(createMask("linear", "l"), "fade", 0.1, 0.2);
  assert.deepEqual([linear.x2, linear.y2], [0.1, 0.2]);
  assert.throws(() => moveMaskHandle(mask, "elbow", 0, 0), /Unknown mask handle/);
});

/* -------------------------- Legacy presets ----------------------------- */

test("old presets without a gradient produce no mask", () => {
  assert.equal(maskFromLegacyGradient(validatedSpatial(SPATIAL_DEFAULTS)), null);
});

test("an old linear gradient becomes an equivalent linear mask", () => {
  const spatial = validatedSpatial({
    gradient_enabled: true, gradient_exposure: 1.2, gradient_saturation: 0.8,
    gradient_full_x: 0.4, gradient_full_y: 0.9, gradient_zero_x: 0.5, gradient_zero_y: 0.2
  });
  const mask = maskFromLegacyGradient(spatial, "m7");
  assert.equal(mask.shape, "linear");
  assert.equal(mask.id, "m7");
  assert.deepEqual([mask.x1, mask.y1, mask.x2, mask.y2], [0.4, 0.9, 0.5, 0.2]);
  assert.equal(mask.exposure, 1.2);
  assert.equal(mask.saturation, 0.8);
  assert.deepEqual(validatedMask(mask), mask);
});

test("an old radial gradient becomes an ellipse fading from its center", () => {
  const spatial = validatedSpatial({
    gradient_enabled: true, gradient_type: "radial", gradient_exposure: 1,
    gradient_full_x: 0.5, gradient_full_y: 0.5, gradient_zero_x: 0.5, gradient_zero_y: 0.2
  });
  const mask = maskFromLegacyGradient(spatial);
  assert.equal(mask.shape, "ellipse");
  near(mask.width, 0.6);
  assert.equal(mask.feather, 1);
  // Like the old radial gradient: full at the center, fading to 0 at the radius.
  assert.equal(maskWeight(mask, 0.5, 0.5, 100, 100), 1);
  assert.equal(maskWeight(mask, 0.5, 0.2, 100, 100), 0);
  assert.deepEqual(validatedMask(mask), mask);
});

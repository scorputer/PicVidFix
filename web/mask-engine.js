/**
 * PicVidFix Web: masks (local adjustments).
 *
 * WHAT A MASK IS
 * --------------
 * A mask selects part of the photo and applies its own adjustments there.
 * Every pixel gets a "weight" from 0 (untouched) to 1 (full effect):
 *
 *     ┌──────────────────────┐   rectangle or ellipse:
 *     │   ┌──────────────┐   │   - outside the outline: weight 0
 *     │   │  weight = 1  │   │   - inside the dashed inner line: weight 1
 *     │   └──────────────┘   │   - in between (the "feather" band) the weight
 *     └──────────────────────┘     rises smoothly from 0 to 1
 *
 *   linear: weight is 1 at the "Full" handle and fades to 0 at the "Fade"
 *   handle, like a graduated filter.
 *
 * The final weight is then optionally inverted (to affect everything EXCEPT
 * the shape) and multiplied by the mask's "amount".
 *
 * HOW MASKS ARE APPLIED
 * ---------------------
 * For each mask, the whole image is corrected with the mask's adjustments by
 * the normal color engine, and the result is blended into the image using
 * the weights. Masks stack in order, like layers: mask 2 works on the result
 * of mask 1.
 *
 * COORDINATES
 * -----------
 * Positions and sizes are stored as fractions of the image (0 = left/top
 * edge, 1 = right/bottom edge), so a mask lines up the same way on the small
 * preview and on the full-resolution export.
 *
 * This module has no DOM dependencies; it runs in the Web Worker, the page
 * and Node.js tests alike.
 */

import { correctPixels } from "./color-engine.js";

/** The shapes a mask can have. */
export const MASK_SHAPES = Object.freeze(["rectangle", "ellipse", "linear"]);

/** Human-readable shape names, used for labels such as "Ellipse 2". */
export const SHAPE_LABELS = Object.freeze({
  rectangle: "Rectangle",
  ellipse: "Ellipse",
  linear: "Linear"
});

/** At most this many masks, to keep previews fast on phones. */
export const MAX_MASKS = 8;

/**
 * Sliders that belong to each mask. "shape" controls change the mask itself;
 * "adjust" controls are the corrections applied inside the mask.
 * The ranges mirror the global controls in color-engine.js.
 */
export const MASK_CONTROLS = Object.freeze([
  { id: "feather", label: "Feather", group: "shape", min: 0, max: 1, step: 0.01 },
  { id: "amount", label: "Amount", group: "shape", min: 0, max: 1, step: 0.01 },
  { id: "exposure", label: "Exposure (EV)", group: "adjust", min: -3, max: 3, step: 0.01 },
  { id: "contrast", label: "Contrast", group: "adjust", min: 0, max: 3, step: 0.01 },
  { id: "highlights", label: "Highlights", group: "adjust", min: -5, max: 5, step: 0.01 },
  { id: "shadows", label: "Shadows", group: "adjust", min: -5, max: 5, step: 0.01 },
  { id: "saturation", label: "Saturation", group: "adjust", min: 0, max: 3, step: 0.01 },
  { id: "vibrance", label: "Vibrance", group: "adjust", min: -1, max: 1, step: 0.01 },
  { id: "temperature", label: "Temperature", group: "adjust", min: -1, max: 1, step: 0.01 },
  { id: "tint", label: "Tint", group: "adjust", min: -1, max: 1, step: 0.01 },
  { id: "sharpness", label: "Sharpness", group: "adjust", min: 0, max: 2, step: 0.01 }
]);

/** Default value for every mask slider. */
export const MASK_CONTROL_DEFAULTS = Object.freeze({
  feather: 0.35,
  amount: 1,
  exposure: 0,
  contrast: 1,
  highlights: 0,
  shadows: 0,
  saturation: 1,
  vibrance: 0,
  temperature: 0,
  tint: 0,
  sharpness: 0
});

/** Ids of the "adjust" sliders, in display order. */
export const ADJUSTMENT_IDS = Object.freeze(
  MASK_CONTROLS.filter((control) => control.group === "adjust").map((control) => control.id)
);

/** Smallest rectangle/ellipse size, as a fraction of the image. */
const MIN_SIZE = 0.02;
/** Largest size; shapes may extend past the image edges. */
const MAX_SIZE = 3;

/** How strongly the Temperature and Tint sliders shift the color channels. */
const TEMPERATURE_STRENGTH = 0.3;
const TINT_STRENGTH = 0.25;

function clamp(value, low, high) {
  return Math.min(high, Math.max(low, value));
}

/** Smooth 0..1 ramp with gentle ends, so feathered edges show no seam. */
function smoothstep(t) {
  const x = clamp(t, 0, 1);
  return x * x * (3 - 2 * x);
}

/**
 * Create a new mask with sensible defaults.
 * @param {string} shape One of MASK_SHAPES.
 * @param {string} id    Unique id, for example "m3".
 * @returns {object} A complete, valid mask.
 */
export function createMask(shape, id) {
  if (!MASK_SHAPES.includes(shape)) throw new Error("Unknown mask shape: " + shape);
  return {
    id: String(id),
    shape,
    enabled: true,
    invert: false,
    // Rectangle and ellipse: center (x, y) and full width/height.
    x: 0.5,
    y: 0.5,
    width: 0.45,
    height: 0.45,
    // Linear: (x1, y1) is the full-effect end, (x2, y2) the fade end.
    x1: 0.5,
    y1: 0.9,
    x2: 0.5,
    y2: 0.45,
    ...MASK_CONTROL_DEFAULTS
  };
}

/**
 * Check a mask from a preset or the editor and return a clean copy.
 * Missing values get defaults; bad values throw a readable error.
 * @param {object} input
 * @returns {object}
 */
export function validatedMask(input) {
  if (!input || typeof input !== "object" || Array.isArray(input)) {
    throw new Error("Invalid mask.");
  }
  if (!MASK_SHAPES.includes(input.shape)) {
    throw new Error("Mask shape must be rectangle, ellipse or linear.");
  }
  const mask = createMask(input.shape, input.id ?? "m1");
  mask.enabled = Boolean(input.enabled ?? true);
  mask.invert = Boolean(input.invert ?? false);

  const number = (key, low, high) => {
    if (input[key] === undefined) return;
    const value = Number(input[key]);
    if (!Number.isFinite(value) || value < low || value > high) {
      throw new Error("Mask " + key + " must be between " + low + " and " + high + ".");
    }
    mask[key] = value;
  };
  for (const key of ["x", "y", "x1", "y1", "x2", "y2"]) number(key, 0, 1);
  number("width", MIN_SIZE, MAX_SIZE);
  number("height", MIN_SIZE, MAX_SIZE);
  for (const control of MASK_CONTROLS) number(control.id, control.min, control.max);
  return mask;
}

/**
 * Validate a whole list of masks (for example from a preset).
 * Ids are made unique so the editor can tell masks apart.
 * @param {object[]} list
 * @returns {object[]}
 */
export function validatedMasks(list = []) {
  if (!Array.isArray(list)) throw new Error("Masks must be a list.");
  if (list.length > MAX_MASKS) throw new Error("At most " + MAX_MASKS + " masks are supported.");
  const seen = new Set();
  return list.map((input, index) => {
    const mask = validatedMask(input);
    if (seen.has(mask.id)) mask.id = "m" + (index + 1) + "-" + seen.size;
    seen.add(mask.id);
    return mask;
  });
}

/**
 * Build a fast weight function for one mask on an image of a given size.
 *
 * Doing the setup once (instead of per pixel) matters: a 24-megapixel
 * export calls the returned function 24 million times.
 *
 * Rectangle and ellipse distances are measured in real pixels, so the
 * feather band has the same width on every side, even for wide shapes.
 * The band width is `feather` times the shape's smaller half-size: feather
 * 0 gives a hard edge, feather 1 fades all the way to the center.
 *
 * @param {object} mask   A validated mask.
 * @param {number} width  Image width in pixels.
 * @param {number} height Image height in pixels.
 * @returns {(px: number, py: number) => number} Weight 0..1 for a pixel
 *          position given in pixels (use pixel centers: x + 0.5).
 */
export function maskWeightFunction(mask, width, height) {
  const finish = (weight) => {
    const shaped = mask.invert ? 1 - weight : weight;
    return shaped * mask.amount;
  };

  if (mask.shape === "linear") {
    // Work in fractions of the image, like the original regional gradient,
    // so the handles behave identically on any aspect ratio.
    const dx = mask.x1 - mask.x2;
    const dy = mask.y1 - mask.y2;
    const lengthSquared = dx * dx + dy * dy;
    if (lengthSquared < 1e-10) return () => finish(0);
    return (px, py) => {
      const t = ((px / width - mask.x2) * dx + (py / height - mask.y2) * dy) / lengthSquared;
      return finish(smoothstep(t));
    };
  }

  const cx = mask.x * width;
  const cy = mask.y * height;
  const a = (mask.width * width) / 2;   // half-width in pixels
  const b = (mask.height * height) / 2; // half-height in pixels
  const band = mask.feather * Math.min(a, b);
  const toWeight = (inside) => {
    if (inside <= 0) return 0;
    if (band <= 0) return 1;
    return smoothstep(inside / band);
  };

  if (mask.shape === "rectangle") {
    return (px, py) => finish(toWeight(Math.min(a - Math.abs(px - cx), b - Math.abs(py - cy))));
  }

  // Ellipse. The exact distance to an ellipse's edge has no simple formula,
  // so we use the standard first-order estimate (value / gradient length).
  // It is exact for circles and very close near the edge of any ellipse,
  // which is where the feather band lives.
  const a2 = a * a;
  const b2 = b * b;
  const a4 = a2 * a2;
  const b4 = b2 * b2;
  const smaller = Math.min(a, b);
  return (px, py) => {
    const p = px - cx;
    const q = py - cy;
    const r = Math.sqrt((p * p) / a2 + (q * q) / b2); // 1 on the outline
    if (r >= 1) return finish(0);
    const gradient = Math.sqrt((p * p) / a4 + (q * q) / b4);
    const inside = gradient > 1e-12 ? ((1 - r) * r) / gradient : smaller;
    return finish(toWeight(inside));
  };
}

/**
 * Weight for one pixel, given as fractions of the image (0..1).
 * Convenient for tests and hit-testing; use maskWeightFunction for speed.
 */
export function maskWeight(mask, fx, fy, width, height) {
  return maskWeightFunction(validatedMask(mask), width, height)(fx * width, fy * height);
}

/**
 * Weights for every pixel, used to draw the mask overlay.
 * @returns {Float32Array} width × height values, row by row.
 */
export function maskWeightMap(mask, width, height) {
  const weightAt = maskWeightFunction(validatedMask(mask), width, height);
  const map = new Float32Array(width * height);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) map[y * width + x] = weightAt(x + 0.5, y + 0.5);
  }
  return map;
}

/**
 * Convert a mask's adjustment sliders into settings for correctPixels().
 * Temperature and tint become red/green/blue channel gains:
 *   warmer  -> more red, less blue
 *   tint +  -> more magenta (less green); tint − -> more green
 */
export function maskColorSettings(mask) {
  const warm = mask.temperature * TEMPERATURE_STRENGTH;
  const tint = mask.tint * TINT_STRENGTH;
  return {
    exposure: mask.exposure,
    contrast: mask.contrast,
    highlights: mask.highlights,
    shadows: mask.shadows,
    saturation: mask.saturation,
    vibrance: mask.vibrance,
    sharpness: mask.sharpness,
    red_gain: 1 + warm,
    green_gain: 1 - tint,
    blue_gain: 1 - warm
  };
}

/** True when a mask would not change any pixel. */
export function isMaskNeutral(mask) {
  if (!mask.enabled || mask.amount === 0) return true;
  return ADJUSTMENT_IDS.every((id) => mask[id] === MASK_CONTROL_DEFAULTS[id]);
}

/**
 * Apply a list of masks to an RGBA image and return a NEW image.
 * The source is never modified. Fully transparent pixels (for example
 * corners left empty by rotation) are skipped.
 *
 * @param {Uint8ClampedArray} source RGBA pixels.
 * @param {number} width
 * @param {number} height
 * @param {object[]} masks Masks in stacking order.
 * @returns {Uint8ClampedArray}
 */
export function applyMasks(source, width, height, masks = []) {
  let current = new Uint8ClampedArray(source);
  for (const mask of validatedMasks(masks)) {
    if (isMaskNeutral(mask)) continue;
    const weightAt = maskWeightFunction(mask, width, height);
    const corrected = correctPixels(current, width, height, maskColorSettings(mask));
    const blended = new Uint8ClampedArray(current);
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        const i = (y * width + x) * 4;
        if (current[i + 3] === 0) continue;
        const weight = weightAt(x + 0.5, y + 0.5);
        if (weight <= 0) continue;
        for (let channel = 0; channel < 3; channel++) {
          const from = current[i + channel];
          blended[i + channel] = Math.round(from + (corrected[i + channel] - from) * weight);
        }
      }
    }
    current = blended;
  }
  return current;
}

/**
 * The draggable points of a mask, as fractions of the image.
 *   rectangle/ellipse: "center" (move) and "corner" (resize)
 *   linear: "full" and "fade" ends
 * @returns {{id: string, x: number, y: number}[]}
 */
export function maskHandles(mask) {
  if (mask.shape === "linear") {
    return [
      { id: "full", x: mask.x1, y: mask.y1 },
      { id: "fade", x: mask.x2, y: mask.y2 }
    ];
  }
  return [
    { id: "center", x: mask.x, y: mask.y },
    {
      id: "corner",
      x: clamp(mask.x + mask.width / 2, 0, 1),
      y: clamp(mask.y + mask.height / 2, 0, 1)
    }
  ];
}

/**
 * Return a copy of `mask` with one handle dragged to (fx, fy).
 *   center: moves the shape
 *   corner: resizes it symmetrically around its center
 *   full/fade: moves that end of a linear mask
 * Positions are clamped to the image; sizes to the allowed range.
 */
export function moveMaskHandle(mask, handleId, fx, fy) {
  const x = clamp(fx, 0, 1);
  const y = clamp(fy, 0, 1);
  const next = { ...mask };
  switch (handleId) {
    case "center":
      next.x = x;
      next.y = y;
      break;
    case "corner":
      next.width = clamp(2 * Math.abs(x - mask.x), MIN_SIZE, MAX_SIZE);
      next.height = clamp(2 * Math.abs(y - mask.y), MIN_SIZE, MAX_SIZE);
      break;
    case "full":
      next.x1 = x;
      next.y1 = y;
      break;
    case "fade":
      next.x2 = x;
      next.y2 = y;
      break;
    default:
      throw new Error("Unknown mask handle: " + handleId);
  }
  return next;
}

/**
 * Convert the single "regional gradient" from Web v0.4 and earlier presets
 * into a mask, so old presets keep working.
 *
 *   linear gradient -> linear mask (identical handle behavior)
 *   radial gradient -> ellipse mask fading from its center (very close)
 *
 * @param {object} spatial A validated spatial settings object.
 * @param {string} [id]    Id for the new mask.
 * @returns {object|null}  The mask, or null if the gradient was off.
 */
export function maskFromLegacyGradient(spatial, id = "m1") {
  if (!spatial?.gradient_enabled) return null;
  const adjust = {
    exposure: clamp(spatial.gradient_exposure ?? 0, -3, 3),
    saturation: clamp(spatial.gradient_saturation ?? 1, 0, 3)
  };
  if (spatial.gradient_type === "radial") {
    const radius = Math.hypot(
      spatial.gradient_full_x - spatial.gradient_zero_x,
      spatial.gradient_full_y - spatial.gradient_zero_y
    );
    const size = clamp(2 * radius, MIN_SIZE, MAX_SIZE);
    return {
      ...createMask("ellipse", id),
      x: spatial.gradient_full_x,
      y: spatial.gradient_full_y,
      width: size,
      height: size,
      feather: 1,
      ...adjust
    };
  }
  return {
    ...createMask("linear", id),
    x1: spatial.gradient_full_x,
    y1: spatial.gradient_full_y,
    x2: spatial.gradient_zero_x,
    y2: spatial.gradient_zero_y,
    ...adjust
  };
}

/**
 * PicVidFix Web: how adjustment controls are grouped in the interface.
 *
 * WHY THIS FILE EXISTS
 * --------------------
 * The image engines (color-engine.js and spatial-engine.js) define WHAT can
 * be adjusted: each control's id, label and valid range. This file decides
 * WHERE each control appears on screen and HOW its value reads to a person
 * (for example "+0.35 EV" instead of a bare "0.35").
 *
 * Keeping layout separate from the math means you can rearrange the
 * interface without touching image processing code, and the unit tests in
 * tests/panel-config.test.mjs check that no control was lost or duplicated.
 *
 * This module has no DOM (web page) dependencies, so Node.js can test it.
 */

/**
 * Which settings object a control belongs to.
 *  - "color"   -> state.settings, validated by color-engine.js
 *  - "spatial" -> state.spatial, validated by spatial-engine.js
 *  - "mask"    -> the selected mask, validated by mask-engine.js
 */
export const SOURCES = Object.freeze({ COLOR: "color", SPATIAL: "spatial", MASK: "mask" });

/**
 * Engine controls that are intentionally NOT shown. The single regional
 * gradient from Web v0.4 was replaced by masks; old presets that use it are
 * converted to a mask when loaded (see maskFromLegacyGradient).
 */
export const LEGACY_CONTROLS = Object.freeze([
  "spatial:gradient_exposure",
  "spatial:gradient_saturation"
]);

/**
 * Each panel is one tab in the interface.
 *
 * Panel fields:
 *   id       Short identifier, used in HTML ids such as "panel-light".
 *   label    Text shown on the tab.
 *   icon     Name of an inline SVG icon (see ICONS in controls-ui.js).
 *   title    Longer heading shown at the top of the panel on wide screens.
 *   controls Sliders shown in this panel, in display order.
 *
 * Control fields:
 *   source   SOURCES.COLOR or SOURCES.SPATIAL (see above).
 *   id       Must match an id in CONTROLS or SPATIAL_CONTROLS.
 *   short    Compact name for the phone "chip" buttons.
 *   format   How the value is displayed:
 *              decimals  digits after the decimal point
 *              signed    show "+" for positive numbers (good for +/- edits)
 *              suffix    unit text such as "EV", "°" or "×"
 *              scale     optional display multiplier, e.g. 100 to show
 *                        a 0..1 value as 0..100 "%"
 */
export const PANELS = Object.freeze([
  {
    id: "light",
    label: "Light",
    icon: "sun",
    title: "Light & tone",
    controls: [
      { source: "color", id: "exposure", short: "Exposure", format: { decimals: 2, signed: true, suffix: "EV" } },
      { source: "color", id: "brightness", short: "Brightness", format: { decimals: 0, signed: true, suffix: "" } },
      { source: "color", id: "contrast", short: "Contrast", format: { decimals: 2, signed: false, suffix: "×" } },
      { source: "color", id: "highlights", short: "Highlights", format: { decimals: 2, signed: true, suffix: "" } },
      { source: "color", id: "shadows", short: "Shadows", format: { decimals: 2, signed: true, suffix: "" } },
      { source: "color", id: "gamma", short: "Gamma", format: { decimals: 2, signed: false, suffix: "" } }
    ]
  },
  {
    id: "color",
    label: "Color",
    icon: "drop",
    title: "Color & detail",
    controls: [
      { source: "color", id: "saturation", short: "Saturation", format: { decimals: 2, signed: false, suffix: "×" } },
      { source: "color", id: "vibrance", short: "Vibrance", format: { decimals: 2, signed: true, suffix: "" } },
      { source: "color", id: "sharpness", short: "Sharpness", format: { decimals: 2, signed: false, suffix: "" } },
      { source: "color", id: "hue_low", short: "Blue low", format: { decimals: 0, signed: false, suffix: "" } },
      { source: "color", id: "hue_high", short: "Blue high", format: { decimals: 0, signed: false, suffix: "" } }
    ]
  },
  {
    id: "balance",
    label: "Balance",
    icon: "scale",
    title: "White balance",
    controls: [
      { source: "color", id: "red_gain", short: "Red", format: { decimals: 3, signed: false, suffix: "×" } },
      { source: "color", id: "green_gain", short: "Green", format: { decimals: 3, signed: false, suffix: "×" } },
      { source: "color", id: "blue_gain", short: "Blue", format: { decimals: 3, signed: false, suffix: "×" } }
    ]
  },
  {
    id: "geometry",
    label: "Geometry",
    icon: "crop",
    title: "Straighten & perspective",
    controls: [
      { source: "spatial", id: "rotation", short: "Straighten", format: { decimals: 1, signed: true, suffix: "°" } },
      { source: "spatial", id: "perspective_vertical", short: "Vertical", format: { decimals: 2, signed: true, suffix: "" } },
      { source: "spatial", id: "perspective_horizontal", short: "Horizontal", format: { decimals: 2, signed: true, suffix: "" } }
    ]
  },
  {
    // Sliders here edit the SELECTED mask (see mask-engine.js).
    id: "masks",
    label: "Masks",
    icon: "mask",
    title: "Masks",
    controls: [
      { source: "mask", id: "exposure", short: "Exposure", format: { decimals: 2, signed: true, suffix: "EV" } },
      { source: "mask", id: "feather", short: "Feather", format: { decimals: 0, signed: false, suffix: "%", scale: 100 } },
      { source: "mask", id: "contrast", short: "Contrast", format: { decimals: 2, signed: false, suffix: "×" } },
      { source: "mask", id: "highlights", short: "Highlights", format: { decimals: 2, signed: true, suffix: "" } },
      { source: "mask", id: "shadows", short: "Shadows", format: { decimals: 2, signed: true, suffix: "" } },
      { source: "mask", id: "saturation", short: "Saturation", format: { decimals: 2, signed: false, suffix: "×" } },
      { source: "mask", id: "vibrance", short: "Vibrance", format: { decimals: 2, signed: true, suffix: "" } },
      { source: "mask", id: "temperature", short: "Warmth", format: { decimals: 2, signed: true, suffix: "" } },
      { source: "mask", id: "tint", short: "Tint", format: { decimals: 2, signed: true, suffix: "" } },
      { source: "mask", id: "sharpness", short: "Sharpness", format: { decimals: 2, signed: false, suffix: "" } },
      { source: "mask", id: "amount", short: "Amount", format: { decimals: 0, signed: false, suffix: "%", scale: 100 } }
    ]
  },
  {
    // Inspect has no sliders: it holds zoom, pixel readout and box tools.
    id: "inspect",
    label: "Inspect",
    icon: "target",
    title: "Zoom & measure",
    controls: []
  }
]);

/** The tab shown when the page first opens. */
export const DEFAULT_PANEL_ID = "light";

/**
 * Find a panel by id.
 * @param {string} id
 * @returns {object|undefined} The panel, or undefined when not found.
 */
export function panelById(id) {
  return PANELS.find((panel) => panel.id === id);
}

/**
 * List every slider placement as "source:id" strings, e.g. "color:exposure".
 * Tests use this to prove each engine control appears exactly once.
 * @returns {string[]}
 */
export function placedControlKeys() {
  return PANELS.flatMap((panel) =>
    panel.controls.map((control) => control.source + ":" + control.id)
  );
}

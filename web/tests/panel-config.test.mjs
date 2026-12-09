/**
 * Tests for panel-config.js: the grouping of sliders into interface tabs.
 *
 * These tests protect against easy-to-miss mistakes, such as adding a new
 * control to the engine but forgetting to show it, or misspelling an id.
 * Run with:  cd web && npm test
 */
import test from "node:test";
import assert from "node:assert/strict";

import { CONTROLS } from "../color-engine.js";
import { SPATIAL_CONTROLS } from "../spatial-engine.js";
import { MASK_CONTROLS } from "../mask-engine.js";
import {
  PANELS,
  SOURCES,
  LEGACY_CONTROLS,
  DEFAULT_PANEL_ID,
  panelById,
  placedControlKeys
} from "../panel-config.js";

test("every engine control appears in exactly one panel (except legacy ones)", () => {
  const expected = [
    ...CONTROLS.map((control) => "color:" + control.id),
    ...SPATIAL_CONTROLS.map((control) => "spatial:" + control.id),
    ...MASK_CONTROLS.map((control) => "mask:" + control.id)
  ].filter((key) => !LEGACY_CONTROLS.includes(key)).sort();
  const placed = placedControlKeys();
  // No duplicates: the Set would be smaller than the array if any repeated.
  assert.equal(new Set(placed).size, placed.length, "a control is listed twice");
  assert.deepEqual([...placed].sort(), expected);
});

test("each placed control refers to a real engine control in its source", () => {
  const idsBySource = {
    [SOURCES.COLOR]: new Set(CONTROLS.map((control) => control.id)),
    [SOURCES.SPATIAL]: new Set(SPATIAL_CONTROLS.map((control) => control.id)),
    [SOURCES.MASK]: new Set(MASK_CONTROLS.map((control) => control.id))
  };
  for (const panel of PANELS) {
    for (const control of panel.controls) {
      const ids = idsBySource[control.source];
      assert.ok(ids, control.id + " has an unknown source");
      assert.ok(ids.has(control.id), control.id + " is not a " + control.source + " control");
    }
  }
});

test("panels have unique ids, labels, icons and readable formats", () => {
  const ids = PANELS.map((panel) => panel.id);
  assert.equal(new Set(ids).size, ids.length);
  for (const panel of PANELS) {
    assert.match(panel.id, /^[a-z]+$/, "panel ids are used in HTML ids");
    assert.ok(panel.label.length > 0 && panel.label.length <= 10,
      panel.label + " must be short enough for a phone tab");
    assert.ok(panel.icon && panel.title);
    for (const control of panel.controls) {
      assert.ok(control.short.length <= 12, control.short + " is too long for a chip");
      assert.ok(Number.isInteger(control.format.decimals));
      assert.equal(typeof control.format.signed, "boolean");
      assert.equal(typeof control.format.suffix, "string");
      if (control.format.scale !== undefined) assert.ok(control.format.scale > 0);
    }
  }
});

test("phone tab bar stays small enough for a narrow screen", () => {
  // Six tabs of ~60px fit a 360px-wide phone; more would need scrolling.
  assert.ok(PANELS.length <= 6);
});

test("panel lookup finds known panels and the default panel exists", () => {
  assert.equal(panelById("geometry").title, "Straighten & perspective");
  assert.equal(panelById("missing"), undefined);
  assert.ok(panelById(DEFAULT_PANEL_ID));
});

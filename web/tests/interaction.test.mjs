/**
 * Tests for interaction.js: deciding what touch and mouse drags do.
 * Run with:  cd web && npm test
 */
import test from "node:test";
import assert from "node:assert/strict";

import {
  DRAG_ACTIONS,
  COMPARE_MODES,
  chooseDragAction,
  splitPercentFromPointer,
  splitKeyStep,
  distance,
  midpoint,
  pinchZoom,
  isDoubleTap,
  isTap,
  doubleTapZoomTarget
} from "../interaction.js";

test("two fingers always pinch, even while a tool is active", () => {
  assert.equal(chooseDragAction({ pointerCount: 2, tool: "region" }), DRAG_ACTIONS.PINCH);
  assert.equal(chooseDragAction({ pointerCount: 3 }), DRAG_ACTIONS.PINCH);
});

test("no pointers means no action", () => {
  assert.equal(chooseDragAction({ pointerCount: 0 }), DRAG_ACTIONS.NONE);
});

test("forced pan (Space or middle button) only pans when there is room", () => {
  assert.equal(chooseDragAction({ pointerCount: 1, forcePan: true, canPan: true, tool: "patch" }),
    DRAG_ACTIONS.PAN);
  assert.equal(chooseDragAction({ pointerCount: 1, forcePan: true, canPan: false }),
    DRAG_ACTIONS.NONE);
});

test("active tools take priority over handles and the divider", () => {
  const busy = { pointerCount: 1, onGradientHandle: true, nearSplit: true, canPan: true };
  assert.equal(chooseDragAction({ ...busy, tool: "patch" }), DRAG_ACTIONS.PATCH);
  assert.equal(chooseDragAction({ ...busy, tool: "region" }), DRAG_ACTIONS.REGION);
});

test("gradient handles win over the divider", () => {
  assert.equal(chooseDragAction({ pointerCount: 1, onGradientHandle: true, nearSplit: true }),
    DRAG_ACTIONS.GRADIENT);
});

test("near the divider drags it, even when zoomed in", () => {
  assert.equal(chooseDragAction({ pointerCount: 1, nearSplit: true, canPan: true }),
    DRAG_ACTIONS.SPLIT);
});

test("away from the divider, a zoomed photo pans", () => {
  assert.equal(chooseDragAction({ pointerCount: 1, canPan: true }), DRAG_ACTIONS.PAN);
});

test("a fitted photo in split view moves the divider from anywhere", () => {
  assert.equal(chooseDragAction({ pointerCount: 1 }), DRAG_ACTIONS.SPLIT);
});

test("before-only and after-only views never move the divider", () => {
  for (const compareMode of [COMPARE_MODES.BEFORE, COMPARE_MODES.AFTER]) {
    assert.equal(chooseDragAction({ pointerCount: 1, compareMode, nearSplit: true }),
      DRAG_ACTIONS.NONE);
    assert.equal(chooseDragAction({ pointerCount: 1, compareMode, canPan: true }),
      DRAG_ACTIONS.PAN);
  }
});

test("splitPercentFromPointer converts and clamps pointer positions", () => {
  const rect = { left: 100, width: 400 };
  assert.equal(splitPercentFromPointer(300, rect), 50);
  assert.equal(splitPercentFromPointer(0, rect), 0);
  assert.equal(splitPercentFromPointer(900, rect), 100);
  assert.equal(splitPercentFromPointer(300, { left: 0, width: 0 }), null);
  assert.equal(splitPercentFromPointer(Number.NaN, rect), null);
});

test("splitKeyStep supports arrows, Shift, paging, Home and End", () => {
  assert.equal(splitKeyStep(50, "ArrowLeft"), 49);
  assert.equal(splitKeyStep(50, "ArrowRight", true), 60);
  assert.equal(splitKeyStep(50, "ArrowUp"), 51);
  assert.equal(splitKeyStep(5, "PageDown"), 0);
  assert.equal(splitKeyStep(95, "PageUp"), 100);
  assert.equal(splitKeyStep(40, "Home"), 0);
  assert.equal(splitKeyStep(40, "End"), 100);
  assert.equal(splitKeyStep(40, "Enter"), null);
});

test("distance and midpoint describe a two-finger pinch", () => {
  assert.equal(distance({ x: 0, y: 0 }, { x: 3, y: 4 }), 5);
  assert.deepEqual(midpoint({ x: 0, y: 10 }, { x: 20, y: 30 }), { x: 10, y: 20 });
});

test("pinchZoom scales with finger spread and rejects bad input", () => {
  assert.equal(pinchZoom(0.5, 100, 200), 1);
  assert.equal(pinchZoom(1, 200, 100), 0.5);
  assert.equal(pinchZoom(1, 0, 100), null);
  assert.equal(pinchZoom(-1, 100, 100), null);
});

test("isDoubleTap requires two nearby taps close together in time", () => {
  const first = { x: 100, y: 100, time: 1000 };
  assert.equal(isDoubleTap(first, { x: 105, y: 102, time: 1200 }), true);
  assert.equal(isDoubleTap(first, { x: 105, y: 102, time: 1500 }), false, "too slow");
  assert.equal(isDoubleTap(first, { x: 200, y: 100, time: 1100 }), false, "too far");
  assert.equal(isDoubleTap(null, first), false);
  assert.equal(isDoubleTap(first, { x: 100, y: 100, time: 900 }), false, "time went backwards");
});

test("isTap separates quick taps from drags and long presses", () => {
  const down = { x: 10, y: 10, time: 0 };
  assert.equal(isTap(down, { x: 14, y: 12, time: 150 }), true);
  assert.equal(isTap(down, { x: 60, y: 10, time: 150 }), false);
  assert.equal(isTap(down, { x: 10, y: 10, time: 900 }), false);
});

test("double-tap zooms in from fit and returns to fit when zoomed", () => {
  // A large photo that fits at 16%: zoom in to 100%.
  assert.equal(doubleTapZoomTarget(null, 0.16), 1);
  // A small photo already at 100% when fitted: zoom in to 250%.
  assert.equal(doubleTapZoomTarget(null, 1), 2.5);
  // Already zoomed in: go back to fit (null).
  assert.equal(doubleTapZoomTarget(1, 0.16), null);
  // A manual zoom equal to fit counts as not zoomed in.
  assert.equal(doubleTapZoomTarget(0.16, 0.16), 1);
});

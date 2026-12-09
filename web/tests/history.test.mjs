/**
 * Tests for history.js: undo and redo.
 * Run with:  cd web && npm test
 */
import test from "node:test";
import assert from "node:assert/strict";

import { History } from "../history.js";

test("a new history has nothing to undo or redo", () => {
  const history = new History("A");
  assert.equal(history.current, "A");
  assert.equal(history.canUndo, false);
  assert.equal(history.canRedo, false);
  assert.equal(history.undo(), null);
  assert.equal(history.redo(), null);
});

test("undo and redo step through edits in order", () => {
  const history = new History("A");
  history.commit("B");
  history.commit("C");
  assert.equal(history.undo(), "B");
  assert.equal(history.undo(), "A");
  assert.equal(history.canUndo, false);
  assert.equal(history.redo(), "B");
  assert.equal(history.redo(), "C");
  assert.equal(history.canRedo, false);
});

test("committing the current state again adds no undo step", () => {
  const history = new History("A");
  assert.equal(history.commit("A"), false);
  assert.equal(history.commit("B"), true);
  assert.equal(history.commit("B"), false);
  assert.equal(history.undo(), "A");
  assert.equal(history.canUndo, false);
});

test("a new edit after undo discards the redo steps", () => {
  const history = new History("A");
  history.commit("B");
  history.undo();
  history.commit("C");
  assert.equal(history.canRedo, false);
  assert.equal(history.undo(), "A");
});

test("the oldest steps are dropped beyond the limit", () => {
  const history = new History("0", 3);
  for (const snapshot of ["1", "2", "3", "4"]) history.commit(snapshot);
  const undone = [];
  while (history.canUndo) undone.push(history.undo());
  assert.deepEqual(undone, ["3", "2", "1"], "three undo steps kept; '0' was dropped");
});

test("reset forgets everything", () => {
  const history = new History("A");
  history.commit("B");
  history.reset("Z");
  assert.equal(history.current, "Z");
  assert.equal(history.canUndo, false);
  assert.equal(history.canRedo, false);
});

test("snapshots and limits are validated", () => {
  assert.throws(() => new History({}), /strings/);
  assert.throws(() => new History("A", 0), /at least 1/);
  assert.throws(() => new History("A").commit(42), /strings/);
});

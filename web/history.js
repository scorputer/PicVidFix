/**
 * PicVidFix Web: undo and redo.
 *
 * HOW IT WORKS
 * ------------
 * The editor's settings are saved as a "snapshot" (a JSON string) each time
 * an edit FINISHES: when a slider is released, a handle drag ends, a switch
 * is flipped, and so on. Undo steps back to the previous snapshot; redo
 * steps forward again.
 *
 * Two details make it pleasant to use:
 *  - Saving only when an edit finishes means a whole slider drag is ONE
 *    undo step, not hundreds of tiny ones.
 *  - commit() ignores a snapshot identical to the current one, so the app
 *    can call it freely without creating empty undo steps.
 *
 *   past:    [A, B, C]  <- C is the current state
 *   future:  []
 *   undo()   past [A, B]  future [C]   -> returns B
 *   redo()   past [A, B, C] future []  -> returns C
 *   commit(D) after an undo throws away the future (as in every editor).
 *
 * The class knows nothing about photos; it only stores strings, which makes
 * it simple to unit test (tests/history.test.mjs).
 */
export class History {
  /**
   * @param {string} initial  Snapshot of the starting state.
   * @param {number} [limit]  Most undo steps kept; the oldest are dropped.
   */
  constructor(initial, limit = 100) {
    if (typeof initial !== "string") throw new Error("Snapshots must be strings.");
    if (!Number.isInteger(limit) || limit < 1) throw new Error("History limit must be at least 1.");
    this.limit = limit;
    this.past = [initial];
    this.future = [];
  }

  /** The current snapshot. */
  get current() {
    return this.past[this.past.length - 1];
  }

  get canUndo() {
    return this.past.length > 1;
  }

  get canRedo() {
    return this.future.length > 0;
  }

  /**
   * Record a finished edit.
   * @param {string} snapshot
   * @returns {boolean} true if a new undo step was added.
   */
  commit(snapshot) {
    if (typeof snapshot !== "string") throw new Error("Snapshots must be strings.");
    if (snapshot === this.current) return false;
    this.past.push(snapshot);
    this.future = [];
    // Keep `limit` undo steps plus the current state.
    if (this.past.length > this.limit + 1) this.past.shift();
    return true;
  }

  /**
   * Step back one edit.
   * @returns {string|null} The snapshot to restore, or null if none.
   */
  undo() {
    if (!this.canUndo) return null;
    this.future.push(this.past.pop());
    return this.current;
  }

  /**
   * Step forward one edit (after an undo).
   * @returns {string|null} The snapshot to restore, or null if none.
   */
  redo() {
    if (!this.canRedo) return null;
    this.past.push(this.future.pop());
    return this.current;
  }

  /**
   * Forget all history and start again from `snapshot`.
   * @param {string} snapshot
   */
  reset(snapshot) {
    this.past = [snapshot];
    this.future = [];
  }
}

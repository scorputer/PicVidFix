/**
 * PicVidFix Web: builds the adjustment panels (tabs, chips and sliders).
 *
 * HOW THE PANEL WORKS
 * -------------------
 * index.html contains one <section class="tool-section"> per tab, each with
 * an empty <div data-controls="..."> placeholder. This module fills those
 * placeholders with slider rows described in panel-config.js.
 *
 * The same HTML is styled two ways by styles.css:
 *   - Wide screens (desktop, tablet, landscape phone): every slider in the
 *     active tab is listed, like a classic editing sidebar.
 *   - Narrow screens (portrait phone): a row of "chips" picks ONE slider,
 *     which is shown large and easy to drag with a thumb. Only the row with
 *     the "is-selected" class is visible.
 *
 * This module does not know about images or workers. app.js gives it a few
 * callbacks ("adapter") for reading and writing values, which keeps the
 * code that draws controls separate from the code that edits photos.
 */

import { PANELS, DEFAULT_PANEL_ID } from "./panel-config.js";
import {
  trackFill,
  isModified,
  formatControlValue,
  parseNumericInput,
  displayScale
} from "./control-values.js";

/**
 * Small inline SVG icons. Inline icons avoid downloading an icon font or
 * any third-party asset, which keeps the app fully offline-capable.
 * Each value is the inner markup of a 24×24 SVG drawn with strokes.
 */
export const ICONS = Object.freeze({
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  drop: '<path d="M12 3s6 6.5 6 11a6 6 0 0 1-12 0c0-4.5 6-11 6-11z"/>',
  scale: '<path d="M12 3v18M5 7h14M5 7l-3 7a3 3 0 0 0 6 0L5 7zM19 7l-3 7a3 3 0 0 0 6 0l-3-7z"/>',
  crop: '<path d="M6 2v14a2 2 0 0 0 2 2h14M2 6h14a2 2 0 0 1 2 2v14"/>',
  gradient: '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M3 15h18M3 9h18" stroke-dasharray="2 3"/>',
  target: '<circle cx="12" cy="12" r="8"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/>',
  reset: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>',
  mask: '<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="12" cy="12" r="5" stroke-dasharray="3 2"/>',
  undo: '<path d="M9 14L4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-3"/>',
  redo: '<path d="M15 14l5-5-5-5"/><path d="M20 9H9a5 5 0 0 0 0 10h3"/>'
});

/**
 * Wrap icon markup in a complete, decorative <svg> element string.
 * aria-hidden hides it from screen readers because nearby text already
 * describes the button.
 * @param {string} name A key of ICONS.
 * @returns {string} HTML markup.
 */
export function iconMarkup(name) {
  return '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" '
    + 'stroke="currentColor" stroke-width="2" stroke-linecap="round" '
    + 'stroke-linejoin="round">' + (ICONS[name] ?? "") + "</svg>";
}

/**
 * Create the tab bar, chips and slider rows, and wire up their events.
 *
 * @param {object} options
 * @param {HTMLElement} options.tabBar  Element that receives the tab buttons.
 * @param {(panelId: string) => void} [options.onPanelChange]
 *        Called after the user switches tabs.
 * @param {object} options.adapter      How to read and write values:
 * @param {(source: string, id: string) => number} options.adapter.get
 * @param {(source: string, id: string, value: number) => void} options.adapter.set
 * @param {(source: string, id: string) => number} options.adapter.defaultValue
 * @param {(source: string, id: string) => object} options.adapter.spec
 *        Returns the engine's {label, min, max, step} for a control.
 * @returns {{ syncAll: () => void, showPanel: (id: string) => void,
 *             activePanel: () => string }}
 */
export function createControlPanel({ tabBar, adapter, onPanelChange }) {
  /** Map of "source:id" -> the DOM parts of that slider row. */
  const rows = new Map();
  /** Map of panel id -> { tab, section, chips: Map<key, button> }. */
  const panels = new Map();
  let currentPanel = DEFAULT_PANEL_ID;

  for (const panel of PANELS) {
    const section = document.getElementById("panel-" + panel.id);
    if (!section) throw new Error("Missing <section id=\"panel-" + panel.id + "\">");

    // --- Tab button -------------------------------------------------------
    const tab = document.createElement("button");
    tab.type = "button";
    tab.className = "tab";
    tab.id = "tab-" + panel.id;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", section.id);
    tab.innerHTML = iconMarkup(panel.icon) + '<span class="tab-label"></span>';
    tab.querySelector(".tab-label").textContent = panel.label;
    tab.addEventListener("click", () => showPanel(panel.id));
    tabBar.append(tab);
    section.setAttribute("role", "tabpanel");
    section.setAttribute("aria-labelledby", tab.id);

    // --- Chips (phone only) and slider rows ------------------------------
    const chips = new Map();
    const chipRow = section.querySelector("[data-chips]");
    const list = section.querySelector("[data-controls]");
    panel.controls.forEach((control, index) => {
      const key = control.source + ":" + control.id;
      const row = buildRow(control, adapter);
      row.element.classList.toggle("is-selected", index === 0);
      list?.append(row.element);
      rows.set(key, row);

      if (chipRow) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "chip";
        chip.textContent = control.short;
        chip.setAttribute("aria-pressed", String(index === 0));
        chip.addEventListener("click", () => selectRow(panel.id, key));
        chipRow.append(chip);
        chips.set(key, chip);
      }
    });
    if (chipRow && panel.controls.length < 2) chipRow.hidden = true;
    panels.set(panel.id, { tab, section, chips });
  }

  // Arrow keys move between tabs, as recommended for ARIA tab lists.
  tabBar.addEventListener("keydown", (event) => {
    const order = PANELS.map((panel) => panel.id);
    const index = order.indexOf(currentPanel);
    let next = null;
    if (event.key === "ArrowRight" || event.key === "ArrowDown") next = order[(index + 1) % order.length];
    if (event.key === "ArrowLeft" || event.key === "ArrowUp") next = order[(index - 1 + order.length) % order.length];
    if (event.key === "Home") next = order[0];
    if (event.key === "End") next = order[order.length - 1];
    if (!next) return;
    event.preventDefault();
    showPanel(next);
    panels.get(next).tab.focus();
  });

  /** On phones, show one slider at a time; chips choose which one. */
  function selectRow(panelId, key) {
    const { chips } = panels.get(panelId);
    for (const [chipKey, chip] of chips) {
      const selected = chipKey === key;
      chip.setAttribute("aria-pressed", String(selected));
      rows.get(chipKey).element.classList.toggle("is-selected", selected);
      if (selected) chip.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }

  /**
   * Switch the visible tab.
   * @param {string} panelId
   * @param {{silent?: boolean}} [options] silent skips onPanelChange, used
   *        for the very first render before app.js has finished starting.
   */
  function showPanel(panelId, { silent = false } = {}) {
    if (!panels.has(panelId)) return;
    currentPanel = panelId;
    for (const [id, { tab, section }] of panels) {
      const active = id === panelId;
      tab.setAttribute("aria-selected", String(active));
      // Only the active tab is reachable with Tab; arrows reach the others.
      tab.tabIndex = active ? 0 : -1;
      section.hidden = !active;
    }
    if (!silent) onPanelChange?.(panelId);
  }

  /** Refresh every slider from the current settings (after reset/preset). */
  function syncAll() {
    for (const row of rows.values()) row.sync();
    // A chip gets a dot when its control has been changed from default.
    for (const { chips } of panels.values()) {
      for (const [key, chip] of chips) {
        chip.classList.toggle("is-modified", rows.get(key).modified());
      }
    }
  }

  // Each row reports edits so chip dots stay current while dragging.
  for (const [key, row] of rows) {
    row.onEdited = () => {
      for (const { chips } of panels.values()) {
        chips.get(key)?.classList.toggle("is-modified", row.modified());
      }
    };
  }

  showPanel(currentPanel, { silent: true });
  syncAll();
  /**
   * Show or hide one slider (and its chip), for example "mask:feather",
   * which does not apply to linear masks. If the hidden row was the one
   * selected on phones, the first visible row is selected instead.
   */
  function setControlVisible(key, visible) {
    const row = rows.get(key);
    if (!row) return;
    row.element.hidden = !visible;
    for (const [panelId, { chips }] of panels) {
      const chip = chips.get(key);
      if (!chip) continue;
      chip.hidden = !visible;
      if (!visible && chip.getAttribute("aria-pressed") === "true") {
        const first = [...chips.entries()].find(([, button]) => !button.hidden);
        if (first) selectRow(panelId, first[0]);
      }
    }
  }

  return {
    syncAll,
    setControlVisible,
    showPanel: (panelId) => showPanel(panelId),
    activePanel: () => currentPanel
  };
}

/**
 * Build one slider row:
 *
 *   Label ........................ [ value ] unit  ↺
 *   ====================o===================
 *
 * The value box is a text field so exact numbers can be typed. It uses
 * inputmode="decimal" to bring up a number keyboard on phones while still
 * allowing a minus sign (type="number" fields are inconsistent on mobile).
 *
 * @returns {{element: HTMLElement, sync: () => void, modified: () => boolean,
 *            onEdited: (() => void)|null}}
 */
function buildRow(control, adapter) {
  const { source, id, format } = control;
  // Display multiplier: 100 shows a 0..1 value such as Feather as 0..100%.
  const scale = displayScale(format);
  const spec = adapter.spec(source, id);
  const inputId = "value-" + source + "-" + id;

  const element = document.createElement("div");
  element.className = "control-row";
  element.dataset.control = id;

  const header = document.createElement("div");
  header.className = "control-header";

  const label = document.createElement("label");
  label.className = "control-label";
  label.htmlFor = inputId;
  label.textContent = spec.label;

  const valueBox = document.createElement("span");
  valueBox.className = "control-value";
  const number = document.createElement("input");
  number.type = "text";
  number.id = inputId;
  number.inputMode = "decimal";
  number.autocomplete = "off";
  number.spellcheck = false;
  number.className = "value-input";
  number.setAttribute("aria-label", spec.label + " exact value");
  // A readable formatted display ("+0.35 EV") sits behind the input and is
  // shown whenever the input is not focused. Focusing shows the raw number.
  const display = document.createElement("span");
  display.className = "value-display";
  display.setAttribute("aria-hidden", "true");
  valueBox.append(number, display);

  const reset = document.createElement("button");
  reset.type = "button";
  reset.className = "icon-button reset-button";
  reset.innerHTML = iconMarkup("reset");
  reset.title = "Reset " + spec.label;
  reset.setAttribute("aria-label", "Reset " + spec.label);

  header.append(label, valueBox, reset);

  const range = document.createElement("input");
  range.type = "range";
  range.className = "slider";
  range.min = String(spec.min);
  range.max = String(spec.max);
  range.step = String(spec.step);
  range.setAttribute("aria-label", spec.label);

  element.append(header, range);

  const row = { element, sync, modified, onEdited: null };

  /** Show a value in the slider, text field and formatted display. */
  function render(value) {
    const defaultValue = adapter.defaultValue(source, id);
    range.value = String(value);
    const fill = trackFill(value, defaultValue, spec.min, spec.max);
    // CSS reads these custom properties to paint the colored track segment.
    range.style.setProperty("--fill-start", fill.start + "%");
    range.style.setProperty("--fill-end", fill.end + "%");
    const text = formatControlValue(value, format);
    display.textContent = text;
    range.setAttribute("aria-valuetext", text);
    if (document.activeElement !== number) {
      number.value = String(Number((value * scale).toFixed(Math.max(format.decimals, 3))));
    }
    number.classList.remove("invalid");
    const changed = isModified(value, defaultValue);
    element.classList.toggle("is-modified", changed);
    reset.disabled = !changed;
  }

  function sync() { render(adapter.get(source, id)); }
  function modified() {
    return isModified(adapter.get(source, id), adapter.defaultValue(source, id));
  }
  function commit(value) {
    adapter.set(source, id, value);
    render(value);
    row.onEdited?.();
  }

  range.addEventListener("input", () => commit(Number(range.value)));

  number.addEventListener("input", () => {
    // Half-typed values such as "-" are allowed while typing; they are
    // marked invalid and only applied once they form a valid number.
    const typed = parseNumericInput(number.value, spec.min * scale, spec.max * scale);
    const value = typed === null ? null : typed / scale;
    number.classList.toggle("invalid", value === null);
    if (value !== null) commit(value);
  });
  number.addEventListener("focus", () => number.select());
  number.addEventListener("blur", sync);
  number.addEventListener("keydown", (event) => {
    if (event.key === "Enter") number.blur();
    if (event.key === "Escape") { sync(); number.blur(); }
  });

  // Resets announce a "change" event, like a finished slider drag, so the
  // app records the edit for undo (it listens for "change" events).
  const resetToDefault = () => {
    commit(adapter.defaultValue(source, id));
    range.dispatchEvent(new Event("change", { bubbles: true }));
  };
  reset.addEventListener("click", resetToDefault);
  // Double-clicking a slider is a common editor shortcut for "reset".
  range.addEventListener("dblclick", resetToDefault);

  return row;
}

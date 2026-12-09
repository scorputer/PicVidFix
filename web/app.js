/**
 * PicVidFix Web: application controller.
 *
 * This file connects the page (index.html) to the image engines. It:
 *   1. keeps the editing state (settings, zoom, active tool, ...)
 *   2. builds the adjustment panel (via controls-ui.js)
 *   3. handles touch, mouse and pen gestures on the photo
 *   4. sends preview and export jobs to a background Web Worker
 *   5. loads photos and presets, and saves PNGs and presets
 *   6. manages masks (local adjustments) and undo/redo history
 *
 * Privacy: photos are read with createImageBitmap() and processed in this
 * browser. There are no uploads, analytics or third-party scripts.
 *
 * Reading tip for beginners: start at the bottom of the file ("Start-up"),
 * then follow the function names upward to see what each part does.
 */

import {
  CONTROLS,
  DEFAULTS,
  correctPixels,
  measureNeutralPatch,
  validatedSettings
} from "./color-engine.js";
import {
  SPATIAL_CONTROLS,
  SPATIAL_DEFAULTS,
  validatedSpatial
} from "./spatial-engine.js";
import { formatPixelPosition, pixelAtPointer } from "./pixel-coordinates.js";
import {
  anchoredScrollDelta,
  clampZoom,
  fitZoom,
  zoomDimensions
} from "./viewport-zoom.js";
import {
  exportRectangle,
  formatRectangle,
  formatRectangleCorners,
  rectangleFromCorners
} from "./region-box.js";
import {
  COMPARE_MODES,
  DRAG_ACTIONS,
  HANDLE_GRAB_DISTANCE,
  SPLIT_GRAB_DISTANCE,
  chooseDragAction,
  distance,
  doubleTapZoomTarget,
  isDoubleTap,
  isTap,
  midpoint,
  pinchZoom,
  splitKeyStep,
  splitPercentFromPointer
} from "./interaction.js";
import { fromColorInputValue, toColorInputValue } from "./control-values.js";
import { createControlPanel } from "./controls-ui.js";
import { APP_VERSION, versionLabel } from "./version.js";
import {
  MASK_CONTROLS,
  MASK_CONTROL_DEFAULTS,
  MAX_MASKS,
  SHAPE_LABELS,
  createMask,
  isMaskNeutral,
  maskFromLegacyGradient,
  maskHandles,
  maskWeightMap,
  moveMaskHandle,
  validatedMasks
} from "./mask-engine.js";
import { History } from "./history.js";
import {
  canvasPixelRatio,
  drawMaskGuide,
  drawMaskTint,
  drawPatchRect,
  drawRegionBox
} from "./overlays.js";

/* ====================================================================== */
/* Page elements                                                          */
/* ====================================================================== */

/** Shorthand for document.getElementById. */
const $ = (id) => document.getElementById(id);

const el = {
  app: $("app"),
  fileInput: $("fileInput"),
  presetInput: $("presetInput"),
  viewport: $("stageShell"),
  stage: $("stage"),
  emptyState: $("emptyState"),
  original: $("originalCanvas"),
  corrected: $("correctedCanvas"),
  selection: $("selectionCanvas"),
  maskOverlay: $("maskCanvas"),
  regionOverlay: $("regionCanvas"),
  splitLine: $("splitLine"),
  splitHandle: $("splitHandle"),
  viewerBar: $("viewerBar"),
  zoomReadout: $("zoomReadout"),
  pixelHud: $("pixelHud"),
  pixelCoordinates: $("pixelCoordinates"),
  modeBanner: $("modeBanner"),
  modeText: $("modeText"),
  tabBar: $("tabBar"),
  menuButton: $("menuButton"),
  menu: $("appMenu"),
  download: $("downloadButton"),
  sample: $("sampleButton"),
  calibrationColor: $("calibrationColor"),
  remapEnabled: $("remapEnabled"),
  remapColor: $("remapColor"),
  regionSelect: $("regionSelect"),
  regionClear: $("regionClear"),
  regionExport: $("regionExport"),
  regionReadout: $("regionReadout"),
  regionCorners: $("regionCorners"),
  filename: $("filename"),
  dimensions: $("dimensions"),
  status: $("status"),
  toast: $("toast"),
  undo: $("undoButton"),
  redo: $("redoButton"),
  masksPanel: $("panel-masks"),
  maskList: $("maskList"),
  maskEmpty: $("maskEmpty"),
  maskOptions: $("maskOptions"),
  maskEnabled: $("maskEnabled"),
  maskInvert: $("maskInvert"),
  maskOverlayToggle: $("maskOverlay"),
  regionToMask: $("regionToMask")
};

/** Every canvas that must match the preview image's pixel size. */
const PREVIEW_CANVASES = [
  el.original, el.corrected, el.selection, el.maskOverlay, el.regionOverlay
];

/** Largest preview size used at "Fit" zoom, for speed. Export is full size. */
const PREVIEW_MAX_WIDTH = 1150;
const PREVIEW_MAX_HEIGHT = 820;
/** Upper bound on preview pixels when zoomed in, to keep phones responsive. */
const PREVIEW_MAX_PIXELS = 4_000_000;
/** Safety limits that reduce out-of-memory crashes in the browser. */
const MAX_IMAGE_PIXELS = 24_000_000;
const MAX_FILE_BYTES = 75 * 1024 * 1024;
/** Zoom step used by the + and − buttons. */
const ZOOM_STEP = 1.35;

/* ====================================================================== */
/* State                                                                  */
/* ====================================================================== */

const state = {
  // Edit settings. These are what presets save and exports apply.
  settings: { ...DEFAULTS },       // color adjustments (color-engine.js)
  spatial: { ...SPATIAL_DEFAULTS },// geometry (spatial-engine.js)
  masks: [],                       // local adjustments (mask-engine.js)

  // The open photo.
  bitmap: null,                    // full-resolution ImageBitmap
  filename: null,
  width: 0,                        // full-resolution size in pixels
  height: 0,
  previewWidth: 0,                 // reduced preview size in pixels
  previewHeight: 0,
  sourcePreview: null,             // preview RGBA pixels before editing
  displayBefore: null,             // preview "before" after geometry

  // Background preview processing.
  previewWorker: null,
  previewInFlight: false,          // a job is running in the worker
  previewWanted: false,            // settings changed since the last job
  previewTimer: null,
  previewJobId: 0,
  previewResizeTimer: null,
  busyExporting: false,

  // Viewer.
  compareMode: COMPARE_MODES.SPLIT,
  split: 50,                       // divider position in percent
  zoomScale: null,                 // null = Fit, else CSS px per image px
  spaceHeld: false,                // Space + drag pans on desktop
  tool: null,                      // null, "patch" or "region"
  selectedMaskId: null,            // the mask the Masks tab edits
  showMaskOverlay: false,          // tint the selected mask's area
  maskCounter: 0,                  // for unique mask ids: m1, m2, ...
  regionBox: null                  // analysis box in full-res pixels
};

/* ====================================================================== */
/* Small helpers                                                          */
/* ====================================================================== */

let toastTimer;
/**
 * Show a short floating message that disappears by itself.
 * @param {string} message
 * @param {boolean} [error] Style the message as a problem.
 */
function toast(message, error = false) {
  el.toast.textContent = message;
  el.toast.classList.toggle("is-error", error);
  el.toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.toast.hidden = true; }, error ? 5000 : 3200);
}

/**
 * Update the status line (read aloud by screen readers). Errors also pop up
 * as a toast, because the status line is not visible on phones.
 */
function status(message, error = false) {
  el.status.textContent = message;
  el.status.classList.toggle("error", error);
  if (error) toast(message, true);
}

/** Save a Blob as a downloaded file, entirely on this device. */
function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  // Give the browser time to start the download before freeing memory.
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

/** Make a filename safe for every operating system. */
function safeBaseName(name, fallback) {
  return (name || fallback).replace(/\.[^.]+$/, "").replace(/[^a-zA-Z0-9._-]/g, "_");
}

/* ====================================================================== */
/* Adjustment panel                                                       */
/* ====================================================================== */

/**
 * Connects controls-ui.js to our settings. A control's "source" says which
 * settings it edits: "color", "spatial", or "mask" (the selected mask).
 */
const controlAdapter = {
  get(source, id) {
    if (source === "mask") return selectedMask()?.[id] ?? MASK_CONTROL_DEFAULTS[id];
    return settingsFor(source)[id];
  },
  set(source, id, value) {
    if (source === "mask") {
      const mask = selectedMask();
      if (!mask) return;
      mask[id] = value;
      renderMaskList();
      drawOverlays();
    } else {
      settingsFor(source)[id] = value;
    }
    schedulePreview();
  },
  defaultValue(source, id) {
    if (source === "mask") return MASK_CONTROL_DEFAULTS[id];
    return (source === "color" ? DEFAULTS : SPATIAL_DEFAULTS)[id];
  },
  spec(source, id) {
    const list = { color: CONTROLS, spatial: SPATIAL_CONTROLS, mask: MASK_CONTROLS }[source];
    return list.find((control) => control.id === id);
  }
};

function settingsFor(source) {
  return source === "color" ? state.settings : state.spatial;
}

const panel = createControlPanel({
  tabBar: el.tabBar,
  adapter: controlAdapter,
  onPanelChange() {
    // Leaving a tab cancels its on-photo tool, so nothing stays "armed".
    if (state.tool) setTool(null);
    updatePixelHud();
    drawOverlays();
  }
});

/** Sync the switches, color pickers and shape buttons with the settings. */
function syncOptionControls() {
  el.remapEnabled.checked = state.settings.remap_enabled;
  el.remapColor.value = toColorInputValue(state.settings.remap_hex, "#ff8800");
  $("flipHorizontal").checked = state.spatial.flip_horizontal;
  $("flipVertical").checked = state.spatial.flip_vertical;
  renderMaskList();
  drawOverlays();
}

/** Refresh every control after a reset or preset load. */
function syncAllControls() {
  panel.syncAll();
  syncOptionControls();
}

function resetKeys(target, defaults, keys) {
  for (const key of keys) target[key] = defaults[key];
  syncAllControls();
  schedulePreview();
  commitHistory();
}

function resetAll() {
  state.settings = { ...DEFAULTS };
  state.spatial = { ...SPATIAL_DEFAULTS };
  state.masks = [];
  state.selectedMaskId = null;
  el.calibrationColor.value = "#ffffff";
  syncAllControls();
  schedulePreview();
  commitHistory();
  toast("All adjustments reset. Undo brings them back.");
}

/* ====================================================================== */
/* Masks (local adjustments)                                              */
/* ====================================================================== */

/** The mask being edited in the Masks tab, or undefined. */
function selectedMask() {
  return state.masks.find((mask) => mask.id === state.selectedMaskId);
}

/** A display name such as "Ellipse 2" (numbered by position in the list). */
function maskName(mask) {
  return SHAPE_LABELS[mask.shape] + " " + (state.masks.indexOf(mask) + 1);
}

/** A fresh id that no current mask uses. */
function newMaskId() {
  let id;
  do { id = "m" + (++state.maskCounter); } while (state.masks.some((mask) => mask.id === id));
  return id;
}

/** Add a mask and select it. `template` lets callers pre-set its shape. */
function addMask(shape, template = {}) {
  if (state.masks.length >= MAX_MASKS) {
    toast("You can use up to " + MAX_MASKS + " masks.", true);
    return;
  }
  const mask = { ...createMask(shape, newMaskId()), ...template };
  state.masks.push(mask);
  state.selectedMaskId = mask.id;
  syncMaskControls();
  schedulePreview();
  commitHistory();
}

function deleteSelectedMask() {
  const index = state.masks.findIndex((mask) => mask.id === state.selectedMaskId);
  if (index < 0) return;
  state.masks.splice(index, 1);
  // Select a neighbor so it is easy to keep working.
  state.selectedMaskId = state.masks[Math.min(index, state.masks.length - 1)]?.id ?? null;
  syncMaskControls();
  schedulePreview();
  commitHistory();
  toast("Mask deleted. Undo brings it back.");
}

function duplicateSelectedMask() {
  const mask = selectedMask();
  if (!mask) return;
  // Offset the copy slightly so it is visibly separate.
  const shift = (value) => Math.min(1, value + 0.05);
  addMask(mask.shape, {
    ...mask, id: undefined, x: shift(mask.x), y: shift(mask.y),
    x1: shift(mask.x1), y1: shift(mask.y1), x2: shift(mask.x2), y2: shift(mask.y2)
  });
}

/** Refresh the mask list chips and the selected mask's options. */
function renderMaskList() {
  el.maskList.replaceChildren(...state.masks.map((mask) => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip";
    chip.textContent = maskName(mask);
    chip.setAttribute("aria-pressed", String(mask.id === state.selectedMaskId));
    chip.classList.toggle("is-off", !mask.enabled);
    chip.classList.toggle("is-modified", !isMaskNeutral({ ...mask, enabled: true }));
    chip.title = mask.enabled ? "Edit " + maskName(mask) : maskName(mask) + " (switched off)";
    chip.addEventListener("click", () => {
      state.selectedMaskId = mask.id;
      syncMaskControls();
    });
    return chip;
  }));

  const mask = selectedMask();
  el.masksPanel.dataset.empty = String(!mask);
  el.maskEmpty.hidden = Boolean(mask);
  el.maskOptions.hidden = !mask;
  if (mask) {
    el.maskEnabled.checked = mask.enabled;
    el.maskInvert.checked = mask.invert;
  }
  el.maskOverlayToggle.checked = state.showMaskOverlay;
  // Linear masks fade between their two handles, so Feather does not apply.
  panel.setControlVisible("mask:feather", mask?.shape !== "linear");
}

/** Refresh everything that shows the selected mask. */
function syncMaskControls() {
  renderMaskList();
  panel.syncAll();
  drawOverlays();
}

/* ====================================================================== */
/* Undo / redo                                                            */
/* ====================================================================== */

/** Everything undo can restore, as a string (see history.js). */
function editSnapshot() {
  return JSON.stringify({ settings: state.settings, spatial: state.spatial, masks: state.masks });
}

const editHistory = new History(editSnapshot());

/** Record a finished edit. Safe to call often: unchanged states are ignored. */
function commitHistory() {
  editHistory.commit(editSnapshot());
  updateHistoryButtons();
}

function updateHistoryButtons() {
  el.undo.disabled = !editHistory.canUndo;
  el.redo.disabled = !editHistory.canRedo;
}

/** Put the editor back into a saved snapshot. */
function restoreSnapshot(snapshot) {
  const saved = JSON.parse(snapshot);
  state.settings = saved.settings;
  state.spatial = saved.spatial;
  state.masks = saved.masks;
  if (!selectedMask()) state.selectedMaskId = state.masks.at(-1)?.id ?? null;
  syncAllControls();
  schedulePreview();
  updateHistoryButtons();
}

function undo() {
  const snapshot = editHistory.undo();
  if (snapshot) restoreSnapshot(snapshot);
}

function redo() {
  const snapshot = editHistory.redo();
  if (snapshot) restoreSnapshot(snapshot);
}

/* ====================================================================== */
/* Before / after comparison                                              */
/* ====================================================================== */

/**
 * Show the comparison. The corrected canvas sits on top of the original,
 * and a CSS clip-path hides its left part to reveal the original beneath.
 */
function applyCompare() {
  const mode = state.compareMode;
  el.stage.dataset.compare = mode;
  const hidden = mode === COMPARE_MODES.SPLIT ? state.split
    : mode === COMPARE_MODES.BEFORE ? 100 : 0;
  el.corrected.style.clipPath = "inset(0 0 0 " + hidden + "%)";
  el.splitLine.style.left = state.split + "%";
  el.splitHandle.style.left = state.split + "%";

  const rounded = Math.round(state.split);
  el.splitHandle.setAttribute("aria-valuenow", String(rounded));
  el.splitHandle.setAttribute("aria-valuetext", rounded + "% showing the original");
  for (const button of document.querySelectorAll("[data-compare]")) {
    button.setAttribute("aria-checked", String(button.dataset.compare === mode));
  }
}

function setSplit(percent) {
  if (percent === null) return;
  state.split = percent;
  applyCompare();
}

/* ====================================================================== */
/* Zoom                                                                   */
/* ====================================================================== */

/** The zoom that fits the whole photo in the viewer, leaving a margin. */
function fitScale() {
  const margin = 16;
  return fitZoom(state.width, state.height,
    Math.max(1, el.viewport.clientWidth - margin),
    Math.max(1, el.viewport.clientHeight - margin));
}

/** The zoom in use right now: a manual zoom, or Fit when none is set. */
function currentZoomScale() {
  if (!state.bitmap) return null;
  return state.zoomScale ?? fitScale();
}

function viewportCenter() {
  const rect = el.viewport.getBoundingClientRect();
  return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
}

/**
 * Resize the stage for the current zoom, keeping the image point under
 * `anchor` (a screen position) in place so zooming feels natural.
 */
function updateZoomDisplay(anchor = null) {
  if (!state.bitmap) return;
  const scale = currentZoomScale();
  const size = zoomDimensions(state.width, state.height, scale);
  if (!scale || !size) return;

  const before = el.stage.getBoundingClientRect();
  el.stage.style.width = size.width + "px";
  el.stage.style.height = size.height + "px";
  const after = el.stage.getBoundingClientRect();
  const point = anchor ?? viewportCenter();
  const shift = anchoredScrollDelta(before, after, point.x, point.y);
  if (shift) {
    el.viewport.scrollLeft += shift.x;
    el.viewport.scrollTop += shift.y;
  }

  const percent = Math.round(scale * 100);
  el.zoomReadout.textContent = state.zoomScale === null ? "Fit" : percent + "%";
  el.zoomReadout.title = (state.zoomScale === null ? "Fit (" + percent + "%)" : percent + "%")
    + ". Click to switch between fit and 100%.";
  drawOverlays();
}

/** Set a manual zoom level (clamped to the allowed range). */
function setZoom(scale, anchor = null) {
  if (!state.bitmap) return;
  const valid = clampZoom(scale);
  if (valid === null) return;
  state.zoomScale = valid;
  updateZoomDisplay(anchor);
  queueZoomPreview();
}

function zoomToFit() {
  state.zoomScale = null;
  updateZoomDisplay();
  queueZoomPreview();
}

/** True when the zoomed photo is larger than the viewer and can be panned. */
function canPan() {
  const v = el.viewport;
  return v.scrollWidth > v.clientWidth + 1 || v.scrollHeight > v.clientHeight + 1;
}

/**
 * When zoomed in, render a sharper preview (after a short pause, so we do
 * not re-render on every step of a pinch). Export always uses full size.
 */
function queueZoomPreview() {
  if (!state.bitmap) return;
  clearTimeout(state.previewResizeTimer);
  state.previewResizeTimer = setTimeout(refreshZoomPreview, 240);
}

function refreshZoomPreview() {
  if (!state.bitmap || gesture.action) return;
  const base = Math.min(1, PREVIEW_MAX_WIDTH / state.width, PREVIEW_MAX_HEIGHT / state.height);
  const cap = Math.min(1, Math.sqrt(PREVIEW_MAX_PIXELS / (state.width * state.height)));
  const scale = Math.max(base, Math.min(cap, currentZoomScale() ?? base));
  const width = Math.max(1, Math.round(state.width * scale));
  const height = Math.max(1, Math.round(state.height * scale));
  // Skip tiny changes: re-rendering costs more than it gains.
  const change = Math.abs(width - state.previewWidth) / Math.max(1, state.previewWidth);
  if (change < 0.08) return;
  renderSourcePreview(width, height);
  schedulePreview();
}

/**
 * Draw the original photo into the preview canvases at the given size and
 * remember its pixels as the source for preview processing.
 */
function renderSourcePreview(width, height) {
  state.previewWidth = width;
  state.previewHeight = height;
  for (const canvas of PREVIEW_CANVASES) {
    canvas.width = width;
    canvas.height = height;
  }
  const context = el.original.getContext("2d", { willReadFrequently: true });
  context.clearRect(0, 0, width, height);
  context.drawImage(state.bitmap, 0, 0, width, height);
  state.sourcePreview = context.getImageData(0, 0, width, height).data;
  state.displayBefore = state.sourcePreview;
  // Show the unedited photo on top until the first processed preview arrives.
  el.corrected.getContext("2d").drawImage(el.original, 0, 0);
  drawOverlays();
}

/* ====================================================================== */
/* Pixel position read-out                                                */
/* ====================================================================== */

let pointerIsMouse = false;

/**
 * Show the full-resolution pixel under the pointer. Coordinates refer to
 * the exported image canvas (after geometry), not to preview pixels.
 */
function showPixelCoordinates(event) {
  if (!state.bitmap) return;
  const point = pixelAtPointer(event.clientX, event.clientY,
    el.stage.getBoundingClientRect(), state.width, state.height);
  const text = formatPixelPosition(point);
  el.pixelCoordinates.textContent = text;
  el.pixelHud.textContent = text;
}

/** The floating read-out appears for mouse users and in the Inspect tab. */
function updatePixelHud() {
  el.pixelHud.hidden = !state.bitmap || Boolean(state.tool)
    || !(pointerIsMouse || panel.activePanel() === "inspect");
}

/* ====================================================================== */
/* On-photo overlays and tools                                            */
/* ====================================================================== */

/** Mask outlines and handles appear only in the Masks tab, to avoid clutter. */
function maskGuidesVisible() {
  return Boolean(state.sourcePreview && state.masks.length && !state.tool
    && panel.activePanel() === "masks");
}

/** Redraw every overlay canvas (cheap; called after most changes). */
function drawOverlays() {
  if (!state.sourcePreview) return;

  const overlay = el.maskOverlay;
  overlay.hidden = !maskGuidesVisible();
  if (!overlay.hidden) {
    const ctx = overlay.getContext("2d");
    const { width, height } = overlay;
    ctx.clearRect(0, 0, width, height);
    const selected = selectedMask();
    if (selected && state.showMaskOverlay) {
      drawMaskTint(ctx, maskWeightMap({ ...selected, enabled: true }, width, height), width, height);
    }
    const ratio = canvasPixelRatio(overlay);
    // Other masks first (faint), the selected one last (on top, with handles).
    for (const mask of state.masks) {
      if (mask !== selected) drawMaskGuide(ctx, { width, height, ratio, mask, selected: false });
    }
    if (selected) drawMaskGuide(ctx, { width, height, ratio, mask: selected, selected: true });
  }

  const region = el.regionOverlay;
  region.hidden = !state.regionBox && state.tool !== "region";
  if (!region.hidden) {
    const sx = region.width / state.width;
    const sy = region.height / state.height;
    const box = state.regionBox;
    drawRegionBox(region.getContext("2d"), {
      width: region.width,
      height: region.height,
      ratio: canvasPixelRatio(region),
      box: box && { x: box.x * sx, y: box.y * sy, width: box.width * sx, height: box.height * sy }
    });
  }
}

/** Which handle of the selected mask (if any) is under a screen position. */
function maskHandleAt(clientX, clientY) {
  const mask = selectedMask();
  if (!mask || !maskGuidesVisible()) return null;
  const rect = el.stage.getBoundingClientRect();
  let best = null;
  let bestDistance = HANDLE_GRAB_DISTANCE;
  for (const handle of maskHandles(mask)) {
    const d = Math.hypot(clientX - (rect.left + handle.x * rect.width),
      clientY - (rect.top + handle.y * rect.height));
    if (d <= bestDistance) {
      best = handle.id;
      bestDistance = d;
    }
  }
  return best;
}

/** Is a screen X position close enough to grab the divider? */
function isNearSplit(clientX) {
  const rect = el.stage.getBoundingClientRect();
  return Math.abs(clientX - (rect.left + rect.width * state.split / 100)) <= SPLIT_GRAB_DISTANCE;
}

/** Pointer position as a fraction (0..1) of the stage, clamped. */
function stageFraction(event) {
  const rect = el.stage.getBoundingClientRect();
  return {
    x: Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)),
    y: Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height))
  };
}

/** Full-resolution pixel under the pointer, clamped inside the photo. */
function clampedImagePixel(event) {
  const rect = el.stage.getBoundingClientRect();
  if (!rect.width || !rect.height) return null;
  const x = Math.min(rect.right - 0.001, Math.max(rect.left, event.clientX));
  const y = Math.min(rect.bottom - 0.001, Math.max(rect.top, event.clientY));
  return pixelAtPointer(x, y, rect, state.width, state.height);
}

/**
 * Arm or disarm a tool that needs a drag on the photo:
 *   "patch"  pick a neutral area for white balance
 *   "region" draw an analysis bounding box
 */
function setTool(tool) {
  if (tool && !state.bitmap) return;
  state.tool = tool;
  el.sample.setAttribute("aria-pressed", String(tool === "patch"));
  el.regionSelect.setAttribute("aria-pressed", String(tool === "region"));
  el.selection.hidden = tool !== "patch";
  drawPatchRect(el.selection.getContext("2d"), {
    width: el.selection.width, height: el.selection.height, ratio: 1, rect: null
  });

  el.modeBanner.hidden = !tool;
  if (tool === "patch") el.modeText.textContent = "Drag over something white or gray";
  if (tool === "region") el.modeText.textContent = "Drag from corner to corner";
  el.viewport.style.cursor = tool ? "crosshair" : "";
  updatePixelHud();
  drawOverlays();
}

/** Update the Inspect tab's box buttons and read-outs. */
function updateRegionUI() {
  el.regionClear.disabled = !state.regionBox;
  el.regionExport.disabled = !state.regionBox;
  el.regionToMask.disabled = !state.regionBox;
  el.regionReadout.textContent = state.regionBox ? formatRectangle(state.regionBox) : "None";
  el.regionCorners.textContent = state.regionBox ? formatRectangleCorners(state.regionBox) : "—";
  drawOverlays();
}

/** Apply white-balance gains measured from a dragged preview rectangle. */
function applyNeutralPatch(rect) {
  try {
    const target = fromColorInputValue(el.calibrationColor.value) ?? "FFFFFF";
    const gains = measureNeutralPatch(state.displayBefore ?? state.sourcePreview,
      state.previewWidth, state.previewHeight, rect, target);
    let limited = false;
    for (const [id, gain] of Object.entries(gains)) {
      const safe = Math.min(gain, 8); // the gain sliders stop at 8×
      if (safe !== gain) limited = true;
      state.settings[id] = safe;
    }
    panel.syncAll();
    schedulePreview();
    commitHistory();
    toast(limited ? "White balance set. One channel was limited to 8× gain."
      : "White balance set from the selected area.");
  } catch (error) {
    status("White balance: " + error.message, true);
  }
}

/* ====================================================================== */
/* Gestures on the photo                                                  */
/* ====================================================================== */

/**
 * The gesture currently in progress. One handler on the viewport receives
 * every pointer (mouse, finger or pen) and decides what to do with
 * chooseDragAction() from interaction.js.
 */
const gesture = {
  pointers: new Map(), // pointerId -> {x, y} for every pointer that is down
  action: null,        // one of DRAG_ACTIONS while dragging, else null
  data: null,          // details the current action needs
  down: null,          // where/when a single-pointer press began (tap test)
  lastTap: null        // previous tap, for double-tap detection
};

function pointerPoint(event) {
  return { x: event.clientX, y: event.clientY, time: event.timeStamp };
}

function onPointerDown(event) {
  if (!state.bitmap) return;
  if (event.pointerType === "mouse" && event.button !== 0 && event.button !== 1) return;
  // Leave presses on the viewer's own scrollbars to the browser.
  const box = el.viewport.getBoundingClientRect();
  if (event.clientX - box.left >= el.viewport.clientWidth
      || event.clientY - box.top >= el.viewport.clientHeight) return;
  event.preventDefault();
  el.viewport.setPointerCapture(event.pointerId);
  gesture.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
  showPixelCoordinates(event);

  // A second finger turns any one-finger drag into a pinch.
  if (gesture.pointers.size > 1) {
    cancelAction();
    gesture.down = null;
  } else {
    gesture.down = pointerPoint(event);
  }

  const handle = maskHandleAt(event.clientX, event.clientY);
  const action = chooseDragAction({
    pointerCount: gesture.pointers.size,
    forcePan: state.spaceHeld || event.button === 1,
    tool: state.tool,
    onMaskHandle: handle !== null,
    compareMode: state.compareMode,
    nearSplit: isNearSplit(event.clientX),
    canPan: canPan()
  });
  startAction(action, event, handle);
}

function startAction(action, event, handle) {
  gesture.action = action === DRAG_ACTIONS.NONE ? null : action;
  gesture.data = null;
  switch (action) {
    case DRAG_ACTIONS.PINCH: {
      const [a, b] = [...gesture.pointers.values()];
      gesture.data = {
        startScale: currentZoomScale(),
        startDistance: distance(a, b),
        lastMid: midpoint(a, b)
      };
      break;
    }
    case DRAG_ACTIONS.PAN:
      gesture.data = {
        x: event.clientX, y: event.clientY,
        left: el.viewport.scrollLeft, top: el.viewport.scrollTop
      };
      el.viewport.classList.add("is-panning");
      break;
    case DRAG_ACTIONS.SPLIT:
      // Only jump the divider on press if the press was on it; otherwise
      // wait for movement, so a quick tap (or double-tap) does not move it.
      if (isNearSplit(event.clientX)) {
        setSplit(splitPercentFromPointer(event.clientX, el.stage.getBoundingClientRect()));
      }
      break;
    case DRAG_ACTIONS.MASK:
      gesture.data = { handle };
      break;
    case DRAG_ACTIONS.REGION: {
      const start = clampedImagePixel(event);
      gesture.data = { start, oldBox: state.regionBox };
      state.regionBox = rectangleFromCorners(start, start, state.width, state.height);
      updateRegionUI();
      break;
    }
    case DRAG_ACTIONS.PATCH: {
      const f = stageFraction(event);
      gesture.data = { start: [f.x * state.previewWidth, f.y * state.previewHeight] };
      break;
    }
    default:
      break;
  }
}

function onPointerMove(event) {
  if (!state.bitmap) return;
  pointerIsMouse = event.pointerType === "mouse";
  showPixelCoordinates(event);
  updatePixelHud();

  if (!gesture.pointers.has(event.pointerId)) {
    updateHoverCursor(event);
    return;
  }
  gesture.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });

  switch (gesture.action) {
    case DRAG_ACTIONS.PINCH: {
      const [a, b] = [...gesture.pointers.values()];
      const mid = midpoint(a, b);
      const scale = pinchZoom(gesture.data.startScale, gesture.data.startDistance, distance(a, b));
      if (scale !== null) setZoom(scale, mid);
      // Moving both fingers together also pans.
      el.viewport.scrollLeft -= mid.x - gesture.data.lastMid.x;
      el.viewport.scrollTop -= mid.y - gesture.data.lastMid.y;
      gesture.data.lastMid = mid;
      break;
    }
    case DRAG_ACTIONS.PAN:
      el.viewport.scrollLeft = gesture.data.left + gesture.data.x - event.clientX;
      el.viewport.scrollTop = gesture.data.top + gesture.data.y - event.clientY;
      break;
    case DRAG_ACTIONS.SPLIT:
      setSplit(splitPercentFromPointer(event.clientX, el.stage.getBoundingClientRect()));
      break;
    case DRAG_ACTIONS.MASK: {
      const mask = selectedMask();
      if (!mask) break;
      const f = stageFraction(event);
      Object.assign(mask, moveMaskHandle(mask, gesture.data.handle, f.x, f.y));
      drawOverlays();
      schedulePreview();
      break;
    }
    case DRAG_ACTIONS.REGION:
      state.regionBox = rectangleFromCorners(gesture.data.start, clampedImagePixel(event),
        state.width, state.height);
      updateRegionUI();
      break;
    case DRAG_ACTIONS.PATCH: {
      const f = stageFraction(event);
      gesture.data.end = [f.x * state.previewWidth, f.y * state.previewHeight];
      drawPatchRect(el.selection.getContext("2d"), {
        width: el.selection.width,
        height: el.selection.height,
        ratio: canvasPixelRatio(el.selection),
        rect: [...gesture.data.start, ...gesture.data.end]
      });
      break;
    }
    default:
      break;
  }
}

function onPointerUp(event) {
  if (!gesture.pointers.has(event.pointerId)) return;
  gesture.pointers.delete(event.pointerId);
  const action = gesture.action;

  if (action === DRAG_ACTIONS.PINCH) {
    // Lifting one finger ends the pinch; the other finger does nothing
    // until it is lifted too, which avoids a sudden jump.
    if (gesture.pointers.size < 2) endAction();
    return;
  }
  if (gesture.pointers.size > 0) return;

  if (action === DRAG_ACTIONS.REGION) {
    const box = state.regionBox;
    setTool(null);
    updateRegionUI();
    status("Box selected: " + formatRectangle(box) + ".");
  } else if (action === DRAG_ACTIONS.PATCH) {
    const { start, end } = gesture.data;
    setTool(null);
    if (end) applyNeutralPatch([...start, ...end]);
  } else if (action === DRAG_ACTIONS.MASK) {
    commitHistory();
  }

  // Tap and double-tap (zoom) only apply when no tool is in use.
  const up = pointerPoint(event);
  const wasTool = action === DRAG_ACTIONS.REGION || action === DRAG_ACTIONS.PATCH
    || action === DRAG_ACTIONS.MASK;
  if (!wasTool && gesture.down && isTap(gesture.down, up)) {
    if (isDoubleTap(gesture.lastTap, up)) {
      gesture.lastTap = null;
      const target = doubleTapZoomTarget(state.zoomScale, fitScale());
      if (target === null) zoomToFit();
      else setZoom(target, up);
    } else {
      gesture.lastTap = up;
    }
  }
  endAction();
}

/** Abandon the current drag (for example when a second finger lands). */
function cancelAction() {
  if (gesture.action === DRAG_ACTIONS.REGION) {
    state.regionBox = gesture.data.oldBox;
    updateRegionUI();
  }
  if (gesture.action === DRAG_ACTIONS.PATCH) {
    drawPatchRect(el.selection.getContext("2d"), {
      width: el.selection.width, height: el.selection.height, ratio: 1, rect: null
    });
  }
  endAction();
}

function endAction() {
  const wasZooming = gesture.action === DRAG_ACTIONS.PINCH || gesture.action === DRAG_ACTIONS.PAN;
  gesture.action = null;
  gesture.data = null;
  gesture.down = null;
  if (!state.spaceHeld) el.viewport.classList.remove("is-panning");
  if (wasZooming) queueZoomPreview();
}

/** Show a cursor that hints what a mouse drag would do here. */
function updateHoverCursor(event) {
  if (state.tool) return;
  let cursor = "";
  if (maskHandleAt(event.clientX, event.clientY)) cursor = "grab";
  else if (state.compareMode === COMPARE_MODES.SPLIT && isNearSplit(event.clientX)) cursor = "ew-resize";
  else if (canPan()) cursor = "grab";
  el.viewport.style.cursor = cursor;
}

function installGestures() {
  const v = el.viewport;
  v.addEventListener("pointerdown", onPointerDown);
  v.addEventListener("pointermove", onPointerMove);
  v.addEventListener("pointerup", onPointerUp);
  v.addEventListener("pointercancel", (event) => {
    gesture.pointers.delete(event.pointerId);
    cancelAction();
  });
  v.addEventListener("pointerleave", (event) => {
    if (event.pointerType === "mouse" && !gesture.action) {
      pointerIsMouse = false;
      el.pixelCoordinates.textContent = formatPixelPosition(null);
      updatePixelHud();
    }
  });

  // Ctrl/Cmd + wheel (and trackpad pinch, which browsers report the same
  // way) zooms around the pointer. A plain wheel scrolls as usual.
  v.addEventListener("wheel", (event) => {
    if (!state.bitmap || (!event.ctrlKey && !event.metaKey)) return;
    event.preventDefault();
    const factor = Math.exp(-event.deltaY * 0.0025);
    setZoom((currentZoomScale() ?? 1) * factor, { x: event.clientX, y: event.clientY });
  }, { passive: false });

  // The divider handle works with arrow keys, Home and End.
  el.splitHandle.addEventListener("keydown", (event) => {
    const next = splitKeyStep(state.split, event.key, event.shiftKey);
    if (next === null) return;
    event.preventDefault();
    setSplit(next);
  });

  // Hold Space and drag to pan with a mouse (a common editor shortcut).
  const typing = (target) => target instanceof HTMLElement
    && (target.matches("input, textarea, select, button, [role=slider]") || target.isContentEditable);
  window.addEventListener("keydown", (event) => {
    if (event.code === "Space" && !typing(event.target) && state.bitmap) {
      state.spaceHeld = true;
      el.viewport.classList.add("is-panning");
      event.preventDefault();
    }
  });
  const releaseSpace = () => {
    state.spaceHeld = false;
    if (gesture.action !== DRAG_ACTIONS.PAN) el.viewport.classList.remove("is-panning");
  };
  window.addEventListener("keyup", (event) => { if (event.code === "Space") releaseSpace(); });
  window.addEventListener("blur", releaseSpace);

  // Keep the photo fitted and overlays crisp when the viewer changes size
  // (window resize, phone rotation, or the panel changing height).
  new ResizeObserver(() => {
    if (!state.bitmap) return;
    updateZoomDisplay();
    queueZoomPreview();
  }).observe(v);
}

/* ====================================================================== */
/* Preview processing (Web Worker)                                        */
/* ====================================================================== */

/**
 * Processing runs in a Web Worker: a background thread, so the page stays
 * smooth while sliders move. Only the newest result is drawn.
 */
function ensurePreviewWorker() {
  if (state.previewWorker) return;
  state.previewWorker = new Worker(new URL("./worker.js", import.meta.url), { type: "module" });
  state.previewWorker.onmessage = ({ data }) => {
    state.previewInFlight = false;
    if (data.error) {
      status("Preview error: " + data.error, true);
    } else if (!state.previewWanted && data.id === state.previewJobId
        && data.width === state.previewWidth && data.height === state.previewHeight) {
      el.corrected.getContext("2d").putImageData(
        new ImageData(new Uint8ClampedArray(data.buffer), data.width, data.height), 0, 0);
      if (data.beforeBuffer) {
        // The "before" view is geometry-corrected too, so both sides align.
        state.displayBefore = new Uint8ClampedArray(data.beforeBuffer);
        el.original.getContext("2d").putImageData(
          new ImageData(state.displayBefore, data.width, data.height), 0, 0);
      }
      status("Preview updated.");
    }
    // Settings changed while the worker was busy: render again.
    if (state.previewWanted) dispatchPreview();
  };
  state.previewWorker.onerror = () => {
    state.previewInFlight = false;
    status("The preview stopped working. Reload the page to try again.", true);
  };
}

/** Ask for a new preview soon. Rapid slider moves are merged into one job. */
function schedulePreview() {
  if (!state.sourcePreview) return;
  state.previewWanted = true;
  clearTimeout(state.previewTimer);
  state.previewTimer = setTimeout(dispatchPreview, 60);
}

function dispatchPreview() {
  if (!state.sourcePreview || !state.previewWanted || state.previewInFlight) return;
  let settings;
  let spatial;
  let masks;
  try {
    settings = validatedSettings(state.settings);
    spatial = validatedSpatial(state.spatial);
    masks = validatedMasks(state.masks);
  } catch (error) {
    status(error.message, true);
    return;
  }
  ensurePreviewWorker();
  state.previewWanted = false;
  state.previewInFlight = true;
  const id = ++state.previewJobId;
  // Copy the pixels: transferring a buffer to a worker empties it here.
  const copy = new Uint8ClampedArray(state.sourcePreview);
  state.previewWorker.postMessage({
    id, width: state.previewWidth, height: state.previewHeight,
    buffer: copy.buffer, settings, spatial, masks, mode: "preview"
  }, [copy.buffer]);
}

/* ====================================================================== */
/* Opening photos                                                         */
/* ====================================================================== */

/** Show a decoded photo in the editor. */
function loadBitmap(bitmap, filename) {
  if (bitmap.width * bitmap.height > MAX_IMAGE_PIXELS) {
    bitmap.close?.();
    throw new Error("This photo is larger than 24 megapixels. Try the desktop edition.");
  }
  state.bitmap?.close?.();
  Object.assign(state, {
    bitmap,
    filename,
    width: bitmap.width,
    height: bitmap.height,
    zoomScale: null,
    regionBox: null,
    split: 50
  });
  setTool(null);

  const scale = Math.min(1, PREVIEW_MAX_WIDTH / state.width, PREVIEW_MAX_HEIGHT / state.height);
  renderSourcePreview(Math.max(1, Math.round(state.width * scale)),
    Math.max(1, Math.round(state.height * scale)));

  el.app.dataset.hasImage = "true";
  el.emptyState.hidden = true;
  el.stage.hidden = false;
  el.viewerBar.hidden = false;
  el.download.disabled = false;
  el.sample.disabled = false;
  el.filename.textContent = filename;
  el.dimensions.textContent = state.width.toLocaleString() + " × "
    + state.height.toLocaleString() + " px";

  applyCompare();
  updateRegionUI();
  updatePixelHud();
  // Wait one frame so the panel has appeared and the viewer has its final
  // size before calculating the fit zoom.
  requestAnimationFrame(() => {
    updateZoomDisplay();
    el.viewport.scrollLeft = 0;
    el.viewport.scrollTop = 0;
  });
  schedulePreview();
}

async function loadFile(file) {
  if (!file) return;
  if (file.type.startsWith("video/") || /\.(mp4|mov|avi|mkv|webm|m4v)$/i.test(file.name)) {
    status("Video is not supported in the browser yet. Please use the desktop edition.", true);
    return;
  }
  if (!file.type.startsWith("image/")) {
    status("Please choose a JPG, PNG, WebP, AVIF, GIF or BMP image.", true);
    return;
  }
  if (file.size > MAX_FILE_BYTES) {
    status("This file is over 75 MB. Try the desktop edition for large originals.", true);
    return;
  }
  status("Opening " + file.name + "…");
  try {
    loadBitmap(await createImageBitmap(file), file.name);
    status("Opened " + file.name + ".");
  } catch (error) {
    status("Could not open the photo: " + error.message, true);
  }
}

/**
 * Draw a sample landscape with a back-lit portrait. It is generated in the
 * browser, so the demo needs no download.
 */
function makeDemoCanvas() {
  const canvas = document.createElement("canvas");
  canvas.width = 1080;
  canvas.height = 700;
  const ctx = canvas.getContext("2d");

  const sky = ctx.createLinearGradient(0, 0, 0, 700);
  sky.addColorStop(0, "#162d51");
  sky.addColorStop(0.47, "#59817d");
  sky.addColorStop(1, "#bbaa7a");
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, 1080, 700);

  const sunlight = ctx.createRadialGradient(790, 190, 22, 790, 190, 340);
  sunlight.addColorStop(0, "rgba(255,225,152,.85)");
  sunlight.addColorStop(1, "rgba(255,225,152,0)");
  ctx.fillStyle = sunlight;
  ctx.fillRect(400, 0, 680, 550);
  ctx.fillStyle = "#f5cb8d";
  ctx.beginPath(); ctx.arc(785, 180, 88, 0, 2 * Math.PI); ctx.fill();

  ctx.fillStyle = "#28404c";
  ctx.beginPath(); ctx.moveTo(0, 420); ctx.lineTo(195, 260); ctx.lineTo(420, 415);
  ctx.lineTo(685, 285); ctx.lineTo(880, 440); ctx.lineTo(1080, 365);
  ctx.lineTo(1080, 700); ctx.lineTo(0, 700); ctx.fill();

  ctx.fillStyle = "#162a37";
  ctx.beginPath(); ctx.moveTo(0, 570); ctx.lineTo(240, 455); ctx.lineTo(455, 580);
  ctx.lineTo(730, 470); ctx.lineTo(1080, 615); ctx.lineTo(1080, 700); ctx.lineTo(0, 700);
  ctx.fill();

  // A dark, back-lit figure gives exposure and shadow tools something to fix.
  ctx.save();
  ctx.translate(535, 435);
  ctx.fillStyle = "#182b35";
  ctx.beginPath(); ctx.ellipse(0, 250, 183, 190, 0, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = "#65534c";
  ctx.beginPath(); ctx.ellipse(0, 5, 87, 118, 0, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = "#283441";
  ctx.beginPath(); ctx.ellipse(0, -63, 90, 66, 0, Math.PI, 2 * Math.PI); ctx.fill();
  ctx.fillStyle = "#9e7a65";
  ctx.fillRect(-40, 110, 80, 50);
  ctx.fillStyle = "#c49b75";
  ctx.beginPath(); ctx.ellipse(-29, 8, 14, 10, 0, 0, 2 * Math.PI); ctx.fill();
  ctx.beginPath(); ctx.ellipse(29, 8, 14, 10, 0, 0, 2 * Math.PI); ctx.fill();
  ctx.restore();

  for (let i = 0; i < 38; i++) {
    const x = (i * 167 + 27) % 1080;
    const y = 535 + (i * 113) % 165;
    ctx.fillStyle = i % 3 === 0 ? "#526b64" : "#354e4c";
    ctx.fillRect(x, y, 2 + (i % 3), 10 + (i % 20));
  }
  return canvas;
}

async function loadDemo() {
  try {
    loadBitmap(await createImageBitmap(makeDemoCanvas()), "PicVidFix_sample.png");
    toast("Sample loaded. Try Exposure or Shadows, then drag the divider.");
  } catch (error) {
    status("Could not load the sample: " + error.message, true);
  }
}

/* ====================================================================== */
/* Presets                                                                */
/* ====================================================================== */

function savePreset() {
  try {
    const payload = {
      schema: "picvidfix-web-preset",
      version: 2, // version 2 added masks
      settings: validatedSettings(state.settings),
      spatial: validatedSpatial(state.spatial),
      masks: validatedMasks(state.masks)
    };
    downloadBlob(new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" }),
      "picvidfix-preset.json");
    toast("Preset saved.");
  } catch (error) {
    status("Could not save the preset: " + error.message, true);
  }
}

/**
 * Load a preset made by this web app or by the Python desktop app, whose
 * presets use slightly different names (converted below).
 */
async function loadPreset(file) {
  if (!file) return;
  try {
    if (file.size > 100_000) throw new Error("The preset file is unexpectedly large.");
    const raw = JSON.parse(await file.text());
    const incoming = raw.settings || raw;
    const converted = { ...incoming };

    // Desktop presets store gains as [blue, green, red] (OpenCV order).
    if (Array.isArray(incoming.offset) && incoming.offset.length === 3) {
      [converted.blue_gain, converted.green_gain, converted.red_gain] = incoming.offset;
    }
    if (Array.isArray(incoming.blue_range) && incoming.blue_range.length === 2) {
      [converted.hue_low, converted.hue_high] = incoming.blue_range;
    }
    if (incoming.remap_blue) {
      converted.remap_enabled = true;
      converted.remap_hex = incoming.remap_blue;
    } else if (incoming.remap_blue === null) {
      converted.remap_enabled = false;
      converted.remap_hex = raw.remap_hex || DEFAULTS.remap_hex;
    }

    // Validate both parts before changing anything, so a bad file cannot
    // leave the editor half-updated.
    const spatial = validatedSpatial(raw.spatial ?? SPATIAL_DEFAULTS);
    let masks = validatedMasks(Array.isArray(raw.masks) ? raw.masks : []);
    // Older presets (version 1) used a single "regional gradient". Turn an
    // active one into an equivalent mask so it keeps working.
    let migrated = false;
    if (spatial.gradient_enabled) {
      const used = new Set(masks.map((mask) => mask.id));
      let id = "m1";
      for (let n = 2; used.has(id); n++) id = "m" + n;
      if (masks.length < MAX_MASKS) masks = [...masks, maskFromLegacyGradient(spatial, id)];
      spatial.gradient_enabled = false;
      migrated = true;
    }
    state.settings = validatedSettings(converted);
    state.spatial = spatial;
    state.masks = masks;
    state.selectedMaskId = masks.at(-1)?.id ?? null;
    syncAllControls();
    schedulePreview();
    commitHistory();
    toast(migrated ? "Preset loaded. Its gradient is now a mask (Masks tab)." : "Preset loaded.");
  } catch (error) {
    status("Could not load the preset: " + error.message, true);
  }
}

/* ====================================================================== */
/* Export                                                                 */
/* ====================================================================== */

/**
 * Apply every adjustment to the FULL-resolution photo in a separate worker
 * and save it as a PNG. The preview's reduced size is not used here.
 */
async function exportPNG() {
  if (!state.bitmap || state.busyExporting) return;
  let settings;
  let spatial;
  let masks;
  try {
    settings = validatedSettings(state.settings);
    spatial = validatedSpatial(state.spatial);
    masks = validatedMasks(state.masks);
  } catch (error) {
    status("Cannot export: " + error.message, true);
    return;
  }

  state.busyExporting = true;
  el.download.disabled = true;
  el.download.setAttribute("aria-busy", "true");
  status("Preparing the full-resolution image…");
  const worker = new Worker(new URL("./worker.js", import.meta.url), { type: "module" });
  const finish = () => {
    worker.terminate();
    state.busyExporting = false;
    el.download.disabled = !state.bitmap;
    el.download.removeAttribute("aria-busy");
  };

  try {
    // Let the browser paint the status message before heavy work starts.
    await new Promise((resolve) => setTimeout(resolve, 0));
    const { width, height } = state;
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext("2d", { willReadFrequently: true });
    context.drawImage(state.bitmap, 0, 0);
    const imageData = context.getImageData(0, 0, width, height);

    worker.onmessage = ({ data }) => {
      if (data.error) {
        status("Export error: " + data.error, true);
        finish();
        return;
      }
      context.putImageData(new ImageData(new Uint8ClampedArray(data.buffer), width, height), 0, 0);
      canvas.toBlob((blob) => {
        if (!blob) {
          status("Could not create the PNG. Try the desktop edition.", true);
        } else {
          downloadBlob(blob, safeBaseName(state.filename, "photo") + "_picvidfix.png");
          status("Exported a " + width + " × " + height + " PNG.");
          toast("Saved to your device. Nothing was uploaded.");
        }
        finish();
      }, "image/png");
    };
    worker.onerror = () => {
      status("Export failed. Try a smaller image or the desktop edition.", true);
      finish();
    };
    status("Applying adjustments at full resolution…");
    worker.postMessage({
      id: 1, width, height, buffer: imageData.data.buffer, settings, spatial, masks, mode: "export"
    }, [imageData.data.buffer]);
  } catch (error) {
    status("Export failed: " + error.message, true);
    finish();
  }
}

/* ====================================================================== */
/* Overflow menu                                                          */
/* ====================================================================== */

function setMenuOpen(open) {
  el.menu.hidden = !open;
  el.menuButton.setAttribute("aria-expanded", String(open));
  if (open) el.menu.querySelector("[role=menuitem]")?.focus();
}

function installMenu() {
  el.menuButton.addEventListener("click", () => setMenuOpen(el.menu.hidden));
  // Choosing an item closes the menu.
  el.menu.addEventListener("click", (event) => {
    if (event.target.closest("[role=menuitem]")) setMenuOpen(false);
  });
  // Clicking anywhere else closes it too.
  document.addEventListener("pointerdown", (event) => {
    if (!el.menu.hidden && !event.target.closest(".menu")) setMenuOpen(false);
  });
  // Arrow keys move between items; Escape closes and returns focus.
  el.menu.addEventListener("keydown", (event) => {
    const items = [...el.menu.querySelectorAll("[role=menuitem]")];
    const index = items.indexOf(document.activeElement);
    if (event.key === "ArrowDown") items[(index + 1) % items.length].focus();
    else if (event.key === "ArrowUp") items[(index - 1 + items.length) % items.length].focus();
    else if (event.key === "Escape") { setMenuOpen(false); el.menuButton.focus(); }
    else return;
    event.preventDefault();
  });
}

/* ====================================================================== */
/* Wiring buttons and inputs                                              */
/* ====================================================================== */

function installEvents() {
  // Opening files and samples.
  for (const id of ["openButton", "emptyOpenButton"]) {
    $(id).addEventListener("click", () => el.fileInput.click());
  }
  for (const id of ["demoButton", "emptyDemoButton"]) {
    $(id).addEventListener("click", loadDemo);
  }
  el.fileInput.addEventListener("change", async () => {
    await loadFile(el.fileInput.files?.[0]);
    el.fileInput.value = ""; // allows re-opening the same file
  });

  // Presets, reset and export.
  $("savePresetButton").addEventListener("click", savePreset);
  $("loadPresetButton").addEventListener("click", () => el.presetInput.click());
  el.presetInput.addEventListener("change", async () => {
    await loadPreset(el.presetInput.files?.[0]);
    el.presetInput.value = "";
  });
  $("resetAllButton").addEventListener("click", resetAll);
  el.download.addEventListener("click", exportPNG);

  // Comparison view and zoom.
  for (const button of document.querySelectorAll("[data-compare]")) {
    button.addEventListener("click", () => {
      state.compareMode = button.dataset.compare;
      applyCompare();
    });
  }
  $("zoomIn").addEventListener("click", () =>
    setZoom((currentZoomScale() ?? 1) * ZOOM_STEP, viewportCenter()));
  $("zoomOut").addEventListener("click", () =>
    setZoom((currentZoomScale() ?? 1) / ZOOM_STEP, viewportCenter()));
  el.zoomReadout.addEventListener("click", () => {
    if (state.zoomScale === null) setZoom(1, viewportCenter());
    else zoomToFit();
  });
  $("zoomFit").addEventListener("click", zoomToFit);
  $("zoom100").addEventListener("click", () => setZoom(1, viewportCenter()));

  // Color tab: blue recoloring.
  el.remapEnabled.addEventListener("change", () => {
    state.settings.remap_enabled = el.remapEnabled.checked;
    schedulePreview();
  });
  el.remapColor.addEventListener("input", () => {
    const hex = fromColorInputValue(el.remapColor.value);
    if (!hex) return;
    state.settings.remap_hex = hex;
    // Choosing a color implies the user wants recoloring on.
    if (!state.settings.remap_enabled) {
      state.settings.remap_enabled = true;
      el.remapEnabled.checked = true;
    }
    schedulePreview();
  });

  // Balance tab: neutral-area picker.
  el.sample.addEventListener("click", () => setTool(state.tool === "patch" ? null : "patch"));

  // Geometry tab.
  for (const [id, key] of [["flipHorizontal", "flip_horizontal"], ["flipVertical", "flip_vertical"]]) {
    $(id).addEventListener("change", (event) => {
      state.spatial[key] = event.target.checked;
      schedulePreview();
    });
  }
  $("resetGeometry").addEventListener("click", () => resetKeys(state.spatial, SPATIAL_DEFAULTS, [
    "rotation", "perspective_vertical", "perspective_horizontal", "flip_horizontal", "flip_vertical"
  ]));

  // Masks tab.
  for (const button of document.querySelectorAll("[data-add-mask]")) {
    button.addEventListener("click", () => addMask(button.dataset.addMask));
  }
  el.maskEnabled.addEventListener("change", () => {
    const mask = selectedMask();
    if (!mask) return;
    mask.enabled = el.maskEnabled.checked;
    renderMaskList();
    schedulePreview();
  });
  el.maskInvert.addEventListener("change", () => {
    const mask = selectedMask();
    if (!mask) return;
    mask.invert = el.maskInvert.checked;
    drawOverlays();
    schedulePreview();
  });
  // Showing the tint is a viewing aid, not an edit, so it skips history.
  el.maskOverlayToggle.addEventListener("change", (event) => {
    event.stopPropagation();
    state.showMaskOverlay = el.maskOverlayToggle.checked;
    drawOverlays();
  });
  $("maskDuplicate").addEventListener("click", duplicateSelectedMask);
  $("maskDelete").addEventListener("click", deleteSelectedMask);

  // Undo / redo. Any control's "change" event marks the end of an edit.
  document.addEventListener("change", commitHistory);
  el.undo.addEventListener("click", undo);
  el.redo.addEventListener("click", redo);
  document.addEventListener("keydown", (event) => {
    if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
    // Leave text boxes alone so their own undo keeps working.
    const target = event.target;
    if (target instanceof HTMLElement && (target.isContentEditable
      || (target.tagName === "INPUT" && !["range", "checkbox", "radio", "button", "color"].includes(target.type))
      || target.tagName === "TEXTAREA")) return;
    const key = event.key.toLowerCase();
    if (key === "z" && !event.shiftKey) undo();
    else if ((key === "z" && event.shiftKey) || key === "y") redo();
    else return;
    event.preventDefault();
  });

  // Inspect tab: analysis bounding box.
  el.regionSelect.addEventListener("click", () => setTool(state.tool === "region" ? null : "region"));
  el.regionClear.addEventListener("click", () => {
    state.regionBox = null;
    updateRegionUI();
    toast("Box cleared. The photo is unchanged.");
  });
  el.regionExport.addEventListener("click", () => {
    if (!state.regionBox) return;
    try {
      const data = exportRectangle(state.regionBox, state.width, state.height, state.filename);
      downloadBlob(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
        safeBaseName(state.filename, "image") + "_region.json");
      toast("Box coordinates saved as JSON.");
    } catch (error) {
      status("Could not export the box: " + error.message, true);
    }
  });

  // Turn the analysis box into a rectangle mask, then show it in Masks.
  el.regionToMask.addEventListener("click", () => {
    const box = state.regionBox;
    if (!box) return;
    const count = state.masks.length;
    addMask("rectangle", {
      x: (box.x + box.width / 2) / state.width,
      y: (box.y + box.height / 2) / state.height,
      width: Math.max(0.02, box.width / state.width),
      height: Math.max(0.02, box.height / state.height),
      feather: 0.2
    });
    if (state.masks.length > count) {
      panel.showPanel("masks");
      toast("Box turned into a mask. Adjust it in the Masks tab.");
    }
  });

  // Tool banner and Escape key.
  $("modeCancel").addEventListener("click", () => {
    cancelAction();
    setTool(null);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && state.tool) {
      cancelAction();
      setTool(null);
    }
  });

  // Drag and drop a photo anywhere on the page.
  window.addEventListener("dragover", (event) => {
    event.preventDefault();
    el.viewport.classList.add("is-drop-target");
  });
  window.addEventListener("dragleave", (event) => {
    if (!event.relatedTarget) el.viewport.classList.remove("is-drop-target");
  });
  window.addEventListener("drop", (event) => {
    event.preventDefault();
    el.viewport.classList.remove("is-drop-target");
    loadFile(event.dataTransfer?.files?.[0]);
  });
}

/* ====================================================================== */
/* Start-up                                                               */
/* ====================================================================== */

// Show the version from version.js, so the page always matches the code.
$("appVersion").textContent = versionLabel();
$("menuVersion").textContent = "PicVidFix " + versionLabel();
document.documentElement.dataset.version = APP_VERSION;

installEvents();
installMenu();
installGestures();
syncAllControls();
applyCompare();

// The pure engine is re-exported for convenient integration testing.
export { correctPixels };

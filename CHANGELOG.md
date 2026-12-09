# Change history

## Desktop v2.0: new interface, masks with frame ranges, undo/redo

- **Redesigned window with the same layout as the web edition**: a dark
  theme, a top bar (Open, Export, ⋯ menu), one large before/after viewer
  with a draggable divider and Before / Split / After buttons, and a tabbed
  sidebar (Light, Color, Balance, Masks, Subject, Inspect) instead of one
  long scrolling panel. Sliders show values with units, accept typed
  numbers (comma decimals included) and have reset buttons; switches
  replace checkboxes.
- **Video timeline**: play/pause, frame stepping (← →, Shift for 10 frames),
  an exact frame-number field and a timecode.
- **Masks** (new Masks tab): up to 8 rectangle, ellipse, linear or
  whole-frame masks with feather, amount, invert, on/off and their own
  exposure, contrast, highlights, shadows, saturation, vibrance, warmth,
  tint and sharpness. Handles on the picture move and resize them; Show
  tints the area. Same mask format as Web v0.5.0.
- **Frame ranges**: each mask (and the selected object) can be limited to a
  range of frames, with an optional fade in/out. Set them by typing, with
  "Use current", or with the I and O keys; the range is shown on the
  timeline. This replaces the object's "selected frame only / FIXED mask"
  choice.
- **Undo and redo** for every edit: ↶ ↷ buttons, Ctrl+Z, Ctrl+Y and
  Ctrl+Shift+Z.
- Picking a neutral area and selecting the subject-exposure area now happen
  directly on the main picture instead of in pop-up windows.
- **Box → mask** turns the inspector's measuring box into a mask.
- Presets are version 2 (masks and object frame ranges); older presets
  still load.
- Fixed: exporting with subject exposure switched on crashed when the clip
  had not been analyzed first. The archived standalone v1.5 edition
  (`HueSatVal_v1_5_standalone.py`) had the same crash and is fixed too.
- Fixed: changing a subject-exposure setting no longer clears the selected
  object and the ring light settings.
- New modules `mask_engine.py`, `edit_history.py`, `desktop_logic.py` and
  `desktop_widgets.py`, with unit tests, real MP4 export tests and a window
  smoke test (run under a virtual display in CI).

## Web v0.5.0: masks and undo/redo

- **Masks (new Masks tab, replacing Local).** Add up to 8 rectangle, ellipse
  or linear masks. Each has its own exposure, contrast, highlights, shadows,
  saturation, vibrance, warmth, tint and sharpness, plus **Feather** (the
  width of the soft edge), **Amount** (overall strength), **Invert** and an
  on/off switch. Masks are moved and resized with on-photo handles that
  take priority over the before/after divider, and **Show** tints the
  selected mask's area.
- **Box → mask** in the Inspect tab turns the analysis box into a
  rectangle mask.
- **Undo and redo** for every edit: ↶ ↷ buttons under the photo, Ctrl+Z,
  and Ctrl+Shift+Z or Ctrl+Y. Up to 100 steps.
- Presets are now version 2 and include masks. Version 1 presets with the
  old regional gradient switched on are converted to an equivalent mask.
- On narrow phones the zoom + and − buttons are hidden to make room for
  undo/redo; pinch, double-tap and the Fit/100% button still zoom.
- New modules `mask-engine.js` and `history.js`, with unit tests, plus
  browser tests for masks, undo/redo and Box → mask.

## Web v0.4.1: one source of truth for the version number

- The version shown in the page header and the ⋯ menu now comes from a
  single file, `web/version.js`, instead of being typed by hand into the HTML
  (the header had read "Web 0.4" rather than the full version).
- New `tests/version.test.mjs` fails if `package.json`, the HTML fallback
  text, either README or `CHANGELOG.md` disagree with `version.js`.
- The web README explains how to release a new version.
- The "Restore your *memory!*" tagline is back on the welcome screen.
- Documentation: GitHub Pages now publishes directly from `main`; the
  separate `gh-pages` branch is no longer used.

## Web v0.4.0: redesigned, touch-friendly interface

- **New mobile-first layout.** On phones the photo fills the screen, with a
  bottom tab bar (Light, Color, Balance, Geometry, Local, Inspect) and chips
  that show one large, thumb-friendly slider at a time. Desktops, tablets and
  landscape phones get a sidebar listing every slider in the active tab.
- **Touch gestures:** drag the before/after divider with a finger (anywhere
  on a fitted photo), pinch to zoom, one-finger pan when zoomed in, and
  double-tap to zoom in and back out. Mouse users get the same plus
  Ctrl + wheel zoom, Space + drag pan and double-click zoom.
- **Before / Split / After** view buttons; the divider knob is a keyboard
  accessible slider (arrow keys, Home, End).
- Slider values are shown with units (for example "+0.35 EV", "1.20×",
  "−2.5°"); tap the value to type an exact number, comma decimals included.
  Each slider has a reset button, and its track highlights the change from
  the default. Chips show a dot when their control has been changed.
- Color pickers replace hex text boxes for blue recoloring and the white
  balance target. Moving a regional-gradient slider switches the gradient
  on automatically.
- Gradient handles, the analysis box and the neutral-patch rectangle are now
  drawn at a constant on-screen size, so they stay visible and easy to grab
  on high-resolution phone screens. Gradient handles appear only in the
  Local tab.
- Secondary actions (sample photo, presets, reset all) moved into a ⋯ menu;
  tool modes show a banner with a Cancel button for touch screens.
- Code reorganized into small documented modules: `panel-config.js`,
  `control-values.js`, `interaction.js`, `controls-ui.js` and `overlays.js`.
  The image engines are unchanged, so presets and exports behave as before.
- New unit tests for panel layout, value formatting and parsing, gesture
  priority, pinch and double-tap math, and HTML/JavaScript consistency (every
  element id used by the app exists; no network calls). New Playwright
  browser tests drive the page with simulated touch and mouse input.
  GitHub Actions runs both.
- Documentation now describes GitHub Pages hosting instead of Cloudflare
  Pages.

## Desktop v1.7: select an object and correct only its pixels

- Added **Select object...** in the main desktop toolbar, with a zoomable
  image, rough rectangle seed, GrabCut automatic separation and manual
  Keep/Remove mask brushes
- Object-specific exposure, saturation, mask strength and feather controls
  use the common image processing wrapper for preview and still/video exports
- Preview-only object outlines do not alter saved pixels
- Stationary video masks are applied across the clip only after explicit
  opt-in and confirmation; no moving-object tracking is claimed
- Resets, media changes, and presets handle object masks separately from
  reusable correction parameters
- Added deterministic automated tests covering segmentation, boundaries,
  mask compositing, alpha, large source coordinates and preview/save parity

## Desktop v1.6: frame-aware comparisons and virtual ring lighting

- Side-by-side source/target previews in the multi-reference comparison panel,
  with video frame slider and editable exact frame index in both panes
- Frame numbers in the main original and corrected video previews, reference
  list and previews, video ROI inspector, and metering/calibration popups
- Signed virtual ring-light exposure correction with normalized center,
  adjustable radius/feathering, and optional center-vs-edge EV estimation
- Shared color pipeline keeps ring corrections consistent for preview,
  still-image save, and MP4 export; presets save the ring controls
- Additional automated regression tests for video indexes, preview scaling,
  ring falloff, image immutability, alpha, highlighted pixels and metering

## Reference-guided color analysis (desktop preview)

- Added a multi-reference comparison panel: multiple still photos, selected
  frames from video files, or snapshots from the current clip
- ORB/RANSAC registration rejects untrusted overlaps; only supported pixels
  contribute to an EV map and global chromatic-balance suggestions
- Weighted multi-reference consensus flags substantial exposure disagreement
  and leaves unmatched grid cells unknown
- User-confirmed application may update global exposure and RGB gains;
  spatial suggestions are *diagnostics only*, not blended into export yet
- New automated regression tests for alignment, false matches, consensus,
  large-reference image preparation and non-destructive analysis

## Web releases

| Version | Change |
| --- | --- |
| Web v0.1 | Static browser image corrections, comparisons, presets and PNG export |
| Web v0.2 | Geometry straightening, perspective, flips, draggable linear/radial gradients with regional exposure and saturation, reset controls, and added tests |
| Web v0.2.1 | Hover/touch X/Y native-resolution output-canvas pixel coordinates with HUD, footer readout, and mapping regression tests |
| Web v0.3 | Fit, 100%, incremental zoom, cursor-based wheel zoom, scrolling/panning, and adaptive high-detail preview |
| Web v0.3.1 | Persistent drag-to-select bounding box overlay, X/Y/W/H readout, downloadable machine-readable ROI JSON, and regression tests |
| Web v0.3.2 | Display all four inclusive ROI corner coordinates with regression tests |


The original project is based on `HueSatVal3.py` (preserved in `baseline/`). Version labels below refer to the project ZIPs developed during the conversation, not reconstructed Git tags.

| Version | Change | GitHub source availability |
| --- | --- | --- |
| v1.0 | First video GUI, shared color pipeline, presets and MP4 export | Original baseline only; complete v1.0 snapshot not yet imported |
| v1.1 | Reliable FFmpeg export, cancellation and status | Historical GUI and shared pre-v1.5 pipeline |
| v1.2 | Editable numeric values, image open/save mode | Original ZIP exists outside this repo; source snapshot not yet imported |
| v1.3 | Full-resolution preview consistency, background preview processing | Historical GUI and shared pre-v1.5 pipeline |
| v1.4 | Reset all and per-control reset | Historical GUI and shared pre-v1.5 pipeline |
| v1.5 | Fixed-region, smoothed subject-priority auto-exposure | Modular and standalone source at root |
| v1.5.1 | Main-preview X/Y cursor display, zoomable/pannable ROI inspector popup, non-destructive box overlays and JSON export | Current modular desktop GUI + region_inspector.py; standalone remains v1.5 |
| v1.5.2 | Multi-reference overlap/EV analysis for still images and video frames; optional global suggestion, regional diagnostic heatmap and tests | Current modular desktop GUI + reference_match.py + reference_dialog.py; standalone remains v1.5 |
| v1.6 | Independent video source/reference frame scrubbing, visible frame numbering, preview panes and signed radial light-ring correction | Modular desktop source; standalone remains v1.5 |
| v1.7 | Object selection with GrabCut, editable mask brushes and per-object corrections, plus explicit fixed-video opt-in | Modular desktop GUI + object_mask.py + object_dialog.py; standalone remains v1.5 |

Historical GUIs are reference snapshots and are **not guaranteed to work** with the current root pipeline. To reproduce a specific historical version, use that version's original ZIP or match it with its contemporaneous dependencies. Video samples, complete original test suite, and original packaged releases have not yet been imported.

**Regression policy:** New image geometry, ROI, and numeric correction features should include targeted automated tests and CI coverage before releases. Full interactive GUI validation is an additional manual gate.

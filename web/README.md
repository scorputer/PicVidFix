# PicVidFix Web v0.5.0

A free photo editor that runs entirely in your browser. Photos are processed
on your own device: nothing is uploaded, and there are no accounts, ads,
trackers or third-party scripts.

**Try it:** <https://scorputer.github.io/PicVidFix/web/>

It works on phones, tablets and desktops. The interface rearranges itself
for the screen it is on.

## Quick tour

### On a phone

```
┌──────────────────────────────┐
│ ◈ PicVidFix   Open  Export ⋯ │  top bar
├──────────────────────────────┤
│                              │
│   BEFORE  ┃  AFTER           │  the photo; drag anywhere to move
│           ◀▶                 │  the divider, pinch to zoom
│           ┃                  │
│ [Before|Split|After]  − Fit +│  view and zoom controls
├──────────────────────────────┤
│ (Exposure)(Brightness)(…)    │  chips pick one adjustment
│ Exposure (EV)        +0.35 EV│
│ ━━━━━━━━━━━━━●━━━━━━━━━━━━━  │  one large slider
├──────────────────────────────┤
│ ☼     ◇     ⚖     ⌗     ▤   ⊕│  tabs
│Light Color Balance Geo Masks │
└──────────────────────────────┘
```

1. Tap **Choose a photo** (or **Try a sample**).
2. Pick a tab at the bottom, tap a chip, and drag the slider.
3. Drag across the photo to move the before/after divider.
4. Tap **Export** to save a full-resolution PNG to your device.

A small dot on a chip means that adjustment has been changed. Turn the
phone sideways for a sidebar that lists all sliders at once.

### On a desktop or tablet

The photo fills the left side and a sidebar on the right lists every slider
in the active tab. You can also drag and drop a photo onto the page.

### Gestures and shortcuts

| Action | Touch | Mouse / keyboard |
| --- | --- | --- |
| Move the before/after divider | Drag on the photo (or the round knob) | Drag the knob or line; arrow keys when the knob is focused |
| Zoom | Pinch, or double-tap | Ctrl + scroll wheel (trackpad pinch), double-click, **−** / **+** |
| Fit ↔ 100% | Tap the zoom read-out | Click the zoom read-out |
| Pan a zoomed photo | Drag with one finger | Drag, or hold Space and drag, or middle-button drag |
| Exact value | Tap the number beside a slider and type it | Click the number and type; Enter to apply, Esc to cancel |
| Reset one slider | Tap ↺ | Click ↺, or double-click the slider |
| Cancel a tool | Tap **Cancel** in the banner | Esc |

When the photo is zoomed in, a drag pans the photo; grab the divider's
knob to move the divider. Typed values accept a comma or a point as the
decimal separator.

## The tabs

| Tab | What it does |
| --- | --- |
| **Light** | Exposure (EV), brightness, contrast, highlights, shadows, gamma |
| **Color** | Saturation, vibrance, sharpness, and **Recolor blues**: replace blue hues (the *Blue low/high* range) with a color you pick |
| **Balance** | Red, green and blue gains. **Pick neutral area**, then drag over something white or gray, and the gains are calculated for you. *Target* sets what that area should become (normally white). |
| **Geometry** | Straighten (degrees), vertical and horizontal perspective, flips. The canvas size is kept, so rotated corners become transparent in the PNG. |
| **Masks** | Adjust only part of the photo (see [Masks](#masks) below) |
| **Inspect** | Fit / 100% zoom, the pointer's pixel position, and an analysis **bounding box** (below) |

### Masks

A mask limits a set of adjustments to one area, with a soft edge that blends
into the rest of the photo. Tap **+ Rectangle**, **+ Ellipse** or **+ Linear**
to add one (up to 8). Each mask has its own sliders: exposure, contrast,
highlights, shadows, saturation, vibrance, warmth, tint and sharpness.

- **Move and resize** on the photo: drag the round center handle to move a
  rectangle or ellipse, and the square corner handle to resize it. A linear
  mask (for example a darker sky) is full strength at the **Full** handle
  and fades out by the **Fade** handle.
- **Feather** sets how wide the soft edge is: the dashed inner line is where
  the full effect starts. **Amount** scales the whole mask's effect.
- **Invert** swaps inside and outside (for example, everything *except* a
  face). **On** switches a mask off temporarily. **Show** tints the selected
  mask's area red so you can see exactly where it applies.
- Tap a mask's chip to select it, or **Duplicate** / **Delete** it.
- In **Inspect**, **Box → mask** turns the analysis box into a rectangle mask.

Masks are applied one after another, after the whole-photo adjustments.
Outlines and handles only appear while the Masks tab is open, and are never
drawn into exports.

### Undo and redo

The ↶ and ↷ buttons under the photo undo and redo any edit: sliders,
switches, masks, white-balance picks, resets and loaded presets. On a
keyboard use **Ctrl+Z** to undo and **Ctrl+Shift+Z** or **Ctrl+Y** to redo
(**⌘** on a Mac). Up to 100 steps are kept while the page is open.

The **⋯** menu has: Try sample photo, Save preset, Load preset, Reset all
adjustments, and a link to the source and the desktop app.

### Presets

**Save preset** downloads a small JSON file containing every adjustment,
including geometry and masks. **Load preset** applies one to the current
photo. Presets from version 0.4 with a regional gradient switched on are
converted to an equivalent mask. Presets saved by the Python desktop app can be loaded
too (its channel order and blue-range names are converted automatically).

### Analysis bounding box

In **Inspect**, tap **Draw box** and drag from one corner to the opposite
corner. The read-outs show:

- **Box:** `X`, `Y` (top-left pixel) and `W`, `H` (width and height)
- **Corners:** the four *inclusive* corner pixels TL, TR, BL, BR. For a box at
  X=100, Y=200, W=300, H=150, BR is (399, 349).

**Box JSON ↓** downloads the box with the photo's file name, size and
normalized coordinates. JSON uses half-open bounds (`x2 = x + width`,
`y2 = y + height`), which suit crops and array slicing. Coordinates are
zero-based pixels on the full-resolution *output* canvas, after geometry.
The box is an annotation only and is never drawn into exports.

### Pixel position

On a desktop, the pixel under the mouse is shown above the photo. On a
phone, open **Inspect** and touch the photo. Positions are zero-based
(top-left is 0, 0) and always refer to the full-resolution image, not the
smaller preview.

## Limits and accuracy

- Photos up to **24 megapixels** and **75 MB** (to avoid running out of
  memory in the browser). A 5000 × 3500 photo is fine.
- The live preview is rendered at a reduced size for speed; **Export** always
  processes the full-resolution original. Sharpening and feathering can look
  slightly different between the two.
- Colors can differ slightly from the OpenCV-based desktop edition.
- Masks are shapes only; there are no brushes or subject masks yet.
- **No video** in the browser yet. Use the desktop edition.

Please keep your original photos; exports are always saved as new files.

## How it works (for developers)

There is **no build step and no dependencies**: plain HTML, CSS and
JavaScript modules served as static files.

| File | Purpose |
| --- | --- |
| `index.html` | Page structure: top bar, photo viewer, and one `<section>` per tab |
| `styles.css` | Mobile-first styles; a `@media` block switches to the sidebar layout |
| `app.js` | Controller: state, gestures, preview worker, open/export/presets |
| `controls-ui.js` | Builds tabs, chips and slider rows from `panel-config.js` |
| `panel-config.js` | Which slider goes in which tab, and how its value is displayed |
| `control-values.js` | Pure helpers: value formatting, typed-input parsing, slider fill |
| `interaction.js` | Pure gesture logic: which action a drag starts, pinch and double-tap math |
| `overlays.js` | Draws mask outlines and tint, the analysis box and the white-balance rectangle |
| `mask-engine.js` | Mask shapes, soft-edge weights, handles, and per-mask adjustments |
| `history.js` | Undo/redo history of edit snapshots |
| `color-engine.js` | Color corrections (same stage order as the Python `color_pipeline.py`) |
| `spatial-engine.js` | Geometry warp, legacy regional gradient, and the full processing pipeline |
| `worker.js` | Runs the engines in a background thread for preview and export |
| `viewport-zoom.js`, `pixel-coordinates.js`, `region-box.js` | Zoom, coordinate and box math |
| `version.js` | The app's version number: the one place to change it |
| `scripts/check-syntax.mjs` | Syntax-checks every `.js` file |

Image processing modules have no DOM dependencies, so the same code runs in
the worker, in the page and in Node.js tests. The interface logic that is
easy to get wrong (gesture priority, value parsing, panel layout) lives in
small pure modules with unit tests.

### Run locally

From the repository root:

```powershell
py -m http.server 8787
```

Open <http://localhost:8787/web/>. Opening `index.html` directly as a
`file://` URL does not work, because browsers only allow module workers on
`http://` and `https://` pages.

### Tests

Unit tests and syntax checks need Node.js 20+ and nothing else:

```powershell
cd web
npm run check   # syntax-check every JavaScript file
npm test        # unit tests (tests/*.test.mjs)
```

Browser tests (`tests/e2e/`) open the real page in headless Chromium and
use it with simulated **touch** (divider drags, pinch, double-tap, panning,
mask handles, box drawing), masks, undo/redo and **mouse/keyboard** input:

```powershell
cd web
npm install --no-save playwright
npx playwright install chromium
npm run test:e2e
```

GitHub Actions (`.github/workflows/web-tests.yml`) runs both on every push
and pull request that changes `web/`.

### Releasing a new version

The version number lives in one place: `APP_VERSION` in `version.js`. The
page header and ⋯ menu read it from there. To release:

1. Change `APP_VERSION`, following [Semantic Versioning](https://semver.org):
   bug fixes raise the last number (0.4.1 → 0.4.2), new features the middle
   one (0.4.2 → 0.5.0).
2. Run `npm test`. `tests/version.test.mjs` names every other file that must
   match (`package.json`, the `index.html` fallback, this README's title,
   the root README table and a new `CHANGELOG.md` entry).
3. Update those files, commit, and open a pull request.

### Publish

The site is a folder of static files, so any static host works.

**GitHub Pages** (what the live site uses): in the repository's
**Settings → Pages**, choose **Deploy from a branch**, branch `main`, folder
`/ (root)`. The app is then at `https://<user>.github.io/PicVidFix/web/`.
The repository's `.nojekyll` file makes Pages publish files exactly as they
are.

## Privacy

All image processing happens in this browser, in a Web Worker. Photo data is
never sent anywhere by this application, and a unit test fails if any
script gains a network call (`fetch`, `XMLHttpRequest`, `WebSocket`, and
similar). Your web host still serves the app's own files, as with any
website.

## Ideas for the future

- Luminance and color-range masks (for example "only the highlights")
- Brushes, and edge-aware or subject masks
- Rotated masks
- Tone curves, lens correction, dehaze
- Video preview in the browser

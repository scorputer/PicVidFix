# PicVidFix

Free, privacy-friendly photo and video correction tools, starting with the
original Python `HueSatVal3.py` engine.

## Choose an edition

| Edition | Status | How to run |
| --- | --- | --- |
| **Web v0.5.0** | Touch-friendly browser photo editor for phones, tablets and desktops (no server uploads) | **[Open it online](https://scorputer.github.io/PicVidFix/web/)** (GitHub Pages), or serve `web/` locally |
| **Desktop v2.0** | Python photo **and video** editor with the same layout as the web edition, masks with frame ranges, undo/redo and MP4 export | `py video_color_gui.py` |
| **Standalone v1.5** | Same desktop app in a single Python file | `py HueSatVal_v1_5_standalone.py` |

## Web quick start

**Use it online:** <https://scorputer.github.io/PicVidFix/web/>. Nothing to
install, and your photos never leave your device.

**Run it locally** (no packages or build step needed). From this repository's
root directory:

```powershell
py -m http.server 8787
```

Open **http://localhost:8787/web/** in your browser.

Web v0.5.0 has a mobile-first interface, masks and undo/redo:

- **Phones:** the photo fills the screen; a bottom tab bar (Light, Color,
  Balance, Geometry, Masks, Inspect) and a row of chips choose one large,
  thumb-friendly slider at a time.
- **Desktops and tablets:** a sidebar lists every slider in the active tab.
- **Touch gestures:** drag the before/after divider with a finger, pinch to
  zoom, drag to pan, double-tap to zoom in and out.
- Exposure, tone, color, sharpness, white balance (pick a neutral area),
  selective blue recoloring, straighten/perspective/flip, presets,
  full-resolution PNG export, and a pixel-exact analysis bounding box with
  JSON export.
- **Masks:** apply exposure, tone, color and sharpness to part of the photo
  with up to 8 rectangle, ellipse or linear masks, each with an adjustable
  feathered (soft) edge, invert and strength.
- **Undo and redo** for every edit (buttons, Ctrl+Z, Ctrl+Shift+Z / Ctrl+Y).

Preview and export use the same JavaScript processing function. For speed, the
preview runs at a reduced resolution while export runs at full resolution,
so fine detail and edge feathering can differ slightly. The web edition does
**not** process video yet; use the desktop application. See
[web/README.md](web/README.md) for a full guide.

### Hosting on GitHub Pages

The live site is served by GitHub Pages straight from this repository's
files; there is no build step. To set it up (or check it), open the
repository's **Settings → Pages** and choose **Deploy from a branch** with
branch `main` and folder `/ (root)`. The app then lives at
`https://<user>.github.io/PicVidFix/web/`. The empty `.nojekyll` file tells
Pages to publish files exactly as they are, without Jekyll processing. Each
push to the published branch updates the site, usually within a few minutes.

Any static web host also works: publish the `web/` folder as-is. The page
must be served over `http://` or `https://`; opening `index.html` directly
as a `file://` URL does not work because browsers block module workers there.

## Desktop quick start (Windows / Python 3.10+)

```powershell
py -m pip install -r requirements.txt
py video_color_gui.py
```

MP4 export requires a separate FFmpeg installation with `ffmpeg.exe` on PATH.

Desktop v2.0 has the same layout as the web edition, plus video:

```
┌──────────────────────────────────────────────┬──────────────────┐
│ ◆ PicVidFix  Desktop 2.0      Open  Export ⋯ │ ☀  ◐  ⚖  ◎  ☺  ⌖ │ tabs
├──────────────────────────────────────────────┤ Light  …  Inspect│
│                                              │                  │
│      BEFORE        │        AFTER            │ Exposure  +0.35EV│
│                    │  (drag the divider)     │ ───────●──────── │
│                                              │ Contrast   1.10× │
├──────────────────────────────────────────────┤ ─────●────────── │
│ ▶ ‹ › ━━━━━━[████ mask frames ████]━━  Frame │        …         │
│ Before Split After   ↶ ↷           X:  Y:    │                  │
└──────────────────────────────────────────────┴──────────────────┘
```

- **Open** takes a photo or a video. **Export** saves a corrected copy
  (PNG/JPEG/TIFF/WebP for photos, MP4 with the original audio for videos);
  the original file is never changed.
- **One before/after viewer**: drag anywhere on the picture to move the
  divider, or choose Before / Split / After. Double-click opens the
  full-resolution zoom and measuring inspector.
- **Timeline** (videos): play/pause, step one frame (← →, Shift for 10),
  type an exact frame number, and see the selected mask's frame range.
- **Tabs**: *Light* (exposure, tone), *Color* (saturation, vibrance,
  sharpness, recolor blues), *Balance* (white balance, pick a neutral area
  on the picture), *Masks*, *Subject* (subject-priority exposure, selected
  object, virtual ring light) and *Inspect* (zoom, measuring box, reference
  matching).
- Every slider shows its value with units; click the value to type an exact
  number, ↺ (or double-click the slider) resets it.
- **Undo / redo** every edit: ↶ ↷ under the picture, **Ctrl+Z**, and
  **Ctrl+Y** or **Ctrl+Shift+Z**. The ⋯ menu lists all keyboard shortcuts.

### Masks and frame ranges

A mask applies its own exposure, contrast, highlights, shadows, saturation,
vibrance, warmth, tint and sharpness to part of the picture, with a soft
edge (**Feather**) that blends into the rest. Add a **Rectangle**,
**Ellipse**, **Linear** (graduated) or **Whole frame** mask (up to 8); drag
the round handle to move it and the square handle to resize it. **Invert**
swaps inside and outside, **Amount** scales the effect, and **Show** tints
the area it covers.

On a video, each mask has a **frame range**: type the first and last frame
(or press **I** and **O** at the current frame), and set **Fade** to ease
the change in and out over a few frames instead of switching abruptly. The
range is highlighted on the timeline. A *Whole frame* mask is the easy way
to apply a change to part of a clip only. Masks stay in a fixed position on
screen: they do not follow moving subjects (no motion tracking yet). The
mask format matches the web edition's.

### Selected object (Subject tab)

**Select / refine object…** opens the object picker:

1. Draw a rough rectangle around the subject, leaving some surrounding
   background. Click **Find object** to use OpenCV GrabCut segmentation.
2. Inspect the highlighted mask. Select **Keep brush** or **Remove brush**
   and paint over errors. The mouse wheel zooms; hold **Space and drag** to
   pan.
3. Click **Use selection**, then adjust **Object exposure**, **Object
   saturation**, **Mask strength** and **Edge feather** in the Subject tab.

On a video the object correction starts on the frame where it was selected
only; widen it with the same **frame range** fields as masks (or **Whole
clip**). Its outline stays in place on every frame, so export asks for
confirmation when the range covers more than one frame. The outline is a
guide only and is never saved into the file. Object sliders and frame
ranges are saved in presets; the pixel mask itself is not, so select the
object again for each photo or clip.

### More tools

- **Subject exposure (dynamic)** keeps a chosen area evenly exposed across a
  clip: *Select subject area* (drag on the picture), then *Analyze clip*.
- **Virtual ring light** adds (or removes) light in a soft circle; *Estimate
  center-to-edge lighting* suggests a value. *Show guide* draws its outline
  on the preview only.
- **Compare photos / video frames…** (Inspect tab or ⋯ menu) matches
  overlapping reference photos or frames and suggests a global exposure and
  color balance you can accept.
- **Zoom / inspect / draw box…** opens a zoomable inspector that measures
  pixel-precise boxes and exports their coordinates as JSON. **Box → mask**
  turns the box into a rectangle mask.
- **Presets** (⋯ menu) save and load every adjustment, including masks.

Previews run the real full-resolution pipeline and only shrink the result
for display, so the preview matches the export. Playback is silent and may
drop frames when processing is heavy; exports keep the original audio.
Variable-frame-rate and HDR video are outside the current scope.

## Project layout

- `web/`: Browser photo editor (static HTML/CSS/JavaScript), unit and browser tests, and docs
- `video_color_gui.py`: Desktop app: window, preview and photo/video export
- `desktop_widgets.py`: Desktop dark theme, sliders, switches and timeline
- `desktop_logic.py`: Pure desktop interface logic (viewer geometry, timeline, value formatting)
- `mask_engine.py`: Shape masks, soft edges and video frame ranges
- `edit_history.py`: Undo/redo history
- `color_pipeline.py`: Shared Python correction engine
- `region_inspector.py`: Dedicated desktop zoom/pan and ROI annotation tool
- `reference_match.py`: Robust overlap detection and multi-reference EV/color comparisons
- `reference_dialog.py`: Desktop panel to collect photos/frames and review regional suggestions
- `reference_preview.py`: Side-by-side image/video previews with frame navigation
- `light_ring.py`: Radial exposure field and optional center/edge metering
- `object_mask.py`: GrabCut segmentation, manual brush editing and local pixel correction
- `object_dialog.py`: Zoomable object picker and foreground/background mask refinement
- `tests/`: Desktop unit tests, including masks, frame ranges, real MP4 exports and a window smoke test
- `HueSatVal_v1_5_standalone.py`: Historical all-in-one v1.5 desktop version
  (does **not** yet include the new region inspector)
- `baseline/`: Original unmodified `HueSatVal3.py`
- `versions/`: Historical GUI source snapshots
- `CHANGELOG.md`: Version history and known recovery gaps
- `.github/workflows/`: Desktop smoke tests, web unit tests and web browser (end-to-end) tests
- `.nojekyll`: Tells GitHub Pages to publish files as-is

## Testing

Web syntax checks and unit tests require Node.js 20+ and no packages:

```powershell
cd web
npm run check
npm test
```

Browser (end-to-end) tests drive the real page with simulated touch and
mouse input in headless Chromium. They need Playwright:

```powershell
cd web
npm install --no-save playwright
npx playwright install chromium
npm run test:e2e
```

GitHub Actions runs all of these automatically on every push and pull
request that touches `web/`.

Desktop tests (the MP4 export tests need FFmpeg and are skipped without it;
the window test needs a display and is skipped without one):

```powershell
py -m unittest discover -s tests -v
```

## Project principles

1. No mandatory subscriptions or usage charges.
2. The editor never uploads the user's images to a processing server.
3. Manual adjustment precision and reproducible exports matter.
4. Large or unsupported media should gracefully point to the desktop edition.
5. Preserve the original working Python source as the reference implementation.

This is experimental software and may have browser/OS-specific behavior.

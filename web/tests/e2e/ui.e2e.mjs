/**
 * End-to-end tests: open the real page in a headless Chromium browser and
 * use it with simulated touch and mouse input, the way a person would.
 *
 * These complement the fast unit tests in tests/*.test.mjs. They need the
 * Playwright library and a Chromium browser, so they run separately:
 *
 *   cd web
 *   npm install --no-save playwright
 *   npx playwright install chromium
 *   npm run test:e2e
 *
 * GitHub Actions runs them in the "web-e2e" job of web-tests.yml.
 */
import test, { before, after } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { dirname, extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium, devices } from "playwright";
import { APP_VERSION } from "../../version.js";

const webRoot = join(dirname(fileURLToPath(import.meta.url)), "..", "..");

/* ---------------------------------------------------------------------- */
/* A tiny static file server, so the tests need no Python or other tools.  */
/* Module workers require http:// pages, not file:// URLs.                 */
/* ---------------------------------------------------------------------- */
const TYPES = {
  ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
  ".json": "application/json", ".png": "image/png", ".svg": "image/svg+xml"
};
let server;
let baseUrl;
let browser;

before(async () => {
  server = createServer(async (request, response) => {
    const path = new URL(request.url, "http://localhost").pathname;
    const file = normalize(join(webRoot, path.endsWith("/") ? path + "index.html" : path));
    // Refuse paths that try to escape the web folder ("../../etc").
    if (!file.startsWith(webRoot)) { response.writeHead(403).end(); return; }
    try {
      const body = await readFile(file);
      response.writeHead(200, { "Content-Type": TYPES[extname(file)] ?? "application/octet-stream" });
      response.end(body);
    } catch {
      response.writeHead(404).end();
    }
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  baseUrl = "http://127.0.0.1:" + server.address().port + "/";
  browser = await chromium.launch();
});

after(async () => {
  await browser?.close();
  await new Promise((resolve) => server?.close(resolve));
});

/* ---------------------------------------------------------------------- */
/* Helpers                                                                 */
/* ---------------------------------------------------------------------- */

/**
 * Open the editor with the built-in sample photo loaded.
 * Collects console errors so each test can assert there were none.
 */
async function openEditor(contextOptions) {
  const context = await browser.newContext(contextOptions);
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => { if (message.type() === "error") errors.push(message.text()); });
  await page.goto(baseUrl);
  await page.click("#emptyDemoButton");
  await page.waitForSelector("#stage:not([hidden])");
  await page.waitForTimeout(300); // let the first preview and fit settle
  return { context, page, errors };
}

/**
 * Send raw touch events through the Chrome DevTools Protocol. Chromium turns
 * these into genuine pointer events with pointerType "touch", exactly like
 * fingers on a phone. Each step is a list of finger positions.
 */
async function touchGesture(page, steps) {
  const cdp = await page.context().newCDPSession(page);
  const toPoints = (fingers) => fingers.map(([x, y], id) => ({ x, y, id }));
  await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: toPoints(steps[0]) });
  for (const fingers of steps.slice(1)) {
    await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: toPoints(fingers) });
  }
  await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  await cdp.detach();
}

/** Straight-line one-finger drag split into small steps. */
function dragSteps(from, to, count = 8) {
  return Array.from({ length: count + 1 }, (_, i) => [[
    from[0] + (to[0] - from[0]) * (i / count),
    from[1] + (to[1] - from[1]) * (i / count)
  ]]);
}

const splitValue = (page) =>
  page.$eval("#splitHandle", (handle) => Number(handle.getAttribute("aria-valuenow")));
const stageBox = (page) => page.locator("#stage").boundingBox();

const PHONE = { ...devices["Pixel 7"] };
const DESKTOP = { viewport: { width: 1440, height: 900 }, acceptDownloads: true };

/* ---------------------------------------------------------------------- */
/* Phone                                                                   */
/* ---------------------------------------------------------------------- */

test("phone: panel shows tabs, chips and one large slider at a time", async () => {
  const { context, page, errors } = await openEditor(PHONE);
  assert.equal(await page.locator("#tabBar .tab").count(), 6);
  assert.equal(await page.locator("#panel-light .control-row:visible").count(), 1);

  await page.locator("#panel-light .chip", { hasText: "Contrast" }).click();
  const visible = page.locator("#panel-light .control-row:visible");
  assert.equal(await visible.count(), 1);
  assert.equal(await visible.getAttribute("data-control"), "contrast");

  // The photo, panel and tab bar all fit on screen: no page scrolling.
  const scrolls = await page.evaluate(() => document.documentElement.scrollHeight > innerHeight);
  assert.equal(scrolls, false);
  assert.deepEqual(errors, []);
  await context.close();
});

test("phone: dragging the divider with a finger moves it", async () => {
  const { context, page, errors } = await openEditor(PHONE);
  const box = await stageBox(page);
  const y = box.y + box.height / 2;
  await touchGesture(page, dragSteps([box.x + box.width / 2, y], [box.x + box.width * 0.25, y]));
  const value = await splitValue(page);
  assert.ok(Math.abs(value - 25) <= 2, "divider at " + value + "%");
  assert.deepEqual(errors, []);
  await context.close();
});

test("phone: dragging anywhere on a fitted photo moves the divider", async () => {
  const { context, page } = await openEditor(PHONE);
  const box = await stageBox(page);
  const y = box.y + box.height * 0.8;
  await touchGesture(page, dragSteps([box.x + box.width * 0.2, y], [box.x + box.width * 0.8, y]));
  const value = await splitValue(page);
  assert.ok(Math.abs(value - 80) <= 2, "divider at " + value + "%");
  await context.close();
});

test("phone: a quick tap does not move the divider", async () => {
  const { context, page } = await openEditor(PHONE);
  const box = await stageBox(page);
  await touchGesture(page, [[[box.x + box.width * 0.1, box.y + 20]]]);
  assert.equal(await splitValue(page), 50);
  await context.close();
});

test("phone: pinch zooms in, and double-tap toggles zoom", async () => {
  const { context, page, errors } = await openEditor(PHONE);
  const box = await stageBox(page);
  const cx = box.x + box.width / 2;
  const cy = box.y + box.height / 2;
  assert.equal(await page.textContent("#zoomReadout"), "Fit");

  // Two fingers spreading apart.
  const steps = Array.from({ length: 9 }, (_, i) => {
    const spread = 40 + i * 15;
    return [[cx - spread, cy], [cx + spread, cy]];
  });
  await touchGesture(page, steps);
  const zoomed = await page.textContent("#zoomReadout");
  assert.match(zoomed, /^\d+%$/, "zoom readout after pinch: " + zoomed);
  // Pinching must not move the divider.
  assert.equal(await splitValue(page), 50);

  // Double-tap returns to Fit, and another double-tap zooms in again.
  const tap = async () => touchGesture(page, [[[cx, cy]]]);
  await tap(); await page.waitForTimeout(60); await tap();
  assert.equal(await page.textContent("#zoomReadout"), "Fit");
  await page.waitForTimeout(400); // separate from the previous double-tap
  await tap(); await page.waitForTimeout(60); await tap();
  assert.match(await page.textContent("#zoomReadout"), /^\d+%$/);
  assert.deepEqual(errors, []);
  await context.close();
});

test("phone: when zoomed in, a finger drag pans instead of moving the divider", async () => {
  const { context, page } = await openEditor(PHONE);
  // Phones hide the +/- buttons; tapping the zoom readout shows 100%.
  await page.click("#zoomReadout");
  const viewport = await page.locator("#stageShell").boundingBox();
  const before = await page.$eval("#stageShell", (v) => v.scrollLeft);
  // Start well away from the divider (which sits at the photo's center).
  const y = viewport.y + viewport.height * 0.3;
  await touchGesture(page, dragSteps([viewport.x + viewport.width * 0.15, y],
    [viewport.x + viewport.width * 0.05, y]));
  const afterPan = await page.$eval("#stageShell", (v) => v.scrollLeft);
  assert.ok(afterPan > before, "scrollLeft " + before + " -> " + afterPan);
  assert.equal(await splitValue(page), 50);
  await context.close();
});

test("phone: sliders and typed values update the photo and the chip dot", async () => {
  const { context, page, errors } = await openEditor(PHONE);
  const corrected = () => page.$eval("#correctedCanvas", (canvas) => {
    const data = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data;
    let sum = 0;
    for (let i = 0; i < data.length; i += 4) sum += data[i] + data[i + 1] + data[i + 2];
    return sum;
  });
  const brightnessBefore = await corrected();

  const row = page.locator('#panel-light .control-row[data-control="exposure"]');
  await row.locator(".slider").fill("1");
  await page.waitForTimeout(400);
  assert.ok(await corrected() > brightnessBefore, "exposure +1 should brighten the preview");
  assert.equal(await row.locator(".value-display").textContent(), "+1.00 EV");
  assert.match(await page.locator("#panel-light .chip").first().getAttribute("class"), /is-modified/);

  // Typing "1,5" (comma decimal) sets exactly 1.5.
  await row.locator(".value-input").fill("1,5");
  await row.locator(".value-input").press("Enter");
  assert.equal(await row.locator(".value-display").textContent(), "+1.50 EV");

  // The reset button returns to the default.
  await row.locator(".reset-button").click();
  assert.equal(await row.locator(".value-display").textContent(), "0.00 EV");
  assert.deepEqual(errors, []);
  await context.close();
});

/** Average brightness of a square of the corrected preview, by fraction. */
const cornerAndCenter = (page) => page.$eval("#correctedCanvas", (canvas) => {
  const ctx = canvas.getContext("2d");
  const mean = (fx, fy) => {
    const size = 8;
    const data = ctx.getImageData(Math.round(canvas.width * fx) - size / 2,
      Math.round(canvas.height * fy) - size / 2, size, size).data;
    let sum = 0;
    for (let i = 0; i < data.length; i += 4) sum += data[i] + data[i + 1] + data[i + 2];
    return sum / (data.length / 4);
  };
  return { center: mean(0.5, 0.5), corner: mean(0.05, 0.05) };
});

test("phone: an ellipse mask brightens only its inside, and its handle beats the divider", async () => {
  const { context, page, errors } = await openEditor(PHONE);
  await page.click("#tab-masks");
  assert.equal(await page.isVisible("#maskEmpty"), true);
  const before = await cornerAndCenter(page);

  await page.click('[data-add-mask="ellipse"]');
  assert.equal(await page.isVisible("#maskOptions"), true);
  assert.equal(await page.textContent("#maskList .chip"), "Ellipse 1");
  await page.waitForSelector("#maskCanvas:not([hidden])");

  await page.locator('#panel-masks .control-row[data-control="exposure"] .slider').fill("1");
  await page.waitForTimeout(400);
  const after = await cornerAndCenter(page);
  assert.ok(after.center > before.center + 20, "center " + before.center + " -> " + after.center);
  assert.ok(Math.abs(after.corner - before.corner) < 2, "corner should not change");

  // The mask's center handle sits on the divider (photo center): dragging it
  // must move the mask, not the divider.
  const box = await stageBox(page);
  await touchGesture(page, dragSteps([box.x + box.width * 0.5, box.y + box.height * 0.5],
    [box.x + box.width * 0.3, box.y + box.height * 0.4]));
  assert.equal(await splitValue(page), 50, "handle drag must not move the divider");

  // Delete, then undo brings the mask back.
  await page.click("#maskDelete");
  assert.equal(await page.locator("#maskList .chip").count(), 0);
  await page.click("#undoButton");
  assert.equal(await page.locator("#maskList .chip").count(), 1);
  assert.deepEqual(errors, []);
  await context.close();
});

test("desktop: undo and redo with the buttons and keyboard shortcuts", async () => {
  const { context, page, errors } = await openEditor(DESKTOP);
  const exposure = page.locator('#panel-light .control-row[data-control="exposure"]');
  const shown = () => exposure.locator(".value-display").textContent();
  assert.equal(await page.isDisabled("#undoButton"), true);

  await exposure.locator(".slider").fill("1");
  await exposure.locator(".slider").fill("2");
  assert.equal(await shown(), "+2.00 EV");
  assert.equal(await page.isEnabled("#undoButton"), true);

  await page.click("#undoButton");
  assert.equal(await shown(), "+1.00 EV");
  await page.click("#redoButton");
  assert.equal(await shown(), "+2.00 EV");

  // Keyboard shortcuts work when focus is not in a text box.
  await page.locator("body").click({ position: { x: 5, y: 5 } });
  await page.keyboard.press("Control+z");
  await page.keyboard.press("Control+z");
  assert.equal(await shown(), "0.00 EV");
  assert.equal(await page.isDisabled("#undoButton"), true);
  await page.keyboard.press("Control+y");
  assert.equal(await shown(), "+1.00 EV");

  // A box in the Inspect tab can become a mask.
  await page.click("#tab-inspect");
  await page.click("#regionSelect");
  const box = await stageBox(page);
  await page.mouse.move(box.x + box.width * 0.2, box.y + box.height * 0.2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.6, { steps: 5 });
  await page.mouse.up();
  await page.click("#regionToMask");
  assert.equal(await page.isVisible("#panel-masks"), true);
  assert.equal(await page.textContent("#maskList .chip"), "Rectangle 1");
  assert.deepEqual(errors, []);
  await context.close();
});

test("phone: draw an analysis box with a finger in the Inspect tab", async () => {
  const { context, page, errors } = await openEditor(PHONE);
  await page.click("#tab-inspect");
  await page.click("#regionSelect");
  assert.equal(await page.isVisible("#modeBanner"), true);
  const box = await stageBox(page);
  await touchGesture(page, dragSteps([box.x + box.width * 0.2, box.y + box.height * 0.2],
    [box.x + box.width * 0.6, box.y + box.height * 0.7]));
  assert.match(await page.textContent("#regionReadout"), /X: \d+ +Y: \d+ +W: \d+ +H: \d+/);
  assert.equal(await page.isEnabled("#regionExport"), true);
  assert.equal(await page.isVisible("#modeBanner"), false);
  assert.equal(await splitValue(page), 50);
  assert.deepEqual(errors, []);
  await context.close();
});

/* ---------------------------------------------------------------------- */
/* Desktop                                                                 */
/* ---------------------------------------------------------------------- */

test("desktop: sidebar lists every slider and the mouse moves the divider", async () => {
  const { context, page, errors } = await openEditor(DESKTOP);
  assert.equal(await page.locator("#panel-light .control-row:visible").count(), 6);
  assert.equal(await page.isVisible("#panel-light .chip-row"), false);

  const box = await stageBox(page);
  const y = box.y + box.height / 2;
  await page.mouse.move(box.x + box.width / 2, y);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.7, y, { steps: 6 });
  await page.mouse.up();
  const value = await splitValue(page);
  assert.ok(Math.abs(value - 70) <= 2, "divider at " + value + "%");

  // The divider is also keyboard accessible.
  await page.focus("#splitHandle");
  await page.keyboard.press("Home");
  assert.equal(await splitValue(page), 0);
  assert.deepEqual(errors, []);
  await context.close();
});

test("desktop: before/after buttons and Ctrl + wheel zoom", async () => {
  const { context, page } = await openEditor(DESKTOP);
  await page.click('[data-compare="before"]');
  assert.equal(await page.getAttribute("#stage", "data-compare"), "before");
  assert.equal(await page.isVisible("#splitLine"), false);
  await page.click('[data-compare="split"]');

  const box = await stageBox(page);
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.keyboard.down("Control");
  await page.mouse.wheel(0, -400);
  await page.keyboard.up("Control");
  assert.match(await page.textContent("#zoomReadout"), /^\d+%$/);
  await context.close();
});

test("desktop: menu opens, closes with Escape, and export saves a PNG", async () => {
  const { context, page, errors } = await openEditor(DESKTOP);
  // The header and menu show the version from version.js.
  assert.equal(await page.textContent("#appVersion"), "Web " + APP_VERSION);
  await page.click("#menuButton");
  assert.equal(await page.isVisible("#appMenu"), true);
  assert.equal(await page.textContent("#menuVersion"), "PicVidFix Web " + APP_VERSION);
  await page.keyboard.press("Escape");
  assert.equal(await page.isVisible("#appMenu"), false);

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.click("#downloadButton")
  ]);
  assert.equal(download.suggestedFilename(), "PicVidFix_sample_picvidfix.png");
  assert.deepEqual(errors, []);
  await context.close();
});

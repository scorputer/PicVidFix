/**
 * "Contract" tests between index.html and the JavaScript modules.
 *
 * These read the source files as text (no browser needed) and catch
 * mistakes that would otherwise only show up as a broken page, such as
 * renaming an element id in the HTML but not in app.js.
 * Run with:  cd web && npm test
 */
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { PANELS } from "../panel-config.js";
import { ICONS } from "../controls-ui.js";

const webRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const read = (name) => readFileSync(resolve(webRoot, name), "utf8");
const html = read("index.html");
const app = read("app.js");
const css = read("styles.css");

/** All id="..." values in the HTML. */
const htmlIds = new Set([...html.matchAll(/\bid="([^"]+)"/g)].map((match) => match[1]));

test("every element app.js looks up with $(\"id\") exists in index.html", () => {
  const used = [...app.matchAll(/\$\("([^"]+)"\)/g)].map((match) => match[1]);
  assert.ok(used.length > 30, "expected app.js to look up many elements");
  const missing = used.filter((id) => !htmlIds.has(id));
  assert.deepEqual(missing, [], "missing ids: " + missing.join(", "));
});

test("index.html has no duplicate ids", () => {
  const all = [...html.matchAll(/\bid="([^"]+)"/g)].map((match) => match[1]);
  const duplicates = all.filter((id, index) => all.indexOf(id) !== index);
  assert.deepEqual(duplicates, []);
});

test("each panel has a section with chip and slider placeholders", () => {
  for (const panel of PANELS) {
    const id = "panel-" + panel.id;
    assert.ok(htmlIds.has(id), "missing <section id=\"" + id + "\">");
    const section = html.slice(html.indexOf('id="' + id + '"'));
    const end = section.indexOf("</section>");
    const body = section.slice(0, end);
    if (panel.controls.length > 0) {
      assert.match(body, /data-chips/, id + " needs a chip row");
      assert.match(body, /data-controls/, id + " needs a control list");
    }
  }
});

test("every panel icon has an SVG drawing", () => {
  for (const panel of PANELS) {
    assert.ok(ICONS[panel.icon], "no icon named " + panel.icon);
  }
});

test("the page is set up for phones", () => {
  assert.match(html, /name="viewport"[^>]*width=device-width/);
  assert.match(html, /viewport-fit=cover/, "needed for notched phones");
  // The photo viewer must take over touch gestures (pinch, divider drag).
  assert.match(css, /\.viewport\s*\{[^}]*touch-action:\s*none/);
  // A wide-screen layout exists in addition to the phone layout.
  assert.match(css, /@media \(min-width: 900px\)/);
  // Comfortable minimum touch target size.
  assert.match(css, /--tap:\s*44px/);
});

test("the welcome screen keeps the PicVidFix tagline", () => {
  assert.match(html, /<h1>Restore your <em>memory!<\/em><\/h1>/);
});

test("the before/after divider is keyboard accessible", () => {
  assert.match(html, /id="splitHandle"[^>]*role="slider"/s);
  assert.match(html, /id="splitHandle"[^>]*tabindex="0"/s);
});

test("no script uploads data or loads code from other websites", () => {
  const scripts = readdirSync(webRoot).filter((name) => name.endsWith(".js"));
  for (const name of scripts) {
    const source = read(name);
    assert.doesNotMatch(source, /\bfetch\s*\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource/,
      name + " must not make network requests");
    assert.doesNotMatch(source, /import\s[^;]*from\s*["']https?:/, name + " must not import remote code");
  }
  // The HTML may link to GitHub, but must not load remote scripts or styles.
  assert.doesNotMatch(html, /<script[^>]+src="https?:/);
  assert.doesNotMatch(html, /<link[^>]+href="https?:/);
});

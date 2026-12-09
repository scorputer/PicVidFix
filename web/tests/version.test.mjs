/**
 * Tests that keep the version number consistent everywhere it appears.
 *
 * The version lives in web/version.js. If you change it, these tests point
 * out every other file that still shows the old number.
 * Run with:  cd web && npm test
 */
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { APP_VERSION, isValidVersion, versionLabel } from "../version.js";

const webRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const read = (path) => readFileSync(resolve(webRoot, path), "utf8");

test("APP_VERSION is a MAJOR.MINOR.PATCH version", () => {
  assert.ok(isValidVersion(APP_VERSION), APP_VERSION);
});

test("isValidVersion accepts semantic versions and rejects others", () => {
  for (const good of ["0.4.1", "1.0.0", "10.20.30"]) assert.equal(isValidVersion(good), true, good);
  for (const bad of ["0.4", "v0.4.1", "0.04.1", "1.0.0-beta", "", undefined]) {
    assert.equal(isValidVersion(bad), false, String(bad));
  }
});

test("versionLabel formats the header text", () => {
  assert.equal(versionLabel("1.2.3"), "Web 1.2.3");
  assert.equal(versionLabel(), "Web " + APP_VERSION);
});

test("package.json has the same version", () => {
  assert.equal(JSON.parse(read("package.json")).version, APP_VERSION);
});

test("index.html fallback text shows the same version", () => {
  // app.js overwrites this text at start-up; the fallback is what people
  // see if JavaScript fails, so it should still be correct.
  const html = read("index.html");
  const match = html.match(/id="appVersion"[^>]*>([^<]*)</);
  assert.ok(match, 'index.html needs an element with id="appVersion"');
  assert.equal(match[1], versionLabel());
});

test("the web README title shows the same version", () => {
  assert.match(read("README.md"), new RegExp("^# PicVidFix Web v" + APP_VERSION.replaceAll(".", "\\.") + "\\n"));
});

test("the root README edition table shows the same version", () => {
  assert.ok(read("../README.md").includes("| **Web v" + APP_VERSION + "** |"),
    "update the Web row of the table in the root README.md");
});

test("the newest web entry in CHANGELOG.md is for this version", () => {
  const changelog = read("../CHANGELOG.md");
  // Headings look like "## Web v0.4.1: short description".
  const newest = changelog.match(/^## Web v(\d+\.\d+\.\d+)/m);
  assert.ok(newest, "CHANGELOG.md needs a '## Web vX.Y.Z' heading");
  assert.equal(newest[1], APP_VERSION,
    "add a '## Web v" + APP_VERSION + "' entry above the older web entries");
});

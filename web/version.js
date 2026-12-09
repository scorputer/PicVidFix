/**
 * PicVidFix Web: the single source of truth for the app's version number.
 *
 * HOW TO RELEASE A NEW VERSION
 * ----------------------------
 * 1. Change APP_VERSION below (see "Choosing a number").
 * 2. Run `npm test` in web/. The tests in tests/version.test.mjs list every
 *    other place that must match: package.json, the fallback text in
 *    index.html, the web README title, the root README table and a new
 *    "## Web vX.Y.Z" heading at the top of CHANGELOG.md.
 * 3. Fix whatever the tests report, then commit.
 *
 * CHOOSING A NUMBER (Semantic Versioning, https://semver.org)
 * -----------------------------------------------------------
 * Versions look like MAJOR.MINOR.PATCH, for example 0.4.1.
 *   PATCH  bug fixes and small polish             0.4.1 -> 0.4.2
 *   MINOR  new features, nothing removed          0.4.2 -> 0.5.0
 *   MAJOR  changes that break saved presets etc.  0.9.0 -> 1.0.0
 * A leading 0 means the project is still in early development.
 *
 * app.js writes this version into the page header and the ⋯ menu, so the
 * number people see always matches the code they are running.
 */

export const APP_VERSION = "0.4.1";

/** Matches MAJOR.MINOR.PATCH with no leading zeros, e.g. "0.4.1". */
const SEMVER = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/;

/**
 * Is this text a plain MAJOR.MINOR.PATCH version?
 * @param {string} version
 * @returns {boolean}
 */
export function isValidVersion(version) {
  return typeof version === "string" && SEMVER.test(version);
}

/**
 * The label shown in the page header, for example "Web 0.4.1".
 * @param {string} [version] Defaults to APP_VERSION.
 * @returns {string}
 */
export function versionLabel(version = APP_VERSION) {
  return "Web " + version;
}

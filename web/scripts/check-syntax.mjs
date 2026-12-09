/**
 * Syntax-check every JavaScript file in web/ with `node --check`.
 *
 * Listing files automatically means a new module can never be forgotten
 * (the previous script named each file by hand). Run: npm run check
 */
import { readdirSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const webRoot = join(dirname(fileURLToPath(import.meta.url)), "..");
const files = readdirSync(webRoot).filter((name) => name.endsWith(".js")).sort();

let failed = false;
for (const file of files) {
  try {
    execFileSync(process.execPath, ["--check", join(webRoot, file)], { stdio: "pipe" });
    console.log("ok   " + file);
  } catch (error) {
    failed = true;
    console.error("FAIL " + file + "\n" + error.stderr.toString());
  }
}
if (failed) process.exit(1);
console.log("\nAll " + files.length + " files passed the syntax check.");

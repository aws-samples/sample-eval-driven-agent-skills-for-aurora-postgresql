// The production dependency audit CI runs (`npm run audit:prod`). A high or critical advisory
// fails it unless ACCEPTED names it with the reason and the exit condition (the maintainer's
// version rules, 3 November 2026: an advisory that cannot be fixed yet is ignored in CI only with
// its ID, the reason and the exit condition beside the ignore). An accepted advisory the audit no
// longer reports also fails, so the entry is removed once the fix is in the lockfile.
import { spawnSync } from "node:child_process";
import { pathToFileURL } from "node:url";

/** @type {{ id: string, name: string, reason: string, exit: string }[]} */
export const ACCEPTED = [];

const SEVERE = new Set(["high", "critical"]);
const ADVISORY_ID = /^GHSA(-[23456789cfghjmpqrvwx]{4}){3}$/;

/**
 * The high and critical advisories in an `npm audit --json` report.
 *
 * @param {object} report The parsed report.
 * @returns {Map<string, string>} Each advisory's GHSA ID with the package it names.
 */
export function severeAdvisories(report) {
  if (!report || typeof report.vulnerabilities !== "object" || report.vulnerabilities === null) {
    throw new Error(`npm audit gave no vulnerabilities object: ${JSON.stringify(report?.error)}`);
  }
  const found = new Map();
  for (const entry of Object.values(report.vulnerabilities)) {
    for (const via of entry.via ?? []) {
      if (typeof via !== "object" || !SEVERE.has(via.severity)) continue;
      const id = String(via.url ?? "")
        .split("/")
        .pop();
      if (!ADVISORY_ID.test(id)) throw new Error(`An advisory has no GHSA URL: ${via.url}`);
      found.set(id, via.name);
    }
  }
  return found;
}

/**
 * Compare a report's severe advisories with the accepted ones.
 *
 * @param {object} report The parsed `npm audit --json` report.
 * @param {typeof ACCEPTED} accepted The advisories CI accepts.
 * @returns {{unanswered: string[], stale: string[], accepted: string[]}} IDs by outcome.
 */
export function verdict(report, accepted = ACCEPTED) {
  const found = severeAdvisories(report);
  const known = new Set(accepted.map(({ id }) => id));
  return {
    unanswered: [...found.keys()].filter((id) => !known.has(id)).sort(),
    stale: [...known].filter((id) => !found.has(id)).sort(),
    accepted: [...known].filter((id) => found.has(id)).sort(),
  };
}

function main() {
  const audit = spawnSync("npm", ["audit", "--omit=dev", "--json"], { encoding: "utf8" });
  if (audit.error) throw audit.error;
  const report = JSON.parse(audit.stdout);
  const { unanswered, stale, accepted } = verdict(report);
  for (const id of accepted) {
    const { name, exit } = ACCEPTED.find((entry) => entry.id === id);
    console.log(`accepted ${id} (${name}) until: ${exit}`);
  }
  for (const id of unanswered) {
    console.error(`FAIL ${id}: a high or critical advisory in a production dependency.`);
  }
  for (const id of stale) {
    console.error(`FAIL ${id}: accepted but no longer reported; remove it from ACCEPTED.`);
  }
  if (unanswered.length || stale.length) {
    console.error("Run `npm audit --omit=dev` for the dependency paths.");
    process.exit(1);
  }
  console.log("Production audit: no unanswered high or critical advisory.");
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) main();

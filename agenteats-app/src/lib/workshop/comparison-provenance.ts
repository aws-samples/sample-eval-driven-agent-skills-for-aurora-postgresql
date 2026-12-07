/* Whether a comparison file is the comparison this workshop kept for the participant.
 *
 * A downloaded comparison is plain JSON, so an edited copy parses as cleanly as the original.
 * The backend keeps each participant's comparisons; the app sends it the SHA-256 of the file's
 * canonical JSON, computed here from the file's own content, and the backend compares that
 * with the canonical digest of its retained report. A checksum or hash the file carries about
 * itself is never read. The canonical form is the one `live_comparison.canonical_json` writes. */

const VERIFY_PATH = "/api/workshop/agenteats/agent/comparisons/verify";
const COMPARISON_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

/** The value as canonical JSON: sorted keys, no whitespace, whole numbers without a fraction
 * and other numbers fixed to six decimals with trailing zeros trimmed. */
export function canonicalJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(",")}]`;
  if (typeof value === "number") {
    if (Number.isInteger(value)) return String(value);
    return value.toFixed(6).replace(/0+$/, "").replace(/\.$/, "");
  }
  if (value !== null && typeof value === "object") {
    const members = Object.keys(value).sort();
    const record = value as Record<string, unknown>;
    return `{${members.map((key) => `${JSON.stringify(key)}:${canonicalJson(record[key])}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

/** The SHA-256 of a report's canonical JSON, in lowercase hexadecimal. */
export async function reportDigest(report: unknown): Promise<string> {
  const bytes = new TextEncoder().encode(canonicalJson(report));
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

export const UNVERIFIED_REASONS = {
  unnamed:
    "The file does not name a comparison, so it cannot be matched to one this workshop kept for you.",
  mismatch:
    "It does not match any comparison this workshop kept for you. It was edited, or it belongs to another participant or another workshop environment.",
  unavailable: "The retained comparison could not be checked right now.",
} as const;

/** What an unverified file may and may not do, shown beside its label. */
export const UNVERIFIED_EXPLANATION =
  "This file is shown for reading only. It does not mark 3 Evaluate done, does not fill Your executed recovery and does not count toward finishing the lab. To get a result that counts, reopen one of your retained comparisons or run a new one.";

/** A verified file carries the backend's retained report, never the file's own content. */
export type FileCheck =
  { state: "verified"; retained: unknown } | { state: "unverified"; reason: string };

const RETAINED_PATH = "/api/workshop/agenteats/agent/comparisons";

/** Checks a parsed comparison file against the participant's retained comparison of the same
 * ID. Every failure to check is unverified, never verified. */
export async function checkImportedFile(
  file: unknown,
  fetchImpl: typeof fetch = fetch,
): Promise<FileCheck> {
  const id = (file as { comparison_id?: unknown } | null)?.comparison_id;
  if (typeof id !== "string" || !COMPARISON_ID.test(id))
    return { state: "unverified", reason: UNVERIFIED_REASONS.unnamed };
  try {
    const response = await fetchImpl(VERIFY_PATH, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ comparison_id: id, sha256: await reportDigest(file) }),
      signal: AbortSignal.timeout(15000),
    });
    if (!response.ok) return { state: "unverified", reason: UNVERIFIED_REASONS.unavailable };
    const answer = await response.json();
    if (answer?.verified === true) {
      const kept = await fetchImpl(`${RETAINED_PATH}/${id}`, {
        signal: AbortSignal.timeout(15000),
      });
      const job = kept.ok ? await kept.json() : null;
      if (job?.report) return { state: "verified", retained: job.report };
      return { state: "unverified", reason: UNVERIFIED_REASONS.unavailable };
    }
    if (answer?.verified === false)
      return { state: "unverified", reason: UNVERIFIED_REASONS.mismatch };
  } catch {
    /* An unreachable backend verifies nothing. */
  }
  return { state: "unverified", reason: UNVERIFIED_REASONS.unavailable };
}

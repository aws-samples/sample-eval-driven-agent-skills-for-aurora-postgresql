import type { KitBody } from "./lab-records";

/** The day each lab is named by on the participant's screens (Sunday's lab id is `superbowl`). */
const KIT_DAY: Record<KitBody["lab"], string> = {
  midweek: "midweek",
  friday: "friday",
  superbowl: "sunday",
};

/** The name the browser saves the kit under, such as `agent-testing-kit-midweek.zip`. The host
 * keeps `agent-testing-kit-<id>.zip` in the lab folder; a download folder holds one kit per lab. */
export function kitDownloadName(lab: KitBody["lab"]): string {
  return `agent-testing-kit-${KIT_DAY[lab]}.zip`;
}

/** The testing kit's bytes from the host's base64, only when they match the SHA-256 and
 * length the host computed: a kit that changed on the way is never saved. It is named for its
 * lab, not the host's file name. */
export async function kitFile(
  body: KitBody,
): Promise<{ name: string; bytes: Uint8Array<ArrayBuffer> } | null> {
  let bytes: Uint8Array<ArrayBuffer>;
  try {
    bytes = Uint8Array.from(atob(body.zip_base64), (character) => character.charCodeAt(0));
  } catch {
    return null;
  }
  if (bytes.length !== body.bytes) return null;
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  const hex = [...digest].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  return hex === body.sha256 ? { name: kitDownloadName(body.lab), bytes } : null;
}

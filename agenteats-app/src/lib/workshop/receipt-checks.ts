import file from "../../../../workshop/labs/receipt-checks.json" with { type: "json" };

/* A plain label for each check a lane's `finish` writes into the receipt, per lab: the same
 * check ID can prove a different thing in each lab. `workshop/labs/receipt-checks.json` holds
 * them for the app and for the terminal `finish` report. The ID stays beside the label because
 * the receipt JSON, the CLI and the testing kit use it. A check with no label shows its ID. */

const LABS: Readonly<Record<string, Readonly<Record<string, string>>>> = file.labs;

/** The plain label for a check ID in a lab's receipt, or null when the check has none. */
export function receiptCheckLabel(lab: string, id: string): string | null {
  const labels = Object.hasOwn(LABS, lab) ? LABS[lab] : {};
  return Object.hasOwn(labels, id) ? labels[id] : null;
}

/** A check as one phrase in a sentence: "Label (id)", or the ID alone. */
export function receiptCheckText(lab: string, id: string): string {
  const label = receiptCheckLabel(lab, id);
  return label ? `${label} (${id})` : id;
}

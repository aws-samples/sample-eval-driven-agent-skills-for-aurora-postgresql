import { helperNotes } from "@/lib/workshop/recovery-todos";

/** One plain line for each workshop helper a choice calls, so `checkout_proof(...)` says what it
 * checks before the participant picks it. Nothing when no choice calls one. */
export function HelperNotes({ options }: { options: readonly { code: string }[] }) {
  const notes = helperNotes(options);
  if (!notes.length) return null;
  return (
    <ul data-helper-notes className="grid gap-1 text-sm text-ink-2">
      {notes.map(([name, note]) => (
        <li key={name}>
          <code className="font-mono text-xs">{name}</code> {note}
        </li>
      ))}
    </ul>
  );
}

import { useState } from "react";
import type { DidYouKnow } from "@/lib/workshop/did-you-know";

const FACT_HIDDEN_KEY = "agenteats-did-you-know-hidden";

function readFactHidden(): boolean {
  try {
    return window.localStorage.getItem(FACT_HIDDEN_KEY) === "1";
  } catch {
    return false;
  }
}

function writeFactHidden(hidden: boolean): void {
  try {
    if (hidden) window.localStorage.setItem(FACT_HIDDEN_KEY, "1");
    else window.localStorage.removeItem(FACT_HIDDEN_KEY);
  } catch {
    /* The card shows again next visit; nothing else depends on it. */
  }
}

const FRAME = "col-start-1 row-start-1 flex flex-col gap-0.5 rounded-xl border px-3 py-2";

/** The card's contents: the label with its Hide or Show button, then the fact with its source
 * link. The live card and each held copy render this same markup, so a held copy is as tall as
 * the live card by construction. Only the fact's words are keyed, so a new fact fades in while
 * the button and the link keep the keyboard focus a participant may have on them. */
function Face({
  fact,
  hidden,
  onToggle,
}: {
  fact: DidYouKnow;
  hidden: boolean;
  onToggle: () => void;
}) {
  return (
    <>
      <div className="flex items-center justify-between gap-3">
        <p className="text-xs font-semibold text-ink-2">Did you know?</p>
        <button
          type="button"
          aria-expanded={!hidden}
          onClick={onToggle}
          className="inline-flex min-h-6 items-center rounded-sm text-xs text-ink-2 underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        >
          {hidden ? "Show" : "Hide"}
        </button>
      </div>
      {hidden ? null : (
        <p data-did-you-know-text className="text-sm leading-relaxed text-ink">
          <span key={fact.text} className="did-you-know-in">
            {fact.text}
          </span>{" "}
          <a
            href={fact.sourceUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="text-xs text-ink-2 underline"
          >
            Read the source (opens a new tab)
          </a>
        </p>
      )}
    </>
  );
}

/** A quiet fact about the incident's mechanism for the minutes of a wait: the live Trace's and
 * Start incident's. A plain region, not a live one: it is never announced. A new fact fades in
 * (its words only; reduced motion shows it at once), and the participant can fold the card to its
 * label, which the browser remembers. `reserve` lists the facts the card may show: a hidden copy
 * of each, made from the card's own markup, holds the room the tallest needs, folded or not, so
 * a change of fact or a fold never moves what is under the card. A fold that is wider than the
 * facts' tallest copy at another width is not held: the copies measure at the card's own width. */
export function DidYouKnowCard({
  fact,
  reserve = [],
}: {
  fact: DidYouKnow | null;
  reserve?: readonly DidYouKnow[];
}) {
  const [hidden, setHidden] = useState(readFactHidden);
  if (!fact) return null;
  const toggle = () => {
    writeFactHidden(!hidden);
    setHidden(!hidden);
  };
  return (
    <div className="grid" data-did-you-know-room={reserve.length}>
      {reserve.map((held) => (
        <div
          key={held.text}
          aria-hidden="true"
          data-did-you-know-held
          className={`${FRAME} invisible border-transparent`}
        >
          <Face fact={held} hidden={false} onToggle={() => undefined} />
        </div>
      ))}
      <aside
        data-did-you-know
        aria-label="Did you know?"
        className={`${FRAME} self-start border-line`}
      >
        <Face fact={fact} hidden={hidden} onToggle={toggle} />
      </aside>
    </div>
  );
}

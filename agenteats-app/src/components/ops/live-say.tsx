import { usePublishLiveLine, type LiveClock } from "@/lib/workshop/live-rows";

/** Says `text`, after `clock` when it has one, on a card's live row while it is mounted and set
 * (`usePublishLiveLine`). It draws nothing, so a list can say one line for each of its items. */
export function LiveSay({
  card,
  source,
  text,
  clock = null,
}: {
  card: string;
  source: string;
  text: string | null;
  clock?: LiveClock | null;
}) {
  usePublishLiveLine(card, source, text, clock);
  return null;
}

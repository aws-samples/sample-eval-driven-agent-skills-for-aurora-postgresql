/** The one mark for something running now: a small round dot in a muted action orange that
 * breathes, and rests under reduced motion. It never shrinks beside long text, and its colour
 * comes from `.live-dot` in `styles.css`, so it is never read as a filled action. `className`
 * places it, such as `mt-1.5` to centre it on a 20 px line; `large` draws it at a legend's 16 px,
 * as Lab 101's Read the dots shows it beside the other marks. */
export function LiveDot({
  className = "",
  large = false,
}: {
  className?: string;
  large?: boolean;
}) {
  return (
    <span
      aria-hidden="true"
      data-live-dot
      className={`live-dot inline-block ${large ? "size-4" : "size-2"} shrink-0 rounded-full ${className}`}
    />
  );
}

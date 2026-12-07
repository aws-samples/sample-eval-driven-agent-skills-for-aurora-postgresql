/** A moment as the receipt lines show it: "Nov 8, 12:54 PM", in the browser's time zone and in a
 * fixed English format, so it reads the same on every participant's machine (a bare
 * `toLocaleString()` gave "11/8/2026, 12:54:56 PM" or a day-first date by locale). `zone` is for
 * tests. An unreadable time comes back as given. */
export function formatMoment(iso: string, zone?: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZone: zone,
  }).format(date);
}

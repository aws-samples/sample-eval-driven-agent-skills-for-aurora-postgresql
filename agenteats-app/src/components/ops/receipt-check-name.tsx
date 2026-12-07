import { receiptCheckLabel } from "@/lib/workshop/receipt-checks";

/** A receipt check led by its plain label, with its ID under it in small muted mono; the ID
 * alone when the check has no label. */
export function ReceiptCheckName({
  lab,
  id,
  className,
  plain = false,
}: {
  lab: string;
  id: string;
  className?: string;
  /** Show the label in the surrounding weight and the ID after it on the same line. */
  plain?: boolean;
}) {
  const label = receiptCheckLabel(lab, id);
  if (!label) {
    return <code className={`min-w-0 break-words ${className ?? ""}`}>{id}</code>;
  }
  if (plain) {
    return (
      <span className={`min-w-0 break-words ${className ?? ""}`} data-check-name={id}>
        {label} <code className="break-words font-mono text-xs font-normal text-ink-2">{id}</code>
      </span>
    );
  }
  return (
    <span className={`min-w-0 break-words ${className ?? ""}`} data-check-name={id}>
      <span className="font-semibold">{label}</span>
      <code className="mt-0.5 block break-words font-mono text-xs font-normal text-ink-2">
        {id}
      </code>
    </span>
  );
}

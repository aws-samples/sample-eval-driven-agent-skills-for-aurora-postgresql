import { Link } from "@tanstack/react-router";
import { ArrowRight } from "lucide-react";
import { ACTION } from "@/components/ops/control-styles";
import { useIncidentLabLabel } from "@/lib/workshop/lab-visit";
import { useStorefrontLab } from "@/lib/workshop/use-storefront-lab";
import { useWorkshopSteps } from "@/lib/workshop-steps";

/** Always available, including empty bags and unavailable trackers. No order is required. */
export function ReturnToLab({
  orderOnly = false,
  "data-tour": tour,
}: {
  orderOnly?: boolean;
  /** The tour stop that rings this link. */
  "data-tour"?: string;
}) {
  const lab = useStorefrontLab(orderOnly);
  const linkText = useIncidentLabLabel();
  const content = (
    <>
      {linkText}
      <ArrowRight size={16} aria-hidden="true" />
    </>
  );
  return lab ? (
    <Link
      to="/lab/$eventId"
      params={{ eventId: lab }}
      className={ACTION}
      data-return-to-lab
      data-tour={tour}
    >
      {content}
    </Link>
  ) : (
    <Link to="/lab" className={ACTION} data-return-to-lab data-tour={tour}>
      {content}
    </Link>
  );
}

/** A page's own way back, shown only while the workshop strip, which carries the same link, is
 *  hidden, so the page names it once. */
export function PageReturnToLab({ orderOnly = false }: { orderOnly?: boolean }) {
  const stripHidden = useWorkshopSteps((s) => s.hidden);
  return stripHidden ? <ReturnToLab orderOnly={orderOnly} /> : null;
}

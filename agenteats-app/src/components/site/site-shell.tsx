import { useEffect, type ReactNode } from "react";
import { Link, useRouterState } from "@tanstack/react-router";
import { ShoppingBag } from "lucide-react";
import { cartCount, cartTotal, useCart } from "@/lib/cart";
import { formatPrice } from "@/lib/catalog";
import { fetchLatestOrder } from "@/lib/workshop/storefront-live";
import { OrderBand } from "./order-band";
import { SiteFooter } from "./site-footer";
import { SiteHeader } from "./site-header";
import { LabHealthBand } from "./lab-health-band";
import { OrderNotice } from "./order-notice";
import { StoreGuide } from "./store-guide";
import { WorkshopStrip } from "./workshop-strip";

/* The bag and the tracker show the order themselves; every other page carries the band. */
const PAGES_WITHOUT_BAND = new Set(["/cart", "/track"]);

export function SiteShell({ children }: { children: ReactNode }) {
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const lines = useCart((s) => s.lines);
  const promo = useCart((s) => s.promo);
  const count = cartCount(lines);
  const total = cartTotal(lines, promo);
  const order = useCart((s) => s.order);
  const newOrderDraft = useCart((s) => s.newOrderDraft);
  const orderHydration = useCart((s) => s.orderHydration);
  const setOrder = useCart((s) => s.setOrder);
  const setOrderHydration = useCart((s) => s.setOrderHydration);
  const bagBar = count > 0 && pathname !== "/cart";

  useEffect(() => {
    if (order || orderHydration.state !== "loading") return;
    let active = true;
    void fetchLatestOrder().then((outcome) => {
      if (!active) return;
      if (outcome.state === "unavailable") {
        setOrderHydration({ state: "unavailable", reason: outcome.reason });
      } else if (outcome.value) {
        setOrder(outcome.value);
      } else {
        setOrderHydration({ state: "empty" });
      }
    });
    return () => {
      active = false;
    };
  }, [order, orderHydration.state, setOrder, setOrderHydration]);

  return (
    <div className="flex min-h-dvh flex-col bg-canvas text-ink">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-3 focus:z-50 focus:rounded-pill focus:bg-raised focus:px-4 focus:py-3"
      >
        Skip to main content
      </a>
      <SiteHeader />
      <WorkshopStrip />
      <OrderNotice />
      <StoreGuide />
      <LabHealthBand />
      <main id="main-content" tabIndex={-1} className={bagBar ? "flex-1 pb-24 lg:pb-0" : "flex-1"}>
        {order && !newOrderDraft && !PAGES_WITHOUT_BAND.has(pathname) ? (
          <OrderBand order={order} />
        ) : null}
        {children}
      </main>
      {bagBar ? (
        <nav
          aria-label="Bag"
          className="fixed inset-x-0 bottom-0 z-20 border-t border-line bg-bar p-3 backdrop-blur-xl backdrop-saturate-150 lg:hidden"
        >
          <Link
            to="/cart"
            className="flex h-12 items-center justify-between rounded-pill bg-ink px-5 text-sm font-medium text-canvas"
          >
            <span className="inline-flex items-center gap-2">
              <ShoppingBag className="size-4" aria-hidden />
              {count} in bag
            </span>
            <span className="tabular">{formatPrice(total)}</span>
          </Link>
        </nav>
      ) : null}
      <SiteFooter />
    </div>
  );
}

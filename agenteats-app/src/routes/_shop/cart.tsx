import { useEffect, useRef, useState, type FormEvent } from "react";
import { createFileRoute, Link } from "@tanstack/react-router";
import { Minus, Plus, Trash2 } from "lucide-react";
import { FoodPicture } from "@/components/site/food-picture";
import { PageReturnToLab } from "@/components/site/return-to-lab";
import {
  ConfirmedMark,
  LiveCheckoutButton,
  LiveCheckoutProblem,
  OrderConfirmation,
} from "@/components/site/live-checkout";
import { noticeFor, useOrderNotice } from "@/lib/workshop/order-notice";
import { useLiveCheckout, type Phase } from "@/lib/workshop/use-live-checkout";
import { cartSubtotal, cartTotal, useCart } from "@/lib/cart";
import { dishById, formatPrice, kitchenById } from "@/lib/catalog";
import { discountFor, FEATURED_PROMO, promoByCode } from "@/lib/promos";
import { TONE } from "@/lib/status-tone";

export const Route = createFileRoute("/_shop/cart")({
  head: () => ({ meta: [{ title: "Your bag · AgentEats" }] }),
  component: CartPage,
});

function CartPage() {
  const lines = useCart((s) => s.lines);
  const recordOrder = useCart((s) => s.recordOrder);
  const address = useCart((s) => s.address);
  const promo = useCart((s) => s.promo);
  const order = useCart((s) => s.order);
  const { phase, place: placeLive } = useLiveCheckout();
  const confirmed = phase.kind === "done" && phase.result.succeeded ? phase.result : null;
  const heading = useRef<HTMLHeadingElement>(null);
  const showNotice = useOrderNotice((s) => s.show);

  /* The participant's own order ending is announced beside the workshop strip, from what the
     checkout returned. */
  useEffect(() => {
    const notice = noticeFor(phase);
    if (notice) showNotice(notice);
  }, [phase, showNotice]);

  /* Placing an order replaces the bag with its confirmation. Focus moves to the new heading so
     a keyboard or screen reader lands on it, the status line below announces it, and the tab
     title says it too. */
  useEffect(() => {
    if (!confirmed) return;
    heading.current?.focus();
    document.title = "Order confirmed · AgentEats";
  }, [confirmed]);

  /** Persist this exact bag to Aurora. A failed or unavailable checkout leaves it intact. */
  async function checkout() {
    if (lines.length === 0 || !address.trim()) return;
    const request = {
      lines: lines.map((line) => ({ dish_id: line.dishId, qty: line.qty })),
      address,
      promo_code: promo,
      lead_dish_id: lines[0].dishId,
    };
    const requestId = useCart.getState().checkoutRequestId(JSON.stringify(request));
    const result = await placeLive({
      ...request,
      request_id: requestId,
    });
    if (result?.succeeded && result.order) recordOrder(result.order, requestId);
  }

  return (
    <>
      <div className="mx-auto max-w-6xl px-4 pb-16 pt-8 sm:px-6 lg:pt-12">
        <p role="status" className="sr-only">
          {confirmed ? `Order confirmed. Your order number is ${confirmed.order_reference}.` : ""}
        </p>
        {confirmed ? <ConfirmedMark /> : null}
        <div className="flex flex-wrap items-center justify-between gap-4">
          <h1
            ref={heading}
            tabIndex={-1}
            className={`text-2xl font-semibold tracking-tight sm:text-4xl ${confirmed ? "mt-5" : ""}`}
          >
            {confirmed ? "Order confirmed" : "Your bag"}
          </h1>
          <PageReturnToLab />
        </div>
        {confirmed ? (
          <OrderConfirmation result={confirmed} />
        ) : lines.length === 0 ? (
          <div className="mt-8 rounded-xl bg-tile px-6 py-12 text-center sm:py-16">
            <p className="text-xl font-semibold text-ink">Your bag is empty.</p>
            <p className="mt-2 text-base text-ink-2">Add a dish or two, then come back to order.</p>
            <Link
              to="/"
              className="mt-6 inline-flex h-12 items-center rounded-pill bg-accent px-6 text-base font-medium text-on-accent transition-colors duration-150 hover:bg-accent-strong"
            >
              Browse the menu
            </Link>
          </div>
        ) : (
          <>
            {order ? (
              <p className="mt-3 max-w-prose text-base text-ink-2">
                Your previous order {order.id} is saved. You can place another with this bag.
              </p>
            ) : null}
            <div className="mt-6 grid grid-cols-1 gap-8 lg:grid-cols-[minmax(0,1fr)_24rem] lg:items-start lg:gap-12">
              <BagLines placing={phase.kind === "placing"} />
              <aside
                aria-label="Checkout"
                className="min-w-0 rounded-xl bg-tile p-5 sm:p-6 lg:sticky lg:top-24"
              >
                <Checkout phase={phase} onPlace={checkout} />
                <LiveCheckoutProblem phase={phase} />
              </aside>
            </div>
          </>
        )}
      </div>
    </>
  );
}

function BagLines({ placing }: { placing: boolean }) {
  const lines = useCart((s) => s.lines);
  const setQty = useCart((s) => s.setQty);
  const remove = useCart((s) => s.remove);
  const promo = useCart((s) => s.promo);
  const off = discountFor(lines, promo);
  const live = promo ? promoByCode(promo) : null;

  return (
    <ul className="divide-y divide-line border-y border-line">
      {lines.map((line) => {
        const dish = dishById(line.dishId);
        if (!dish) return null;
        const kitchen = kitchenById(dish.kitchenId);
        const tagged = live?.appliesTo(dish) && off > 0;
        return (
          <li
            key={line.dishId}
            className="grid grid-cols-[8rem_minmax(0,1fr)] gap-4 py-5 sm:grid-cols-[10rem_minmax(0,1fr)_auto] sm:items-center"
          >
            <FoodPicture
              src={dish.image}
              alt=""
              sizes="160px"
              className="size-32 rounded-card object-cover sm:size-40"
            />
            <div className="min-w-0 flex-1">
              <p className="text-base font-semibold text-ink">{dish.name}</p>
              <p className="mt-0.5 text-sm text-ink-2">{kitchen?.name}</p>
              <p className="mt-2 text-base tabular">
                {tagged ? (
                  <>
                    <span className="mr-2 text-ink-2 line-through">
                      {formatPrice(dish.price * line.qty)}
                    </span>
                    <span className="font-semibold text-ink">
                      {formatPrice(dish.price * line.qty - discountFor([line], promo))}
                    </span>
                  </>
                ) : (
                  <span className="font-semibold text-ink">
                    {formatPrice(dish.price * line.qty)}
                  </span>
                )}
              </p>
            </div>
            <div className="col-span-2 flex items-center justify-end gap-1 sm:col-span-1 sm:col-start-3 sm:row-start-1">
              <button
                type="button"
                disabled={placing}
                className="grid size-11 place-items-center rounded-pill bg-tile text-ink hover:bg-line disabled:opacity-50"
                onClick={() => setQty(line.dishId, line.qty - 1)}
                aria-label={`Decrease ${dish.name} quantity`}
              >
                <Minus className="size-4" aria-hidden />
              </button>
              <span className="w-8 text-center text-base font-semibold tabular">{line.qty}</span>
              <button
                type="button"
                disabled={placing}
                className="grid size-11 place-items-center rounded-pill bg-tile text-ink hover:bg-line disabled:opacity-50"
                onClick={() => setQty(line.dishId, line.qty + 1)}
                aria-label={`Increase ${dish.name} quantity`}
              >
                <Plus className="size-4" aria-hidden />
              </button>
              <button
                type="button"
                disabled={placing}
                className="ml-1 grid size-11 place-items-center rounded-pill text-ink-2 hover:bg-tile hover:text-ink disabled:opacity-50"
                onClick={() => remove(line.dishId)}
                aria-label={`Remove ${dish.name} from bag`}
              >
                <Trash2 className="size-4" aria-hidden />
              </button>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function Checkout({ phase, onPlace }: { phase: Phase; onPlace: () => void }) {
  const placing = phase.kind === "placing";
  const lines = useCart((s) => s.lines);
  const address = useCart((s) => s.address);
  const setAddress = useCart((s) => s.setAddress);
  const promo = useCart((s) => s.promo);
  const subtotal = cartSubtotal(lines);
  const off = discountFor(lines, promo);
  const total = cartTotal(lines, promo);

  return (
    <>
      <PromoField placing={placing} />
      <div className="checkout-footer mt-4 space-y-3 border-t border-line pt-5 text-base">
        <label className="block">
          <span className="text-sm font-medium text-ink">Delivery area</span>
          <input
            value={address}
            disabled={placing}
            onChange={(event) => setAddress(event.target.value)}
            placeholder="Choose or enter a delivery area"
            className="mt-2 h-11 w-full rounded-pill bg-canvas px-4 text-base text-ink placeholder:text-ink-3 sm:text-sm"
          />
        </label>
        <p className="flex justify-between text-ink-2">
          <span>Subtotal</span>
          <span className="tabular">{formatPrice(subtotal)}</span>
        </p>
        {off > 0 ? (
          <p className="flex justify-between text-ink-2">
            <span>Promo</span>
            <span className="tabular">−{formatPrice(off)}</span>
          </p>
        ) : null}
        <p className="flex items-baseline justify-between font-semibold text-ink">
          <span>Total</span>
          <span className="text-xl tabular">{formatPrice(total)}</span>
        </p>
        <LiveCheckoutButton
          phase={phase}
          onPlace={onPlace}
          disabled={!address.trim() || lines.length === 0}
        />
        {!address.trim() ? (
          <p className="text-sm text-ink-2">Enter a delivery area to place your order.</p>
        ) : null}
      </div>
    </>
  );
}

/** A code typed by hand, or the featured one in a tap; an unknown code keeps the current one. */
function PromoField({ placing }: { placing: boolean }) {
  const promo = useCart((s) => s.promo);
  const promoError = useCart((s) => s.promoError);
  const applyPromo = useCart((s) => s.applyPromo);
  const clearPromo = useCart((s) => s.clearPromo);
  const [code, setCode] = useState("");
  const live = promo ? promoByCode(promo) : null;

  function onApply(event: FormEvent) {
    event.preventDefault();
    applyPromo(code);
  }

  return (
    <>
      <form onSubmit={onApply} className="flex gap-2">
        <input
          value={code}
          disabled={placing}
          onChange={(event) => setCode(event.target.value)}
          placeholder="Promo code"
          aria-label="Promo code"
          className="h-11 w-0 min-w-0 flex-1 rounded-pill bg-canvas px-4 text-base text-ink placeholder:text-ink-3 sm:text-sm"
        />
        <button
          type="submit"
          disabled={placing}
          className="h-11 rounded-pill bg-ink px-5 text-sm font-medium text-canvas disabled:opacity-60"
        >
          Apply
        </button>
      </form>
      {promoError ? (
        <p role="alert" className={`mt-2 text-sm ${TONE.fail.text}`}>
          {promoError}
        </p>
      ) : null}
      {live ? (
        <p role="status" className="mt-2 flex items-center justify-between gap-3 text-sm text-ink">
          <span>{live.code} applied</span>
          <button
            type="button"
            disabled={placing}
            onClick={clearPromo}
            className="min-h-11 shrink-0 px-1 text-ink-2 hover:text-ink"
          >
            Remove
          </button>
        </p>
      ) : (
        <button
          type="button"
          disabled={placing}
          onClick={() => applyPromo(FEATURED_PROMO.code)}
          className="mt-1 inline-flex min-h-11 items-center text-sm font-medium text-accent-ink hover:underline"
        >
          Apply {FEATURED_PROMO.code} for 40% off
        </button>
      )}
    </>
  );
}

import { useEffect, useId, useRef, useState } from "react";
import { Link } from "@tanstack/react-router";
import { Check, ChevronDown, ShoppingBag } from "lucide-react";
import { cartCount, useCart } from "@/lib/cart";
import { DROPS, useMenu } from "@/lib/menu";
import { HeaderSearch } from "./header-search";
import { ICON_BUTTON, PAGE } from "./page";
import { cn } from "@/lib/utils";

/** The storefront's bar: wordmark, delivery area, search, bag, and one quiet text link to the
 * Incident Lab at the upper right. Below 640 px the search sits behind an icon and the delivery
 * area takes its own row under the bar, so the sticky part stays one row high. */
export function SiteHeader() {
  const count = cartCount(useCart((s) => s.lines));
  const bag = count === 0 ? "Bag" : `Bag, ${count} ${count === 1 ? "item" : "items"}`;
  return (
    <>
      <header className="sticky top-0 z-30 border-b border-line bg-bar backdrop-blur-xl backdrop-saturate-150">
        <div className={cn(PAGE, "flex flex-wrap items-center gap-x-1 gap-y-2 py-2 sm:gap-x-3")}>
          <Link
            to="/"
            className="mr-auto inline-flex min-h-11 shrink-0 items-center rounded-sm text-xl font-semibold tracking-tight text-accent-ink sm:mr-0"
          >
            AgentEats
          </Link>
          <DeliveryArea className="hidden sm:block sm:max-w-60 lg:max-w-72" />
          <HeaderSearch />
          <Link to="/cart" aria-label={bag} title="Bag" className={ICON_BUTTON}>
            <ShoppingBag className="size-5" aria-hidden />
            {count > 0 ? (
              <span className="absolute right-0.5 top-0.5 grid min-h-5 min-w-5 place-items-center rounded-pill bg-ink px-1 text-xs font-semibold tabular text-canvas">
                {count}
              </span>
            ) : null}
          </Link>
          <Link
            to="/lab"
            className="inline-flex min-h-11 shrink-0 items-center rounded-pill px-2 text-sm font-medium whitespace-nowrap text-ink-2 transition-colors duration-150 hover:text-ink sm:px-3"
          >
            Incident Lab
          </Link>
        </div>
      </header>
      <div className="border-b border-line sm:hidden">
        <div className="px-4">
          <DeliveryArea compact />
        </div>
      </div>
    </>
  );
}

/** The delivery area: a disclosure of ordinary buttons. Escape, a click outside or tabbing
 * away closes it, and a choice returns focus to the trigger. */
function DeliveryArea({ className, compact = false }: { className?: string; compact?: boolean }) {
  const address = useCart((s) => s.address);
  const setAddress = useCart((s) => s.setAddress);
  const drop = useMenu((s) => s.drop);
  const setDrop = useMenu((s) => s.setDrop);
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const listId = useId();
  const area = address || drop || "Choose area";

  useEffect(() => {
    function onDocument(event: MouseEvent) {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", onDocument);
    return () => document.removeEventListener("mousedown", onDocument);
  }, []);

  function pick(next: (typeof DROPS)[number]) {
    setDrop(next);
    setAddress(next);
    setOpen(false);
    trigger.current?.focus();
  }

  return (
    <div
      ref={root}
      className={cn("relative min-w-0", className)}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape" && open) {
          event.preventDefault();
          setOpen(false);
          trigger.current?.focus();
        }
      }}
    >
      <button
        ref={trigger}
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        aria-controls={listId}
        aria-label={`Delivery area: ${area}`}
        className={cn(
          "inline-flex h-11 max-w-full items-center gap-1.5 text-sm text-ink",
          compact ? "w-full" : "rounded-pill bg-tile px-4",
        )}
      >
        <span className="shrink-0 text-ink-2">Deliver to</span>
        <span className="truncate font-semibold">{area}</span>
        <ChevronDown className="size-4 shrink-0 text-ink-2" aria-hidden />
      </button>
      {open ? (
        <ul
          id={listId}
          aria-label="Delivery areas"
          className="absolute left-0 top-full z-40 mt-2 w-60 rounded-card bg-raised p-1.5 shadow-lift ring-1 ring-line"
        >
          {DROPS.map((item) => (
            <li key={item}>
              <button
                type="button"
                aria-pressed={item === drop}
                onClick={() => pick(item)}
                className="flex min-h-11 w-full items-center justify-between gap-3 rounded-md px-3 py-2 text-left text-sm text-ink hover:bg-tile"
              >
                <span className={item === drop ? "font-semibold" : undefined}>{item}</span>
                {item === drop ? <Check className="size-4 shrink-0" aria-hidden /> : null}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

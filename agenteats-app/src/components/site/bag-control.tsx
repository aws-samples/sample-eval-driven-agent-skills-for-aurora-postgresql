import { useEffect, useRef } from "react";
import { Minus, Plus } from "lucide-react";
import { useCart } from "@/lib/cart";
import type { Dish } from "@/lib/catalog";
import { cn } from "@/lib/utils";

/** Add a dish, then change how many. Focus follows the control: after **Add** it lands on the
 *  stepper's increase button, and when the last one is removed it returns to **Add**, so a
 *  keyboard never drops to the top of the page.
 *
 *  On a dish card it is a small ink pill, so a grid of them never outshouts the page's one
 *  action, and on a phone it is a 44 px round button named by its label; on the dish's own
 *  page it is that action, in the action colour. */
export function BagControl({ dish, look }: { dish: Dish; look: "card" | "page" }) {
  const add = useCart((s) => s.add);
  const setQty = useCart((s) => s.setQty);
  const qty = useCart((s) => s.lines.find((line) => line.dishId === dish.id)?.qty ?? 0);
  const addButton = useRef<HTMLButtonElement>(null);
  const increaseButton = useRef<HTMLButtonElement>(null);
  const focusNext = useRef<"stepper" | "add" | null>(null);
  const page = look === "page";

  useEffect(() => {
    if (focusNext.current === "stepper" && qty > 0) increaseButton.current?.focus();
    if (focusNext.current === "add" && qty === 0) addButton.current?.focus();
    focusNext.current = null;
  }, [qty]);

  if (qty === 0) {
    return (
      <button
        ref={addButton}
        type="button"
        onClick={() => {
          focusNext.current = "stepper";
          add(dish.id);
        }}
        aria-label={page ? undefined : `Add ${dish.name} to your bag`}
        className={cn(
          "inline-flex shrink-0 items-center rounded-pill font-medium transition-transform duration-150 ease-out active:scale-[0.97] motion-reduce:transition-none",
          page
            ? "h-12 gap-2 bg-accent px-6 text-base text-on-accent hover:bg-accent-strong"
            : "h-11 min-w-11 justify-center gap-1.5 bg-ink px-3 text-sm text-canvas sm:px-4",
        )}
      >
        <Plus className="size-4" aria-hidden />
        {page ? "Add to bag" : <span className="hidden sm:inline">Add</span>}
      </button>
    );
  }
  return (
    <div
      role="group"
      aria-label={`${dish.name} in your bag`}
      className={cn(
        "inline-flex shrink-0 items-center rounded-pill",
        page ? "h-12 bg-accent text-on-accent" : "h-11 bg-ink text-canvas",
      )}
    >
      <button
        type="button"
        onClick={() => {
          if (qty === 1) focusNext.current = "add";
          setQty(dish.id, qty - 1);
        }}
        aria-label={`Decrease ${dish.name} quantity`}
        className={cn("grid place-items-center rounded-pill", page ? "size-12" : "size-11")}
      >
        <Minus className="size-4" aria-hidden />
      </button>
      <span className="min-w-6 text-center text-sm font-semibold tabular" aria-live="polite">
        {qty}
        <span className="sr-only"> in your bag</span>
      </span>
      <button
        ref={increaseButton}
        type="button"
        onClick={() => setQty(dish.id, qty + 1)}
        aria-label={`Increase ${dish.name} quantity`}
        className={cn("grid place-items-center rounded-pill", page ? "size-12" : "size-11")}
      >
        <Plus className="size-4" aria-hidden />
      </button>
    </div>
  );
}

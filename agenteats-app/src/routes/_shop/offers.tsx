import { createFileRoute, Link } from "@tanstack/react-router";
import { Check, ChevronRight } from "lucide-react";
import { useCart } from "@/lib/cart";
import { PROMOS } from "@/lib/promos";

export const Route = createFileRoute("/_shop/offers")({
  head: () => ({ meta: [{ title: "Offers · AgentEats" }] }),
  component: OffersPage,
});

function OffersPage() {
  const promo = useCart((s) => s.promo);
  const applyPromo = useCart((s) => s.applyPromo);
  const bagHasItems = useCart((s) => s.lines.length > 0);

  return (
    <>
      <div className="mx-auto max-w-3xl px-4 pb-16 pt-8 sm:px-6 lg:pt-12">
        <h1 className="text-2xl font-semibold tracking-tight sm:text-4xl">Offers</h1>
        <p className="mt-3 text-xl text-ink-2">One code per bag.</p>
        <ul className="mt-10 space-y-4">
          {PROMOS.map((p) => (
            <li key={p.code} className="rounded-xl bg-tile p-6 sm:p-8">
              <h2 className="text-2xl font-semibold tracking-tight sm:text-4xl">{p.code}</h2>
              <p className="mt-3 text-xl text-ink">{p.headline}</p>
              <p className="mt-1 text-base text-ink-2">{p.detail}</p>
              {promo === p.code ? (
                <p className="mt-6 inline-flex min-h-11 items-center gap-2 text-base font-medium text-ink">
                  <Check className="size-5" aria-hidden />
                  Applied to your bag
                </p>
              ) : (
                <button
                  type="button"
                  onClick={() => applyPromo(p.code)}
                  className="mt-6 inline-flex h-12 items-center rounded-pill bg-accent px-6 text-base font-medium text-on-accent transition-colors duration-150 hover:bg-accent-strong"
                >
                  Apply
                </button>
              )}
            </li>
          ))}
        </ul>
        {bagHasItems ? (
          <Link
            to="/cart"
            className="mt-8 inline-flex min-h-11 items-center gap-0.5 text-base font-medium text-accent-ink hover:underline"
          >
            Go to your bag
            <ChevronRight className="size-4" aria-hidden />
          </Link>
        ) : null}
      </div>
    </>
  );
}

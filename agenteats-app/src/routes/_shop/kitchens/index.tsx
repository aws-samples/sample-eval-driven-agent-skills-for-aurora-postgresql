import { createFileRoute } from "@tanstack/react-router";
import { KitchenCard } from "@/components/site/kitchen-card";
import { KITCHENS } from "@/lib/catalog";
import { cn } from "@/lib/utils";
import { PAGE } from "@/components/site/page";

export const Route = createFileRoute("/_shop/kitchens/")({
  head: () => ({ meta: [{ title: "Kitchens · AgentEats" }] }),
  component: KitchensPage,
});

function KitchensPage() {
  return (
    <>
      <div className={cn(PAGE, "pb-16 pt-8 lg:pt-12")}>
        <h1 className="text-2xl font-semibold tracking-tight sm:text-4xl">Kitchens</h1>
        <p className="mt-3 max-w-xl text-xl text-ink-2">
          Independent counters from the Lower East Side to Long Island City.
        </p>
        <div className="mt-10 grid grid-cols-2 gap-x-4 gap-y-5 sm:gap-x-5 sm:gap-y-6 lg:grid-cols-4">
          {KITCHENS.map((kitchen) => (
            <KitchenCard key={kitchen.id} kitchen={kitchen} />
          ))}
        </div>
      </div>
    </>
  );
}

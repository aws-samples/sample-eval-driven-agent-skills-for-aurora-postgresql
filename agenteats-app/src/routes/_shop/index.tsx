import { useEffect, useRef, useState } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { Check, ChevronRight, Search, X } from "lucide-react";
import { DishCard } from "@/components/site/dish-card";
import { FoodPicture } from "@/components/site/food-picture";
import { showResults, useResultsAnnouncement } from "@/components/site/menu-results";
import { PAGE } from "@/components/site/page";
import { CATEGORIES, DISHES, type CategoryId } from "@/lib/catalog";
import { useCart } from "@/lib/cart";
import {
  deliveryPlace,
  isSearch,
  menuDishes,
  nothingFor,
  resultsHeading,
  searchOutcome,
  useMenu,
  type MenuFilter,
} from "@/lib/menu";
import { FEATURED_PROMO } from "@/lib/promos";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/_shop/")({
  head: () => ({ meta: [{ title: "AgentEats · Food from New York's neighborhood kitchens" }] }),
  component: Home,
});

/* One photograph per craving. Where a category has a dish outside the Popular set, its picture
   is that dish's, so the rail and the grid below repeat as little as they can. */
const CRAVING_PICTURES: Record<CategoryId, string> = {
  wings: "/food/wings.jpg",
  pizza: "/food/pizza.jpg",
  tacos: "/food/eggplant-tacos.jpg",
  burgers: "/food/burger.jpg",
  noodles: "/food/tofu-noodles.jpg",
  dumplings: "/food/spinach-chive-dumplings.jpg",
  fish: "/food/salmon.jpg",
  dessert: "/food/cake.jpg",
};

const LABELS: Record<Exclude<MenuFilter, "popular">, string> = {
  all: `All ${DISHES.length} dishes`,
  vegetarian: "Vegetarian",
  ...(Object.fromEntries(CATEGORIES.map((c) => [c.id, c.label])) as Record<CategoryId, string>),
};

/** Menu controls wait for the page's scripts, so an early tap is never silently dropped. */
function useMounted() {
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  return mounted;
}

function Home() {
  return (
    <>
      <Craving />
      <Spotlights />
      <Menu />
    </>
  );
}

function Craving() {
  const address = useCart((s) => s.address);
  return (
    <section
      id="craving"
      aria-labelledby="craving-heading"
      className={cn(PAGE, "pt-8 text-center sm:pt-11")}
    >
      <h1
        id="craving-heading"
        className="text-4xl font-semibold tracking-tight text-balance text-ink sm:text-5xl xl:text-6xl"
      >
        What are you craving?
      </h1>
      <p className="mx-auto mt-3.5 max-w-xl text-base text-balance text-ink-2 sm:text-xl">
        Eight neighborhood kitchens across Manhattan, Brooklyn and Queens, delivered to{" "}
        {deliveryPlace(address)}.
      </p>
      <HeroSearch />
      <Cravings />
    </section>
  );
}

/** The home page's search, the page's one filled action. While it is on screen the header
 *  keeps its own search out of the way. The pill, not the bare field, wears the focus ring. */
function HeroSearch() {
  const query = useMenu((s) => s.query);
  const search = useMenu((s) => s.search);
  const submit = useMenu((s) => s.submit);
  const mounted = useMounted();
  const form = useRef<HTMLFormElement>(null);

  useEffect(() => {
    const element = form.current;
    if (!element || !("IntersectionObserver" in window)) return;
    const observer = new IntersectionObserver(
      ([entry]) => useMenu.setState({ heroSearchInView: entry.isIntersecting }),
      { rootMargin: "-72px 0px 0px 0px" },
    );
    observer.observe(element);
    return () => {
      observer.disconnect();
      useMenu.setState({ heroSearchInView: true });
    };
  }, []);

  return (
    <form
      ref={form}
      role="search"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
        showResults();
      }}
      className="mx-auto mt-7 flex h-15 max-w-160 items-center gap-3 rounded-pill bg-tile py-2 pl-5 pr-2 shadow-lift focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-focus"
    >
      <Search className="size-5 shrink-0 text-ink-3" aria-hidden />
      <input
        enterKeyHint="search"
        value={query}
        disabled={!mounted}
        onChange={(event) => search(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Escape" && query) {
            event.preventDefault();
            search("");
          }
        }}
        placeholder="Try “wings”, “ramen” or “vegan”"
        aria-label="Search the menu"
        className="h-11 min-w-0 flex-1 bg-transparent text-base text-ink placeholder:text-ink-3 focus-visible:outline-none sm:text-xl"
      />
      <button
        type="submit"
        disabled={!mounted}
        className="inline-flex h-11 shrink-0 items-center rounded-pill bg-accent px-5 text-base font-semibold text-on-accent transition-colors duration-150 hover:bg-accent-strong disabled:cursor-wait"
      >
        Find food
      </button>
    </form>
  );
}

function Cravings() {
  const filter = useMenu((s) => s.filter);
  const browse = useMenu((s) => s.browse);
  const mounted = useMounted();
  // On a narrow phone the row scrolls sideways. The scroller itself takes keyboard focus, so it
  // can be scrolled even before the page wakes, while its buttons are still disabled.
  return (
    <div
      role="region"
      aria-label="Cravings"
      tabIndex={0}
      className="-mx-4 mt-7 overflow-x-auto px-4 pb-2 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus sm:mx-0 sm:px-0"
    >
      <fieldset
        disabled={!mounted}
        aria-label="Browse by craving"
        className="flex w-max min-w-full gap-4 sm:justify-center sm:gap-6"
      >
        {CATEGORIES.map(({ id, label }) => {
          const chosen = filter === id;
          return (
            <button
              key={id}
              type="button"
              aria-pressed={chosen}
              onClick={() => {
                browse(id);
                showResults();
              }}
              className="grid shrink-0 justify-items-center gap-2 rounded-lg p-1 text-sm font-semibold text-ink disabled:cursor-wait"
            >
              <FoodPicture
                src={CRAVING_PICTURES[id]}
                alt=""
                sizes="84px"
                className={cn(
                  "size-18 rounded-full object-cover ring-offset-2 ring-offset-canvas sm:size-21",
                  chosen && "ring-2 ring-ink",
                )}
              />
              <span className={chosen ? "underline decoration-2 underline-offset-4" : undefined}>
                {label}
              </span>
            </button>
          );
        })}
      </fieldset>
    </div>
  );
}

function Spotlights() {
  return (
    <div className={cn(PAGE, "mt-8 grid gap-4 lg:grid-cols-[7fr_5fr]")}>
      <Plants />
      <Offer />
    </div>
  );
}

function Plants() {
  const browse = useMenu((s) => s.browse);
  return (
    <section
      aria-labelledby="plants-heading"
      className="flex flex-col gap-4 rounded-xl bg-tile p-4 sm:flex-row sm:items-center sm:gap-6.5 sm:p-5"
    >
      <FoodPicture
        src="/food/cauliflower-gochujang-hero.jpg"
        alt="Crisp gochujang cauliflower with scallions and sesame"
        sizes="(min-width: 640px) 260px, 100vw"
        className="aspect-hero w-full rounded-lg object-cover sm:aspect-auto sm:min-h-52 sm:w-65 sm:shrink-0 sm:self-stretch"
      />
      <div className="min-w-0 px-1 pb-1 sm:px-0 sm:pb-0">
        <h2 id="plants-heading" className="text-2xl font-semibold tracking-tight">
          Big flavor. All plants.
        </h2>
        <p className="mt-2 max-w-md text-base text-ink-2">
          Gochujang cauliflower, tofu noodles, burrata pizza and dumplings built for a full-table
          spread.
        </p>
        <button
          type="button"
          onClick={() => {
            browse("vegetarian");
            showResults();
          }}
          className="mt-2 inline-flex min-h-11 items-center gap-0.5 text-base font-semibold text-accent-ink hover:underline"
        >
          Explore vegetarian dishes
          <ChevronRight className="size-4" aria-hidden />
        </button>
      </div>
    </section>
  );
}

function Offer() {
  const applied = useCart((s) => s.promo === FEATURED_PROMO.code);
  const applyPromo = useCart((s) => s.applyPromo);
  return (
    <section
      aria-labelledby="offer-heading"
      className="flex flex-col justify-between gap-5.5 rounded-xl bg-inverse px-7.5 pb-7 pt-7.5 text-inverse-ink lg:min-h-62"
    >
      <div>
        <h2 id="offer-heading" className="text-2xl font-semibold tracking-tight sm:text-4xl">
          40% off your order, all week.
        </h2>
        <p className="mt-2.5 text-base text-inverse-ink-2">
          Code <span className="font-semibold text-inverse-ink">{FEATURED_PROMO.code}</span> ·
          busiest on game day
        </p>
      </div>
      {applied ? (
        <p className="inline-flex min-h-11 items-center gap-2 text-base font-medium">
          <Check className="size-5" aria-hidden />
          Applied to your bag
        </p>
      ) : (
        <button
          type="button"
          onClick={() => applyPromo(FEATURED_PROMO.code)}
          className="inline-flex min-h-11 items-center self-start rounded-pill bg-inverse-ink px-5.5 text-base font-semibold text-inverse transition-colors duration-150 hover:bg-inverse-ink-2"
        >
          Apply {FEATURED_PROMO.code}
        </button>
      )}
    </section>
  );
}

function Menu() {
  const query = useMenu((s) => s.query);
  const filter = useMenu((s) => s.filter);
  const search = useMenu((s) => s.search);
  const browse = useMenu((s) => s.browse);
  const mounted = useMounted();
  const searching = isSearch(query);
  const dishes = menuDishes(filter, query);
  const spoken = useResultsAnnouncement(
    searching ? searchOutcome(dishes.length, query) : "",
    query,
  );
  const heading = searching
    ? dishes.length
      ? resultsHeading(dishes.length, query)
      : nothingFor(query)
    : filter === "popular"
      ? "Popular near you"
      : LABELS[filter];

  return (
    <section
      id="favorites"
      aria-labelledby="menu-heading"
      className={cn(PAGE, "scroll-mt-20 pt-10")}
    >
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
        <h2 id="menu-heading" className="text-2xl font-semibold tracking-tight">
          {heading}
        </h2>
        {searching || filter !== "popular" ? (
          <button
            type="button"
            onClick={() => (searching ? search("") : browse("popular"))}
            className="inline-flex min-h-11 items-center gap-1.5 rounded-pill bg-tile px-4 text-sm font-medium text-ink transition-colors duration-150 hover:bg-line"
          >
            <X className="size-4" aria-hidden />
            {searching ? "Clear search" : "Show popular"}
          </button>
        ) : (
          <button
            type="button"
            disabled={!mounted}
            onClick={() => browse("all")}
            className="inline-flex min-h-11 items-center gap-0.5 text-sm font-semibold text-accent-ink hover:underline disabled:cursor-wait"
          >
            See all {DISHES.length} dishes
            <ChevronRight className="size-4" aria-hidden />
          </button>
        )}
      </div>
      <p role="status" className="sr-only">
        {spoken}
      </p>
      {searching && dishes.length === 0 ? (
        <Suggestions onPick={search} />
      ) : (
        <div className="mt-3.5 grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
          {dishes.map((dish) => (
            <DishCard key={dish.id} dish={dish} />
          ))}
        </div>
      )}
    </section>
  );
}

/** The rest of the empty state, under its "Nothing for …" heading: three searches that find
 *  something. */
function Suggestions({ onPick }: { onPick: (word: string) => void }) {
  return (
    <p className="mt-3.5 rounded-xl bg-tile px-6 py-8 text-center text-base text-ink-2">
      Try{" "}
      {["wings", "ramen", "vegan"].map((word, index) => (
        <span key={word}>
          {index === 2 ? " or " : index === 1 ? ", " : ""}
          <button
            type="button"
            onClick={() => onPick(word)}
            className="inline-flex min-h-11 min-w-11 items-center justify-center font-semibold text-accent-ink underline underline-offset-4"
          >
            {word}
          </button>
        </span>
      ))}
      .
    </p>
  );
}

import { useEffect, useId, useRef, useState, type FormEvent, type RefObject } from "react";
import { Link, useNavigate, useRouterState } from "@tanstack/react-router";
import { ChevronRight, Search, X } from "lucide-react";
import { kitchenById } from "@/lib/catalog";
import {
  isSearch,
  menuDishes,
  noResults,
  resultsHeading,
  searchOutcome,
  useMenu,
} from "@/lib/menu";
import { cn } from "@/lib/utils";
import { showResults, useResultsAnnouncement } from "./menu-results";
import { ICON_BUTTON } from "./page";

/** How many matching dishes drop down under the header's search. */
const LISTED = 5;

/** The header's search. Only one search is on screen at a time:
 * - on the home page it stays out of the way while the page's own search is in view, and
 *   after the customer scrolls past that it is a search button that opens a field;
 * - on every other page it is a field from 640 px and a button below that, and the dishes it
 *   finds drop down under it as the customer types.
 * Typing never navigates, so no keystroke is lost; Enter shows every result on the home page
 * with the field still focused. Escape clears the query, then closes the field. */
export function HeaderSearch() {
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const navigate = useNavigate();
  const query = useMenu((s) => s.query);
  const search = useMenu((s) => s.search);
  const submit = useMenu((s) => s.submit);
  const heroInView = useMenu((s) => s.heroSearchInView);
  const [open, setOpen] = useState(false);
  const [focused, setFocused] = useState(false);
  const [mounted, setMounted] = useState(false);
  const searchId = useId();
  const formId = useId();
  const input = useRef<HTMLInputElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const onHome = pathname === "/";
  const shown = open || query !== "" || focused;
  useEffect(() => {
    if (open) input.current?.focus();
  }, [open]);
  useEffect(() => setMounted(true), []);
  if (onHome && heroInView && !focused) return <div className="hidden flex-1 sm:block" />;

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    submit();
    if (!onHome) {
      useMenu.setState({ heroSearchInView: false });
      await navigate({ to: "/", hash: "favorites" });
    }
    showResults();
  }
  function close() {
    search("");
    setOpen(false);
    if (toggle.current?.offsetParent) toggle.current.focus();
  }
  return (
    <>
      <div
        id={searchId}
        onFocus={() => setFocused(true)}
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false);
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape" && event.target !== input.current) {
            event.preventDefault();
            input.current?.focus();
          }
        }}
        className={cn(
          "relative order-last min-w-0 basis-full sm:order-none sm:flex-1 sm:basis-auto lg:max-w-xl",
          shown ? "block" : onHome ? "hidden" : "hidden sm:block",
        )}
      >
        <SearchForm
          id={formId}
          input={input}
          disabled={!mounted}
          onSubmit={onSubmit}
          onEmptyEscape={open ? close : null}
        />
        {!onHome && focused && isSearch(query) ? (
          <HeaderMatches
            query={query}
            formId={formId}
            onPick={() => {
              search("");
              setOpen(false);
              input.current?.blur();
            }}
          />
        ) : null}
      </div>
      <div
        className={cn("hidden", onHome && !shown ? "flex-1 sm:block" : "lg:block lg:flex-1")}
        aria-hidden
      />
      <button
        ref={toggle}
        type="button"
        onClick={() => (shown ? close() : setOpen(true))}
        aria-expanded={shown}
        aria-controls={searchId}
        aria-label={shown ? "Close search" : "Search"}
        className={cn(ICON_BUTTON, !onHome && "sm:hidden")}
      >
        {shown ? <X className="size-5" aria-hidden /> : <Search className="size-5" aria-hidden />}
      </button>
    </>
  );
}

/** The header's field. Escape clears the query, and on an empty field runs `onEmptyEscape`. */
function SearchForm({
  id,
  input,
  disabled,
  onSubmit,
  onEmptyEscape,
}: {
  id: string;
  input: RefObject<HTMLInputElement | null>;
  disabled: boolean;
  onSubmit: (event: FormEvent) => void;
  onEmptyEscape: (() => void) | null;
}) {
  const query = useMenu((s) => s.query);
  const search = useMenu((s) => s.search);
  return (
    <form
      id={id}
      role="search"
      onSubmit={onSubmit}
      className="flex h-11 items-center gap-2 rounded-pill bg-tile px-4 focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-focus"
    >
      <Search className="size-4 shrink-0 text-ink-3" aria-hidden />
      <input
        ref={input}
        enterKeyHint="search"
        value={query}
        disabled={disabled}
        onChange={(event) => search(event.target.value)}
        onKeyDown={(event) => {
          if (event.key !== "Escape" || !(query || onEmptyEscape)) return;
          event.preventDefault();
          if (query) search("");
          else onEmptyEscape?.();
        }}
        placeholder="Wings, tacos, dumplings…"
        className="h-full min-w-0 flex-1 bg-transparent text-base text-ink placeholder:text-ink-3 focus-visible:outline-none sm:text-sm"
        aria-label="Search dishes"
      />
    </form>
  );
}

/** What the header's search finds, under the field as the customer types: up to five dishes
 *  that open their pages, then every result on the home page, as Enter does. The count is
 *  announced once typing pauses. Pressing it keeps focus in the field until a choice lands. */
function HeaderMatches({
  query,
  formId,
  onPick,
}: {
  query: string;
  formId: string;
  onPick: () => void;
}) {
  const dishes = menuDishes("all", query);
  const spoken = useResultsAnnouncement(searchOutcome(dishes.length, query), query);
  return (
    <div
      onMouseDown={(event) => event.preventDefault()}
      className="absolute inset-x-0 top-full z-40 mt-2 rounded-card bg-raised p-1.5 shadow-lift ring-1 ring-line"
    >
      <p role="status" className="sr-only">
        {spoken}
      </p>
      {dishes.length === 0 ? (
        <p className="px-3 py-2.5 text-sm text-ink-2">{noResults(query)}</p>
      ) : (
        <>
          <ul aria-label="Matching dishes">
            {dishes.slice(0, LISTED).map((dish) => (
              <li key={dish.id}>
                <Link
                  to="/dish/$id"
                  params={{ id: dish.id }}
                  onClick={onPick}
                  className="flex min-h-11 items-center justify-between gap-3 rounded-md px-3 py-1.5 text-sm hover:bg-tile"
                >
                  <span className="min-w-0 truncate font-medium text-ink">{dish.name}</span>
                  <span className="shrink-0 text-xs text-ink-3">
                    {kitchenById(dish.kitchenId)?.name}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
          <button
            type="submit"
            form={formId}
            className="flex min-h-11 w-full items-center gap-0.5 rounded-md px-3 text-left text-sm font-semibold text-ink hover:bg-tile"
          >
            Show {resultsHeading(dishes.length, query)}
            <ChevronRight className="size-4 shrink-0" aria-hidden />
          </button>
        </>
      )}
    </div>
  );
}

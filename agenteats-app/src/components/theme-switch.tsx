import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Laptop, Moon, Projector, Sun, type LucideIcon } from "lucide-react";
import {
  readStage,
  readThemeChoice,
  setStage,
  setThemeChoice,
  THEME_CHOICES,
  type ThemeChoice,
} from "@/lib/theme";
import { cn } from "@/lib/utils";

const OPTIONS: Record<ThemeChoice, { label: string; Icon: LucideIcon }> = {
  auto: { label: "Auto", Icon: Laptop },
  light: { label: "Light", Icon: Sun },
  dark: { label: "Dark", Icon: Moon },
};

/** Appearance: Auto, Light or Dark, as a radio group with arrow-key movement. Each choice is a
 * 44 px target. */
export function ThemeSwitch({ className }: { className?: string }) {
  const [choice, setChoice] = useState<ThemeChoice>("auto");
  const buttons = useRef<Partial<Record<ThemeChoice, HTMLButtonElement | null>>>({});

  useEffect(() => setChoice(readThemeChoice()), []);

  function choose(next: ThemeChoice, focus = false) {
    setThemeChoice(next);
    setChoice(next);
    if (focus) buttons.current[next]?.focus();
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const index = THEME_CHOICES.indexOf(choice);
    choose(THEME_CHOICES[(index + step + THEME_CHOICES.length) % THEME_CHOICES.length], true);
  }

  return (
    <div
      role="radiogroup"
      aria-label="Appearance"
      onKeyDown={onKeyDown}
      className={cn("inline-flex shrink-0 items-center rounded-pill bg-tile p-0.5", className)}
    >
      {THEME_CHOICES.map((value) => {
        const { label, Icon } = OPTIONS[value];
        const checked = choice === value;
        return (
          <button
            key={value}
            ref={(node) => {
              buttons.current[value] = node;
            }}
            type="button"
            role="radio"
            aria-checked={checked}
            aria-label={label}
            title={label}
            tabIndex={checked ? 0 : -1}
            onClick={() => choose(value)}
            className={cn(
              "grid size-11 place-items-center rounded-pill transition-[background-color,color] duration-150",
              checked ? "bg-raised text-ink shadow-card" : "text-ink-3 hover:text-ink",
            )}
          >
            <Icon aria-hidden className="size-4" strokeWidth={2} />
          </button>
        );
      })}
    </div>
  );
}

/** Stage mode for a projected laptop: one step up the type scale, fuller contrast, fine print
 * hidden. A 44 px toggle beside the appearance switch from 768 px, since a phone is never
 * projected and its header has no room; Shift+S toggles it outside a field at any width. */
export function StageToggle({ className }: { className?: string }) {
  const [on, setOn] = useState(false);
  useEffect(() => setOn(readStage()), []);
  useEffect(() => {
    const toggle = (event: globalThis.KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (event.key !== "S" || !event.shiftKey || event.metaKey || event.ctrlKey || event.altKey)
        return;
      if (target?.closest("input, textarea, select, [contenteditable='true']")) return;
      event.preventDefault();
      const next = !readStage();
      setStage(next);
      setOn(next);
    };
    document.addEventListener("keydown", toggle);
    return () => document.removeEventListener("keydown", toggle);
  }, []);
  return (
    <button
      type="button"
      aria-pressed={on}
      aria-label="Stage mode"
      title="Stage mode (Shift+S)"
      onClick={() => {
        setStage(!on);
        setOn(!on);
      }}
      className={cn(
        "grid size-11 shrink-0 place-items-center rounded-pill max-md:hidden transition-[background-color,color] duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
        on ? "bg-raised text-ink shadow-card" : "bg-tile text-ink-3 hover:text-ink",
        className,
      )}
      data-stage-toggle
    >
      <Projector aria-hidden className="size-4" strokeWidth={2} />
    </button>
  );
}

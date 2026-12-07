import { useLayoutEffect, useRef, useState, type ReactNode } from "react";

/** How far a bubble keeps from the edge of the box that would clip it. */
const EDGE = 8;

function clippingRight(element: HTMLElement): number {
  let parent = element.parentElement;
  while (parent) {
    const { overflowX } = getComputedStyle(parent);
    if (overflowX !== "visible") return parent.getBoundingClientRect().right;
    parent = parent.parentElement;
  }
  return document.documentElement.clientWidth;
}

/** The bubble under its button, moved left as far as it would cross the right edge of the
 * scrolling column or the window, so it never adds a sideways scroll. */
export function TipBubble({
  id,
  className = "",
  children,
  ...data
}: {
  id: string;
  className?: string;
  children: ReactNode;
  [data: `data-${string}`]: string | boolean | undefined;
}) {
  const bubble = useRef<HTMLSpanElement>(null);
  const [shift, setShift] = useState(0);
  useLayoutEffect(() => {
    const element = bubble.current;
    if (!element) return;
    const over = element.getBoundingClientRect().right - (clippingRight(element) - EDGE);
    setShift(over > 0 ? over : 0);
  }, []);
  return (
    <span
      ref={bubble}
      id={id}
      role="tooltip"
      style={shift ? { transform: `translateX(-${shift}px)` } : undefined}
      className={`absolute left-0 top-full z-20 mt-1 w-[min(22rem,80vw)] rounded-[12px] bg-raised p-3 text-left text-xs font-normal leading-relaxed text-ink shadow-lift ring-1 ring-line-strong ${className}`}
      {...data}
    >
      {children}
    </span>
  );
}

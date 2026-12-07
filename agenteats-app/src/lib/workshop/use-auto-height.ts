import { useLayoutEffect, type RefObject } from "react";

/** Grows a text box to fit `value`, and again when its width changes, so the panel around it is
 * the one thing that scrolls: an editor never scrolls inside a scrolling pane. Its rows still set
 * the smallest height. */
export function useAutoHeight(box: RefObject<HTMLTextAreaElement | null>, value: string) {
  useLayoutEffect(() => {
    const node = box.current;
    if (!node) return;
    const fit = () => {
      node.style.height = "auto";
      // The border is inside the box's height under border-box sizing.
      node.style.height = `${node.scrollHeight + node.offsetHeight - node.clientHeight}px`;
    };
    fit();
    if (typeof ResizeObserver === "undefined") return;
    let width = node.clientWidth;
    const watch = new ResizeObserver(() => {
      if (node.clientWidth === width) return;
      width = node.clientWidth;
      fit();
    });
    watch.observe(node);
    return () => watch.disconnect();
  }, [box, value]);
}

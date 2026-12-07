import { lazy, Suspense } from "react";

const LazySkillMarkdown = lazy(async () => ({
  default: (await import("./skill-markdown")).SkillMarkdown,
}));

/** The fallback keeps `SkillMarkdown`'s own width and type, so nothing else on the page shifts
 * while react-markdown and remark-gfm's chunk arrives. */
const skillMarkdownLoading = (
  <p role="status" className="min-w-0 max-w-[80ch] text-sm leading-relaxed text-ink-2">
    Loading…
  </p>
);

/** `SkillMarkdown`, lazy-loaded (F32): react-markdown and remark-gfm cost about 46 KB gzip that
 * a storefront visit, or a lab visit that never opens a step with prose, should not pay. */
export function SkillMarkdown(props: { text: string; level?: 1 | 2 | 3 | 4 | 5 | 6 }) {
  return (
    <Suspense fallback={skillMarkdownLoading}>
      <LazySkillMarkdown {...props} />
    </Suspense>
  );
}

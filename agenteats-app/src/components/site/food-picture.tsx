import { foodSrcSet } from "@/lib/catalog";

/** A food photograph at the size its slot needs: AVIF, or the JPEG where AVIF is unsupported.
 *
 * `sizes` says how wide the slot renders, so a phone card fetches the 480 px copy and a
 * retina slot the 1440 px one. The `<picture>` takes no box of its own, and neither does its
 * `<source>`, which would otherwise become a grid or flex item; `className` sizes the image as a
 * bare `<img>` would be sized. */
export function FoodPicture({
  src,
  alt,
  sizes,
  className,
  eager = false,
}: {
  src: string;
  alt: string;
  sizes: string;
  className?: string;
  /** The page's main picture: fetched first, never deferred. */
  eager?: boolean;
}) {
  return (
    <picture className="contents">
      <source type="image/avif" srcSet={foodSrcSet(src)} sizes={sizes} className="hidden" />
      <img
        src={src}
        alt={alt}
        loading={eager ? "eager" : "lazy"}
        fetchPriority={eager ? "high" : undefined}
        decoding="async"
        className={className}
      />
    </picture>
  );
}

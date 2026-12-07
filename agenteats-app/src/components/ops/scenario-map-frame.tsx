import { PINS } from "@/lib/workshop/nyc";
import { personById } from "@/lib/workshop/people";
import { TONE, customerTone } from "@/lib/status-tone";
import type { PersonaMarker } from "@/components/ops/nyc-basemap";
import { LoaderCircle } from "lucide-react";

export function ScenarioMapLoading() {
  return (
    <div
      className="absolute inset-0 grid place-items-center bg-map-water"
      role="status"
      aria-label="Loading incident geography"
    >
      <span className="inline-flex items-center gap-2 rounded-sm bg-raised/90 px-3 py-2 text-xs text-ink-3 ring-1 ring-line">
        <LoaderCircle className="size-4 animate-spin motion-reduce:animate-none" aria-hidden />
        Loading incident geography
      </span>
    </div>
  );
}

/** Where a point of the fallback's 800 by 520 drawing sits, as a share of the drawing. */
const at = (x: number, y: number) => ({ left: `${x / 8}%`, top: `${y / 5.2}%` });

const PLACES = [
  { name: "Manhattan South", x: 176, y: 225 },
  { name: "Brooklyn North", x: 438, y: 392 },
  { name: "Queens West", x: 494, y: 175 },
] as const;

/** The map when the vector archive or WebGL is unavailable: the drawing scales with its frame
 * like the live map, but its words do not. Place names and each customer's name and status are
 * set in the page's own 12 px type over a raised backing, so they keep their size and contrast
 * at any width. The drawing covers its frame as the live map does, through container units. */
export function ScenarioMapFallback({ personas = [] }: { personas?: readonly PersonaMarker[] }) {
  const drawn = personas.flatMap((marker) => {
    const person = personById(marker.personId);
    const pin = person ? PINS.find((candidate) => candidate.label === person.neighborhood) : null;
    if (!person || !pin) return [];
    const tone = customerTone(marker);
    const status =
      marker.statusLabel ??
      (tone === "proven" ? "Resolved" : tone === "neutral" ? "Unaffected" : "Still waiting");
    return [{ marker, person, pin, tone, status }];
  });
  return (
    <div data-map-fallback className="absolute inset-0 overflow-hidden [container-type:size]">
      <div className="absolute left-1/2 top-1/2 aspect-[800/520] w-[max(100cqw,calc(100cqh*800/520))] -translate-x-1/2 -translate-y-1/2">
        <svg
          viewBox="0 0 800 520"
          className="absolute inset-0 size-full"
          role="img"
          aria-label="Stylized map of the Manhattan South, Brooklyn North, and Queens West operating zones"
        >
          <rect width="800" height="520" fill="var(--color-map-water)" />
          <path
            d="M184 58 C244 40 306 52 328 90 L354 356 C336 412 284 434 235 408 L184 58 Z"
            fill="var(--color-map-land)"
            stroke="var(--color-line-strong)"
            strokeWidth="2"
          />
          <path
            d="M375 254 C480 220 626 248 648 334 C630 450 516 492 414 448 C376 396 360 324 375 254 Z"
            fill="var(--color-map-land)"
            stroke="var(--color-line-strong)"
            strokeWidth="2"
          />
          <path
            d="M400 86 C502 40 650 76 694 142 C706 226 630 270 478 252 C414 218 378 144 400 86 Z"
            fill="var(--color-map-land)"
            stroke="var(--color-line-strong)"
            strokeWidth="2"
          />
          <path
            d="M320 175 L414 150 M320 304 L410 340 M472 255 L552 298"
            stroke="var(--color-line-strong)"
            strokeWidth="3"
          />
          <defs>
            {drawn.map(({ person, pin }) => (
              <clipPath key={person.id} id={`scenario-persona-${person.id}`}>
                <circle cx={pin.x} cy={pin.y} r="21" />
              </clipPath>
            ))}
          </defs>
          {/* The drawing is one image; each customer's name and status is read from the list
              beside it, so a marker carries no label of its own. */}
          {drawn.map(({ marker, person, pin, tone }) => (
            <g key={person.id} data-marker-person={person.id}>
              {marker.resolved ? (
                <circle
                  data-restored-ring
                  cx={pin.x}
                  cy={pin.y}
                  r="30"
                  fill="none"
                  stroke={TONE.proven.svg}
                  strokeWidth="2"
                />
              ) : null}
              <circle
                cx={pin.x}
                cy={pin.y}
                r="24"
                fill="var(--color-raised)"
                stroke={TONE[tone].svg}
                strokeWidth="3"
              />
              <image
                href={person.portrait}
                x={pin.x - 21}
                y={pin.y - 21}
                width="42"
                height="42"
                preserveAspectRatio="xMidYMid slice"
                clipPath={`url(#scenario-persona-${person.id})`}
              />
            </g>
          ))}
        </svg>
        <div aria-hidden="true">
          {PLACES.map((place) => (
            <span
              key={place.name}
              style={at(place.x, place.y)}
              className="absolute -translate-y-1/2 whitespace-nowrap text-xs font-semibold text-ink-2 max-sm:hidden"
            >
              {place.name}
            </span>
          ))}
          {drawn.map(({ person, pin, tone, status }) => {
            const left = pin.x > 400;
            return (
              <span
                key={person.id}
                data-fallback-label={person.id}
                style={at(left ? pin.x - 32 : pin.x + 32, pin.y)}
                className={`absolute grid -translate-y-1/2 whitespace-nowrap rounded-sm bg-raised px-2 py-1 text-xs font-semibold leading-tight ring-1 ring-line-strong ${left ? "-translate-x-full" : ""}`}
              >
                <span>{person.name}</span>
                <span className={TONE[tone].text}>{status}</span>
              </span>
            );
          })}
        </div>
      </div>
    </div>
  );
}

/* The basemap's colours, mirrored from the design tokens, once per appearance.
 *
 * A MapLibre style is JSON handed to a worker. It cannot read a CSS custom
 * property, so this is the one place in the product where a colour has to be a
 * literal. Every entry names the token it mirrors, and `palette.test.ts` parses both
 * appearances in `styles.css` and fails if one drifts - which is the only way a raw
 * hex earns its place in a system that otherwise bans them.
 */
import type { Appearance } from "@/lib/theme";

export const MAP_TOKENS = {
  land: "--color-map-land",
  park: "--color-map-park",
  water: "--color-map-water",
  roadMinor: "--color-map-road",
  roadMajor: "--color-map-road-major",
  label: "--color-map-label",
  labelHalo: "--color-map-halo",
  heat: "--color-map-heat",
  ink: "--color-ink",
} as const;

export type MapColor = keyof typeof MAP_TOKENS;

export const MAP_PALETTES: Record<Appearance, Record<MapColor, string>> = {
  light: {
    land: "#f2f2f7",
    park: "#d8ecd3",
    water: "#c6e2f7",
    roadMinor: "#d6d6dc",
    roadMajor: "#b8b8c0",
    label: "#6e6e73",
    labelHalo: "#ffffff",
    heat: "#ff3b30",
    ink: "#1d1d1f",
  },
  dark: {
    land: "#1c1c1e",
    park: "#1d2e21",
    water: "#0b2239",
    roadMinor: "#2c2c2e",
    roadMajor: "#3a3a3c",
    label: "#a1a1a6",
    labelHalo: "#000000",
    heat: "#ff453a",
    ink: "#f5f5f7",
  },
};

/** The same colour with an alpha channel, for the two places MapLibre needs a
 * transparent stop or a marker shadow. */
export function withAlpha(color: MapColor, alpha: number, appearance: Appearance): string {
  const hex = Math.round(Math.min(1, Math.max(0, alpha)) * 255)
    .toString(16)
    .padStart(2, "0");
  return `${MAP_PALETTES[appearance][color]}${hex}`;
}

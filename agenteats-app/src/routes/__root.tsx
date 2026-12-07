import { createRootRoute, HeadContent, Outlet, Scripts } from "@tanstack/react-router";
import { getGateMode } from "@/lib/auth/gate-mode";
import { THEME_CANVAS, THEME_SCRIPT } from "@/lib/theme";
import { WORKSHOP_STEPS_SCRIPT } from "@/lib/workshop-steps";
import appCss from "../styles.css?url";

const APP_NAME = "AgentEats";

export const Route = createRootRoute({
  // The gate mode is fixed for a deployment, so one read per page load is enough.
  loader: async () => ({ gate: await getGateMode() }),
  staleTime: Infinity,
  head: () => ({
    meta: [
      { charSet: "utf-8" },
      { name: "viewport", content: "width=device-width, initial-scale=1" },
      { title: APP_NAME },
      { name: "theme-color", content: THEME_CANVAS.light },
      { name: "color-scheme", content: "light dark" },
      {
        name: "description",
        content:
          "Order smash burgers, coal-oven pies, dumplings and ramen from eight New York neighborhood kitchens, then follow your order stage by stage.",
      },
    ],
    links: [
      { rel: "icon", type: "image/svg+xml", href: "/favicon.svg" },
      { rel: "stylesheet", href: appCss },
      { rel: "manifest", href: "/pwa/manifest.webmanifest" },
      { rel: "apple-touch-icon", href: "/pwa/icon-180.png" },
    ],
  }),
  component: () => (
    <html lang="en" className="antialiased" suppressHydrationWarning>
      <head>
        {/* Before any paint: the participant's appearance, so dark never flashes light. */}
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
        {/* Workshop steps the participant hid stay hidden from the first paint. */}
        <script dangerouslySetInnerHTML={{ __html: WORKSHOP_STEPS_SCRIPT }} />
        <HeadContent />
      </head>
      <body className="bg-canvas text-ink font-sans">
        <Outlet />
        <Scripts />
      </body>
    </html>
  ),
});

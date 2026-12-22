import { defineConfig } from "vite";
import { tanstackStart } from "@tanstack/react-start/plugin/vite";
import viteReact from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { nitro } from "nitro/vite";
// @ts-expect-error JS plugin alongside the TS vite config
import { pwaPlugin } from "./scripts/pwa-plugin.mjs";
// The development server answers this machine only: on a network, its unpatched versions ran a
// request's code (GHSA-p4f5-76q4-ffq7). `npm run dev` selects port 3000.
export default defineConfig(({ command, isPreview }) => ({
  server: {
    host: "127.0.0.1",
    port: 8080,
    strictPort: true,
  },
  preview: {
    host: "127.0.0.1",
    port: 8081,
    strictPort: true,
  },
  resolve: { tsconfigPaths: true },
  plugins: [
    // PWA head + ?install=1 tutorial page; runs before Start/Nitro.
    pwaPlugin(),
    tailwindcss(),
    tanstackStart(),
    ...(command === "build" || isPreview
      ? [
          nitro({
            // Vercel stays the default target. The workshop's Code Editor host
            // builds with NITRO_PRESET=node-server and runs .output/server
            // under systemd behind nginx and CloudFront.
            preset: process.env.NITRO_PRESET ?? "vercel",
            // Ship compressed static assets for the Node host as well as the
            // edge preset. Nitro negotiates them through Accept-Encoding.
            compressPublicAssets: true,
            // Keep the generated SSR graph together. Splitting its route tree
            // and root route into separate chunks can evaluate the tree before
            // the root exists, making a successful build return HTTP 500.
            // Browser route and WebGL chunks remain independently deferred.
            rolldownConfig: {
              output: {
                codeSplitting: {
                  groups: [
                    {
                      name: "workshop-ssr",
                      test: /[\\/]vite[\\/]services[\\/]ssr[\\/]/,
                      priority: 100,
                    },
                  ],
                },
              },
            },
            // Auto-registers server/middleware/* (the PWA install page +
            // manifest + head-tag middleware). Nitro v3 defaults serverDir to
            // false, so removing this silently unwires /?install=1 on deploys.
            serverDir: "./server",
          }),
        ]
      : []),
    viteReact(),
  ],
}));

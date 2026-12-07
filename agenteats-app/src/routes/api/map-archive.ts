import { createFileRoute } from "@tanstack/react-router";
import { serveMapArchive } from "@/lib/map/archive.server";

export const Route = createFileRoute("/api/map-archive")({
  server: {
    handlers: {
      GET: ({ request }) => serveMapArchive(request),
      HEAD: ({ request }) => serveMapArchive(request),
    },
  },
});

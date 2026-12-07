import { createFileRoute } from "@tanstack/react-router";
import { handleCodeEditorRequest } from "@/lib/workshop/code-editor.server";

export const Route = createFileRoute("/code-editor")({
  server: {
    handlers: {
      GET: ({ request }) => handleCodeEditorRequest(request),
    },
  },
});

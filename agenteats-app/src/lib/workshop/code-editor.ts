import { Route as RootRoute } from "@/routes/__root";

/** The browser receives a same-origin path, never the editor's shell token. */
export function useCodeEditorUrl(): string | null {
  const { gate } = RootRoute.useLoaderData();
  return gate.codeEditor ? "/code-editor" : null;
}

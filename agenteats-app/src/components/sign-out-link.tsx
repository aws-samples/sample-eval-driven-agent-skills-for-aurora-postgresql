import { Route as RootRoute } from "@/routes/__root";

/** A same-origin POST to `/logout`, shown only where the gate can end a session. */
export function SignOutLink({ className }: { className?: string }) {
  const { gate } = RootRoute.useLoaderData();
  if (!gate.signOut) return null;
  return (
    <form action="/logout" method="post">
      <button type="submit" className={className}>
        Sign out
      </button>
    </form>
  );
}

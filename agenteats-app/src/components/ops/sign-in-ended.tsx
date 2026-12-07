import { useEffect, useState } from "react";
import { WarnMark } from "@/components/warn-mark";
import { Route as RootRoute } from "@/routes/__root";
import { TONE } from "@/lib/status-tone";
import { SIGN_IN_ENDED, SIGN_IN_ENDED_EVENT, signInAgainHref } from "@/lib/workshop/relay-contract";
import { PRIMARY } from "./control-styles";

/** Once any workshop request answers 401, says the sign-in ended and offers Sign in again,
 * back to this lab and step. Only where the deployment signs participants in: elsewhere
 * `/login` answers 404, so a local preview never shows it. */
export function SignInEnded() {
  const { gate } = RootRoute.useLoaderData();
  const [ended, setEnded] = useState(false);
  useEffect(() => {
    const onEnded = () => setEnded(true);
    window.addEventListener(SIGN_IN_ENDED_EVENT, onEnded);
    return () => window.removeEventListener(SIGN_IN_ENDED_EVENT, onEnded);
  }, []);
  if (!gate.signOut || !ended) return null;
  return (
    <div role="alert" data-sign-in-ended className="mt-3 w-full px-4 sm:px-6 lg:px-8">
      <div
        className={`flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-xl p-4 text-sm ${TONE.warn.panel}`}
      >
        <p className="flex items-start gap-2.5 font-semibold">
          <WarnMark />
          {SIGN_IN_ENDED}
        </p>
        <a href={signInAgainHref(window.location)} className={PRIMARY}>
          Sign in again
        </a>
      </div>
    </div>
  );
}

import { useSyncExternalStore } from "react";
import { consoleSignedIn, subscribeConsoleSignIn } from "./console-links";

const notSignedIn = () => false;

/** Whether this browser's participant said they signed in to the AWS console: one value for
 * every console link on the page, false on the server and before the browser is read. */
export function useConsoleSignIn(): boolean {
  return useSyncExternalStore(subscribeConsoleSignIn, consoleSignedIn, notSignedIn);
}

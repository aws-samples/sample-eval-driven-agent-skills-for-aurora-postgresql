/* Lets `node --test` resolve the app's own import style.
 *
 * App modules import `@/lib/workshop/agent-name` (the Vite alias) and
 * `./agent-name` (no extension). Node resolves neither, so a test that reaches one
 * of them would not load at all. This registers a resolve hook so the same source
 * Vite builds is the source the tests import.
 *
 * Usage: node --experimental-strip-types --import ./scripts/test-alias.mjs --test <files>
 */
import { register } from "node:module";

register(new URL("./test-alias-hooks.mjs", import.meta.url));
